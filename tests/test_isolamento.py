"""Invariant 11: unmarked tests get no network beyond the machine and no provider keys.

The guard is the autouse fixture `isolamento` (tests/isolamento.py, registered in
tests/conftest.py). Checks that need a test with a real marker, or a variable exported before
pytest starts, run in a nested pytest (pytester): `make test` deselects the real markers, so
a marked test here would never run.
"""

from __future__ import annotations

import re
import socket
import tempfile
import tomllib
from pathlib import Path

import pytest

from tests.isolamento import MARCADORES_REAIS, Isolamento, RedeBloqueada, destino_local

pytest_plugins = ["pytester"]

RAIZ = Path(__file__).resolve().parents[1]
# RFC 5737 documentation range (TEST-NET-1): never routable.
TEST_NET_1 = ("192.0.2.1", 443)
CHAVE_EXPORTADA = "chave-sintetica-exportada-0000"


def test_conexao_para_fora_da_maquina_e_bloqueada(isolamento: Isolamento) -> None:
    with pytest.raises(RedeBloqueada, match="Invariant 11"):
        socket.create_connection(TEST_NET_1, timeout=1)
    with socket.socket() as cliente:
        with pytest.raises(RedeBloqueada, match="Invariant 11"):
            cliente.connect(TEST_NET_1)
        with pytest.raises(RedeBloqueada, match="Invariant 11"):
            cliente.connect_ex(TEST_NET_1)
    # Every attempt is recorded, so code that swallows the error still fails the test at
    # teardown; this test expects them, so it clears the record.
    assert isolamento.bloqueadas == ["192.0.2.1:443"] * 3
    isolamento.bloqueadas.clear()


def test_loopback_nao_e_bloqueado() -> None:
    with socket.create_server(("127.0.0.1", 0)) as servidor:
        porta = servidor.getsockname()[1]
        with socket.create_connection(("127.0.0.1", porta), timeout=1):
            pass
        with socket.create_connection(("localhost", porta), timeout=1):
            pass
        with socket.socket() as cliente:
            assert cliente.connect_ex(("127.0.0.1", porta)) == 0
    # A bound socket that does not listen refuses the connection: the guard lets the
    # attempt through and the error is the operating system's, not the guard's.
    with socket.socket() as sem_escuta:
        sem_escuta.bind(("127.0.0.1", 0))
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(sem_escuta.getsockname(), timeout=1)


def test_socket_unix_nao_e_bloqueado() -> None:
    # tempfile instead of tmp_path: the path of a unix socket is limited to ~100 bytes.
    with tempfile.TemporaryDirectory() as diretorio:
        caminho = str(Path(diretorio) / "s")
        with socket.socket(socket.AF_UNIX) as servidor:
            servidor.bind(caminho)
            servidor.listen()
            with socket.socket(socket.AF_UNIX) as cliente:
                cliente.connect(caminho)


@pytest.mark.parametrize(
    ("familia", "endereco", "permitido"),
    [
        (socket.AF_UNIX, "/tmp/qualquer.sock", True),
        (socket.AF_UNIX, b"\0abstrato", True),
        (socket.AF_INET, ("127.0.0.1", 80), True),
        (socket.AF_INET, ("127.4.5.6", 80), True),
        (socket.AF_INET, ("localhost", 80), True),
        (socket.AF_INET6, ("::1", 80, 0, 0), True),
        (socket.AF_INET, ("192.0.2.1", 443), False),
        (socket.AF_INET, ("10.0.0.1", 5432), False),
        (socket.AF_INET, ("0.0.0.0", 80), False),
        (socket.AF_INET, ("api.openai.com", 443), False),
        (socket.AF_INET6, ("2001:db8::1", 443, 0, 0), False),
        # A proxy on loopback is a way out of the machine: its port is blocked.
        (socket.AF_INET, ("127.0.0.1", 3128), False),
        (socket.AF_INET6, ("::1", 3128, 0, 0), False),
    ],
)
def test_destinos_locais(familia: int, endereco: object, permitido: bool) -> None:
    assert destino_local(familia, endereco, portas_proxy=frozenset({3128})) is permitido


def test_marcadores_reais_sao_os_que_o_pyproject_desliga() -> None:
    config = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    addopts = config["tool"]["pytest"]["ini_options"]["addopts"]
    assert set(re.findall(r"not (\w+)", addopts)) == set(MARCADORES_REAIS)


SUBTESTES = """
import os
import socket

import _socket
import pytest

from app.config import Settings
from tests.isolamento import MARCADORES_REAIS


def guarda_ligada():
    return socket.socket.connect is not _socket.socket.connect


def test_sem_marcador():
    for nome in ("OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "S3_SECRET_ACCESS_KEY",
                 "LEITOR_VISUAL_PROVIDER", "hf_token"):
        assert nome not in os.environ, nome
    assert os.environ["VARIAVEL_NEUTRA"] == "fica"
    assert Settings(_env_file=None).openai_api_key is None
    assert Settings(_env_file=None).leitor_visual_provider == "openai"
    assert guarda_ligada()


@pytest.mark.parametrize(
    "marcador", [pytest.param(m, marks=getattr(pytest.mark, m)) for m in MARCADORES_REAIS]
)
def test_com_marcador_real(marcador):
    assert os.environ["OPENAI_API_KEY"] == "{chave}"
    assert os.environ["hf_token"] == "{chave}"
    assert not guarda_ligada()
    assert socket.create_connection.__module__ == "socket"
"""


def test_chave_exportada_some_so_nos_testes_sem_marcador_real(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A nested pytest in a new process, with the keys exported as if in the shell.

    A subprocess and not `runpytest_inprocess`: in this process the guard of this test is
    already on, so the nested marked test could not see it off.
    """
    for nome in ("OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "S3_SECRET_ACCESS_KEY", "hf_token"):
        monkeypatch.setenv(nome, CHAVE_EXPORTADA)
    monkeypatch.setenv("LEITOR_VISUAL_PROVIDER", "fake")
    monkeypatch.setenv("VARIAVEL_NEUTRA", "fica")
    monkeypatch.setenv("PYTHONPATH", str(RAIZ))
    pytester.makeini(
        "[pytest]\nmarkers =\n" + "".join(f"    {m}: real\n" for m in MARCADORES_REAIS)
    )
    pytester.makeconftest("from tests.isolamento import isolamento  # noqa: F401\n")
    pytester.makepyfile(test_sub=SUBTESTES.replace("{chave}", CHAVE_EXPORTADA))
    resultado = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    resultado.assert_outcomes(passed=1 + len(MARCADORES_REAIS))


def test_tentativa_engolida_pelo_codigo_ainda_falha_o_teste(pytester: pytest.Pytester) -> None:
    pytester.makeconftest("from tests.isolamento import isolamento  # noqa: F401\n")
    pytester.makepyfile(
        test_sub=f"""
import socket


def test_engole_o_erro():
    try:
        socket.create_connection({TEST_NET_1!r}, timeout=1)
    except Exception:
        pass
"""
    )
    resultado = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    resultado.assert_outcomes(passed=1, errors=1)
    resultado.stdout.fnmatch_lines(["*Invariant 11*192.0.2.1:443*"])
