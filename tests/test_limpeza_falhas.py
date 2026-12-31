"""The cleanup job survives a database blip: one failing stage never stops the others,
and one failing round never stops the `--loop` (TTL of decisions 23 and 151)."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.armazenamento import limpeza
from app.armazenamento.fila import Fila
from app.armazenamento.limpeza import RelatorioLimpeza, executar_limpeza
from app.armazenamento.modelos import CasoRevisao, Processamento, TarefaExtracao
from app.armazenamento.objetos import Objetos
from app.armazenamento.repositorio import Repositorio
from app.armazenamento.retencao import PREFIXO_FILA, prefixo_caso_revisao
from app.config import Settings
from app.logs import configurar_logs
from tests.conftest import cpf_sintetico, imagem_png, sha256

# Synthetic value placed in the exception message: it must never reach the logs.
VALOR_SENSIVEL = cpf_sintetico(77)


class _Fim(BaseException):
    """Ends the `--loop` from the patched `time.sleep` (not an `Exception`, so no
    `except Exception` in the job can swallow it and hang the test)."""


def _semear_vencidos(
    repositorio: Repositorio, objetos: Objetos, vence_em: datetime
) -> dict[str, str]:
    """One expired record of each kind the job cleans, each with an object in the store."""
    ids = {etapa: str(uuid.uuid4()) for etapa in ("processamentos", "casos", "tarefas")}
    conteudo = imagem_png(901)
    prefixos = {
        "processamentos": f"ttl-8h/{ids['processamentos']}",
        "casos": prefixo_caso_revisao(ids["casos"]),
        "tarefas": f"{PREFIXO_FILA}/{ids['tarefas']}",
    }
    for prefixo in prefixos.values():
        objetos.gravar(f"{prefixo}/imagem_recebida.png", conteudo, "image/png")
    criado = vence_em - timedelta(hours=8)
    with repositorio.sessoes.begin() as sessao:
        sessao.add(
            Processamento(
                id=ids["processamentos"],
                tipo_documento="CPF",
                versao_pipeline="teste",
                status="REVISAO",
                http_status=200,
                prefixo_pacote=prefixos["processamentos"],
                recebido_em=criado,
                expira_em=vence_em,
            )
        )
        sessao.add(
            CasoRevisao(
                id=ids["casos"],
                processamento_id=ids["processamentos"],
                sha256_imagem=sha256(conteudo),
                tipo_documento="CPF",
                versao_pipeline="teste",
                prefixo_pacote=prefixos["casos"],
                criado_em=criado,
                expira_em=vence_em,
            )
        )
        sessao.add(
            TarefaExtracao(
                id=ids["tarefas"],
                tipo_documento="CPF",
                sha256_imagem=sha256(conteudo),
                formato="png",
                chave_imagem=f"{prefixos['tarefas']}/imagem_recebida.png",
                situacao="PENDENTE",
                disponivel_em=criado,
                criado_em=criado,
                expira_em=vence_em,
            )
        )
    return ids


def _restantes(repositorio: Repositorio, ids: dict[str, str]) -> dict[str, bool]:
    """Which seeded records are still in the database."""
    with repositorio.sessoes() as sessao:
        return {
            "processamentos": sessao.get(Processamento, ids["processamentos"]) is not None,
            "casos": sessao.get(CasoRevisao, ids["casos"]) is not None,
            "tarefas": sessao.get(TarefaExtracao, ids["tarefas"]) is not None,
        }


def _eventos(buffer: io.StringIO, evento: str) -> list[dict[str, Any]]:
    linhas = [json.loads(linha) for linha in buffer.getvalue().splitlines() if linha.strip()]
    return [linha for linha in linhas if linha.get("event") == evento]


def _assert_log_sem_valores(buffer: io.StringIO, etapa: str) -> None:
    [falha] = _eventos(buffer, "limpeza_falhou")
    # Only the stage and the exception type, never the message (invariant 10).
    assert {k: falha[k] for k in ("etapa", "erro")} == {"etapa": etapa, "erro": "RuntimeError"}
    assert set(falha) <= {"event", "etapa", "erro", "level", "logger", "timestamp"}
    assert VALOR_SENSIVEL not in buffer.getvalue()
    assert "banco fora" not in buffer.getvalue()


def _quebrar(*args: object, **kwargs: object) -> list[object]:
    raise RuntimeError(f"banco fora {VALOR_SENSIVEL}")


@pytest.mark.parametrize(
    ("etapa", "alvo"),
    [
        ("processamentos", (Repositorio, "processamentos_expirados")),
        ("casos", (Repositorio, "casos_expirados")),
        ("tarefas", (Fila, "expiradas")),
    ],
)
def test_consulta_que_falha_nao_derruba_as_outras_etapas(
    repositorio: Repositorio,
    objetos: Objetos,
    monkeypatch: pytest.MonkeyPatch,
    etapa: str,
    alvo: tuple[type, str],
) -> None:
    agora = datetime.now(UTC)
    ids = _semear_vencidos(repositorio, objetos, agora + timedelta(hours=8))
    monkeypatch.setattr(*alvo, _quebrar)
    buffer = io.StringIO()
    configurar_logs("DEBUG", json=True, stream=buffer)

    relatorio = executar_limpeza(repositorio, objetos, agora + timedelta(hours=9))

    assert relatorio.falhas == 1
    outras = {"processamentos", "casos", "tarefas"} - {etapa}
    # The stage whose listing failed keeps its record for the next round; the others
    # still delete their expired record and its objects.
    assert getattr(relatorio, etapa) == 0
    assert all(getattr(relatorio, outra) == 1 for outra in outras)
    assert _restantes(repositorio, ids) == {e: e == etapa for e in ids}
    assert relatorio.objetos == len(outras)
    _assert_log_sem_valores(buffer, etapa)


def _preparar_main(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, argv: list[str], rodadas: list[object]
) -> tuple[io.StringIO, list[object]]:
    """`main()` with the test settings, logs in a buffer and a scripted `executar_limpeza`:
    each entry of `rodadas` is either an exception to raise or a report to return. Returns
    the log buffer and the list of rounds that ran."""
    buffer = io.StringIO()
    feitas: list[object] = []
    monkeypatch.setattr("sys.argv", ["limpeza", *argv])
    monkeypatch.setattr(limpeza, "obter_settings", lambda: settings)
    monkeypatch.setattr(
        limpeza, "configurar_logs", lambda nivel, json: configurar_logs(nivel, json, buffer)
    )
    chamadas = iter(rodadas)

    def rodada(*args: object, **kwargs: object) -> RelatorioLimpeza:
        proxima = next(chamadas)
        feitas.append(proxima)
        if isinstance(proxima, BaseException):
            raise proxima
        assert isinstance(proxima, RelatorioLimpeza)
        return proxima

    monkeypatch.setattr(limpeza, "executar_limpeza", rodada)
    return buffer, feitas


def test_loop_sobrevive_a_rodada_que_falha(
    settings: Settings, aws: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    rodadas: list[object] = [RuntimeError(f"banco fora {VALOR_SENSIVEL}"), RelatorioLimpeza()]
    buffer, feitas = _preparar_main(
        settings, monkeypatch, ["--loop"], [*rodadas, RelatorioLimpeza()]
    )
    esperas: list[float] = []

    def dormir(segundos: float) -> None:
        esperas.append(segundos)
        if len(esperas) == 2:
            raise _Fim

    monkeypatch.setattr("app.armazenamento.limpeza.time.sleep", dormir)

    with pytest.raises(_Fim):
        limpeza.main()

    # The failed round did not stop the loop: the second one ran and the loop went on to
    # wait for a third.
    assert feitas == rodadas
    assert esperas == [settings.limpeza_intervalo_s] * 2
    _assert_log_sem_valores(buffer, "rodada")


def test_loop_deixa_passar_interrupcao(
    settings: Settings, aws: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _preparar_main(settings, monkeypatch, ["--loop"], [KeyboardInterrupt()])

    def dormir(segundos: float) -> None:
        raise _Fim  # an interrupt that was swallowed would reach the wait

    monkeypatch.setattr("app.armazenamento.limpeza.time.sleep", dormir)

    with pytest.raises(KeyboardInterrupt):
        limpeza.main()


@pytest.mark.parametrize(("falhas", "codigo"), [(0, 0), (2, 1)])
def test_rodada_unica_sai_com_erro_quando_houve_falha(
    settings: Settings, aws: None, monkeypatch: pytest.MonkeyPatch, falhas: int, codigo: int
) -> None:
    _preparar_main(settings, monkeypatch, [], [RelatorioLimpeza(falhas=falhas)])
    monkeypatch.setattr(
        "app.armazenamento.limpeza.time.sleep", lambda segundos: pytest.fail("one round only")
    )

    assert limpeza.main() == codigo


def test_rodada_unica_que_quebra_sai_com_erro(
    settings: Settings, aws: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    buffer, _ = _preparar_main(
        settings, monkeypatch, [], [RuntimeError(f"banco fora {VALOR_SENSIVEL}")]
    )
    monkeypatch.setattr(
        "app.armazenamento.limpeza.time.sleep", lambda segundos: pytest.fail("one round only")
    )

    assert limpeza.main() == 1
    _assert_log_sem_valores(buffer, "rodada")
