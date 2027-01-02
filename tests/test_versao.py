"""`versao_pipeline`: each input that changes the result must change the version.

The version is part of the cache key (`app/servico.py`), so two configurations that can
produce different results for the same image must never share a version.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import pytest

from app.config import Settings
from app.core import ancoragem
from app.core.versao import (
    CONFIG_EM_SEGMENTO,
    CONFIG_FORA_DO_HASH,
    CONFIG_NO_HASH,
    CONFIG_SEM_EFEITO,
    VERSAO_SERVICO,
    hash_configuracao,
    versao_pipeline,
)
from app.prompts import hash_prompts
from app.regras.motor import VERSAO_REGRAS
from app.schemas.campos import VERSAO_SCHEMAS


def _settings(**valores: Any) -> Settings:
    return Settings(_env_file=None, **valores)


def test_versao_descreve_a_configuracao() -> None:
    s = _settings()
    partes = versao_pipeline(s).split("+")
    assert partes[0] == VERSAO_SERVICO
    assert f"{s.leitor_visual_provider}:{s.leitor_visual_modelo}" in partes
    assert f"escalada:{s.leitor_visual_modelo_escalada}" in partes
    assert f"ocr:{s.leitor_texto_provider}" in partes
    assert f"prompt:{hash_prompts()}" in partes
    assert f"schemas:{VERSAO_SCHEMAS}" in partes
    assert f"regras:{VERSAO_REGRAS}" in partes
    assert f"ancoragem:{ancoragem.VERSAO_ANCORAGEM}/{s.ancoragem_rotulo_visto}" in partes


def test_versao_usa_o_que_de_fato_rodou() -> None:
    s = _settings()
    versao = versao_pipeline(
        s, provider_visual="outro", modelo_visual="modelo-x", provider_texto="ocr-y"
    )
    assert "outro:modelo-x" in versao.split("+")
    assert "ocr:ocr-y" in versao.split("+")
    assert f"{s.leitor_visual_provider}:{s.leitor_visual_modelo}" not in versao.split("+")


def test_modelo_de_classificacao_so_conta_no_desenho_em_duas_etapas() -> None:
    unico = versao_pipeline(_settings(leitor_visual_desenho="unico"))
    duas = versao_pipeline(
        _settings(leitor_visual_desenho="duas_etapas", leitor_visual_modelo_classificacao="m-c")
    )
    assert "desenho:unico" in unico.split("+")
    assert "desenho:duas_etapas/m-c" in duas.split("+")


def test_esforco_omitido_aparece_como_padrao() -> None:
    s = _settings(
        leitor_visual_esforco_raciocinio=None, leitor_visual_esforco_raciocinio_escalada="high"
    )
    assert "raciocinio:padrao/high" in versao_pipeline(s).split("+")


# --- config:<hash8>: every other setting that can change a result ------------------------

# A valid value, different from the default, for each setting in the `config:` hash. A new
# hashed setting needs an entry here (see `test_variacoes_cobrem_o_hash`).
VARIACOES_NO_HASH: dict[str, Any] = {
    "leitor_visual_max_tokens_saida": 8_000,
    "modelos_imagem": {"modelo-x": {"patch_px": 16}},
    "paddleocr_idioma": "en",
    "paddleocr_modelo_deteccao": "det-x",
    "paddleocr_modelo_reconhecimento": "rec-x",
    "paddleocr_mkldnn": True,
    "paddleocr_score_min": 0.5,
    "paddleocr_det_lado_max": 960,
    "ancoragem_regiao_padrao": {"direita_max_alturas": 10.0},
    "ancoragem_regioes": {},
    "ancoragem_confusoes": ["O0"],
    "ancoragem_rotulo_similaridade_min": 0.9,
    "ancoragem_parcial_tamanho_min": 10,
    "ancoragem_palavras_max": 4,
    "releitura_margem": 0.5,
    "releitura_margem_min_px": 20,
    "releitura_altura_min_px": 128,
    "releitura_ampliacao_max": 2.0,
    "localizador_provider": "fake",
    "provider_fallback": "outro",
    "provider_timeout_s": 60.0,
    "provider_tentativas_max": 2,
    "provider_espera_inicial_s": 1.0,
    "provider_espera_max_s": 4.0,
    "http_status_falha_extracao": 400,
    "imagem_pixels_max": 10_000_000,
    "imagem_lado_max_px": 1024,
    "pdf_dpi": 300,
    "alvo_lado_maior_px": 1200,
    "alvo_lado_menor_px": 800,
    "documento_area_min": 0.3,
    "documento_area_max": 0.9,
    "documento_margem_borda": 0.02,
    "qualidade_conteudo_min": 5.0,
    "qualidade_nitidez_min": 20.0,
    "qualidade_reflexo_max": 0.1,
    "qualidade_corte_max": 0.3,
    "qualidade_proporcao_max": 10.0,
    "qualidade_corte_reprova": True,
    "captura_copia_saturacao_max": 12.0,
    "captura_print_repetidos_min": 0.7,
    "captura_print_ruido_max": 0.9,
    "sinalizacao_captura_fonte": "vlm",
    "aprovar_critico_nao_verificavel": True,
    "critico_ausente": "422",
    "regras_fuso": "America/Manaus",
    "regras_data_processamento": date(2026, 1, 2),
    "regras_ano_minimo": 1950,
    "regras_idade_min": 16,
    "regras_idade_max": 110,
    "regras_idade_min_admissao": 16,
    "regras_cin_validade_tolerancia_dias": 0,
    "regras_cnh_validade_tolerancia_dias": 0,
    "regras_moeda_transicao_dias": 90,
}

# Settings shown by their own segment: they change the version, never the `config:` hash.
VARIACOES_EM_SEGMENTO: dict[str, Any] = {
    "leitor_visual_provider": "fake",
    "leitor_visual_modelo": "outro-modelo",
    "leitor_visual_modelo_escalada": "outra-escalada",
    "leitor_visual_detalhe": "low",
    "leitor_visual_desenho": "duas_etapas",
    "leitor_visual_modelo_classificacao": "outra-classificacao",
    "leitor_visual_esforco_raciocinio": "high",
    "leitor_visual_esforco_raciocinio_escalada": "max",
    "leitor_texto_provider": "fake",
    "ancoragem_rotulo_visto": "so_definicao",
}

SEGREDOS_SINTETICOS: dict[str, Any] = {
    "openai_api_key": "chave-sintetica-openai-0001",
    "s3_access_key_id": "acesso-sintetico-0002",
    "s3_secret_access_key": "segredo-sintetico-0003",
    "database_url": "postgresql+psycopg://u:senha-sintetica-0004@db:5432/x",
    "api_chaves": {"sistema-a": "ab" * 32},
}


def _segmento_config(versao: str) -> str:
    ultimo = versao.split("+")[-1]
    assert re.fullmatch(r"config:[0-9a-f]{8}", ultimo), versao
    return ultimo


def test_cada_configuracao_esta_classificada_uma_vez() -> None:
    """A new setting must be classified on purpose: in the hash, shown by its own segment,
    or unable to change a 200/422 result."""
    conjuntos = {
        "CONFIG_NO_HASH": CONFIG_NO_HASH,
        "CONFIG_EM_SEGMENTO": CONFIG_EM_SEGMENTO,
        "CONFIG_SEM_EFEITO": CONFIG_SEM_EFEITO,
    }
    campos = set(Settings.model_fields)
    for nome, conjunto in conjuntos.items():
        assert conjunto <= campos, f"{nome} names unknown settings: {sorted(conjunto - campos)}"
    for campo in sorted(campos):
        onde = [nome for nome, conjunto in conjuntos.items() if campo in conjunto]
        assert len(onde) == 1, f"{campo}: {onde or 'not classified'}"
    assert CONFIG_FORA_DO_HASH == CONFIG_EM_SEGMENTO | CONFIG_SEM_EFEITO
    assert not CONFIG_NO_HASH & CONFIG_FORA_DO_HASH


def test_variacoes_cobrem_o_hash() -> None:
    assert set(VARIACOES_NO_HASH) == CONFIG_NO_HASH
    assert set(VARIACOES_EM_SEGMENTO) == CONFIG_EM_SEGMENTO


def test_versao_termina_com_o_hash_da_configuracao() -> None:
    versao = versao_pipeline(_settings())
    assert _segmento_config(versao) == f"config:{hash_configuracao(_settings())}"
    # Deterministic: the same settings always give the same hash.
    assert versao_pipeline(_settings()) == versao


@pytest.mark.parametrize("campo", sorted(VARIACOES_NO_HASH))
def test_configuracao_no_hash_muda_a_versao(campo: str) -> None:
    padrao, outra = _settings(), _settings(**{campo: VARIACOES_NO_HASH[campo]})
    assert getattr(outra, campo) != getattr(padrao, campo), "the variation must differ"
    base, nova = versao_pipeline(padrao), versao_pipeline(outra)
    assert nova != base
    # Only the hash moves: every other segment stays as it was.
    assert nova.split("+")[:-1] == base.split("+")[:-1]


@pytest.mark.parametrize("campo", sorted(VARIACOES_EM_SEGMENTO))
def test_configuracao_em_segmento_muda_so_o_seu_segmento(campo: str) -> None:
    # The classification model only counts in the two-step design.
    extra = {"leitor_visual_desenho": "duas_etapas"} if "classificacao" in campo else {}
    padrao = _settings(**extra)
    outra = _settings(**{**extra, campo: VARIACOES_EM_SEGMENTO[campo]})
    assert getattr(outra, campo) != getattr(padrao, campo), "the variation must differ"
    base, nova = versao_pipeline(padrao), versao_pipeline(outra)
    assert nova != base
    assert _segmento_config(nova) == _segmento_config(base)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        *SEGREDOS_SINTETICOS.items(),
        ("artefatos_ttl", "16h"),
        ("casos_revisao_ttl", "7d"),
        ("s3_bucket", "outro-bucket"),
        ("trabalhador_concorrencia", 3),
        ("fila_tentativas_max", 5),
        ("log_level", "DEBUG"),
        ("cambio_usd_brl", 6.0),
        ("fake_gravacoes_dir", "outro/diretorio"),
    ],
)
def test_configuracao_sem_efeito_nao_muda_a_versao(campo: str, valor: Any) -> None:
    assert campo in CONFIG_SEM_EFEITO
    assert versao_pipeline(_settings(**{campo: valor})) == versao_pipeline(_settings())


def test_nenhum_segredo_aparece_na_versao() -> None:
    versao = versao_pipeline(_settings(**SEGREDOS_SINTETICOS))
    for valor in ("chave-sintetica", "acesso-sintetico", "segredo-sintetico", "senha"):
        assert valor not in versao
    assert "ab" * 32 not in versao
    assert set(SEGREDOS_SINTETICOS) <= CONFIG_SEM_EFEITO


def test_hash_nao_depende_da_ordem_das_chaves() -> None:
    a = _settings(ancoragem_regioes={"RG_ANTIGO": {}, "CTPS_FISICA": {"acima_max_alturas": 3}})
    b = _settings(ancoragem_regioes={"CTPS_FISICA": {"acima_max_alturas": 3}, "RG_ANTIGO": {}})
    assert hash_configuracao(a) == hash_configuracao(b)


def test_argumentos_do_que_rodou_so_mudam_os_seus_segmentos() -> None:
    """With the fallback arguments, only the provider/model and OCR segments change: the
    hash never repeats (or contradicts) what those segments show."""
    s = _settings()
    configurada = versao_pipeline(s).split("+")
    rodou = versao_pipeline(
        s, provider_visual="outro", modelo_visual="modelo-x", provider_texto="ocr-y"
    ).split("+")
    assert len(rodou) == len(configurada)
    diferentes = {i for i, (a, b) in enumerate(zip(configurada, rodou, strict=True)) if a != b}
    assert diferentes == {
        configurada.index(f"{s.leitor_visual_provider}:{s.leitor_visual_modelo}"),
        configurada.index(f"ocr:{s.leitor_texto_provider}"),
    }
    assert configurada[-1] == rodou[-1]
