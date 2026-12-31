"""Invariant 11 guard: unmarked tests get no network beyond the machine and no provider keys.

The autouse fixture `isolamento` is registered in tests/conftest.py. It lives in its own
module, which imports only `app.config`, so a nested pytest can load it alone
(tests/test_isolamento.py). Tests with a real marker are left untouched.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from app.config import Settings

# Markers that allow real calls; pyproject.toml deselects them by default.
MARCADORES_REAIS = ("provider_real", "ocr_real", "integracao")

# Removed from the environment of unmarked tests (names compared in upper case):
# - every `Settings` field, since `Settings(_env_file=None)` still reads the OS environment
#   (OPENAI_API_KEY, S3_SECRET_ACCESS_KEY, DATABASE_URL, LEITOR_VISUAL_PROVIDER...);
# - what the SDKs under app/providers/ and app/armazenamento/ read on their own: the openai
#   SDK (OPENAI_*, AZURE_OPENAI_*), boto3 (AWS_*), PaddleOCR (PADDLEOCR_ACCESS_TOKEN) and the
#   hubs it downloads weights from (HF_TOKEN, HUGGING_FACE_HUB_TOKEN, MODELSCOPE_API_TOKEN).
PREFIXOS_REMOVIDOS = ("OPENAI_", "AZURE_OPENAI_", "AWS_")
VARIAVEIS_REMOVIDAS = frozenset(
    {"PADDLEOCR_ACCESS_TOKEN", "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "MODELSCOPE_API_TOKEN"}
)
NOMES_LOCAIS = frozenset({"localhost"})


class RedeBloqueada(RuntimeError):
    """An unmarked test tried to connect outside the machine (invariant 11).

    Not an OSError on purpose: code that handles connection errors (retries, httpx turning
    OSError into ConnectError, fallbacks) must not take it for a network failure.
    """


@dataclass
class Isolamento:
    """Destinations blocked during the test; any left at teardown fails the test."""

    bloqueadas: list[str] = field(default_factory=list)


def variaveis_removidas(ambiente: Iterable[str]) -> list[str]:
    campos = set(Settings.model_fields)
    return [
        nome
        for nome in ambiente
        if nome.lower() in campos
        or nome.upper().startswith(PREFIXOS_REMOVIDOS)
        or nome.upper() in VARIAVEIS_REMOVIDAS
    ]


def _loopback(host: object) -> bool:
    if not isinstance(host, str):
        return False
    if host.lower() in NOMES_LOCAIS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def portas_proxy_locais() -> frozenset[int]:
    """Ports of HTTP proxies on loopback (environment or system settings).

    Loopback is allowed, so a local proxy would be a way out of the machine.
    """
    portas: set[int] = set()
    for nome, url in urllib.request.getproxies().items():
        if nome == "no":
            continue
        partes = urllib.parse.urlsplit(url if "://" in url else f"http://{url}")
        if _loopback(partes.hostname):
            try:
                portas.add(partes.port or (443 if partes.scheme == "https" else 80))
            except ValueError:
                continue
    return frozenset(portas)


def destino_local(familia: int, endereco: object, portas_proxy: frozenset[int]) -> bool:
    """True for a unix socket or a loopback address that is not a proxy."""
    if familia == socket.AF_UNIX:
        return True
    if familia not in (socket.AF_INET, socket.AF_INET6):
        return False
    if not isinstance(endereco, tuple) or len(endereco) < 2:
        return False
    host, porta = endereco[0], endereco[1]
    return _loopback(host) and porta not in portas_proxy


def _descrever(endereco: object) -> str:
    if isinstance(endereco, tuple) and len(endereco) >= 2:
        host, porta = endereco[0], endereco[1]
        return f"[{host}]:{porta}" if ":" in str(host) else f"{host}:{porta}"
    return repr(endereco)


@pytest.fixture(autouse=True)
def isolamento(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Isolamento | None]:
    if any(request.node.get_closest_marker(nome) for nome in MARCADORES_REAIS):
        yield None
        return

    # Before the test body: variables a test sets with monkeypatch.setenv stay.
    for nome in variaveis_removidas(list(os.environ)):
        monkeypatch.delenv(nome, raising=False)

    estado = Isolamento()
    portas_proxy = portas_proxy_locais()
    conectar = socket.socket.connect
    conectar_ex = socket.socket.connect_ex
    criar_conexao = socket.create_connection

    def barrar(familia: int, endereco: object) -> None:
        if destino_local(familia, endereco, portas_proxy):
            return
        destino = _descrever(endereco)
        estado.bloqueadas.append(destino)
        raise RedeBloqueada(
            f"Invariant 11: a test without a real marker tried to connect to {destino}. "
            "Use the fakes and the recorded responses; real calls only in tests marked "
            + ", ".join(MARCADORES_REAIS)
            + "."
        )

    def connect(self: socket.socket, endereco: Any) -> None:
        barrar(self.family, endereco)
        conectar(self, endereco)

    def connect_ex(self: socket.socket, endereco: Any) -> int:
        barrar(self.family, endereco)
        return conectar_ex(self, endereco)

    def create_connection(endereco: Any, *args: Any, **kwargs: Any) -> socket.socket:
        # Checked before the name is resolved: no DNS lookup for a blocked host.
        barrar(socket.AF_INET, endereco)
        return criar_conexao(endereco, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    yield estado
    if estado.bloqueadas:
        pytest.fail(
            "Invariant 11: blocked connection(s) to "
            + ", ".join(estado.bloqueadas)
            + "; the code under test caught the error, but the test still reached for the "
            "network.",
            pytrace=False,
        )
