"""Invariante 10: CPF, nomes e datas nunca aparecem em log."""

from __future__ import annotations

import io
import json
import logging
import uuid

import pytest

from app.logs import configurar_logs, limitar_texto, mascarar_texto, obter_logger
from tests.conftest import (
    CABECALHO_TESTE,
    NOME_SINTETICO,
    b64,
    cpf_sintetico,
    gravacao_cpf,
    imagem_png,
    montar_cliente,
)

CPF = cpf_sintetico(42)
CPF_DIGITOS = CPF.replace(".", "").replace("-", "")


@pytest.fixture
def saida_log() -> io.StringIO:
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    return buffer


def _sem_dados_pessoais(texto: str) -> None:
    assert CPF not in texto
    assert CPF_DIGITOS not in texto
    assert NOME_SINTETICO not in texto
    for parte in NOME_SINTETICO.split():
        assert parte not in texto


@pytest.mark.parametrize(
    "texto",
    [
        f"cpf {CPF} lido",
        f"cpf {CPF_DIGITOS} lido",
        "nascido em 12/03/1990",
        "expedição 1990-03-12 registrada",
        "rg 12.345.678-X",
        "cnpj 12.ABC.345/01DE-35",
        "matrícula 12345678901234567890123456789012",
        # Printed with spaces instead of punctuation.
        f"cpf {CPF_DIGITOS[:3]} {CPF_DIGITOS[3:6]} {CPF_DIGITOS[6:9]} {CPF_DIGITOS[9:]} lido",
        "nascido em 12 03 1990",
        "rg 12 345 678 X",
        "pis 120.12345.67-8",
        "cns 700 0000 0000 0000",
        "título 0000 0000 0000",
    ],
)
def test_mascara_padroes(texto: str) -> None:
    mascarado = mascarar_texto(texto)
    assert not any(c.isdigit() for c in mascarado.split(" ", 1)[1].replace("***", "")), mascarado


def test_preserva_ids_e_hashes() -> None:
    texto = "id 9b1c2d3e-1234-4abc-8def-1234567890ab sha 0123456789abcdef0123456789abcdef"
    assert mascarar_texto(texto) == texto
    # A uuid whose last group is all digits is still an id, not a document number.
    texto = "id 0b9d2c1e-0000-4000-8000-123456789012"
    assert mascarar_texto(texto) == texto


def _espacado(digitos: str) -> str:
    return f"{digitos[:3]} {digitos[3:6]} {digitos[6:9]} {digitos[9:]}"


@pytest.mark.parametrize(
    ("antes", "valor", "depois"),
    [
        # A letter, or an underscore, right before or after the value: `\b` saw no boundary.
        ("/v1/xy", CPF, ""),
        ("/v1/xy", CPF_DIGITOS, ""),
        ("", CPF, "z"),
        ("", CPF_DIGITOS, "z"),
        ("cpf:", CPF_DIGITOS, ""),
        ("cpf", CPF_DIGITOS, ""),
        ("cpf", CPF, ""),
        ("CPF", CPF_DIGITOS, "X"),
        ("id_", CPF_DIGITOS, "_x"),
        ("ab", CPF_DIGITOS, "cd"),
        ("cpf", _espacado(CPF_DIGITOS), "lido"),
        ("/a", "01/02/2020", ""),
        ("em", "12/03/1990", ""),
        ("", "12/03/1990", "z"),
        ("data", "12.03.1990", "x"),
        ("data", "12-03-1990", "abc"),
        ("em", "12 03 1990", "x"),
        ("em", "1990-03-12", "z"),
        ("rg", "12.345.678-X", ""),
        ("rg", "12.345.678-9", "x"),
        ("rg", "12 345 678 X", ""),
        ("pis", "120.12345.67-8", ""),
        ("cns", "700 0000 0000 0000", "x"),
        ("titulo", "0000 0000 0000", ""),
        ("cnpj", "12.ABC.345/01DE-35", ""),
        ("CNPJ", "12.ABC.345/01DE-35", ""),
        # A digit glued to a letter just before the date must not take the day's place and
        # leave the year in clear ("/v1/12/03/1990" was masked whole before).
        ("/v1/", "12/03/1990", ""),
        ("v1.", "12.03.1990", ""),
        ("page1/", "12/03/1990", ""),
        ("/v1/", "12/03-1990", ""),
        ("/v1/", "2/10/93", "/x"),
    ],
)
def test_mascara_valor_colado_a_letra(antes: str, valor: str, depois: str) -> None:
    assert mascarar_texto(antes + valor + depois) == antes + "***" + depois


# uuid4 values whose digit runs look like an RG ("12345678-9" before a letter) or a CPF
# (11 digits after a letter), as `str(uuid.uuid4())` can produce.
UUIDS_COM_DIGITOS = [
    "12345678-9abc-4def-8123-a12345678901",
    "abcdef01-2345-4678-9012-345678901abc",
    "0b9d2c1e-1234-4abc-8def-123456789012",
    "12345678-1234-4567-8901-123456789012",
]


@pytest.mark.parametrize("id_", UUIDS_COM_DIGITOS)
@pytest.mark.parametrize("molde", ["{}", "/v1/extracoes/{}", "id{}", "{}z", "caso={}", "[{}]"])
def test_preserva_uuid_com_sequencias_de_digitos(id_: str, molde: str) -> None:
    assert str(uuid.UUID(id_)) == id_ and uuid.UUID(id_).version == 4
    texto = molde.format(id_)
    assert mascarar_texto(texto) == texto


# A 64-character hex hash holding runs of exactly 11, 9 and 14 digits.
HASH_COM_DIGITOS = "ab12345678901cd123456789ef12345678901234" + "f" * 24


@pytest.mark.parametrize(
    "texto",
    [
        f"sha {HASH_COM_DIGITOS}",
        f"sha256={HASH_COM_DIGITOS}",
        f"pacote/{HASH_COM_DIGITOS}/arquivo",
        # versao_pipeline: 8-character hashes after "prompt:", "regras:1.0-" and "config:".
        "0.1.0+openai:gpt-6.1-terra+prompt:1234abcd+schemas:0.6+regras:1.0-1234abcd",
        "0.1.0+openai:gpt-6.1-terra+prompt:1234567a+schemas:0.6+regras:1.0-12ab34cd",
        "0.1.0+fake:gpt-6.1-terra+prompt:1234abcd+regras:1.0-1234abcd+config:12345678",
        "modelo gpt-4o-2024-08-06",
    ],
)
def test_preserva_hashes_e_versoes(texto: str) -> None:
    assert len(HASH_COM_DIGITOS) == 64 and set(HASH_COM_DIGITOS) <= set("0123456789abcdef")
    assert mascarar_texto(texto) == texto


def test_preserva_versao_pipeline(settings) -> None:
    from app.core.versao import versao_pipeline

    versao = versao_pipeline(settings)
    assert mascarar_texto(versao) == versao


def test_preserva_versao_pipeline_com_hashes_so_de_digitos(settings, monkeypatch) -> None:
    """About 1 in 43 eight-character hex hashes is all digits; the prompt, rule and
    configuration hashes stay readable then too (a prompt or setting edit must not turn this
    file red)."""
    from app.core import versao as mod_versao

    monkeypatch.setattr(mod_versao, "hash_prompts", lambda: "12345678")
    monkeypatch.setattr(mod_versao, "VERSAO_REGRAS", "1.0-90123456")
    monkeypatch.setattr(mod_versao, "hash_configuracao", lambda _settings: "34567890")
    versao = mod_versao.versao_pipeline(settings)
    assert "+prompt:12345678+" in versao and "+regras:1.0-90123456+" in versao
    assert versao.endswith("+config:34567890")
    assert mascarar_texto(versao) == versao
    # Only right after those labels: the same digits elsewhere are still masked.
    assert mascarar_texto("prompt 12345678") == "prompt ***"
    assert mascarar_texto("x:12345678") == "x:***"
    assert mascarar_texto("config 34567890") == "config ***"


def test_protecao_de_hash_nao_abre_brecha_na_versao_nem_depois_do_prompt() -> None:
    """The protected slot is the real shape only: digits in a long "version" or an 8-digit
    value not followed by the next label of `versao_pipeline` are still masked."""
    cpf = "".join(c for c in CPF if c.isdigit())
    assert cpf not in mascarar_texto(f"+regras:{cpf}-00000000")
    assert "1990" not in mascarar_texto("+regras:12.03.1990-abcdef12")
    assert "12031990" not in mascarar_texto("x+prompt:12031990")
    assert "12345678" not in mascarar_texto("x+prompt:12345678-9")
    assert "12031990" not in mascarar_texto("x+config:120319901")
    assert "12031990" not in mascarar_texto("x+config:12031990-1")


def test_rota_recusada_com_cpf_colado_e_mascarada(settings, servico) -> None:
    """`rota` of `autenticacao_recusada` is caller-supplied: a CPF or a date glued to a letter
    in the path is masked, and an id in the path is kept."""
    cliente = montar_cliente(settings, servico, chave=None)  # criar_app reconfigures the logs
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    id_ = UUIDS_COM_DIGITOS[0]
    cliente.get(f"/v1/xy{CPF}/a01/02/2020/{id_}")
    [evento] = [e for e in _eventos(buffer) if e["event"] == "autenticacao_recusada"]
    assert evento["rota"] == f"/v1/xy***/a***/{id_}"
    _sem_dados_pessoais(buffer.getvalue())


def test_rota_recusada_com_data_depois_da_versao_e_mascarada(settings, servico) -> None:
    """In "/v1/12/03/1990" the "1" of "v1" must not pass for the day: the whole date goes."""
    cliente = montar_cliente(settings, servico, chave=None)  # criar_app reconfigures the logs
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    cliente.get("/v1/12/03/1990")
    [evento] = [e for e in _eventos(buffer) if e["event"] == "autenticacao_recusada"]
    assert evento["rota"] == "/v1/***"
    assert "1990" not in buffer.getvalue() and "12/03" not in buffer.getvalue()


def test_limitar_texto_nos_limites() -> None:
    assert limitar_texto("a" * 10, 10) == "a" * 10
    assert limitar_texto("a" * 11, 10) == "a" * 9 + "…"
    assert limitar_texto("", 10) == ""
    assert limitar_texto("ab", 1) == "…"


@pytest.mark.parametrize("maximo", [0, -1])
def test_limitar_texto_recusa_limite_abaixo_da_marca(maximo: int) -> None:
    with pytest.raises(ValueError):
        limitar_texto("abc", maximo)


def test_limitar_texto_mascara_antes_de_cortar() -> None:
    """A cut through a CPF must not leave a fragment the patterns no longer recognise."""
    texto = "/v1/" + CPF + "/resto"
    corte = len("/v1/") + 8  # inside the CPF
    limitado = limitar_texto(texto, corte)
    assert len(limitado) <= corte
    assert not any(c.isdigit() for c in limitado.replace("/v1/", "")), limitado


def test_chaves_sensiveis_e_texto_livre(saida_log: io.StringIO) -> None:
    log = obter_logger("teste")
    log.info(
        "leitura",
        nome=NOME_SINTETICO,
        cpf=CPF,
        campos={"cpf": {"valor": CPF, "texto_literal": CPF}},
        detalhe=f"valor {CPF} recebido",
        lista=[CPF_DIGITOS],
        id_processamento="9b1c2d3e-1234-4abc-8def-1234567890ab",
    )
    texto = saida_log.getvalue()
    _sem_dados_pessoais(texto)
    assert "9b1c2d3e-1234-4abc-8def-1234567890ab" in texto
    assert '"timestamp"' in texto  # o timestamp ISO não é confundido com data


def _eventos(saida_log: io.StringIO) -> list[dict]:
    return [json.loads(linha) for linha in saida_log.getvalue().splitlines() if linha]


def test_logging_padrao_tambem_mascara(saida_log: io.StringIO) -> None:
    logging.getLogger("uvicorn.error").error("falhou com %s", CPF)
    logging.getLogger("terceiro").warning("dados", extra={"nome": NOME_SINTETICO})
    _sem_dados_pessoais(saida_log.getvalue())
    # The events were written (masked), so the check above is not vacuous.
    eventos = {e["event"]: e for e in _eventos(saida_log)}
    assert eventos["falhou com ***"]["logger"] == "uvicorn.error"
    assert eventos["dados"]["nome"] == "***"


def test_excecao_com_dado_pessoal_mascara(saida_log: io.StringIO) -> None:
    log = obter_logger("teste")
    try:
        raise ValueError(f"cpf inválido {CPF}")
    except ValueError:
        log.exception("erro")
    _sem_dados_pessoais(saida_log.getvalue())
    [evento] = [e for e in _eventos(saida_log) if e["event"] == "erro"]
    assert "ValueError: cpf inválido ***" in evento["exception"]


def test_requisicao_completa_nao_vaza(settings, servico, gravar) -> None:
    from fastapi.testclient import TestClient

    from app.main import criar_app

    app = criar_app(settings=settings.model_copy(update={"log_level": "DEBUG"}), servico=servico)
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)
    cliente = TestClient(app, raise_server_exceptions=False, headers=CABECALHO_TESTE)

    conteudo = imagem_png(77)
    gravar(conteudo, gravacao_cpf(CPF, NOME_SINTETICO))
    ok = cliente.post(
        "/v1/extracoes",
        json={"tipo_documento": "CPF", "imagem_base64": b64(conteudo), "id_externo": "x"},
    )
    assert ok.status_code == 200
    assert ok.json()["campos"]["cpf"]["valor"] == CPF  # a resposta tem o dado; o log, não
    cliente.post("/v1/extracoes", json={"tipo_documento": CPF, "imagem_base64": b64(conteudo)})
    cliente.post("/v1/extracoes", json={"tipo_documento": "CPF", "imagem_base64": NOME_SINTETICO})

    texto = buffer.getvalue()
    assert "extracao_concluida" in texto
    _sem_dados_pessoais(texto)
