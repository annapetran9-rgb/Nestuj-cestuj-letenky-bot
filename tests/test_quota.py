"""Vyčerpaný limit databáze nesmí zasypat majitelku e-maily o selhání."""
from __future__ import annotations

import pytest

import pipeline
from storage.base import QuotaExceededError


@pytest.mark.parametrize(("argv", "expected"), [
    (["stats"], 0),
    (["analyze", "--notify", "--errors-only"], 0),
    (["analyze", "--notify"], 1),  # ranní souhrn: jedno upozornění denně
])
def test_vycerpany_limit(monkeypatch, capsys, argv, expected):
    def no_database(*_args):
        raise QuotaExceededError("vyčerpaný limit")

    monkeypatch.setattr(pipeline, "open_store", no_database)
    assert pipeline.main(argv) == expected
    assert "::warning::" in capsys.readouterr().out
