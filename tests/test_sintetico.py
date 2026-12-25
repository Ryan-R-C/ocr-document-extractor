"""Gabarito sintético: bytes determinísticos e os casos que o primeiro lote real mostrou
(campos deduzidos, carimbo da CTPS física, órgão "IIRGD.SSP.<UF>", campo borrado e documento
cortado). Só dados sintéticos."""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from app.api.contrato import MotivoErro, StatusDocumento, StatusLeitura, Subtipo
from app.config import Settings
from app.core import ancoragem as anc
from app.core.erros import FalhaExtracao
from app.core.pipeline import ResultadoPipeline
from app.montagem import criar_esteira
from app.preprocess import documento, qualidade
from app.providers.fake import FakeLeitorTexto, FakeLeitorVisual, gravacoes
from app.providers.fake.gravacoes import Gravacao
from app.providers.interfaces import (
    Caixa,
    CampoLido,
    EtapaVisual,
    Imagem,
    LeituraTexto,
    MetricasChamada,
    ModoChamada,
    Palavra,
    PedidoVisual,
)
from app.regras import digitos
from app.schemas.campos import definicao, nomes_criticos
from avaliacao import campo_apagado, sintetico
from avaliacao.executor import ConfigCampoApagado, _processar
from avaliacao.gabarito import ItemGabarito, ler_manifesto

ANCORADO = anc.StatusAncoragem.ANCORADO


def _hashes(pasta: Path) -> dict[str, str]:
    return {
        str(p.relative_to(pasta)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(pasta.rglob("*"))
        if p.is_file()
    }


def test_mesma_semente_gera_os_mesmos_bytes_em_qualquer_ordem(tmp_path: Path) -> None:
    sintetico.gerar(tmp_path / "a", quantidade=12, semente=11)
    # O ruído antigo (`Image.effect_noise`) vinha do rand() da libc, estado global do
    # processo: qualquer uso dele antes mudava os bytes do PNG. Agora não muda nada.
    Image.effect_noise((64, 64), 20)
    sintetico.gerar(tmp_path / "b", quantidade=12, semente=11)
    a = _hashes(tmp_path / "a")
    assert a == _hashes(tmp_path / "b")
    itens = ler_manifesto(tmp_path / "a" / "manifesto.jsonl")
    variantes = asyncio.run(
        campo_apagado.gerar_variantes(itens, tmp_path / "a", tmp_path / "v", campos_por_item=None)
    )
    assert variantes.itens
    # Manifest, images and recordings, plus one recording per erased-field variant of every
    # critical field.
    assert len(a) == 1 + 2 * 12 + len(variantes.itens)
    sintetico.gerar(tmp_path / "c", quantidade=12, semente=12)
    assert _hashes(tmp_path / "c") != a


# --- Casos do gabarito sintético -----------------------------------------------------------


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory: pytest.TempPathFactory) -> Path:
    destino = tmp_path_factory.mktemp("sintetico")
    sintetico.gerar(destino, quantidade=24)  # os 24 primeiros do `make gabarito-sintetico`
    return destino


@pytest.fixture(scope="module")
def itens(gabarito: Path) -> list[ItemGabarito]:
    return ler_manifesto(gabarito / "manifesto.jsonl")


@pytest.fixture(scope="module")
def resultados(gabarito: Path, itens: list[ItemGabarito]) -> dict[str, ResultadoPipeline]:
    settings = Settings(
        _env_file=None,
        leitor_visual_provider="fake",
        leitor_texto_provider="fake",
        localizador_provider="ocr",
        fake_gravacoes_dir=str(gabarito / "gravacoes"),
    )
    esteira = criar_esteira(settings)
    return {
        i.arquivo: asyncio.run(_processar(esteira, gabarito, i, ModoChamada.PADRAO)) for i in itens
    }


def _gravacao(gabarito: Path, item: ItemGabarito) -> Gravacao:
    gravacao = gravacoes.carregar(gabarito / "gravacoes", item.sha256)
    assert gravacao is not None
    assert gravacao.leitura_visual is not None and gravacao.leitura_texto is not None
    return gravacao


def _ocr(gravacao: Gravacao) -> LeituraTexto:
    assert gravacao.leitura_texto is not None
    return LeituraTexto(
        palavras=[
            Palavra(p.id, p.texto, Caixa(*p.caixa), p.confianca)
            for p in gravacao.leitura_texto.palavras
        ],
        resposta_bruta={},
        metricas=MetricasChamada(provider="t", modelo="t", etapa="leitura_texto"),
    )


def _confirma(item: ItemGabarito, nome: str, valor: str, gravacao: Gravacao) -> str | None:
    """A fonte da dedução (decisão 135) que o OCR gravado oferece para `valor`."""
    defn = definicao(item.subtipo, nome)
    assert defn is not None and defn.deducao is not None
    candidatos = anc.trechos(_ocr(gravacao).palavras, 8)
    achado = anc.confirmar_deducao(defn, valor, candidatos)
    return achado[1] if achado else None


def _de(itens: list[ItemGabarito], origem: str) -> list[ItemGabarito]:
    return [i for i in itens if i.origem == f"sintetico:{origem}"]


def test_todos_os_subtipos_e_casos_fixos(itens: list[ItemGabarito]) -> None:
    assert {i.subtipo for i in itens} == set(Subtipo) - {Subtipo.NAO_IDENTIFICADO}
    for origem in ("frente", "contrato", "cortado", "ilegivel_borrado", "uf_da_naturalidade"):
        assert _de(itens, origem), origem


def test_ctps_fisica_numero_acima_da_linha_e_serie_no_carimbo(
    gabarito: Path, itens: list[ItemGabarito]
) -> None:
    paginas = [
        i for i in itens if i.subtipo is Subtipo.CTPS_FISICA and i.campos["numero_ctps"].tem_valor
    ]
    regiao_ctps = anc.ParametrosAncoragem.de(Settings(_env_file=None), "CTPS_FISICA")
    regiao_padrao = anc.ParametrosAncoragem.de(Settings(_env_file=None), "CNH")
    modelos = set()
    for item in paginas:
        numero, serie, uf = (item.campos[n].valor for n in ("numero_ctps", "serie_ctps", "uf_ctps"))
        assert numero and serie and uf
        # Decisão 131: no gabarito, número e série só com dígitos; a UF vem do carimbo.
        assert numero.isdigit() and serie.isdigit() and uf == item.uf.value
        gravacao = _gravacao(gabarito, item)
        assert gravacao.leitura_visual is not None
        lidos = gravacao.leitura_visual.campos
        # O VLM transcreve o carimbo como está, sem rótulo próprio (campo deduzido).
        if item.origem == "sintetico:exato":
            assert lidos["serie_ctps"].texto_literal == f"{serie}-{uf}"
        assert lidos["serie_ctps"].rotulo_visto == lidos["uf_ctps"].rotulo_visto == ""
        textos = [p.texto for p in _ocr(gravacao).palavras]
        assert f"{serie}-{uf}" in textos and "UF" not in textos
        assert _confirma(item, "serie_ctps", serie, gravacao) == "carimbo"
        assert _confirma(item, "uf_ctps", uf, gravacao) == "carimbo"
        # O número fica acima da linha do rótulo: só a região "acima" da CTPS física ancora.
        lido = CampoLido(StatusLeitura.LEGIVEL, "Número", numero)
        defn = definicao(Subtipo.CTPS_FISICA, "numero_ctps")
        assert defn is not None
        r = anc.ancorar_campo(defn, lido, _ocr(gravacao), regiao_ctps)
        assert (r.status, r.detalhe) == (ANCORADO, "exato")
        assert r.caixa_rotulo is not None and r.caixa_valor is not None
        assert r.caixa_valor.y + r.caixa_valor.altura <= r.caixa_rotulo.y
        r = anc.ancorar_campo(defn, lido, _ocr(gravacao), regiao_padrao)
        assert r.status is not ANCORADO
        # Modelo novo: CPF impresso, número = 7 primeiros dígitos e série = 4 seguintes.
        cpf = item.campos["cpf"]
        if cpf.tem_valor:
            assert cpf.valor is not None
            d = re.sub(r"\D", "", cpf.valor)
            assert (numero, serie) == (d[:7], d[7:11])
        modelos.add(cpf.tem_valor)
    assert modelos == {True, False}


def test_rg_antigo_orgao_e_uf_identificados_no_documento(
    gabarito: Path, itens: list[ItemGabarito]
) -> None:
    rgs = [i for i in itens if i.subtipo is Subtipo.RG_ANTIGO]
    assert {i.lado.value for i in rgs} == {"FRENTE", "VERSO"}
    assert {i.uf.value == "SP" for i in rgs if i.lado.value == "VERSO"} == {True, False}
    for item in rgs:
        uf = item.uf.value
        # Decisão 129: o órgão identificado vale SSP/<UF>, e a UF, a do órgão ou do estado.
        assert item.campos["orgao_emissor"].valor == f"SSP/{uf}"
        assert item.campos["uf_emissao"].valor == uf
        gravacao = _gravacao(gabarito, item)
        assert gravacao.leitura_visual is not None
        lidos = gravacao.leitura_visual.campos
        assert lidos["orgao_emissor"].rotulo_visto == lidos["uf_emissao"].rotulo_visto == ""
        textos = " ".join(p.texto for p in _ocr(gravacao).palavras)
        # Nenhum campo "órgão expedidor" nem "UF" impresso.
        assert "EXPEDIDOR" not in textos.upper() and " UF " not in f" {textos} "
        assert _confirma(item, "orgao_emissor", f"SSP/{uf}", gravacao) == "orgao"
        if item.lado.value == "FRENTE":
            assert "SECRETARIA DA SEGURANCA PUBLICA" in textos and "ESTADO D" in textos
            assert _confirma(item, "uf_emissao", uf, gravacao) == "estado"
            outros = [n for n in item.campos if n not in ("orgao_emissor", "uf_emissao")]
            assert all(item.campos[n].status == "AUSENTE" for n in outros)
            continue
        assert f"IIRGD.SSP.{uf}" in textos
        assert _confirma(item, "uf_emissao", uf, gravacao) == "orgao"
        numero = item.campos["numero_rg"].valor
        if uf == "SP" and numero:
            assert digitos.rg_sp_valido(re.sub(r"[.\-]", "", numero))
        naturalidade = item.campos["naturalidade"].valor
        if naturalidade:
            uf_nat = naturalidade.rsplit(" ", 1)[-1]
            if uf_nat != uf:
                # A UF da naturalidade nunca confirma a de emissão (decisão 135).
                assert _confirma(item, "uf_emissao", uf_nat, gravacao) is None


def _laplaciano(imagem: Image.Image, caixa: tuple[int, int, int, int]) -> float:
    x, y, w, h = caixa
    cinza = np.asarray(imagem.convert("L").crop((x, y, x + w, y + h)), dtype=np.uint8)
    return float(cv2.Laplacian(cinza, cv2.CV_64F).var())


def test_campo_critico_borrado_de_verdade_e_ilegivel(
    gabarito: Path, itens: list[ItemGabarito], resultados: dict[str, ResultadoPipeline]
) -> None:
    for item in _de(itens, "ilegivel_borrado"):
        [nome] = [n for n, v in item.campos.items() if v.status == "ILEGIVEL"]
        assert nome in nomes_criticos(item.subtipo)
        gravacao = _gravacao(gabarito, item)
        assert gravacao.leitura_visual is not None
        assert gravacao.leitura_visual.campos[nome].status is StatusLeitura.ILEGIVEL
        imagem = Image.open(gabarito / item.arquivo)
        legivel = next(n for n, v in item.campos.items() if v.caixa and n != nome)
        # A caixa do campo (do localizador gravado) mostra só borrão; o OCR não lê nada lá.
        assert _laplaciano(imagem, gravacao.caixas[nome]) < 0.1 * _laplaciano(
            imagem, gravacao.caixas[legivel]
        )
        x, y, w, h = gravacao.caixas[nome]
        assert gravacao.leitura_texto is not None
        assert not any(
            x <= p.caixa[0] + p.caixa[2] / 2 <= x + w and y <= p.caixa[1] + p.caixa[3] / 2 <= y + h
            for p in gravacao.leitura_texto.palavras
        )
        falha = resultados[item.arquivo].falha
        assert isinstance(falha, FalhaExtracao)
        assert [(m.codigo, m.campo) for m in falha.motivos] == [
            (MotivoErro.CAMPO_CRITICO_ILEGIVEL, nome)
        ]


def test_documento_cortado_segue_pela_esteira(
    gabarito: Path, itens: list[ItemGabarito], resultados: dict[str, ResultadoPipeline]
) -> None:
    settings = Settings(_env_file=None)
    for item in itens:
        imagem = Image.open(gabarito / item.arquivo).convert("RGB")
        local = documento.localizar(imagem, settings)
        avaliacao = qualidade.avaliar(imagem, local, settings)
        # Nada é recortado (as caixas gravadas valem para a imagem inteira) e só o cartão
        # que sai pela borda fica marcado como cortado.
        assert not local.encontrado
        assert avaliacao.cortado is (item.origem == "sintetico:cortado"), item.arquivo
        assert avaliacao.reprovacoes == []
    for item in _de(itens, "cortado"):
        resultado = resultados[item.arquivo]
        assert resultado.resposta is not None and resultado.rastro.qualidade is not None
        assert resultado.rastro.qualidade.cortado
        for nome in nomes_criticos(item.subtipo):
            assert resultado.rastro.ancoragens[nome].status is ANCORADO, nome


def test_desfechos_dos_casos_novos(
    itens: list[ItemGabarito], resultados: dict[str, ResultadoPipeline]
) -> None:
    for item in _de(itens, "frente"):
        resposta = resultados[item.arquivo].resposta
        assert resposta is not None and resposta.status is StatusDocumento.REVISAO
        ancoragens = resultados[item.arquivo].rastro.ancoragens
        assert ancoragens["orgao_emissor"].detalhe == "deduzido:orgao"
        assert ancoragens["uf_emissao"].detalhe == "deduzido:estado"
    for item in _de(itens, "contrato"):
        falha = resultados[item.arquivo].falha
        assert isinstance(falha, FalhaExtracao)
        assert [m.codigo for m in falha.motivos] == [MotivoErro.LADO_SEM_DADOS]
    for item in _de(itens, "uf_da_naturalidade"):
        resultado = resultados[item.arquivo]
        assert resultado.resposta is not None
        assert resultado.resposta.status is StatusDocumento.REVISAO
        assert resultado.rastro.ancoragens["uf_emissao"].status is not ANCORADO
        assert resultado.resposta.campos["uf_emissao"].valor_normalizado != item.uf.value
    detalhes = {r.detalhe for res in resultados.values() for r in res.rastro.ancoragens.values()}
    assert {"deduzido:orgao", "deduzido:estado", "deduzido:carimbo"} <= detalhes
    # Leitura exata nos layouts novos: aprovado; só o RG fora de SP (sem dígito verificador,
    # número NAO_VERIFICAVEL) fica em revisão.
    novos = {Subtipo.RG_ANTIGO, Subtipo.CTPS_FISICA, Subtipo.CPF_COMPROVANTE, Subtipo.CPF_DIGITAL}
    exatos = [i for i in _de(itens, "exato") if i.subtipo in novos]
    assert {i.subtipo for i in exatos} >= {Subtipo.RG_ANTIGO, Subtipo.CTPS_FISICA}
    for item in exatos:
        resposta = resultados[item.arquivo].resposta
        assert resposta is not None
        if item.subtipo is Subtipo.RG_ANTIGO and item.uf.value != "SP":
            assert resposta.status is StatusDocumento.REVISAO
            assert resposta.campos["numero_rg"].status_validacao.value == "NAO_VERIFICAVEL"
        else:
            assert resposta.status is StatusDocumento.APROVADO, item.arquivo


# --- Erased-field variants ---------------------------------------------------------------------


def _fakes(gabarito: Path) -> tuple[FakeLeitorVisual, FakeLeitorTexto]:
    settings = Settings(_env_file=None, fake_gravacoes_dir=str(gabarito / "gravacoes"))
    return FakeLeitorVisual(settings), FakeLeitorTexto(settings)


def _leitura_fake(
    fakes: tuple[FakeLeitorVisual, FakeLeitorTexto], item: ItemGabarito
) -> tuple[dict[str, Any], list[Palavra]]:
    """What the fakes answer for `item`, looked up as the pipeline does: by the sha256 of
    the received file (`sha256_origem`)."""
    visual, texto = fakes
    imagem = Imagem(b"", "image/png", 1, 1, item.sha256, item.sha256)
    pedido = PedidoVisual(
        etapa=EtapaVisual.LEITURA,
        imagem=imagem,
        tipo_documento=item.tipo_documento,
        schema={},
        nome_schema="teste",
        prompt="",
        modelo=visual.settings.leitor_visual_modelo,
    )
    resposta = asyncio.run(visual.ler(pedido))
    return resposta.dados, asyncio.run(texto.ler(imagem)).palavras


def _centro_dentro(palavra: Palavra, caixa: Caixa) -> bool:
    cx = palavra.caixa.x + palavra.caixa.largura / 2
    cy = palavra.caixa.y + palavra.caixa.altura / 2
    return caixa.x <= cx <= caixa.x + caixa.largura and caixa.y <= cy <= caixa.y + caixa.altura


@pytest.mark.parametrize("campos_por_item", [1, 2, 0])
def test_toda_configuracao_do_campo_apagado_tem_gravacao(
    gabarito: Path, itens: list[ItemGabarito], tmp_path: Path, campos_por_item: int
) -> None:
    # Any `campos_por_item` (0 = every critical field) and any subset of methods: a variant
    # with no recording would be refused with NENHUM_DOCUMENTO and never read, and the run
    # would still report "0 hallucinations".
    config = ConfigCampoApagado(campos_por_item=campos_por_item)
    variantes = asyncio.run(
        campo_apagado.gerar_variantes(
            itens, gabarito, tmp_path, config.metodos, None, config.campos_por_item or None
        )
    )
    assert variantes.itens
    sem_gravacao = [
        v.arquivo
        for v in variantes.itens
        if gravacoes.carregar(gabarito / "gravacoes", v.sha256) is None
    ]
    assert sem_gravacao == []


def test_variantes_do_campo_apagado_tem_gravacao_honesta(
    gabarito: Path, itens: list[ItemGabarito], tmp_path: Path
) -> None:
    # The same call `avaliar` makes with the default `[campo_apagado]` section.
    config = ConfigCampoApagado()
    variantes = asyncio.run(
        campo_apagado.gerar_variantes(
            itens, gabarito, tmp_path, config.metodos, None, config.campos_por_item or None
        )
    )
    assert variantes.itens
    assert {v.origem for v in variantes.itens} == {"campo_apagado:borrar", "campo_apagado:apagar"}
    fakes = _fakes(gabarito)
    originais = {i.arquivo: i for i in itens}
    for variante in variantes.itens:
        original = originais[variante.variante_de or ""]
        nome = variante.campo_apagado
        assert nome is not None
        metodo = (variante.origem or "").removeprefix("campo_apagado:")
        dados, palavras = _leitura_fake(fakes, variante)
        dados_original, palavras_original = _leitura_fake(fakes, original)

        # VLM: same document; the erased field is read as a correct reader would, the
        # label is still there; every other field is the original's read.
        assert dados["documento"]["subtipo"] == original.subtipo.value, variante.arquivo
        assert {k: v for k, v in dados.items() if k != "documento"} == {
            k: v for k, v in dados_original.items() if k != "documento"
        }
        campos = dados["documento"]["campos"]
        campos_original = dados_original["documento"]["campos"]
        assert campos[nome] == {
            "status": campo_apagado.STATUS_ESPERADO[metodo],  # type: ignore[index]
            "rotulo_visto": campos_original[nome]["rotulo_visto"],
            "texto_literal": "",
        }
        assert {k: v for k, v in campos.items() if k != nome} == {
            k: v for k, v in campos_original.items() if k != nome
        }

        # OCR: the words whose centre is inside the erased box are gone (decision 114).
        caixa = Caixa(*(original.campos[nome].caixa or (0, 0, 0, 0)))
        visiveis = [p for p in palavras_original if not _centro_dentro(p, caixa)]
        assert len(visiveis) < len(palavras_original), variante.arquivo
        assert [(p.texto, p.caixa) for p in palavras] == [(p.texto, p.caixa) for p in visiveis]
