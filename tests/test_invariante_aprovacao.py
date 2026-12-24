"""Invariant 1, pinned for every critical field of every subtype.

No critical field is approved without three conditions: a VLM read with LEGIVEL, anchoring
in the classic OCR and validation with no failure in the rule engine. A handwritten critical
field also needs two agreeing reads from different models (CLAUDE.md, invariant 1).

Each case runs the deterministic chain of `app/core/pipeline.py` on a synthetic document:
`preparar_campos`, `ancorar`, `planejar` and `votar`, `aplicar_releituras`, `motor.validar`
and `decidir`. In the base document every critical field meets all the conditions, and the
control case shows that it is approved. Every other case takes one condition away from one
field and checks that the field is blocked for that reason, so the document is never
APROVADO. A guard at the end runs scenarios of each subtype through the real pipeline, with
the fake providers, to keep this re-composed chain in step with it. Only synthetic values;
no provider is called.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, astuple, dataclass, replace
from datetime import date
from typing import Any, NamedTuple

import pytest

from app.api.contrato import (
    UF,
    Lado,
    RequisicaoExtracao,
    StatusDocumento,
    StatusLeitura,
    StatusValidacao,
    Subtipo,
)
from app.config import Settings
from app.core.ancoragem import ParametrosAncoragem, ancorar
from app.core.decisao import Decisao, aplicar_releituras, decidir, preparar_campos
from app.core.erros import FalhaExtracao
from app.core.pipeline import parametros_regras
from app.core.releitura import CampoParaReler, planejar, votar
from app.montagem import criar_esteira
from app.providers.fake.gravacoes import Gravacao
from app.providers.interfaces import (
    Caixa,
    CampoLido,
    LeituraTexto,
    LeituraVisual,
    MetricasChamada,
    Palavra,
    QualidadeCaptura,
    Releitura,
)
from app.regras import digitos, motor
from app.schemas import campos as mod_campos
from app.schemas.campos import (
    CAMPOS_POR_SUBTIPO,
    SUBTIPOS_POR_TIPO,
    Deducao,
    DefinicaoCampo,
    Escrita,
    Verificador,
    campos_do_subtipo,
    nomes_criticos,
)
from app.schemas.normalizacao import TipoValor
from tests.conftest import NOME_SINTETICO, b64, cpf_sintetico, imagem_png

SETTINGS = Settings(_env_file=None)
# Fixed processing date: what the rule engine says must not depend on the clock.
DATA_PROCESSAMENTO = date(2026, 12, 1)
MODELO_PRINCIPAL = "modelo-principal"
MODELO_ESCALADA = "modelo-escalada"


def _com_dv(verificador: Verificador, base: str) -> str:
    """`base` followed by the two check digits that make the number valid."""
    for sufixo in range(100):
        numero = f"{base}{sufixo:02d}"
        if digitos.verificar(verificador, numero):
            return numero
    raise AssertionError(f"no check digits for base {base}")


def _rg_sp(base: str) -> str:
    dv = digitos.dv_rg_sp(base)
    return f"{base[:2]}.{base[2:5]}.{base[5:]}-{dv}"


def _trocar_dv(texto: str) -> str:
    """The same number with its last check digit changed (it never passes the check)."""
    ultimo = texto[-1]
    return texto[:-1] + ("0" if ultimo == "X" else str((int(ultimo) + 1) % 10))


def _outro_valor(definicao: DefinicaoCampo, texto: str) -> str:
    """A different valid reading of the same field, used as the read that disagrees: another
    UF, or else the first digit (or, without digits, the first letter) changed."""
    if definicao.tipo_valor is TipoValor.UF:
        return "SP" if definicao.normalizar(texto) == "RJ" else "RJ"
    for i, c in enumerate(texto):
        if c.isdigit():
            return texto[:i] + str((int(c) + 1) % 10) + texto[i + 1 :]
    for i, c in enumerate(texto):
        if c.isalpha():
            return texto[:i] + ("A" if c == "Z" else chr(ord(c) + 1)) + texto[i + 1 :]
    raise AssertionError("value without digits or letters")


CPF = cpf_sintetico(41)
RG_SP = _rg_sp("41720583")
REGISTRO_CNH = _com_dv(Verificador.CNH, "047103829")

_RG = {
    "numero_rg": RG_SP,
    "orgao_emissor": "SSP/SP",
    "uf_emissao": "SP",
    "data_expedicao": "04/08/2015",
    "nome": NOME_SINTETICO,
    "data_nascimento": "12/03/1985",
}

# Each subtype as printed: the VLM transcribes it and the OCR reads it beside the label.
# Every critical field meets the rules; informative fields appear only when a rule on a
# critical field needs them.
DOCUMENTOS: dict[Subtipo, dict[str, str]] = {
    Subtipo.RG_ANTIGO: _RG,
    Subtipo.RG_2018_2022: {**_RG, "cpf": CPF},
    Subtipo.CIN: {
        "cpf": CPF,
        "nome": NOME_SINTETICO,
        "data_nascimento": "12/03/1985",
        "data_expedicao": "04/08/2024",
        "validade": "04/08/2034",  # 10 years: aged 39 at expedition
        "orgao_emissor": "SSP/SP",
        "uf_emissao": "SP",
    },
    Subtipo.CNH: {
        "nome": NOME_SINTETICO,
        "cpf": CPF,
        "data_nascimento": "12/03/1985",
        "numero_registro": REGISTRO_CNH,
        "validade": "10/05/2032",  # 10-year ceiling: aged 37 at issue
        "categoria": "AB",
        # Informative, but the validity ceiling is counted from it.
        "data_emissao": "10/05/2022",
    },
    Subtipo.CPF_CARTAO: {"cpf": CPF},
    Subtipo.CPF_COMPROVANTE: {"cpf": CPF},
    Subtipo.CPF_DIGITAL: {"cpf": CPF},
    Subtipo.CTPS_FISICA: {"numero_ctps": "4710382", "serie_ctps": "0421", "uf_ctps": "SP"},
    Subtipo.CTPS_DIGITAL: {"cpf": CPF},
}


class ValorInvalido(NamedTuple):
    valor: str
    # The blocking reason it must cause: a failure in the rule engine (validacao_*), or no
    # normalised value when the normaliser rejects it.
    razao: str


INVALIDO = "validacao_invalido"
SUSPEITO = "validacao_suspeito"
SEM_NORMALIZADO = "sem_valor_normalizado"

# A value per critical field that the deterministic code rejects. The VLM and the OCR both
# read it, so the read stays LEGIVEL and anchored and only the validation fails.
VALORES_INVALIDOS: dict[str, ValorInvalido] = {
    "cpf": ValorInvalido(_trocar_dv(CPF), INVALIDO),
    "numero_rg": ValorInvalido(_trocar_dv(RG_SP), INVALIDO),  # SP check digit
    "numero_registro": ValorInvalido(_trocar_dv(REGISTRO_CNH), INVALIDO),
    "data_nascimento": ValorInvalido("12/03/1885", INVALIDO),  # before the minimum year
    "data_expedicao": ValorInvalido("04/08/2030", INVALIDO),  # after the processing date
    "categoria": ValorInvalido("BC", INVALIDO),  # outside the closed list
    "numero_ctps": ValorInvalido("471", SUSPEITO),  # neither 7 digits nor the old 5 or 6
    "serie_ctps": ValorInvalido("04", SUSPEITO),  # neither 4 digits nor the old 3 to 5
    # No rule checks a UF field on its own: the normaliser rejects what is not a UF.
    "uf_emissao": ValorInvalido("XX", SEM_NORMALIZADO),
    "uf_ctps": ValorInvalido("XX", SEM_NORMALIZADO),
}
VALORES_INVALIDOS_POR_SUBTIPO: dict[tuple[Subtipo, str], ValorInvalido] = {
    # Issuing body of another UF than the one printed in uf_emissao.
    (Subtipo.RG_ANTIGO, "orgao_emissor"): ValorInvalido("SSP/RJ", SUSPEITO),
    (Subtipo.RG_2018_2022, "orgao_emissor"): ValorInvalido("SSP/RJ", SUSPEITO),
    # Indeterminate validity only for whoever was 60 or older at expedition.
    (Subtipo.CIN, "validade"): ValorInvalido("INDETERMINADA", INVALIDO),
    # Expires before the issue date.
    (Subtipo.CNH, "validade"): ValorInvalido("10/05/2021", INVALIDO),
}
# Critical fields that no transcribed value can make fail. They are still covered by the
# cases that force a failing result from the rule engine.
SEM_VALOR_INVALIDO: dict[tuple[Subtipo | None, str], str] = {
    (None, "nome"): "free text: any non-empty value normalises and no rule checks it",
    (Subtipo.CIN, "orgao_emissor"): "no CIN rule checks it (the UF coherence rule is RG-only)",
}

# A field the OCR can also anchor from another printed value (decision 135): the RG's UF is
# confirmed by the issuing body "SSP/SP". An OCR without the value lacks that source too.
FONTES_DA_DEDUCAO: dict[Deducao, tuple[str, ...]] = {
    Deducao.UF_DO_ORGAO_OU_ESTADO: ("orgao_emissor",),
}


def _valor_invalido(subtipo: Subtipo, nome: str) -> ValorInvalido | None:
    return VALORES_INVALIDOS_POR_SUBTIPO.get((subtipo, nome), VALORES_INVALIDOS.get(nome))


def _sem_valor_invalido(subtipo: Subtipo, nome: str) -> bool:
    return (subtipo, nome) in SEM_VALOR_INVALIDO or (None, nome) in SEM_VALOR_INVALIDO


CRITICOS = [(s, d) for s, definicoes in CAMPOS_POR_SUBTIPO.items() for d in definicoes if d.critico]
IMPRESSOS = [(s, d) for s, d in CRITICOS if d.escrita is Escrita.IMPRESSO]
COM_VALOR_INVALIDO = [(s, d) for s, d in IMPRESSOS if _valor_invalido(s, d.nome) is not None]


def _ids(casos: list[tuple[Subtipo, DefinicaoCampo]], sufixo: str = "") -> list[str]:
    return [f"{s.value}-{d.nome}{sufixo}" for s, d in casos]


# --- Scenario: one document as the VLM, the OCR and the escalation model saw it ------------


@dataclass(frozen=True)
class Cenario:
    subtipo: Subtipo
    vlm: dict[str, CampoLido]
    # Value the OCR read beside each field's printed label (None: only the label).
    ocr: dict[str, str | None]
    # Escalation re-read of one field: (field, read, model that read it).
    releitura: tuple[str, CampoLido, str] | None = None
    # Rule-engine result forced on one field: (field, status).
    validacao: tuple[str, StatusValidacao] | None = None


def _rotulo(subtipo: Subtipo, nome: str) -> str:
    definicao = mod_campos.definicao(subtipo, nome)
    assert definicao is not None and definicao.rotulos, nome
    return definicao.rotulos[0]


def _cenario(subtipo: Subtipo) -> Cenario:
    impresso = DOCUMENTOS[subtipo]
    return Cenario(
        subtipo,
        vlm={
            n: CampoLido(StatusLeitura.LEGIVEL, _rotulo(subtipo, n), v) for n, v in impresso.items()
        },
        ocr=dict(impresso),
    )


def _caixa_rotulo(linha: int) -> Caixa:
    return Caixa(20, 40 + 50 * linha, 220, 24)


def _caixa_valor(linha: int) -> Caixa:
    return Caixa(260, 40 + 50 * linha, 260, 24)


def _ocr(subtipo: Subtipo, valores: dict[str, str | None]) -> LeituraTexto:
    """One line per field: the label, and the value to its right on the same line."""
    palavras: list[Palavra] = []
    for linha, (nome, valor) in enumerate(valores.items()):
        palavras.append(Palavra(len(palavras), _rotulo(subtipo, nome), _caixa_rotulo(linha), 0.95))
        if valor is not None:
            palavras.append(Palavra(len(palavras), valor, _caixa_valor(linha), 0.95))
    return LeituraTexto(
        palavras=palavras,
        resposta_bruta={},
        metricas=MetricasChamada(provider="t", modelo="t", etapa="leitura_texto"),
    )


def _leitura_visual(c: Cenario) -> LeituraVisual:
    tipo = next(t for t, subtipos in SUBTIPOS_POR_TIPO.items() if c.subtipo in subtipos)
    return LeituraVisual(
        subtipo=c.subtipo,
        uf=UF.SP,
        lado=Lado.FRENTE,
        tipo_documento_detectado=tipo,
        qualidade_captura=QualidadeCaptura.FOTO,
        campos=c.vlm,
        resposta_bruta={},
        metricas=MetricasChamada(provider="t", modelo=MODELO_PRINCIPAL, etapa="leitura_visual"),
    )


def _decidir(
    c: Cenario, aprovar_nao_verificavel: bool = SETTINGS.aprovar_critico_nao_verificavel
) -> Decisao:
    """The pipeline's steps 4 to 6, in its order, with no provider call."""
    parametros = ParametrosAncoragem.de(SETTINGS, c.subtipo.value)
    leitura_texto = _ocr(c.subtipo, c.ocr)
    ancoragens = ancorar(campos_do_subtipo(c.subtipo), c.vlm, leitura_texto, parametros)
    preparados = preparar_campos(c.subtipo, c.vlm)

    releituras = {}
    if c.releitura is not None:
        nome, lido, modelo = c.releitura
        prep = preparados[nome]
        para_reler = CampoParaReler(
            prep.definicao, prep.status_leitura, prep.valor or "", c.vlm[nome].rotulo_visto
        )
        plano = planejar({nome: para_reler}, ancoragens, {})
        assert nome in plano, "the pipeline would not re-read this field"
        releituras[nome] = votar(
            para_reler,
            plano[nome],
            ancoragens.get(nome),
            Releitura(lido, {}, MetricasChamada(provider="t", modelo=modelo, etapa="releitura")),
            leitura_texto,
            parametros,
            MODELO_PRINCIPAL,
        )
        preparados = aplicar_releituras(preparados, releituras)

    validacao = motor.validar(
        c.subtipo,
        {n: p.entrada_regra() for n, p in preparados.items()},
        data_processamento=DATA_PROCESSAMENTO,
        parametros=parametros_regras(SETTINGS),
        uf_leitura=UF.SP,
    )
    if c.validacao is not None:
        nome, status = c.validacao
        validacao = replace(validacao, por_campo={**validacao.por_campo, nome: status})

    return decidir(
        _leitura_visual(c),
        preparados,
        ancoragens,
        releituras,
        validacao,
        aprovar_nao_verificavel,
        critico_ausente_422=SETTINGS.critico_ausente == "422",
    )


def _razoes(c: Cenario, nome: str, **opcoes: bool) -> list[str]:
    """Why the field is not approved: the decision's reasons, or the codes of the 422."""
    try:
        decisao = _decidir(c, **opcoes)
    except FalhaExtracao as falha:
        # 422: the document is rejected, so nothing in it is approved.
        return [m.codigo.value for m in falha.motivos if m.campo in (nome, None)]
    razoes = decisao.bloqueios[nome]
    if razoes:
        assert decisao.status is StatusDocumento.REVISAO
    return razoes


def _assert_aprovado(c: Cenario, nome: str) -> None:
    decisao = _decidir(c)
    assert decisao.bloqueios[nome] == []
    assert decisao.status is StatusDocumento.APROVADO, decisao.bloqueios


# --- The base documents ------------------------------------------------------------------


def test_every_subtype_with_critical_fields_has_a_document() -> None:
    for subtipo in CAMPOS_POR_SUBTIPO:
        criticos = {d.nome for d in campos_do_subtipo(subtipo) if d.critico}
        if criticos:
            assert criticos <= DOCUMENTOS[subtipo].keys(), subtipo


def test_every_critical_field_has_a_failing_value_or_a_reason_why_not() -> None:
    for subtipo, d in IMPRESSOS:
        tem_valor = _valor_invalido(subtipo, d.nome) is not None
        assert tem_valor != _sem_valor_invalido(subtipo, d.nome), f"{subtipo}-{d.nome}"


@pytest.mark.parametrize(("subtipo", "definicao"), IMPRESSOS, ids=_ids(IMPRESSOS, "-aprovado"))
def test_control_all_three_conditions_approve(subtipo: Subtipo, definicao: DefinicaoCampo) -> None:
    _assert_aprovado(_cenario(subtipo), definicao.nome)


# --- One condition removed at a time ----------------------------------------------------


def _com_leitura(status: StatusLeitura) -> Callable[[Cenario, str], Cenario]:
    """The VLM marks the field with another status (whatever text it also wrote)."""

    def remover(c: Cenario, nome: str) -> Cenario:
        return replace(c, vlm={**c.vlm, nome: replace(c.vlm[nome], status=status)})

    return remover


def _sem_ancora(c: Cenario, nome: str) -> Cenario:
    """The OCR sees the label but not the value (nor any other source of it)."""
    definicao = mod_campos.definicao(c.subtipo, nome)
    assert definicao is not None
    fontes = FONTES_DA_DEDUCAO.get(definicao.deducao, ()) if definicao.deducao else ()
    sem = {n: None for n in (nome, *fontes) if n in c.ocr}
    return replace(c, ocr={**c.ocr, **sem})


def _sem_ancora_releitura_sem_ocr(c: Cenario, nome: str) -> Cenario:
    """Not anchored, and the escalation model (another model) reads the same value: two of
    three reads agree, but without the OCR among them."""
    mesma = CampoLido(StatusLeitura.LEGIVEL, c.vlm[nome].rotulo_visto, c.vlm[nome].texto_literal)
    return replace(_sem_ancora(c, nome), releitura=(nome, mesma, MODELO_ESCALADA))


def _com_validacao(status: StatusValidacao) -> Callable[[Cenario, str], Cenario]:
    """The rule engine reports this result for the field (any rule, any value)."""

    def remover(c: Cenario, nome: str) -> Cenario:
        return replace(c, validacao=(nome, status))

    return remover


Remocao = tuple[Callable[[Cenario, str], Cenario], frozenset[str]]

# Without its value, the OCR may still hold a value one character away (the CIN's validity
# is the expedition date ten years on): PARCIAL, which blocks just the same.
SEM_ANCORA = frozenset({"ancoragem_nao_ancorado", "ancoragem_parcial"})

# Each removal and the blocking reasons that may follow from it (one is enough). A critical
# ILEGIVEL field is a 422; a critical AUSENTE field is REVISAO, or the 422 LADO_SEM_DADOS
# when it is the subtype's only critical field.
REMOCOES: dict[str, Remocao] = {
    "leitura_parcial": (_com_leitura(StatusLeitura.PARCIAL), frozenset({"leitura_parcial"})),
    "leitura_ilegivel": (
        _com_leitura(StatusLeitura.ILEGIVEL),
        frozenset({"CAMPO_CRITICO_ILEGIVEL"}),
    ),
    "leitura_ausente": (
        _com_leitura(StatusLeitura.AUSENTE),
        frozenset({"leitura_ausente", "LADO_SEM_DADOS"}),
    ),
    "sem_ancora": (_sem_ancora, SEM_ANCORA),
    "sem_ancora_releitura_sem_ocr": (_sem_ancora_releitura_sem_ocr, SEM_ANCORA),
    **{
        f"validacao_{s.value.lower()}": (_com_validacao(s), frozenset({f"validacao_{s.lower()}"}))
        for s in StatusValidacao
        if s is not StatusValidacao.VALIDO
    },
}

CASOS_REMOCAO = [(s, d, r) for s, d in IMPRESSOS for r in REMOCOES]


@pytest.mark.parametrize(
    ("subtipo", "definicao", "remocao"),
    CASOS_REMOCAO,
    ids=[f"{s.value}-{d.nome}-{r}" for s, d, r in CASOS_REMOCAO],
)
def test_one_condition_removed_is_never_approved(
    subtipo: Subtipo, definicao: DefinicaoCampo, remocao: str
) -> None:
    remover, esperadas = REMOCOES[remocao]
    razoes = _razoes(remover(_cenario(subtipo), definicao.nome), definicao.nome)
    assert esperadas & set(razoes), razoes


def _com_valor_invalido(c: Cenario, nome: str) -> Cenario:
    """The VLM and the OCR both read the field's failing value."""
    invalido = _valor_invalido(c.subtipo, nome)
    assert invalido is not None
    lido = replace(c.vlm[nome], texto_literal=invalido.valor)
    return replace(c, vlm={**c.vlm, nome: lido}, ocr={**c.ocr, nome: invalido.valor})


@pytest.mark.parametrize(
    ("subtipo", "definicao"), COM_VALOR_INVALIDO, ids=_ids(COM_VALOR_INVALIDO, "-valor_invalido")
)
@pytest.mark.parametrize("aprovar_nao_verificavel", [False, True], ids=["padrao", "nv_liberado"])
def test_value_that_fails_validation_is_never_approved(
    subtipo: Subtipo, definicao: DefinicaoCampo, aprovar_nao_verificavel: bool
) -> None:
    """The real rule engine on a real value that fails in the rule engine or is rejected by
    the normaliser. Either way the reason is never only NAO_VERIFICAVEL, so not even
    APROVAR_CRITICO_NAO_VERIFICAVEL lets it through."""
    invalido = _valor_invalido(subtipo, definicao.nome)
    assert invalido is not None
    c = _com_valor_invalido(_cenario(subtipo), definicao.nome)

    razoes = _razoes(c, definicao.nome, aprovar_nao_verificavel=aprovar_nao_verificavel)

    assert invalido.razao in razoes, razoes
    assert not any(r.startswith(("leitura_", "ancoragem_")) for r in razoes), razoes


# --- Handwritten critical fields --------------------------------------------------------
# No critical field is handwritten today (contracts in the paper CTPS are informative,
# decision 156). Each critical field is turned handwritten in turn, so that the rule holds
# for whichever field becomes one.


def _manuscrito(monkeypatch: pytest.MonkeyPatch, subtipo: Subtipo, nome: str) -> Cenario:
    definicoes = tuple(
        replace(d, escrita=Escrita.MANUSCRITO) if d.nome == nome else d
        for d in CAMPOS_POR_SUBTIPO[subtipo]
    )
    monkeypatch.setitem(CAMPOS_POR_SUBTIPO, subtipo, definicoes)
    c = _cenario(subtipo)
    # The classic OCR does not read handwriting.
    return replace(c, ocr={**c.ocr, nome: None})


def _releitura(c: Cenario, nome: str, texto: str, modelo: str) -> Cenario:
    lido = CampoLido(StatusLeitura.LEGIVEL, c.vlm[nome].rotulo_visto, texto)
    return replace(c, releitura=(nome, lido, modelo))


@pytest.mark.parametrize(
    ("subtipo", "definicao"), CRITICOS, ids=_ids(CRITICOS, "-manuscrito_dupla_leitura")
)
def test_control_handwritten_with_two_agreeing_models_approves(
    monkeypatch: pytest.MonkeyPatch, subtipo: Subtipo, definicao: DefinicaoCampo
) -> None:
    nome = definicao.nome
    c = _manuscrito(monkeypatch, subtipo, nome)
    _assert_aprovado(_releitura(c, nome, c.vlm[nome].texto_literal, MODELO_ESCALADA), nome)


def _leitura_unica(c: Cenario, nome: str) -> Cenario:
    return c


def _leituras_divergentes(c: Cenario, nome: str) -> Cenario:
    """Two valid readings that disagree (not an unreadable second read)."""
    definicao = mod_campos.definicao(c.subtipo, nome)
    assert definicao is not None
    texto = c.vlm[nome].texto_literal
    outro = _outro_valor(definicao, texto)
    assert definicao.normalizar(outro) not in (None, definicao.normalizar(texto)), outro
    return _releitura(c, nome, outro, MODELO_ESCALADA)


def _mesmo_modelo(c: Cenario, nome: str) -> Cenario:
    return _releitura(c, nome, c.vlm[nome].texto_literal, MODELO_PRINCIPAL)


def _dupla_leitura_validacao_invalida(c: Cenario, nome: str) -> Cenario:
    concordante = _releitura(c, nome, c.vlm[nome].texto_literal, MODELO_ESCALADA)
    return replace(concordante, validacao=(nome, StatusValidacao.INVALIDO))


def _dupla_leitura_vlm_parcial(c: Cenario, nome: str) -> Cenario:
    parcial = _com_leitura(StatusLeitura.PARCIAL)(c, nome)
    return _releitura(parcial, nome, c.vlm[nome].texto_literal, MODELO_ESCALADA)


REMOCOES_MANUSCRITO: dict[str, Remocao] = {
    "manuscrito_leitura_unica": (_leitura_unica, frozenset({"manuscrito_sem_dupla_leitura"})),
    "manuscrito_leituras_divergentes": (
        _leituras_divergentes,
        frozenset({"manuscrito_sem_dupla_leitura"}),
    ),
    "manuscrito_mesmo_modelo": (_mesmo_modelo, frozenset({"manuscrito_sem_dupla_leitura"})),
    # Two agreeing models replace the anchoring, never the other two conditions.
    "manuscrito_validacao_invalido": (
        _dupla_leitura_validacao_invalida,
        frozenset({"validacao_invalido"}),
    ),
    "manuscrito_leitura_parcial": (_dupla_leitura_vlm_parcial, frozenset({"leitura_parcial"})),
}

CASOS_MANUSCRITO = [(s, d, r) for s, d in CRITICOS for r in REMOCOES_MANUSCRITO]


@pytest.mark.parametrize(
    ("subtipo", "definicao", "remocao"),
    CASOS_MANUSCRITO,
    ids=[f"{s.value}-{d.nome}-{r}" for s, d, r in CASOS_MANUSCRITO],
)
def test_handwritten_without_two_agreeing_models_is_never_approved(
    monkeypatch: pytest.MonkeyPatch, subtipo: Subtipo, definicao: DefinicaoCampo, remocao: str
) -> None:
    remover, esperadas = REMOCOES_MANUSCRITO[remocao]
    c = _manuscrito(monkeypatch, subtipo, definicao.nome)
    razoes = _razoes(remover(c, definicao.nome), definicao.nome)
    assert esperadas & set(razoes), razoes


# --- The re-composed chain against the real pipeline --------------------------------------
# `_decidir` re-composes the steps of `Esteira._executar`. This guard runs a few scenarios
# per subtype through the real pipeline, with the fake providers replaying the scenario, and
# checks that both decide alike. If the pipeline changes the order or the inputs of a step,
# it fails here instead of leaving the cases above testing a stale copy.


def _releitura_corrige_com_ocr(c: Cenario, nome: str) -> Cenario:
    """The VLM misreads the field; the escalation model reads the printed value, which the
    OCR confirms. Two of three agree with the OCR among them, so the field is approved with
    the re-read's value."""
    definicao = mod_campos.definicao(c.subtipo, nome)
    assert definicao is not None
    certo = c.vlm[nome]
    errado = replace(certo, texto_literal=_outro_valor(definicao, certo.texto_literal))
    return replace(c, vlm={**c.vlm, nome: errado}, releitura=(nome, certo, MODELO_ESCALADA))


def _casos_esteira() -> list[Any]:
    casos = []
    for subtipo in DOCUMENTOS:
        c = _cenario(subtipo)
        nome = nomes_criticos(subtipo)[0]
        invalido = next(d.nome for s, d in COM_VALOR_INVALIDO if s is subtipo)
        for rotulo, cenario in (
            ("aprovado", c),
            (f"{nome}-sem_ancora", _sem_ancora(c, nome)),
            (f"{nome}-sem_ancora_releitura_sem_ocr", _sem_ancora_releitura_sem_ocr(c, nome)),
            (f"{nome}-releitura_corrige_com_ocr", _releitura_corrige_com_ocr(c, nome)),
            (f"{invalido}-valor_invalido", _com_valor_invalido(c, invalido)),
        ):
            casos.append(pytest.param(cenario, id=f"{subtipo.value}-{rotulo}"))
    return casos


def _gravacao(c: Cenario) -> Gravacao:
    """What the fake providers replay: the VLM's and the OCR's reads, a box per line for the
    crops, and the escalation model's re-read when the scenario has one."""
    leitura_visual = _leitura_visual(c)
    dados: dict[str, Any] = {
        "leitura_visual": {
            "tipo_documento_detectado": leitura_visual.tipo_documento_detectado,
            "subtipo": c.subtipo,
            "uf": leitura_visual.uf,
            "lado": leitura_visual.lado,
            "modelo": MODELO_PRINCIPAL,
            "campos": {n: asdict(lido) for n, lido in c.vlm.items()},
        },
        "leitura_texto": {
            "palavras": [
                {"id": p.id, "texto": p.texto, "caixa": astuple(p.caixa)}
                for p in _ocr(c.subtipo, c.ocr).palavras
            ]
        },
        "caixas": {n: astuple(_caixa_valor(linha)) for linha, n in enumerate(c.ocr)},
    }
    if c.releitura is not None:
        nome, lido, modelo = c.releitura
        dados["releituras"] = {nome: {**asdict(lido), "modelo": modelo}}
    return Gravacao.model_validate(dados)


def _valores(decisao: Decisao) -> dict[str, tuple[object, ...]]:
    """Each field's value and statuses. Not the motivos: the pipeline re-reads every critical
    field it cannot anchor, and the fake answers ILEGIVEL when the scenario recorded no
    re-read, which adds LEITURAS_DIVERGENTES; `_decidir` re-reads only what the scenario
    says. The blocks and the status are the same either way."""
    return {
        n: (f.valor, f.valor_normalizado, f.status_leitura, f.status_validacao)
        for n, f in decisao.campos.items()
    }


CASOS_ESTEIRA = _casos_esteira()


@pytest.mark.anyio
@pytest.mark.parametrize("c", CASOS_ESTEIRA)
async def test_recomposed_chain_decides_like_the_real_pipeline(
    settings: Settings, gravar: Callable[[bytes, Gravacao], str], c: Cenario
) -> None:
    config = settings.model_copy(update={"regras_data_processamento": DATA_PROCESSAMENTO})
    conteudo = imagem_png(700, tamanho=(800, 700))
    gravar(conteudo, _gravacao(c))
    tipo = _leitura_visual(c).tipo_documento_detectado
    assert tipo is not None

    resultado = await criar_esteira(config).processar(
        "id", RequisicaoExtracao(tipo_documento=tipo, imagem_base64=b64(conteudo))
    )

    real = resultado.rastro.decisao
    assert real is not None, resultado.falha
    recomposta = _decidir(c)
    assert real.status is recomposta.status
    assert real.bloqueios == recomposta.bloqueios
    assert _valores(real) == _valores(recomposta)
    if c.releitura is not None:
        assert resultado.rastro.releituras[c.releitura[0]].executada
