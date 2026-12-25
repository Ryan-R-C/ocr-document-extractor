"""Casos em revisão: exportar para conferência e importar a correção no gabarito."""

from __future__ import annotations

import json
import re
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from app.api.contrato import Subtipo
from app.armazenamento.modelos import CasoRevisao
from app.schemas.campos import campos_do_subtipo
from avaliacao.gabarito import ItemGabarito, ValorGabarito, escrever_manifesto, ler_manifesto
from avaliacao.revisao import CampoCorrigido, Correcao, ErroRevisao, exportar, importar, main
from tests.conftest import (
    NOME_SINTETICO,
    b64,
    cpf_sintetico,
    gravacao_cpf_em_revisao,
    imagem_png,
)


def _caso_em_revisao(cliente, gravar, semente: int = 1) -> tuple[str, bytes]:
    conteudo = imagem_png(300 + semente)
    cpf = cpf_sintetico(semente)
    gravar(conteudo, gravacao_cpf_em_revisao(cpf))
    corpo = cliente.post(
        "/v1/extracoes", json={"tipo_documento": "CPF", "imagem_base64": b64(conteudo)}
    ).json()
    assert corpo["status"] == "REVISAO"
    return cpf, conteudo


def _preencher(pasta: Path, cpf: str) -> None:
    correcao = json.loads((pasta / "correcao.json").read_text())
    correcao["qualidade"] = "foto"
    correcao["campos"]["cpf"] = {"status": "LEGIVEL", "valor": cpf}
    correcao["campos"]["nome"] = {"status": "LEGIVEL", "valor": "LIMO TOVA"}
    correcao["campos"]["data_nascimento"] = {"status": "AUSENTE", "valor": None}
    (pasta / "correcao.json").write_text(json.dumps(correcao))


def test_caso_fora_do_banco_e_recusado_antes_de_gravar(
    cliente, gravar, repositorio, objetos, tmp_path
) -> None:
    # The case row can be gone (removed by `limpeza` after its TTL, or another database):
    # the run must stop before copying the image or touching the manifest, not after.
    cpf, _ = _caso_em_revisao(cliente, gravar)
    pasta = tmp_path / "r" / exportar(repositorio, objetos, tmp_path / "r")[0]
    _preencher(pasta, cpf)
    gabarito = tmp_path / "gabarito"
    gabarito.mkdir()
    escrever_manifesto(gabarito / "manifesto.jsonl", [])
    antes = (gabarito / "manifesto.jsonl").read_bytes()
    repositorio.apagar_caso(pasta.name)
    with pytest.raises(ErroRevisao, match="caso não está no banco") as info:
        importar(pasta, gabarito, repositorio)
    assert info.value.__context__ is None
    assert not (gabarito / "imagens").exists()
    assert (gabarito / "manifesto.jsonl").read_bytes() == antes
    # Without the database the same correction imports.
    assert importar(pasta, gabarito, None).origem == f"revisao:{pasta.name}"


def test_exportar_e_importar(cliente, gravar, repositorio, objetos, tmp_path) -> None:
    cpf, conteudo = _caso_em_revisao(cliente, gravar)
    destino = tmp_path / "revisao"
    ids = exportar(repositorio, objetos, destino)
    assert len(ids) == 1
    pasta = destino / ids[0]
    assert (pasta / "imagem_recebida.png").read_bytes() == conteudo
    assert (pasta / "recortes" / "cpf.png").exists()
    leituras = json.loads((pasta / "leituras.json").read_text())
    assert leituras["ancoragens"]["cpf"]["status"] == "NAO_ANCORADO"
    modelo = json.loads((pasta / "correcao.json").read_text())
    assert modelo["subtipo"] == "CPF_CARTAO"
    # O modelo vem em branco: a conferência não é induzida pelo valor lido.
    assert all(c == {"status": None, "valor": None} for c in modelo["campos"].values())
    assert exportar(repositorio, objetos, destino) == []  # não reexporta

    _preencher(pasta, cpf)
    gabarito = tmp_path / "gabarito"
    item = importar(pasta, gabarito, repositorio)
    assert item.particao == "ajuste" and item.origem == f"revisao:{ids[0]}"
    assert (gabarito / item.arquivo).read_bytes() == conteudo
    assert [i.sha256 for i in ler_manifesto(gabarito / "manifesto.jsonl")] == [item.sha256]
    caso = repositorio.obter_caso(ids[0])
    assert isinstance(caso, CasoRevisao) and caso.situacao == "CONFERIDO" and caso.conferido_em
    assert exportar(repositorio, objetos, tmp_path / "outro") == []  # já conferido
    with pytest.raises(ErroRevisao, match="já está no gabarito"):
        importar(pasta, gabarito, None)


def test_importar_recusa_correcao_incompleta_sem_vazar_valor(
    cliente, gravar, repositorio, objetos, tmp_path
) -> None:
    cpf, _ = _caso_em_revisao(cliente, gravar, 2)
    pasta = tmp_path / "revisao" / exportar(repositorio, objetos, tmp_path / "revisao")[0]
    with pytest.raises(ErroRevisao, match="qualidade"):
        importar(pasta, tmp_path / "gabarito", None)
    _preencher(pasta, cpf)
    correcao = json.loads((pasta / "correcao.json").read_text())
    correcao["campos"]["data_nascimento"] = {"status": "AUSENTE", "valor": cpf}
    (pasta / "correcao.json").write_text(json.dumps(correcao))
    with pytest.raises(ErroRevisao) as erro:
        importar(pasta, tmp_path / "gabarito", None)
    assert cpf not in str(erro.value) and "data_nascimento" in str(erro.value)
    correcao["campos"].pop("data_nascimento")
    (pasta / "correcao.json").write_text(json.dumps(correcao))
    with pytest.raises(ErroRevisao, match="sem status"):
        importar(pasta, tmp_path / "gabarito", None)
    assert not (tmp_path / "gabarito" / "manifesto.jsonl").exists()


def test_importar_confere_a_imagem_do_caso(cliente, gravar, repositorio, objetos, tmp_path) -> None:
    cpf, _ = _caso_em_revisao(cliente, gravar, 3)
    pasta = tmp_path / "r" / exportar(repositorio, objetos, tmp_path / "r")[0]
    _preencher(pasta, cpf)
    (pasta / "imagem_recebida.png").write_bytes(imagem_png(999))
    with pytest.raises(ErroRevisao, match="sha256"):
        importar(pasta, tmp_path / "gabarito", None)


def test_cli_importar_recusa_manifesto_invalido_sem_valores(
    cliente, gravar, repositorio, objetos, settings, tmp_path, monkeypatch, capsys
) -> None:
    cpf, _ = _caso_em_revisao(cliente, gravar, 4)
    pasta = tmp_path / "r" / exportar(repositorio, objetos, tmp_path / "r")[0]
    _preencher(pasta, cpf)
    gabarito = tmp_path / "gabarito"
    gabarito.mkdir()
    manifesto = gabarito / "manifesto.jsonl"
    # Missing fields: pydantic would echo the whole line, CPF included.
    outro_cpf = cpf_sintetico(41)
    conteudo = f'{{"arquivo": "x.png", "campos": {{"cpf": {{"valor": "{outro_cpf}"}}}}}}\n'
    manifesto.write_text(conteudo, encoding="utf-8")
    monkeypatch.setattr("app.config.obter_settings", lambda: settings)
    capsys.readouterr()
    argv = ["importar", "--caso", str(pasta), "--gabarito", str(gabarito), "--sem-banco"]
    # 2, like every command that reads the manifest: bad input, nothing done.
    assert main(argv) == 2
    saida = capsys.readouterr()
    assert outro_cpf not in saida.out + saida.err and cpf not in saida.out + saida.err
    assert "manifesto.jsonl:1: sha256: missing;" in saida.err
    assert manifesto.read_text(encoding="utf-8") == conteudo
    assert [c.name for c in gabarito.iterdir()] == ["manifesto.jsonl"]  # no image copied


# The reviewer's corrected values, synthetic. Every form a value can take in an error:
# formatted, digits only, as an int, each word of the name.
CPF = cpf_sintetico(51)
DIGITOS = re.sub(r"\D", "", CPF)
SEGREDOS = (CPF, DIGITOS, str(int(DIGITOS)), *NOME_SINTETICO.split())


def _sem_entrada(texto: str) -> None:
    for segredo in SEGREDOS:
        assert segredo not in texto
    assert "input_value" not in texto


def _sem_valores(texto: str) -> None:
    _sem_entrada(texto)
    assert "Input should" not in texto  # pydantic's message text


def _json(correcao: dict[str, Any]) -> bytes:
    return json.dumps(correcao, ensure_ascii=False).encode()


Quebra = Callable[[dict[str, Any]], bytes]


def _alterar(caminho: tuple[str, ...], valor: Any) -> Quebra:
    def alterar(correcao: dict[str, Any]) -> bytes:
        alvo = correcao
        for chave in caminho[:-1]:
            alvo = alvo[chave]
        alvo[caminho[-1]] = valor
        return _json(correcao)

    return alterar


def _latin1(correcao: dict[str, Any]) -> bytes:
    correcao["campos"]["nome"]["valor"] = NOME_SINTETICO + " É"
    return json.dumps(correcao, ensure_ascii=False).encode("latin-1")


# What the reviewer wrote, and the problem the error must name instead of the value.
CORRECOES_INVALIDAS: dict[str, tuple[Quebra, str]] = {
    # A CPF typed as a number: pydantic quotes it in `input_value`.
    "cpf_como_numero": (
        _alterar(("campos", "cpf", "valor"), int(DIGITOS)),
        "campos.cpf.valor: string_type",
    ),
    # The name split into a list: the input quoted is the whole list.
    "nome_como_lista": (
        _alterar(("campos", "nome", "valor"), NOME_SINTETICO.split()),
        "campos.nome.valor: string_type",
    ),
    # A value in a closed list: the enum error quotes it.
    "cpf_no_subtipo": (_alterar(("subtipo",), CPF), "subtipo: enum"),
    # An unknown key that is a CPF: the path itself would carry it.
    "cpf_como_chave": (_alterar((CPF,), NOME_SINTETICO), "?: extra_forbidden"),
    "cpf_como_chave_do_campo": (
        _alterar(("campos", "cpf", CPF), NOME_SINTETICO),
        "campos.cpf.?: extra_forbidden",
    ),
    # A key of `campos` that is a CPF: it validates, then is outside the subtype.
    "cpf_como_campo": (
        _alterar(("campos", CPF), {"status": "LEGIVEL", "valor": NOME_SINTETICO}),
        "campos fora do subtipo CPF_CARTAO: ['?']",
    ),
    # A status with a value: the ground-truth model refuses it.
    "ausente_com_valor": (
        _alterar(("campos", "nome"), {"status": "AUSENTE", "valor": NOME_SINTETICO}),
        "campo nome: correção inválida (value_error)",
    ),
    # Truncated JSON: pydantic quotes the start and the end of the document.
    "json_truncado": (lambda correcao: _json(correcao)[:-3], "json_invalid"),
    # Saved in Latin-1 by an editor: a decode error would carry the whole file.
    "fora_de_utf8": (_latin1, "json_invalid"),
}


def _caso_com_correcao(
    cliente, gravar, repositorio, objetos, tmp_path: Path, semente: int, quebrar: Quebra
) -> Path:
    """A case exported for review, its correction filled with the synthetic values above
    and then written by `quebrar`."""
    _caso_em_revisao(cliente, gravar, semente)
    pasta = tmp_path / "r" / exportar(repositorio, objetos, tmp_path / "r")[0]
    correcao = json.loads((pasta / "correcao.json").read_text(encoding="utf-8"))
    correcao["qualidade"] = "foto"
    correcao["campos"] = {
        "cpf": {"status": "LEGIVEL", "valor": CPF},
        "nome": {"status": "LEGIVEL", "valor": NOME_SINTETICO},
        "data_nascimento": {"status": "AUSENTE", "valor": None},
    }
    (pasta / "correcao.json").write_bytes(quebrar(correcao))
    return pasta


@pytest.mark.parametrize(
    ("quebrar", "problema"), CORRECOES_INVALIDAS.values(), ids=CORRECOES_INVALIDAS.keys()
)
def test_correcao_invalida_nao_expoe_valores(
    cliente, gravar, repositorio, objetos, tmp_path, quebrar: Quebra, problema: str
) -> None:
    pasta = _caso_com_correcao(cliente, gravar, repositorio, objetos, tmp_path, 5, quebrar)
    situacao = cast(CasoRevisao, repositorio.obter_caso(pasta.name)).situacao
    with pytest.raises(ErroRevisao) as info:
        importar(pasta, tmp_path / "gabarito", repositorio)
    erro = info.value
    # A refused correction leaves the case as it was in the database too.
    assert cast(CasoRevisao, repositorio.obter_caso(pasta.name)).situacao == situacao
    _sem_valores(str(erro) + repr(erro) + "".join(traceback.format_exception(erro)))
    assert problema in str(erro)
    # Nothing a traceback printer or an error tracker could walk back to: the pydantic
    # error quotes the values, and `from None` only hides it from the printed traceback.
    assert erro.__cause__ is None
    assert erro.__context__ is None
    assert not (tmp_path / "gabarito").exists()


@pytest.mark.parametrize(
    "quebrar", [q for q, _ in CORRECOES_INVALIDAS.values()], ids=CORRECOES_INVALIDAS.keys()
)
def test_cli_importar_recusa_correcao_invalida_sem_valores(
    cliente, gravar, repositorio, objetos, settings, tmp_path, monkeypatch, capsys, quebrar: Quebra
) -> None:
    pasta = _caso_com_correcao(cliente, gravar, repositorio, objetos, tmp_path, 6, quebrar)
    gabarito = tmp_path / "gabarito"
    monkeypatch.setattr("app.config.obter_settings", lambda: settings)
    capsys.readouterr()
    argv = ["importar", "--caso", str(pasta), "--gabarito", str(gabarito), "--sem-banco"]
    assert main(argv) == 1  # ErroRevisao: the correction is refused, nothing done
    saida = capsys.readouterr()
    _sem_valores(saida.out + saida.err)
    assert saida.out.startswith("erro: ")
    assert not gabarito.exists()  # no image copied, no manifest written


def test_campo_de_outro_subtipo_e_nomeado(cliente, gravar, repositorio, objetos, tmp_path) -> None:
    """A field name the code defines is not data: the reviewer is told which one is out.
    Any other key shows as `?`."""
    campo = {"status": "LEGIVEL", "valor": NOME_SINTETICO}

    def quebrar(correcao: dict[str, Any]) -> bytes:
        correcao["campos"] |= {"orgao_emissor": campo, CPF: campo}
        return _json(correcao)

    pasta = _caso_com_correcao(cliente, gravar, repositorio, objetos, tmp_path, 7, quebrar)
    with pytest.raises(ErroRevisao) as info:
        importar(pasta, tmp_path / "gabarito", None)
    assert str(info.value) == "campos fora do subtipo CPF_CARTAO: ['?', 'orgao_emissor']"


def test_modelos_da_correcao_escondem_a_entrada_nos_erros() -> None:
    """Second layer: a ValidationError of the correction models, wherever it is raised or
    printed, does not echo the input; its message text stays as useful as before."""
    with pytest.raises(ValueError, match=r"campos\.cpf\.valor") as info:
        Correcao.model_validate_json(_json({"campos": {"cpf": {"valor": int(DIGITOS)}}}))
    _sem_entrada(str(info.value))
    with pytest.raises(ValueError, match="valid string") as info:
        CampoCorrigido.model_validate({"valor": NOME_SINTETICO.split()})
    _sem_entrada(str(info.value))


def _rg_num_caso_de_cpf(correcao: dict[str, Any]) -> bytes:
    """Every field of RG_ANTIGO filled, but the case is a CPF: the subtype is of another
    document type."""
    correcao["subtipo"] = Subtipo.RG_ANTIGO.value
    correcao["campos"] = {
        d.nome: {"status": "AUSENTE", "valor": None} for d in campos_do_subtipo(Subtipo.RG_ANTIGO)
    }
    correcao["campos"]["cpf"] = {"status": "LEGIVEL", "valor": CPF}
    correcao["campos"]["nome"] = {"status": "LEGIVEL", "valor": NOME_SINTETICO}
    return _json(correcao)


def _gabarito_com_um_item(tmp_path: Path) -> Path:
    """A ground truth that already holds one item, so "unchanged" means byte for byte."""
    manifesto = tmp_path / "gabarito" / "manifesto.jsonl"
    item = ItemGabarito(
        arquivo="rg/0001_verso.png",
        sha256="0" * 64,
        tipo_documento="IDENTITY_DOCUMENT",
        subtipo="RG_ANTIGO",
        uf="SP",
        lado="VERSO",
        qualidade="foto",
        campos={"nome": ValorGabarito(valor="LIMO TOVA")},
    )
    escrever_manifesto(manifesto, [item])
    return manifesto


def test_subtipo_de_outro_tipo_e_recusado_antes_de_gravar(
    cliente, gravar, repositorio, objetos, tmp_path
) -> None:
    pasta = _caso_com_correcao(
        cliente, gravar, repositorio, objetos, tmp_path, 8, _rg_num_caso_de_cpf
    )
    manifesto = _gabarito_com_um_item(tmp_path)
    antes = manifesto.read_bytes()
    with pytest.raises(ErroRevisao, match="subtipo RG_ANTIGO não pertence a CPF") as info:
        importar(pasta, manifesto.parent, None)
    _sem_valores(str(info.value) + "".join(traceback.format_exception(info.value)))
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert not (manifesto.parent / "imagens").exists()  # no image copied
    assert manifesto.read_bytes() == antes


def test_cli_subtipo_de_outro_tipo_sai_com_1_sem_gravar(
    cliente, gravar, repositorio, objetos, settings, tmp_path, monkeypatch, capsys
) -> None:
    pasta = _caso_com_correcao(
        cliente, gravar, repositorio, objetos, tmp_path, 9, _rg_num_caso_de_cpf
    )
    manifesto = _gabarito_com_um_item(tmp_path)
    antes = manifesto.read_bytes()
    monkeypatch.setattr("app.config.obter_settings", lambda: settings)
    capsys.readouterr()
    argv = ["importar", "--caso", str(pasta), "--gabarito", str(manifesto.parent), "--sem-banco"]
    assert main(argv) == 1
    saida = capsys.readouterr()
    _sem_valores(saida.out + saida.err)
    assert saida.out.startswith("erro: ")
    assert not (manifesto.parent / "imagens").exists()
    assert manifesto.read_bytes() == antes


def test_item_invalido_e_recusado_antes_de_gravar(
    cliente, gravar, repositorio, objetos, tmp_path
) -> None:
    """Whatever the ground-truth item refuses is refused before the image is copied and the
    manifest written, as an ErroRevisao without the values. Here, a partition the Python
    API let through (the CLI restricts it)."""
    pasta = _caso_com_correcao(
        cliente, gravar, repositorio, objetos, tmp_path, 10, lambda correcao: _json(correcao)
    )
    manifesto = _gabarito_com_um_item(tmp_path)
    antes = manifesto.read_bytes()
    with pytest.raises(ErroRevisao, match="particao: literal_error") as info:
        importar(pasta, manifesto.parent, None, particao=cast(Any, "teste"))
    _sem_valores(str(info.value) + "".join(traceback.format_exception(info.value)))
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert not (manifesto.parent / "imagens").exists()
    assert manifesto.read_bytes() == antes
