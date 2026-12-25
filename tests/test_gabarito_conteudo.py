"""`gabarito validar` checks the content of each item, not only its file and hash.

Two gaps make the escaped-error number wrong: a critical field missing from `campos` is
never counted (a wrong approved value goes unseen and the field leaves the denominator), and
a value the field normaliser rejects can never match the normalised output, so it counts as
an escaped error. Messages name the file and the field, never the value (invariant 10).
Synthetic data only.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from avaliacao import campo_apagado, sintetico
from avaliacao.cli import main_gabarito
from avaliacao.gabarito import ItemGabarito, ler_manifesto, verificar_conteudo
from tests.conftest import NOME_SINTETICO, cpf_sintetico

EXEMPLO = Path(__file__).resolve().parents[1] / "docs" / "exemplos" / "exemplo-gabarito"

CPF = cpf_sintetico(11)
# Seed 2 gives a CPF with a leading zero: a spreadsheet that reads it as a number drops it.
CPF_SEM_ZERO = re.sub(r"\D", "", cpf_sintetico(2)).lstrip("0")
DATA_DO_EXCEL = "5/7/2001"  # 05/07/2001 after a spreadsheet reformatted it


def _item(**mudancas: Any) -> ItemGabarito:
    dados: dict[str, Any] = {
        "arquivo": "cpf/0001.png",
        "sha256": "0" * 64,
        "tipo_documento": "CPF",
        "subtipo": "CPF_CARTAO",
        "uf": "SP",
        "lado": "VERSO",
        "qualidade": "foto",
        "campos": {"cpf": {"valor": CPF}, "nome": {"valor": NOME_SINTETICO}},
    }
    return ItemGabarito.model_validate(dados | mudancas)


def test_item_completo_nao_tem_problema() -> None:
    assert verificar_conteudo([_item()]) == []


def test_campo_critico_que_falta_e_um_problema() -> None:
    problemas = verificar_conteudo([_item(campos={"nome": {"valor": NOME_SINTETICO}})])
    assert len(problemas) == 1
    assert problemas[0].startswith("cpf/0001.png: ")
    assert "cpf" in problemas[0].removeprefix("cpf/0001.png: ")


def test_campo_informativo_que_falta_nao_e_problema() -> None:
    assert verificar_conteudo([_item(campos={"cpf": {"valor": CPF}})]) == []


@pytest.mark.parametrize("status", ["AUSENTE", "ILEGIVEL"])
def test_campo_critico_ausente_ou_ilegivel_nao_esta_vazio(status: str) -> None:
    assert verificar_conteudo([_item(campos={"cpf": {"status": status}})]) == []


VALORES_RECUSADOS = {
    # Excel turned 05/07/2001 into 5/7/2001: the date normaliser needs dd/mm/yyyy.
    "data_do_excel": ("data_nascimento", DATA_DO_EXCEL, ("5/7", "2001")),
    # Excel read the CPF as a number and dropped the leading zero: 10 digits.
    "cpf_sem_zero": ("cpf", CPF_SEM_ZERO, (CPF_SEM_ZERO,)),
    # A `?` marks a doubtful character; the rules say ILEGIVEL instead.
    "caractere_duvidoso": ("cpf", CPF[:-1] + "?", (CPF[:-1],)),
}


@pytest.mark.parametrize(
    ("campo", "valor", "segredos"), VALORES_RECUSADOS.values(), ids=VALORES_RECUSADOS.keys()
)
def test_valor_que_o_normalizador_recusa_e_um_problema_sem_o_valor(
    campo: str, valor: str, segredos: tuple[str, ...]
) -> None:
    assert len(CPF_SEM_ZERO) == 10
    campos = {"cpf": {"valor": CPF}, "nome": {"valor": NOME_SINTETICO}, campo: {"valor": valor}}
    problemas = verificar_conteudo([_item(campos=campos)])
    assert len(problemas) == 1
    assert problemas[0].startswith("cpf/0001.png: ")
    assert f"campo {campo} " in problemas[0].removeprefix("cpf/0001.png: ")
    for segredo in (valor, *segredos):
        assert segredo not in problemas[0]


def test_um_problema_por_campo_em_cada_item() -> None:
    itens = [
        _item(campos={"nome": {"valor": NOME_SINTETICO}}),
        _item(
            arquivo="cpf/0002.png",
            campos={"cpf": {"valor": CPF_SEM_ZERO}, "data_nascimento": {"valor": DATA_DO_EXCEL}},
        ),
    ]
    problemas = verificar_conteudo(itens)
    assert len(problemas) == 3
    assert [p.split(":")[0] for p in problemas] == ["cpf/0001.png", *["cpf/0002.png"] * 2]


def test_variante_do_campo_apagado_de_item_completo_nao_tem_problema() -> None:
    """Variants carry every field of their original, with the erased one AUSENTE or
    ILEGIVEL: nothing is missing, so they are checked like any other item."""
    variante = _item(
        arquivo="0001__cpf__apagar.png",
        campos={"cpf": {"status": "AUSENTE"}, "nome": {"valor": NOME_SINTETICO}},
        variante_de="cpf/0001.png",
        campo_apagado="cpf",
    )
    assert verificar_conteudo([variante]) == []


def test_exemplo_da_documentacao_nao_tem_problema() -> None:
    assert verificar_conteudo(ler_manifesto(EXEMPLO / "manifesto-exemplo.jsonl")) == []


def test_gabarito_sintetico_e_suas_variantes_passam_no_validar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 24 items: every fixed case of the generator (blurred field, cropped document) is in.
    itens = sintetico.gerar(tmp_path, quantidade=24)
    assert verificar_conteudo(itens) == []
    capsys.readouterr()
    assert main_gabarito(["validar", "--manifesto", str(tmp_path / "manifesto.jsonl")]) == 0
    assert capsys.readouterr().out.strip() == "ok"
    # The erased-field variants built from it need no exemption either.
    variantes = asyncio.run(campo_apagado.gerar_variantes(itens, tmp_path, tmp_path / "v"))
    assert variantes.itens
    assert verificar_conteudo(variantes.itens) == []


def _manifesto(tmp_path: Path, campos: dict[str, Any]) -> Path:
    """One CPF card whose image exists and matches its hash: only the content can fail."""
    imagem = tmp_path / "cpf" / "0001.png"
    imagem.parent.mkdir(parents=True)
    imagem.write_bytes(b"synthetic image bytes")
    item = _item(sha256=hashlib.sha256(imagem.read_bytes()).hexdigest(), campos=campos)
    caminho = tmp_path / "manifesto.jsonl"
    caminho.write_text(
        json.dumps(item.model_dump(mode="json", exclude_none=True)) + "\n", encoding="utf-8"
    )
    return caminho


def test_validar_recusa_conteudo_ruim_sem_valores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    caminho = _manifesto(
        tmp_path,
        {"nome": {"valor": NOME_SINTETICO}, "data_nascimento": {"valor": DATA_DO_EXCEL}},
    )
    capsys.readouterr()
    assert main_gabarito(["validar", "--manifesto", str(caminho)]) == 1
    capturado = capsys.readouterr()
    linhas = capturado.out.splitlines()
    assert len(linhas) == 3
    assert all(linha.startswith("cpf/0001.png: ") for linha in linhas[:2])
    assert linhas[-1] == "2 problemas"
    for segredo in (DATA_DO_EXCEL, "2001", *NOME_SINTETICO.split()):
        assert segredo not in capturado.out + capturado.err


def test_validar_aceita_conteudo_bom(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    caminho = _manifesto(tmp_path, {"cpf": {"valor": CPF}, "nome": {"valor": NOME_SINTETICO}})
    capsys.readouterr()
    assert main_gabarito(["validar", "--manifesto", str(caminho)]) == 0
    capturado = capsys.readouterr()
    assert capturado.out.strip() == "ok"
    for segredo in (CPF, re.sub(r"\D", "", CPF), *NOME_SINTETICO.split()):
        assert segredo not in capturado.out + capturado.err
