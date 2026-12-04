"""Modelos em branco do gabarito: colunas iguais às definições e ciclo preencher → importar."""

from __future__ import annotations

import csv
from pathlib import Path

from app.api.contrato import Subtipo
from app.schemas.campos import campos_do_subtipo
from avaliacao import modelo_gabarito, sintetico
from avaliacao.cli import main_gabarito
from avaliacao.gabarito import ler_manifesto

REPO = Path(__file__).resolve().parents[1]


def _cabecalho(caminho: Path) -> list[str]:
    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        return next(csv.reader(arquivo, delimiter=";"))


def test_um_modelo_por_subtipo_com_as_colunas_da_definicao(tmp_path: Path) -> None:
    gerados = modelo_gabarito.gerar(tmp_path)
    assert {p.name for p in gerados} == {
        *(f"{s.value}.csv" for s in modelo_gabarito.subtipos()),
        "campos.md",
    }
    md = (tmp_path / "campos.md").read_text(encoding="utf-8")
    for subtipo in modelo_gabarito.subtipos():
        cabecalho = _cabecalho(tmp_path / f"{subtipo.value}.csv")
        assert cabecalho[:6] == list(modelo_gabarito.COLUNAS_FIXAS)
        assert cabecalho[6:] == [f"campo:{d.nome}" for d in campos_do_subtipo(subtipo)]
        for d in campos_do_subtipo(subtipo):
            assert f"`{d.nome}`" in md
    # Os derivados da CTPS digital não entram no gabarito.
    assert "campo:numero_ctps" not in _cabecalho(tmp_path / "CTPS_DIGITAL.csv")


def test_modelos_versionados_estao_em_dia(tmp_path: Path) -> None:
    # docs/modelo-gabarito/ é gerado: se a definição dos campos mudar, regenere com
    # `uv run gabarito modelo --saida docs/modelo-gabarito`.
    modelo_gabarito.gerar(tmp_path)
    versionados = REPO / "docs" / "modelo-gabarito"
    for gerado in tmp_path.iterdir():
        assert (versionados / gerado.name).read_bytes() == gerado.read_bytes(), gerado.name


def _preencher(modelos: Path, dir_gabarito: Path) -> None:
    """Preenche os modelos com os itens do gabarito sintético, como faria uma pessoa."""
    itens = ler_manifesto(dir_gabarito / "manifesto.jsonl")
    for subtipo in modelo_gabarito.subtipos():
        caminho = modelos / f"{subtipo.value}.csv"
        colunas = _cabecalho(caminho)
        linhas = []
        for item in (i for i in itens if i.subtipo is subtipo):
            fixas = [
                item.arquivo,
                item.tipo_documento.value,
                subtipo.value,
                item.uf.value,
                item.lado.value,
                item.qualidade,
            ]
            campos = []
            for coluna in colunas[6:]:
                esperado = item.campos.get(coluna.removeprefix("campo:"))
                if esperado is None:
                    campos.append("")
                elif esperado.tem_valor:
                    campos.append(esperado.valor or "")
                else:
                    campos.append(esperado.status)
            linhas.append(fixas + campos)
        with caminho.open("a", encoding="utf-8-sig", newline="") as arquivo:
            escritor = csv.writer(arquivo, delimiter=";")
            escritor.writerows(linhas)
            escritor.writerow([""] * len(colunas))  # linha em branco que o Excel deixa


def test_preencher_os_modelos_e_importar_a_pasta(tmp_path: Path) -> None:
    dir_gabarito = tmp_path / "gabarito"
    originais = sintetico.gerar(dir_gabarito, quantidade=24)
    modelos = tmp_path / "modelos"
    modelo_gabarito.gerar(modelos)
    _preencher(modelos, dir_gabarito)

    manifesto = dir_gabarito / "importado.jsonl"
    codigo = main_gabarito(
        ["importar-csv", "--csv", str(modelos), "--imagens", str(dir_gabarito),
         "--saida", str(manifesto)]
    )  # fmt: skip
    assert codigo == 0
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0
    importados = {i.arquivo: i for i in ler_manifesto(manifesto)}
    assert set(importados) == {i.arquivo for i in originais}
    for original in originais:
        novo = importados[original.arquivo]
        assert (novo.subtipo, novo.uf, novo.lado, novo.qualidade) == (
            original.subtipo,
            original.uf,
            original.lado,
            original.qualidade,
        )
        assert {k: (v.status, v.valor) for k, v in novo.campos.items()} == {
            k: (v.status, v.valor) for k, v in original.campos.items()
        }


def test_mesma_imagem_em_dois_csvs_e_apontada(tmp_path: Path, capsys) -> None:
    dir_gabarito = tmp_path / "gabarito"
    sintetico.gerar(dir_gabarito, quantidade=24)
    modelos = tmp_path / "modelos"
    modelo_gabarito.gerar(modelos)
    _preencher(modelos, dir_gabarito)
    # Copia uma linha do CPF_CARTAO para o CPF_DIGITAL (mesma imagem, subtipo errado).
    cpf = (modelos / "CPF_CARTAO.csv").read_text(encoding="utf-8-sig").splitlines()[1]
    with (modelos / "CPF_DIGITAL.csv").open("a", encoding="utf-8", newline="") as arquivo:
        arquivo.write(cpf.replace(Subtipo.CPF_CARTAO.value, Subtipo.CPF_DIGITAL.value) + "\r\n")
    codigo = main_gabarito(
        ["importar-csv", "--csv", str(modelos), "--imagens", str(dir_gabarito),
         "--saida", str(tmp_path / "m.jsonl")]
    )  # fmt: skip
    assert codigo == 1
    assert "já está em" in capsys.readouterr().out
