"""Comparação lado a lado de rodadas do avaliador (desenho do schema, modelos, esforço).

Uso: `uv run comparar saidas/avaliacoes/<a>/relatorio.json saidas/avaliacoes/<b>/relatorio.json`
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from avaliacao.relatorio import _brl, _ms, _num, _pct, ids_itens

LINHAS: list[tuple[str, Any]] = [
    ("Leitor visual", lambda r: r["execucao"].get("leitor_visual", "—")),
    ("Desenho", lambda r: r["execucao"].get("desenho", "—")),
    ("Raciocínio", lambda r: r["execucao"].get("raciocinio", "—")),
    ("Modo", lambda r: r["execucao"]["modo"]),
    ("Partição", lambda r: r["execucao"]["particao"]),
    ("Documentos", lambda r: str(r["metricas"]["geral"]["documentos"])),
    ("Subtipo correto", lambda r: _pct(r["metricas"]["geral"]["subtipo_correto"])),
    ("UF correta", lambda r: _pct(r["metricas"]["geral"].get("uf_correta"))),
    ("Lado correto", lambda r: _pct(r["metricas"]["geral"].get("lado_correto"))),
    ("Acurácia dos críticos", lambda r: _pct(r["metricas"]["geral"]["acuracia_criticos"])),
    ("Acurácia de todos os campos", lambda r: _pct(r["metricas"]["geral"]["acuracia"])),
    ("Erro escapado (esteira)", lambda r: _escapado(r["metricas"]["geral"])),
    (
        "Erro escapado (esteira): limite sup. 95% · status",
        lambda r: _limite(r["metricas"]["confianca"]["esteira"]["erro_escapado"]),
    ),
    (
        "Alucinações em críticos aprovados (esteira, com campo apagado)",
        lambda r: str(
            r["metricas"]["geral"]["alucinacoes_criticos_aprovados_incluindo_campo_apagado"]
        ),
    ),
    (
        "Erro escapado (medição)",
        lambda r: _pct(r["metricas"]["geral"]["medicao"]["taxa_erro_escapado"]),
    ),
    (
        "Alucinações em críticos (medição)",
        lambda r: str(r["metricas"]["geral"]["medicao"]["alucinacoes_criticos"]),
    ),
    ("Alucinações no campo apagado", lambda r: _campo_apagado(r["metricas"]["campo_apagado"])),
    ("Taxa de aprovação", lambda r: _pct(r["metricas"]["geral"]["taxa_aprovacao"])),
    ("Taxa de revisão", lambda r: _pct(r["metricas"]["geral"]["taxa_revisao"])),
    ("Taxa de 422", lambda r: _pct(r["metricas"]["geral"]["taxa_422"])),
    (
        "Taxa de ancoragem (antes da releitura)",
        lambda r: _pct(r["metricas"]["geral"]["segundo_leitor"]["taxa_ancoragem"]),
    ),
    (
        "Taxa de ancoragem efetiva (depois da releitura)",
        lambda r: _pct(r["metricas"]["geral"]["segundo_leitor"]["taxa_ancoragem_efetiva"]),
    ),
    ("Taxa de releitura (críticos lidos)", lambda r: _releitura(r["metricas"]["geral"])),
    ("Custo médio", lambda r: _brl(r["metricas"]["geral"]["custo_brl"]["media"])),
    ("Custo p95", lambda r: _brl(r["metricas"]["geral"]["custo_brl"]["p95"])),
    (
        "Latência total p50 / p95",
        lambda r: f"{_ms(_lat(r, 'total', 'p50'))} / {_ms(_lat(r, 'total', 'p95'))}",
    ),
    (
        "Latência da leitura visual p50 / p95",
        lambda r: f"{_ms(_lat(r, 'visual_total', 'p50'))} / {_ms(_lat(r, 'visual_total', 'p95'))}",
    ),
    (
        "Tokens de entrada (média por chamada)",
        lambda r: (
            " · ".join(
                f"{etapa} {_num(t['entrada_media'])}"
                for etapa, t in r["metricas"].get("tokens", {}).items()
            )
            or "—"
        ),
    ),
]


def _celula(texto: str) -> str:
    """A `|` inside a cell would add a column to the Markdown table."""
    return texto.replace("|", "\\|")


def _campo_apagado(ca: dict[str, Any]) -> str:
    """With no erased field read, 0 hallucinations means "not measured". A report from
    before the count has no `lidas` and keeps the bare number."""
    if "lidas" not in ca:
        return str(ca["alucinacoes"])
    lidas = f"lidas {ca['lidas']} de {ca['campos_apagados']}"
    return f"não medido ({lidas})" if ca["lidas"] == 0 else f"{ca['alucinacoes']} ({lidas})"


def _escapado(geral: dict[str, Any]) -> str:
    """Full pipeline: critical fields of `APROVADO` documents, as in the report's goals."""
    escapados, aprovados = geral["erros_escapados"], geral["criticos_aprovados"]
    return f"{_pct(geral['taxa_erro_escapado'])} ({escapados}/{aprovados})"


def _limite(conf: dict[str, Any]) -> str:
    return f"{_pct(conf['limite_superior_95'])} · {conf['status']}"


def _releitura(geral: dict[str, Any]) -> str:
    sl = geral["segundo_leitor"]
    return f"{_pct(sl['taxa_releitura'])} ({sl['releituras']}/{sl['criticos_lidos']})"


def _lat(relatorio: dict[str, Any], etapa: str, p: str) -> float | None:
    valor = relatorio["metricas"]["geral"]["latencia_ms"].get(etapa, {}).get(p)
    return float(valor) if valor is not None else None


def comparar(relatorios: list[dict[str, Any]]) -> str:
    nomes = [_celula(str(r["execucao"]["nome"])) for r in relatorios]
    linhas = [
        "# Comparação de rodadas",
        "",
        "| Métrica | " + " | ".join(nomes) + " |",
        "|---|" + "---|" * len(nomes),
    ]
    for titulo, extrair in LINHAS:
        valores = []
        for r in relatorios:
            try:
                valores.append(_celula(str(extrair(r))))
            except (KeyError, TypeError):
                valores.append("—")
        linhas.append(f"| {titulo} | " + " | ".join(valores) + " |")
    linhas += [
        "",
        "Esteira: críticos de documentos `APROVADO` pela esteira completa (OCR, ancoragem, "
        "releitura e regras). Medição: todo campo `LEGIVEL` do VLM principal aprovado direto, "
        "sem segundo leitor nem regras.",
    ]
    # A run without a partition can't be shown to use the same one as the others.
    particoes = {r["execucao"].get("particao") for r in relatorios}
    if len(particoes) > 1:
        linhas += ["", "> Atenção: as rodadas usam partições diferentes; não compare os números."]
    linhas += ["", _nota_itens(relatorios)]
    return "\n".join(linhas) + "\n"


def _nota_itens(relatorios: list[dict[str, Any]]) -> str:
    """Whether every run evaluated the same originals, each against the first, by count.

    "—" when any report predates `ids_itens`: its population is unknown.
    """
    conjuntos = [c for c in map(ids_itens, relatorios) if c is not None]
    if not conjuntos or len(conjuntos) < len(relatorios):
        return "Itens avaliados: —."
    primeiro, *outros = conjuntos
    nomes = [str(r["execucao"]["nome"]) for r in relatorios]
    diferencas = [
        f"{len(primeiro - c)} só em {nomes[0]}, {len(c - primeiro)} só em {nome}"
        for nome, c in zip(nomes[1:], outros, strict=True)
        if c != primeiro
    ]
    if not diferencas:
        return "Itens avaliados: mesmos itens em todas as rodadas."
    return f"> Atenção: itens diferentes: {'; '.join(diferencas)}; não compare os números."


def carregar(caminhos: list[Path]) -> list[dict[str, Any]]:
    return [json.loads(c.read_text(encoding="utf-8")) for c in caminhos]
