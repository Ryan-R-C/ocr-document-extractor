"""Visual reader JSON interpretation: anything outside the schema is RespostaInvalida.

`app/schemas/respostas.py` is the boundary that keeps an out-of-schema provider answer from
turning into an accepted value (it becomes a provider failure instead). These tests pin that
boundary directly, independent of any provider adapter.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.api.contrato import UF, Lado, StatusLeitura, Subtipo, TipoDocumento
from app.providers.interfaces import ErroProvider, MetricasChamada, QualidadeCaptura, Rotacao
from app.schemas.respostas import (
    RespostaInvalida,
    interpretar_campo,
    interpretar_campos,
    interpretar_classificacao,
    interpretar_leitura,
)

METRICAS = MetricasChamada(provider="fake", modelo="modelo-teste", etapa="leitura_visual")
# Placeholder text only: no realistic personal data.
CAMPO = {"status": "LEGIVEL", "rotulo_visto": "CPF", "texto_literal": "000.000.000-00"}


def _classificacao(**extra: Any) -> dict[str, Any]:
    dados: dict[str, Any] = {
        "tipo_documento_detectado": "CPF",
        "uf": "SP",
        "lado": "FRENTE",
        "qualidade_captura": "FOTO",
        "rotacao": "0",
        "modelo_documento": "cartao",
    }
    dados.update(extra)
    return dados


def _leitura(**extra: Any) -> dict[str, Any]:
    return _classificacao(documento={"subtipo": "CPF_CARTAO", "campos": {"cpf": CAMPO}}, **extra)


def test_resposta_no_schema_e_interpretada() -> None:
    leitura = interpretar_leitura(_leitura(), {"bruta": True}, METRICAS)
    assert leitura.subtipo is Subtipo.CPF_CARTAO
    assert leitura.tipo_documento_detectado is TipoDocumento.CPF
    assert (leitura.uf, leitura.lado) == (UF.SP, Lado.FRENTE)
    assert leitura.qualidade_captura is QualidadeCaptura.FOTO
    assert leitura.rotacao is Rotacao.GRAUS_0
    assert leitura.campos["cpf"].status is StatusLeitura.LEGIVEL
    assert leitura.campos["cpf"].texto_literal == CAMPO["texto_literal"]
    assert leitura.resposta_bruta == {"bruta": True} and leitura.metricas is METRICAS


def test_resposta_invalida_e_falha_do_provider() -> None:
    # The pipeline treats it like any provider failure (502), never as a read value.
    assert issubclass(RespostaInvalida, ErroProvider)


@pytest.mark.parametrize(
    "campo",
    [
        "LEGIVEL",  # not an object
        None,
        {"rotulo_visto": "CPF", "texto_literal": "0"},  # no status
        {**CAMPO, "status": "LEGÍVEL"},  # outside the closed list
        {**CAMPO, "status": "legivel"},
        {**CAMPO, "texto_literal": 0},  # a number is not a transcription
        {**CAMPO, "texto_literal": None},
        {**CAMPO, "texto_literal": ["0"]},
        {**CAMPO, "rotulo_visto": None},
    ],
)
def test_campo_fora_do_schema(campo: Any) -> None:
    with pytest.raises(RespostaInvalida):
        interpretar_campo(campo, "cpf")


def test_campo_sem_rotulo_nem_texto_fica_vazio() -> None:
    lido = interpretar_campo({"status": "AUSENTE"}, "cpf")
    assert (lido.status, lido.rotulo_visto, lido.texto_literal) == (StatusLeitura.AUSENTE, "", "")


def test_campos_fora_do_subtipo_sao_descartados_e_os_que_faltam_ficam_de_fora() -> None:
    campos = interpretar_campos(
        {"cpf": CAMPO, "categoria": CAMPO, "inventado": CAMPO}, Subtipo.CPF_CARTAO
    )
    # Fields that do not belong to the subtype are dropped; missing ones are simply absent
    # (the decision turns them into ILEGIVEL, never AUSENTE).
    assert set(campos) == {"cpf"}


def test_campo_fora_do_subtipo_nao_e_nem_conferido() -> None:
    assert interpretar_campos({"inventado": "lixo"}, Subtipo.CPF_CARTAO) == {}


@pytest.mark.parametrize("campos", [None, [], "cpf", [CAMPO]])
def test_campos_precisa_ser_objeto(campos: Any) -> None:
    with pytest.raises(RespostaInvalida):
        interpretar_campos(campos, Subtipo.CPF_CARTAO)


@pytest.mark.parametrize(
    "dados",
    [
        _classificacao(),  # no documento
        _classificacao(documento=None),
        _classificacao(documento=[]),
        _classificacao(documento={"campos": {}}),  # no subtipo
        _classificacao(documento={"subtipo": "PASSAPORTE", "campos": {}}),
        _classificacao(documento={"subtipo": "CPF_CARTAO", "campos": None}),
        _leitura(uf="São Paulo"),
        _leitura(uf=None),
        _leitura(lado="frente"),
        _leitura(qualidade_captura="SCAN"),
        _leitura(rotacao=90),  # the schema asks for a string
        _leitura(rotacao="45"),
        _leitura(tipo_documento_detectado="PASSAPORTE"),
        _leitura(modelo_documento=None),
    ],
)
def test_leitura_fora_do_schema(dados: dict[str, Any]) -> None:
    with pytest.raises(RespostaInvalida):
        interpretar_leitura(dados, {}, METRICAS)


def test_campo_invalido_derruba_a_leitura_inteira() -> None:
    dados = _leitura()
    dados["documento"]["campos"]["cpf"] = {**CAMPO, "status": "TALVEZ"}
    with pytest.raises(RespostaInvalida):
        interpretar_leitura(dados, {}, METRICAS)


@pytest.mark.parametrize("tipo", [None, "NAO_IDENTIFICADO"])
def test_tipo_nao_identificado_vira_none(tipo: str | None) -> None:
    leitura = interpretar_leitura(_leitura(tipo_documento_detectado=tipo), {}, METRICAS)
    assert leitura.tipo_documento_detectado is None


def test_rotacao_ausente_e_zero_e_modelo_e_truncado() -> None:
    dados = _leitura(modelo_documento="x" * 500)
    del dados["rotacao"]
    leitura = interpretar_leitura(dados, {}, METRICAS)
    assert leitura.rotacao is Rotacao.GRAUS_0
    assert len(leitura.modelo_documento) == 120


def test_classificacao_das_duas_etapas() -> None:
    leitura = interpretar_classificacao(_classificacao(subtipo="CPF_CARTAO"), {}, METRICAS)
    assert leitura.subtipo is Subtipo.CPF_CARTAO and leitura.campos == {}
    with pytest.raises(RespostaInvalida):
        interpretar_classificacao(_classificacao(subtipo="cpf_cartao"), {}, METRICAS)
    with pytest.raises(RespostaInvalida):
        interpretar_classificacao(_classificacao(), {}, METRICAS)  # no subtipo
