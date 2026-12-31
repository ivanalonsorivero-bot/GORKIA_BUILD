"""Pruebas automatizadas de Fase 1 para GorkIA (portabilidad, SQLite FTS5, asimilación, evaluador y UI)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import pytest

from src.config import AppConfig, load_config, save_config
from src.core.assimilator import KnowledgeAssimilator
from src.core.evaluator import OptionEvaluator
from src.core.exporter import export_evaluation_to_file
from src.core.ingestion import clean_subtitle_text, ingest_file, ingest_text
from src.core.retrieval import build_fts5_query, retrieve_context
from src.database.connection import open_connection
from src.database.repositories import GorkiaRepository
from src.paths import get_base_dir, resolve_frozen_base_dir
from src.services.llm_client import LLMResponse, extract_json_payload


def test_portable_frozen_path_resolution(tmp_path: Path) -> None:
    # Simulación macOS .app bundle
    app_exe = tmp_path / "GorkIA.app" / "Contents" / "MacOS" / "GorkIA"
    app_exe.parent.mkdir(parents=True)
    app_exe.touch()
    assert resolve_frozen_base_dir(app_exe) == tmp_path.resolve()

    # Simulación ejecutable Windows / binario directo
    win_dir = tmp_path / "USB_GorkIA"
    win_dir.mkdir()
    win_exe = win_dir / "GorkIA.exe"
    win_exe.touch()
    assert resolve_frozen_base_dir(win_exe) == win_dir.resolve()


def test_config_dual_tier_and_atomic_save(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(
        llm_provider="anthropic",
        anthropic_api_key="sk-ant-test",
        anthropic_model="claude-sonnet-4-20250514",
        anthropic_extraction_model="claude-3-5-haiku-latest",
        gemini_api_key="AIza-test",
        gemini_model="gemini-2.5-pro",
        gemini_extraction_model="gemini-2.5-flash",
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.llm_provider == "anthropic"
    assert loaded.active_api_key() == "sk-ant-test"
    assert loaded.active_model("reasoning") == "claude-sonnet-4-20250514"
    assert loaded.active_model("extraction") == "claude-3-5-haiku-latest"

    loaded.llm_provider = "gemini"
    assert loaded.active_api_key() == "AIza-test"
    assert loaded.active_model("reasoning") == "gemini-2.5-pro"
    assert loaded.active_model("extraction") == "gemini-2.5-flash"


def test_sqlite_exfat_pragmas_and_fts5_spanish(tmp_path: Path) -> None:
    db_path = tmp_path / "criterio_y_datos.db"
    repo = GorkiaRepository(db_path)

    with open_connection(db_path) as conn:
        jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert str(jm).lower() == "delete"
        assert int(fk) == 1

    res = ingest_text(
        repo,
        title="Directo @eldividendo3101 sobre trampas de dividendo",
        raw_content=(
            "Gorka explica que jamás compra una empresa solo por un yield del 9%. "
            "Cuando el payout sobre flujo de caja libre supera el 90% y la deuda neta/EBITDA "
            "es desproporcionada, suele ser una trampa de dividendo en negocios cíclicos."
        ),
        source_date="2024-05-10",
        speaker_mode="solo_gorka",
    )
    assert res.source_id > 0
    assert res.chunk_count == 1
    assert res.duplicate_of is None

    # Duplicado detectado automáticamente
    dup = ingest_text(
        repo,
        title="Duplicado",
        raw_content=(
            "Gorka explica que jamás compra una empresa solo por un yield del 9%. "
            "Cuando el payout sobre flujo de caja libre supera el 90% y la deuda neta/EBITDA "
            "es desproporcionada, suele ser una trampa de dividendo en negocios cíclicos."
        ),
    )
    assert dup.duplicate_of is not None
    assert dup.source_id == res.source_id

    # Búsqueda insensible a tildes (ciclicos -> cíclicos)
    fts_q = build_fts5_query("Quiero analizar ciclicos con payout alto y deuda")
    hits = repo.search_chunks_fts(fts_q)
    assert len(hits) == 1
    assert hits[0].source_id == res.source_id

    # Cascada de borrado limpia FTS5 sin errores
    repo.delete_source(res.source_id)
    assert repo.search_chunks_fts(fts_q) == []


def test_subtitle_cleaning_and_file_ingestion(tmp_path: Path) -> None:
    srt_file = tmp_path / "gorka_qa.srt"
    srt_file.write_text(
        "1\n00:00:01,000 --> 00:00:04,000\nLo primero es dormir tranquilo por la noche.\n\n"
        "2\n00:00:04,100 --> 00:00:08,000\nLo primero es dormir tranquilo por la noche.\n"
        "3\n00:00:08,100 --> 00:00:12,000\nLa asignación de capital manda siempre.\n",
        encoding="utf-8",
    )
    cleaned = clean_subtitle_text(srt_file.read_text(encoding="utf-8"))
    assert "00:00" not in cleaned
    assert cleaned.count("dormir tranquilo") == 1

    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    res = ingest_file(repo, srt_file, source_date="2025-01-15")
    assert res.chunk_count == 1


def test_json_extractor_and_incremental_assimilation_with_quarantine_and_rollback(tmp_path: Path) -> None:
    assert extract_json_payload('```json\n{"ok": true}\n```') == {"ok": True}

    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    cfg = AppConfig(
        llm_provider="gemini",
        gemini_api_key="fake-key",
        automation_mode="auto_with_quarantine",
    )

    src = ingest_text(
        repo,
        title="Charla conjunta con invitado sobre Enagás y JNJ",
        raw_content="Gorka: En 2022 Enagás tenía payout tenso; prefiero calidad. Invitado: A mí me gusta especular.",
        source_date="2022-03-10",
        speaker_mode="multi_speaker",
        other_speakers="Loco del Dividendo",
    )

    fake_extraction = (
        {
            "notes": [
                {
                    "note_type": "asset_case",
                    "title": "Precaución con payout tenso en Enagás",
                    "abstract_rule": "Descartar empresas cuyo flujo de caja libre no cubra cómodamente el dividendo.",
                    "asset_or_topic": "Enagás",
                    "context_date": "2022-03-10",
                    "conditions_at_time": "Payout elevado y visibilidad limitada de caja en 2022.",
                    "speaker_confidence": "gorka_confirmado",
                    "exact_quote": "En 2022 Enagás tenía payout tenso; prefiero calidad.",
                },
                {
                    "note_type": "principle",
                    "title": "Opinión dudosa posiblemente del invitado",
                    "abstract_rule": "Especular a corto plazo.",
                    "asset_or_topic": "",
                    "context_date": "2022-03-10",
                    "conditions_at_time": "",
                    "speaker_confidence": "dudoso",
                    "exact_quote": "A mí me gusta especular.",
                },
            ]
        },
        LLMResponse(text="{}", provider="gemini", model="gemini-2.5-flash", usage={}),
    )

    fake_consolidation = (
        {
            "sections": {
                "non_negotiables": "- Priorizar calidad empresarial y tranquilidad mental [Fuente #1 · 2022-03-10].",
                "red_flags": "- Payout sobre FCF insostenible [Fuente #1 · 2022-03-10].",
                "evaluation_criteria": "- Cobertura del dividendo mediante FCF.",
                "methodology": "- Filtrar primero red flags de balance y FCF.",
                "real_examples": "- **Enagás (2022-03-10):** Payout tenso entonces -> principio: exigir cobertura sólida de FCF.",
            },
            "change_summary": "Integrado filtro de FCF y precedente temporal de Enagás (2022).",
            "contradictions": [],
        },
        LLMResponse(text="{}", provider="gemini", model="gemini-2.5-pro", usage={}),
    )

    assimilator = KnowledgeAssimilator(repo, cfg)
    with patch.object(assimilator.llm, "complete_json", side_effect=[fake_extraction, fake_consolidation]):
        report = assimilator.run_assimilation(mode="incremental", auto_apply=True)

    assert report.applied is True
    assert report.new_manual_version == 1
    assert report.notes_assimilated == 1
    assert report.notes_quarantined == 1

    # Verificar que la nota dudosa NO aparece en FTS5 asimilado
    bundle = retrieve_context(repo, "Enagas especular payout FCF")
    assert len(bundle.notes) == 1
    assert bundle.notes[0].asset_or_topic == "Enagás"

    # Crear v2 manual y probar rollback a v1
    v2 = repo.save_criterion_manual(
        {"non_negotiables": "Cambio temporal"},
        change_summary="Edición de prueba",
    )
    assert v2 == 2
    revs = repo.list_manual_revisions("criterion")
    v1_rev = [r for r in revs if r["version_number"] == 1][0]
    v3 = repo.restore_manual_revision(v1_rev["id"])
    assert v3 == 3
    assert "Priorizar calidad empresarial" in repo.get_criterion_manual_dict()["non_negotiables"]

    # Evaluador + Exportación .md
    evaluator = OptionEvaluator(repo, cfg)
    fake_eval_resp = LLMResponse(
        text="## 1. Veredicto y Ranking\n| Posición | Opción | Estado | Puntuación | Resumen |\n|---|---|---|---|---|\n| 1 | PepsiCo | Apta | 8.5/10 | Calidad defensiva |",
        provider="gemini",
        model="gemini-2.5-pro",
        usage={},
    )
    with patch.object(evaluator.llm, "complete", return_value=fake_eval_resp):
        ev = evaluator.evaluate(
            title="PepsiCo vs TrampaYield",
            decision_context="Invertir 3.000€ a largo plazo",
            options=[
                {"label": "Opción A", "name": "PepsiCo", "details": "Yield 3.8%, FCF sólido"},
                {"label": "Opción B", "name": "TrampaYield", "details": "Yield 11%, payout FCF 130%"},
            ],
            use_fts5=True,
            evaluation_date="2026-12-25",
        )

    assert ev.evaluation_id > 0
    saved = repo.get_evaluation(ev.evaluation_id)
    assert saved is not None
    assert saved["evaluation_date"] == "2026-12-25"

    out_md = export_evaluation_to_file(saved, tmp_path / "informe.md")
    md_text = out_md.read_text(encoding="utf-8")
    assert "PepsiCo" in md_text
    assert "Trazabilidad" in md_text


def test_pyside6_mainwindow_offscreen_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GORKIA_BASE_DIR", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert get_base_dir() == tmp_path.resolve()

    from PySide6.QtWidgets import QApplication

    from src.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    assert win.tabs.count() == 4
    # Cambiar tema claro <-> oscuro sin errores
    win._toggle_theme()
    win._toggle_theme()
    assert (tmp_path / "criterio_y_datos.db").exists()
    assert (tmp_path / "config.json").exists()
    win.close()
    app.processEvents()

