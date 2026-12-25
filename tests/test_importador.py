"""Re-importing the CSV over an existing manifest keeps assigned partitions and review cases.

The ground truth arrives in batches, and a partition is assigned once and never changes
(invariant 12). Synthetic data only.
"""

from __future__ import annotations

import csv
import random
import shutil
from pathlib import Path

import pytest
from PIL import Image

from avaliacao import sintetico
from avaliacao.cli import main_gabarito
from avaliacao.gabarito import ItemGabarito, escrever_manifesto, ler_manifesto, sha256_arquivo
from avaliacao.importador import mesclar_com_anterior

_FIXAS = ["arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade", "particao"]
_AVISO_SEM_LINHA = (
    "{n} itens sem linha nos CSVs lidos mantidos; a lista inclui os de outras entregas com "
    "CSV de mesmo nome, e --remover-ausentes tira todos:"
)


def _escrever_csv(
    caminho: Path, itens: list[ItemGabarito], particoes: dict[str, str] | None = None
) -> None:
    """One CSV with the union of the field columns, filled as a person would."""
    particoes = particoes or {}
    nomes = sorted({n for i in itens for n in i.campos})
    with caminho.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow([*_FIXAS, *(f"campo:{n}" for n in nomes)])
        for item in itens:
            campos = []
            for nome in nomes:
                valor = item.campos.get(nome)
                if valor is None:
                    campos.append("")
                else:
                    campos.append(valor.valor or "" if valor.tem_valor else valor.status)
            escritor.writerow(
                [
                    item.arquivo,
                    item.tipo_documento.value,
                    item.subtipo.value,
                    item.uf.value,
                    item.lado.value,
                    item.qualidade,
                    particoes.get(item.arquivo, ""),
                    *campos,
                ]
            )


def _importar(csv_: Path, imagens: Path, saida: Path, *extra: str) -> int:
    return main_gabarito(
        ["importar-csv", "--csv", str(csv_), "--imagens", str(imagens), "--saida", str(saida),
         *extra]
    )  # fmt: skip


def _mudar_um_pixel(caminho: Path) -> None:
    """Saves the image again with one pixel changed, as a re-scan would change its bytes."""
    antes = sha256_arquivo(caminho)
    with Image.open(caminho) as original:
        imagem = original.convert("RGB")
    pixel = imagem.getpixel((0, 0))
    assert isinstance(pixel, tuple)
    imagem.putpixel((0, 0), tuple(255 - c for c in pixel))
    imagem.save(caminho)
    assert sha256_arquivo(caminho) != antes


def _gabarito_particionado(tmp_path: Path, quantidade: int) -> tuple[Path, list[ItemGabarito]]:
    """Synthetic images, one CSV (`gabarito.csv`) imported and partitioned."""
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=quantidade)
    manifesto = dir_gabarito / "importado.jsonl"
    _escrever_csv(tmp_path / "gabarito.csv", todos)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    return manifesto, todos


def test_reimportar_mantem_particoes_e_casos_de_revisao(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=48)
    manifesto = dir_gabarito / "importado.jsonl"

    # First batch: import and partition.
    lote1 = todos[:24]
    _escrever_csv(tmp_path / "gabarito.csv", lote1)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    atribuidas = {i.sha256: i.particao for i in ler_manifesto(manifesto)}
    assert set(atribuidas.values()) == {"ajuste", "holdout"}

    # A reviewed case appended by `revisao importar`: it is in no CSV.
    origem_revisao = todos[30]
    relativo = "imagens/revisao/caso-sintetico.png"
    (dir_gabarito / relativo).parent.mkdir(parents=True)
    shutil.copyfile(dir_gabarito / origem_revisao.arquivo, dir_gabarito / relativo)
    revisado = origem_revisao.model_copy(
        update={
            "arquivo": relativo,
            "sha256": sha256_arquivo(dir_gabarito / relativo),
            "particao": "ajuste",
            "origem": "revisao:caso-sintetico",
        }
    )
    escrever_manifesto(manifesto, [*ler_manifesto(manifesto), revisado])

    # Second batch: the same CSV, grown, with one row deliberately removed and one row whose
    # CSV partition disagrees with the one already assigned.
    removido = lote1[5]
    conflitante = lote1[0]
    outra = "ajuste" if atribuidas[conflitante.sha256] == "holdout" else "holdout"
    lote2 = [i for i in lote1 if i is not removido] + todos[31:]
    _escrever_csv(tmp_path / "gabarito.csv", lote2, {conflitante.arquivo: outra})
    capsys.readouterr()
    codigo = _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto)
    saida = capsys.readouterr().out

    itens = {i.sha256: i for i in ler_manifesto(manifesto)}
    # Every previously assigned item keeps its partition, the conflicting one included.
    for sha, particao in atribuidas.items():
        if sha != removido.sha256:
            assert itens[sha].particao == particao
    # The conflict is reported (exit code 1) and does not change the item.
    assert itens[conflitante.sha256].particao == atribuidas[conflitante.sha256]
    assert codigo == 1
    conflito = [linha for linha in saida.splitlines() if conflitante.arquivo in linha]
    assert conflito and all("partição" in linha for linha in conflito)
    # The reviewed case survives as it was.
    assert itens[revisado.sha256] == revisado
    assert "1 itens de outra origem mantidos (revisão conferida, por exemplo)" in saida
    # Removal is opt-in: the removed row stays, with its partition, and is listed.
    assert itens[removido.sha256].particao == atribuidas[removido.sha256]
    assert "saíram do manifesto" not in saida
    assert f"  {removido.arquivo}" in saida.splitlines()
    assert (
        "1 itens sem linha nos CSVs lidos mantidos; "
        "corrija os problemas antes de usar --remover-ausentes:"
    ) in saida.splitlines()

    # With the CSV fixed, a clean re-import with the flag applies the removal and lists it.
    _escrever_csv(tmp_path / "gabarito.csv", lote2)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto, "--remover-ausentes") == 0
    saida_limpa = capsys.readouterr().out
    assert "saíram do manifesto" in saida_limpa
    itens = {i.sha256: i for i in ler_manifesto(manifesto)}
    assert removido.sha256 not in itens
    assert f"  {removido.arquivo}" in saida_limpa.splitlines()
    assert itens[conflitante.sha256].particao == atribuidas[conflitante.sha256]
    # New rows have no partition yet; the manifest stays consistent.
    assert all(itens[i.sha256].particao is None for i in todos[31:])
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0

    # Partitioning the grown set never moves an old item to the other side.
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    depois = {i.sha256: i.particao for i in ler_manifesto(manifesto)}
    for sha, particao in atribuidas.items():
        if sha != removido.sha256:
            assert depois[sha] == particao, "an assigned partition changed"

    # No output line carries a field value (invariant 10): only `arquivo`, counts and labels.
    # Values of two characters or fewer (UF codes, CNH categories) would match by chance.
    valores = {v.valor for i in todos for v in i.campos.values() if v.valor and len(v.valor) > 2}
    for linha in (saida + saida_limpa).splitlines():
        assert not [v for v in valores if v in linha], linha


def test_linha_com_problema_nao_remove_nada(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=12)
    manifesto = dir_gabarito / "importado.jsonl"
    _escrever_csv(tmp_path / "gabarito.csv", todos)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    antes = {i.sha256: i for i in ler_manifesto(manifesto)}

    # The image of one row was moved away; the CSV still points to the old path. Even with
    # `--remover-ausentes`, a run with problems removes nothing.
    movida = todos[3]
    (dir_gabarito / movida.arquivo).rename(tmp_path / "movida.png")
    capsys.readouterr()
    codigo = _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto, "--remover-ausentes")
    saida = capsys.readouterr().out

    assert codigo == 1
    assert "arquivo não encontrado" in saida  # the existing problem line
    assert saida.splitlines()[0] == f"{len(todos) - 1} itens importados; 1 problemas"
    depois = {i.sha256: i for i in ler_manifesto(manifesto)}
    # The old item of that row is still there, unchanged, with its partition.
    assert depois[movida.sha256] == antes[movida.sha256]
    assert {sha: i.particao for sha, i in depois.items()} == {
        sha: i.particao for sha, i in antes.items()
    }
    # Nothing is listed as removed, and the output says why.
    assert "saíram do manifesto" not in saida
    assert movida.arquivo not in saida
    assert "remoções não aplicadas" in saida


def test_importar_so_um_csv_mantem_os_itens_dos_outros(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=24)
    manifesto = dir_gabarito / "importado.jsonl"
    lote_a, lote_b = todos[:12], todos[12:]
    _escrever_csv(tmp_path / "lote_a.csv", lote_a)
    _escrever_csv(tmp_path / "lote_b.csv", lote_b)
    codigo = main_gabarito(
        ["importar-csv", "--csv", str(tmp_path / "lote_a.csv"),
         "--csv", str(tmp_path / "lote_b.csv"),
         "--imagens", str(dir_gabarito), "--saida", str(manifesto)]
    )  # fmt: skip
    assert codigo == 0
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    antes = {i.sha256: i for i in ler_manifesto(manifesto)}
    assert {i.particao for i in antes.values()} == {"ajuste", "holdout"}

    # Only one of the two CSVs this time.
    capsys.readouterr()
    assert _importar(tmp_path / "lote_a.csv", dir_gabarito, manifesto) == 0
    saida = capsys.readouterr().out

    depois = {i.sha256: i for i in ler_manifesto(manifesto)}
    assert set(depois) == set(antes)
    # Every item of the CSV not passed is still there, unchanged, with its partition.
    for item in lote_b:
        assert depois[item.sha256] == antes[item.sha256]
    # The CSV passed keeps its partitions too.
    for item in lote_a:
        assert depois[item.sha256].particao == antes[item.sha256].particao
    # Nothing is listed as removed for the other CSV; it is only counted.
    assert not [i.arquivo for i in lote_b if i.arquivo in saida]
    assert "saíram do manifesto" not in saida
    assert f"{len(lote_b)} itens de CSVs não lidos agora mantidos como estavam" in saida


def test_csvs_de_mesmo_nome_em_pastas_diferentes_nao_somem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Every delivery names its CSVs after the subtype, as the templates do.
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=24)
    manifesto = dir_gabarito / "importado.jsonl"
    entregas = [tmp_path / "entrega1", tmp_path / "entrega2"]
    for entrega, itens in zip(entregas, (todos[:12], todos[12:]), strict=True):
        entrega.mkdir()
        _escrever_csv(entrega / "RG_ANTIGO.csv", itens)
    codigo = main_gabarito(
        ["importar-csv", "--csv", str(entregas[0]), "--csv", str(entregas[1]),
         "--imagens", str(dir_gabarito), "--saida", str(manifesto)]
    )  # fmt: skip
    assert codigo == 0
    assert main_gabarito(["particionar", "--manifesto", str(manifesto)]) == 0
    antes = {i.sha256: i for i in ler_manifesto(manifesto)}

    # Only the second delivery this time, without the flag.
    capsys.readouterr()
    assert _importar(entregas[1], dir_gabarito, manifesto) == 0
    saida = capsys.readouterr().out
    depois = {i.sha256: i for i in ler_manifesto(manifesto)}
    assert set(depois) == set(antes)
    for item in todos[:12]:
        assert depois[item.sha256] == antes[item.sha256]
    assert "saíram do manifesto" not in saida
    # The hint warns that the list holds the other delivery's items, which the flag would drop.
    assert _AVISO_SEM_LINHA.format(n=12) in saida.splitlines()


def test_csv_so_com_cabecalho_nao_tira_nada(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifesto, todos = _gabarito_particionado(tmp_path, 12)
    antes = ler_manifesto(manifesto)
    _escrever_csv(tmp_path / "gabarito.csv", [])
    capsys.readouterr()
    assert _importar(tmp_path / "gabarito.csv", manifesto.parent, manifesto) == 0
    saida = capsys.readouterr().out
    assert ler_manifesto(manifesto) == antes
    assert "saíram do manifesto" not in saida
    assert f"{len(todos)} itens sem linha nos CSVs lidos mantidos" in saida


def test_remover_ausentes_tira_a_linha_removida(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifesto, todos = _gabarito_particionado(tmp_path, 12)
    removido = todos[2]
    _escrever_csv(tmp_path / "gabarito.csv", [i for i in todos if i is not removido])

    # Without the flag the item stays and is listed.
    capsys.readouterr()
    assert _importar(tmp_path / "gabarito.csv", manifesto.parent, manifesto) == 0
    saida = capsys.readouterr().out
    assert removido.sha256 in {i.sha256 for i in ler_manifesto(manifesto)}
    assert saida.splitlines()[-2:] == [
        _AVISO_SEM_LINHA.format(n=1),
        f"  {removido.arquivo}",
    ]

    # With the flag it is dropped and listed.
    caminho_csv = tmp_path / "gabarito.csv"
    assert _importar(caminho_csv, manifesto.parent, manifesto, "--remover-ausentes") == 0
    saida = capsys.readouterr().out
    assert removido.sha256 not in {i.sha256 for i in ler_manifesto(manifesto)}
    assert saida.splitlines()[-2:] == [
        "1 itens dos CSVs lidos saíram do manifesto (linha removida):",
        f"  {removido.arquivo}",
    ]
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0


def test_mesma_imagem_com_dois_nomes_em_particoes_diferentes_nao_troca(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=4)
    manifesto = dir_gabarito / "importado.jsonl"
    # The same image saved under a second name, with its own row.
    copia = todos[0].model_copy(update={"arquivo": "imagens/copia.png"})
    shutil.copyfile(dir_gabarito / todos[0].arquivo, dir_gabarito / copia.arquivo)
    _escrever_csv(tmp_path / "gabarito.csv", [*todos, copia])
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    # The two names ended up in different partitions.
    lado = {todos[0].arquivo: "ajuste", copia.arquivo: "holdout"}
    escrever_manifesto(
        manifesto,
        [
            i.model_copy(update={"particao": lado.get(i.arquivo, "ajuste")})
            for i in ler_manifesto(manifesto)
        ],
    )
    antes = {i.arquivo: i.particao for i in ler_manifesto(manifesto)}

    capsys.readouterr()
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    saida = capsys.readouterr().out
    assert {i.arquivo: i.particao for i in ler_manifesto(manifesto)} == antes
    assert saida.splitlines()[0] == f"{len(todos) + 1} itens importados; 0 problemas"


def test_imagem_digitalizada_de_novo_mantem_a_particao(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifesto, todos = _gabarito_particionado(tmp_path, 12)
    antes = {i.arquivo: i for i in ler_manifesto(manifesto)}
    # The image is saved again with one pixel changed; the CSV stays as it is.
    redigitalizada = todos[4]
    caminho = manifesto.parent / redigitalizada.arquivo
    _mudar_um_pixel(caminho)

    capsys.readouterr()
    codigo = _importar(tmp_path / "gabarito.csv", manifesto.parent, manifesto, "--remover-ausentes")
    saida = capsys.readouterr().out
    assert codigo == 0
    depois = {i.arquivo: i for i in ler_manifesto(manifesto)}
    assert set(depois) == set(antes)
    assert depois[redigitalizada.arquivo].sha256 == sha256_arquivo(caminho)
    assert {a: i.particao for a, i in depois.items()} == {a: i.particao for a, i in antes.items()}
    assert "saíram do manifesto" not in saida
    assert f"imagem mudou: {redigitalizada.arquivo}; partição mantida" in saida.splitlines()
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0


def test_imagem_digitalizada_de_novo_sem_particao_nao_diz_que_a_manteve(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=4)
    manifesto = dir_gabarito / "importado.jsonl"
    _escrever_csv(tmp_path / "gabarito.csv", todos)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0  # no partition
    _mudar_um_pixel(dir_gabarito / todos[1].arquivo)
    capsys.readouterr()
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    linhas = capsys.readouterr().out.splitlines()
    assert f"imagem mudou: {todos[1].arquivo}" in linhas
    assert not [linha for linha in linhas if "partição mantida" in linha]


def test_arquivo_com_a_imagem_de_outra_linha_nao_muda_de_particao(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=4)
    manifesto = dir_gabarito / "importado.jsonl"
    _escrever_csv(tmp_path / "gabarito.csv", todos)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    a, b = todos[0], todos[1]
    lado = {a.arquivo: "holdout", b.arquivo: "ajuste"}
    escrever_manifesto(
        manifesto,
        [
            i.model_copy(update={"particao": lado.get(i.arquivo, "ajuste")})
            for i in ler_manifesto(manifesto)
        ],
    )
    antes = {i.arquivo: i for i in ler_manifesto(manifesto)}

    # a.png's file now holds b.png's image; the CSV is unchanged.
    original = (dir_gabarito / a.arquivo).read_bytes()
    shutil.copyfile(dir_gabarito / b.arquivo, dir_gabarito / a.arquivo)
    capsys.readouterr()
    codigo = _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto, "--remover-ausentes")
    saida = capsys.readouterr().out
    assert codigo == 1
    assert [linha for linha in saida.splitlines() if linha.startswith(f"  {a.arquivo}: ")]
    assert "saíram do manifesto" not in saida
    depois = ler_manifesto(manifesto)
    assert [i.arquivo for i in depois].count(a.arquivo) == 1
    assert {i.arquivo: i for i in depois} == antes

    # With a.png's own image back, a clean run keeps it in holdout.
    (dir_gabarito / a.arquivo).write_bytes(original)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto, "--remover-ausentes") == 0
    saida = capsys.readouterr().out
    assert "imagem mudou" not in saida and "saíram do manifesto" not in saida
    assert {i.arquivo: i.particao for i in ler_manifesto(manifesto)} == {
        arquivo: i.particao for arquivo, i in antes.items()
    }
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0


def _item(arquivo: str, sha: str, particao: str | None, origem: str) -> ItemGabarito:
    return ItemGabarito.model_validate(
        {
            "arquivo": arquivo,
            "sha256": sha,
            "tipo_documento": "CPF",
            "subtipo": "CPF_CARTAO",
            "uf": "NAO_IDENTIFICADO",
            "lado": "FRENTE",
            "qualidade": "foto",
            "particao": particao,
            "campos": {},
            "origem": origem,
        }
    )


def test_mescla_casa_pelo_sha256_e_nao_pelo_caminho() -> None:
    anteriores = [_item("antigo/a.png", "a" * 64, "holdout", "importado:g.csv")]
    novos = [_item("novo/a.png", "a" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, anteriores, {"g.csv"})
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [("novo/a.png", "holdout")]
    assert resultado.problemas == [] and resultado.sem_linha == []


def test_mescla_nao_duplica_imagem_de_caso_de_revisao() -> None:
    revisado = _item("imagens/revisao/c.png", "c" * 64, "ajuste", "revisao:caso-1")
    novos = [_item("c.png", "c" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, [revisado], {"g.csv"})
    assert resultado.itens == [revisado]
    assert len(resultado.problemas) == 1 and resultado.problemas[0].startswith("c.png: ")
    assert resultado.sem_linha == []


def test_mescla_imagem_em_particoes_diferentes_com_nome_novo_e_problema() -> None:
    a = _item("a.png", "a" * 64, "ajuste", "importado:g.csv")
    b = _item("b.png", "a" * 64, "holdout", "importado:g.csv")
    novos = [_item("c.png", "a" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"}, remover_ausentes=True)
    # Which side would the new name take? Neither: reported, and each old item stays.
    assert resultado.itens == [a, b]
    assert len(resultado.problemas) == 1 and resultado.problemas[0].startswith("c.png: ")
    assert resultado.removidos == []


def test_mescla_renomeacao_casa_com_o_item_que_sobrou() -> None:
    a = _item("a.png", "a" * 64, "ajuste", "importado:g.csv")
    b = _item("b.png", "a" * 64, "ajuste", "importado:g.csv")
    # a.png is unchanged and b.png was renamed to c.png.
    novos = [
        _item("c.png", "a" * 64, None, "importado:g.csv"),
        _item("a.png", "a" * 64, None, "importado:g.csv"),
    ]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"})
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [
        ("c.png", "ajuste"),
        ("a.png", "ajuste"),
    ]
    assert resultado.problemas == [] and resultado.sem_linha == []


def test_mescla_copia_extra_leva_a_particao_da_imagem() -> None:
    a = _item("a.png", "a" * 64, "holdout", "importado:g.csv")
    novos = [
        _item("a.png", "a" * 64, None, "importado:g.csv"),
        _item("copia.png", "a" * 64, None, "importado:g.csv"),
    ]
    resultado = mesclar_com_anterior(novos, [a], {"g.csv"})
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [
        ("a.png", "holdout"),
        ("copia.png", "holdout"),
    ]
    assert resultado.problemas == [] and resultado.sem_linha == []


def test_mescla_nao_some_com_item_repetido_sem_linha() -> None:
    a = _item("a.png", "a" * 64, "ajuste", "importado:g.csv")
    b = _item("b.png", "a" * 64, "ajuste", "importado:g.csv")
    resultado = mesclar_com_anterior(
        [_item("a.png", "a" * 64, None, "importado:g.csv")], [a, b], {"g.csv"}
    )
    # b.png has no row: kept and listed, not swallowed by a.png's row.
    assert [i.arquivo for i in resultado.itens] == ["a.png", "b.png"]
    assert resultado.sem_linha == ["b.png"]


def test_mescla_imagem_nova_no_mesmo_arquivo_leva_a_particao() -> None:
    anteriores = [_item("a.png", "a" * 64, "holdout", "importado:g.csv")]
    novos = [_item("a.png", "b" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, anteriores, {"g.csv"}, remover_ausentes=True)
    assert [(i.sha256, i.particao) for i in resultado.itens] == [("b" * 64, "holdout")]
    assert resultado.imagens_mudaram == [("a.png", "holdout")]
    # Without a partition before, there is none to keep.
    sem_particao = [_item("a.png", "a" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, sem_particao, {"g.csv"})
    assert resultado.imagens_mudaram == [("a.png", None)]
    assert resultado.problemas == [] and resultado.removidos == []


def test_mescla_arquivo_com_a_imagem_de_outra_linha_e_problema() -> None:
    a = _item("a.png", "a" * 64, "holdout", "importado:g.csv")
    b = _item("b.png", "b" * 64, "ajuste", "importado:g.csv")
    # a.png's file now holds b.png's image.
    novos = [
        _item("a.png", "b" * 64, None, "importado:g.csv"),
        _item("b.png", "b" * 64, None, "importado:g.csv"),
    ]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"}, remover_ausentes=True)
    assert len(resultado.problemas) == 1 and resultado.problemas[0].startswith("a.png: ")
    assert [(i.arquivo, i.sha256, i.particao) for i in resultado.itens] == [
        ("b.png", "b" * 64, "ajuste"),
        ("a.png", "a" * 64, "holdout"),
    ]
    assert resultado.removidos == []


def test_mescla_imagem_movida_para_o_arquivo_de_outro_item_e_problema() -> None:
    a = _item("a.png", "a" * 64, "holdout", "importado:g.csv")
    b = _item("b.png", "b" * 64, "ajuste", "importado:g.csv")
    # b.png's image was saved over a.png, and b.png's row is gone.
    novos = [_item("a.png", "b" * 64, None, "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"}, remover_ausentes=True)
    assert len(resultado.problemas) == 1 and resultado.problemas[0].startswith("a.png: ")
    assert resultado.itens == [a, b]
    assert resultado.removidos == []


def test_mescla_recusa_em_cadeia_nao_deixa_item_sem_substituto() -> None:
    a = _item("a.png", "a" * 64, "holdout", "importado:g.csv")
    b = _item("b.png", "b" * 64, "ajuste", "importado:g.csv")
    # b.png's image was saved over a.png, and b.png holds a new image. Refusing a.png's row
    # leaves b.png's old item unreplaced, so b.png's row is refused too.
    novos = [
        _item("a.png", "b" * 64, None, "importado:g.csv"),
        _item("b.png", "c" * 64, None, "importado:g.csv"),
    ]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"}, remover_ausentes=True)
    assert [p.split(":")[0] for p in resultado.problemas] == ["a.png", "b.png"]
    assert resultado.itens == [a, b]
    assert resultado.removidos == [] and resultado.imagens_mudaram == []


def test_mescla_arquivos_trocados_casam_pela_imagem() -> None:
    # The two files swapped contents: each row follows its image, not its name.
    a = _item("a.png", "a" * 64, "ajuste", "importado:g.csv")
    b = _item("b.png", "b" * 64, "holdout", "importado:g.csv")
    novos = [
        _item("a.png", "b" * 64, None, "importado:g.csv"),
        _item("b.png", "a" * 64, None, "importado:g.csv"),
    ]
    resultado = mesclar_com_anterior(novos, [a, b], {"g.csv"}, remover_ausentes=True)
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [
        ("a.png", "holdout"),
        ("b.png", "ajuste"),
    ]
    assert resultado.imagens_mudaram == [] and resultado.removidos == []


def test_mescla_nao_descarta_em_silencio_item_com_a_imagem_de_um_caso_de_revisao() -> None:
    # The old manifest already has the image twice: a review case and an imported item.
    revisado = _item("imagens/revisao/c.png", "c" * 64, "ajuste", "revisao:caso-1")
    importado = _item("c.png", "c" * 64, "holdout", "importado:g.csv")
    novos = [_item("c.png", "c" * 64, None, "importado:g.csv")]
    for remover in (False, True):
        resultado = mesclar_com_anterior(
            novos, [revisado, importado], {"g.csv"}, remover_ausentes=remover
        )
        # The row is refused, and the old imported item is kept and listed, not lost.
        assert resultado.itens == [revisado, importado]
        assert len(resultado.problemas) == 1
        assert resultado.removidos == [] and resultado.sem_linha == ["c.png"]


def test_mescla_sem_particao_anterior_aceita_a_do_csv() -> None:
    anteriores = [_item("a.png", "a" * 64, None, "importado:g.csv")]
    novos = [_item("a.png", "a" * 64, "holdout", "importado:g.csv")]
    resultado = mesclar_com_anterior(novos, anteriores, {"g.csv"})
    assert [i.particao for i in resultado.itens] == ["holdout"] and resultado.problemas == []


def test_mescla_so_remove_com_a_opcao_e_so_itens_dos_csvs_lidos() -> None:
    lido = _item("a.png", "a" * 64, "ajuste", "importado:a.csv")
    outro = _item("b.png", "b" * 64, "holdout", "importado:b.csv")
    sem_nome = _item("s.png", "5" * 64, "holdout", "importado:")
    anteriores = [lido, outro, sem_nome]
    # By default nothing is dropped; the item of the CSV read is listed.
    resultado = mesclar_com_anterior([], anteriores, {"a.csv"})
    assert resultado.itens == anteriores
    assert resultado.removidos == [] and resultado.sem_linha == ["a.png"]
    # With the option, only the item of the CSV read goes.
    resultado = mesclar_com_anterior([], anteriores, {"a.csv"}, remover_ausentes=True)
    assert resultado.itens == [outro, sem_nome]
    assert resultado.problemas == [] and resultado.removidos == ["a.png"]
    assert resultado.sem_linha == []


def test_mescla_imagem_que_mudou_de_csv_leva_a_particao() -> None:
    # The row moved from the RG_ANTIGO CSV to the CIN one; only the CIN CSV is read.
    anteriores = [_item("a.png", "a" * 64, "holdout", "importado:RG_ANTIGO.csv")]
    novos = [_item("a.png", "a" * 64, None, "importado:CIN.csv")]
    resultado = mesclar_com_anterior(novos, anteriores, {"CIN.csv"}, remover_ausentes=True)
    assert [(i.origem, i.particao) for i in resultado.itens] == [("importado:CIN.csv", "holdout")]
    assert resultado.problemas == [] and resultado.removidos == []


def test_mescla_com_problema_nao_remove_nada() -> None:
    sumiu = _item("b.png", "b" * 64, "ajuste", "importado:a.csv")
    # A problem while reading the CSVs (reported by the caller).
    resultado = mesclar_com_anterior(
        [], [sumiu], {"a.csv"}, houve_problemas=True, remover_ausentes=True
    )
    assert resultado.itens == [sumiu]
    assert resultado.removidos == [] and resultado.sem_linha == ["b.png"]
    # A problem found by the merge itself (a conflicting partition).
    conflito = _item("a.png", "a" * 64, "holdout", "importado:a.csv")
    novos = [_item("a.png", "a" * 64, "ajuste", "importado:a.csv")]
    resultado = mesclar_com_anterior(novos, [conflito, sumiu], {"a.csv"}, remover_ausentes=True)
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [
        ("a.png", "holdout"),
        ("b.png", "ajuste"),
    ]
    assert len(resultado.problemas) == 1
    assert resultado.removidos == [] and resultado.sem_linha == ["b.png"]


def test_manifesto_ilegivel_nao_e_sobrescrito(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dir_gabarito = tmp_path / "gabarito"
    todos = sintetico.gerar(dir_gabarito, quantidade=4)
    _escrever_csv(tmp_path / "lote.csv", todos)
    manifesto = dir_gabarito / "importado.jsonl"
    cpf = sintetico.gerar_cpf(random.Random(3))
    conteudo = f'{{"arquivo": "x.png", "campos": {{"cpf": {{"valor": "{cpf}"}}}}}}\n'
    manifesto.write_text(conteudo, encoding="utf-8")
    capsys.readouterr()
    assert _importar(tmp_path / "lote.csv", dir_gabarito, manifesto) == 2
    saida = capsys.readouterr()
    assert manifesto.read_text(encoding="utf-8") == conteudo
    # The line, then the path and type of each problem: never the values.
    assert "importado.jsonl:1: sha256: missing;" in saida.err
    assert "nada gravado" in saida.err
    assert cpf not in saida.out + saida.err


def test_caixa_invalida_nao_expoe_a_celula(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A value typed in a box column (a shifted column, say) is not echoed by the error."""
    imagens = tmp_path / "imagens"
    imagens.mkdir()
    Image.new("RGB", (40, 30), "white").save(imagens / "a.png")
    cpf = sintetico.gerar_cpf(random.Random(17))
    caminho_csv = tmp_path / "lote.csv"
    caminho_csv.write_text(
        "arquivo;tipo_documento;subtipo;uf;lado;qualidade;campo:cpf;caixa:cpf\n"
        f"a.png;CPF;CPF_CARTAO;SP;FRENTE;foto;{cpf};{cpf}\n",
        encoding="utf-8",
    )
    capsys.readouterr()
    assert _importar(caminho_csv, imagens, tmp_path / "manifesto.jsonl") == 1
    saida = capsys.readouterr()
    assert cpf not in saida.out + saida.err
    assert "linha 2: ValueError: caixa inválida (use x,y,largura,altura)" in saida.out
