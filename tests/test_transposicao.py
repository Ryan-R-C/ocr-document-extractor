"""Two adjacent digits swapped by the VLM must never be confirmed by the OCR.

A transposed digit pair is the most plausible silent misread of a number: every digit is
still there, only two of them changed places. The classic OCR reads the document
correctly, so anchoring must not accept the VLM's transposed value, in any critical field
that holds digits. Without anchoring there is no approval (invariant 1).
"""

from __future__ import annotations

import pytest

from app.api.contrato import StatusLeitura, Subtipo
from app.config import Settings
from app.core.ancoragem import ParametrosAncoragem, StatusAncoragem, ancorar_campo
from app.providers.interfaces import Caixa, CampoLido, LeituraTexto, MetricasChamada, Palavra
from app.schemas.campos import CAMPOS_POR_SUBTIPO, DefinicaoCampo
from app.schemas.normalizacao import TipoValor
from tests.conftest import b64, cpf_sintetico, gravacao_cpf, imagem_png

# A synthetic value per value type, printed the way a document would print it.
VALORES: dict[TipoValor, str] = {
    TipoValor.CPF: "123.456.789-09",
    TipoValor.DATA: "12/03/1985",
    TipoValor.VALIDADE: "24/05/2031",
    TipoValor.DIGITOS: "4710382956",
    TipoValor.ALFANUMERICO: "12.345.678-9",
    TipoValor.SERIE_CTPS: "04217",
    TipoValor.CNPJ: "12.345.678/0001-95",
}

CAMPOS = [
    (subtipo, d)
    for subtipo, definicoes in CAMPOS_POR_SUBTIPO.items()
    for d in definicoes
    if d.critico and d.tipo_valor in VALORES
]


def transposicoes(valor: str) -> list[str]:
    """Every value with two adjacent, different digits swapped."""
    resultado = []
    for i in range(len(valor) - 1):
        a, b = valor[i], valor[i + 1]
        if a.isdigit() and b.isdigit() and a != b:
            resultado.append(valor[:i] + b + a + valor[i + 2 :])
    return resultado


def _ocr(rotulo: str, valor: str) -> LeituraTexto:
    palavras = [Palavra(1, valor, Caixa(150, 100, 200, 24), 0.95)]
    if rotulo:
        palavras.insert(0, Palavra(0, rotulo, Caixa(20, 100, 120, 24), 0.95))
    return LeituraTexto(
        palavras=palavras,
        resposta_bruta={},
        metricas=MetricasChamada(provider="t", modelo="t", etapa="leitura_texto"),
    )


def test_every_critical_digit_field_is_covered() -> None:
    nomes = {d.nome for _, d in CAMPOS}
    assert {"cpf", "numero_rg", "data_nascimento", "numero_registro", "numero_ctps"} <= nomes


@pytest.mark.parametrize(
    ("subtipo", "definicao"), CAMPOS, ids=[f"{s.value}-{d.nome}" for s, d in CAMPOS]
)
def test_transposed_digits_are_never_anchored(subtipo: Subtipo, definicao: DefinicaoCampo) -> None:
    correto = VALORES[definicao.tipo_valor]
    rotulo = definicao.rotulos[0] if definicao.rotulos else ""
    leitura = _ocr(rotulo, correto)
    parametros = ParametrosAncoragem.de(Settings(_env_file=None), subtipo.value)

    # Control: the correct value, read by the VLM, anchors.
    certo = ancorar_campo(
        definicao, CampoLido(StatusLeitura.LEGIVEL, rotulo, correto), leitura, parametros
    )
    assert certo.status is StatusAncoragem.ANCORADO, certo.detalhe

    variantes = transposicoes(correto)
    assert variantes
    for trocado in variantes:
        resultado = ancorar_campo(
            definicao, CampoLido(StatusLeitura.LEGIVEL, rotulo, trocado), leitura, parametros
        )
        assert resultado.status is not StatusAncoragem.ANCORADO, (trocado, resultado.detalhe)


def test_transposed_cpf_is_never_approved_end_to_end(cliente, gravar) -> None:
    correto = cpf_sintetico(71)
    trocado = transposicoes(correto)[0]
    conteudo = imagem_png(571)
    # The VLM reads the transposed number; the OCR reads the correct one.
    leitura_texto = {
        "palavras": [
            {"id": 0, "texto": "CPF", "caixa": [20, 100, 40, 20]},
            {"id": 1, "texto": correto, "caixa": [70, 100, 160, 20]},
        ]
    }
    gravar(conteudo, gravacao_cpf(trocado, leitura_texto=leitura_texto))

    resposta = cliente.post(
        "/v1/extracoes", json={"tipo_documento": "CPF", "imagem_base64": b64(conteudo)}
    )

    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    cpf = corpo["campos"]["cpf"]
    digitos_trocados = "".join(c for c in trocado if c.isdigit())
    # Never approved with the transposed value; at most it goes to human review.
    assert not (corpo["status"] == "APROVADO" and cpf["valor_normalizado"] == digitos_trocados)
    assert corpo["status"] == "REVISAO"
