"""Aplicação FastAPI: só HTTP. A esteira e o serviço não dependem daqui."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import autenticacao
from app.api.contrato import (
    EXEMPLOS,
    AcaoSugerida,
    CodigoErro,
    MotivoErro,
    MotivoErroDetalhado,
    RespostaErro,
)
from app.api.rotas import id_da_requisicao, router
from app.armazenamento.db import banco_ok, criar_engine, criar_sessoes
from app.armazenamento.objetos import Objetos
from app.armazenamento.repositorio import Repositorio
from app.config import Settings, obter_settings
from app.core.versao import VERSAO_SERVICO
from app.logs import configurar_logs, obter_logger
from app.montagem import criar_esteira
from app.servico import ServicoExtracao

log = obter_logger(__name__)

VerificadorSaude = Callable[[], Awaitable[dict[str, str]]]


def _erro(
    request: Request,
    status: int,
    codigo: CodigoErro,
    motivos: list[MotivoErroDetalhado],
    acao: AcaoSugerida,
) -> JSONResponse:
    corpo = RespostaErro(
        id_processamento=id_da_requisicao(request), erro=codigo, motivos=motivos, acao_sugerida=acao
    )
    return JSONResponse(
        status_code=status, content=corpo.model_dump(mode="json", exclude_none=True)
    )


def _motivos_validacao(erro: RequestValidationError) -> list[MotivoErroDetalhado]:
    """Traduz erros de validação sem ecoar o conteúdo enviado (pode ter dados pessoais)."""
    motivos: list[MotivoErroDetalhado] = []
    for item in erro.errors():
        local = [str(p) for p in item.get("loc", ()) if p != "body"]
        campo = ".".join(local) or None
        if local[:1] == ["tipo_documento"] and item.get("type") == "enum":
            motivos.append(MotivoErroDetalhado(codigo=MotivoErro.TIPO_DESCONHECIDO, campo=campo))
        else:
            motivos.append(
                MotivoErroDetalhado(
                    codigo=MotivoErro.REQUISICAO_MALFORMADA,
                    campo=campo,
                    detalhe=str(item.get("type", "invalido")),
                )
            )
    return motivos or [MotivoErroDetalhado(codigo=MotivoErro.REQUISICAO_MALFORMADA)]


def limite_do_corpo(settings: Settings) -> int:
    """Largest request body accepted, in bytes."""
    # Base64 ocupa ~4/3 do binário; folga para o JSON em volta.
    limite_corpo = math.ceil(settings.arquivo_max_bytes / 3) * 4 + 64 * 1024
    return int(limite_corpo * 1.05)


class LimiteCorpo:
    """Recusa com 413 corpos acima do limite antes de ler e decodificar o JSON.

    Pure ASGI middleware. A Content-Length above the limit is answered without reading the
    body. Otherwise the body is read here, counting the bytes, and the reading stops at the
    first chunk that passes the limit: a chunked body has no Content-Length, and chunked
    framing wins over a Content-Length sent with it. The app only ever sees a body within
    the limit, put back together in one message (it reads the whole body anyway).
    """

    def __init__(self, app: ASGIApp, limite_bytes: int) -> None:
        self.app = app
        self.limite = limite_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        tamanho = request.headers.get("content-length")
        if tamanho and tamanho.isdigit() and int(tamanho) > self.limite:
            await self._recusar(request, receive, send)
            return
        lidas = await self._ler_corpo(receive)
        if lidas is None:
            await self._recusar(request, receive, send)
            return

        async def reenviar() -> Message:
            return lidas.pop(0) if lidas else await receive()

        await self.app(scope, reenviar, send)

    async def _ler_corpo(self, receive: Receive) -> list[Message] | None:
        """The body's messages, with the chunks joined; None once it passes the limit."""
        partes: list[bytes] = []
        recebidos = 0
        while True:
            mensagem = await receive()
            if mensagem["type"] != "http.request":
                # Client gone before the end: the app sees the same as without this check.
                parcial = {"type": "http.request", "body": b"".join(partes), "more_body": True}
                return [parcial, mensagem]
            parte = mensagem.get("body", b"")
            recebidos += len(parte)
            if recebidos > self.limite:
                return None
            partes.append(parte)
            if not mensagem.get("more_body", False):
                return [{"type": "http.request", "body": b"".join(partes), "more_body": False}]

    async def _recusar(self, request: Request, receive: Receive, send: Send) -> None:
        resposta = _erro(
            request,
            413,
            CodigoErro.ARQUIVO_GRANDE_DEMAIS,
            [MotivoErroDetalhado(codigo=MotivoErro.ARQUIVO_GRANDE_DEMAIS)],
            AcaoSugerida.REENVIAR_IMAGEM,
        )
        await resposta(request.scope, receive, send)


def criar_app(
    settings: Settings | None = None,
    servico: ServicoExtracao | None = None,
    verificar_saude: VerificadorSaude | None = None,
) -> FastAPI:
    settings = settings or obter_settings()
    configurar_logs(settings.log_level, settings.log_json)

    aquecer: Callable[[], None] | None = None
    if servico is None:
        engine = criar_engine(settings)
        objetos = Objetos(settings)
        esteira = criar_esteira(settings)
        servico = ServicoExtracao(settings, esteira, Repositorio(criar_sessoes(engine)), objetos)
        candidato = getattr(esteira.deps.leitor_texto, "aquecer", None)
        # Só a API síncrona roda a esteira; no assíncrono quem carrega o OCR é o trabalhador.
        if settings.extracao_sincrona and settings.leitor_texto_aquecer and callable(candidato):
            aquecer = candidato

        async def verificar_padrao() -> dict[str, str]:
            banco, s3 = await asyncio.gather(
                asyncio.to_thread(banco_ok, engine), asyncio.to_thread(objetos.ok)
            )
            return {"banco": "ok" if banco else "falha", "objetos": "ok" if s3 else "falha"}

        verificar_saude = verificar_saude or verificar_padrao

    async def sem_verificacao() -> dict[str, str]:
        return {}

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        autenticacao.avisar_configuracao(settings)
        # Carrega o modelo do OCR antes da primeira requisição.
        if aquecer is not None:
            inicio = asyncio.get_running_loop().time()
            await asyncio.to_thread(aquecer)
            log.info(
                "leitor_texto_aquecido",
                segundos=round(asyncio.get_running_loop().time() - inicio, 2),
            )
        yield

    app = FastAPI(
        title="Extração e validação de documentos admissionais",
        version=VERSAO_SERVICO,
        description="Recebe a imagem de um documento com o tipo declarado, extrai os campos e "
        "valida cada valor dentro do próprio documento.",
        lifespan=ciclo_de_vida,
    )
    _openapi_padrao = app.openapi

    def openapi_com_exemplos() -> dict[str, Any]:
        # O FastAPI remove todo `null` ao gerar o OpenAPI, inclusive dos exemplos; os
        # exemplos do plano têm `valor_normalizado: null`, então são reinseridos aqui.
        if app.openapi_schema is None:
            documento = _openapi_padrao()
            schemas = documento.get("components", {}).get("schemas", {})
            for nome, exemplo in EXEMPLOS.items():
                if nome in schemas:
                    schemas[nome]["examples"] = [exemplo]
            # Erro de validação vira 400 (handler abaixo): o 422 automático do FastAPI
            # nunca acontece e não entra no contrato.
            for caminho in documento.get("paths", {}).values():
                for operacao in caminho.values():
                    resposta = operacao.get("responses", {}).get("422", {})
                    esquema = resposta.get("content", {}).get("application/json", {})
                    if "HTTPValidationError" in str(esquema.get("schema", "")):
                        del operacao["responses"]["422"]
            if "HTTPValidationError" not in json.dumps(documento.get("paths", {})):
                schemas.pop("HTTPValidationError", None)
                schemas.pop("ValidationError", None)
            autenticacao.documentar(documento)
            app.openapi_schema = documento
        return app.openapi_schema

    app.openapi = openapi_com_exemplos  # type: ignore[method-assign]
    app.state.settings = settings
    app.state.servico = servico
    app.state.verificar_saude = verificar_saude or sem_verificacao
    app.include_router(router)

    app.add_middleware(LimiteCorpo, limite_bytes=limite_do_corpo(settings))
    # Adicionado por último = o mais externo: a chave é conferida antes do limite de tamanho
    # e de qualquer leitura do corpo (401 antes de 413 e de 400).
    app.add_middleware(autenticacao.AutenticacaoChaveApi, settings=settings)

    @app.exception_handler(RequestValidationError)
    async def _validacao(request: Request, erro: RequestValidationError) -> JSONResponse:
        return _erro(
            request,
            400,
            CodigoErro.REQUISICAO_INVALIDA,
            _motivos_validacao(erro),
            AcaoSugerida.CORRIGIR_REQUISICAO,
        )

    @app.exception_handler(Exception)
    async def _interno(request: Request, erro: Exception) -> JSONResponse:
        log.error(
            "erro_interno",
            id_processamento=id_da_requisicao(request),
            sistema=getattr(request.state, "sistema", None),
            erro=type(erro).__name__,
        )
        return _erro(
            request,
            500,
            CodigoErro.ERRO_INTERNO,
            [MotivoErroDetalhado(codigo=MotivoErro.ERRO_INTERNO)],
            AcaoSugerida.TENTAR_NOVAMENTE,
        )

    return app


def app_padrao() -> FastAPI:
    """Fábrica usada pelo uvicorn (`--factory`)."""
    return criar_app()
