"""Invariante 6: schemas enviados ao VLM. Normalizadores. Configuração."""

from __future__ import annotations

import inspect
import re
import typing
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

import app.prompts
from app.api.contrato import TipoDocumento
from app.config import Settings, interpretar_duracao
from app.core import pipeline
from app.prompts import carregar, hash_prompts
from app.schemas import campos
from app.schemas.campos import schema_leitura
from app.schemas.normalizacao import TipoValor, equivalentes, normalizar

PROIBIDOS_NO_VALOR = {"pattern", "format", "enum", "const", "minLength", "maxLength"}
RACIOCINIO = ("raciocinio", "reasoning", "justificativa", "explicacao", "pensamento")
# The only properties allowed to be closed lists. Any other property is a value field: a new
# `enum` anywhere else fails until someone checks it against invariant 6.
LISTAS_FECHADAS = {
    "status",
    "subtipo",
    "tipo_documento_detectado",
    "uf",
    "lado",
    "qualidade_captura",
    "rotacao",
}
# `subtipo` of one `anyOf` variant: a one-value discriminator, checked across the variants.
DISCRIMINADOR = re.compile(r"/anyOf/\d+/properties/subtipo$")


def _percorrer(no: Any, caminho: str = ""):
    if isinstance(no, dict):
        yield caminho, no
        for chave, valor in no.items():
            yield from _percorrer(valor, f"{caminho}/{chave}")
    elif isinstance(no, list):
        for i, valor in enumerate(no):
            yield from _percorrer(valor, f"{caminho}/{i}")


def _construtores() -> list[tuple[str, Any]]:
    """Every `schema_*` function defined in `app.schemas.campos`, the module that builds what
    the pipeline sends to the VLM. A new schema there joins the sweep without editing this."""
    return [
        (nome, funcao)
        for nome, funcao in inspect.getmembers(campos, inspect.isfunction)
        if nome.startswith("schema_") and funcao.__module__ == campos.__name__
    ]


def _schemas() -> dict[str, dict[str, Any]]:
    """Each builder called with every value of its parameter (an enum), or with none."""
    saida: dict[str, dict[str, Any]] = {}
    for nome, funcao in _construtores():
        parametros = list(inspect.signature(funcao).parameters)
        if not parametros:
            saida[nome] = funcao()
            continue
        tipo = typing.get_type_hints(funcao).get(parametros[0])
        if len(parametros) > 1 or not (isinstance(tipo, type) and issubclass(tipo, Enum)):
            raise TypeError(f"{nome}: teach _schemas() how to enumerate its parameters")
        saida.update({f"{nome}[{valor.value}]": funcao(valor) for valor in tipo})
    return saida


SCHEMAS = _schemas()


def test_varredura_cobre_os_schemas_do_pipeline() -> None:
    """Every `schema_*` the pipeline uses to build a VLM request is a builder of the sweep."""
    usados = {n for n in vars(pipeline) if n.startswith("schema_")}
    assert usados, "the pipeline no longer imports schema builders by name: update the sweep"
    assert usados <= {nome for nome, _ in _construtores()}


@pytest.mark.parametrize("schema", SCHEMAS.values(), ids=SCHEMAS.keys())
def test_objetos_estritos(schema) -> None:
    for caminho, no in _percorrer(schema):
        if no.get("type") == "object":
            assert no.get("additionalProperties") is False, caminho
            assert set(no.get("required", [])) == set(no.get("properties", {})), caminho


@pytest.mark.parametrize("schema", SCHEMAS.values(), ids=SCHEMAS.keys())
def test_sem_restricao_nos_valores(schema) -> None:
    for caminho, no in _percorrer(schema):
        for nome, propriedade in no.get("properties", {}).items():
            if nome not in LISTAS_FECHADAS:
                assert not PROIBIDOS_NO_VALOR & set(propriedade), f"{caminho}/{nome}"


@pytest.mark.parametrize("schema", SCHEMAS.values(), ids=SCHEMAS.keys())
def test_listas_fechadas_tem_saida(schema) -> None:
    for caminho, no in _percorrer(schema):
        if "anyOf" in no:
            # A closed list split into variants: the one-value discriminators are its options.
            opcoes = [v.get("properties", {}).get("subtipo", {}).get("enum") for v in no["anyOf"]]
            assert all(o is not None and len(o) == 1 for o in opcoes), f"{caminho}: {opcoes}"
            assert ["NAO_IDENTIFICADO"] in opcoes, caminho
        if "enum" not in no:
            continue
        if caminho.endswith("/status"):
            assert {"ILEGIVEL", "AUSENTE"} <= set(no["enum"]), caminho
        elif DISCRIMINADOR.search(caminho):
            continue  # one option of the anyOf above, checked there
        else:
            assert "NAO_IDENTIFICADO" in no["enum"], caminho


@pytest.mark.parametrize("tipo", list(TipoDocumento))
def test_leitura_tem_variante_nao_identificado(tipo) -> None:
    variantes = schema_leitura(tipo)["properties"]["documento"]["anyOf"]
    assert ["NAO_IDENTIFICADO"] in [v["properties"]["subtipo"]["enum"] for v in variantes]


@pytest.mark.parametrize("schema", SCHEMAS.values(), ids=SCHEMAS.keys())
def test_sem_campo_de_raciocinio(schema) -> None:
    for caminho, no in _percorrer(schema):
        for nome in no.get("properties", {}):
            assert not any(r in nome.lower() for r in RACIOCINIO), f"{caminho}/{nome}"


# Every prompt file `carregar` can load, from the folder `hash_prompts` reads.
PROMPTS = sorted(p.stem for p in Path(app.prompts.__file__).parent.glob("*.md"))


def test_prompts_encontrados() -> None:
    assert PROMPTS, "no prompt found: the sweep below would check nothing"
    assert len(hash_prompts()) == 8


@pytest.mark.parametrize("nome", PROMPTS)
def test_prompts_sem_dados_realistas(nome) -> None:
    texto = carregar(nome)
    assert not re.search(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", texto)
    assert not re.search(r"\d{2}/\d{2}/\d{4}", texto)


@pytest.mark.parametrize(
    ("tipo", "entrada", "esperado"),
    [
        (TipoValor.CPF, "123.456.789-09", "12345678909"),
        (TipoValor.CPF, "123.456.789-0", None),
        (TipoValor.CPF, "123.456.789-O9", None),  # letra O não vira zero
        (TipoValor.DATA, "12/03/2015", "2015-03-12"),
        (TipoValor.DATA, "12/03/2O15", None),
        (TipoValor.DATA, "31/02/2015", None),
        (TipoValor.DATA, "12.03.2015", "2015-03-12"),
        (TipoValor.TEXTO, "  maria   da  silva ", "MARIA DA SILVA"),
        (TipoValor.UF, "sp", "SP"),
        (TipoValor.UF, "XX", None),
        (TipoValor.ALFANUMERICO, "12.345.678-X", "12345678X"),
        (TipoValor.CNPJ, "12.ABC.345/01DE-35", "12ABC34501DE35"),
        (TipoValor.CATEGORIA_CNH, "a b", "AB"),
        (TipoValor.CATEGORIA_CNH, "Z", None),
        (TipoValor.DIGITOS, "12 34", "1234"),
        (TipoValor.TEXTO, "MAR?A", None),
        (TipoValor.TEXTO, "   ", None),
        (TipoValor.TEXTO, "FLS°118/N°30762", "FLSº118/Nº30762"),  # grau × ordinal
        (TipoValor.UF, "Estado de São Paulo", "SP"),
        (TipoValor.UF, "rio grande do sul", "RS"),
        (TipoValor.ORGAO_EMISSOR, "SSP/SP", "SSP/SP"),
        (TipoValor.ORGAO_EMISSOR, "SSP-SP", "SSP/SP"),
        (TipoValor.ORGAO_EMISSOR, "SSP SP", "SSP/SP"),
        (TipoValor.ORGAO_EMISSOR, "SSPSP", "SSP/SP"),
        (TipoValor.ORGAO_EMISSOR, "IIRGD.SSP.SP", "SSP/SP"),
        (TipoValor.ORGAO_EMISSOR, "S.S.P./RJ", "SSP/RJ"),
        (TipoValor.ORGAO_EMISSOR, "SSP", "SSP"),
        (TipoValor.ORGAO_EMISSOR, "Secretaria da Segurança Pública", "SSP"),
        (TipoValor.ORGAO_EMISSOR, "SESP", "SESP"),  # termina em "SP", mas não é SSP + UF
        (TipoValor.ORGAO_EMISSOR, "DETRAN", "DETRAN"),
        (TipoValor.SERIE_CTPS, "04217", "04217"),
        (TipoValor.SERIE_CTPS, "04217-SP", "04217"),  # o sufixo do carimbo é a UF
        (TipoValor.SERIE_CTPS, "04217-XX", None),
        (TipoValor.SERIE_CTPS, "0035A", None),
        # Only ASCII digits: full-width and Arabic-Indic digits are never kept nor converted.
        (TipoValor.CPF, "\uff11\uff12\uff13.456.789-09", None),
        (TipoValor.CPF, "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660\u0669", None),
        (TipoValor.DATA, "\uff11\uff12/03/2015", None),
        (TipoValor.DIGITOS, "12\uff13\uff14", None),
        (TipoValor.CNPJ, "12.ABC.345/01DE-\uff13\uff15", None),
        (TipoValor.SERIE_CTPS, "\uff10\uff14217-SP", None),
    ],
)
def test_normalizacao(tipo, entrada, esperado) -> None:
    assert normalizar(tipo, entrada) == esperado


def test_orgao_com_e_sem_uf_sao_equivalentes() -> None:
    o = TipoValor.ORGAO_EMISSOR
    assert equivalentes(o, "SSP", "SSP/SP") and equivalentes(o, "SSP/SP", "SSP")
    assert not equivalentes(o, "SSP/RJ", "SSP/SP")
    assert not equivalentes(o, "DETRAN", "SSP/SP")
    assert not equivalentes(o, None, "SSP")
    # Fora do órgão, só igualdade exata.
    assert not equivalentes(TipoValor.TEXTO, "SSP", "SSP/SP")


def test_ttl() -> None:
    oito, trinta = interpretar_duracao("8h"), interpretar_duracao("30d")
    assert oito is not None and oito.total_seconds() == 8 * 3600
    assert trinta is not None and trinta.days == 30
    assert interpretar_duracao("null") is None
    assert interpretar_duracao(None) is None
    with pytest.raises(ValueError):
        interpretar_duracao("8 horas")
    with pytest.raises(ValueError):
        interpretar_duracao("0h")


def test_artefatos_ttl_aceita_so_valores_do_plano(monkeypatch) -> None:
    for valor, esperado in (("8h", 8), ("16h", 16)):
        monkeypatch.setenv("ARTEFATOS_TTL", valor)
        s = Settings(_env_file=None)
        assert s.ttl_artefatos is not None
        assert s.ttl_artefatos.total_seconds() == esperado * 3600
    monkeypatch.setenv("ARTEFATOS_TTL", "null")
    assert Settings(_env_file=None).ttl_artefatos is None
    monkeypatch.setenv("ARTEFATOS_TTL", "24h")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_configuracao_por_ambiente(monkeypatch) -> None:
    monkeypatch.setenv("PRECOS_MODELOS", '{"m": {"entrada": 1, "saida": 2}}')
    monkeypatch.setenv("PROVIDER_LIMITES", '{"openai": {"concorrencia": 3}}')
    monkeypatch.setenv("PROVIDER_FALLBACK", "")
    monkeypatch.setenv("HTTP_STATUS_FALHA_EXTRACAO", "400")
    s = Settings(_env_file=None)
    assert s.precos_modelos["m"].saida == 2
    assert s.limite_provider("openai").concorrencia == 3
    assert s.limite_provider("outro").concorrencia == 8
    assert s.provider_fallback is None
    assert s.http_status_falha_extracao == 400
    monkeypatch.setenv("HTTP_STATUS_FALHA_EXTRACAO", "500")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_env_example_cobre_a_configuracao() -> None:
    exemplo = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    declaradas = {
        linha.split("=", 1)[0].lstrip("# ").strip()
        for linha in exemplo.splitlines()
        if "=" in linha and linha.lstrip("# ").split("=", 1)[0].strip().isupper()
    }
    esperadas = {nome.upper() for nome in Settings.model_fields}
    assert esperadas <= declaradas, esperadas - declaradas
