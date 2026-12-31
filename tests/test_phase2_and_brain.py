"""Pruebas completas del Cerebro Pensante (cadenas causales, lagunas), Estilo 2 pasos, TTS y migraciones."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config import AppConfig
from src.core.assimilator import KnowledgeAssimilator
from src.core.evaluator import OptionEvaluator
from src.core.exporter import build_evaluation_markdown
from src.core.ingestion import (
    clean_pasted_youtube_transcript,
    infer_date_from_filename,
    ingest_file,
    ingest_text,
)
from src.core.retrieval import retrieve_context
from src.database.repositories import GorkiaRepository
from src.services.llm_client import LLMClient, LLMError, LLMResponse
from src.services.tts_client import TTSResult, strip_markdown_for_tts
from src.services.youtube_client import (
    YouTubeTranscriptError,
    extract_youtube_video_id,
    format_transcript_snippets,
)


def test_youtube_transcript_cleaning_and_filename_date(tmp_path: Path) -> None:
    raw_yt = (
        "00:00\nHola a todos, hoy vamos a ver cómo analizo la deuda.\n"
        "00:05\nSi la deuda neta sobre EBITDA sube de tres veces.\n"
        "00:11\nEntonces ya me salto la empresa sin mirar el yield.\n"
        "01:02:15\nSalvo excepciones reguladas muy claras.\n"
    )
    cleaned = clean_pasted_youtube_transcript(raw_yt)
    assert "00:00" not in cleaned
    assert "01:02:15" not in cleaned
    assert "deuda neta sobre EBITDA" in cleaned

    assert infer_date_from_filename("2025-03-14_directo_eldividendo.txt") == "2025-03-14"
    assert infer_date_from_filename("20240901_qa_gorka.srt") == "2024-09-01"
    assert infer_date_from_filename("apuntes_sin_fecha.md") == ""

    f = tmp_path / "2025-04-20_gorka_moat.txt"
    f.write_text("La ventaja competitiva protege los márgenes durante recesiones.", encoding="utf-8")
    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    res = ingest_file(repo, f)
    src = repo.get_source(res.source_id)
    assert src is not None
    assert src["source_date"] == "2025-04-20"


def test_v1_to_v2_database_migration_preserves_data_and_rebuilds_fts(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v1.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT DEFAULT '');
        CREATE TABLE sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'transcript',
            origin_tag TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '',
            source_date TEXT NOT NULL DEFAULT '', file_name TEXT NOT NULL DEFAULT '',
            speaker_mode TEXT NOT NULL DEFAULT 'solo_gorka', other_speakers TEXT NOT NULL DEFAULT '',
            authority_level INTEGER NOT NULL DEFAULT 1, assimilation_status TEXT NOT NULL DEFAULT 'assimilated',
            assimilated_at TEXT, style_status TEXT NOT NULL DEFAULT 'pending', style_extracted_at TEXT,
            raw_content TEXT NOT NULL, content_hash TEXT NOT NULL, char_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE knowledge_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL, chunk_index INTEGER NOT NULL DEFAULT 0,
            note_type TEXT NOT NULL, title TEXT NOT NULL, abstract_rule TEXT NOT NULL,
            asset_or_topic TEXT NOT NULL DEFAULT '', context_date TEXT NOT NULL DEFAULT '',
            conditions_at_time TEXT NOT NULL DEFAULT '', speaker_confidence TEXT NOT NULL DEFAULT 'solo_gorka',
            status TEXT NOT NULL DEFAULT 'assimilated', exact_quote TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE manual_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_type TEXT NOT NULL DEFAULT 'criterion', version_number INTEGER NOT NULL,
            snapshot_json TEXT NOT NULL, change_summary TEXT NOT NULL DEFAULT '',
            contradictions_json TEXT NOT NULL DEFAULT '[]', source_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO sources (title, raw_content, content_hash, char_count)
        VALUES ('Fuente legacy', 'Texto de Gorka', 'hash1', 14);
        INSERT INTO knowledge_notes (source_id, note_type, title, abstract_rule)
        VALUES (1, 'principle', 'Calidad ante todo', 'Priorizar negocios predecibles');
        """
    )
    conn.commit()
    conn.close()

    # Inicializar repositorio debe migrar limpiamente desde v1 hasta v4
    repo = GorkiaRepository(db_path)
    assert repo.get_meta("schema_version") == "4"
    assert repo.get_source(1)["extraction_focus"] == "general"

    notes = repo.list_knowledge_notes()
    assert len(notes) == 1
    assert notes[0]["reasoning_chain"] == ""
    assert notes[0]["exceptions_or_nuances"] == ""

    # Actualizar nota con cadena causal y comprobar que FTS5 la encuentra
    repo.update_knowledge_note(
        notes[0]["id"],
        note_type="principle",
        title="Calidad ante todo",
        abstract_rule="Priorizar negocios predecibles",
        reasoning_chain="Márgenes estables -> menor riesgo de recorte -> tranquilidad nocturna",
        exceptions_or_nuances="Nunca aplica a mineras ultracíclicas",
    )
    bundle = retrieve_context(repo, "tranquilidad nocturna ultraciclicas")
    assert len(bundle.notes) == 1
    assert "tranquilidad nocturna" in bundle.notes[0].reasoning_chain


def test_causal_brain_synthesis_and_knowledge_gaps(tmp_path: Path) -> None:
    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    cfg = AppConfig(llm_provider="anthropic", anthropic_api_key="sk-ant-fake")

    ingest_text(
        repo,
        title="Directo @eldividendo3101 sobre FCF y utilities",
        raw_content="Gorka explica paso a paso por qué mira el flujo de caja libre antes que el BPA.",
        source_date="2025-06-01",
        speaker_mode="solo_gorka",
    )

    fake_extract = (
        {
            "notes": [
                {
                    "note_type": "heuristic",
                    "title": "FCF manda sobre BPA contable",
                    "abstract_rule": "Verificar siempre el payout sobre Free Cash Flow y no solo sobre beneficio contable.",
                    "reasoning_chain": "Beneficio contable puede inflarse -> comprobar caja real libre tras capex -> si FCF < dividendo, la empresa se endeuda para pagar -> descartar.",
                    "exceptions_or_nuances": "En REITs se usa AFFO en lugar de FCF clásico.",
                    "confidence_score": 0.95,
                    "asset_or_topic": "Dividendo / FCF",
                    "context_date": "2025-06-01",
                    "conditions_at_time": "",
                    "speaker_confidence": "solo_gorka",
                    "exact_quote": "Mira siempre el flujo de caja libre antes que el BPA.",
                }
            ]
        },
        LLMResponse(text="{}", provider="anthropic", model="claude-3-5-haiku-latest", usage={}),
    )

    fake_consolidate = (
        {
            "sections": {
                "non_negotiables": "- El dividendo se paga con caja real, nunca con deuda [Fuente #1 · 2025-06-01].",
                "red_flags": "- Dividendo no cubierto por Free Cash Flow [Fuente #1 · 2025-06-01].",
                "evaluation_criteria": "- Priorizar payout sobre FCF (excepción REITs: usar AFFO).",
                "methodology": "- Paso 1: Comprobar cobertura FCF -> Paso 2: Verificar deuda -> Paso 3: Valorar precio.",
                "real_examples": "- Sin casos concretos aún.",
            },
            "change_summary": "Añadida cadena causal de cobertura FCF y excepción REITs/AFFO.",
            "contradictions": [],
            "knowledge_gaps": [
                "Falta criterio explícito de Gorka sobre cuándo vender una posición ganadora.",
                "Poca evidencia sobre valoración de aseguradoras y bancos.",
            ],
        },
        LLMResponse(text="{}", provider="anthropic", model="claude-sonnet-4-20250514", usage={}),
    )

    assimilator = KnowledgeAssimilator(repo, cfg)
    with patch.object(assimilator.llm, "complete_json", side_effect=[fake_extract, fake_consolidate]):
        report = assimilator.run_assimilation(mode="incremental", auto_apply=True)

    assert report.applied is True
    gaps = repo.get_brain_gaps()
    assert len(gaps) == 2
    assert "vender" in gaps[0]

    # Comprobar síntesis global del Cerebro desde todas las notas asimiladas
    with patch.object(assimilator.llm, "complete_json", return_value=fake_consolidate):
        prop = assimilator.synthesize_brain_from_assimilated_notes()
    assert prop.mode == "rebuild"
    assert len(prop.knowledge_gaps) == 2


def test_style_extraction_two_step_eval_and_portable_tts_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GORKIA_BASE_DIR", str(tmp_path))
    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    cfg = AppConfig(
        llm_provider="openrouter",
        openrouter_api_key="or-fake",
        tts_provider="elevenlabs",
        tts_api_key="el-fake",
        tts_voice_id="voice-gorka-123",
        tts_use_spoken_summary=True,
    )

    # Si solo hay fuente multi_speaker, la extracción de estilo debe rechazarla para no contaminar
    ingest_text(
        repo,
        title="Charla con invitado",
        raw_content="Texto mixto con invitado.",
        speaker_mode="multi_speaker",
        other_speakers="Invitado",
    )
    assimilator = KnowledgeAssimilator(repo, cfg)
    with pytest.raises(LLMError):
        assimilator.extract_style_from_sources()

    # Añadir fuente Solo Gorka -> ahora sí extrae estilo limpio
    solo = ingest_text(
        repo,
        title="Monólogo Solo Gorka",
        raw_content="A mí lo que me interesa es dormir tranquilo por la noche con empresas que entienda.",
        speaker_mode="solo_gorka",
    )
    fake_style_json = (
        {
            "expression_patterns": "Tono cercano, sereno y directo basado en el sentido común.",
            "examples": [
                {
                    "title": "Tranquilidad nocturna",
                    "source_id": solo.source_id,
                    "excerpt": "A mí lo que me interesa es dormir tranquilo por la noche con empresas que entienda.",
                }
            ],
        },
        LLMResponse(text="{}", provider="openrouter", model="anthropic/claude-sonnet-4", usage={}),
    )
    with patch.object(assimilator.llm, "complete_json", return_value=fake_style_json):
        style_prop = assimilator.extract_style_from_sources()
    assert len(style_prop.examples) == 1
    repo.save_style_profile(style_prop.expression_patterns, style_prop.examples)

    # Sembrar manual y ejecutar Evaluación en MODO ESTILO (2 pasos reales)
    repo.save_criterion_manual(
        {"non_negotiables": "- Tranquilidad mental y FCF sólido.", "red_flags": "- Yield trap."},
        create_revision=True,
        change_summary="Base",
    )

    evaluator = OptionEvaluator(repo, cfg)
    step1_neutral = LLMResponse(
        text="## 1. Veredicto y Ranking\n| Posición | Opción | Estado | Puntuación | Motivo |\n|---|---|---|---|---|\n| 1 | JNJ | Apta | 9/10 | Calidad AAA |",
        provider="openrouter",
        model="anthropic/claude-sonnet-4",
        usage={},
    )
    step2_styled = LLMResponse(
        text="## 1. Veredicto y Ranking\n| Posición | Opción | Estado | Puntuación | Motivo |\n|---|---|---|---|---|\n| 1 | JNJ | Apta | 9/10 | Calidad AAA para dormir tranquilo |",
        provider="openrouter",
        model="anthropic/claude-sonnet-4",
        usage={},
    )
    with patch.object(evaluator.llm, "complete", side_effect=[step1_neutral, step2_styled]):
        ev = evaluator.evaluate(
            title="JNJ vs Especulativa",
            decision_context="Busco núcleo defensivo",
            options=[{"label": "Opción A", "name": "JNJ", "details": "Balance AAA"}],
            response_mode="styled",
            evaluation_date="2026-12-25",
        )

    assert ev.response_mode == "styled"
    assert "Calidad AAA" in ev.neutral_analysis_md
    assert "dormir tranquilo" in ev.final_output_md

    saved = repo.get_evaluation(ev.evaluation_id)
    assert saved is not None
    md_doc = build_evaluation_markdown(saved)
    assert "Auditoría: Análisis Neutro original (Paso 1 sin estilo)" in md_doc

    # Comprobar strip_markdown_for_tts y síntesis TTS con caché portable
    assert "Fuente" not in strip_markdown_for_tts("## Título **hola** [Fuente #1 · 2024]")

    spoken_resp = LLMResponse(
        text="En resumen, la mejor opción hoy es Johnson and Johnson por su balance sólido.",
        provider="openrouter",
        model="google/gemini-2.5-flash",
        usage={},
    )

    def _fake_synth_to_file(self, text: str, output_path: Path) -> TTSResult:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = b"ID3" + b"\x00" * 256
        output_path.write_bytes(payload)
        return TTSResult(audio_bytes=payload, provider="elevenlabs", voice_id="voice-gorka-123")

    with (
        patch.object(evaluator.llm, "complete", return_value=spoken_resp),
        patch("src.services.tts_client.TTSClient.synthesize_to_file", new=_fake_synth_to_file),
    ):
        audio1 = evaluator.synthesize_evaluation_audio(ev.evaluation_id)
    assert audio1.from_cache is False
    assert audio1.audio_rel_path == f"audio_cache/eval_{ev.evaluation_id}.mp3"
    assert audio1.audio_abs_path.exists()

    # Segunda llamada debe devolver caché portable sin llamar de nuevo a TTS ni LLM
    audio2 = evaluator.synthesize_evaluation_audio(ev.evaluation_id)
    assert audio2.from_cache is True
    assert audio2.audio_abs_path == audio1.audio_abs_path


def test_youtube_url_parsing_and_snippet_formatting() -> None:
    assert extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("https://www.youtube.com/live/dQw4w9WgXcQ?si=abc") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"

    with pytest.raises(YouTubeTranscriptError):
        extract_youtube_video_id("https://www.youtube.com/@eldividendo3101")

    formatted = format_transcript_snippets(
        ["[Música]", "Hola a todos", "Hola a todos", "hoy analizamos dividendos crecientes."]
    )
    assert "[Música]" not in formatted
    assert formatted.count("Hola a todos") == 1
    assert "dividendos crecientes" in formatted


def test_dual_api_keys_failover_on_429_and_dual_provider_routing() -> None:
    cfg = AppConfig(
        llm_provider="openrouter",
        openrouter_api_key="or-key-1",
        openrouter_api_key_backup="or-key-2",
        openrouter_model="anthropic/claude-sonnet-4",
        extraction_provider="gemini",
        gemini_api_key="gem-key-1",
        gemini_extraction_model="gemini-2.5-flash",
    )
    assert cfg.provider_api_keys("openrouter") == ["or-key-1", "or-key-2"]
    assert cfg.active_provider("reasoning") == "openrouter"
    assert cfg.active_provider("extraction") == "gemini"
    assert cfg.active_model("extraction") == "gemini-2.5-flash"

    client = LLMClient(cfg)
    seen_keys: list[str] = []

    def _fake_dispatch(*, api_key: str, **kwargs):
        seen_keys.append(api_key)
        if api_key == "or-key-1":
            raise LLMError("Rate limit 429 en clave 1", status_code=429)
        return LLMResponse(text="OK con clave 2", provider="openrouter", model="m", usage={})

    with patch.object(client, "_dispatch_once", side_effect=_fake_dispatch):
        resp = client.complete(system_prompt="s", user_prompt="u", role="reasoning")

    assert seen_keys == ["or-key-1", "or-key-2"]
    assert resp.key_slot == 2
    assert resp.text == "OK con clave 2"


def test_openrouter_free_retries_empty_response_cleanly() -> None:
    cfg = AppConfig(
        llm_provider="openrouter",
        openrouter_api_key="or-free-key",
        openrouter_model="openrouter/free",
    )
    client = LLMClient(cfg)
    calls = 0

    def _flaky_dispatch(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise LLMError(
                "openrouter devolvió una respuesta vacía (modelo: test:free, motivo: length).",
                retryable=True,
            )
        return LLMResponse(text='{"notes": []}', provider="openrouter", model="test:free", usage={})

    with (
        patch.object(client, "_dispatch_once", side_effect=_flaky_dispatch),
        patch("src.services.llm_client.time.sleep", return_value=None),
    ):
        parsed, resp = client.complete_json(system_prompt="s", user_prompt="u")

    assert calls == 2
    assert parsed == {"notes": []}
    assert resp.model == "test:free"


def test_portfolio_rotation_video_focus_and_custom_instructions(tmp_path: Path) -> None:
    from src.core.prompts import build_note_extraction_prompt

    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    cfg = AppConfig(llm_provider="gemini", gemini_api_key="gem-fake")

    # Sembrar Manual v1 previo para verificar que un vídeo puramente táctico de rotaciones NO lo ensucia
    v1 = repo.save_criterion_manual(
        {"non_negotiables": "- Regla base intacta."},
        create_revision=True,
        change_summary="Manual base v1",
    )
    assert v1 == 1

    res = ingest_text(
        repo,
        title="Rotaciones de cartera diciembre 2025",
        raw_content="Hoy os cuento que vendo Repsol y con ese capital amplío Novo Nordisk en mi cartera.",
        source_date="2025-12-20",
        speaker_mode="solo_gorka",
        extraction_focus="portfolio_moves",
        custom_instructions="Céntrate en anotar qué vende, qué compra y qué mantiene en cartera.",
    )
    src = repo.get_source(res.source_id)
    assert src is not None
    assert src["extraction_focus"] == "portfolio_moves"
    assert "qué vende" in src["custom_instructions"]

    prompt_txt = build_note_extraction_prompt(
        source=src, block_text=src["raw_content"], block_index=0, total_blocks=1
    )
    assert "MOVIMIENTOS Y ROTACIONES DE CARTERA" in prompt_txt
    assert "Céntrate en anotar qué vende" in prompt_txt

    fake_rotation_json = (
        {
            "notes": [],
            "portfolio_events": [
                {
                    "asset_name": "Repsol",
                    "action_type": "sell",
                    "event_date": "2025-12-20",
                    "conditions_or_price": "Ciclo bajo del crudo y menor visibilidad de crecimiento",
                    "rationale": "Rotación hacia mayor calidad y crecimiento compuesto manteniendo FCF.",
                    "paired_asset": "Sale Repsol -> Entra Novo Nordisk",
                    "speaker_confidence": "solo_gorka",
                    "exact_quote": "Vendo Repsol y con ese capital amplío Novo Nordisk.",
                },
                {
                    "asset_name": "Novo Nordisk",
                    "action_type": "add",
                    "event_date": "2025-12-20",
                    "conditions_or_price": "Corrección del 22% hasta valoración razonable",
                    "rationale": "Ampliación aprovechando caída temporal en negocio con moat farmacéutico.",
                    "paired_asset": "Financiada con venta de Repsol",
                    "speaker_confidence": "solo_gorka",
                    "exact_quote": "Con ese capital amplío Novo Nordisk en mi cartera.",
                },
            ],
        },
        LLMResponse(text="{}", provider="gemini", model="gemini-3.5-flash-lite", usage={}),
    )

    assimilator = KnowledgeAssimilator(repo, cfg)
    with patch.object(assimilator.llm, "complete_json", return_value=fake_rotation_json):
        report = assimilator.run_assimilation(mode="incremental", auto_apply=True)

    assert report.portfolio_events_assimilated == 2
    assert report.notes_assimilated == 0
    # El Manual general sigue en v1 intacto porque no hubo notas filosóficas nuevas
    assert len(repo.list_manual_revisions("criterion")) == 1
    assert repo.get_source(res.source_id)["assimilation_status"] == "assimilated"

    # Recuperación FTS5 para el Evaluador encuentra ambos movimientos
    bundle = retrieve_context(repo, "¿Qué opina hoy de Novo Nordisk o Repsol?")
    assert len(bundle.portfolio_events) == 2
    formatted = bundle.format_for_prompt()
    assert "HISTORIAL DE CARTERA Y MOVIMIENTOS REALES DE GORKA" in formatted
    assert "Novo Nordisk" in formatted
    assert "Repsol" in formatted


def test_open_consultation_without_options(tmp_path: Path) -> None:
    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    cfg = AppConfig(llm_provider="gemini", gemini_api_key="gem-fake")

    repo.save_criterion_manual(
        {"non_negotiables": "- Nunca superar el 10% en una sola posición individual."},
        create_revision=True,
        change_summary="Base v1",
    )

    evaluator = OptionEvaluator(repo, cfg)
    fake_resp = LLMResponse(
        text="## 1. Postura y conclusión directa de Gorka\nNo superar nunca el 10% en una sola acción.",
        provider="gemini",
        model="gemini-3.5-flash-lite",
        usage={},
    )
    with patch.object(evaluator.llm, "complete", return_value=fake_resp):
        ev = evaluator.evaluate(
            title="",
            decision_context="¿Qué opina Gorka sobre concentrar más del 15% de la cartera en una única empresa?",
            options=[],
            use_fts5=True,
        )

    assert ev.evaluation_id > 0
    assert "concentrar más del 15%" in ev.title
    saved = repo.get_evaluation(ev.evaluation_id)
    assert saved is not None
    assert saved["options"] == []
    md = build_evaluation_markdown(saved)
    assert "## Opciones evaluadas" not in md
    assert "Postura y conclusión directa" in md


def test_yahoo_finance_fundamentals_parsing_and_ratios() -> None:
    from src.services.finance_client import parse_quote_summary, split_ticker_queries

    assert split_ticker_queries("Enagás, Novo Nordisk; PEP\nEnagás") == [
        "Enagás",
        "Novo Nordisk",
        "PEP",
    ]

    sample_yahoo_payload = {
        "assetProfile": {"sector": "Consumer Defensive", "industry": "Beverages - Non-Alcoholic"},
        "price": {
            "symbol": "PEP",
            "longName": "PepsiCo, Inc.",
            "exchangeName": "NasdaqGS",
            "currency": "USD",
            "regularMarketPrice": {"raw": 150.0},
            "marketCap": {"raw": 200_000_000_000.0},
        },
        "summaryDetail": {
            "currency": "USD",
            "fiftyTwoWeekHigh": {"raw": 187.5},
            "fiftyTwoWeekLow": {"raw": 140.0},
            "trailingPE": {"raw": 21.4},
            "forwardPE": {"raw": 18.2},
            "dividendYield": {"raw": 0.036},
            "dividendRate": {"raw": 5.42},
            "payoutRatio": {"raw": 0.76},
        },
        "defaultKeyStatistics": {
            "enterpriseValue": {"raw": 236_000_000_000.0},
            "enterpriseToEbitda": {"raw": 14.75},
            "priceToBook": {"raw": 10.5},
        },
        "financialData": {
            "financialCurrency": "USD",
            "currentPrice": {"raw": 150.0},
            "totalCash": {"raw": 8_000_000_000.0},
            "totalDebt": {"raw": 44_000_000_000.0},
            "ebitda": {"raw": 16_000_000_000.0},
            "freeCashflow": {"raw": 8_500_000_000.0},
            "returnOnEquity": {"raw": 0.48},
            "returnOnAssets": {"raw": 0.095},
            "grossMargins": {"raw": 0.545},
            "operatingMargins": {"raw": 0.152},
            "revenueGrowth": {"raw": 0.025},
        },
        "incomeStatementHistory": {
            "incomeStatementHistory": [
                {
                    "endDate": {"fmt": "2025-12-31"},
                    "totalRevenue": {"raw": 92_000_000_000.0},
                    "ebit": {"raw": 14_000_000_000.0},
                    "incomeBeforeTax": {"raw": 12_500_000_000.0},
                    "incomeTaxExpense": {"raw": 2_500_000_000.0},
                }
            ]
        },
        "balanceSheetHistory": {
            "balanceSheetStatements": [
                {
                    "endDate": {"fmt": "2025-12-31"},
                    "totalStockholderEquity": {"raw": 20_000_000_000.0},
                }
            ]
        },
        "cashflowStatementHistory": {
            "cashflowStatements": [
                {
                    "endDate": {"fmt": "2025-12-31"},
                    "totalCashFromOperatingActivities": {"raw": 12_500_000_000.0},
                    "capitalExpenditures": {"raw": -4_500_000_000.0},
                    "dividendsPaid": {"raw": -7_200_000_000.0},
                }
            ]
        },
    }

    fund = parse_quote_summary("PEP", sample_yahoo_payload, query="PepsiCo")
    assert fund.symbol == "PEP"
    assert fund.name == "PepsiCo, Inc."
    assert fund.drawdown_52w_pct == pytest.approx(-20.0)
    assert fund.dividend_yield_pct == pytest.approx(3.6)
    # Deuda Neta = 44B - 8B = 36B; Deuda Neta / EBITDA = 36B / 16B = 2.25x
    assert fund.net_debt == pytest.approx(36_000_000_000.0)
    assert fund.net_debt_to_ebitda == pytest.approx(2.25)
    # FCF anual = 12.5B - 4.5B = 8.0B; Dividendos = 7.2B -> Payout sobre FCF = 90.0%
    assert fund.free_cash_flow_latest_fy == pytest.approx(8_000_000_000.0)
    assert fund.payout_fcf_pct == pytest.approx(90.0)
    # ROIC: tax_rate = 2.5/12.5 = 20%; NOPAT = 14B * 0.8 = 11.2B; InvestedCap = 20B + 44B - 8B = 56B -> 20.0%
    assert fund.roic_est_pct == pytest.approx(20.0)
    # FCF Yield = 8.5B / 200B = 4.25%
    assert fund.fcf_yield_pct == pytest.approx(4.25)

    card_txt = fund.to_card_summary()
    assert "Deuda Neta/EBITDA 2.25x" in card_txt
    assert "Payout FCF 90.0%" in card_txt

    prompt_md = fund.to_prompt_markdown()
    assert "ROIC estimado" in prompt_md
    assert "2025" in prompt_md


def test_evaluator_injects_yahoo_fundamentals_and_free_edge_tts_requires_no_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.config import load_config, save_config
    from src.services.finance_client import CompanyFundamentals, YahooFinanceClient
    from src.services.tts_client import TTSClient

    monkeypatch.setenv("GORKIA_BASE_DIR", str(tmp_path))

    # Verificar migración automática de config.json: elevenlabs vacío -> edge_tts gratuito listo
    cfg_path = tmp_path / "config.json"
    save_config(AppConfig(tts_provider="elevenlabs", tts_api_key="", tts_voice_id=""), cfg_path)
    loaded_cfg = load_config(cfg_path)
    assert loaded_cfg.tts_provider == "edge_tts"
    assert loaded_cfg.is_tts_ready() is True

    # Verificar que TTSClient con edge_tts funciona sin API key
    tts_client = TTSClient(loaded_cfg)
    with patch.object(
        tts_client,
        "_call_edge_tts",
        return_value=TTSResult(audio_bytes=b"ID3-free-mp3", provider="edge_tts", voice_id="es-ES-AlvaroNeural"),
    ) as mock_edge:
        tts_res = tts_client.synthesize("Prueba gratuita en español.")
    assert tts_res.provider == "edge_tts"
    assert tts_res.voice_id == "es-ES-AlvaroNeural"
    mock_edge.assert_called_once()

    # Verificar que OptionEvaluator inyecta fundamentales Yahoo Finance en el prompt y los guarda en SQLite v4
    repo = GorkiaRepository(tmp_path / "criterio_y_datos.db")
    repo.save_criterion_manual(
        {"non_negotiables": "- Deuda Neta / EBITDA controlada y dividendo cubierto por FCF."},
        create_revision=True,
        change_summary="Base",
    )
    eval_cfg = AppConfig(llm_provider="gemini", gemini_api_key="gem-fake", tts_provider="edge_tts")
    fake_finance = YahooFinanceClient()
    fake_enagas = CompanyFundamentals(
        query="Enagás",
        symbol="ENG.MC",
        name="Enagás, S.A.",
        exchange="MCE",
        currency="EUR",
        financial_currency="EUR",
        sector="Utilities",
        industry="Utilities - Regulated Gas",
        fetched_at="2026-12-26 12:00 UTC",
        current_price=13.20,
        trailing_pe=12.5,
        dividend_yield_pct=7.5,
        payout_fcf_pct=88.0,
        roic_est_pct=6.4,
        net_debt_to_ebitda=3.4,
    )

    evaluator = OptionEvaluator(repo, eval_cfg, finance_client=fake_finance)
    captured_prompts: list[str] = []

    def _capture_complete(*, system_prompt: str, user_prompt: str, **kwargs):
        captured_prompts.append(user_prompt)
        return LLMResponse(
            text="## 1. Veredicto y Ranking\nAnálisis con datos reales de Enagás.",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            usage={},
        )

    with (
        patch.object(fake_finance, "fetch_multiple", return_value=([fake_enagas], [])) as mock_fetch,
        patch.object(evaluator.llm, "complete", side_effect=_capture_complete),
    ):
        ev = evaluator.evaluate(
            title="",
            decision_context="¿Encaja hoy en cartera o mejor esperar?",
            options=[
                {"label": "Opción A", "name": "Enagás", "details": ""},
                {"label": "Opción B", "name": "Mantener liquidez", "details": "Cuenta al 3%"},
            ],
            auto_fetch_option_fundamentals=True,
        )

    # Debe haber pedido Enagás a Yahoo Finance y haber ignorado "Mantener liquidez"
    mock_fetch.assert_called_once_with(["Enagás"])
    assert len(captured_prompts) == 1
    assert "DATOS FUNDAMENTALES OBJETIVOS EN TIEMPO REAL (YAHOO FINANCE" in captured_prompts[0]
    assert "ENG.MC" in captured_prompts[0]
    assert "3.40x" in captured_prompts[0]

    saved = repo.get_evaluation(ev.evaluation_id)
    assert saved is not None
    assert len(saved["market_data"]) == 1
    assert saved["market_data"][0]["symbol"] == "ENG.MC"

    exported_md = build_evaluation_markdown(saved)
    assert "Datos fundamentales objetivos en tiempo real (Yahoo Finance)" in exported_md
    assert "Enagás, S.A." in exported_md


def test_session_lock_anticollision_and_drive_conflict_detector(tmp_path: Path) -> None:
    import json
    import time
    from src.core.session_lock import (
        LOCK_FILENAME,
        SessionLockManager,
        find_drive_conflict_databases,
    )

    mgr = SessionLockManager(tmp_path, stale_threshold_seconds=120.0)
    assert mgr.inspect().status == "free"

    info = mgr.acquire()
    assert (tmp_path / LOCK_FILENAME).exists()
    assert info.pid > 0

    # Simular que OTRO equipo (Windows del compañero) tiene abierto GorkIA ahora mismo
    foreign_payload = {
        "session_id": "foreign-win-session",
        "user_name": "Compañero",
        "machine_name": "PC-WINDOWS-CASA",
        "os_name": "Windows",
        "pid": 4242,
        "started_at": "2026-12-28 15:40:00",
        "heartbeat_at": "2026-12-28 15:44:00",
        "heartbeat_epoch": time.time() - 20.0,
    }
    (tmp_path / LOCK_FILENAME).write_text(json.dumps(foreign_payload), encoding="utf-8")

    mgr2 = SessionLockManager(tmp_path, stale_threshold_seconds=120.0)
    chk_active = mgr2.inspect()
    assert chk_active.status == "active_other_machine"
    assert chk_active.existing is not None
    assert chk_active.existing.os_name == "Windows"

    # Si pasaron más de 120s sin latido -> sesión colgada/suspendida ("stale_other_machine")
    foreign_payload["heartbeat_epoch"] = time.time() - 400.0
    (tmp_path / LOCK_FILENAME).write_text(json.dumps(foreign_payload), encoding="utf-8")
    assert mgr2.inspect().status == "stale_other_machine"

    # Si es el MISMO ordenador pero con un PID muerto (cierre forzoso previo) -> "free" sin molestar
    dead_local_payload = {
        "session_id": "dead-local",
        "user_name": mgr2.user_name,
        "machine_name": mgr2.machine_name,
        "os_name": mgr2.os_name,
        "pid": 999_999_991,
        "started_at": "2026-12-28 10:00:00",
        "heartbeat_at": "2026-12-28 10:00:00",
        "heartbeat_epoch": time.time() - 10.0,
    }
    (tmp_path / LOCK_FILENAME).write_text(json.dumps(dead_local_payload), encoding="utf-8")
    assert mgr2.inspect().status == "free"

    # Tomar turno y liberar borra el archivo limpiamente
    mgr2.acquire()
    mgr2.heartbeat()
    assert (tmp_path / LOCK_FILENAME).exists()
    mgr2.release()
    assert not (tmp_path / LOCK_FILENAME).exists()

    # Detector de copias en conflicto de Google Drive
    (tmp_path / "criterio_y_datos.db").write_bytes(b"main")
    (tmp_path / "criterio_y_datos (1).db").write_bytes(b"conflict")
    conflicts = find_drive_conflict_databases(tmp_path)
    assert [p.name for p in conflicts] == ["criterio_y_datos (1).db"]


def test_merge_external_database_from_local_hard_drive_copy(tmp_path: Path) -> None:
    main_repo = GorkiaRepository(tmp_path / "drive_criterio_y_datos.db")
    friend_repo = GorkiaRepository(tmp_path / "disco_local_amigo.db")

    # Fuente compartida que ya existía en ambos
    ingest_text(
        main_repo,
        title="Vídeo compartido 1",
        raw_content="El flujo de caja libre es la base de todo dividendo sano.",
        source_date="2026-12-01",
    )
    ingest_text(
        friend_repo,
        title="Vídeo compartido 1",
        raw_content="El flujo de caja libre es la base de todo dividendo sano.",
        source_date="2026-12-01",
    )

    # Fuente NUEVA añadida y asimilada por el compañero en su disco duro local de Windows
    s_new = ingest_text(
        friend_repo,
        title="Vídeo nuevo añadido en Windows",
        raw_content="Hoy analizamos Iberdrola y por qué roté Enagás hacia Viscofan.",
        source_date="2026-12-28",
        extraction_focus="portfolio_moves",
    )
    friend_repo.add_knowledge_notes(
        s_new.source_id,
        [
            {
                "note_type": "heuristic",
                "title": "Vigilar deuda en reguladas",
                "abstract_rule": "Si el regulador recorta retribución y la deuda es alta, el dividendo sufre.",
                "reasoning_chain": "Deuda alta + recorte regulatorio -> FCF insuficiente -> recorte dividendo.",
            }
        ],
    )
    friend_repo.add_portfolio_events(
        s_new.source_id,
        [
            {
                "asset_name": "Viscofan",
                "action_type": "buy",
                "event_date": "2026-12-28",
                "rationale": "Negocio líder en envolturas con balance muy limpio.",
            }
        ],
    )
    friend_repo.mark_sources_assimilated([s_new.source_id])

    stats = main_repo.merge_external_database(friend_repo.db_path)
    assert stats["sources_imported"] == 1
    assert stats["sources_skipped"] == 1
    assert stats["notes_imported"] == 1
    assert stats["portfolio_imported"] == 1

    # Verificar que FTS5 encuentra la nueva fuente, nota y cartera tras la fusión
    bundle = retrieve_context(main_repo, "Viscofan envolturas reguladas")
    assert len(bundle.portfolio_events) == 1
    assert bundle.portfolio_events[0].asset_name == "Viscofan"
    assert len(bundle.notes) == 1


def test_launcher_subfolder_path_resolution(tmp_path: Path) -> None:
    from src.paths import resolve_frozen_base_dir

    project_root = tmp_path / "GORKIA"
    launch_dir = project_root / "PARA LANZAR GORKIA"
    launch_dir.mkdir(parents=True)

    # 1. Windows .exe dentro de "PARA LANZAR GORKIA" debe apuntar a la carpeta raíz GORKIA
    win_exe = launch_dir / "GorkIA.exe"
    win_exe.write_bytes(b"MZ")
    assert resolve_frozen_base_dir(win_exe) == project_root.resolve()

    # 2. macOS .app dentro de "PARA LANZAR GORKIA" también debe apuntar a la raíz GORKIA
    mac_bin = launch_dir / "GorkIA.app" / "Contents" / "MacOS" / "GorkIA"
    mac_bin.parent.mkdir(parents=True)
    mac_bin.write_bytes(b"MachO")
    assert resolve_frozen_base_dir(mac_bin) == project_root.resolve()

    # 3. Si alguien copia SOLO "PARA LANZAR GORKIA" con su propio criterio_y_datos.db dentro, se queda ahí
    (launch_dir / "criterio_y_datos.db").write_bytes(b"sqlite")
    assert resolve_frozen_base_dir(win_exe) == launch_dir.resolve()


def test_android_bolsillo_pure_bundle_and_flet_entry_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    import shutil
    import sys
    import types
    from scripts.prepare_android_bundle import ANDROID_ENGINE_DEST, prepare_android_bundle

    try:
        dest = prepare_android_bundle()
        assert dest.exists()
        assert (dest / "database" / "schema_embedded.py").exists()
        # No debe incluir la capa PySide6 ni youtube_client
        assert not (dest / "ui").exists()
        assert not (dest / "services" / "youtube_client.py").exists()
        assert not (dest / "core" / "ingestion.py").exists()

        # Verificar que ningún archivo del motor Android importa PySide6, pypdf o youtube_transcript_api
        for py_file in dest.rglob("*.py"):
            code = py_file.read_text(encoding="utf-8")
            assert "PySide6" not in code
            assert "pypdf" not in code
            assert "youtube_transcript_api" not in code

        # En los runners de escritorio (Windows/macOS PyInstaller) 'flet' no se instala a propósito
        # para no engordar GorkIA.exe; inyectamos un stub ligero si flet no está instalado.
        if importlib.util.find_spec("flet") is None:
            fake_flet = types.ModuleType("flet")
            fake_flet.Page = object  # type: ignore[attr-defined]
            fake_flet.run = lambda *_a, **_kw: None  # type: ignore[attr-defined]
            monkeypatch.setitem(sys.modules, "flet", fake_flet)

        # Cargar android_bolsillo/src/main.py en un directorio aislado y probar sus utilidades
        monkeypatch.setenv("GORKIA_BASE_DIR", str(tmp_path / "mobile_sandbox"))
        mobile_main_path = Path("android_bolsillo/src/main.py").resolve()
        spec = importlib.util.spec_from_file_location("gorkia_mobile_main", mobile_main_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # Crear una DB válida y probar el validador móvil de criterio_y_datos.db
        sample_db = tmp_path / "sample_drive.db"
        sample_repo = GorkiaRepository(sample_db)
        ingest_text(
            sample_repo,
            title="Fuente para Android",
            raw_content="Gorka analiza empresas defensivas con FCF creciente.",
            source_date="2026-12-30",
        )
        n_src, n_notes = mod.validate_sqlite_gorkia_db(sample_db)
        assert n_src == 1
        assert n_notes == 0
    finally:
        if ANDROID_ENGINE_DEST.exists():
            shutil.rmtree(ANDROID_ENGINE_DEST)





