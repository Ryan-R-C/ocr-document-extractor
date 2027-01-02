"""Configuração única do serviço, lida de variáveis de ambiente e `.env`.

Limiares, preços, câmbio, nomes de modelo e limites de concorrência vivem aqui,
nunca como constantes espalhadas pelo código.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    Field,
    NonNegativeFloat,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

_DURACAO = re.compile(r"^(?P<n>\d+)(?P<u>[mhd])$")
_UNIDADES = {"m": "minutes", "h": "hours", "d": "days"}
# Nome do sistema que chama a API (API_CHAVES): vai para o banco, o log e a auditoria.
NOME_SISTEMA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
# Dois hashes por sistema: a chave nova e a antiga, durante a troca (decisão 162).
API_HASHES_POR_SISTEMA = 2


def interpretar_duracao(valor: str | None) -> timedelta | None:
    """Converte `8h`, `16h`, `30d`, `90m` em timedelta; `null`, vazio ou None = sem expiração."""
    if valor is None:
        return None
    texto = valor.strip().lower()
    if texto in {"", "null", "none"}:
        return None
    casamento = _DURACAO.match(texto)
    if not casamento:
        raise ValueError(f"duração inválida: {valor!r} (use 8h, 16h, 30d, 90m ou null)")
    n = int(casamento["n"])
    if n <= 0:
        raise ValueError("duração precisa ser positiva")
    return timedelta(**{_UNIDADES[casamento["u"]]: n})


class PrecoModelo(BaseModel):
    """Preço padrão em US$ por milhão de tokens."""

    entrada: NonNegativeFloat
    saida: NonNegativeFloat
    # Desconto das rodadas mais baratas (Batch/Flex); 0,5 = metade do preço padrão.
    fator_batch: NonNegativeFloat = 0.5
    fator_flex: NonNegativeFloat = 0.5


class RegraImagemModelo(BaseModel):
    """Como o provider conta tokens de imagem: patches de `patch_px` × multiplicador.

    O plano documenta 32 px e multiplicador 1,2 só para o gpt-6-astra; os demais são
    provisórios (conservadores) até a conferência na documentação/calculadora oficial.
    """

    patch_px: PositiveInt = 32
    multiplicador: NonNegativeFloat = 1.2
    patches_max: PositiveInt = 30_000


class RegiaoAncoragem(BaseModel):
    """Onde o valor pode estar em relação ao rótulo, em múltiplos da altura do rótulo."""

    # Mesma linha, à direita: distância horizontal máxima entre o fim do rótulo e o valor.
    direita_max_alturas: NonNegativeFloat = 25.0
    # Linhas logo abaixo: distância vertical máxima entre a base do rótulo e o topo do valor.
    abaixo_max_alturas: NonNegativeFloat = 3.0
    # Abaixo: quanto o valor pode começar antes do rótulo ou terminar depois dele.
    abaixo_folga_alturas: NonNegativeFloat = 8.0
    # Linhas logo acima (formulário com linha pontilhada, como a CTPS física); 0 desliga.
    acima_max_alturas: NonNegativeFloat = 0.0


class LimiteProvider(BaseModel):
    concorrencia: PositiveInt = 8
    tokens_por_minuto: PositiveInt = 2_000_000
    # Estimativa reservada antes da chamada; o valor real é acertado depois.
    tokens_estimados_por_chamada: PositiveInt = 4_000


PRECOS_PADRAO: dict[str, PrecoModelo] = {
    # Fonte: plano, seção "Custos estimados" (preços padrão por milhão de tokens).
    "gpt-6-luna": PrecoModelo(entrada=0.10, saida=0.50),
    "gpt-6.1-terra": PrecoModelo(entrada=1.0, saida=5.0),
    "gpt-6.1-sol": PrecoModelo(entrada=2.0, saida=10.0),
    "gpt-6-astra": PrecoModelo(entrada=10.0, saida=50.0),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # Erro de configuração não ecoa o valor recebido: há segredos aqui (API_CHAVES,
        # OPENAI_API_KEY, S3_SECRET_ACCESS_KEY) e a mensagem vai para o log ao subir.
        hide_input_in_errors=True,
    )

    # --- Providers -------------------------------------------------------------------------
    leitor_visual_provider: str = "openai"
    leitor_visual_modelo: str = "gpt-6.1-terra"
    leitor_visual_modelo_escalada: str = "gpt-6.1-sol"
    leitor_visual_detalhe: Literal["low", "high", "original", "auto"] = "original"
    # unico: classificação + campos de todos os subtipos numa chamada (anyOf);
    # duas_etapas: classificação barata e depois extração com o schema do subtipo.
    leitor_visual_desenho: Literal["unico", "duas_etapas"] = "unico"
    leitor_visual_modelo_classificacao: str = "gpt-6-luna"
    # Menor esforço disponível por padrão; None omite o parâmetro.
    leitor_visual_esforco_raciocinio: (
        Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None
    ) = "none"
    # Releitura (modelo de escalada): esforço próprio, porque o modelo maior pode não aceitar
    # "none" (o gpt-6.1-sol só aceita low a max; decisão 142).
    leitor_visual_esforco_raciocinio_escalada: (
        Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None
    ) = "low"
    leitor_visual_max_tokens_saida: PositiveInt = 4_000
    modelos_imagem: dict[str, RegraImagemModelo] = Field(default_factory=dict)
    leitor_texto_provider: str = "paddleocr"
    # PaddleOCR em CPU. Sem modelos explícitos, o idioma escolhe (pt → PP-OCRv6 medium).
    # Alternativa mais rápida medida na Fase 2: PP-OCRv5_mobile_det + latin_PP-OCRv5_mobile_rec.
    paddleocr_idioma: str = "pt"
    paddleocr_modelo_deteccao: str | None = None
    paddleocr_modelo_reconhecimento: str | None = None
    # Instâncias do modelo por processo (uma por thread de inferência; ~1,3 GB cada).
    paddleocr_instancias: PositiveInt = 1
    paddleocr_threads_cpu: PositiveInt = 4
    # oneDNN falha no Paddle 3.3.1 em CPU; ver docs/decisoes.md.
    paddleocr_mkldnn: bool = False
    paddleocr_score_min: Annotated[float, Field(ge=0, le=1)] | None = None
    # Limite do lado maior da imagem na detecção (reduz antes de detectar; o reconhecimento
    # continua nos recortes em resolução original). Vazio = padrão do PaddleOCR (sem limite).
    paddleocr_det_lado_max: PositiveInt | None = None
    # Aquecimento no startup da API (carrega os pesos e roda uma inferência).
    leitor_texto_aquecer: bool = True

    # --- Ancoragem e releitura -------------------------------------------------------------
    # Região padrão e ajustes por subtipo (chave: valor do enum Subtipo).
    ancoragem_regiao_padrao: RegiaoAncoragem = Field(default_factory=RegiaoAncoragem)
    ancoragem_regioes: dict[str, RegiaoAncoragem] = Field(
        default_factory=lambda: {"CTPS_FISICA": RegiaoAncoragem(acima_max_alturas=3.0)}
    )
    # Confusões do OCR, como pares letra-dígito. Só se aplicam ao texto do OCR e conforme o
    # tipo do campo: em campo numérico a letra do OCR conta como o dígito; em campo de texto,
    # o dígito do OCR conta como a letra; em alfanumérico, os dois sentidos.
    ancoragem_confusoes: list[str] = Field(
        default_factory=lambda: ["O0", "Q0", "D0", "I1", "L1", "S5", "Z2", "B8", "G6"]
    )
    # Semelhança mínima (0 a 1) para reconhecer o rótulo nas palavras do OCR.
    ancoragem_rotulo_similaridade_min: Annotated[float, Field(ge=0, le=1)] = 0.8
    # Rótulo que o VLM diz ter visto (decisões 146 e 148, lacuna L1): aceitar (decisão 75);
    # sem_rotulo_alheio (descarta quando ele se parece mais com o rótulo de outro campo do
    # subtipo; padrão); so_definicao (só os rótulos da definição do campo).
    ancoragem_rotulo_visto: Literal["aceitar", "sem_rotulo_alheio", "so_definicao"] = (
        "sem_rotulo_alheio"
    )
    # Diferença de um único caractere só conta como ancoragem PARCIAL a partir deste tamanho.
    ancoragem_parcial_tamanho_min: PositiveInt = 8
    # Quantas palavras do OCR um valor pode ocupar.
    ancoragem_palavras_max: PositiveInt = 8
    # Releitura: margem do recorte (fração da caixa, mínimo em px) e ampliação.
    releitura_margem: Annotated[float, Field(ge=0, le=2)] = 0.25
    releitura_margem_min_px: Annotated[int, Field(ge=0)] = 12
    releitura_altura_min_px: PositiveInt = 96
    releitura_ampliacao_max: Annotated[float, Field(ge=1)] = 4.0
    localizador_provider: str = "ocr"
    provider_fallback: str | None = None
    provider_timeout_s: Annotated[float, Field(gt=0)] = 30.0
    # Novas tentativas em 429/5xx/erro de conexão, com espera exponencial e jitter.
    provider_tentativas_max: PositiveInt = 4
    provider_espera_inicial_s: Annotated[float, Field(ge=0)] = 0.5
    provider_espera_max_s: Annotated[float, Field(ge=0)] = 8.0
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    # Diretório com as respostas gravadas usadas pelos providers `fake`.
    fake_gravacoes_dir: str = "gravacoes"

    # --- Retenção --------------------------------------------------------------------------
    artefatos_ttl: Literal["8h", "16h"] | None = "8h"
    # Casos em revisão: 30 dias (decisão 151); acesso só de quem revisa (prefixo próprio).
    casos_revisao_ttl: str | None = "30d"
    limpeza_intervalo_s: PositiveInt = 300

    # --- Modo assíncrono (fila no Postgres + trabalhador) ------------------------------------
    # POST /v1/extracoes síncrono: desligado por padrão (produção usa o assíncrono).
    extracao_sincrona: bool = False
    # Tarefas processadas ao mesmo tempo por trabalhador; vazio = PADDLEOCR_INSTANCIAS.
    trabalhador_concorrencia: PositiveInt | None = None
    # Reserva de uma tarefa: se o trabalhador cair, ela volta para a fila depois disso.
    fila_reserva_s: PositiveInt = 300
    # Tentativas por tarefa em erro transitório do provider (502/504), com espera crescente.
    fila_tentativas_max: PositiveInt = 3
    fila_espera_inicial_s: Annotated[float, Field(ge=0)] = 5.0
    fila_espera_max_s: Annotated[float, Field(ge=0)] = 60.0
    # Intervalo entre consultas à fila quando ela está vazia.
    fila_intervalo_s: Annotated[float, Field(gt=0)] = 1.0
    # Sugestão de espera (header Retry-After) na consulta de tarefa ainda não concluída.
    consulta_retry_after_s: PositiveInt = 2

    # --- API -------------------------------------------------------------------------------
    # Chave de API por sistema que chama o serviço, no header X-API-Key: protege tudo menos
    # o /health e a documentação. Desligada, ninguém se identifica (só desenvolvimento).
    api_autenticacao: bool = True
    # {"<sistema>": "<sha256 hex da chave>"}: só o hash, nunca a chave
    # (`uv run chave-api gerar`). Vazio com a autenticação ligada: tudo protegido dá 401.
    # Rotação sem queda (decisão 162): até 2 hashes por sistema, como lista
    # ({"<sistema>": ["<sha256 nova>", "<sha256 antiga>"]}); as duas chaves valem para o
    # mesmo sistema até a antiga sair da lista.
    api_chaves: dict[str, tuple[SecretStr, ...]] = Field(default_factory=dict)
    # Documentação do OpenAPI (/docs, /redoc, /openapi.json): aberta (padrão) ou, com false,
    # protegida pela chave como as rotas /v1 (recomendado em produção; decisão 163).
    api_documentacao_aberta: bool = True
    http_status_falha_extracao: Literal[400, 422] = 422
    arquivo_max_bytes: PositiveInt = 10 * 1024 * 1024
    imagem_pixels_max: PositiveInt = 50_000_000
    imagem_lado_max_px: PositiveInt = 2048
    pdf_dpi: PositiveInt = 200
    # Documento recortado cabe em ~1600 × 1000 px antes de ir ao provider.
    alvo_lado_maior_px: PositiveInt = 1600
    alvo_lado_menor_px: PositiveInt = 1000
    # Localização do documento: área relativa aceita para o quadrilátero e margem de borda.
    documento_area_min: Annotated[float, Field(ge=0, le=1)] = 0.2
    documento_area_max: Annotated[float, Field(ge=0, le=1)] = 0.97
    documento_margem_borda: Annotated[float, Field(ge=0, le=0.2)] = 0.01
    # Limiares de qualidade (provisórios; calibrar na partição de ajuste). Reprovação = 422.
    qualidade_conteudo_min: Annotated[float, Field(ge=0)] = 3.0
    qualidade_nitidez_min: Annotated[float, Field(ge=0)] = 15.0
    qualidade_reflexo_max: Annotated[float, Field(ge=0, le=1)] = 0.08
    qualidade_corte_max: Annotated[float, Field(ge=0, le=1)] = 0.2
    # The metrics run on the image scaled to 1000 px wide, so a very thin image (1 x 2048 px)
    # would become 1000 x 2,048,000 px and exhaust memory. Past this height/width ratio the
    # metric image is fitted to a height of 1000 x the ratio instead, keeping its aspect
    # ratio. No document comes close: below it the metrics are exactly as before.
    qualidade_proporcao_max: Annotated[float, Field(ge=1)] = 20.0
    # Documento cortado segue pela esteira (decisão 141): se o corte esconder um campo
    # crítico, a decisão já manda para revisão (AUSENTE) ou 422 (ILEGIVEL). Com true, volta a
    # ser 422 DOCUMENTO_CORTADO já no pré-processamento.
    qualidade_corte_reprova: bool = False
    # Heurísticas de captura (só sinalizam) e como combiná-las com a classificação do VLM.
    captura_copia_saturacao_max: Annotated[float, Field(ge=0)] = 10.0
    captura_print_repetidos_min: Annotated[float, Field(ge=0, le=1)] = 0.6
    captura_print_ruido_max: Annotated[float, Field(ge=0)] = 0.8
    sinalizacao_captura_fonte: Literal["vlm", "heuristica", "qualquer", "ambas"] = "qualquer"
    # Ver docs/decisoes.md: por padrão, NAO_VERIFICAVEL em campo crítico impede APROVADO.
    aprovar_critico_nao_verificavel: bool = False
    # Campo crítico AUSENTE (com algum outro crítico lido): REVISAO (padrão) ou 422.
    # Todos os críticos AUSENTE continuam dando 422 LADO_SEM_DADOS.
    critico_ausente: Literal["REVISAO", "422"] = "REVISAO"

    # --- Motor de regras (Fase 3) -------------------------------------------------------
    # Data do processamento no fuso do negócio; fixá-la torna a avaliação reproduzível.
    regras_fuso: str = "America/Sao_Paulo"
    regras_data_processamento: date | None = None
    regras_ano_minimo: Annotated[int, Field(ge=1800)] = 1900
    regras_idade_min: Annotated[int, Field(ge=0)] = 14
    regras_idade_max: Annotated[int, Field(ge=1)] = 120
    regras_idade_min_admissao: Annotated[int, Field(ge=0)] = 14
    regras_cin_validade_tolerancia_dias: Annotated[int, Field(ge=0)] = 31
    regras_cnh_validade_tolerancia_dias: Annotated[int, Field(ge=0)] = 31
    regras_moeda_transicao_dias: Annotated[int, Field(ge=0)] = 180

    # --- Banco e objetos -------------------------------------------------------------------
    database_url: str = "postgresql+psycopg://extracao:extracao@localhost:5432/extracao"
    database_pool_size: PositiveInt = 5
    database_max_overflow: int = 10
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_regiao: str = "us-east-1"
    s3_bucket: str = "extracao-auditoria"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    # AES256 (SSE-S3) ou aws:kms; nenhum objeto é gravado sem criptografia em repouso.
    s3_sse: Literal["AES256", "aws:kms"] = "AES256"
    s3_sse_kms_key_id: str | None = None

    # --- Custos e limites ------------------------------------------------------------------
    precos_modelos: dict[str, PrecoModelo] = Field(default_factory=lambda: dict(PRECOS_PADRAO))
    cambio_usd_brl: Annotated[float, Field(gt=0)] = 5.40
    provider_limites: dict[str, LimiteProvider] = Field(default_factory=dict)

    # --- Observabilidade -------------------------------------------------------------------
    log_level: str = "INFO"
    log_json: bool = True
    ambiente: str = "local"

    @field_validator("artefatos_ttl", mode="before")
    @classmethod
    def _ttl_artefatos(cls, valor: object) -> object:
        if isinstance(valor, str) and valor.strip().lower() in {"", "null", "none"}:
            return None
        return valor

    @field_validator("casos_revisao_ttl", mode="before")
    @classmethod
    def _ttl_revisao(cls, valor: object) -> object:
        if valor is None:
            return None
        texto = str(valor)
        interpretar_duracao(texto)  # valida
        return None if texto.strip().lower() in {"", "null", "none"} else texto.strip().lower()

    @field_validator("api_chaves", mode="before")
    @classmethod
    def _chaves_api_em_lista(cls, valor: object) -> object:
        # Um hash sozinho vira lista de um; a lista (até 2) serve à rotação sem queda.
        if isinstance(valor, dict):
            return {
                sistema: (hashes,) if isinstance(hashes, str | SecretStr) else hashes
                for sistema, hashes in valor.items()
            }
        return valor

    @field_validator("api_chaves")
    @classmethod
    def _chaves_api(
        cls, valor: dict[str, tuple[SecretStr, ...]]
    ) -> dict[str, tuple[SecretStr, ...]]:
        # As mensagens citam a posição da entrada, nunca o nome ou o valor: um hash (ou uma
        # chave colada por engano) não pode parar no log de erro ao subir.
        normalizado: dict[str, tuple[SecretStr, ...]] = {}
        vistos: set[str] = set()
        for posicao, (sistema, hashes) in enumerate(valor.items(), start=1):
            if not NOME_SISTEMA.match(sistema):
                raise ValueError(
                    f"API_CHAVES: o nome do sistema na entrada {posicao} precisa ter de 1 a 64 "
                    "caracteres entre letras, dígitos, '.', '_' e '-'"
                )
            if not 1 <= len(hashes) <= API_HASHES_POR_SISTEMA:
                raise ValueError(
                    f"API_CHAVES: a entrada {posicao} precisa ter 1 hash, ou uma lista de até "
                    f"{API_HASHES_POR_SISTEMA} durante a troca de chave"
                )
            textos: list[str] = []
            for indice, hash_chave in enumerate(hashes, start=1):
                texto = hash_chave.get_secret_value().strip().lower()
                if not _SHA256_HEX.match(texto):
                    raise ValueError(
                        f"API_CHAVES: o hash {indice} da entrada {posicao} não é um sha256 em "
                        "hex (64 caracteres); use o hash gerado por `uv run chave-api gerar`, "
                        "nunca a chave"
                    )
                if texto in vistos:
                    raise ValueError(
                        f"API_CHAVES: o hash {indice} da entrada {posicao} repete outro hash; "
                        "cada chave pertence a um sistema só"
                    )
                vistos.add(texto)
                textos.append(texto)
            normalizado[sistema] = tuple(SecretStr(t) for t in textos)
        return normalizado

    @field_validator("http_status_falha_extracao", mode="before")
    @classmethod
    def _status_inteiro(cls, valor: object) -> object:
        # Variável de ambiente chega como texto; Literal[400, 422] não converte sozinho.
        if isinstance(valor, str) and valor.strip().isdigit():
            return int(valor)
        return valor

    @field_validator(
        "provider_fallback",
        "leitor_visual_esforco_raciocinio",
        "leitor_visual_esforco_raciocinio_escalada",
        "openai_api_key",
        "openai_base_url",
        "paddleocr_modelo_deteccao",
        "paddleocr_modelo_reconhecimento",
        "paddleocr_score_min",
        "paddleocr_det_lado_max",
        "trabalhador_concorrencia",
        "regras_data_processamento",
        mode="before",
    )
    @classmethod
    def _fallback_vazio(cls, valor: object) -> object:
        if isinstance(valor, str) and not valor.strip():
            return None
        return valor

    @model_validator(mode="after")
    def _area_do_documento(self) -> Settings:
        # With min > max no quadrilateral is ever accepted, silently.
        if self.documento_area_min > self.documento_area_max:
            raise ValueError("DOCUMENTO_AREA_MIN precisa ser menor ou igual a DOCUMENTO_AREA_MAX")
        return self

    @property
    def ttl_artefatos(self) -> timedelta | None:
        return interpretar_duracao(self.artefatos_ttl)

    @property
    def ttl_casos_revisao(self) -> timedelta | None:
        return interpretar_duracao(self.casos_revisao_ttl)

    @property
    def concorrencia_trabalhador(self) -> int:
        return self.trabalhador_concorrencia or self.paddleocr_instancias

    def data_processamento(self) -> date:
        if self.regras_data_processamento is not None:
            return self.regras_data_processamento
        return datetime.now(ZoneInfo(self.regras_fuso)).date()

    def limite_provider(self, provider: str) -> LimiteProvider:
        return self.provider_limites.get(provider, LimiteProvider())

    def regiao_ancoragem(self, subtipo: str) -> RegiaoAncoragem:
        return self.ancoragem_regioes.get(subtipo, self.ancoragem_regiao_padrao)

    def regra_imagem(self, modelo: str) -> RegraImagemModelo:
        if modelo in self.modelos_imagem:
            return self.modelos_imagem[modelo]
        return RegraImagemModelo()


@lru_cache(maxsize=1)
def obter_settings() -> Settings:
    return Settings()
