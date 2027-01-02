"""Serviço de extração: cache → esteira → resposta → pacote de auditoria e metadados.

Fica fora do FastAPI. Dois modos usam o mesmo fluxo:
- síncrono (`processar`): a requisição espera a esteira;
- assíncrono (`enfileirar` → trabalhador chama `processar_tarefa` → `consultar`): o POST
  responde 202 na hora e o resultado é lido do pacote de auditoria quando concluir.

`sistema` é o sistema autenticado pela chave de API (None com a autenticação desligada). Ele
fica no registro, na tarefa e no pacote de auditoria; a consulta só devolve o que o próprio
sistema criou e o cache só reaproveita resultado do mesmo sistema.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

from app.api.contrato import (
    AcaoSugerida,
    CodigoErro,
    MotivoErro,
    MotivoErroDetalhado,
    RequisicaoExtracao,
    RespostaAceita,
    RespostaErro,
    SituacaoExtracao,
    StatusDocumento,
    TipoDocumento,
)
from app.api.erros import corpo_erro, status_http
from app.armazenamento import auditoria, retencao
from app.armazenamento.fila import CONCLUIDA, PENDENTE, Fila, utc
from app.armazenamento.modelos import CasoRevisao, Processamento, TarefaExtracao
from app.armazenamento.objetos import Objetos
from app.armazenamento.repositorio import Repositorio, chave_cache
from app.config import Settings
from app.core.erros import (
    FalhaArquivoGrande,
    FalhaExtracao,
    FalhaProviderIndisponivel,
    FalhaRequisicao,
    FalhaTempoEsgotado,
)
from app.core.pipeline import Esteira, ResultadoPipeline
from app.logs import obter_logger
from app.preprocess import decodificacao
from app.preprocess.decodificacao import EXTENSAO, ArquivoRecebido, Formato

log = obter_logger(__name__)


@dataclass(frozen=True)
class RespostaServico:
    id_processamento: str
    http_status: int
    corpo: dict[str, Any]
    do_cache: bool = False
    # Pacote de auditoria gravado (None quando a gravação falhou ou não havia arquivo).
    prefixo_pacote: str | None = None
    headers: dict[str, str] | None = None


def url_consulta(id_processamento: str) -> str:
    return f"/v1/extracoes/{id_processamento}"


def erro_simples(
    id_processamento: str, codigo: CodigoErro, motivo: MotivoErro, acao: AcaoSugerida
) -> dict[str, Any]:
    return RespostaErro(
        id_processamento=id_processamento,
        erro=codigo,
        motivos=[MotivoErroDetalhado(codigo=motivo)],
        acao_sugerida=acao,
    ).model_dump(mode="json", exclude_none=True)


def extracao_nao_encontrada(id_processamento: str) -> RespostaServico:
    """The 404 of the lookup: unknown id, another system's extraction or expired result."""
    return RespostaServico(
        id_processamento,
        404,
        erro_simples(
            id_processamento,
            CodigoErro.NAO_ENCONTRADO,
            MotivoErro.EXTRACAO_NAO_ENCONTRADA,
            AcaoSugerida.CORRIGIR_REQUISICAO,
        ),
    )


def _vigente(expira_em: datetime | None, agora: datetime) -> bool:
    """Not expired yet: the boundary of `Repositorio.buscar_cache` (`expira_em > agora`) and of
    the cleanup (`expira_em <= agora` is expired). No `expira_em` means no TTL. `utc()` makes
    the naive datetimes SQLite returns comparable with the aware clock."""
    return expira_em is None or utc(expira_em) > agora


def _status_registro(resultado: ResultadoPipeline) -> str:
    if resultado.resposta is not None:
        return resultado.resposta.status.value
    falha = resultado.falha
    if isinstance(falha, FalhaExtracao):
        return "RECUSADO"
    if isinstance(falha, FalhaRequisicao | FalhaArquivoGrande):
        return "REQUISICAO_INVALIDA"
    return "ERRO_PROVIDER"


class ServicoExtracao:
    def __init__(
        self,
        settings: Settings,
        esteira: Esteira,
        repositorio: Repositorio,
        objetos: Objetos,
        fila: Fila | None = None,
    ) -> None:
        self.settings = settings
        self.esteira = esteira
        self.repositorio = repositorio
        self.objetos = objetos
        self.fila = fila or Fila(repositorio.sessoes)

    async def processar(
        self,
        requisicao: RequisicaoExtracao,
        id_processamento: str | None = None,
        *,
        sistema: str | None,
    ) -> RespostaServico:
        id_proc = id_processamento or str(uuid.uuid4())
        rastro = self.esteira.novo_rastro(id_proc, requisicao.tipo_documento, requisicao.id_externo)

        try:
            arquivo = decodificacao.decodificar_base64(requisicao.imagem_base64, self.settings)
        except (FalhaRequisicao, FalhaArquivoGrande) as falha:
            rastro.concluido_em = datetime.now(UTC)
            resultado = ResultadoPipeline(rastro=rastro, falha=falha)
            return await self._concluir(resultado, sistema)

        do_cache = await self._do_cache(
            id_proc, requisicao.tipo_documento, requisicao.id_externo, arquivo.sha256, sistema
        )
        if do_cache is not None:
            return do_cache

        resultado = await self.esteira.processar_arquivo(rastro, arquivo)
        return await self._concluir(resultado, sistema)

    # --- Modo assíncrono ------------------------------------------------------------------

    async def enfileirar(
        self,
        requisicao: RequisicaoExtracao,
        id_processamento: str | None = None,
        *,
        sistema: str | None,
    ) -> RespostaServico:
        """Valida o arquivo (400/413 na hora), confere o cache e põe na fila: 202."""
        id_proc = id_processamento or str(uuid.uuid4())
        rastro = self.esteira.novo_rastro(id_proc, requisicao.tipo_documento, requisicao.id_externo)
        try:
            arquivo = decodificacao.decodificar_base64(requisicao.imagem_base64, self.settings)
        except (FalhaRequisicao, FalhaArquivoGrande) as falha:
            rastro.concluido_em = datetime.now(UTC)
            return await self._concluir(ResultadoPipeline(rastro=rastro, falha=falha), sistema)

        agora = datetime.now(UTC)
        do_cache = await self._do_cache(
            id_proc, requisicao.tipo_documento, requisicao.id_externo, arquivo.sha256, sistema
        )
        if do_cache is not None:
            return self._aceita(id_proc, SituacaoExtracao.CONCLUIDA, agora)

        chave_imagem = retencao.chave_imagem_fila(id_proc, EXTENSAO[arquivo.formato])
        await asyncio.to_thread(self.objetos.gravar, chave_imagem, arquivo.conteudo, arquivo.mime)
        tarefa = TarefaExtracao(
            id=id_proc,
            id_externo=requisicao.id_externo,
            sistema=sistema,
            tipo_documento=requisicao.tipo_documento.value,
            sha256_imagem=arquivo.sha256,
            formato=arquivo.formato.value,
            chave_imagem=chave_imagem,
            situacao=PENDENTE,
            tentativas=0,
            disponivel_em=agora,
            criado_em=agora,
            expira_em=retencao.expira_em(agora, self.settings.ttl_artefatos),
        )
        try:
            await asyncio.to_thread(self.fila.enfileirar, tarefa)
        except Exception:
            # No task row: the cleanup job would never find the queued image.
            await asyncio.to_thread(
                partial(
                    self._apagar_orfao,
                    f"{retencao.PREFIXO_FILA}/{id_proc}",
                    id_proc,
                    registrado=partial(self._tarefa_registrada, id_proc),
                )
            )
            raise
        # The task is committed and will run: an error now would make the caller retry and
        # pay for a second extraction, so the 202 goes out without the position.
        posicao: int | None = None
        try:
            posicao = await asyncio.to_thread(self.fila.posicao, tarefa)
        except Exception as erro:
            log.warning("posicao_fila_falhou", id_processamento=id_proc, erro=type(erro).__name__)
        log.info("extracao_enfileirada", id_processamento=id_proc, posicao_fila=posicao)
        return self._aceita(id_proc, SituacaoExtracao.PENDENTE, agora, posicao)

    def _aceita(
        self,
        id_proc: str,
        situacao: SituacaoExtracao,
        recebido_em: datetime,
        posicao: int | None = None,
    ) -> RespostaServico:
        corpo = RespostaAceita(
            id_processamento=id_proc,
            situacao=situacao,
            url_consulta=url_consulta(id_proc),
            posicao_fila=posicao,
            recebido_em=recebido_em,
        ).model_dump(mode="json", exclude_none=True)
        headers = {"Location": url_consulta(id_proc)}
        if situacao is not SituacaoExtracao.CONCLUIDA:
            headers["Retry-After"] = str(self.settings.consulta_retry_after_s)
        return RespostaServico(id_proc, 202, corpo, headers=headers)

    async def consultar(self, id_processamento: str, *, sistema: str | None) -> RespostaServico:
        """Resultado concluído (mesmo corpo e código do síncrono), 202 enquanto não
        conclui, ou 404. Extração de outro sistema dá o mesmo 404 de id desconhecido.

        Past `expira_em` the extraction is gone for the caller even before the cleanup job
        deletes it (decision 88): the same 404 as an unknown id."""
        agora = datetime.now(UTC)
        processamento = await asyncio.to_thread(self.repositorio.obter, id_processamento)
        if processamento is not None and (
            processamento.sistema != sistema or not _vigente(processamento.expira_em, agora)
        ):
            processamento = None
        if processamento is not None and processamento.prefixo_pacote:
            bruto = await asyncio.to_thread(
                self.objetos.ler, f"{processamento.prefixo_pacote}/{auditoria.ARQUIVO_RESPOSTA}"
            )
            if bruto is not None:
                guardado = json.loads(bruto)
                corpo = dict(guardado["corpo"])
                corpo["id_processamento"] = id_processamento  # resultado vindo do cache
                return RespostaServico(id_processamento, guardado["http_status"], corpo)

        tarefa = await asyncio.to_thread(self.fila.obter, id_processamento)
        if tarefa is not None and (
            tarefa.sistema != sistema or not _vigente(tarefa.expira_em, agora)
        ):
            tarefa = None
        if tarefa is not None and tarefa.situacao != CONCLUIDA:
            posicao = None
            if tarefa.situacao == PENDENTE:
                posicao = await asyncio.to_thread(self.fila.posicao, tarefa)
            return self._aceita(
                id_processamento, SituacaoExtracao(tarefa.situacao), utc(tarefa.criado_em), posicao
            )
        if tarefa is not None and tarefa.corpo_erro and tarefa.http_status:
            return RespostaServico(
                id_processamento, tarefa.http_status, json.loads(tarefa.corpo_erro)
            )
        return extracao_nao_encontrada(id_processamento)

    async def processar_tarefa(self, tarefa: TarefaExtracao) -> str:
        """Roda uma tarefa reservada. Devolve `concluida`, `devolvida` (erro transitório
        do provider, ainda com tentativas: volta para a fila com espera crescente) ou
        `reserva_perdida` (another worker took the task after this reservation expired; this
        worker leaves the task and its image alone)."""
        id_proc = tarefa.id
        trabalhador = tarefa.trabalhador or ""
        tipo = TipoDocumento(tarefa.tipo_documento)
        ja_registrado = await asyncio.to_thread(self.repositorio.obter, id_proc)
        if ja_registrado is not None:
            # A worker that lost the reservation already registered the result: conclude
            # with it instead of processing (and registering) the same id again.
            return await self._encerrar_tarefa(id_proc, trabalhador, ja_registrado.http_status)
        conteudo = await asyncio.to_thread(self.objetos.ler, tarefa.chave_imagem)
        if conteudo is None:
            return await self._concluir_tarefa_com_erro(id_proc, "imagem_ausente", trabalhador)

        do_cache = await self._do_cache(
            id_proc, tipo, tarefa.id_externo, tarefa.sha256_imagem, tarefa.sistema
        )
        if do_cache is not None:
            return await self._encerrar_tarefa(id_proc, trabalhador, do_cache.http_status)

        rastro = self.esteira.novo_rastro(id_proc, tipo, tarefa.id_externo)
        rastro.recebido_em = utc(tarefa.criado_em)  # o TTL conta da chegada
        arquivo = ArquivoRecebido(conteudo, Formato(tarefa.formato), tarefa.sha256_imagem)
        resultado = await self.esteira.processar_arquivo(rastro, arquivo)

        transitorio = isinstance(resultado.falha, FalhaProviderIndisponivel | FalhaTempoEsgotado)
        if transitorio and tarefa.tentativas < self.settings.fila_tentativas_max:
            espera = min(
                self.settings.fila_espera_max_s,
                self.settings.fila_espera_inicial_s * 2 ** (tarefa.tentativas - 1),
            )
            devolvida = await asyncio.to_thread(
                partial(
                    self.fila.devolver,
                    id_proc,
                    datetime.now(UTC) + timedelta(seconds=espera),
                    trabalhador=trabalhador,
                )
            )
            if not devolvida:
                return "reserva_perdida"
            log.warning(
                "tarefa_devolvida",
                id_processamento=id_proc,
                tentativa=tarefa.tentativas,
                espera_s=espera,
                motivos=[m.codigo.value for m in resultado.falha.motivos]
                if resultado.falha
                else [],
                custo_brl=round(rastro.custo_brl, 6),
            )
            return "devolvida"

        resposta = await self._concluir(resultado, tarefa.sistema)
        if resposta.prefixo_pacote is None:
            return await self._concluir_tarefa_com_erro(id_proc, "auditoria_falhou", trabalhador)
        return await self._encerrar_tarefa(id_proc, trabalhador, resposta.http_status)

    async def _encerrar_tarefa(
        self, id_proc: str, trabalhador: str, http_status: int, corpo_erro: str | None = None
    ) -> str:
        """Concludes the task and deletes its queued image, only while this worker still
        holds the reservation."""
        concluida = await asyncio.to_thread(
            partial(
                self.fila.concluir,
                id_proc,
                datetime.now(UTC),
                http_status,
                corpo_erro,
                trabalhador=trabalhador,
            )
        )
        if not concluida:
            log.warning("tarefa_reserva_perdida", id_processamento=id_proc)
            return "reserva_perdida"
        await asyncio.to_thread(self.objetos.apagar_prefixo, f"{retencao.PREFIXO_FILA}/{id_proc}")
        return "concluida"

    async def _concluir_tarefa_com_erro(
        self, id_proc: str, motivo_log: str, trabalhador: str
    ) -> str:
        """Sem resultado gravado para devolver: a consulta recebe 500 ERRO_INTERNO."""
        corpo = erro_simples(
            id_proc, CodigoErro.ERRO_INTERNO, MotivoErro.ERRO_INTERNO, AcaoSugerida.TENTAR_NOVAMENTE
        )
        desfecho = await self._encerrar_tarefa(id_proc, trabalhador, 500, json.dumps(corpo))
        if desfecho == "concluida":
            log.error("tarefa_sem_resultado", id_processamento=id_proc, motivo=motivo_log)
        return desfecho

    # --- Comum aos dois modos ---------------------------------------------------------------

    async def _do_cache(
        self,
        id_proc: str,
        tipo: TipoDocumento,
        id_externo: str | None,
        sha256: str,
        sistema: str | None,
    ) -> RespostaServico | None:
        # A chave já inclui o sistema; a conferência do dono é a segunda barreira.
        chave = chave_cache(sha256, tipo.value, self.esteira.versao, sistema)
        agora = datetime.now(UTC)
        original = await asyncio.to_thread(self.repositorio.buscar_cache, chave, agora)
        if original is None or not original.prefixo_pacote or original.sistema != sistema:
            return None
        bruto = await asyncio.to_thread(
            self.objetos.ler, f"{original.prefixo_pacote}/{auditoria.ARQUIVO_RESPOSTA}"
        )
        if bruto is None:
            return None
        guardado = json.loads(bruto)
        corpo = dict(guardado["corpo"])
        corpo["id_processamento"] = id_proc
        registro = Processamento(
            id=id_proc,
            id_externo=id_externo,
            sistema=sistema,
            sha256_imagem=sha256,
            tipo_documento=tipo.value,
            versao_pipeline=original.versao_pipeline,
            status=original.status,
            http_status=guardado["http_status"],
            chave_cache=None,
            origem_cache_id=original.id,
            prefixo_pacote=original.prefixo_pacote,
            custo_brl=Decimal(0),
            recebido_em=agora,
            concluido_em=datetime.now(UTC),
            expira_em=original.expira_em,
        )
        await asyncio.to_thread(self.repositorio.registrar, registro)
        log.info(
            "extracao_concluida",
            id_processamento=id_proc,
            origem_cache_id=original.id,
            http_status=guardado["http_status"],
            status=original.status,
        )
        return RespostaServico(
            id_proc,
            guardado["http_status"],
            corpo,
            do_cache=True,
            prefixo_pacote=original.prefixo_pacote,
        )

    async def _concluir(self, resultado: ResultadoPipeline, sistema: str | None) -> RespostaServico:
        rastro = resultado.rastro
        if resultado.resposta is not None:
            http, corpo = 200, resultado.resposta.model_dump(mode="json")
        else:
            assert resultado.falha is not None
            http = status_http(resultado.falha, self.settings)
            corpo = corpo_erro(rastro.id_processamento, resultado.falha)

        prefixo = await asyncio.to_thread(self._persistir, resultado, http, corpo, sistema)
        log.info(
            "extracao_concluida",
            id_processamento=rastro.id_processamento,
            http_status=http,
            status=_status_registro(resultado),
            motivos=[m.codigo.value for m in resultado.falha.motivos] if resultado.falha else [],
            versao_pipeline=rastro.versao_pipeline,
            custo_brl=round(rastro.custo_brl, 6),
            tempos_ms={k: round(v, 1) for k, v in rastro.tempos_ms.items()},
        )
        return RespostaServico(rastro.id_processamento, http, corpo, prefixo_pacote=prefixo)

    def _persistir(
        self,
        resultado: ResultadoPipeline,
        http: int,
        corpo: dict[str, Any],
        sistema: str | None,
    ) -> str | None:
        rastro = resultado.rastro
        agora = datetime.now(UTC)
        expira = retencao.expira_em(rastro.recebido_em, self.settings.ttl_artefatos)
        prefixo: str | None = None

        if rastro.arquivo is not None:
            pacote = retencao.prefixo_pacote(self.settings, rastro.id_processamento)
            try:
                for caminho, (conteudo, tipo) in auditoria.montar_pacote(
                    resultado, http, corpo, sistema=sistema
                ).items():
                    self.objetos.gravar(f"{pacote}/{caminho}", conteudo, tipo)
                prefixo = pacote
            except Exception as erro:
                # Decisão registrada: falha de auditoria não bloqueia a resposta, mas o
                # resultado não entra no cache e o erro vai para o log (sem dados pessoais).
                log.error(
                    "auditoria_falhou",
                    id_processamento=rastro.id_processamento,
                    erro=type(erro).__name__,
                )
                # The row will have no package: the files already written would outlive it.
                self._apagar_orfao(
                    pacote,
                    rastro.id_processamento,
                    registrado=partial(self._pacote_registrado, rastro.id_processamento, pacote),
                )

        reaproveitavel = (
            prefixo is not None
            and rastro.arquivo is not None
            and http in (200, self.settings.http_status_falha_extracao)
            and (resultado.resposta is not None or isinstance(resultado.falha, FalhaExtracao))
            and rastro.versao_pipeline == self.esteira.versao
        )
        processamento = Processamento(
            id=rastro.id_processamento,
            id_externo=rastro.id_externo,
            sistema=sistema,
            sha256_imagem=rastro.arquivo.sha256 if rastro.arquivo else None,
            tipo_documento=rastro.tipo_documento.value,
            versao_pipeline=rastro.versao_pipeline,
            status=_status_registro(resultado),
            http_status=http,
            chave_cache=chave_cache(
                rastro.arquivo.sha256,
                rastro.tipo_documento.value,
                rastro.versao_pipeline,
                sistema,
            )
            if reaproveitavel and rastro.arquivo
            else None,
            origem_cache_id=None,
            prefixo_pacote=prefixo,
            custo_brl=Decimal(str(round(rastro.custo_brl, 6))),
            recebido_em=rastro.recebido_em,
            concluido_em=rastro.concluido_em or agora,
            expira_em=expira,
        )

        caso: CasoRevisao | None = None
        resposta = resultado.resposta
        if resposta is not None and resposta.status is StatusDocumento.REVISAO and prefixo:
            id_caso = str(uuid.uuid4())
            prefixo_caso = retencao.prefixo_caso_revisao(id_caso)
            try:
                self.objetos.copiar_prefixo(prefixo, prefixo_caso)
                caso = CasoRevisao(
                    id=id_caso,
                    processamento_id=rastro.id_processamento,
                    sha256_imagem=rastro.arquivo.sha256 if rastro.arquivo else "",
                    tipo_documento=rastro.tipo_documento.value,
                    subtipo=resposta.documento.subtipo.value,
                    uf=resposta.documento.uf.value,
                    versao_pipeline=rastro.versao_pipeline,
                    prefixo_pacote=prefixo_caso,
                    situacao="PENDENTE",
                    criado_em=agora,
                    expira_em=retencao.expira_em(agora, self.settings.ttl_casos_revisao),
                )
            except Exception as erro:
                log.error(
                    "caso_revisao_falhou",
                    id_processamento=rastro.id_processamento,
                    erro=type(erro).__name__,
                )
                # No review case row: a partial copy would wait for the bucket lifecycle.
                self._apagar_orfao(prefixo_caso, rastro.id_processamento, id_caso=id_caso)

        try:
            self.repositorio.registrar(processamento, rastro.chamadas, caso)
        except Exception as erro:
            log.error(
                "registro_falhou",
                id_processamento=rastro.id_processamento,
                erro=type(erro).__name__,
            )
            # Without the row nothing expires the package or the review copy.
            if prefixo is not None:
                self._apagar_orfao(
                    prefixo,
                    rastro.id_processamento,
                    registrado=partial(self._pacote_registrado, rastro.id_processamento, prefixo),
                )
            if caso is not None:
                self._apagar_orfao(
                    caso.prefixo_pacote,
                    rastro.id_processamento,
                    id_caso=caso.id,
                    registrado=partial(self._caso_registrado, caso.id),
                )
            return None
        return prefixo

    # --- Objects no row points to -----------------------------------------------------------

    def _apagar_orfao(
        self,
        prefixo: str,
        id_proc: str,
        *,
        id_caso: str | None = None,
        registrado: Callable[[], bool] | None = None,
    ) -> None:
        """Best effort after a failed write: the cleanup job only deletes what the database
        points to, so objects left without a row would outlive the TTL until the bucket
        lifecycle. `registrado` asks whether a row points to them after all (the error came
        after the commit, or another worker holding the same task registered the same id
        first); if the database cannot answer, the failed write most likely left no row. A
        failure here is logged with ids and the exception type only, and never changes the
        response."""
        if registrado is not None:
            with suppress(Exception):
                if registrado():
                    return
        try:
            self.objetos.apagar_prefixo(prefixo)
        except Exception as erro:
            ids = {"id_caso": id_caso} if id_caso is not None else {}
            log.error(
                "objetos_orfaos_nao_apagados",
                id_processamento=id_proc,
                erro=type(erro).__name__,
                **ids,
            )

    def _pacote_registrado(self, id_proc: str, pacote: str) -> bool:
        # The package prefix is per id: only a row with this id can point to it.
        registro = self.repositorio.obter(id_proc)
        return registro is not None and registro.prefixo_pacote == pacote

    def _caso_registrado(self, id_caso: str) -> bool:
        return self.repositorio.obter_caso(id_caso) is not None

    def _tarefa_registrada(self, id_proc: str) -> bool:
        # The error came after the commit: the worker will read the image of this task.
        return self.fila.obter(id_proc) is not None
