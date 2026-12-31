"""Aísla GORKIA_BASE_DIR en todas las pruebas para no escribir en gorkia.log ni DB del usuario."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_base_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GORKIA_BASE_DIR", str(tmp_path))

