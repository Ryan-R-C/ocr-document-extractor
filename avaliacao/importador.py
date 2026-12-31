"""Importador de gabarito em CSV para o manifesto JSONL. Nunca altera os originais.

Formato esperado do CSV (uma linha por imagem, UTF-8, separador `,` ou `;`):
    arquivo, tipo_documento, subtipo, uf, lado, qualidade[, particao]
    campo:<nome>   valor conferido, ou AUSENTE / ILEGIVEL
    caixa:<nome>   opcional, "x,y,largura,altura"

Se o gabarito existente estiver em outro formato, este módulo ganha um leitor novo;
o manifesto de saída é sempre o mesmo.

A file that cannot be read as a whole (not UTF-8, empty, no header, an unknown separator,
a required column missing or a column repeated, a quote left open) raises `CsvInvalido`
and none of its rows is imported.

Re-importing over an existing manifest goes through `mesclar_com_anterior`: an assigned
partition never changes, and no previous item is dropped unless the caller asks for it.
"""

from __future__ import annotations

import contextlib
import csv
from collections.abc import Collection
from pathlib import Path
from typing import NamedTuple

from app.schemas.campos import CAMPOS_POR_SUBTIPO
from avaliacao.gabarito import ItemGabarito, Particao, ValorGabarito, sha256_arquivo

_FIXAS = ("arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade")
_COLUNAS_CONHECIDAS = frozenset(
    {*_FIXAS, "particao"}
    | {
        f"{prefixo}:{definicao.nome}"
        for definicoes in CAMPOS_POR_SUBTIPO.values()
        for definicao in definicoes
        for prefixo in ("campo", "caixa")
    }
)
ORIGEM_IMPORTADO = "importado:"


class CsvInvalido(ValueError):
    """A CSV that cannot be read as a whole, so none of its rows is imported. The message
    names the file and the kind of problem, never a cell value (invariant 10)."""

    def __init__(self, arquivo: str, motivo: str) -> None:
        self.arquivo = arquivo
        self.motivo = motivo
        super().__init__(f"{arquivo}: {motivo}")


class Mesclagem(NamedTuple):
    itens: list[ItemGabarito]
    problemas: list[str]
    removidos: list[str]
    """`arquivo` of each previous item of a CSV read in this run that no row of this run
    replaced, removed because the caller asked for it (`remover_ausentes`)."""
    sem_linha: list[str]
    """The same items, kept: without `remover_ausentes`, or because the run had problems."""
    imagens_mudaram: list[tuple[str, Particao | None]]
    """`arquivo` of each row whose image changed (a re-scan), with the old item's partition,
    which the row keeps (None when it had none)."""


def _caixa(texto: str | None) -> tuple[int, ...] | None:
    if not (texto and texto.strip()):
        return None
    try:
        return tuple(int(v) for v in texto.split(","))
    except ValueError:
        pass  # int() quotes the cell, which may hold a value typed in the wrong column
    raise ValueError("caixa inválida (use x,y,largura,altura)")


def _valor(texto: str, caixa: str | None) -> ValorGabarito | None:
    texto = texto.strip()
    if not texto:
        return None
    caixa_t = _caixa(caixa)
    if texto.upper() in {"AUSENTE", "ILEGIVEL"}:
        return ValorGabarito.model_validate({"status": texto.upper()})
    return ValorGabarito.model_validate({"valor": texto, "caixa": caixa_t})


def _ler_linhas(caminho_csv: Path) -> list[str]:
    motivo = ""
    try:
        dados = caminho_csv.read_bytes()
    except OSError as erro:
        motivo = f"não foi possível ler ({type(erro).__name__})"  # not str(): it has the path
    else:
        try:
            return dados.decode("utf-8-sig").splitlines()  # a BOM, as Excel saves, is dropped
        except UnicodeDecodeError:
            motivo = "não é UTF-8 (salve como CSV UTF-8)"
    # Raised outside the `except` blocks: a UnicodeDecodeError holds the bytes of the file in
    # `.object`, and would otherwise be the hidden __context__ of this error.
    raise CsvInvalido(caminho_csv.name, motivo)


def _ler_registros(
    nome_csv: str, linhas: list[str]
) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Header and (line, cells) of each row, for the whole file before any row is imported.
    `line` is the physical line where the row starts."""
    if not any(texto.strip() for texto in linhas):
        raise CsvInvalido(nome_csv, "arquivo vazio")
    if not linhas[0].strip():
        raise CsvInvalido(nome_csv, "linha 1 em branco (o cabeçalho vai na linha 1)")
    dialeto: type[csv.Dialect] | None = None
    with contextlib.suppress(csv.Error):  # neither separator in the header
        dialeto = csv.Sniffer().sniff(linhas[0], delimiters=",;")
    if dialeto is None:
        raise CsvInvalido(nome_csv, "separador não reconhecido na linha 1 (use , ou ;)")
    # The sniffer only picks the separator (and whether the header puts a space after it).
    # Its quoting comes from the header alone, which Excel never quotes, so it would read
    # `"A ""B"" C"` as `A "B"" C"`: quotes are always RFC 4180, a quote doubled inside a
    # quoted cell, as Excel saves it. strict: a quote still open at the end of the file is an
    # error, not one huge last cell.
    leitor = csv.reader(
        linhas,
        delimiter=dialeto.delimiter,
        skipinitialspace=dialeto.skipinitialspace,
        quotechar='"',
        doublequote=True,
        escapechar=None,
        strict=True,
    )
    registros: list[tuple[int, list[str]]] = []
    quebrado: int | None = None
    while True:
        inicio = leitor.line_num + 1
        try:
            celulas = next(leitor)
        except StopIteration:
            break
        except csv.Error:  # its message quotes no cell, but the file is refused all the same
            quebrado = inicio
            break
        if leitor.line_num != inicio:
            # A row over several lines: a quote left open swallowed the rows up to the next
            # quote into one cell, or a cell holds a line break (which would be lost).
            quebrado = inicio
            break
        if celulas:  # an empty line gives no cells
            registros.append((inicio, celulas))
    if quebrado is not None:
        raise CsvInvalido(
            nome_csv, f"aspas sem fechar ou célula com quebra de linha a partir da linha {quebrado}"
        )
    (_, cabecalho), *dados = registros
    faltando = [c for c in _FIXAS if c not in cabecalho]
    if faltando:
        raise CsvInvalido(nome_csv, f"colunas obrigatórias ausentes: {', '.join(faltando)}")
    # A repeated column would keep only one of its values. A name the code does not define
    # may be a value typed in the header row, so it shows as `?`.
    repetidas = dict.fromkeys(
        c if c in _COLUNAS_CONHECIDAS else "?" for c in cabecalho if c and cabecalho.count(c) > 1
    )
    if repetidas:
        raise CsvInvalido(nome_csv, f"colunas repetidas: {', '.join(repetidas)}")
    return cabecalho, dados


def importar_csv(caminho_csv: Path, dir_imagens: Path) -> tuple[list[ItemGabarito], list[str]]:
    """Lê o CSV e devolve (itens válidos, problemas). `arquivo` é relativo a `dir_imagens`.

    Raises `CsvInvalido` when the file cannot be read as a whole."""
    itens: list[ItemGabarito] = []
    problemas: list[str] = []
    cabecalho, registros = _ler_registros(caminho_csv.name, _ler_linhas(caminho_csv))
    for numero, celulas in registros:
        if not any(c.strip() for c in celulas):
            continue  # a blank row: Excel often leaves rows of only separators at the end
        linha = dict(zip(cabecalho, celulas, strict=False))  # the counts are checked below
        try:
            # A cell too many or too few moves every value after it into another column.
            # Empty cells past the last column (a stray ";" at the end) change nothing.
            if len(celulas) < len(cabecalho) or any(c.strip() for c in celulas[len(cabecalho) :]):
                raise ValueError(
                    f"{len(celulas)} células para {len(cabecalho)} colunas no cabeçalho"
                )
            # A row with values but no image is a ground-truth item, not a blank row.
            if not linha["arquivo"].strip():
                raise ValueError("arquivo vazio")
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

    - A row is matched to an old imported item by sha256 and `arquivo` first, then by
      sha256 alone (a renamed file), and the matched item's `particao` is carried over. A CSV
      partition that differs from the assigned one is a problem, and the assigned one stays:
      a partition is assigned once and never changes.
    - A row whose image no old item has falls back to the old imported item with the same
      `arquivo` (a re-scan): it takes that item's partition, replaces it and is listed in
      `imagens_mudaram`.
    - A row whose `arquivo` belongs to an old imported item with another image that no row
      of this run replaced is a problem and is not added (the file was overwritten with an
      image of the ground truth, or with one whose own old item is refused in turn): the
      old item keeps its partition. File swaps, renames and new copies are not affected.
    - When the old items with a row's image are in different partitions and the row's
      `arquivo` is none of theirs, the row is a problem and is not added; each old item
      stays as it is. A row with the image of old items that are all matched already (an
      extra copy) takes their partition and replaces none of them.
    - Previous items that did not come from a CSV (e.g. `revisao:`) are kept as they are;
      a CSV row with the same image is a problem and is not added a second time.
    - A previously imported item that no row of this run replaced is kept as it is,
      partition included. When its origem names a CSV read in this run it is listed in
      `sem_linha`; with `remover_ausentes` it is dropped and listed in `removidos` instead,
      so a deliberately removed row stays removed. Items from a CSV not read this time, or
      whose origem names no CSV, are always kept.
    - When any problem was reported in the run (`houve_problemas`, for the CSV reading,
      or one found here), nothing is dropped, even with `remover_ausentes`: a row that
      failed to import is not a removed row.

    Messages carry `arquivo` and partition names only, never field values."""
    lidos = {nome for nome in csvs_lidos if nome}
    # Old items are referred to by their position in `anteriores`.
    importados = [n for n, i in enumerate(anteriores) if csv_de_origem(i) is not None]
    mantido_por_sha: dict[str, ItemGabarito] = {}
    for item in anteriores:
        if csv_de_origem(item) is None:
            mantido_por_sha.setdefault(item.sha256, item)  # the first one wins
    por_chave: dict[tuple[str, str], int] = {}
    por_sha: dict[str, list[int]] = {}
    por_arquivo: dict[str, list[int]] = {}
    for n in importados:
        item = anteriores[n]
        por_chave.setdefault((item.sha256, item.arquivo), n)
        por_sha.setdefault(item.sha256, []).append(n)
        por_arquivo.setdefault(item.arquivo, []).append(n)

    problemas: list[str] = []
    recusados: set[int] = set()  # rows not added
    casados: dict[int, int] = {}  # row -> the old item whose partition it takes
    substituidos: dict[int, int] = {}  # old item -> the row of this run that replaces it
    for r, novo in enumerate(novos):
        mantido = mantido_por_sha.get(novo.sha256)
        if mantido is not None:
            problemas.append(
                f"{novo.arquivo}: mesma imagem que {mantido.arquivo} "
                f"(origem {(mantido.origem or '').split(':')[0] or 'sem origem'}); "
                "mantido o item que já estava no manifesto"
            )
            recusados.add(r)
    # Same image and same name first, so a rename never takes another row's item.
    for r, novo in enumerate(novos):
        exato = por_chave.get((novo.sha256, novo.arquivo))
        if r not in recusados and exato is not None and exato not in substituidos:
            casados[r] = exato
            substituidos[exato] = r
    # Then the same image under another name.
    for r, novo in enumerate(novos):
        candidatos = por_sha.get(novo.sha256, [])
        if r in recusados or r in casados or not candidatos:
            continue
        if len({anteriores[n].particao for n in candidatos}) > 1:
            nomes = ", ".join(anteriores[n].arquivo for n in candidatos)
            problemas.append(
                f"{novo.arquivo}: mesma imagem que {nomes}, em partições diferentes; "
                "linha não importada e itens mantidos como estavam"
            )
            recusados.add(r)
            continue
        livre = next((n for n in candidatos if n not in substituidos), None)
        if livre is None:
            casados[r] = candidatos[0]  # an extra copy: same partition, replaces nothing
        else:
            casados[r] = livre
            substituidos[livre] = r
    # Then an image no old item has, at the path of an old item: a re-scan.
    redigitalizadas: set[int] = set()
    for r, novo in enumerate(novos):
        if r in recusados or r in casados or novo.sha256 in por_sha:
            continue
        mesmo_arquivo = next(iter(por_arquivo.get(novo.arquivo, [])), None)
        if mesmo_arquivo is not None and mesmo_arquivo not in substituidos:
            casados[r] = mesmo_arquivo
            substituidos[mesmo_arquivo] = r
            redigitalizadas.add(r)
    # Last, a row at the path of an old item with another image that nothing replaced would
    # leave two items with that `arquivo`, or let the old one be removed: refuse it. Undoing
    # its match can leave another old item unreplaced, so repeat until nothing changes.
    while True:
        sobrepostas = [
            r
            for r, novo in enumerate(novos)
            if r not in recusados
            and any(
                anteriores[n].sha256 != novo.sha256 and n not in substituidos
                for n in por_arquivo.get(novo.arquivo, [])
            )
        ]
        if not sobrepostas:
            break
        for r in sobrepostas:
            problemas.append(
                f"{novos[r].arquivo}: o item que já tem esse arquivo tem outra imagem, que "
                "nenhuma linha substituiu; linha não importada e item mantido como estava"
            )
            recusados.add(r)
            if r in casados:
                n = casados.pop(r)
                if substituidos.get(n) == r:
                    del substituidos[n]
    mudaram = [
        (novos[r].arquivo, anteriores[casados[r]].particao)
        for r in sorted(redigitalizadas)
        if r not in recusados
    ]

    itens: list[ItemGabarito] = []
    for r, novo in enumerate(novos):
        if r in recusados:
            continue
        anterior = anteriores[casados[r]] if r in casados else None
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
    preservados: list[ItemGabarito] = []
    removidos: list[str] = []
    sem_linha: list[str] = []
    for n, item in enumerate(anteriores):
        origem_csv = csv_de_origem(item)
        if origem_csv is None:
            preservados.append(item)
        elif n in substituidos:
            continue  # replaced by a row added in this run, partition carried over
        elif origem_csv in lidos and remover:
            removidos.append(item.arquivo)
        else:
            if origem_csv in lidos:
                sem_linha.append(item.arquivo)
            preservados.append(item)
    return Mesclagem([*itens, *preservados], problemas, removidos, sem_linha, mudaram)
