"""Gabarito sintético: bytes determinísticos. Só dados sintéticos."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image

from avaliacao import sintetico


def _hashes(pasta: Path) -> dict[str, str]:
    return {
        str(p.relative_to(pasta)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(pasta.rglob("*"))
        if p.is_file()
    }


def test_mesma_semente_gera_os_mesmos_bytes_em_qualquer_ordem(tmp_path: Path) -> None:
    sintetico.gerar(tmp_path / "a", quantidade=12, semente=11)
    # O ruído antigo (`Image.effect_noise`) vinha do rand() da libc, estado global do
    # processo: qualquer uso dele antes mudava os bytes do PNG. Agora não muda nada.
    Image.effect_noise((64, 64), 20)
    sintetico.gerar(tmp_path / "b", quantidade=12, semente=11)
    a = _hashes(tmp_path / "a")
    assert a == _hashes(tmp_path / "b")
    assert len(a) == 1 + 2 * 12  # manifesto, imagens e gravações
    sintetico.gerar(tmp_path / "c", quantidade=12, semente=12)
    assert _hashes(tmp_path / "c") != a
