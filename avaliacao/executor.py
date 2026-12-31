"""Roda a mesma esteira de produção sobre o gabarito e monta o relatório."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.api.contrato import MotivoErro
from app.config import Settings
from app.core.erros import FalhaRequisicao
from app.core.pipeline import Esteira, ResultadoPipeline
from app.montagem import criar_esteira
from app.preprocess.decodificacao import ArquivoRecebido, detectar_formato
from app.providers.fabrica import ProviderNaoImplementado, criar_dependencias_batch
from app.providers.interfaces import ModoChamada
from avaliacao import campo_apagado, estimativa, metricas, nao_aprovados, redecisao, relatorio
from avaliacao.campo_apagado import CAMPOS_POR_ITEM, METODOS, LocalizadorValorPorOCR, Metodo
from avaliacao.estimativa import ConfigEstimativa, GuardaOrcamento, OrcamentoInsuficiente
from avaliacao.gabarito import ItemGabarito, Particao, ler_manifesto, sha256_arquivo


class ConfigCampoApagado(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ativo: bool = True
    metodos: list[Metodo] = Field(default_factory=lambda: list(METODOS))
    # Campos críticos apagados por item (escolhidos pelo hash); 0 ou ausente = todos.
    campos_por_item: int = Field(default=CAMPOS_POR_ITEM, ge=0)
    # Sem caixa no gabarito, procura o valor conferido nas palavras do OCR configurado.
    usar_ocr_sem_caixa: bool = False


class ConfigAvaliacao(BaseModel):
    """Arquivo TOML de uma rodada de avaliação."""

    model_config = ConfigDict(extra="forbid")

    nome: str
    gabarito: Path
    saida: Path = Path("saidas/avaliacoes")
    modo: ModoChamada = ModoChamada.PADRAO
    concorrencia: int = Field(default=4, ge=1)
    # Sobrescreve variáveis de app.config (mesmos nomes, em minúsculas).
    settings: dict[str, Any] = Field(default_factory=dict)
    campo_apagado: ConfigCampoApagado = Field(default_factory=ConfigCampoApagado)
    # Teto em R$ da rodada: bloqueia antes de começar se a estimativa alta passar dele e
    # interrompe quando o custo medido passar (ver avaliacao/estimativa.py).
    orcamento_brl: float | None = Field(default=None, gt=0)
    estimativa: ConfigEstimativa = Field(default_factory=ConfigEstimativa)

    @classmethod
    def carregar(cls, caminho: Path) -> ConfigAvaliacao:
        dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
        config = cls.model_validate(dados)
        base = caminho.parent
        if not config.gabarito.is_absolute():
            config.gabarito = (base / config.gabarito).resolve()
        if config.estimativa.base is not None and not config.estimativa.base.is_absolute():
            config.estimativa.base = (base / config.estimativa.base).resolve()
        return config


class ModoNaoImplementado(RuntimeError):
    pass


def _arquivo(caminho: Path, sha256: str) -> ArquivoRecebido:
    conteudo = caminho.read_bytes()
    formato = detectar_formato(conteudo)
    if formato is None:
        raise FalhaRequisicao.de(MotivoErro.FORMATO_NAO_SUPORTADO)
    return ArquivoRecebido(conteudo, formato, sha256)


async def _processar(
    esteira: Esteira, diretorio: Path, item: ItemGabarito, modo: ModoChamada
) -> ResultadoPipeline:
    rastro = esteira.novo_rastro(str(uuid.uuid4()), item.tipo_documento, None)
    try:
        arquivo = _arquivo(diretorio / item.arquivo, item.sha256)
    except FalhaRequisicao as falha:
        return ResultadoPipeline(rastro=rastro, falha=falha)
    return await esteira.processar_arquivo(rastro, arquivo, modo)


async def avaliar(
    config: ConfigAvaliacao,
    particao: Particao,
    settings: Settings | None = None,
    agora: datetime | None = None,
) -> tuple[dict[str, Any], Path]:
    """Roda a avaliação e grava `relatorio.md` e `relatorio.json`. Devolve (relatório, pasta)."""
    # The manifest first: a bad one stops the run before any folder, Batch state or OCR
    # warm-up exists.
    dir_gabarito = config.gabarito.parent
    todos = ler_manifesto(config.gabarito)
    sem_particao = [i.arquivo for i in todos if i.particao is None]
    if sem_particao:
        raise ValueError(
            f"{len(sem_particao)} itens sem partição; rode `gabarito particionar` antes"
        )
    itens = [i for i in todos if i.particao == particao and i.variante_de is None]
    for item in itens:
        if sha256_arquivo(dir_gabarito / item.arquivo) != item.sha256:
            raise ValueError(f"{item.arquivo}: sha256 diferente do manifesto")

    settings = settings or Settings(**config.settings)
    # Orçamento: nada é criado nem chamado se a estimativa alta já passa do teto.
    com_orcamento = config.orcamento_brl is not None and estimativa.cobra(settings)
    previsto: estimativa.Estimativa | None = None
    if com_orcamento:
        previsto = estimativa.estimar(config, particao, settings, config.orcamento_brl)
        if not previsto.cabe_no_orcamento:
            raise OrcamentoInsuficiente(
                f"estimativa alta R$ {previsto.brl.alta:.2f} passa do orçamento "
                f"R$ {config.orcamento_brl:.2f}; nenhuma chamada foi feita "
                "(rode com --estimar para ver o detalhe)"
            )
    if config.modo is ModoChamada.BATCH:
        # Estado estável (sem data no nome) para retomar a rodada de onde parou.
        estado = config.saida / "batch" / f"{config.nome}-{particao}"
        try:
            esteira = Esteira(settings, criar_dependencias_batch(settings, estado))
        except ProviderNaoImplementado as erro:
            raise ModoNaoImplementado(str(erro)) from None
    else:
        # Flex vai em cada chamada (service_tier) pelo próprio adaptador.
        esteira = criar_esteira(settings)
    guarda: GuardaOrcamento | None = None
    if com_orcamento:
        assert config.orcamento_brl is not None
        guarda = GuardaOrcamento(esteira.deps.leitor_visual, config.orcamento_brl)
        esteira.deps = dataclasses.replace(esteira.deps, leitor_visual=guarda)
    # Carrega o OCR antes da primeira leitura (como a API faz no startup): o carregamento
    # do PaddleOCR passa do tempo limite de uma chamada e derrubaria o primeiro documento.
    aquecer = getattr(esteira.deps.leitor_texto, "aquecer", None)
    if settings.leitor_texto_aquecer and callable(aquecer):
        await asyncio.to_thread(aquecer)
    inicio = agora or datetime.now(UTC)
    relogio = time.perf_counter()
    # With REGRAS_DATA_PROCESSAMENTO unset, each document takes today in REGRAS_FUSO
    # (decision 112): the date recorded is the one at the start of the run.
    data_regras = settings.data_processamento()

    pasta = config.saida / f"{config.nome}-{particao}-{inicio.strftime('%Y%m%dT%H%M%SZ')}"
    pasta.mkdir(parents=True, exist_ok=True)

    variantes = campo_apagado.ResultadoVariantes()
    dir_variantes = pasta / "variantes"
    if config.campo_apagado.ativo:
        localizador = (
            LocalizadorValorPorOCR(esteira.deps.leitor_texto)
            if config.campo_apagado.usar_ocr_sem_caixa
            else None
        )
        variantes = await campo_apagado.gerar_variantes(
            itens,
            dir_gabarito,
            dir_variantes,
            config.campo_apagado.metodos,
            localizador,
            config.campo_apagado.campos_por_item or None,
        )

    # Batch: todas as esteiras ao mesmo tempo, para as chamadas caírem no mesmo lote.
    total = len(itens) + len(variantes.itens)
    semaforo = asyncio.Semaphore(
        max(1, total) if config.modo is ModoChamada.BATCH else config.concorrencia
    )

    async def um(
        diretorio: Path, item: ItemGabarito
    ) -> tuple[ItemGabarito, ResultadoPipeline] | None:
        async with semaforo:
            if guarda is not None and guarda.estourado:
                return None  # orçamento esgotado: o documento nem começa
            try:
                return item, await _processar(esteira, diretorio, item, config.modo)
            except (estimativa.OrcamentoEsgotado, ExceptionGroup) as erro:
                if estimativa.eh_orcamento_esgotado(erro):
                    return None
                raise

    tarefas = [um(dir_gabarito, i) for i in itens] + [um(dir_variantes, v) for v in variantes.itens]
    registros = metricas.Registros()
    processados = 0
    for par in await asyncio.gather(*tarefas):
        if par is not None:
            processados += 1
            item, resultado = par
            metricas.registrar(registros, item, resultado)
            nao_aprovados.registrar(registros, item, resultado)
            redecisao.registrar(registros, item, resultado, settings)

    resultado_final = {
        "execucao": {
            "nome": config.nome,
            "particao": particao,
            "modo": config.modo.value,
            "inicio": inicio.isoformat(),
            "duracao_s": time.perf_counter() - relogio,
            "versao_pipeline": esteira.versao,
            "stubs_ativos": esteira.novo_rastro("-", itens[0].tipo_documento, None).stubs
            if itens
            else [],
            "gabarito": str(config.gabarito.name),
            "itens": len(itens),
            # Which originals the run evaluated, so portão and comparar can tell two
            # populations apart: short sha256 ids, never file names (invariant 10). The
            # erased-field variants are left out: they derive from these originals.
            "ids_itens": sorted(i.sha256[:12] for i in itens),
            "regras_data_processamento": data_regras.isoformat(),
            "regras_data_fixada": settings.regras_data_processamento is not None,
            "variantes": len(variantes.itens),
            "campo_apagado_pulados_sem_caixa": variantes.pulados_sem_caixa,
            "campo_apagado_pulados_formato": variantes.pulados_formato,
            "leitor_visual": f"{settings.leitor_visual_provider}:{settings.leitor_visual_modelo}",
            "desenho": settings.leitor_visual_desenho
            + (
                f" (classificação: {settings.leitor_visual_modelo_classificacao})"
                if settings.leitor_visual_desenho == "duas_etapas"
                else ""
            ),
            "detalhe": settings.leitor_visual_detalhe,
            "raciocinio": settings.leitor_visual_esforco_raciocinio or "padrão do modelo",
        },
        "metricas": metricas.calcular(
            registros,
            (settings.leitor_visual_modelo, settings.leitor_visual_modelo_escalada),
        ),
    }
    interrompida = guarda is not None and guarda.estourado
    if guarda is not None and previsto is not None:
        resultado_final["execucao"]["orcamento"] = {
            "limite_brl": guarda.limite_brl,
            "estimativa_alta_brl": previsto.brl.alta,
            "estimativa_central_brl": previsto.brl.central,
            "custo_medido_brl": guarda.gasto_brl,
            "chamadas_medidas": guarda.chamadas,
            "chamadas_recusadas": guarda.recusadas,
            "interrompida": interrompida,
            "documentos_processados": processados,
            "documentos_previstos": len(tarefas),
        }
    texto_md = relatorio.markdown(resultado_final)
    if interrompida:
        assert guarda is not None
        texto_md = (
            f"> **Rodada interrompida por orçamento.** Custo medido R$ {guarda.gasto_brl:.2f} "
            f"passou do teto de R$ {guarda.limite_brl:.2f}; {processados} de {len(tarefas)} "
            "documentos processados. As métricas abaixo cobrem só esses documentos.\n\n" + texto_md
        )
    (pasta / "relatorio.json").write_text(
        json.dumps(resultado_final, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    (pasta / "relatorio.md").write_text(texto_md, encoding="utf-8")
    return resultado_final, pasta
