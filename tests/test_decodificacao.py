"""Decodificação: formatos aceitos, conversão de PDF/HEIC e limites."""

from __future__ import annotations

import base64
import io
import struct
import zlib

import pillow_heif
import pypdfium2 as pdfium
import pytest
from PIL import Image

from app.core.erros import FalhaArquivoGrande, FalhaRequisicao
from app.preprocess import decodificacao
from app.preprocess.decodificacao import Formato
from tests.conftest import pdf_montado


def _salvar(formato: str, **kwargs) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (120, 80), (200, 10, 10)).save(buffer, format=formato, **kwargs)
    return buffer.getvalue()


def _pdf() -> bytes:
    documento = pdfium.PdfDocument.new()
    documento.new_page(200, 100)
    documento.new_page(200, 100)
    buffer = io.BytesIO()
    documento.save(buffer)
    return buffer.getvalue()


def _heic() -> bytes:
    pillow_heif.register_heif_opener()
    return _salvar("HEIF")


@pytest.mark.parametrize(
    ("fabrica", "formato"),
    [
        (lambda: _salvar("JPEG"), Formato.JPEG),
        (lambda: _salvar("PNG"), Formato.PNG),
        (lambda: _salvar("WEBP"), Formato.WEBP),
        (_heic, Formato.HEIC),
        (_pdf, Formato.PDF),
    ],
)
def test_formatos_aceitos(settings, fabrica, formato) -> None:
    conteudo = fabrica()
    arquivo = decodificacao.decodificar_base64(base64.b64encode(conteudo).decode(), settings)
    assert arquivo.formato is formato
    normalizada = decodificacao.normalizar(arquivo, settings)
    assert normalizada.imagem.mime == "image/png"
    assert normalizada.imagem.sha256_origem == arquivo.sha256
    if formato is Formato.PDF:
        assert normalizada.paginas_pdf == 2
        # 200 pt a 200 dpi
        assert normalizada.imagem.largura == pytest.approx(200 * 200 / 72, abs=2)


def test_lado_maximo(settings) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (5000, 1000), "white").save(buffer, format="PNG")
    arquivo = decodificacao.decodificar_base64(
        base64.b64encode(buffer.getvalue()).decode(), settings
    )
    imagem = decodificacao.normalizar(arquivo, settings).imagem
    assert max(imagem.largura, imagem.altura) == settings.imagem_lado_max_px


def test_base64_com_quebras_de_linha(settings) -> None:
    texto = base64.encodebytes(_salvar("PNG")).decode()
    assert "\n" in texto
    assert decodificacao.decodificar_base64(texto, settings).formato is Formato.PNG


def test_erros(settings) -> None:
    with pytest.raises(FalhaRequisicao, match="BASE64_INVALIDO"):
        decodificacao.decodificar_base64("***", settings)
    with pytest.raises(FalhaRequisicao, match="FORMATO_NAO_SUPORTADO"):
        decodificacao.decodificar_base64(base64.b64encode(b"texto").decode(), settings)
    pequeno = settings.model_copy(update={"arquivo_max_bytes": 10})
    with pytest.raises(FalhaArquivoGrande):
        decodificacao.decodificar_base64(base64.b64encode(_salvar("PNG")).decode(), pequeno)
    pdf_quebrado = base64.b64encode(b"%PDF-1.7 lixo").decode()
    arquivo = decodificacao.decodificar_base64(pdf_quebrado, settings)
    with pytest.raises(FalhaRequisicao, match="FORMATO_NAO_SUPORTADO"):
        decodificacao.normalizar(arquivo, settings)


def _png_so_cabecalho(largura: int, altura: int) -> bytes:
    """PNG that only declares its size: header and an empty IDAT, no pixel data."""

    def bloco(tipo: bytes, dados: bytes) -> bytes:
        crc = zlib.crc32(tipo + dados) & 0xFFFFFFFF
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + bloco(b"IHDR", ihdr)
        + bloco(b"IDAT", zlib.compress(b""))
        + bloco(b"IEND", b"")
    )


@pytest.mark.parametrize(
    "lado",
    [
        8_000,  # 64 Mpx: above IMAGEM_PIXELS_MAX (50 Mpx), below Pillow's own limit
        20_000,  # 400 Mpx: Pillow raises DecompressionBombError already in Image.open
    ],
)
def test_resolucao_acima_do_limite_e_413(settings, lado: int) -> None:
    texto = base64.b64encode(_png_so_cabecalho(lado, lado)).decode()
    arquivo = decodificacao.decodificar_base64(texto, settings)
    assert arquivo.formato is Formato.PNG
    with pytest.raises(FalhaArquivoGrande, match="ARQUIVO_GRANDE_DEMAIS") as falha:
        decodificacao.normalizar(arquivo, settings)
    assert falha.value.motivos[0].detalhe == "resolução"


@pytest.mark.parametrize(
    "paginas",
    [
        # The page tree points to an object that does not exist.
        b"<< /Type /Pages /Kids [9 0 R] /Count 1 >>",
        # An empty page tree that claims five pages.
        b"<< /Type /Pages /Kids [] /Count 5 >>",
    ],
    ids=["filho-inexistente", "contagem-mentirosa"],
)
def test_pdf_com_primeira_pagina_ilegivel_e_400(settings, paginas: bytes) -> None:
    texto = base64.b64encode(pdf_montado(paginas)).decode()
    arquivo = decodificacao.decodificar_base64(texto, settings)
    assert arquivo.formato is Formato.PDF
    with pytest.raises(FalhaRequisicao, match="FORMATO_NAO_SUPORTADO") as falha:
        decodificacao.normalizar(arquivo, settings)
    assert falha.value.motivos[0].detalhe == "PDF não pôde ser aberto"
