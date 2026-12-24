"""Importador de gabarito em CSV para o manifesto JSONL. Nunca altera os originais.

Formato esperado do CSV (uma linha por imagem, UTF-8, separador `,` ou `;`):
    arquivo, tipo_documento, subtipo, uf, lado, qualidade[, particao]
    campo:<nome>   valor conferido, ou AUSENTE / ILEGIVEL
    caixa:<nome>   opcional, "x,y,largura,altura"

Se o gabarito existente estiver em outro formato, este módulo ganha um leitor novo;
o manifesto de saída é sempre o mesmo.

Re-importing over an existing manifest goes through `mesclar_com_anterior`: an assigned
partition never changes and items that came from elsewhere (review cases) are kept.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import NamedTuple

from avaliacao.gabarito import ItemGabarito, ValorGabarito, sha256_arquivo

_FIXAS = ("arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade")
ORIGEM_IMPORTADO = "importado:"


class Mesclagem(NamedTuple):
    itens: list[ItemGabarito]
    problemas: list[str]
    removidos: list[str]
    """`arquivo` of each previously imported item that is in no CSV any more."""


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


def _importado(item: ItemGabarito) -> bool:
    return (item.origem or "").startswith(ORIGEM_IMPORTADO)


def mesclar_com_anterior(novos: list[ItemGabarito], anteriores: list[ItemGabarito]) -> Mesclagem:
    """Merges a fresh import with the manifest it replaces. Pure: touches no file.

    - Items are matched by sha256, not by path, and the assigned `particao` is carried
      over. A CSV partition that differs from the assigned one is a problem, and the
      assigned one stays: a partition is assigned once and never changes.
    - Previous items that did not come from a CSV (e.g. `revisao:`) are kept as they are;
      a CSV row with the same image is a problem and is not added a second time.
    - Previously imported items that are in no CSV any more are dropped and listed in
      `removidos`, so a deliberately removed row stays removed.

    Messages carry `arquivo` and partition names only, never field values."""
    mantidos = [i for i in anteriores if not _importado(i)]
    # reversed(): with a repeated sha256, the first item of the manifest wins.
    mantido_por_sha = {i.sha256: i for i in reversed(mantidos)}
    importado_por_sha = {i.sha256: i for i in reversed(anteriores) if _importado(i)}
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
    vistos = {i.sha256 for i in novos}
    removidos = [i.arquivo for i in anteriores if _importado(i) and i.sha256 not in vistos]
    return Mesclagem([*itens, *mantidos], problemas, removidos)
