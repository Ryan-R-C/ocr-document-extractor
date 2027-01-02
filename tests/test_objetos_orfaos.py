"""Stored objects that no database row will ever expire are deleted on the spot.

The cleanup job only deletes what the database points to (decisions 23, 95 and 151), so a
write that fails after objects were stored must not leave them for the bucket lifecycle.
"""

from __future__ import annotations

import asyncio
import io
import json

import pytest

from app.api.contrato import RequisicaoExtracao, TipoDocumento
from app.armazenamento import retencao
from app.armazenamento.modelos import CasoRevisao
from app.logs import configurar_logs
from tests.conftest import b64, cpf_sintetico, gravacao_cpf, gravacao_cpf_em_revisao, imagem_png

# Keys every event carries; the rest is what the service chose to log.
CHAVES_PADRAO = {"event", "level", "logger", "timestamp", "sistema"}


class ErroSimulado(Exception):
    pass


def _post(cliente, conteudo: bytes, caminho: str = "/v1/extracoes"):
    return cliente.post(caminho, json={"tipo_documento": "CPF", "imagem_base64": b64(conteudo)})


def _sem_id(corpo: dict) -> dict:
    return {k: v for k, v in corpo.items() if k != "id_processamento"}


def _falhar_a_partir_da(monkeypatch, alvo, metodo: str, chamada: int, mensagem: str) -> None:
    """`alvo.metodo` works until call number `chamada - 1`, then raises."""
    original = getattr(alvo, metodo)
    contagem = 0

    def talvez(*args, **kwargs):
        nonlocal contagem
        contagem += 1
        if contagem >= chamada:
            raise ErroSimulado(mensagem)
        return original(*args, **kwargs)

    monkeypatch.setattr(alvo, metodo, talvez)


def _casos(repositorio) -> list[CasoRevisao]:
    with repositorio.sessoes() as sessao:
        return list(sessao.query(CasoRevisao))


def _capturar_logs() -> io.StringIO:
    """After the client exists: `criar_app` configures the logs to stderr."""
    saida = io.StringIO()
    configurar_logs("INFO", json=True, stream=saida)
    return saida


def _eventos(saida: io.StringIO, nome: str) -> list[dict]:
    eventos = [json.loads(linha) for linha in saida.getvalue().splitlines() if linha]
    return [e for e in eventos if e["event"] == nome]


def test_auditoria_parcial_nao_deixa_objetos(
    cliente, settings, gravar, objetos, repositorio, monkeypatch
) -> None:
    conteudo = imagem_png(501)
    gravar(conteudo, gravacao_cpf(cpf_sintetico(501)))
    # auditoria.json and resposta.json (with the read values) are written, then it fails.
    _falhar_a_partir_da(monkeypatch, objetos, "gravar", 3, "s3 fora")

    resposta = _post(cliente, conteudo)
    assert resposta.status_code == 200  # audit failure does not block the response
    id_proc = resposta.json()["id_processamento"]
    assert repositorio.obter(id_proc).prefixo_pacote is None
    assert objetos.listar(f"{retencao.prefixo_pacote(settings, id_proc)}/") == []


def test_registro_que_falha_nao_deixa_pacote_nem_copia_de_revisao(
    cliente, settings, gravar, objetos, repositorio, monkeypatch
) -> None:
    conteudo = imagem_png(502)
    gravar(conteudo, gravacao_cpf_em_revisao(cpf_sintetico(502)))
    _falhar_a_partir_da(monkeypatch, repositorio, "registrar", 1, "banco fora")

    resposta = _post(cliente, conteudo)
    assert resposta.status_code == 200 and resposta.json()["status"] == "REVISAO"
    id_proc = resposta.json()["id_processamento"]
    assert repositorio.obter(id_proc) is None
    assert objetos.listar(f"{retencao.prefixo_pacote(settings, id_proc)}/") == []
    assert objetos.listar(f"{retencao.PREFIXO_REVISAO}/") == []

    # The response is the one the same document gets when the database works.
    monkeypatch.undo()
    de_novo = _post(cliente, conteudo)
    assert de_novo.status_code == 200
    assert _sem_id(de_novo.json()) == _sem_id(resposta.json())


def test_registro_gravado_apesar_do_erro_mantem_o_que_ele_aponta(
    cliente, gravar, objetos, repositorio, monkeypatch
) -> None:
    """The error came after the commit, or another worker registered the same id first: a
    row points to the package and the review case to its copy, so both stay."""
    conteudo = imagem_png(503)
    gravar(conteudo, gravacao_cpf_em_revisao(cpf_sintetico(503)))
    registrar = repositorio.registrar

    def grava_e_falha(*args, **kwargs) -> None:
        registrar(*args, **kwargs)
        raise ErroSimulado("conexão caiu depois do commit")

    monkeypatch.setattr(repositorio, "registrar", grava_e_falha)
    resposta = _post(cliente, conteudo)
    id_proc = resposta.json()["id_processamento"]
    registro = repositorio.obter(id_proc)
    assert registro is not None and objetos.listar(f"{registro.prefixo_pacote}/")
    [caso] = _casos(repositorio)
    assert objetos.listar(f"{caso.prefixo_pacote}/")
    consulta = cliente.get(f"/v1/extracoes/{id_proc}")
    assert consulta.status_code == 200
    assert _sem_id(consulta.json()) == _sem_id(resposta.json())


def test_banco_fora_tambem_apaga_os_orfaos(
    cliente, settings, gravar, objetos, repositorio, monkeypatch
) -> None:
    """A database down for the write is most likely down for the check too: the objects
    are deleted all the same, and the response is still served."""
    conteudo = imagem_png(509)
    gravar(conteudo, gravacao_cpf_em_revisao(cpf_sintetico(509)))
    for metodo in ("registrar", "obter", "obter_caso"):
        _falhar_a_partir_da(monkeypatch, repositorio, metodo, 1, "banco fora")

    resposta = _post(cliente, conteudo)
    assert resposta.status_code == 200 and resposta.json()["status"] == "REVISAO"
    id_proc = resposta.json()["id_processamento"]
    assert objetos.listar(f"{retencao.prefixo_pacote(settings, id_proc)}/") == []
    assert objetos.listar(f"{retencao.PREFIXO_REVISAO}/") == []


def test_copia_de_revisao_parcial_nao_fica(
    cliente, gravar, objetos, repositorio, monkeypatch
) -> None:
    conteudo = imagem_png(504)
    gravar(conteudo, gravacao_cpf_em_revisao(cpf_sintetico(504)))
    _falhar_a_partir_da(monkeypatch, objetos.cliente, "copy_object", 2, "s3 fora")

    resposta = _post(cliente, conteudo)
    assert resposta.status_code == 200 and resposta.json()["status"] == "REVISAO"
    assert _casos(repositorio) == []
    assert objetos.listar(f"{retencao.PREFIXO_REVISAO}/") == []


def test_fila_que_falha_nao_deixa_a_imagem(cliente, servico, objetos, monkeypatch) -> None:
    _falhar_a_partir_da(monkeypatch, servico.fila, "enfileirar", 1, "banco fora")
    resposta = _post(cliente, imagem_png(505), "/v1/extracoes/assincronas")
    assert resposta.status_code == 500
    assert objetos.listar(f"{retencao.PREFIXO_FILA}/") == []


def test_fila_que_falha_levanta_o_erro_original(servico, objetos, monkeypatch) -> None:
    _falhar_a_partir_da(monkeypatch, servico.fila, "enfileirar", 1, "banco fora")
    requisicao = RequisicaoExtracao(
        tipo_documento=TipoDocumento.CPF, imagem_base64=b64(imagem_png(506))
    )
    with pytest.raises(ErroSimulado, match="banco fora"):
        asyncio.run(servico.enfileirar(requisicao, sistema=None))
    assert objetos.listar(f"{retencao.PREFIXO_FILA}/") == []


def test_fila_gravada_apesar_do_erro_mantem_a_imagem(
    cliente, servico, objetos, monkeypatch
) -> None:
    """The error came after the commit: the task row exists and the worker will read its
    image, so the image stays (the cleanup job deletes both at the TTL)."""
    enfileirar = servico.fila.enfileirar

    def grava_e_falha(tarefa) -> None:
        enfileirar(tarefa)
        raise ErroSimulado("conexão caiu depois do commit")

    monkeypatch.setattr(servico.fila, "enfileirar", grava_e_falha)
    resposta = _post(cliente, imagem_png(507), "/v1/extracoes/assincronas")
    assert resposta.status_code == 500
    [chave] = objetos.listar(f"{retencao.PREFIXO_FILA}/")
    id_proc = chave.split("/")[1]
    tarefa = servico.fila.obter(id_proc)
    assert tarefa is not None and tarefa.chave_imagem == chave


def _apagar_falha(monkeypatch, objetos, cpf: str) -> None:
    def falha(prefixo: str) -> int:
        raise ErroSimulado(f"não apagou {cpf}")  # the message must never reach the log

    monkeypatch.setattr(objetos, "apagar_prefixo", falha)


def _confere_log_da_limpeza(saida: io.StringIO, id_proc: str, cpf: str) -> None:
    [evento] = _eventos(saida, "objetos_orfaos_nao_apagados")
    assert set(evento) - CHAVES_PADRAO == {"id_processamento", "erro"}
    assert evento["id_processamento"] == id_proc and evento["erro"] == "ErroSimulado"
    assert cpf not in saida.getvalue()


@pytest.mark.parametrize("falha", ["auditoria", "registro"])
def test_limpeza_que_falha_nao_muda_a_resposta(
    falha, cliente, gravar, objetos, repositorio, monkeypatch
) -> None:
    cpf = cpf_sintetico(507)
    conteudo = imagem_png(507)
    gravar(conteudo, gravacao_cpf(cpf))
    if falha == "auditoria":
        _falhar_a_partir_da(monkeypatch, objetos, "gravar", 3, "s3 fora")
    else:
        _falhar_a_partir_da(monkeypatch, repositorio, "registrar", 1, "banco fora")
    _apagar_falha(monkeypatch, objetos, cpf)
    saida = _capturar_logs()

    resposta = _post(cliente, conteudo)
    assert resposta.status_code == 200 and resposta.json()["status"] == "APROVADO"
    _confere_log_da_limpeza(saida, resposta.json()["id_processamento"], cpf)


def test_limpeza_que_falha_na_fila_mantem_o_erro_original(
    cliente, servico, objetos, monkeypatch
) -> None:
    cpf = cpf_sintetico(508)
    _falhar_a_partir_da(monkeypatch, servico.fila, "enfileirar", 1, "banco fora")
    _apagar_falha(monkeypatch, objetos, cpf)
    saida = _capturar_logs()

    resposta = _post(cliente, imagem_png(508), "/v1/extracoes/assincronas")
    assert resposta.status_code == 500
    [interno] = _eventos(saida, "erro_interno")
    assert interno["erro"] == "ErroSimulado"
    _confere_log_da_limpeza(saida, interno["id_processamento"], cpf)
