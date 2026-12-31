-- Esquema SQLite + FTS5 para GorkIA (Pensamiento Virtual de Gorka) — v4
-- Diseñado para máxima portabilidad (exFAT Windows/macOS), extracción causal profunda,
-- instrucciones por vídeo, historial de cartera/rotaciones y trazabilidad "caja de cristal".

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 1. Fuentes de conocimiento (transcripciones, PDFs, apuntes, contexto libre)
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'transcript', -- txt | md | pdf | srt | vtt | transcript | note
    origin_tag TEXT NOT NULL DEFAULT 'YouTube @eldividendo3101',
    source_url TEXT NOT NULL DEFAULT '',
    source_date TEXT NOT NULL DEFAULT '',           -- YYYY-MM-DD o referencia temporal
    file_name TEXT NOT NULL DEFAULT '',
    speaker_mode TEXT NOT NULL DEFAULT 'solo_gorka', -- solo_gorka | multi_speaker
    other_speakers TEXT NOT NULL DEFAULT '',         -- Ej.: "Loco del Dividendo"
    authority_level INTEGER NOT NULL DEFAULT 1,      -- 1 = Normal, 2 = Fuente clave / troncal
    extraction_focus TEXT NOT NULL DEFAULT 'general',-- general | portfolio_moves | asset_deep_dive | qa_stream
    custom_instructions TEXT NOT NULL DEFAULT '',    -- Instrucciones específicas del usuario para este vídeo
    assimilation_status TEXT NOT NULL DEFAULT 'pending', -- pending | assimilated
    assimilated_at TEXT,
    style_status TEXT NOT NULL DEFAULT 'pending',    -- pending | extracted
    style_extracted_at TEXT,
    raw_content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    char_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sources_hash ON sources(content_hash);
CREATE INDEX IF NOT EXISTS idx_sources_assimilation ON sources(assimilation_status);
CREATE INDEX IF NOT EXISTS idx_sources_date ON sources(source_date);

-- 2. Fragmentos (chunks) para recuperación FTS5 y citas exactas
CREATE TABLE IF NOT EXISTS source_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    char_start INTEGER NOT NULL DEFAULT 0,
    char_end INTEGER NOT NULL DEFAULT 0,
    UNIQUE(source_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_source_chunks_source ON source_chunks(source_id);

CREATE VIRTUAL TABLE IF NOT EXISTS source_chunks_fts USING fts5(
    content,
    content='source_chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS trg_source_chunks_ai AFTER INSERT ON source_chunks BEGIN
    INSERT INTO source_chunks_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER IF NOT EXISTS trg_source_chunks_ad AFTER DELETE ON source_chunks BEGIN
    INSERT INTO source_chunks_fts(source_chunks_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
END;

CREATE TRIGGER IF NOT EXISTS trg_source_chunks_au AFTER UPDATE ON source_chunks BEGIN
    INSERT INTO source_chunks_fts(source_chunks_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
    INSERT INTO source_chunks_fts(rowid, content) VALUES (new.id, new.content);
END;

-- 3. Notas de Conocimiento Atómicas (Cerebro Pensante)
CREATE TABLE IF NOT EXISTS knowledge_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    note_type TEXT NOT NULL,           -- principle | red_flag | heuristic | methodology | asset_case | style_cue
    title TEXT NOT NULL,
    abstract_rule TEXT NOT NULL,       -- Regla/razonamiento extrapolable a activos nuevos
    reasoning_chain TEXT NOT NULL DEFAULT '',      -- Cadena causal: Señal -> Comprobación -> Lógica -> Conclusión
    exceptions_or_nuances TEXT NOT NULL DEFAULT '',-- Cuándo hace excepción, umbrales o matices clave
    confidence_score REAL NOT NULL DEFAULT 0.85,
    asset_or_topic TEXT NOT NULL DEFAULT '',
    context_date TEXT NOT NULL DEFAULT '',
    conditions_at_time TEXT NOT NULL DEFAULT '',
    speaker_confidence TEXT NOT NULL DEFAULT 'solo_gorka', -- solo_gorka | gorka_confirmado | dudoso
    status TEXT NOT NULL DEFAULT 'assimilated',    -- assimilated | quarantine | rejected
    exact_quote TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_notes_source ON knowledge_notes(source_id);
CREATE INDEX IF NOT EXISTS idx_notes_status ON knowledge_notes(status);
CREATE INDEX IF NOT EXISTS idx_notes_type ON knowledge_notes(note_type);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_notes_fts USING fts5(
    title,
    abstract_rule,
    reasoning_chain,
    exceptions_or_nuances,
    asset_or_topic,
    conditions_at_time,
    exact_quote,
    content='knowledge_notes',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS trg_knowledge_notes_ai AFTER INSERT ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts(
        rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
        asset_or_topic, conditions_at_time, exact_quote
    )
    VALUES (
        new.id, new.title, new.abstract_rule, new.reasoning_chain, new.exceptions_or_nuances,
        new.asset_or_topic, new.conditions_at_time, new.exact_quote
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_knowledge_notes_ad AFTER DELETE ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts(
        knowledge_notes_fts, rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
        asset_or_topic, conditions_at_time, exact_quote
    )
    VALUES (
        'delete', old.id, old.title, old.abstract_rule, old.reasoning_chain, old.exceptions_or_nuances,
        old.asset_or_topic, old.conditions_at_time, old.exact_quote
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_knowledge_notes_au AFTER UPDATE ON knowledge_notes BEGIN
    INSERT INTO knowledge_notes_fts(
        knowledge_notes_fts, rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
        asset_or_topic, conditions_at_time, exact_quote
    )
    VALUES (
        'delete', old.id, old.title, old.abstract_rule, old.reasoning_chain, old.exceptions_or_nuances,
        old.asset_or_topic, old.conditions_at_time, old.exact_quote
    );
    INSERT INTO knowledge_notes_fts(
        rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
        asset_or_topic, conditions_at_time, exact_quote
    )
    VALUES (
        new.id, new.title, new.abstract_rule, new.reasoning_chain, new.exceptions_or_nuances,
        new.asset_or_topic, new.conditions_at_time, new.exact_quote
    );
END;

-- 3B. Historial de Cartera y Movimientos Reales de Gorka (Compras, Ventas, Rotaciones, Posiciones)
CREATE TABLE IF NOT EXISTS portfolio_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    asset_name TEXT NOT NULL,                      -- Empresa / Ticker / ETF
    action_type TEXT NOT NULL DEFAULT 'hold',      -- buy | add | hold | trim | sell | rotate | watchlist
    event_date TEXT NOT NULL DEFAULT '',           -- Fecha del movimiento o del vídeo
    conditions_or_price TEXT NOT NULL DEFAULT '',  -- Precio, valoración, peso % o situación entonces
    rationale TEXT NOT NULL DEFAULT '',            -- Motivo exacto explicado por Gorka
    paired_asset TEXT NOT NULL DEFAULT '',         -- Activo contraparte si es rotación (ej. "Sale X -> Entra Y")
    speaker_confidence TEXT NOT NULL DEFAULT 'solo_gorka', -- solo_gorka | gorka_confirmado | dudoso
    status TEXT NOT NULL DEFAULT 'assimilated',    -- assimilated | quarantine | rejected
    exact_quote TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_portfolio_source ON portfolio_events(source_id);
CREATE INDEX IF NOT EXISTS idx_portfolio_asset ON portfolio_events(asset_name);
CREATE INDEX IF NOT EXISTS idx_portfolio_action ON portfolio_events(action_type);
CREATE INDEX IF NOT EXISTS idx_portfolio_status ON portfolio_events(status);

CREATE VIRTUAL TABLE IF NOT EXISTS portfolio_events_fts USING fts5(
    asset_name,
    paired_asset,
    rationale,
    conditions_or_price,
    exact_quote,
    content='portfolio_events',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS trg_portfolio_events_ai AFTER INSERT ON portfolio_events BEGIN
    INSERT INTO portfolio_events_fts(
        rowid, asset_name, paired_asset, rationale, conditions_or_price, exact_quote
    )
    VALUES (
        new.id, new.asset_name, new.paired_asset, new.rationale, new.conditions_or_price, new.exact_quote
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_portfolio_events_ad AFTER DELETE ON portfolio_events BEGIN
    INSERT INTO portfolio_events_fts(
        portfolio_events_fts, rowid, asset_name, paired_asset, rationale, conditions_or_price, exact_quote
    )
    VALUES (
        'delete', old.id, old.asset_name, old.paired_asset, old.rationale, old.conditions_or_price, old.exact_quote
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_portfolio_events_au AFTER UPDATE ON portfolio_events BEGIN
    INSERT INTO portfolio_events_fts(
        portfolio_events_fts, rowid, asset_name, paired_asset, rationale, conditions_or_price, exact_quote
    )
    VALUES (
        'delete', old.id, old.asset_name, old.paired_asset, old.rationale, old.conditions_or_price, old.exact_quote
    );
    INSERT INTO portfolio_events_fts(
        rowid, asset_name, paired_asset, rationale, conditions_or_price, exact_quote
    )
    VALUES (
        new.id, new.asset_name, new.paired_asset, new.rationale, new.conditions_or_price, new.exact_quote
    );
END;

-- 4. Bloque A: Manual de Criterio de Gorka (5 secciones editables y transparentes)
CREATE TABLE IF NOT EXISTS criterion_manual (
    section_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 5. Historial de versiones del Manual y Diagnóstico del Cerebro
CREATE TABLE IF NOT EXISTS manual_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL DEFAULT 'criterion',
    version_number INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    change_summary TEXT NOT NULL DEFAULT '',
    contradictions_json TEXT NOT NULL DEFAULT '[]',
    knowledge_gaps_json TEXT NOT NULL DEFAULT '[]',
    source_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_revisions_target ON manual_revisions(target_type, version_number DESC);

-- 6. Bloque B: Ficha de Estilo (opcional)
CREATE TABLE IF NOT EXISTS style_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    expression_patterns TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS style_examples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
    excerpt TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 7. Historial de Evaluaciones de Opciones
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    decision_context TEXT NOT NULL,
    evaluation_date TEXT NOT NULL DEFAULT '',
    options_json TEXT NOT NULL,
    response_mode TEXT NOT NULL DEFAULT 'neutral',
    used_fts5 INTEGER NOT NULL DEFAULT 1,
    retrieved_chunks_json TEXT NOT NULL DEFAULT '[]',
    retrieved_notes_json TEXT NOT NULL DEFAULT '[]',
    market_data_json TEXT NOT NULL DEFAULT '[]',
    manual_snapshot_json TEXT NOT NULL DEFAULT '{}',
    neutral_analysis_md TEXT NOT NULL,
    styled_analysis_md TEXT,
    final_output_md TEXT NOT NULL,
    tts_script TEXT,
    audio_rel_path TEXT,
    llm_provider TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_evaluations_created ON evaluations(created_at DESC);
