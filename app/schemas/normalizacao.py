"""Normalizadores determinísticos por tipo de valor.

Regras gerais:
- Nunca corrigem caracteres (O→0, I→1 etc.): isso é tolerância da ancoragem, não do valor.
- Qualquer `?` (caractere duvidoso) ou formato fora do esperado devolve None.
- Only ASCII digits (0-9) count as digits: without `re.ASCII`, the regex digit class also
  matches Unicode digits (full-width, Arabic-Indic), which would either leak into the
  normalised value or be silently converted by `int()`. Such a value returns None.
- Validade semântica (dígito verificador, coerência de datas) é do motor de regras.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from datetime import date
from enum import StrEnum

from app.api.contrato import UF


class TipoValor(StrEnum):
    TEXTO = "TEXTO"
    CPF = "CPF"
    CNPJ = "CNPJ"
    DATA = "DATA"
    DIGITOS = "DIGITOS"
    ALFANUMERICO = "ALFANUMERICO"
    UF = "UF"
    CATEGORIA_CNH = "CATEGORIA_CNH"
    # Data, ou validade indeterminada impressa por extenso (CIN de quem tem 60 anos ou mais).
    VALIDADE = "VALIDADE"
    # Órgão emissor canônico: SIGLA/UF (ou só SIGLA quando a UF não foi identificada).
    ORGAO_EMISSOR = "ORGAO_EMISSOR"
    # Série da CTPS física: só dígitos; o sufixo "-UF" do carimbo é a UF, não a série.
    SERIE_CTPS = "SERIE_CTPS"


_SEPARADORES_DOC = re.compile(r"[\s.\-/]")
_DATA = re.compile(r"^(\d{2})[/.\-](\d{2})[/.\-](\d{4})$", re.ASCII)
_UFS = {u.value for u in UF if u is not UF.NAO_IDENTIFICADO}


def _texto(valor: str) -> str | None:
    # Indicador ordinal (º) e sinal de grau (°) se confundem na impressão e na leitura.
    limpo = " ".join(unicodedata.normalize("NFC", valor).replace("°", "º").upper().split())
    return limpo or None


def _sem_acento(valor: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", valor.upper()) if not unicodedata.combining(c)
    )


def _sem_separadores(valor: str) -> str:
    return _SEPARADORES_DOC.sub("", valor.strip().upper())


def _cpf(valor: str) -> str | None:
    bruto = _sem_separadores(valor)
    return bruto if re.fullmatch(r"\d{11}", bruto, re.ASCII) else None


def _cnpj(valor: str) -> str | None:
    # Aceita o CNPJ alfanumérico (12 posições alfanuméricas + 2 dígitos verificadores).
    bruto = _sem_separadores(valor)
    return bruto if re.fullmatch(r"[0-9A-Z]{12}\d{2}", bruto, re.ASCII) else None


def _digitos(valor: str) -> str | None:
    bruto = _sem_separadores(valor)
    return bruto if re.fullmatch(r"\d+", bruto, re.ASCII) else None


def _alfanumerico(valor: str) -> str | None:
    bruto = _sem_separadores(valor)
    return bruto if re.fullmatch(r"[0-9A-Z]+", bruto) else None


def _data(valor: str) -> str | None:
    casamento = _DATA.match(valor.strip())
    if not casamento:
        return None
    dia, mes, ano = (int(g) for g in casamento.groups())
    try:
        return date(ano, mes, dia).isoformat()
    except ValueError:
        return None


INDETERMINADA = "INDETERMINADA"
_INDETERMINADA = re.compile(r"^INDETERMINAD[AO]$")


def _validade(valor: str) -> str | None:
    if _INDETERMINADA.match(valor.strip().upper()):
        return INDETERMINADA
    return _data(valor)


_UF_POR_NOME = {
    "ACRE": "AC", "ALAGOAS": "AL", "AMAPA": "AP", "AMAZONAS": "AM", "BAHIA": "BA",
    "CEARA": "CE", "DISTRITOFEDERAL": "DF", "ESPIRITOSANTO": "ES", "GOIAS": "GO",
    "MARANHAO": "MA", "MATOGROSSO": "MT", "MATOGROSSODOSUL": "MS", "MINASGERAIS": "MG",
    "PARA": "PA", "PARAIBA": "PB", "PARANA": "PR", "PERNAMBUCO": "PE", "PIAUI": "PI",
    "RIODEJANEIRO": "RJ", "RIOGRANDEDONORTE": "RN", "RIOGRANDEDOSUL": "RS",
    "RONDONIA": "RO", "RORAIMA": "RR", "SANTACATARINA": "SC", "SAOPAULO": "SP",
    "SERGIPE": "SE", "TOCANTINS": "TO",
}  # fmt: skip
_PREFIXO_ESTADO = re.compile(r"^ESTADOD[AEO]")


def _uf(valor: str) -> str | None:
    """Sigla, ou o nome do estado impresso por extenso ("ESTADO DE SÃO PAULO")."""
    bruto = valor.strip().upper()
    if bruto in _UFS:
        return bruto
    chave = _PREFIXO_ESTADO.sub("", re.sub(r"[^A-Z]", "", _sem_acento(bruto)))
    return _UF_POR_NOME.get(chave)


# Institutos de identificação que aparecem antes da secretaria ("IIRGD.SSP.SP").
_INSTITUTOS = frozenset({"IIRGD"})
# Siglas que podem vir coladas à UF ("SSPSP"); as mesmas da tabela de órgãos das regras.
SIGLAS_ORGAO = frozenset({"SSP"})
_SIGLAS_COLADAS = SIGLAS_ORGAO
_SSP_POR_EXTENSO = re.compile(r"SECRETARIAD[AE](ESTADODA)?SEGURANCAPUBLICA")


def _orgao_emissor(valor: str) -> str | None:
    """SIGLA/UF canônico: "SSP/SP", "SSP-SP", "SSP SP", "SSPSP" e "IIRGD.SSP.SP" → "SSP/SP".

    Sem UF identificada, só a sigla. Nome por extenso da secretaria de segurança vira SSP.
    Formato desconhecido fica como texto (a regra do órgão decide se é verificável).
    """
    # Letras soltas formam uma sigla só: "S.S.P./RJ" → SSP, RJ.
    texto = re.sub(r"\b([A-Z])\W+(?=[A-Z]\b)", r"\1", _sem_acento(valor))
    tokens = re.findall(r"[A-Z0-9]+", texto)
    if not tokens:
        return None
    if _SSP_POR_EXTENSO.search("".join(tokens)):
        return "SSP"
    uf: str | None = None
    if len(tokens) >= 2 and tokens[-1] in _UFS:
        uf, tokens = tokens[-1], tokens[:-1]
    elif len(tokens) == 1 and tokens[0][-2:] in _UFS and tokens[0][:-2] in _SIGLAS_COLADAS:
        uf, tokens = tokens[0][-2:], [tokens[0][:-2]]
    while len(tokens) > 1 and tokens[0] in _INSTITUTOS:
        tokens = tokens[1:]
    sigla = " ".join(tokens)
    return f"{sigla}/{uf}" if uf else sigla


def _serie_ctps(valor: str) -> str | None:
    casamento = re.fullmatch(r"(\d+)([A-Z]{2})?", _sem_separadores(valor), re.ASCII)
    if casamento is None or (casamento.group(2) and casamento.group(2) not in _UFS):
        return None
    return casamento.group(1)


def _categoria_cnh(valor: str) -> str | None:
    bruto = re.sub(r"\s", "", valor.upper())
    return bruto if re.fullmatch(r"[A-E]{1,2}|ACC", bruto) else None


NORMALIZADORES: dict[TipoValor, Callable[[str], str | None]] = {
    TipoValor.TEXTO: _texto,
    TipoValor.CPF: _cpf,
    TipoValor.CNPJ: _cnpj,
    TipoValor.DATA: _data,
    TipoValor.DIGITOS: _digitos,
    TipoValor.ALFANUMERICO: _alfanumerico,
    TipoValor.UF: _uf,
    TipoValor.CATEGORIA_CNH: _categoria_cnh,
    TipoValor.VALIDADE: _validade,
    TipoValor.ORGAO_EMISSOR: _orgao_emissor,
    TipoValor.SERIE_CTPS: _serie_ctps,
}


def normalizar(tipo: TipoValor, valor: str | None) -> str | None:
    if valor is None or "?" in valor or not valor.strip():
        return None
    return NORMALIZADORES[tipo](valor)


def equivalentes(tipo: TipoValor, a: str | None, b: str | None) -> bool:
    """Igualdade de valores já normalizados. Órgão emissor: a mesma sigla, com e sem a UF,
    conta como igual (a UF só entra quando foi identificada no documento)."""
    if a is None or b is None:
        return False
    if a == b:
        return True
    if tipo is TipoValor.ORGAO_EMISSOR and ("/" in a) != ("/" in b):
        return a.split("/")[0] == b.split("/")[0]
    return False
