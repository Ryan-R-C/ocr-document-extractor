"""Fixtures comuns. Nada aqui chama provider real nem usa documento real."""

from __future__ import annotations

import base64
import hashlib
import io
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from PIL import Image, ImageDraw

from app.api.autenticacao import HEADER, hash_chave
from app.armazenamento.db import criar_engine, criar_sessoes
from app.armazenamento.modelos import Base
from app.armazenamento.objetos import Objetos
from app.armazenamento.repositorio import Repositorio
from app.config import Settings
from app.main import criar_app
from app.montagem import criar_esteira
from app.providers.fake import gravacoes
from app.providers.fake.gravacoes import Gravacao
from app.servico import ServicoExtracao
from avaliacao.sintetico import gerar_cpf
from tests.isolamento import isolamento  # noqa: F401  (autouse guard, invariant 11)

NOME_SINTETICO = "ZILAVO PERENU QUIDABE"
# Chave de API sintética do sistema de teste: os clientes da API já a enviam, então a
# autenticação fica ligada em todos os testes, como em produção.
SISTEMA_TESTE = "sistema-teste"
CHAVE_TESTE = "chave-sintetica-de-teste-0000000000000000000"
CABECALHO_TESTE = {HEADER: CHAVE_TESTE}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def imagem_png(semente: int = 0, tamanho: tuple[int, int] = (400, 260)) -> bytes:
    """PNG sintético e determinístico; a semente muda o conteúdo (e o hash)."""
    imagem = Image.new("RGB", tamanho, (250, 250, 245))
    desenho = ImageDraw.Draw(imagem)
    desenho.text((20, 20), f"AMOSTRA SINTETICA {semente}", fill=(0, 0, 0))
    desenho.rectangle((20, 60, 20 + semente % 200, 80), fill=(30, 30, 30))
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    return buffer.getvalue()


def sha256(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def b64(conteudo: bytes) -> str:
    return base64.b64encode(conteudo).decode()


def pdf_montado(paginas: bytes) -> bytes:
    """Minimal PDF written byte by byte: catalog, page tree `paginas` and a valid xref."""
    objetos = [b"<< /Type /Catalog /Pages 2 0 R >>", paginas]
    corpo = b"%PDF-1.7\n"
    deslocamentos = []
    for numero, objeto in enumerate(objetos, start=1):
        deslocamentos.append(len(corpo))
        corpo += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
    inicio_xref = len(corpo)
    corpo += b"xref\n0 %d\n" % (len(objetos) + 1)
    corpo += b"0000000000 65535 f \n"
    corpo += b"".join(b"%010d 00000 n \n" % d for d in deslocamentos)
    corpo += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objetos) + 1)
    corpo += b"startxref\n%d\n%%%%EOF\n" % inicio_xref
    return corpo


def cpf_sintetico(semente: int = 1) -> str:
    return gerar_cpf(random.Random(semente))


def gravacao_cpf(cpf: str, nome: str = NOME_SINTETICO, **extra: Any) -> Gravacao:
    """Cartão CPF lido com perfeição pelo fake (VLM e OCR)."""
    dados: dict[str, Any] = {
        "leitura_visual": {
            "tipo_documento_detectado": "CPF",
            "subtipo": "CPF_CARTAO",
            "uf": "SP",
            "lado": "FRENTE",
            "qualidade_captura": "FOTO",
            "campos": {
                "cpf": {"status": "LEGIVEL", "rotulo_visto": "CPF", "texto_literal": cpf},
                "nome": {"status": "LEGIVEL", "rotulo_visto": "NOME", "texto_literal": nome},
                "data_nascimento": {"status": "AUSENTE"},
            },
            "tokens_entrada": 3420,
            "tokens_saida": 600,
            "latencia_ms": 1000,
        },
        "leitura_texto": {
            "palavras": [
                {"id": 0, "texto": "CPF", "caixa": [20, 100, 40, 20]},
                {"id": 1, "texto": cpf, "caixa": [70, 100, 160, 20]},
            ]
        },
        "caixas": {"cpf": [70, 100, 160, 20], "nome": [20, 140, 300, 20]},
    }
    dados.update(extra)
    return Gravacao.model_validate(dados)


def gravacao_cpf_em_revisao(cpf: str, **extra: Any) -> Gravacao:
    """Cartão CPF que vai para REVISAO: o OCR vê o rótulo, mas não o número (não ancora)."""
    sem_valor = {"palavras": [{"id": 0, "texto": "CPF", "caixa": [20, 100, 40, 20]}]}
    return gravacao_cpf(cpf, **{"leitura_texto": sem_valor, **extra})


@pytest.fixture
def dir_gravacoes(tmp_path: Path) -> Path:
    destino = tmp_path / "gravacoes"
    destino.mkdir()
    return destino


@pytest.fixture
def settings(dir_gravacoes: Path) -> Settings:
    return Settings(
        _env_file=None,
        leitor_visual_provider="fake",
        leitor_texto_provider="fake",
        localizador_provider="fake",
        fake_gravacoes_dir=str(dir_gravacoes),
        database_url="sqlite+pysqlite:///:memory:",
        s3_endpoint_url=None,
        s3_bucket="teste-auditoria",
        artefatos_ttl="8h",
        casos_revisao_ttl="30d",
        provider_timeout_s=2.0,
        log_json=True,
        extracao_sincrona=True,
        api_autenticacao=True,
        api_chaves={SISTEMA_TESTE: hash_chave(CHAVE_TESTE)},
    )


@pytest.fixture
def aws() -> Iterator[None]:
    with mock_aws():
        yield


@pytest.fixture
def objetos(settings: Settings, aws: None) -> Objetos:
    cliente = boto3.client("s3", region_name=settings.s3_regiao)
    objetos = Objetos(settings, cliente=cliente)
    objetos.preparar_bucket()
    return objetos


@pytest.fixture
def repositorio(settings: Settings) -> Repositorio:
    engine = criar_engine(settings)
    Base.metadata.create_all(engine)
    return Repositorio(criar_sessoes(engine))


@pytest.fixture
def servico(settings: Settings, repositorio: Repositorio, objetos: Objetos) -> ServicoExtracao:
    return ServicoExtracao(settings, criar_esteira(settings), repositorio, objetos)


def montar_cliente(
    settings: Settings, servico: ServicoExtracao, chave: str | None = CHAVE_TESTE
) -> TestClient:
    """Cliente da API que envia `chave` no X-API-Key (None: sem o header)."""

    async def saude() -> dict[str, str]:
        return {"banco": "ok", "objetos": "ok"}

    app = criar_app(settings=settings, servico=servico, verificar_saude=saude)
    cabecalhos = {HEADER: chave} if chave is not None else None
    return TestClient(app, raise_server_exceptions=False, headers=cabecalhos)


@pytest.fixture
def cliente(settings: Settings, servico: ServicoExtracao) -> TestClient:
    return montar_cliente(settings, servico)


@pytest.fixture
def gravar(dir_gravacoes: Path):
    def _gravar(conteudo: bytes, gravacao: Gravacao) -> str:
        chave = sha256(conteudo)
        gravacoes.salvar(dir_gravacoes, chave, gravacao)
        return chave

    return _gravar
