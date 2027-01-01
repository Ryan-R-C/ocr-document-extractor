"""Cleanup job: enforces the artefact and review-case TTLs by checking `expira_em` in the
database (the object-store lifecycle is only a safety net).

For each expired record (processing, review case or task of the asynchronous queue), it
deletes the objects first and then the metadata. If deleting the objects fails, the
record stays for the next round (idempotent). If listing one kind of record fails (the
database is briefly unreachable), that stage counts one failure and the other stages
still run; the records it skipped stay for the next round.

Usage: `limpeza` runs one round and exits 1 if anything failed, 0 otherwise.
`limpeza --loop` runs a round every LIMPEZA_INTERVALO_S and never stops on a failed
round, so a database blip cannot silently end TTL enforcement.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.armazenamento.db import criar_engine, criar_sessoes
from app.armazenamento.fila import Fila
from app.armazenamento.objetos import Objetos
from app.armazenamento.repositorio import Repositorio
from app.armazenamento.retencao import PREFIXO_FILA
from app.config import obter_settings
from app.logs import configurar_logs, obter_logger

log = obter_logger(__name__)


@dataclass
class RelatorioLimpeza:
    processamentos: int = 0
    casos: int = 0
    tarefas: int = 0
    objetos: int = 0
    falhas: int = 0


def executar_limpeza(
    repositorio: Repositorio, objetos: Objetos, agora: datetime | None = None
) -> RelatorioLimpeza:
    agora = agora or datetime.now(UTC)
    relatorio = RelatorioLimpeza()

    for proc in _listar(relatorio, "processamentos", repositorio.processamentos_expirados, agora):
        try:
            if proc.prefixo_pacote and not repositorio.pacote_em_uso(
                proc.prefixo_pacote, proc.id, agora
            ):
                relatorio.objetos += objetos.apagar_prefixo(proc.prefixo_pacote)
            repositorio.apagar_processamento(proc.id)
            relatorio.processamentos += 1
        except Exception as erro:
            relatorio.falhas += 1
            log.error("limpeza_falhou", id_processamento=proc.id, erro=type(erro).__name__)

    for caso in _listar(relatorio, "casos", repositorio.casos_expirados, agora):
        try:
            relatorio.objetos += objetos.apagar_prefixo(caso.prefixo_pacote)
            repositorio.apagar_caso(caso.id)
            relatorio.casos += 1
        except Exception as erro:
            relatorio.falhas += 1
            log.error("limpeza_falhou", id_caso=caso.id, erro=type(erro).__name__)

    fila = Fila(repositorio.sessoes)
    for tarefa in _listar(relatorio, "tarefas", fila.expiradas, agora):
        try:
            relatorio.objetos += objetos.apagar_prefixo(f"{PREFIXO_FILA}/{tarefa.id}")
            fila.apagar(tarefa.id)
            relatorio.tarefas += 1
        except Exception as erro:
            relatorio.falhas += 1
            log.error("limpeza_falhou", id_processamento=tarefa.id, erro=type(erro).__name__)

    log.info("limpeza_concluida", **relatorio.__dict__)
    return relatorio


def _listar[T](
    relatorio: RelatorioLimpeza,
    etapa: str,
    consulta: Callable[[datetime], list[T]],
    agora: datetime,
) -> list[T]:
    """Lists one stage's expired records. A failure (database briefly unreachable) counts
    one failure and skips only this stage; its records stay for the next round."""
    try:
        return consulta(agora)
    except Exception as erro:
        relatorio.falhas += 1
        # Only the stage and the exception type: the message can carry query values.
        log.error("limpeza_falhou", etapa=etapa, erro=type(erro).__name__)
        return []


def _rodada(repositorio: Repositorio, objetos: Objetos) -> bool:
    """One round of the job; True when anything failed. Never raises an `Exception`, so
    the `--loop` survives a bad round (`KeyboardInterrupt` and `SystemExit` go through)."""
    try:
        return executar_limpeza(repositorio, objetos).falhas > 0
    except Exception as erro:
        log.error("limpeza_falhou", etapa="rodada", erro=type(erro).__name__)
        return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apaga pacotes e metadados vencidos.")
    parser.add_argument("--loop", action="store_true", help="roda continuamente")
    args = parser.parse_args(argv)

    settings = obter_settings()
    configurar_logs(settings.log_level, settings.log_json)
    repositorio = Repositorio(criar_sessoes(criar_engine(settings)))
    objetos = Objetos(settings)
    while True:
        falhou = _rodada(repositorio, objetos)
        if not args.loop:
            # One-shot (`make limpeza`): a non-zero exit tells the caller that some
            # expired records are still there.
            return 1 if falhou else 0
        time.sleep(settings.limpeza_intervalo_s)


if __name__ == "__main__":
    raise SystemExit(main())
