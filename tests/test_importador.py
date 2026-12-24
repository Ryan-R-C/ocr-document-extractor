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

from avaliacao import sintetico
from avaliacao.cli import main_gabarito
from avaliacao.gabarito import ItemGabarito, escrever_manifesto, ler_manifesto, sha256_arquivo
from avaliacao.importador import mesclar_com_anterior

_FIXAS = ["arquivo", "tipo_documento", "subtipo", "uf", "lado", "qualidade", "particao"]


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


def _importar(csv_: Path, imagens: Path, saida: Path) -> int:
    return main_gabarito(
        ["importar-csv", "--csv", str(csv_), "--imagens", str(imagens), "--saida", str(saida)]
    )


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
    # The conflict is a problem, so this run removes nothing: the removed row stays, with
    # its partition, and the output says the removals were skipped.
    assert itens[removido.sha256].particao == atribuidas[removido.sha256]
    assert "saíram do manifesto" not in saida
    assert "remoções não aplicadas" in saida

    # With the CSV fixed, a clean re-import applies the removal and lists it by `arquivo`.
    _escrever_csv(tmp_path / "gabarito.csv", lote2)
    assert _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto) == 0
    saida_limpa = capsys.readouterr().out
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

    # The image of one row was moved away; the CSV still points to the old path.
    movida = todos[3]
    (dir_gabarito / movida.arquivo).rename(tmp_path / "movida.png")
    capsys.readouterr()
    codigo = _importar(tmp_path / "gabarito.csv", dir_gabarito, manifesto)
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
    # Nothing is listed as removed for the other CSV.
    assert not [i.arquivo for i in lote_b if i.arquivo in saida]
    assert "saíram do manifesto" not in saida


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
    itens, problemas, removidos, _ = mesclar_com_anterior(novos, anteriores, {"g.csv"})
    assert [(i.arquivo, i.particao) for i in itens] == [("novo/a.png", "holdout")]
    assert problemas == [] and removidos == []


def test_mescla_nao_duplica_imagem_de_caso_de_revisao() -> None:
    revisado = _item("imagens/revisao/c.png", "c" * 64, "ajuste", "revisao:caso-1")
    novos = [_item("c.png", "c" * 64, None, "importado:g.csv")]
    itens, problemas, removidos, _ = mesclar_com_anterior(novos, [revisado], {"g.csv"})
    assert itens == [revisado]
    assert len(problemas) == 1 and "c.png" in problemas[0]
    assert removidos == []


def test_mescla_sem_particao_anterior_aceita_a_do_csv() -> None:
    anteriores = [_item("a.png", "a" * 64, None, "importado:g.csv")]
    novos = [_item("a.png", "a" * 64, "holdout", "importado:g.csv")]
    itens, problemas, _, _ = mesclar_com_anterior(novos, anteriores, {"g.csv"})
    assert [i.particao for i in itens] == ["holdout"] and problemas == []


def test_mescla_so_remove_itens_dos_csvs_lidos() -> None:
    lido = _item("a.png", "a" * 64, "ajuste", "importado:a.csv")
    outro = _item("b.png", "b" * 64, "holdout", "importado:b.csv")
    sem_nome = _item("s.png", "5" * 64, "holdout", "importado:")
    itens, problemas, removidos, _ = mesclar_com_anterior([], [lido, outro, sem_nome], {"a.csv"})
    assert itens == [outro, sem_nome]
    assert problemas == [] and removidos == ["a.png"]


def test_mescla_imagem_que_mudou_de_csv_leva_a_particao() -> None:
    # The row moved from the RG_ANTIGO CSV to the CIN one; only the CIN CSV is read.
    anteriores = [_item("a.png", "a" * 64, "holdout", "importado:RG_ANTIGO.csv")]
    novos = [_item("a.png", "a" * 64, None, "importado:CIN.csv")]
    itens, problemas, removidos, _ = mesclar_com_anterior(novos, anteriores, {"CIN.csv"})
    assert [(i.origem, i.particao) for i in itens] == [("importado:CIN.csv", "holdout")]
    assert problemas == [] and removidos == []


def test_mescla_com_problema_nao_remove_nada() -> None:
    sumiu = _item("b.png", "b" * 64, "ajuste", "importado:a.csv")
    # A problem while reading the CSVs (reported by the caller).
    resultado = mesclar_com_anterior([], [sumiu], {"a.csv"}, houve_problemas=True)
    assert resultado.itens == [sumiu]
    assert resultado.removidos == [] and resultado.remocoes_adiadas == ["b.png"]
    # A problem found by the merge itself (a conflicting partition).
    conflito = _item("a.png", "a" * 64, "holdout", "importado:a.csv")
    novos = [_item("a.png", "a" * 64, "ajuste", "importado:a.csv")]
    resultado = mesclar_com_anterior(novos, [conflito, sumiu], {"a.csv"})
    assert [(i.arquivo, i.particao) for i in resultado.itens] == [
        ("a.png", "holdout"),
        ("b.png", "ajuste"),
    ]
    assert len(resultado.problemas) == 1
    assert resultado.removidos == [] and resultado.remocoes_adiadas == ["b.png"]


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
    assert "importado.jsonl:1" in saida.err
    assert cpf not in saida.out + saida.err
