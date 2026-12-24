"""Autenticação da API: uma chave por sistema que chama o serviço, no header `X-API-Key`.

- Na configuração (`API_CHAVES`) fica só o sha256 de cada chave. A chave recebida é
  resumida e comparada com `hmac.compare_digest` contra todos os hashes.
- Middleware ASGI externo a todos os outros: decide antes de qualquer leitura do corpo.
  Sem chave ou com chave inválida, 401 vem antes do 413 (tamanho) e do 400 (validação).
- Fechado por padrão: protege toda rota HTTP, menos `/health` e a documentação do OpenAPI.
  Autenticação ligada sem chave configurada: tudo o que é protegido recebe 401.
- O sistema autenticado (só o nome) vai para `request.state.sistema` e para o contexto dos
  logs da requisição. A chave e o hash nunca vão para log, erro ou resposta.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import secrets
from collections.abc import Mapping, Sequence
from typing import Any

import structlog
from pydantic import SecretStr
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.contrato import (
    AcaoSugerida,
    CodigoErro,
    MotivoErro,
    MotivoErroDetalhado,
    RespostaErro,
)
from app.api.rotas import id_da_requisicao
from app.config import Settings
from app.logs import limitar_texto, obter_logger

log = obter_logger(__name__)

HEADER = "X-API-Key"
_HEADER_ASGI = HEADER.lower().encode("latin-1")
ESQUEMA_OPENAPI = "ChaveApi"
# Rotas abertas, comparadas com o caminho da rota (sem o root_path). Toda outra rota,
# inclusive uma criada depois, exige a chave. A documentação fica aberta só com
# API_DOCUMENTACAO_ABERTA=true (padrão).
ROTAS_SEMPRE_ABERTAS = frozenset({"/health"})
ROTAS_DOCUMENTACAO = frozenset({"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"})
# 256 bits de entropia: força bruta fora de alcance, sem limite de tentativas.
BYTES_CHAVE = 32
# At most this many characters of a caller-supplied string (path, method) go into the
# refusal log. The longest route is 50 characters (`/v1/extracoes/` and an id); 128 leaves
# room to recognise a wrong prefix and bounds what one unauthenticated request can log.
TAMANHO_MAXIMO_LOG = 128


def gerar_chave() -> str:
    return secrets.token_urlsafe(BYTES_CHAVE)


def hash_chave(chave: str | bytes) -> str:
    """sha256 em hex: o que vai para `API_CHAVES`."""
    dados = chave.encode("utf-8") if isinstance(chave, str) else chave
    return hashlib.sha256(dados).hexdigest()


def identificar(chave: bytes, chaves: Mapping[str, Sequence[SecretStr]]) -> str | None:
    """Sistema dono da chave, ou None. Compara com todos os hashes de todos os sistemas
    (até 2 por sistema, na troca de chave), sem parar no primeiro."""
    recebido = hash_chave(chave).encode("ascii")
    encontrado: str | None = None
    for sistema, hashes in chaves.items():
        for esperado in hashes:
            if hmac.compare_digest(recebido, esperado.get_secret_value().encode("ascii")):
                encontrado = sistema
    return encontrado


def caminho_da_rota(scope: Scope) -> str:
    """Caminho como o roteador o compara (sem o root_path, quando o servidor o inclui)."""
    caminho = str(scope.get("path", ""))
    raiz = str(scope.get("root_path", ""))
    if raiz and caminho.startswith(raiz + "/"):
        return caminho[len(raiz) :]
    return caminho


def rota_aberta(caminho: str, documentacao_aberta: bool = True) -> bool:
    if caminho in ROTAS_SEMPRE_ABERTAS:
        return True
    return documentacao_aberta and caminho in ROTAS_DOCUMENTACAO


def resposta_nao_autenticado(request: Request, motivo: MotivoErro) -> JSONResponse:
    corpo = RespostaErro(
        id_processamento=id_da_requisicao(request),
        erro=CodigoErro.NAO_AUTENTICADO,
        motivos=[MotivoErroDetalhado(codigo=motivo)],
        acao_sugerida=AcaoSugerida.CORRIGIR_REQUISICAO,
    )
    return JSONResponse(
        status_code=401,
        content=corpo.model_dump(mode="json", exclude_none=True),
        headers={"WWW-Authenticate": f'ApiKey header="{HEADER}"'},
    )


class AutenticacaoChaveApi:
    """Middleware ASGI puro: nunca chama `receive`, então o corpo não é lido na recusa."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.ligada = settings.api_autenticacao
        self.chaves = dict(settings.api_chaves)
        self.documentacao_aberta = settings.api_documentacao_aberta

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        caminho = caminho_da_rota(scope) if scope["type"] == "http" else ""
        if (
            scope["type"] != "http"
            or not self.ligada
            or rota_aberta(caminho, self.documentacao_aberta)
        ):
            await self.app(scope, receive, send)
            return

        valores = [
            valor.strip()
            for nome, valor in scope.get("headers", [])
            if nome.lower() == _HEADER_ASGI
        ]
        sistema: str | None = None
        if len(valores) > 1:
            # Mais de um header: ambíguo entre o que um proxy confere e o que chega aqui.
            motivo: MotivoErro | None = MotivoErro.CHAVE_API_INVALIDA
        elif not valores or not valores[0]:
            motivo = MotivoErro.CHAVE_API_AUSENTE
        else:
            sistema = identificar(valores[0], self.chaves)
            motivo = None if sistema is not None else MotivoErro.CHAVE_API_INVALIDA

        request = Request(scope)
        if motivo is not None:
            resposta = resposta_nao_autenticado(request, motivo)
            log.warning(
                "autenticacao_recusada",
                id_processamento=id_da_requisicao(request),
                motivo=motivo.value,
                metodo=limitar_texto(str(scope.get("method", "")), TAMANHO_MAXIMO_LOG),
                # Caminho sem a query string: ajuda a achar um chamador mal configurado.
                # Cut: the caller chooses its length, and this request is unauthenticated.
                rota=limitar_texto(caminho, TAMANHO_MAXIMO_LOG),
            )
            await resposta(scope, receive, send)
            return

        request.state.sistema = sistema
        with structlog.contextvars.bound_contextvars(sistema=sistema):
            await self.app(scope, receive, send)


def avisar_configuracao(settings: Settings) -> None:
    """Log ao subir: autenticação desligada ou sem chave (fecha tudo) merece aviso."""
    if not settings.api_autenticacao:
        log.warning(
            "autenticacao_desligada",
            detalhe="API_AUTENTICACAO=false: as rotas /v1 aceitam requisição sem chave",
        )
    elif not settings.api_chaves:
        log.warning(
            "autenticacao_sem_chaves",
            detalhe="API_CHAVES vazia: toda rota /v1 responde 401 até haver uma chave "
            "(uv run chave-api gerar --sistema NOME)",
        )
    else:
        log.info("autenticacao_ligada", sistemas=sorted(settings.api_chaves))


_METODOS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})

EXEMPLO_401: dict[str, Any] = {
    "id_processamento": "9b1c...",
    "erro": CodigoErro.NAO_AUTENTICADO.value,
    "motivos": [{"codigo": MotivoErro.CHAVE_API_AUSENTE.value}],
    "acao_sugerida": AcaoSugerida.CORRIGIR_REQUISICAO.value,
}


def documentar(documento: dict[str, Any]) -> None:
    """Esquema `apiKey` no OpenAPI e 401 em toda operação protegida (o mesmo critério do
    middleware, para a documentação nunca divergir do que é exigido)."""
    componentes = documento.setdefault("components", {})
    componentes.setdefault("securitySchemes", {})[ESQUEMA_OPENAPI] = {
        "type": "apiKey",
        "in": "header",
        "name": HEADER,
        "description": "Chave de API do sistema que chama o serviço (uma por sistema). "
        "Sem ela, ou com chave inválida, a resposta é 401 antes de o corpo ser lido.",
    }
    resposta_401 = {
        "description": "Sem chave de API (`CHAVE_API_AUSENTE`) ou com chave inválida "
        "(`CHAVE_API_INVALIDA`), antes de o corpo ser lido ou validado",
        "headers": {
            "WWW-Authenticate": {
                "description": "Esquema de autenticação esperado",
                "schema": {"type": "string"},
            }
        },
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/RespostaErro"},
                "example": EXEMPLO_401,
            }
        },
    }
    for caminho, operacoes in documento.get("paths", {}).items():
        if rota_aberta(caminho):
            continue
        for metodo, operacao in operacoes.items():
            if metodo in _METODOS:
                operacao["security"] = [{ESQUEMA_OPENAPI: []}]
                operacao.setdefault("responses", {})["401"] = copy.deepcopy(resposta_401)
