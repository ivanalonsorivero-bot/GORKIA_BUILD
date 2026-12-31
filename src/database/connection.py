"""Conexión SQLite segura para almacenamiento portable (exFAT en Windows/macOS) + migraciones."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src import PRIMARY_CHANNEL_URL, SUBJECT_NAME
from src.paths import get_db_path, get_resource_path

SCHEMA_VERSION = "4"

DEFAULT_MANUAL_SECTIONS: list[tuple[str, str, str, int]] = [
    (
        "non_negotiables",
        "1. Principios innegociables",
        "Reglas fundamentales de la filosofía de Gorka que nunca se rompen y el PORQUÉ racional detrás de cada una.",
        1,
    ),
    (
        "red_flags",
        "2. Red flags / Motivos automáticos de descarte",
        "Señales de alarma que eliminan automáticamente una opción/empresa, explicando qué mecanismo de riesgo activan.",
        2,
    ),
    (
        "evaluation_criteria",
        "3. Criterios de evaluación, prioridades y excepciones",
        "Métricas, moat, balance, flujo de caja libre, historial de dividendo, jerarquía de prioridades y cuándo acepta excepciones.",
        3,
    ),
    (
        "methodology",
        "4. Metodología y cadena causal paso a paso",
        "Cómo piensa Gorka desde que ve una acción hasta que decide: orden de filtros, resolución de dilemas y asignación de capital.",
        4,
    ),
    (
        "real_examples",
        "5. Precedentes reales (fecha, condiciones y lógica)",
        "Casos concretos comentados por Gorka indicando fecha, condiciones de mercado entonces, su razonamiento y la lección transferible.",
        5,
    ),
]


def open_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Abre una conexión SQLite configurada de forma segura para pendrives exFAT."""
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row

    # Configuración segura para exFAT entre Windows y macOS
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.execute("PRAGMA synchronous = FULL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 8000;")
    return conn


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(r["name"]) for r in rows}


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Migra bases existentes de v1 a v2 añadiendo columnas de cadena causal y diagnóstico."""
    note_cols = _table_columns(conn, "knowledge_notes")
    rebuild_fts = False

    if "reasoning_chain" not in note_cols:
        conn.execute("ALTER TABLE knowledge_notes ADD COLUMN reasoning_chain TEXT NOT NULL DEFAULT ''")
        rebuild_fts = True
    if "exceptions_or_nuances" not in note_cols:
        conn.execute("ALTER TABLE knowledge_notes ADD COLUMN exceptions_or_nuances TEXT NOT NULL DEFAULT ''")
        rebuild_fts = True
    if "confidence_score" not in note_cols:
        conn.execute("ALTER TABLE knowledge_notes ADD COLUMN confidence_score REAL NOT NULL DEFAULT 0.85")

    rev_cols = _table_columns(conn, "manual_revisions")
    if "knowledge_gaps_json" not in rev_cols:
        conn.execute("ALTER TABLE manual_revisions ADD COLUMN knowledge_gaps_json TEXT NOT NULL DEFAULT '[]'")

    if rebuild_fts:
        # Reconstruir tabla virtual FTS5 de notas y sus triggers para incluir reasoning_chain y exceptions_or_nuances
        conn.executescript(
            """
            DROP TRIGGER IF EXISTS trg_knowledge_notes_ai;
            DROP TRIGGER IF EXISTS trg_knowledge_notes_ad;
            DROP TRIGGER IF EXISTS trg_knowledge_notes_au;
            DROP TABLE IF EXISTS knowledge_notes_fts;

            CREATE VIRTUAL TABLE knowledge_notes_fts USING fts5(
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

            CREATE TRIGGER trg_knowledge_notes_ai AFTER INSERT ON knowledge_notes BEGIN
                INSERT INTO knowledge_notes_fts(
                    rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
                    asset_or_topic, conditions_at_time, exact_quote
                )
                VALUES (
                    new.id, new.title, new.abstract_rule, new.reasoning_chain, new.exceptions_or_nuances,
                    new.asset_or_topic, new.conditions_at_time, new.exact_quote
                );
            END;

            CREATE TRIGGER trg_knowledge_notes_ad AFTER DELETE ON knowledge_notes BEGIN
                INSERT INTO knowledge_notes_fts(
                    knowledge_notes_fts, rowid, title, abstract_rule, reasoning_chain, exceptions_or_nuances,
                    asset_or_topic, conditions_at_time, exact_quote
                )
                VALUES (
                    'delete', old.id, old.title, old.abstract_rule, old.reasoning_chain, old.exceptions_or_nuances,
                    old.asset_or_topic, old.conditions_at_time, old.exact_quote
                );
            END;

            CREATE TRIGGER trg_knowledge_notes_au AFTER UPDATE ON knowledge_notes BEGIN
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

            INSERT INTO knowledge_notes_fts(knowledge_notes_fts) VALUES('rebuild');
            """
        )


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """Migra bases existentes a v3 añadiendo enfoque e instrucciones por fuente."""
    src_cols = _table_columns(conn, "sources")
    if "extraction_focus" not in src_cols:
        conn.execute(
            "ALTER TABLE sources ADD COLUMN extraction_focus TEXT NOT NULL DEFAULT 'general'"
        )
    if "custom_instructions" not in src_cols:
        conn.execute(
            "ALTER TABLE sources ADD COLUMN custom_instructions TEXT NOT NULL DEFAULT ''"
        )


def _migrate_v3_to_v4(conn: sqlite3.Connection) -> None:
    """Migra bases existentes a v4 añadiendo instantánea de fundamentales Yahoo Finance en evaluaciones."""
    eval_cols = _table_columns(conn, "evaluations")
    if "market_data_json" not in eval_cols:
        conn.execute(
            "ALTER TABLE evaluations ADD COLUMN market_data_json TEXT NOT NULL DEFAULT '[]'"
        )


def _load_schema_sql() -> str:
    """Carga schema.sql desde disco o desde el respaldo embebido (para paquetes APK Android)."""
    adjacent = Path(__file__).resolve().parent / "schema.sql"
    if adjacent.exists():
        return adjacent.read_text(encoding="utf-8")
    schema_path = get_resource_path(Path("src") / "database" / "schema.sql")
    if schema_path.exists():
        return schema_path.read_text(encoding="utf-8")
    from src.database.schema_embedded import SCHEMA_SQL

    return SCHEMA_SQL


def init_database(db_path: Path | None = None) -> Path:
    """Inicializa el esquema SQLite + FTS5, aplica migraciones y siembra metadatos iniciales."""
    path = db_path or get_db_path()
    schema_sql = _load_schema_sql()

    conn = open_connection(path)
    try:
        conn.executescript(schema_sql)
        _migrate_v1_to_v2(conn)
        _migrate_v2_to_v3(conn)
        _migrate_v3_to_v4(conn)
        with conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO app_meta (key, value)
                VALUES (?, ?)
                """,
                [
                    ("schema_version", SCHEMA_VERSION),
                    ("subject_name", SUBJECT_NAME),
                    ("primary_channel_url", PRIMARY_CHANNEL_URL),
                    ("brain_gaps_json", "[]"),
                ],
            )
            conn.execute(
                "UPDATE app_meta SET value = ?, updated_at = datetime('now') WHERE key = 'schema_version'",
                (SCHEMA_VERSION,),
            )
            conn.executemany(
                """
                INSERT OR IGNORE INTO criterion_manual
                    (section_key, title, description, content, sort_order)
                VALUES (?, ?, ?, '', ?)
                """,
                DEFAULT_MANUAL_SECTIONS,
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO style_profile (id, expression_patterns)
                VALUES (1, '')
                """
            )
    finally:
        conn.close()
    return path
