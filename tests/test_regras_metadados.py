"""Metadata of every rule in the rule set, checked as a whole.

CLAUDE.md: "Every rule has an id, version, validity period, source and tests at the
boundaries." `tests/test_regras.py` checks what each rule does at its boundaries; this file
checks what each rule declares, because the engine trusts that metadata without checking it:

- `referencia=DOCUMENTO` without `campo_data_referencia` fails the assert in
  `Regra.data_referencia` whenever the engine evaluates a rule with a validity period.
- A date-reference field that one of the rule's subtypes lacks is never read, so on every
  document of that subtype the rule is NAO_VERIFICAVEL (`motor._avaliar`).
- The engine does not pick one version of a rule: it runs every version whose subtypes hold
  the document's subtype and whose validity period holds the reference date. `vigente_em`
  is inclusive at both ends (pinned by `test_quatro_estados_de_vigencia`), so a version
  that ends on the day the next one starts shares that day with it, and both run on a
  document of that day. The boundary day must belong to exactly one version: the earlier
  version ends the day before the later one starts (`cnh.validade_teto`: 1998 up to
  2021-04-11, 2021 from 2021-04-12). Versions of one id are the same check over time, so
  this holds whatever their subtypes.
- The engine's input has exactly the fields of `campos_do_subtipo` (derived fields are
  built after it), so a name in `campos` that no subtype of the rule has is a wrong
  declaration.

`campos=()` is legitimate (check-digit rules and `datas.validas` walk the field definitions,
flag-only rules mark no field), so nothing here asserts against it. Only the metadata is
read; no rule function runs.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from datetime import date
from itertools import combinations

import pytest

from app.api.contrato import Subtipo
from app.regras.base import Avaliacao, Contexto, Referencia, Regra
from app.regras.conjuntos import REGRAS
from app.schemas.campos import definicao
from app.schemas.normalizacao import TipoValor

# `motor._versao` signs the set as "id@versao|id@versao|..." and the audit records a field
# with no rule under the pseudo-id "sem_regra" (no dot): an id is "<scope>.<name>" and
# neither the id nor the version carries a separator.
ID = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
VERSAO = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]*")
# Value types that `Contexto.data` reads as a date.
TIPOS_DATA = frozenset({TipoValor.DATA, TipoValor.VALIDADE})


def _nome(regra: Regra) -> str:
    return f"{regra.id}@{regra.versao}"


CONTAGEM = Counter((r.id, r.versao) for r in REGRAS)
VERSOES = [(a, b) for a, b in combinations(REGRAS, 2) if a.id == b.id]

por_regra = pytest.mark.parametrize("regra", REGRAS, ids=_nome)
por_par_de_versoes = pytest.mark.parametrize(
    ("a", "b"), VERSOES, ids=[f"{_nome(a)}+{b.versao}" for a, b in VERSOES]
)


def _dia_comum(a: Regra, b: Regra) -> date | None:
    """A day on which both rules run, or None when their validity periods are disjoint.

    When two periods intersect, the intersection holds the latest of their starts, or the
    earliest day of all when neither has a start. `vigente_em` then decides that day
    exactly as the engine does.
    """
    inicios = [d for d in (a.vigencia_inicio, b.vigencia_inicio) if d is not None]
    dia = max(inicios) if inicios else date.min
    return dia if a.vigente_em(dia) and b.vigente_em(dia) else None


# --- Each rule ------------------------------------------------------------------------------------


@por_regra
def test_id_and_version_are_well_formed(regra: Regra) -> None:
    assert ID.fullmatch(regra.id), f"id {regra.id!r} is not <scope>.<name>"
    assert VERSAO.fullmatch(regra.versao), f"versao {regra.versao!r}"


@por_regra
def test_id_and_version_pair_is_unique(regra: Regra) -> None:
    # The audit and VERSAO_REGRAS tell rules apart only by id@versao.
    assert CONTAGEM[(regra.id, regra.versao)] == 1, f"{_nome(regra)} is declared more than once"


@por_regra
def test_source_and_description_are_filled(regra: Regra) -> None:
    assert regra.fonte.strip(), "empty fonte"
    assert regra.descricao.strip(), "empty descricao"


@por_regra
def test_subtypes_are_identified_subtypes(regra: Regra) -> None:
    assert regra.subtipos, "no subtype: the rule never runs"
    assert all(isinstance(s, Subtipo) for s in regra.subtipos), regra.subtipos
    # NAO_IDENTIFICADO has no fields and fails extraction at the classification check.
    assert Subtipo.NAO_IDENTIFICADO not in regra.subtipos


@por_regra
def test_validity_period_does_not_end_before_it_starts(regra: Regra) -> None:
    # Both ends are inclusive: start == end is a one-day period.
    if regra.vigencia_inicio is not None and regra.vigencia_fim is not None:
        assert regra.vigencia_inicio <= regra.vigencia_fim, (
            f"vigencia_inicio {regra.vigencia_inicio} after vigencia_fim {regra.vigencia_fim}"
        )


@por_regra
def test_date_reference_field_comes_with_documento_reference_only(regra: Regra) -> None:
    if regra.referencia is Referencia.DOCUMENTO:
        assert regra.campo_data_referencia is not None, (
            "referencia DOCUMENTO without campo_data_referencia"
        )
    else:
        assert regra.campo_data_referencia is None, (
            f"campo_data_referencia {regra.campo_data_referencia!r} is ignored with "
            f"referencia {regra.referencia.value}"
        )


@por_regra
def test_date_reference_field_is_a_date_in_every_subtype(regra: Regra) -> None:
    campo = regra.campo_data_referencia
    if campo is None:
        return
    subtipos = sorted(regra.subtipos)
    sem_campo = [s.value for s in subtipos if definicao(s, campo) is None]
    assert not sem_campo, f"{campo} missing from {sem_campo}: always NAO_VERIFICAVEL there"
    tipos = {s.value: d.tipo_valor.value for s in subtipos if (d := definicao(s, campo))}
    assert set(tipos.values()) <= TIPOS_DATA, f"{campo} is not a date: {tipos}"


@por_regra
def test_fields_belong_to_a_subtype_of_the_rule(regra: Regra) -> None:
    sem_subtipo = [
        nome for nome in regra.campos if not any(definicao(s, nome) for s in regra.subtipos)
    ]
    assert not sem_subtipo, f"no subtype of the rule has {sem_subtipo}"


# --- Versions of one id ---------------------------------------------------------------------------


@por_par_de_versoes
def test_versions_of_one_id_read_the_same_reference_date(a: Regra, b: Regra) -> None:
    # Validity periods on different date axes can both hold for one document.
    assert (a.referencia, a.campo_data_referencia) == (b.referencia, b.campo_data_referencia)


@por_par_de_versoes
def test_versions_of_one_id_never_share_a_day(a: Regra, b: Regra) -> None:
    dia = _dia_comum(a, b)
    quando = "on every day before the first end" if dia == date.min else f"on {dia}"
    assert dia is None, f"{_nome(a)} and {_nome(b)} both run {quando}"


# --- The boundary day, on synthetic rules ---------------------------------------------------------


def _nada(ctx: Contexto) -> Iterator[Avaliacao]:
    yield from ()


def _versao(versao: str, inicio: date | None, fim: date | None) -> Regra:
    return Regra(
        id="teste.vigencia",
        versao=versao,
        descricao="synthetic",
        fonte="synthetic",
        subtipos=frozenset({Subtipo.CNH}),
        campos=(),
        funcao=_nada,
        vigencia_inicio=inicio,
        vigencia_fim=fim,
    )


@pytest.mark.parametrize(
    ("fim_anterior", "inicio_seguinte", "dia"),
    [
        (date(2021, 4, 11), date(2021, 4, 12), None),  # ends the day before: disjoint
        (date(2021, 4, 12), date(2021, 4, 12), date(2021, 4, 12)),  # same boundary day
        (date(2021, 4, 13), date(2021, 4, 12), date(2021, 4, 12)),  # one day of overlap
        (None, date(2021, 4, 12), date(2021, 4, 12)),  # earlier version never ends
        (date(2021, 4, 11), None, date.min),  # later version has no start
    ],
    ids=["day_before", "same_day", "day_after", "open_end", "open_start"],
)
def test_common_day_follows_the_inclusive_boundary(
    fim_anterior: date | None, inicio_seguinte: date | None, dia: date | None
) -> None:
    anterior = _versao("1", None, fim_anterior)
    seguinte = _versao("2", inicio_seguinte, None)
    assert _dia_comum(anterior, seguinte) == dia
    assert _dia_comum(seguinte, anterior) == dia
    if dia is not None:
        assert anterior.vigente_em(dia) and seguinte.vigente_em(dia)
