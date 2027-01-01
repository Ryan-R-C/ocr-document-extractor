"""Autenticação por chave de API (`X-API-Key`), uma chave por sistema.

401 antes de o corpo ser lido, /health aberto, fechado sem chave configurada, isolamento da
consulta e do cache entre sistemas, sistema na auditoria e nos logs, nenhum vazamento da
chave nem do hash, e o CLI `chave-api`. Chaves e documentos sintéticos.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import shutil
import stat
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app import chave_api
from app.api.autenticacao import TAMANHO_MAXIMO_LOG, AutenticacaoChaveApi, hash_chave
from app.armazenamento import auditoria
from app.config import Settings
from app.logs import configurar_logs
from app.main import criar_app
from app.montagem import criar_esteira
from app.providers.fake import FakeLeitorVisual
from app.servico import ServicoExtracao
from app.trabalhador import Trabalhador
from tests.conftest import (
    CHAVE_TESTE,
    SISTEMA_TESTE,
    b64,
    cpf_sintetico,
    gravacao_cpf,
    imagem_png,
    montar_cliente,
)

SISTEMA_B = "sistema-b"
CHAVE_B = "chave-sintetica-do-sistema-b-111111111111111"
CHAVE_ERRADA = "chave-sintetica-que-ninguem-tem-22222222222"
RAIZ = Path(__file__).resolve().parents[1]

ROTAS = [
    ("post", "/v1/extracoes"),
    ("post", "/v1/extracoes/assincronas"),
    ("get", "/v1/extracoes/9b1c2d3e-1234-4abc-8def-1234567890ab"),
]


def _corpo(conteudo: bytes, tipo: str = "CPF") -> dict[str, str]:
    return {"tipo_documento": tipo, "imagem_base64": b64(conteudo), "id_externo": "ext-a"}


def _chamar(cliente: TestClient, metodo: str, caminho: str, **kwargs):
    if metodo == "post":
        kwargs.setdefault("json", _corpo(imagem_png(1)))
    return getattr(cliente, metodo)(caminho, **kwargs)


def _assert_401(resposta, motivo: str) -> None:
    assert resposta.status_code == 401, resposta.text
    corpo = resposta.json()
    uuid.UUID(corpo["id_processamento"])
    assert corpo == {
        "id_processamento": corpo["id_processamento"],
        "erro": "NAO_AUTENTICADO",
        "motivos": [{"codigo": motivo}],
        "acao_sugerida": "CORRIGIR_REQUISICAO",
    }
    assert resposta.headers["www-authenticate"] == 'ApiKey header="X-API-Key"'


@pytest.fixture
def dois_sistemas(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "api_chaves": {
                SISTEMA_TESTE: (SecretStr(hash_chave(CHAVE_TESTE)),),
                SISTEMA_B: (SecretStr(hash_chave(CHAVE_B)),),
            }
        }
    )


@pytest.fixture
def clientes(dois_sistemas: Settings, servico: ServicoExtracao):
    """Dois sistemas sobre o mesmo serviço, banco e armazenamento."""
    return montar_cliente(dois_sistemas, servico), montar_cliente(
        dois_sistemas, servico, chave=CHAVE_B
    )


@pytest.fixture
def leituras_visuais(monkeypatch) -> list[int]:
    chamadas: list[int] = []
    original = FakeLeitorVisual.ler

    async def contar(self, pedido):
        chamadas.append(1)
        return await original(self, pedido)

    monkeypatch.setattr(FakeLeitorVisual, "ler", contar)
    return chamadas


def _rodar_trabalhador(servico: ServicoExtracao) -> None:
    while asyncio.run(Trabalhador(servico, "teste").uma()):
        pass


# --- 401 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS)
def test_sem_chave_401(settings, servico, metodo, caminho) -> None:
    sem_chave = montar_cliente(settings, servico, chave=None)
    _assert_401(_chamar(sem_chave, metodo, caminho), "CHAVE_API_AUSENTE")


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS)
def test_chave_errada_401(settings, servico, metodo, caminho) -> None:
    errada = montar_cliente(settings, servico, chave=CHAVE_ERRADA)
    _assert_401(_chamar(errada, metodo, caminho), "CHAVE_API_INVALIDA")


def test_header_vazio_conta_como_ausente(settings, servico) -> None:
    vazio = montar_cliente(settings, servico, chave="")
    _assert_401(_chamar(vazio, *ROTAS[0]), "CHAVE_API_AUSENTE")


def test_header_repetido_e_recusado(settings, servico) -> None:
    sem_chave = montar_cliente(settings, servico, chave=None)
    resposta = sem_chave.post(
        "/v1/extracoes",
        json=_corpo(imagem_png(1)),
        headers=[("X-API-Key", CHAVE_TESTE), ("X-API-Key", CHAVE_TESTE)],
    )
    _assert_401(resposta, "CHAVE_API_INVALIDA")


def test_chave_certa_passa(cliente, gravar) -> None:
    conteudo = imagem_png(501)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(51)))
    resposta = cliente.post("/v1/extracoes", json=_corpo(conteudo))
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "APROVADO"
    assert cliente.post("/v1/extracoes/assincronas", json=_corpo(conteudo)).status_code == 202


def test_chave_com_hash_em_maiusculas_autentica(settings, servico, gravar) -> None:
    config = Settings(
        _env_file=None,
        **{
            **settings.model_dump(exclude={"api_chaves"}),
            "api_chaves": {SISTEMA_TESTE: hash_chave(CHAVE_TESTE).upper()},
        },
    )
    conteudo = imagem_png(502)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(52)))
    resposta = montar_cliente(config, servico).post("/v1/extracoes", json=_corpo(conteudo))
    assert resposta.status_code == 200


@pytest.mark.parametrize(
    "corpo",
    [
        b"{nao json",
        json.dumps({"tipo_documento": "CPF"}).encode(),
        json.dumps({"tipo_documento": "PASSAPORTE", "imagem_base64": "@@"}).encode(),
    ],
)
@pytest.mark.parametrize("caminho", ["/v1/extracoes", "/v1/extracoes/assincronas"])
def test_401_antes_da_validacao_do_corpo(settings, servico, corpo, caminho) -> None:
    cabecalho = {"content-type": "application/json"}
    sem_chave = montar_cliente(settings, servico, chave=None)
    _assert_401(sem_chave.post(caminho, content=corpo, headers=cabecalho), "CHAVE_API_AUSENTE")
    errada = montar_cliente(settings, servico, chave=CHAVE_ERRADA)
    _assert_401(errada.post(caminho, content=corpo, headers=cabecalho), "CHAVE_API_INVALIDA")
    # Com a chave certa, o mesmo corpo chega à validação: 400.
    certa = montar_cliente(settings, servico)
    assert certa.post(caminho, content=corpo, headers=cabecalho).status_code == 400


def test_401_antes_do_413(settings, repositorio, objetos) -> None:
    pequeno = settings.model_copy(update={"arquivo_max_bytes": 1000})
    servico = ServicoExtracao(pequeno, criar_esteira(pequeno), repositorio, objetos)
    enorme = {"tipo_documento": "CPF", "imagem_base64": "A" * 200_000}
    sem_chave = montar_cliente(pequeno, servico, chave=None)
    _assert_401(sem_chave.post("/v1/extracoes", json=enorme), "CHAVE_API_AUSENTE")
    errada = montar_cliente(pequeno, servico, chave=CHAVE_ERRADA)
    _assert_401(errada.post("/v1/extracoes", json=enorme), "CHAVE_API_INVALIDA")
    assert montar_cliente(pequeno, servico).post("/v1/extracoes", json=enorme).status_code == 413


def test_401_antes_do_413_sem_content_length(settings, repositorio, objetos) -> None:
    pequeno = settings.model_copy(update={"arquivo_max_bytes": 1000})
    servico = ServicoExtracao(pequeno, criar_esteira(pequeno), repositorio, objetos)
    sem_chave = montar_cliente(pequeno, servico, chave=None)
    partes = (b"x" * 1000 for _ in range(200))
    tipo = {"content-type": "application/json"}
    resposta = sem_chave.post("/v1/extracoes/assincronas", content=partes, headers=tipo)
    assert "content-length" not in resposta.request.headers
    _assert_401(resposta, "CHAVE_API_AUSENTE")


def test_middleware_recusa_sem_ler_o_corpo(settings) -> None:
    """Na recusa, nem o corpo é lido (`receive`) nem a rota é chamada."""

    async def receive():
        raise AssertionError("o corpo não pode ser lido antes da autenticação")

    async def rota(scope, receive, send):
        raise AssertionError("a requisição não pode chegar à rota")

    enviadas: list[dict] = []

    async def send(mensagem):
        enviadas.append(mensagem)

    middleware = AutenticacaoChaveApi(rota, settings)
    for cabecalhos in ([], [(b"x-api-key", CHAVE_ERRADA.encode())]):
        enviadas.clear()
        escopo = {
            "type": "http",
            "method": "POST",
            "path": "/v1/extracoes",
            "root_path": "",
            "query_string": b"",
            "headers": [(b"content-length", b"999999999"), *cabecalhos],
        }
        asyncio.run(middleware(escopo, receive, send))
        assert enviadas[0]["type"] == "http.response.start"
        assert enviadas[0]["status"] == 401


def test_rota_atras_de_root_path_continua_protegida(settings) -> None:
    chamadas: list[str] = []

    async def rota(scope, receive, send):
        chamadas.append(scope["path"])

    enviadas: list[dict] = []

    async def send(mensagem):
        enviadas.append(mensagem)

    async def receive():
        raise AssertionError

    middleware = AutenticacaoChaveApi(rota, settings)
    base = {"type": "http", "method": "GET", "root_path": "/api", "query_string": b""}
    asyncio.run(middleware({**base, "path": "/api/v1/extracoes/x", "headers": []}, receive, send))
    assert enviadas[0]["status"] == 401 and chamadas == []
    asyncio.run(middleware({**base, "path": "/api/health", "headers": []}, receive, send))
    assert chamadas == ["/api/health"]


@pytest.mark.parametrize("caminho", ["/health", "/openapi.json", "/docs"])
def test_health_e_documentacao_abertos(settings, servico, caminho) -> None:
    sem_chave = montar_cliente(settings, servico, chave=None)
    assert sem_chave.get(caminho).status_code == 200


def test_rota_desconhecida_tambem_exige_chave(settings, servico) -> None:
    sem_chave = montar_cliente(settings, servico, chave=None)
    _assert_401(sem_chave.get("/v2/qualquer"), "CHAVE_API_AUSENTE")
    assert montar_cliente(settings, servico).get("/v2/qualquer").status_code == 404


# --- Configuração ------------------------------------------------------------------------


def _log_ao_subir(config: Settings, servico: ServicoExtracao) -> str:
    app = criar_app(settings=config, servico=servico)
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    with TestClient(app):
        pass
    return buffer.getvalue()


def test_sem_chaves_configuradas_fecha_tudo(settings, servico) -> None:
    vazio = settings.model_copy(update={"api_chaves": {}})
    for chave, motivo in ((None, "CHAVE_API_AUSENTE"), (CHAVE_TESTE, "CHAVE_API_INVALIDA")):
        cliente = montar_cliente(vazio, servico, chave=chave)
        for metodo, caminho in ROTAS:
            _assert_401(_chamar(cliente, metodo, caminho), motivo)
        assert cliente.get("/health").status_code == 200
    assert "autenticacao_sem_chaves" in _log_ao_subir(vazio, servico)


def test_autenticacao_desligada(settings, servico, gravar, repositorio) -> None:
    desligada = settings.model_copy(update={"api_autenticacao": False})
    conteudo = imagem_png(503)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(53)))
    resposta = montar_cliente(desligada, servico, chave=None).post(
        "/v1/extracoes", json=_corpo(conteudo)
    )
    assert resposta.status_code == 200
    assert repositorio.obter(resposta.json()["id_processamento"]).sistema is None
    assert "autenticacao_desligada" in _log_ao_subir(desligada, servico)


def test_aviso_ao_subir_lista_so_os_nomes(dois_sistemas, servico) -> None:
    texto = _log_ao_subir(dois_sistemas, servico)
    [evento] = [json.loads(linha) for linha in texto.splitlines() if "autenticacao_ligada" in linha]
    assert evento["sistemas"] == sorted([SISTEMA_TESTE, SISTEMA_B])
    for segredo in (CHAVE_TESTE, CHAVE_B, hash_chave(CHAVE_TESTE), hash_chave(CHAVE_B)):
        assert segredo not in texto


def test_api_chaves_vem_do_ambiente_em_json(monkeypatch) -> None:
    monkeypatch.setenv("API_CHAVES", json.dumps({SISTEMA_B: hash_chave(CHAVE_B)}))
    config = Settings(_env_file=None)
    assert config.api_autenticacao is True
    assert [h.get_secret_value() for h in config.api_chaves[SISTEMA_B]] == [hash_chave(CHAVE_B)]
    assert hash_chave(CHAVE_B) not in repr(config)
    assert hash_chave(CHAVE_B) not in config.model_dump_json()


@pytest.mark.parametrize(
    ("chaves", "segredo"),
    [
        ({"rh": CHAVE_TESTE}, CHAVE_TESTE),  # a chave no lugar do hash
        ({"rh": "ab" * 31}, "ab" * 31),  # curto demais
        ({"rh com espaço": hash_chave(CHAVE_TESTE)}, hash_chave(CHAVE_TESTE)),
        ({hash_chave(CHAVE_TESTE) + "x": "rh"}, hash_chave(CHAVE_TESTE)),  # nome e valor trocados
        ({"a": hash_chave(CHAVE_TESTE), "b": hash_chave(CHAVE_TESTE)}, hash_chave(CHAVE_TESTE)),
        # Rotação: no máximo 2 hashes, nenhum repetido (nem no mesmo sistema), todos válidos.
        ({"a": [hash_chave("x"), hash_chave("y"), hash_chave("z")]}, hash_chave("z")),
        ({"a": [hash_chave(CHAVE_TESTE), hash_chave(CHAVE_TESTE)]}, hash_chave(CHAVE_TESTE)),
        ({"a": [hash_chave("x")], "b": [hash_chave("y"), hash_chave("x")]}, hash_chave("x")),
        ({"a": [hash_chave("x"), CHAVE_TESTE]}, CHAVE_TESTE),
        ({"a": []}, "sem-segredo-nesta-entrada"),
    ],
)
def test_api_chaves_invalida_nao_ecoa_o_valor(monkeypatch, chaves, segredo) -> None:
    monkeypatch.setenv("API_CHAVES", json.dumps(chaves))
    with pytest.raises(ValidationError) as erro:
        Settings(_env_file=None)
    assert segredo not in str(erro.value)
    assert "API_CHAVES" in str(erro.value)


def test_env_example_sem_chave_versionada() -> None:
    config = Settings(_env_file=RAIZ / ".env.example")
    assert config.api_autenticacao is True
    assert config.api_chaves == {}


# --- Isolamento entre sistemas -------------------------------------------------------------


def _sem_id(corpo: dict) -> dict:
    return {k: v for k, v in corpo.items() if k != "id_processamento"}


def test_consulta_de_outro_sistema_da_404(clientes, servico, gravar) -> None:
    cliente_a, cliente_b = clientes
    conteudo = imagem_png(504)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(54)))
    desconhecido = cliente_b.get(f"/v1/extracoes/{uuid.uuid4()}")
    assert desconhecido.status_code == 404

    # Na fila: o dono vê 202; o outro sistema, o mesmo 404 de id desconhecido.
    id_proc = cliente_a.post("/v1/extracoes/assincronas", json=_corpo(conteudo)).json()[
        "id_processamento"
    ]
    assert cliente_a.get(f"/v1/extracoes/{id_proc}").status_code == 202
    alheio = cliente_b.get(f"/v1/extracoes/{id_proc}")
    assert alheio.status_code == 404
    assert alheio.json()["id_processamento"] == id_proc
    assert _sem_id(alheio.json()) == _sem_id(desconhecido.json())
    assert set(alheio.headers) == set(desconhecido.headers)

    # Concluída pelo trabalhador (sem chave nenhuma): continua só do dono.
    _rodar_trabalhador(servico)
    assert cliente_a.get(f"/v1/extracoes/{id_proc}").status_code == 200
    alheio = cliente_b.get(f"/v1/extracoes/{id_proc}")
    assert alheio.status_code == 404
    assert _sem_id(alheio.json()) == _sem_id(desconhecido.json())

    # O mesmo vale para o resultado do modo síncrono.
    sincrono = cliente_a.post("/v1/extracoes", json=_corpo(imagem_png(505))).json()
    id_sincrono = sincrono["id_processamento"]
    assert cliente_a.get(f"/v1/extracoes/{id_sincrono}").json() == sincrono
    assert cliente_b.get(f"/v1/extracoes/{id_sincrono}").status_code == 404


def test_erro_da_fila_tambem_e_isolado(clientes, servico, objetos) -> None:
    cliente_a, cliente_b = clientes
    id_proc = cliente_a.post("/v1/extracoes/assincronas", json=_corpo(imagem_png(506))).json()[
        "id_processamento"
    ]
    objetos.apagar_prefixo(f"fila/{id_proc}")  # imagem sumiu: a fila guarda um 500
    _rodar_trabalhador(servico)
    assert cliente_a.get(f"/v1/extracoes/{id_proc}").status_code == 500
    assert cliente_b.get(f"/v1/extracoes/{id_proc}").status_code == 404


def test_cache_escopado_por_sistema(
    clientes, servico, gravar, repositorio, leituras_visuais
) -> None:
    cliente_a, cliente_b = clientes
    conteudo = imagem_png(507)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(57)))

    primeira_a = cliente_a.post("/v1/extracoes", json=_corpo(conteudo)).json()
    primeira_b = cliente_b.post("/v1/extracoes", json=_corpo(conteudo)).json()
    assert len(leituras_visuais) == 2  # o B não reaproveitou o resultado do A
    registro_b = repositorio.obter(primeira_b["id_processamento"])
    assert registro_b.origem_cache_id is None and registro_b.sistema == SISTEMA_B
    assert registro_b.chave_cache != repositorio.obter(primeira_a["id_processamento"]).chave_cache

    # Cada sistema reaproveita só o próprio resultado.
    segunda_a = cliente_a.post("/v1/extracoes", json=_corpo(conteudo)).json()
    segunda_b = cliente_b.post("/v1/extracoes", json=_corpo(conteudo)).json()
    assert len(leituras_visuais) == 2
    assert (
        repositorio.obter(segunda_a["id_processamento"]).origem_cache_id
        == (primeira_a["id_processamento"])
    )
    assert (
        repositorio.obter(segunda_b["id_processamento"]).origem_cache_id
        == (primeira_b["id_processamento"])
    )
    assert repositorio.obter(segunda_b["id_processamento"]).sistema == SISTEMA_B
    assert segunda_b["id_processamento"] not in {
        primeira_a["id_processamento"],
        segunda_a["id_processamento"],
    }

    # Modo assíncrono: o cache do A não conclui na hora a tarefa do B.
    outra = imagem_png(508)
    gravar(outra, gravacao_cpf(cpf_sintetico(58)))
    cliente_a.post("/v1/extracoes/assincronas", json=_corpo(outra))
    _rodar_trabalhador(servico)
    assert (
        cliente_a.post("/v1/extracoes/assincronas", json=_corpo(outra)).json()["situacao"]
        == "CONCLUIDA"
    )
    tarefa_b = cliente_b.post("/v1/extracoes/assincronas", json=_corpo(outra)).json()
    assert tarefa_b["situacao"] == "PENDENTE"


def test_cache_confere_o_dono_mesmo_com_a_chave_igual(servico, gravar, repositorio) -> None:
    """Segunda barreira: um registro de outro sistema nunca é devolvido pelo cache."""
    conteudo = imagem_png(509)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(59)))
    from app.api.contrato import RequisicaoExtracao

    requisicao = RequisicaoExtracao.model_validate(_corpo(conteudo))
    original = asyncio.run(servico.processar(requisicao, sistema=SISTEMA_TESTE))
    registro = repositorio.obter(original.id_processamento)
    with repositorio.sessoes.begin() as sessao:
        sessao.get(type(registro), registro.id).sistema = SISTEMA_B  # dono trocado no banco
    de_novo = asyncio.run(servico.processar(requisicao, sistema=SISTEMA_TESTE))
    assert not de_novo.do_cache


# --- Auditoria e logs ----------------------------------------------------------------------


def test_sistema_no_registro_na_tarefa_e_na_auditoria(
    clientes, servico, gravar, repositorio, objetos
) -> None:
    cliente_a, cliente_b = clientes
    conteudo = imagem_png(510)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(60)))

    id_a = cliente_a.post("/v1/extracoes", json=_corpo(conteudo)).json()["id_processamento"]
    registro = repositorio.obter(id_a)
    assert registro.sistema == SISTEMA_TESTE
    manifesto = json.loads(objetos.ler(f"{registro.prefixo_pacote}/{auditoria.ARQUIVO_AUDITORIA}"))
    assert manifesto["sistema"] == SISTEMA_TESTE

    id_b = cliente_b.post("/v1/extracoes/assincronas", json=_corpo(conteudo)).json()[
        "id_processamento"
    ]
    assert servico.fila.obter(id_b).sistema == SISTEMA_B
    _rodar_trabalhador(servico)
    registro = repositorio.obter(id_b)
    assert registro.sistema == SISTEMA_B
    manifesto = json.loads(objetos.ler(f"{registro.prefixo_pacote}/{auditoria.ARQUIVO_AUDITORIA}"))
    assert manifesto["sistema"] == SISTEMA_B


def test_sistema_nos_logs_sem_vazar_chave_nem_hash(
    dois_sistemas, servico, gravar, monkeypatch
) -> None:
    app = criar_app(settings=dois_sistemas, servico=servico)
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    respostas = []
    conteudo = imagem_png(511)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(61)))
    with TestClient(app, raise_server_exceptions=False) as cliente:
        for semente, chave in enumerate((CHAVE_TESTE, CHAVE_B, CHAVE_ERRADA, None)):
            cabecalho = {"X-API-Key": chave} if chave else {}
            respostas.append(
                cliente.post("/v1/extracoes", json=_corpo(conteudo), headers=cabecalho)
            )
            # Imagem nova por sistema: entra na fila (sem cache) e passa pelo trabalhador.
            fila = _corpo(imagem_png(520 + semente))
            respostas.append(
                cliente.post("/v1/extracoes/assincronas", json=fila, headers=cabecalho)
            )
            respostas.append(cliente.get(f"/v1/extracoes/{uuid.uuid4()}", headers=cabecalho))
        _rodar_trabalhador(servico)

        async def explode(*args, **kwargs):
            raise RuntimeError("falha sintética")

        monkeypatch.setattr(servico, "processar", explode)
        respostas.append(
            cliente.post("/v1/extracoes", json=_corpo(conteudo), headers={"X-API-Key": CHAVE_TESTE})
        )
    assert [r.status_code for r in respostas][:6] == [200, 202, 404, 200, 202, 404]
    assert respostas[-1].status_code == 500

    texto = buffer.getvalue()
    eventos = [json.loads(linha) for linha in texto.splitlines() if linha.startswith("{")]
    concluidas = {e.get("sistema") for e in eventos if e["event"] == "extracao_concluida"}
    assert {SISTEMA_TESTE, SISTEMA_B} <= concluidas
    assert {e.get("sistema") for e in eventos if e["event"] == "tarefa_processada"} == {
        SISTEMA_TESTE,
        SISTEMA_B,
    }
    assert {e["motivo"] for e in eventos if e["event"] == "autenticacao_recusada"} == {
        "CHAVE_API_AUSENTE",
        "CHAVE_API_INVALIDA",
    }
    [interno] = [e for e in eventos if e["event"] == "erro_interno"]
    assert interno["sistema"] == SISTEMA_TESTE

    tudo = texto + "".join(r.text + json.dumps(dict(r.headers)) for r in respostas)
    for segredo in (CHAVE_TESTE, CHAVE_B, CHAVE_ERRADA):
        assert segredo not in tudo
        assert hash_chave(segredo) not in tudo


# --- CLI -----------------------------------------------------------------------------------


def _chave_impressa(saida: str) -> str:
    [chave] = [
        linha.strip()
        for linha in saida.splitlines()
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", linha.strip())
    ]
    return chave


def test_cli_gera_chave_que_autentica(capsys, monkeypatch, settings, servico, gravar) -> None:
    assert chave_api.main(["gerar", "--sistema", "rh-portal"]) == 0
    saida = capsys.readouterr().out
    chave = _chave_impressa(saida)
    assert saida.count(chave) == 1  # mostrada uma única vez
    [linha] = [linha.strip() for linha in saida.splitlines() if linha.strip().startswith("API_")]
    valor = linha.split("=", 1)[1]
    assert json.loads(valor) == {"rh-portal": hash_chave(chave)}
    assert f'"rh-portal": "{hash_chave(chave)}"' in saida

    monkeypatch.setenv("API_CHAVES", valor)
    config = Settings(_env_file=None, **settings.model_dump(exclude={"api_chaves"}))
    conteudo = imagem_png(512)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(62)))
    resposta = montar_cliente(config, servico, chave=chave).post(
        "/v1/extracoes", json=_corpo(conteudo)
    )
    assert resposta.status_code == 200
    assert montar_cliente(config, servico).post("/v1/extracoes", json={}).status_code == 401


def test_cli_gera_chaves_diferentes_e_recusa_nome_invalido(capsys) -> None:
    chave_api.main(["gerar", "--sistema", "a"])
    primeira = _chave_impressa(capsys.readouterr().out)
    chave_api.main(["gerar", "--sistema", "a"])
    assert _chave_impressa(capsys.readouterr().out) != primeira
    assert chave_api.main(["gerar", "--sistema", "nome com espaço"]) == 2


def test_cli_local_cria_a_chave_uma_vez(tmp_path, capsys) -> None:
    env = tmp_path / ".env"
    shutil.copy(RAIZ / ".env.example", env)
    arquivo = tmp_path / ".chave-api-local"
    assert chave_api.main(["local", "--env", str(env), "--arquivo", str(arquivo)]) == 0
    saida = capsys.readouterr().out
    chave = arquivo.read_text().strip()
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    assert chave not in saida and hash_chave(chave) not in saida  # só diz onde está
    assert str(arquivo) in saida
    config = Settings(_env_file=env)
    assert {k: [h.get_secret_value() for h in v] for k, v in config.api_chaves.items()} == {
        "local": [hash_chave(chave)]
    }
    assert env.read_text().count("API_CHAVES=") == 1

    # Idempotente: com chave no .env, não mexe em nada.
    antes = env.read_text()
    assert chave_api.main(["local", "--env", str(env), "--arquivo", str(arquivo)]) == 0
    assert env.read_text() == antes
    assert arquivo.read_text().strip() == chave


def test_cli_local_acrescenta_a_variavel_e_recusa_json_invalido(tmp_path) -> None:
    env = tmp_path / ".env"
    env.write_text("LOG_LEVEL=INFO")  # .env antigo, sem API_CHAVES nem quebra de linha final
    arquivo = tmp_path / "chave"
    assert chave_api.main(["local", "--env", str(env), "--arquivo", str(arquivo)]) == 0
    linhas = env.read_text().splitlines()
    assert linhas[0] == "LOG_LEVEL=INFO" and linhas[1].startswith("API_CHAVES={")

    env.write_text("API_CHAVES=nao-e-json\n")
    assert chave_api.main(["local", "--env", str(env), "--arquivo", str(arquivo)]) == 2
    assert env.read_text() == "API_CHAVES=nao-e-json\n"
    assert chave_api.main(["local", "--env", str(tmp_path / "x"), "--arquivo", "y"]) == 2


# --- Rotação e revogação (decisão 162) e documentação protegida (decisão 163) ---------------

CHAVE_NOVA = "chave-sintetica-nova-do-sistema-teste-333333333"


def _com_chaves(settings: Settings, chaves: dict[str, object]) -> Settings:
    # Pela validação de verdade (o model_copy a pularia), como ao ler o API_CHAVES do .env.
    return Settings(
        _env_file=None, **{**settings.model_dump(exclude={"api_chaves"}), "api_chaves": chaves}
    )


def test_rotacao_duas_chaves_do_mesmo_sistema_veem_a_mesma_extracao(
    settings, servico, gravar
) -> None:
    rotacao = _com_chaves(
        settings, {SISTEMA_TESTE: [hash_chave(CHAVE_NOVA), hash_chave(CHAVE_TESTE)]}
    )
    antiga = montar_cliente(rotacao, servico, chave=CHAVE_TESTE)
    nova = montar_cliente(rotacao, servico, chave=CHAVE_NOVA)
    conteudo = imagem_png(531)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(63)))
    criada = antiga.post("/v1/extracoes", json=_corpo(conteudo))
    assert criada.status_code == 200
    id_proc = criada.json()["id_processamento"]
    # A chave nova autentica como o mesmo sistema e enxerga a extração criada com a antiga.
    assert nova.get(f"/v1/extracoes/{id_proc}").json() == criada.json()

    # Fim da rotação: sem o hash antigo, a chave antiga dá 401; a nova continua vendo tudo.
    depois = _com_chaves(settings, {SISTEMA_TESTE: hash_chave(CHAVE_NOVA)})
    _assert_401(
        montar_cliente(depois, servico, chave=CHAVE_TESTE).get(f"/v1/extracoes/{id_proc}"),
        "CHAVE_API_INVALIDA",
    )
    assert (
        montar_cliente(depois, servico, chave=CHAVE_NOVA).get(f"/v1/extracoes/{id_proc}").json()
        == criada.json()
    )


def test_identificar_compara_todos_os_hashes() -> None:
    from app.api.autenticacao import identificar

    chaves = {
        "a": (SecretStr(hash_chave("ka1")), SecretStr(hash_chave("ka2"))),
        "b": (SecretStr(hash_chave("kb")),),
    }
    assert identificar(b"ka1", chaves) == "a"
    assert identificar(b"ka2", chaves) == "a"
    assert identificar(b"kb", chaves) == "b"
    assert identificar(b"outra", chaves) is None


def test_documentacao_pode_exigir_a_chave(settings, servico) -> None:
    fechada = settings.model_copy(update={"api_documentacao_aberta": False})
    sem_chave = montar_cliente(fechada, servico, chave=None)
    for caminho in ("/openapi.json", "/docs", "/redoc"):
        _assert_401(sem_chave.get(caminho), "CHAVE_API_AUSENTE")
        assert montar_cliente(fechada, servico).get(caminho).status_code == 200
    assert sem_chave.get("/health").status_code == 200
    # Padrão: documentação aberta.
    assert montar_cliente(settings, servico, chave=None).get("/openapi.json").status_code == 200


def test_recusa_registra_a_rota_sem_query(settings, servico) -> None:
    cliente = montar_cliente(settings, servico, chave=None)  # criar_app reconfigura os logs
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    cliente.get("/v1/extracoes/abc?token=segredo")
    texto = buffer.getvalue()
    eventos = [json.loads(linha) for linha in texto.splitlines() if linha.strip()]
    [evento] = [e for e in eventos if e["event"] == "autenticacao_recusada"]
    assert evento["rota"] == "/v1/extracoes/abc"
    # O serviço não registra a query (o log do próprio cliente de teste, httpx, não conta).
    assert all("segredo" not in json.dumps(e) for e in eventos if e.get("logger") != "httpx2")


def _evento_de_recusa(cliente: TestClient, metodo: str, caminho: str) -> dict[str, Any]:
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    _assert_401(cliente.request(metodo, caminho), "CHAVE_API_AUSENTE")
    eventos = [json.loads(linha) for linha in buffer.getvalue().splitlines() if linha.strip()]
    [evento] = [e for e in eventos if e["event"] == "autenticacao_recusada"]
    return evento


def test_recusa_limita_a_rota_registrada(settings, servico) -> None:
    """One unauthenticated request cannot put an unbounded path into the log; the route
    prefix stays recognisable (decision 163)."""
    cliente = montar_cliente(settings, servico, chave=None)  # criar_app reconfigures the logs
    prefixo = "/v1/extracoes/9b1c2d3e-1234-4abc-8def-1234567890ab"
    evento = _evento_de_recusa(cliente, "GET", prefixo + "z" * 300)
    assert evento["rota"] == (prefixo + "z" * 300)[: TAMANHO_MAXIMO_LOG - 1] + "…"
    # At the bound, the path is logged whole.
    no_limite = prefixo + "z" * (TAMANHO_MAXIMO_LOG - len(prefixo))
    assert _evento_de_recusa(cliente, "GET", no_limite)["rota"] == no_limite


def test_recusa_limita_o_metodo_registrado(settings, servico) -> None:
    cliente = montar_cliente(settings, servico, chave=None)  # criar_app reconfigures the logs
    evento = _evento_de_recusa(cliente, "X" * 300, "/v1/extracoes")
    assert evento["metodo"] == "X" * (TAMANHO_MAXIMO_LOG - 1) + "…"
    assert evento["rota"] == "/v1/extracoes"


def test_cli_gerar_explica_a_rotacao(capsys) -> None:
    chave_api.main(["gerar", "--sistema", "erp"])
    saida = capsys.readouterr().out
    assert "sem queda" in saida and '"erp": ["<hash novo>", "<hash antigo>"]' in saida
