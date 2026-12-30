"""An invalid manifest line is reported without the values it holds (invariant 10).

The error names the file, the line, and the field path and error type of each problem;
never the input value nor pydantic's message text. Synthetic data only.
"""

from __future__ import annotations

import json
import re
import traceback
from pathlib import Path
from typing import Any

import pytest

from avaliacao.cli import main_avaliar, main_gabarito
from avaliacao.gabarito import ItemGabarito, ManifestoInvalido, ValorGabarito, ler_manifesto
from tests.conftest import NOME_SINTETICO, cpf_sintetico

CPF = cpf_sintetico(11)
DIGITOS = re.sub(r"\D", "", CPF)
# Every form a value can take in an error: formatted, digits only, as an int, each word of
# the name (a truncated echo can cut the name in half).
SEGREDOS = (CPF, DIGITOS, str(int(DIGITOS)), *NOME_SINTETICO.split())


def _item(**mudancas: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "arquivo": "rg/0001_verso.png",
        "sha256": "0" * 64,
        "tipo_documento": "IDENTITY_DOCUMENT",
        "subtipo": "RG_ANTIGO",
        "uf": "SP",
        "lado": "VERSO",
        "qualidade": "foto",
        "campos": {"cpf": {"valor": CPF}, "nome": {"valor": NOME_SINTETICO}},
    }
    return item | mudancas


def _manifesto(tmp_path: Path, linha_invalida: str) -> Path:
    """A valid first line, then the invalid one: the error must name line 2."""
    caminho = tmp_path / "gabarito" / "manifesto.jsonl"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(_item()) + "\n" + linha_invalida + "\n", encoding="utf-8")
    return caminho


def _sem_entrada(texto: str) -> None:
    for segredo in SEGREDOS:
        assert segredo not in texto
    assert "input_value" not in texto


def _sem_valores(texto: str) -> None:
    _sem_entrada(texto)
    assert "Input should" not in texto  # pydantic's message text


LINHAS_INVALIDAS = {
    # A CPF typed as a number: the value sits in `input_value`.
    "cpf_como_numero": (
        json.dumps(_item(campos={"cpf": {"valor": int(DIGITOS)}})),
        "campos.cpf.valor: string_type",
    ),
    # A model validator fails: the input echoed is the whole field, value included.
    "status_com_valor": (
        json.dumps(_item(campos={"nome": {"status": "AUSENTE", "valor": NOME_SINTETICO}})),
        "campos.nome: value_error",
    ),
    # An unknown key is data too: the path shows it as `?`.
    "chave_desconhecida": (
        json.dumps(_item(campos={"cpf": {"valor": CPF, "texto": NOME_SINTETICO}})),
        "campos.cpf.?: extra_forbidden",
    ),
    # A model-level validator fails: the input echoed is the whole line.
    "subtipo_de_outro_tipo": (json.dumps(_item(tipo_documento="CPF")), "value_error"),
    # Invalid JSON: pydantic echoes the start and the end of the line.
    "json_truncado": (json.dumps(_item())[:-3], "json_invalid"),
    # A value used as a key: the path itself would carry it.
    "valor_como_chave": (
        json.dumps(_item(campos={CPF: {"valor": 1}})),
        "campos.?.valor: string_type",
    ),
}


@pytest.mark.parametrize(
    ("linha", "problema"), LINHAS_INVALIDAS.values(), ids=LINHAS_INVALIDAS.keys()
)
def test_linha_invalida_nao_expoe_valores(tmp_path: Path, linha: str, problema: str) -> None:
    caminho = _manifesto(tmp_path, linha)
    with pytest.raises(ValueError) as info:
        ler_manifesto(caminho)
    mensagem = str(info.value)
    _sem_valores(mensagem + "".join(traceback.format_exception(info.value)))
    assert mensagem.startswith("manifesto.jsonl:2: ")
    assert problema in mensagem


def test_erro_do_manifesto_nao_carrega_a_validacao_original(tmp_path: Path) -> None:
    linha, _ = LINHAS_INVALIDAS["cpf_como_numero"]
    with pytest.raises(ManifestoInvalido) as info:
        ler_manifesto(_manifesto(tmp_path, linha))
    assert (info.value.arquivo, info.value.linha) == ("manifesto.jsonl", 2)
    assert info.value.problemas == ("campos.cpf.valor: string_type",)
    # Nothing a traceback printer or an error tracker could walk back to.
    assert info.value.__cause__ is None
    assert info.value.__context__ is None


def test_modelos_do_gabarito_escondem_a_entrada_nos_erros() -> None:
    """Second layer: a ValidationError raised elsewhere (CSV importer, review import)
    does not echo the input either; its message text stays as useful as before."""
    with pytest.raises(ValueError, match="não pode ter valor") as info:
        ItemGabarito.model_validate(
            _item(campos={"nome": {"status": "AUSENTE", "valor": NOME_SINTETICO}})
        )
    _sem_entrada(str(info.value))
    with pytest.raises(ValueError) as info:
        ValorGabarito.model_validate({"valor": int(DIGITOS)})
    _sem_entrada(str(info.value))


def test_campo_fora_do_subtipo_nao_cita_a_chave() -> None:
    """A key of `campos` is data: the model validator counts the unknown keys instead of
    quoting them."""
    with pytest.raises(ValueError, match="1 campos fora do subtipo RG_ANTIGO") as info:
        ItemGabarito.model_validate(_item(campos={CPF: {"valor": "1"}}))
    _sem_entrada(str(info.value))


def test_linha_fora_de_utf8_e_linha_invalida(tmp_path: Path) -> None:
    """A manifest saved by a spreadsheet in Latin-1: the error names the line, like any
    other invalid line, and callers handle one error type."""
    caminho = _manifesto(tmp_path, "")
    linha = json.dumps(_item(campos={"nome": {"valor": "ZILÃVO PERENU"}}), ensure_ascii=False)
    with caminho.open("ab") as arquivo:
        arquivo.write(linha.encode("latin-1") + b"\n")
    with pytest.raises(ManifestoInvalido) as info:
        ler_manifesto(caminho)
    assert str(info.value) == "manifesto.jsonl:3: json_invalid"


COMANDOS = {
    "validar": ["validar"],
    "particionar": ["particionar"],
    "estratificar": ["estratificar", "--saida", "{saida}"],
    "apagar-campos": ["apagar-campos", "--saida", "{saida}"],
}


@pytest.mark.parametrize("comando", COMANDOS.values(), ids=COMANDOS.keys())
def test_cli_do_gabarito_recusa_manifesto_invalido_sem_valores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], comando: list[str]
) -> None:
    linha, _ = LINHAS_INVALIDAS["cpf_como_numero"]
    caminho = _manifesto(tmp_path, linha)
    antes = caminho.read_text(encoding="utf-8")
    saida = tmp_path / "saida"
    argv = [comando[0], "--manifesto", str(caminho)]
    argv += [a.format(saida=saida) for a in comando[1:]]
    capsys.readouterr()
    # 2, like the unreadable manifest of `importar-csv`: bad input, nothing done.
    assert main_gabarito(argv) == 2
    capturado = capsys.readouterr()
    _sem_valores(capturado.out + capturado.err)
    assert "manifesto.jsonl:2: campos.cpf.valor: string_type" in capturado.err
    assert caminho.read_text(encoding="utf-8") == antes
    assert not saida.exists()


def test_avaliar_recusa_manifesto_invalido_sem_valores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    linha, _ = LINHAS_INVALIDAS["status_com_valor"]
    caminho = _manifesto(tmp_path, linha)
    config = tmp_path / "config.toml"
    config.write_text(
        f'nome = "cli"\ngabarito = "{caminho.as_posix()}"\n'
        f'saida = "{(tmp_path / "saida").as_posix()}"\n'
        '[settings]\nleitor_visual_provider = "fake"\nleitor_texto_provider = "fake"\n'
        'localizador_provider = "fake"\n'
        f'fake_gravacoes_dir = "{(tmp_path / "gravacoes").as_posix()}"\n',
        encoding="utf-8",
    )
    capsys.readouterr()
    assert main_avaliar(["--config", str(config), "--particao", "ajuste"]) == 2
    capturado = capsys.readouterr()
    _sem_valores(capturado.out + capturado.err)
    assert "manifesto.jsonl:2: campos.nome: value_error" in capturado.err
    assert not (tmp_path / "saida").exists()


def test_linha_so_de_espacos_unicode_e_pulada(tmp_path: Path) -> None:
    """A line of only non-breaking spaces (an editor leaves them) is blank, as in text mode."""
    caminho = _manifesto(tmp_path, "\u00a0 \u00a0")
    assert [i.arquivo for i in ler_manifesto(caminho)] == ["rg/0001_verso.png"]
