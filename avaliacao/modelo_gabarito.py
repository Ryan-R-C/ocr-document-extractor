"""Modelos em branco do gabarito, um CSV por subtipo, gerados da definição dos campos.

    uv run gabarito modelo --saida docs/modelo-gabarito

Cada CSV traz só as colunas do subtipo (fixas + `campo:<nome>`), separador `;` e UTF-8 com
BOM, para abrir direto no Excel em português. `campos.md` lista, por subtipo, cada campo,
se é crítico e como preencher. Os modelos nunca divergem do código porque saem de
`app/schemas/campos.py`; o importador (`importar-csv`) lê vários CSVs de uma vez.
"""

from __future__ import annotations

import csv
from pathlib import Path

from app.api.contrato import UF, Lado, Subtipo
from app.schemas.campos import (
    CAMPOS_DERIVADOS,
    SUBTIPOS_POR_TIPO,
    Deducao,
    DefinicaoCampo,
    Escrita,
    campos_do_subtipo,
)
from app.schemas.normalizacao import TipoValor

COLUNAS_FIXAS = ("arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade")
QUALIDADES = ("foto", "xerox", "print")

COMO_PREENCHER: dict[TipoValor, str] = {
    TipoValor.TEXTO: "como está impresso",
    TipoValor.CPF: "como está impresso (com ou sem pontuação)",
    TipoValor.CNPJ: "como está impresso (com ou sem pontuação)",
    TipoValor.DATA: "DD/MM/AAAA, como está impresso",
    TipoValor.DIGITOS: "os dígitos impressos",
    TipoValor.ALFANUMERICO: "como está impresso, com o dígito verificador (inclusive X)",
    TipoValor.UF: "sigla da UF (SP, RJ…)",
    TipoValor.CATEGORIA_CNH: "como está impressa (A, B, AB, ACC…)",
    TipoValor.VALIDADE: "DD/MM/AAAA, ou INDETERMINADA quando impressa assim",
    TipoValor.ORGAO_EMISSOR: "SIGLA/UF (ex.: SSP/SP), ou só a SIGLA se a UF não aparecer",
    TipoValor.SERIE_CTPS: "só os dígitos da série (o sufixo -UF do carimbo vai em uf_ctps)",
}

NOTA_DEDUCAO: dict[Deducao, str] = {
    Deducao.ORGAO: "sem campo próprio: vale o órgão impresso no cabeçalho ou na assinatura",
    Deducao.UF_DO_ORGAO_OU_ESTADO: "sem campo próprio: UF do órgão ou do 'Estado de …'",
    Deducao.SERIE_DO_CARIMBO: "no carimbo 'dígitos-UF'",
    Deducao.UF_DO_CARIMBO: "a UF do carimbo da série",
}


def subtipos() -> list[Subtipo]:
    return [s for s in Subtipo if s is not Subtipo.NAO_IDENTIFICADO]


def tipo_declarado(subtipo: Subtipo) -> str:
    return next(t.value for t, ss in SUBTIPOS_POR_TIPO.items() if subtipo in ss)


def colunas(subtipo: Subtipo) -> list[str]:
    return [*COLUNAS_FIXAS, *(f"campo:{d.nome}" for d in campos_do_subtipo(subtipo))]


def _linha_campo(d: DefinicaoCampo) -> str:
    notas = [COMO_PREENCHER[d.tipo_valor]]
    if d.deducao is not None:
        notas.append(NOTA_DEDUCAO[d.deducao])
    if d.escrita is Escrita.MANUSCRITO:
        notas.append("manuscrito")
    rotulos = ", ".join(d.rotulos) or "—"
    critico = "**sim**" if d.critico else "não"
    return f"| `{d.nome}` | {critico} | {rotulos} | {'; '.join(notas)} |"


def campos_md() -> str:
    linhas = [
        "# Campos por subtipo",
        "",
        "Gerado por `uv run gabarito modelo` a partir de `app/schemas/campos.py`: não edite à mão.",
        "",
        "Em todo campo: valor como está na imagem, `AUSENTE` (o campo não existe neste lado ou "
        "modelo) ou `ILEGIVEL` (existe, mas nem uma pessoa lê com certeza). Os críticos entram "
        "na meta de erro escapado e nunca ficam vazios.",
        "",
        "Valores das colunas fixas:",
        "",
        "| Coluna | Valores |",
        "|---|---|",
        "| `tipo_documento` | "
        + " · ".join(
            f"`{t.value}` ({', '.join(s.value for s in ss)})" for t, ss in SUBTIPOS_POR_TIPO.items()
        )
        + " |",
        "| `uf` | sigla da UF emissora ou `NAO_IDENTIFICADO` (normal no CPF); "
        + ", ".join(u.value for u in UF if u is not UF.NAO_IDENTIFICADO)
        + " |",
        "| `lado` | "
        + ", ".join(f"`{x.value}`" for x in Lado if x is not Lado.NAO_IDENTIFICADO)
        + " |",
        "| `qualidade` | " + ", ".join(f"`{q}`" for q in QUALIDADES) + " |",
    ]
    for subtipo in subtipos():
        linhas += [
            "",
            f"## {subtipo.value} (`{subtipo.value}.csv`, "
            f"tipo_documento `{tipo_declarado(subtipo)}`)",
            "",
            "| Campo | Crítico | Rótulos usuais | Como preencher |",
            "|---|---|---|---|",
            *(_linha_campo(d) for d in campos_do_subtipo(subtipo)),
        ]
        derivados = CAMPOS_DERIVADOS.get(subtipo, ())
        if derivados:
            nomes = ", ".join(f"`{d.nome}`" for d in derivados)
            linhas += ["", f"{nomes}: derivados do CPF pelo código; não entram no gabarito."]
    return "\n".join(linhas) + "\n"


def gerar(saida: Path) -> list[Path]:
    saida.mkdir(parents=True, exist_ok=True)
    gerados: list[Path] = []
    for subtipo in subtipos():
        caminho = saida / f"{subtipo.value}.csv"
        with caminho.open("w", encoding="utf-8-sig", newline="") as arquivo:
            csv.writer(arquivo, delimiter=";").writerow(colunas(subtipo))
        gerados.append(caminho)
    md = saida / "campos.md"
    md.write_text(campos_md(), encoding="utf-8")
    gerados.append(md)
    return gerados
