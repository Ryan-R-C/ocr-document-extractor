"""Seção "Por que não aprovou" do relatório do avaliador e do rascunho do portão.

Lê só as chaves `nao_aprovados`, `motivos_bloqueio` e `ancoragem_detalhe` de
`metricas.calcular` (avaliacao/nao_aprovados.py). Fica fora de `relatorio.py` (que a chama
no fim do Markdown), como `relatorio_confianca.py`, e não importa a esteira: o portão só lê
os JSON. Só ids, nomes de campo, status e códigos.
"""

from __future__ import annotations

from typing import Any

CHAVES = ("nao_aprovados", "motivos_bloqueio", "ancoragem_detalhe")
INTRO = (
    "Lido do rastro da esteira, sem novas chamadas, nos documentos originais (sem as variantes "
    "do campo apagado). Bloqueios: as razões de `Decisao.bloqueios` de cada campo crítico (um "
    "campo pode ter mais de uma). Ancoragem: status · `detalhe` antes da releitura (→ efetiva, "
    "quando a releitura a muda). Validação: status · motivos · regras que não deram `VALIDO`. "
    "Releitura: `EXECUTADA` (disparo · concordância e leituras que concordaram), "
    "`NAO_EXECUTADA` (disparo · por que foi pulada) ou `NAO_DISPARADA` (`sem_leitura`: campo "
    "não lido; `sem_disparo`: lido, ancorado e sem dígito verificador inválido, o bloqueio "
    "vem das regras). Só ids, nomes de campo e códigos, nunca valores."
)
AVISO_HOLDOUT = (
    "> **Holdout:** estes motivos não servem para calibrar nada; a calibração usa a partição "
    "de ajuste."
)


def tem_chaves(m: dict[str, Any]) -> bool:
    return all(m.get(chave) is not None for chave in CHAVES)


def _pivo(
    fixas: list[str], colunas: list[str], fileiras: list[tuple[list[str], dict[str, int]]]
) -> list[str]:
    linhas = [
        "| " + " | ".join([*fixas, *colunas]) + " |",
        "|" + "---|" * (len(fixas) + len(colunas)),
    ]
    for valores, contagem in fileiras:
        celulas = [*valores, *(str(contagem.get(c, 0)) for c in colunas)]
        linhas.append("| " + " | ".join(celulas) + " |")
    return linhas


def _por_frequencia(total: dict[str, int]) -> list[str]:
    return sorted(total, key=lambda k: (-total[k], k))


def _celula_ancoragem(c: dict[str, Any]) -> str:
    texto = f"{c['ancoragem'] or '—'} · {c['ancoragem_detalhe'] or '—'}"
    if c["ancoragem_efetiva"] and c["ancoragem_efetiva"] != c["ancoragem"]:
        texto += f" → {c['ancoragem_efetiva']}"
    return texto


def _celula_validacao(c: dict[str, Any]) -> str:
    partes = [c["validacao"] or "—"]
    partes += [", ".join(x) for x in (c["motivos_validacao"], c["regras"]) if x]
    return " · ".join(partes)


def _celula_releitura(c: dict[str, Any]) -> str:
    partes = [c["releitura"]]
    if c["releitura_disparo"]:
        partes.append(c["releitura_disparo"])
    if c["releitura_resultado"]:
        concordantes = c["releitura_concordantes"]
        partes.append(
            c["releitura_resultado"] + (f" ({', '.join(concordantes)})" if concordantes else "")
        )
    return " · ".join(partes)


def _celula_motivos(d: dict[str, Any]) -> str:
    if d["campos"]:
        return ", ".join(c["campo"] for c in d["campos"])
    motivos = [f"{m['codigo']} ({m['campo']})" if m["campo"] else m["codigo"] for m in d["motivos"]]
    return ", ".join(motivos) or "—"


def linhas(m: dict[str, Any], nivel: str) -> list[str]:
    """Tabelas da seção "Por que não aprovou", também usadas no rascunho do portão: os dois
    agregados primeiro, depois cada documento e cada campo crítico que bloqueou."""
    mb, ad, docs = m["motivos_bloqueio"], m["ancoragem_detalhe"], m["nao_aprovados"]
    linhas = ["", f"{nivel} Motivos de bloqueio por campo crítico", ""]
    if not mb["por_campo"]:
        linhas.append("Nenhum campo crítico bloqueou documento em revisão.")
    else:
        linhas += [
            f"{mb['documentos_em_revisao']} documento(s) em revisão. Por campo crítico: quantos "
            "documentos ele bloqueou e quantas vezes cada motivo apareceu; na linha Total, os "
            "documentos em revisão.",
            "",
        ]
        fileiras = [
            ([campo, str(v["documentos"])], v["motivos"]) for campo, v in mb["por_campo"].items()
        ]
        fileiras.append((["**Total**", str(mb["documentos_em_revisao"])], mb["total"]))
        linhas += _pivo(["Campo", "Docs"], _por_frequencia(mb["total"]), fileiras)

    linhas += ["", f"{nivel} Detalhe da ancoragem dos críticos lidos", ""]
    if not ad["campos_criticos_lidos"]:
        linhas.append("Nenhum campo crítico impresso lido pelo VLM.")
    else:
        linhas += [
            "Campos críticos impressos lidos pelo VLM (`LEGIVEL` ou `PARCIAL`), em todos os "
            "desfechos, antes da releitura. `exato` e `deduzido:…` ancoram; os outros ficam "
            "`PARCIAL` ou `NAO_ANCORADO`.",
            "",
        ]
        fileiras = [(["geral", "—", str(ad["campos_criticos_lidos"])], ad["total"])]
        for dimensao, chave in (("subtipo", "por_subtipo"), ("campo", "por_campo")):
            fileiras += [
                ([dimensao, valor, str(sum(contagem.values()))], contagem)
                for valor, contagem in ad[chave].items()
            ]
        linhas += _pivo(["Grupo", "Valor", "Lidos"], _por_frequencia(ad["total"]), fileiras)

    linhas += ["", f"{nivel} Documentos não aprovados", ""]
    if not docs:
        linhas.append("Todos os documentos foram aprovados.")
        return linhas
    linhas += [
        "Motivos: em `REVISAO`, os campos críticos que bloquearam; em 422 e erro, os códigos "
        "(com o campo, quando há).",
        "",
        "| Id | Subtipo | UF | Lado | Qualidade | Desfecho | Motivos |",
        "|---|---|---|---|---|---|---|",
    ]
    for d in docs:
        previsto = d["subtipo_previsto"]
        subtipo = d["subtipo"] + (
            f" (lido {previsto})" if previsto and previsto != d["subtipo"] else ""
        )
        linhas.append(
            f"| {d['id']} | {subtipo} | {d['uf']} | {d['lado']} | {d['qualidade']} | "
            f"{d['desfecho']} | {_celula_motivos(d)} |"
        )
    campos = [(d["id"], c) for d in docs for c in d["campos"]]
    if campos:
        linhas += [
            "",
            f"{nivel} Campos críticos que bloquearam a aprovação",
            "",
            "| Id | Campo | Bloqueios | Leitura | Ancoragem | Validação | Releitura |",
            "|---|---|---|---|---|---|---|",
        ]
        linhas += [
            f"| {id_} | {c['campo']} | {', '.join(c['bloqueios'])} | {c['leitura'] or '—'} | "
            f"{_celula_ancoragem(c)} | {_celula_validacao(c)} | {_celula_releitura(c)} |"
            for id_, c in campos
        ]
    return linhas
