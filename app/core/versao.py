"""`versao_pipeline`: identifica provider, modelo, prompt, schemas, regras e configuração."""

from __future__ import annotations

import hashlib
import json
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from app.config import Settings
from app.core import ancoragem
from app.prompts import hash_prompts
from app.regras.motor import VERSAO_REGRAS
from app.schemas.campos import VERSAO_SCHEMAS


def _versao_servico() -> str:
    # Na imagem Docker o projeto não é instalado como pacote: lê o pyproject.toml.
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if pyproject.is_file():
        return str(tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])
    try:
        return version("extracao-documentos")
    except PackageNotFoundError:  # pragma: no cover
        return "0.0.0"


VERSAO_SERVICO = _versao_servico()

# Every setting is classified on purpose (tests/test_versao.py fails on a new one that is
# not): a setting that can change a 200 or 422 result for the same image and the same
# provider answers goes into the `config:` hash, unless a segment of its own already shows
# it. Those segments can show what actually ran (the fallback arguments of
# `versao_pipeline`), so the hash leaves them out and never contradicts them.
CONFIG_EM_SEGMENTO = frozenset(
    {
        "leitor_visual_provider",
        "leitor_visual_modelo",
        "leitor_visual_modelo_escalada",
        "leitor_visual_detalhe",
        "leitor_visual_desenho",
        "leitor_visual_modelo_classificacao",
        "leitor_visual_esforco_raciocinio",
        "leitor_visual_esforco_raciocinio_escalada",
        "leitor_texto_provider",
        "ancoragem_rotulo_visto",
    }
)
CONFIG_NO_HASH = frozenset(
    {
        # Visual reader: a truncated answer or a crop over the image limit leaves the field
        # without its re-read, in review (a 200 that goes into the cache).
        "leitor_visual_max_tokens_saida",
        "modelos_imagem",
        # Classic OCR: which model reads, how and what it keeps.
        "paddleocr_idioma",
        "paddleocr_modelo_deteccao",
        "paddleocr_modelo_reconhecimento",
        "paddleocr_mkldnn",
        "paddleocr_score_min",
        "paddleocr_det_lado_max",
        # Anchoring, locator and re-read.
        "ancoragem_regiao_padrao",
        "ancoragem_regioes",
        "ancoragem_confusoes",
        "ancoragem_rotulo_similaridade_min",
        "ancoragem_parcial_tamanho_min",
        "ancoragem_palavras_max",
        "releitura_margem",
        "releitura_margem_min_px",
        "releitura_altura_min_px",
        "releitura_ampliacao_max",
        "localizador_provider",
        # A failed or timed-out re-read keeps the field in review with a 200, which is
        # cached; on the main read they only give a 5xx, which never is.
        "provider_fallback",
        "provider_timeout_s",
        "provider_tentativas_max",
        "provider_espera_inicial_s",
        "provider_espera_max_s",
        # The status of a cached extraction failure.
        "http_status_falha_extracao",
        # Preprocessing: the image the readers see, quality rejections (422), capture flags.
        "imagem_pixels_max",
        "imagem_lado_max_px",
        "pdf_dpi",
        "alvo_lado_maior_px",
        "alvo_lado_menor_px",
        "documento_area_min",
        "documento_area_max",
        "documento_margem_borda",
        "qualidade_conteudo_min",
        "qualidade_nitidez_min",
        "qualidade_reflexo_max",
        "qualidade_corte_max",
        "qualidade_proporcao_max",
        "qualidade_corte_reprova",
        "captura_copia_saturacao_max",
        "captura_print_repetidos_min",
        "captura_print_ruido_max",
        "sinalizacao_captura_fonte",
        # Decision.
        "aprovar_critico_nao_verificavel",
        "critico_ausente",
        # Rule engine.
        "regras_fuso",
        "regras_data_processamento",
        "regras_ano_minimo",
        "regras_idade_min",
        "regras_idade_max",
        "regras_idade_min_admissao",
        "regras_cin_validade_tolerancia_dias",
        "regras_cnh_validade_tolerancia_dias",
        "regras_moeda_transicao_dias",
    }
)
# Cannot change a 200 or 422 result: secrets, infrastructure, retention, queue and worker,
# concurrency and rate limits, transport limits checked before the cache, costs and logs.
CONFIG_SEM_EFEITO = frozenset(
    {
        "openai_api_key",
        "api_chaves",
        "s3_access_key_id",
        "s3_secret_access_key",
        "openai_base_url",
        "database_url",
        "database_pool_size",
        "database_max_overflow",
        "s3_endpoint_url",
        "s3_regiao",
        "s3_bucket",
        "s3_sse",
        "s3_sse_kms_key_id",
        # Where the fake providers find their recorded answers (tests and the demo only).
        "fake_gravacoes_dir",
        "artefatos_ttl",
        "casos_revisao_ttl",
        "limpeza_intervalo_s",
        "extracao_sincrona",
        "trabalhador_concorrencia",
        "fila_reserva_s",
        "fila_tentativas_max",
        "fila_espera_inicial_s",
        "fila_espera_max_s",
        "fila_intervalo_s",
        "consulta_retry_after_s",
        "paddleocr_instancias",
        "paddleocr_threads_cpu",
        "leitor_texto_aquecer",
        "provider_limites",
        "api_autenticacao",
        "api_documentacao_aberta",
        "arquivo_max_bytes",
        "precos_modelos",
        "cambio_usd_brl",
        "log_level",
        "log_json",
        "ambiente",
    }
)
CONFIG_FORA_DO_HASH = CONFIG_EM_SEGMENTO | CONFIG_SEM_EFEITO


def hash_configuracao(settings: Settings) -> str:
    """First 8 hex characters of the sha256 of the canonical JSON of `CONFIG_NO_HASH`."""
    valores = settings.model_dump(mode="json", include=set(CONFIG_NO_HASH))
    canonico = json.dumps(valores, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonico.encode("ascii")).hexdigest()[:8]


def versao_pipeline(
    settings: Settings,
    provider_visual: str | None = None,
    modelo_visual: str | None = None,
    provider_texto: str | None = None,
) -> str:
    """Sem argumentos, descreve a configuração; com argumentos, o que de fato rodou
    (por exemplo, quando o fallback respondeu no lugar do provider principal)."""
    partes = [
        VERSAO_SERVICO,
        f"{provider_visual or settings.leitor_visual_provider}:"
        f"{modelo_visual or settings.leitor_visual_modelo}",
        f"escalada:{settings.leitor_visual_modelo_escalada}",
        f"detalhe:{settings.leitor_visual_detalhe}",
        f"desenho:{settings.leitor_visual_desenho}"
        + (
            f"/{settings.leitor_visual_modelo_classificacao}"
            if settings.leitor_visual_desenho == "duas_etapas"
            else ""
        ),
        f"raciocinio:{settings.leitor_visual_esforco_raciocinio or 'padrao'}"
        f"/{settings.leitor_visual_esforco_raciocinio_escalada or 'padrao'}",
        f"ocr:{provider_texto or settings.leitor_texto_provider}",
        f"prompt:{hash_prompts()}",
        f"schemas:{VERSAO_SCHEMAS}",
        f"ancoragem:{ancoragem.VERSAO_ANCORAGEM}/{settings.ancoragem_rotulo_visto}",
        f"regras:{VERSAO_REGRAS}",
        f"config:{hash_configuracao(settings)}",
    ]
    return "+".join(partes)
