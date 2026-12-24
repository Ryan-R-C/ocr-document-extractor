"""Importador de gabarito em CSV para o manifesto JSONL. Nunca altera os originais.

Formato esperado do CSV (uma linha por imagem, UTF-8, separador `,` ou `;`):
    arquivo, tipo_documento, subtipo, uf, lado, qualidade[, particao]
    campo:<nome>   valor conferido, ou AUSENTE / ILEGIVEL
    caixa:<nome>   opcional, "x,y,largura,altura"

Se o gabarito existente estiver em outro formato, este módulo ganha um leitor novo;
o manifesto de saída é sempre o mesmo.

Re-importing over an existing manifest goes through `mesclar_com_anterior`: an assigned
partition never changes, and items from elsewhere (review cases, CSVs not read this time)
are kept.
"""

from __future__ import annotations

import csv
from collections.abc import Collection
from pathlib import Path
from typing import NamedTuple

from avaliacao.gabarito import ItemGabarito, ValorGabarito, sha256_arquivo

_FIXAS = ("arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade")
ORIGEM_IMPORTADO = "importado:"


class Mesclagem(NamedTuple):
    itens: list[ItemGabarito]
    problemas: list[str]
    removidos: list[str]
    """`arquivo` of each previous item of a CSV read in this run whose row is gone, removed
    because the caller asked for it (`remover_ausentes`)."""
    sem_linha: list[str]
    """The same items, kept: without `remover_ausentes`, or because the run had problems."""


def _valor(texto: str, caixa: str | None) -> ValorGabarito | None:
    texto = texto.strip()
    if not texto:
        return None
    caixa_t = tuple(int(v) for v in caixa.split(",")) if caixa and caixa.strip() else None
    if texto.upper() in {"AUSENTE", "ILEGIVEL"}:
        return ValorGabarito.model_validate({"status": texto.upper()})
    return ValorGabarito.model_validate({"valor": texto, "caixa": caixa_t})


def importar_csv(caminho_csv: Path, dir_imagens: Path) -> tuple[list[ItemGabarito], list[str]]:
    """Lê o CSV e devolve (itens válidos, problemas). `arquivo` é relativo a `dir_imagens`."""
    itens: list[ItemGabarito] = []
    problemas: list[str] = []
    amostra = caminho_csv.read_text(encoding="utf-8-sig")
    dialeto = csv.Sniffer().sniff(amostra.splitlines()[0], delimiters=",;")
    leitor = csv.DictReader(amostra.splitlines(), dialect=dialeto)
    faltando = [c for c in _FIXAS if c not in (leitor.fieldnames or [])]
    if faltando:
        raise ValueError(f"colunas obrigatórias ausentes: {faltando}")
    for numero, linha in enumerate(leitor, start=2):
        if not (linha.get("arquivo") or "").strip():
            continue  # linha em branco (o Excel costuma deixar algumas no fim)
        try:
            caminho = dir_imagens / linha["arquivo"]
            if not caminho.is_file():
                raise ValueError("arquivo não encontrado")
            campos: dict[str, ValorGabarito] = {}
            for coluna, texto in linha.items():
                if coluna and coluna.startswith("campo:"):
                    nome = coluna.removeprefix("campo:")
                    valor = _valor(texto or "", linha.get(f"caixa:{nome}"))
                    if valor is not None:
                        campos[nome] = valor
            itens.append(
                ItemGabarito.model_validate(
                    {
                        "arquivo": linha["arquivo"],
                        "sha256": sha256_arquivo(caminho),
                        "tipo_documento": linha["tipo_documento"].strip(),
                        "subtipo": linha["subtipo"].strip(),
                        "uf": linha["uf"].strip().upper(),
                        "lado": linha["lado"].strip().upper(),
                        "qualidade": linha["qualidade"].strip().lower(),
                        "particao": (linha.get("particao") or "").strip() or None,
                        "campos": campos,
                        "origem": f"{ORIGEM_IMPORTADO}{caminho_csv.name}",
                    }
                )
            )
        except ValueError as erro:
            # Mensagem sem o conteúdo da linha (pode ter dados pessoais).
            problemas.append(
                f"linha {numero}: {type(erro).__name__}: {str(erro).splitlines()[0][:200]}"
            )
    return itens, problemas


def csv_de_origem(item: ItemGabarito) -> str | None:
    """Name of the CSV an item was imported from: "" when its origem names none, and None
    when it did not come from a CSV (a review case, for example)."""
    origem = item.origem or ""
    if not origem.startswith(ORIGEM_IMPORTADO):
        return None
    return origem.removeprefix(ORIGEM_IMPORTADO)


def mesclar_com_anterior(
    novos: list[ItemGabarito],
    anteriores: list[ItemGabarito],
    csvs_lidos: Collection[str],
    *,
    houve_problemas: bool = False,
    remover_ausentes: bool = False,
) -> Mesclagem:
    """Merges a fresh import with the manifest it replaces. Pure: touches no file.

    `csvs_lidos` are the names of the CSVs read in this run, as `origem` records them. A CSV
    is known only by its file name, and every delivery names them after the subtype, so
    removal is opt-in.

    - Items are matched by sha256, not by path, and the assigned `particao` is carried
      over. A CSV partition that differs from the assigned one is a problem, and the
      assigned one stays: a partition is assigned once and never changes.
    - Previous items that did not come from a CSV (e.g. `revisao:`) are kept as they are;
      a CSV row with the same image is a problem and is not added a second time.
    - A previously imported item with no row in this run is kept as it is, partition
      included. When its origem names a CSV read in this run it is listed in `sem_linha`;
      with `remover_ausentes` it is dropped and listed in `removidos` instead, so a
      deliberately removed row stays removed. Items from a CSV not read this time, or whose
      origem names no CSV, are always kept.
    - When any problem was reported in the run (`houve_problemas`, for the CSV reading,
      or one found here), nothing is dropped, even with `remover_ausentes`: a row that
      failed to import is not a removed row.

    Messages carry `arquivo` and partition names only, never field values."""
    lidos = {nome for nome in csvs_lidos if nome}
    # reversed(): with a repeated sha256, the first item of the manifest wins.
    mantido_por_sha = {i.sha256: i for i in reversed(anteriores) if csv_de_origem(i) is None}
    importado_por_sha = {i.sha256: i for i in reversed(anteriores) if csv_de_origem(i) is not None}
    itens: list[ItemGabarito] = []
    problemas: list[str] = []
    for novo in novos:
        mantido = mantido_por_sha.get(novo.sha256)
        if mantido is not None:
            problemas.append(
                f"{novo.arquivo}: mesma imagem que {mantido.arquivo} "
                f"(origem {(mantido.origem or '').split(':')[0] or 'sem origem'}); "
                "mantido o item que já estava no manifesto"
            )
            continue
        anterior = importado_por_sha.get(novo.sha256)
        if anterior is None or anterior.particao is None:
            itens.append(novo)
            continue
        if novo.particao is not None and novo.particao != anterior.particao:
            problemas.append(
                f"{novo.arquivo}: partição {novo.particao} no CSV, mas já atribuída "
                f"{anterior.particao}; mantida {anterior.particao}"
            )
        itens.append(novo.model_copy(update={"particao": anterior.particao}))

    remover = remover_ausentes and not (houve_problemas or problemas)
    # Only the rows actually added replace an old item; a refused row replaces nothing.
    vistos = {i.sha256 for i in itens}
    preservados: list[ItemGabarito] = []
    removidos: list[str] = []
    sem_linha: list[str] = []
    for item in anteriores:
        origem_csv = csv_de_origem(item)
        if origem_csv is None:
            preservados.append(item)
        elif item.sha256 in vistos:
            continue  # replaced by this run's row, partition carried over
        elif origem_csv in lidos and remover:
            removidos.append(item.arquivo)
        else:
            if origem_csv in lidos:
                sem_linha.append(item.arquivo)
            preservados.append(item)
    return Mesclagem([*itens, *preservados], problemas, removidos, sem_linha)
