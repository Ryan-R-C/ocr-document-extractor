"""Settings that contradict each other fail at startup instead of silently degrading."""

from __future__ import annotations

import pytest

from app.config import Settings


def test_area_minima_do_documento_acima_da_maxima_e_recusada(monkeypatch) -> None:
    # With min > max no quadrilateral is ever accepted: every image would go to the readers
    # uncropped and the cut-document hint would never fire, with no error anywhere.
    monkeypatch.setenv("DOCUMENTO_AREA_MIN", "0.9")
    monkeypatch.setenv("DOCUMENTO_AREA_MAX", "0.5")
    with pytest.raises(ValueError, match="DOCUMENTO_AREA_MIN"):
        Settings(_env_file=None)


def test_area_minima_igual_a_maxima_e_aceita(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMENTO_AREA_MIN", "0.5")
    monkeypatch.setenv("DOCUMENTO_AREA_MAX", "0.5")
    s = Settings(_env_file=None)
    assert s.documento_area_min == s.documento_area_max == 0.5
