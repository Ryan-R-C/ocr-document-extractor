"""Logs estruturados com mascaramento de dados pessoais.

Duas camadas, aplicadas a todo evento (structlog e logging da biblioteca padrão):
1. Chaves sensíveis (nome, cpf, valor, texto_literal, imagem_base64…) têm o valor trocado.
2. Padrões no texto livre: CPF, CNPJ, datas e sequências longas de dígitos.

Nomes próprios em texto livre não têm padrão confiável: a regra é nunca colocar valores de
campo em mensagem; a camada 1 cobre o que vem como dado estruturado.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any, TextIO

import structlog

MASCARA = "***"

CHAVES_SENSIVEIS = frozenset(
    {
        "nome",
        "nomes",
        "cpf",
        "cnpj",
        "rg",
        "numero_rg",
        "valor",
        "valor_normalizado",
        "texto_literal",
        "rotulo_visto",
        "filiacao",
        "filiacao_linha_1",
        "filiacao_linha_2",
        "data_nascimento",
        "data_expedicao",
        "naturalidade",
        "imagem_base64",
        "campos",
        "palavras",
        "resposta_bruta",
        "body",
        "input",
    }
)

# Ids and hashes are kept whole and never reach the patterns, even where they hold a run of
# digits: a uuid not glued to a digit (`str(uuid.uuid4())`, in any letter case, also inside a
# path or right after a letter) and a word of 16 or more lowercase hex characters with at
# least one letter in it (sha256 and the like). A word made only of digits is not a hash,
# except the 8-character prompt, rule and configuration hashes in `versao_pipeline`, which
# can be all digits: right after "+prompt:" and before the next "+", right after "+regras:"
# and a short version such as "1.0-", or right after "+config:" at the end of a word. The
# version slot is bounded so it cannot carry a value.
_PROTEGIDOS = re.compile(
    r"(?<!\d)[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?!\d)"
    r"|(?<![0-9A-Za-z])(?=[0-9]*[a-f])[0-9a-f]{16,}(?![0-9A-Za-z])"
    r"|\+prompt:[0-9a-f]{8}(?=\+)"
    r"|\+regras:\d{1,3}(?:\.\d{1,3}){0,2}-[0-9a-f]{8}(?![0-9A-Za-z])"
    r"|\+config:[0-9a-f]{8}(?![0-9A-Za-z\-])"
)

# First pass, unchanged: values between word boundaries (`\b`).
_PADROES: tuple[re.Pattern[str], ...] = (
    # CNPJ (inclui alfanumérico) antes do CPF
    re.compile(r"\b[0-9A-Z]{2}\.?[0-9A-Z]{3}\.?[0-9A-Z]{3}/?[0-9A-Z]{4}-?\d{2}\b"),
    re.compile(r"\b\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}\b"),  # CPF (also space-separated)
    re.compile(r"\b\d{3}\.\d{5}\.\d{2}-\d\b"),  # PIS/NIT formatted (bare digits: below)
    re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b"),  # datas dd/mm/aaaa
    re.compile(r"\b\d{2} \d{2} \d{4}\b"),  # dates as "dd mm yyyy"
    re.compile(r"(?<![\d\-T:])\d{4}-\d{2}-\d{2}(?![T\d])"),  # datas ISO soltas (não timestamps)
    re.compile(r"\b\d{2}[. ]?\d{3}[. ]?\d{3}[- ]?[\dXx]\b"),  # RG com DV
    # Digit groups printed with spaces (CNS "700 0000 0000 0000", título "0000 0000 0000").
    re.compile(r"\b\d{3,4}(?: \d{4}){2,3}\b"),
    re.compile(
        r"(?<![0-9a-f\-])\d{7,}(?![0-9a-f\-])"
    ),  # sequências longas de dígitos (fora de hashes/uuids)
)

# Second pass, on what the first one left: the same values glued to a letter. Letters and
# `_` are word characters, so `\b` let "cpf104...", "/a01/02/2020" or "12/03/1990z" through;
# `(?<!\d)` and `(?!\d)` only take a digit next to the match for a longer number. Running it
# second keeps every match of the first pass whole: alone, it would read the "1" of "/v1/"
# in "/v1/12/03/1990" as the day and leave the year in clear.
_PADROES_COLADOS: tuple[re.Pattern[str], ...] = (
    # CNPJ, alphanumeric included, before the CPF. Fully formatted, its shape sets it apart
    # from a letter right next to it. Bare or partly formatted, an uppercase letter next to
    # it may belong to it ("CPF" before 11 digits is 14 such characters), so only a
    # character outside [0-9A-Z] ends it.
    re.compile(r"(?<!\d)[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-\d{2}(?!\d)"),
    re.compile(
        r"(?<![0-9A-Z])[0-9A-Z]{2}\.?[0-9A-Z]{3}\.?[0-9A-Z]{3}/?[0-9A-Z]{4}-?\d{2}(?![0-9A-Z])"
    ),
    re.compile(r"(?<!\d)\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}(?!\d)"),  # CPF (also with spaces)
    re.compile(r"(?<!\d)\d{3}\.\d{5}\.\d{2}-\d(?!\d)"),  # PIS/NIT formatted
    # Dates dd/mm/yyyy with the same separator twice. Mixed separators stay with the first
    # pass: in `versao_pipeline`, "regras:1.0-1234abcd" (rule-set version and hash) is not
    # a date.
    re.compile(r"(?<!\d)\d{1,2}([/.\-])\d{1,2}\1\d{2,4}(?!\d)"),
    re.compile(r"(?<!\d)\d{2} \d{2} \d{4}(?!\d)"),  # dates as "dd mm yyyy"
    re.compile(r"(?<!\d)\d{2}[. ]?\d{3}[. ]?\d{3}[- ]?[\dXx](?!\d)"),  # RG with check digit
    # Digit groups printed with spaces (CNS, título).
    re.compile(r"(?<!\d)\d{3,4}(?: \d{4}){2,3}(?!\d)"),
    # ISO dates and long digit runs: the first pass already accepts a letter next to them,
    # except a-f and "-" for long runs, which keeps short hashes such as the 8-character
    # prompt hash whole.
)


def _mascarar_trecho(texto: str) -> str:
    for padrao in (*_PADROES, *_PADROES_COLADOS):
        texto = padrao.sub(MASCARA, texto)
    return texto


def mascarar_texto(texto: str) -> str:
    """Masks CPF, CNPJ, dates, RG and long digit runs; ids and hashes stay as they are."""
    partes: list[str] = []
    inicio = 0
    for protegido in _PROTEGIDOS.finditer(texto):
        partes += [_mascarar_trecho(texto[inicio : protegido.start()]), protegido.group()]
        inicio = protegido.end()
    partes.append(_mascarar_trecho(texto[inicio:]))
    return "".join(partes)


# Ends a text cut by `limitar_texto`; counted within the limit.
MARCA_CORTE = "…"


def limitar_texto(texto: str, maximo: int) -> str:
    """At most `maximo` characters of a caller-supplied string, for a log field.

    Masks before cutting, so a cut through a CPF or a date cannot leave a fragment the
    patterns no longer recognise. A cut text ends in `MARCA_CORTE`.
    """
    if maximo < len(MARCA_CORTE):
        raise ValueError(f"maximo must be at least {len(MARCA_CORTE)}")
    texto = mascarar_texto(texto)
    if len(texto) <= maximo:
        return texto
    return texto[: maximo - len(MARCA_CORTE)] + MARCA_CORTE


def _mascarar(valor: Any, chave: str | None = None) -> Any:
    if chave is not None and chave.lower() in CHAVES_SENSIVEIS:
        return MASCARA if valor not in (None, "", [], {}) else valor
    if isinstance(valor, str):
        return mascarar_texto(valor)
    if isinstance(valor, Mapping):
        return {k: _mascarar(v, str(k)) for k, v in valor.items()}
    if isinstance(valor, list | tuple | set):
        return [_mascarar(v) for v in valor]
    return valor


def processador_mascaramento(
    _logger: Any, _metodo: str, evento: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for chave in list(evento.keys()):
        evento[chave] = _mascarar(evento[chave], chave if chave != "event" else None)
    return evento


def configurar_logs(nivel: str = "INFO", json: bool = True, stream: TextIO | None = None) -> None:
    """Configura structlog e o logging padrão (uvicorn, sqlalchemy…) com o mesmo mascaramento."""
    destino = stream or sys.stderr
    pre_cadeia: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.format_exc_info,
        processador_mascaramento,
        # O timestamp entra depois do mascaramento para não ser confundido com data.
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    renderizador: Any = (
        structlog.processors.JSONRenderer(ensure_ascii=False)
        if json
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[structlog.stdlib.ExtraAdder(), *pre_cadeia],
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderizador],
    )
    handler = logging.StreamHandler(destino)
    handler.setFormatter(formatter)
    raiz = logging.getLogger()
    raiz.handlers = [handler]
    raiz.setLevel(nivel.upper())
    for nome in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(nome).handlers = []
        logging.getLogger(nome).propagate = True

    structlog.configure(
        processors=[*pre_cadeia, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def obter_logger(nome: str | None = None) -> Any:
    return structlog.get_logger(nome)
