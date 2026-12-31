"""Repositorio de acceso a datos para GorkIA (SQLite + FTS5 + Cerebro Pensante)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.database.connection import init_database, open_connection
from src.paths import get_db_path


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class ChunkHit:
    chunk_id: int
    source_id: int
    source_title: str
    origin_tag: str
    source_date: str
    source_url: str
    speaker_mode: str
    authority_level: int
    chunk_index: int
    content: str
    rank: float


@dataclass
class NoteHit:
    note_id: int
    source_id: int
    source_title: str
    origin_tag: str
    source_date: str
    note_type: str
    title: str
    abstract_rule: str
    reasoning_chain: str
    exceptions_or_nuances: str
    confidence_score: float
    asset_or_topic: str
    context_date: str
    conditions_at_time: str
    speaker_confidence: str
    status: str
    exact_quote: str
    rank: float


@dataclass
class PortfolioEventHit:
    event_id: int
    source_id: int
    source_title: str
    origin_tag: str
    source_date: str
    asset_name: str
    action_type: str
    event_date: str
    conditions_or_price: str
    rationale: str
    paired_asset: str
    speaker_confidence: str
    status: str
    exact_quote: str
    rank: float


class GorkiaRepository:
    """Encapsula todas las operaciones sobre criterio_y_datos.db."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        init_database(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        return open_connection(self.db_path)

    # ------------------------------------------------------------------
    # Metadatos y Diagnóstico del Cerebro Pensante
    # ------------------------------------------------------------------
    def get_meta(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    def get_brain_gaps(self) -> list[str]:
        raw = self.get_meta("brain_gaps_json", "[]")
        try:
            data = json.loads(raw)
            return [str(x) for x in data if str(x).strip()] if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def set_brain_gaps(self, gaps: list[str]) -> None:
        self.set_meta("brain_gaps_json", json.dumps(gaps, ensure_ascii=False))

    def get_dashboard_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            sources_total = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
            sources_pending = conn.execute(
                "SELECT COUNT(*) FROM sources WHERE assimilation_status = 'pending'"
            ).fetchone()[0]
            chunks_total = conn.execute("SELECT COUNT(*) FROM source_chunks").fetchone()[0]
            notes_assimilated = conn.execute(
                "SELECT COUNT(*) FROM knowledge_notes WHERE status = 'assimilated'"
            ).fetchone()[0]
            notes_quarantine = conn.execute(
                "SELECT COUNT(*) FROM knowledge_notes WHERE status = 'quarantine'"
            ).fetchone()[0]
            notes_with_chain = conn.execute(
                "SELECT COUNT(*) FROM knowledge_notes WHERE status = 'assimilated' AND length(trim(reasoning_chain)) > 10"
            ).fetchone()[0]
            revisions_total = conn.execute(
                "SELECT COUNT(*) FROM manual_revisions WHERE target_type = 'criterion'"
            ).fetchone()[0]
            evaluations_total = conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
            portfolio_events_total = conn.execute(
                "SELECT COUNT(*) FROM portfolio_events WHERE status = 'assimilated'"
            ).fetchone()[0]
            portfolio_quarantine = conn.execute(
                "SELECT COUNT(*) FROM portfolio_events WHERE status = 'quarantine'"
            ).fetchone()[0]

            type_rows = conn.execute(
                """
                SELECT note_type, COUNT(*) AS cnt
                FROM knowledge_notes
                WHERE status = 'assimilated'
                GROUP BY note_type
                """
            ).fetchall()
            notes_by_type = {str(r["note_type"]): int(r["cnt"]) for r in type_rows}

        return {
            "sources_total": sources_total,
            "sources_pending": sources_pending,
            "chunks_total": chunks_total,
            "notes_assimilated": notes_assimilated,
            "notes_quarantine": notes_quarantine,
            "notes_with_chain": notes_with_chain,
            "notes_by_type": notes_by_type,
            "portfolio_events_total": portfolio_events_total,
            "portfolio_quarantine": portfolio_quarantine,
            "revisions_total": revisions_total,
            "evaluations_total": evaluations_total,
        }

    # ------------------------------------------------------------------
    # Fuentes y Chunks
    # ------------------------------------------------------------------
    def find_source_by_hash(self, content_hash: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, created_at FROM sources WHERE content_hash = ? LIMIT 1",
                (content_hash,),
            ).fetchone()
            return dict(row) if row else None

    def add_source_with_chunks(
        self,
        *,
        title: str,
        source_type: str,
        origin_tag: str,
        source_url: str,
        source_date: str,
        file_name: str,
        speaker_mode: str,
        other_speakers: str,
        authority_level: int,
        raw_content: str,
        content_hash: str,
        chunks: list[tuple[int, str, int, int]],
        extraction_focus: str = "general",
        custom_instructions: str = "",
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sources (
                    title, source_type, origin_tag, source_url, source_date,
                    file_name, speaker_mode, other_speakers, authority_level,
                    extraction_focus, custom_instructions,
                    assimilation_status, style_status, raw_content, content_hash,
                    char_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending', ?, ?, ?, ?)
                """,
                (
                    title.strip(),
                    source_type,
                    origin_tag.strip(),
                    source_url.strip(),
                    source_date.strip(),
                    file_name.strip(),
                    speaker_mode,
                    other_speakers.strip(),
                    int(authority_level),
                    extraction_focus.strip() or "general",
                    custom_instructions.strip(),
                    raw_content,
                    content_hash,
                    len(raw_content),
                    now,
                ),
            )
            source_id = int(cur.lastrowid)
            conn.executemany(
                """
                INSERT INTO source_chunks (source_id, chunk_index, content, char_start, char_end)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (source_id, idx, text, start, end)
                    for idx, text, start, end in chunks
                ],
            )
            return source_id

    def list_sources(
        self,
        *,
        search_text: str = "",
        status_filter: str = "all",
    ) -> list[dict[str, Any]]:
        query = """
            SELECT
                s.id, s.title, s.source_type, s.origin_tag, s.source_url,
                s.source_date, s.file_name, s.speaker_mode, s.other_speakers,
                s.authority_level, s.extraction_focus, s.custom_instructions,
                s.assimilation_status, s.assimilated_at,
                s.style_status, s.char_count, s.created_at,
                (SELECT COUNT(*) FROM source_chunks sc WHERE sc.source_id = s.id) AS chunk_count,
                (SELECT COUNT(*) FROM knowledge_notes kn WHERE kn.source_id = s.id AND kn.status = 'assimilated') AS note_count,
                (SELECT COUNT(*) FROM knowledge_notes kn WHERE kn.source_id = s.id AND kn.status = 'quarantine') AS quarantine_count,
                (SELECT COUNT(*) FROM portfolio_events pe WHERE pe.source_id = s.id AND pe.status = 'assimilated') AS portfolio_count
            FROM sources s
            WHERE 1 = 1
        """
        params: list[Any] = []
        if status_filter in ("pending", "assimilated"):
            query += " AND s.assimilation_status = ?"
            params.append(status_filter)

        if search_text.strip():
            like = f"%{search_text.strip()}%"
            query += """
                AND (
                    s.title LIKE ? OR s.origin_tag LIKE ? OR s.source_date LIKE ?
                    OR s.raw_content LIKE ?
                )
            """
            params.extend([like, like, like, like])

        query += " ORDER BY s.created_at DESC, s.id DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def get_source(self, source_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            return dict(row) if row else None

    def get_sources_by_ids(self, source_ids: list[int]) -> list[dict[str, Any]]:
        if not source_ids:
            return []
        placeholders = ",".join("?" for _ in source_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM sources WHERE id IN ({placeholders}) ORDER BY source_date ASC, id ASC",
                source_ids,
            ).fetchall()
            return [dict(r) for r in rows]

    def get_pending_sources(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM sources
                WHERE assimilation_status = 'pending'
                ORDER BY source_date ASC, id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_solo_gorka_sources(self, limit: int = 8) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM sources
                WHERE speaker_mode = 'solo_gorka'
                ORDER BY authority_level DESC, source_date DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_source_metadata(
        self,
        source_id: int,
        *,
        title: str,
        origin_tag: str,
        source_url: str,
        source_date: str,
        speaker_mode: str,
        other_speakers: str,
        authority_level: int,
        extraction_focus: str = "general",
        custom_instructions: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sources
                SET title = ?, origin_tag = ?, source_url = ?, source_date = ?,
                    speaker_mode = ?, other_speakers = ?, authority_level = ?,
                    extraction_focus = ?, custom_instructions = ?
                WHERE id = ?
                """,
                (
                    title.strip(),
                    origin_tag.strip(),
                    source_url.strip(),
                    source_date.strip(),
                    speaker_mode,
                    other_speakers.strip(),
                    int(authority_level),
                    extraction_focus.strip() or "general",
                    custom_instructions.strip(),
                    source_id,
                ),
            )

    def mark_sources_assimilated(self, source_ids: list[int]) -> None:
        if not source_ids:
            return
        now = _utc_now()
        placeholders = ",".join("?" for _ in source_ids)
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE sources
                SET assimilation_status = 'assimilated', assimilated_at = ?
                WHERE id IN ({placeholders})
                """,
                [now, *source_ids],
            )

    def mark_sources_style_extracted(self, source_ids: list[int]) -> None:
        if not source_ids:
            return
        now = _utc_now()
        placeholders = ",".join("?" for _ in source_ids)
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE sources
                SET style_status = 'extracted', style_extracted_at = ?
                WHERE id IN ({placeholders})
                """,
                [now, *source_ids],
            )

    def reset_source_to_pending(self, source_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sources
                SET assimilation_status = 'pending', assimilated_at = NULL
                WHERE id = ?
                """,
                (source_id,),
            )

    def delete_source(self, source_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))

    def get_source_chunks(self, source_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, source_id, chunk_index, content, char_start, char_end
                FROM source_chunks
                WHERE source_id = ?
                ORDER BY chunk_index ASC
                """,
                (source_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Búsqueda FTS5 en Chunks y Notas de Conocimiento
    # ------------------------------------------------------------------
    def search_chunks_fts(self, fts_query: str, limit: int = 10) -> list[ChunkHit]:
        if not fts_query.strip():
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    sc.id AS chunk_id,
                    sc.source_id,
                    s.title AS source_title,
                    s.origin_tag,
                    s.source_date,
                    s.source_url,
                    s.speaker_mode,
                    s.authority_level,
                    sc.chunk_index,
                    sc.content,
                    bm25(source_chunks_fts) AS rank
                FROM source_chunks_fts
                JOIN source_chunks sc ON sc.id = source_chunks_fts.rowid
                JOIN sources s ON s.id = sc.source_id
                WHERE source_chunks_fts MATCH ?
                ORDER BY rank ASC, s.authority_level DESC
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [
                ChunkHit(
                    chunk_id=r["chunk_id"],
                    source_id=r["source_id"],
                    source_title=r["source_title"],
                    origin_tag=r["origin_tag"],
                    source_date=r["source_date"],
                    source_url=r["source_url"],
                    speaker_mode=r["speaker_mode"],
                    authority_level=r["authority_level"],
                    chunk_index=r["chunk_index"],
                    content=r["content"],
                    rank=float(r["rank"]),
                )
                for r in rows
            ]

    def search_notes_fts(
        self,
        fts_query: str,
        limit: int = 12,
        only_assimilated: bool = True,
    ) -> list[NoteHit]:
        if not fts_query.strip():
            return []
        status_clause = "AND kn.status = 'assimilated'" if only_assimilated else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    kn.id AS note_id,
                    kn.source_id,
                    s.title AS source_title,
                    s.origin_tag,
                    s.source_date,
                    kn.note_type,
                    kn.title,
                    kn.abstract_rule,
                    kn.reasoning_chain,
                    kn.exceptions_or_nuances,
                    kn.confidence_score,
                    kn.asset_or_topic,
                    kn.context_date,
                    kn.conditions_at_time,
                    kn.speaker_confidence,
                    kn.status,
                    kn.exact_quote,
                    bm25(knowledge_notes_fts) AS rank
                FROM knowledge_notes_fts
                JOIN knowledge_notes kn ON kn.id = knowledge_notes_fts.rowid
                JOIN sources s ON s.id = kn.source_id
                WHERE knowledge_notes_fts MATCH ?
                {status_clause}
                ORDER BY rank ASC, s.authority_level DESC, kn.confidence_score DESC
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [
                NoteHit(
                    note_id=r["note_id"],
                    source_id=r["source_id"],
                    source_title=r["source_title"],
                    origin_tag=r["origin_tag"],
                    source_date=r["source_date"],
                    note_type=r["note_type"],
                    title=r["title"],
                    abstract_rule=r["abstract_rule"],
                    reasoning_chain=r["reasoning_chain"],
                    exceptions_or_nuances=r["exceptions_or_nuances"],
                    confidence_score=float(r["confidence_score"]),
                    asset_or_topic=r["asset_or_topic"],
                    context_date=r["context_date"],
                    conditions_at_time=r["conditions_at_time"],
                    speaker_confidence=r["speaker_confidence"],
                    status=r["status"],
                    exact_quote=r["exact_quote"],
                    rank=float(r["rank"]),
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Notas de Conocimiento Atómicas (Cerebro Pensante)
    # ------------------------------------------------------------------
    def add_knowledge_notes(
        self,
        source_id: int,
        notes: list[dict[str, Any]],
        *,
        replace_existing_for_source: bool = False,
    ) -> list[int]:
        now = _utc_now()
        inserted_ids: list[int] = []
        with self._connect() as conn:
            if replace_existing_for_source:
                conn.execute("DELETE FROM knowledge_notes WHERE source_id = ?", (source_id,))
            for note in notes:
                try:
                    conf = max(0.0, min(1.0, float(note.get("confidence_score", 0.85))))
                except (TypeError, ValueError):
                    conf = 0.85
                cur = conn.execute(
                    """
                    INSERT INTO knowledge_notes (
                        source_id, chunk_index, note_type, title, abstract_rule,
                        reasoning_chain, exceptions_or_nuances, confidence_score,
                        asset_or_topic, context_date, conditions_at_time,
                        speaker_confidence, status, exact_quote, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_id,
                        int(note.get("chunk_index", 0)),
                        str(note.get("note_type", "principle")),
                        str(note.get("title", "")).strip() or "Nota de criterio",
                        str(note.get("abstract_rule", "")).strip(),
                        str(note.get("reasoning_chain", "")).strip(),
                        str(note.get("exceptions_or_nuances", "")).strip(),
                        conf,
                        str(note.get("asset_or_topic", "")).strip(),
                        str(note.get("context_date", "")).strip(),
                        str(note.get("conditions_at_time", "")).strip(),
                        str(note.get("speaker_confidence", "solo_gorka")),
                        str(note.get("status", "assimilated")),
                        str(note.get("exact_quote", "")).strip(),
                        now,
                    ),
                )
                inserted_ids.append(int(cur.lastrowid))
        return inserted_ids

    def list_knowledge_notes(
        self,
        *,
        status_filter: str = "all",
        note_type_filter: str = "all",
        source_id: int | None = None,
        search_text: str = "",
    ) -> list[dict[str, Any]]:
        query = """
            SELECT
                kn.*,
                s.title AS source_title,
                s.origin_tag,
                s.source_date,
                s.speaker_mode,
                s.authority_level
            FROM knowledge_notes kn
            JOIN sources s ON s.id = kn.source_id
            WHERE 1 = 1
        """
        params: list[Any] = []
        if status_filter in ("assimilated", "quarantine", "rejected"):
            query += " AND kn.status = ?"
            params.append(status_filter)
        if note_type_filter != "all":
            query += " AND kn.note_type = ?"
            params.append(note_type_filter)
        if source_id is not None:
            query += " AND kn.source_id = ?"
            params.append(source_id)
        if search_text.strip():
            like = f"%{search_text.strip()}%"
            query += """
                AND (
                    kn.title LIKE ? OR kn.abstract_rule LIKE ? OR kn.reasoning_chain LIKE ?
                    OR kn.exceptions_or_nuances LIKE ? OR kn.asset_or_topic LIKE ?
                    OR kn.conditions_at_time LIKE ? OR kn.exact_quote LIKE ?
                )
            """
            params.extend([like, like, like, like, like, like, like])

        query += " ORDER BY s.authority_level DESC, kn.created_at DESC, kn.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def update_knowledge_note(
        self,
        note_id: int,
        *,
        note_type: str,
        title: str,
        abstract_rule: str,
        reasoning_chain: str = "",
        exceptions_or_nuances: str = "",
        asset_or_topic: str = "",
        context_date: str = "",
        conditions_at_time: str = "",
        status: str = "assimilated",
        exact_quote: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE knowledge_notes
                SET note_type = ?, title = ?, abstract_rule = ?,
                    reasoning_chain = ?, exceptions_or_nuances = ?,
                    asset_or_topic = ?, context_date = ?, conditions_at_time = ?,
                    status = ?, exact_quote = ?
                WHERE id = ?
                """,
                (
                    note_type,
                    title.strip(),
                    abstract_rule.strip(),
                    reasoning_chain.strip(),
                    exceptions_or_nuances.strip(),
                    asset_or_topic.strip(),
                    context_date.strip(),
                    conditions_at_time.strip(),
                    status,
                    exact_quote.strip(),
                    note_id,
                ),
            )

    def set_note_status(self, note_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE knowledge_notes SET status = ? WHERE id = ?",
                (status, note_id),
            )

    def delete_knowledge_note(self, note_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM knowledge_notes WHERE id = ?", (note_id,))

    # ------------------------------------------------------------------
    # Cartera y Movimientos Reales de Gorka (Compras, Ventas, Rotaciones)
    # ------------------------------------------------------------------
    def add_portfolio_events(
        self,
        source_id: int,
        events: list[dict[str, Any]],
        *,
        replace_existing_for_source: bool = False,
    ) -> list[int]:
        now = _utc_now()
        inserted: list[int] = []
        with self._connect() as conn:
            if replace_existing_for_source:
                conn.execute("DELETE FROM portfolio_events WHERE source_id = ?", (source_id,))
            for ev in events:
                asset = str(ev.get("asset_name", "")).strip()
                if not asset:
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO portfolio_events (
                        source_id, asset_name, action_type, event_date,
                        conditions_or_price, rationale, paired_asset,
                        speaker_confidence, status, exact_quote, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_id,
                        asset,
                        str(ev.get("action_type", "hold")).strip(),
                        str(ev.get("event_date", "")).strip(),
                        str(ev.get("conditions_or_price", "")).strip(),
                        str(ev.get("rationale", "")).strip(),
                        str(ev.get("paired_asset", "")).strip(),
                        str(ev.get("speaker_confidence", "solo_gorka")).strip(),
                        str(ev.get("status", "assimilated")).strip(),
                        str(ev.get("exact_quote", "")).strip(),
                        now,
                    ),
                )
                inserted.append(int(cur.lastrowid))
        return inserted

    def list_portfolio_events(
        self,
        *,
        status_filter: str = "all",
        action_filter: str = "all",
        source_id: int | None = None,
        search_text: str = "",
    ) -> list[dict[str, Any]]:
        query = """
            SELECT
                pe.*,
                s.title AS source_title,
                s.origin_tag,
                s.source_date
            FROM portfolio_events pe
            JOIN sources s ON s.id = pe.source_id
            WHERE 1 = 1
        """
        params: list[Any] = []
        if status_filter in ("assimilated", "quarantine", "rejected"):
            query += " AND pe.status = ?"
            params.append(status_filter)
        if action_filter != "all":
            query += " AND pe.action_type = ?"
            params.append(action_filter)
        if source_id is not None:
            query += " AND pe.source_id = ?"
            params.append(source_id)
        if search_text.strip():
            like = f"%{search_text.strip()}%"
            query += """
                AND (
                    pe.asset_name LIKE ? OR pe.paired_asset LIKE ? OR pe.rationale LIKE ?
                    OR pe.conditions_or_price LIKE ? OR pe.exact_quote LIKE ?
                )
            """
            params.extend([like, like, like, like, like])

        query += " ORDER BY COALESCE(NULLIF(pe.event_date, ''), s.source_date) DESC, pe.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def set_portfolio_event_status(self, event_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE portfolio_events SET status = ? WHERE id = ?",
                (status, event_id),
            )

    def delete_portfolio_event(self, event_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM portfolio_events WHERE id = ?", (event_id,))

    def search_portfolio_fts(
        self,
        fts_query: str,
        limit: int = 12,
        only_assimilated: bool = True,
    ) -> list[PortfolioEventHit]:
        if not fts_query.strip():
            return []
        status_clause = "AND pe.status = 'assimilated'" if only_assimilated else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    pe.id AS event_id,
                    pe.source_id,
                    s.title AS source_title,
                    s.origin_tag,
                    s.source_date,
                    pe.asset_name,
                    pe.action_type,
                    pe.event_date,
                    pe.conditions_or_price,
                    pe.rationale,
                    pe.paired_asset,
                    pe.speaker_confidence,
                    pe.status,
                    pe.exact_quote,
                    bm25(portfolio_events_fts) AS rank
                FROM portfolio_events_fts
                JOIN portfolio_events pe ON pe.id = portfolio_events_fts.rowid
                JOIN sources s ON s.id = pe.source_id
                WHERE portfolio_events_fts MATCH ?
                {status_clause}
                ORDER BY rank ASC, pe.event_date DESC
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [
                PortfolioEventHit(
                    event_id=r["event_id"],
                    source_id=r["source_id"],
                    source_title=r["source_title"],
                    origin_tag=r["origin_tag"],
                    source_date=r["source_date"],
                    asset_name=r["asset_name"],
                    action_type=r["action_type"],
                    event_date=r["event_date"],
                    conditions_or_price=r["conditions_or_price"],
                    rationale=r["rationale"],
                    paired_asset=r["paired_asset"],
                    speaker_confidence=r["speaker_confidence"],
                    status=r["status"],
                    exact_quote=r["exact_quote"],
                    rank=float(r["rank"]),
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Manual de Criterio (Bloque A) + Versionado / Rollback
    # ------------------------------------------------------------------
    def get_criterion_manual(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT section_key, title, description, content, sort_order, updated_at
                FROM criterion_manual
                ORDER BY sort_order ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_criterion_manual_dict(self) -> dict[str, str]:
        return {row["section_key"]: row["content"] for row in self.get_criterion_manual()}

    def save_criterion_manual(
        self,
        sections: dict[str, str],
        *,
        create_revision: bool = True,
        change_summary: str = "Edición manual del usuario",
        contradictions: list[str] | None = None,
        knowledge_gaps: list[str] | None = None,
        source_ids: list[int] | None = None,
    ) -> int | None:
        now = _utc_now()
        with self._connect() as conn:
            for key, content in sections.items():
                conn.execute(
                    """
                    UPDATE criterion_manual
                    SET content = ?, updated_at = ?
                    WHERE section_key = ?
                    """,
                    (content.strip(), now, key),
                )

            if knowledge_gaps is not None:
                conn.execute(
                    """
                    INSERT INTO app_meta (key, value, updated_at) VALUES ('brain_gaps_json', ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (json.dumps(knowledge_gaps, ensure_ascii=False), now),
                )

            if not create_revision:
                return None

            row = conn.execute(
                """
                SELECT COALESCE(MAX(version_number), 0)
                FROM manual_revisions
                WHERE target_type = 'criterion'
                """
            ).fetchone()
            next_version = int(row[0]) + 1

            snapshot_rows = conn.execute(
                "SELECT section_key, title, content FROM criterion_manual ORDER BY sort_order ASC"
            ).fetchall()
            snapshot = {r["section_key"]: r["content"] for r in snapshot_rows}

            conn.execute(
                """
                INSERT INTO manual_revisions (
                    target_type, version_number, snapshot_json,
                    change_summary, contradictions_json, knowledge_gaps_json,
                    source_ids_json, created_at
                )
                VALUES ('criterion', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_version,
                    json.dumps(snapshot, ensure_ascii=False),
                    change_summary.strip() or f"Versión {next_version}",
                    json.dumps(contradictions or [], ensure_ascii=False),
                    json.dumps(knowledge_gaps or [], ensure_ascii=False),
                    json.dumps(source_ids or [], ensure_ascii=False),
                    now,
                ),
            )
            return next_version

    def list_manual_revisions(self, target_type: str = "criterion") -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, target_type, version_number, snapshot_json,
                       change_summary, contradictions_json, knowledge_gaps_json,
                       source_ids_json, created_at
                FROM manual_revisions
                WHERE target_type = ?
                ORDER BY version_number DESC
                """,
                (target_type,),
            ).fetchall()
            result: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                item["snapshot"] = json.loads(item["snapshot_json"])
                item["contradictions"] = json.loads(item["contradictions_json"])
                item["knowledge_gaps"] = json.loads(item.get("knowledge_gaps_json") or "[]")
                item["source_ids"] = json.loads(item["source_ids_json"])
                result.append(item)
            return result

    def restore_manual_revision(self, revision_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT version_number, snapshot_json FROM manual_revisions WHERE id = ?",
                (revision_id,),
            ).fetchone()
            if not row:
                raise ValueError(f"No existe la revisión #{revision_id}")
            snapshot = json.loads(row["snapshot_json"])
            old_version = int(row["version_number"])

        new_ver = self.save_criterion_manual(
            snapshot,
            create_revision=True,
            change_summary=f"Restaurado desde v{old_version}",
        )
        return new_ver or old_version

    # ------------------------------------------------------------------
    # Ficha de Estilo (Bloque B — opcional)
    # ------------------------------------------------------------------
    def get_style_profile(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM style_profile WHERE id = 1").fetchone()
            examples = conn.execute(
                "SELECT * FROM style_examples ORDER BY sort_order ASC, id ASC"
            ).fetchall()
            return {
                "expression_patterns": row["expression_patterns"] if row else "",
                "updated_at": row["updated_at"] if row else "",
                "examples": [dict(e) for e in examples],
            }

    def save_style_profile(self, expression_patterns: str, examples: list[dict[str, Any]]) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE style_profile SET expression_patterns = ?, updated_at = ? WHERE id = 1",
                (expression_patterns.strip(), now),
            )
            conn.execute("DELETE FROM style_examples")
            for idx, ex in enumerate(examples):
                excerpt = str(ex.get("excerpt", "")).strip()
                if not excerpt:
                    continue
                conn.execute(
                    """
                    INSERT INTO style_examples (title, source_id, excerpt, sort_order, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        str(ex.get("title", f"Ejemplo {idx + 1}")).strip(),
                        ex.get("source_id"),
                        excerpt,
                        idx,
                        now,
                    ),
                )

    # ------------------------------------------------------------------
    # Historial de Evaluaciones y Audio Cache Portable
    # ------------------------------------------------------------------
    def save_evaluation(
        self,
        *,
        title: str,
        decision_context: str,
        evaluation_date: str,
        options: list[dict[str, str]],
        response_mode: str,
        used_fts5: bool,
        retrieved_chunks: list[dict[str, Any]],
        retrieved_notes: list[dict[str, Any]],
        manual_snapshot: dict[str, str],
        neutral_analysis_md: str,
        styled_analysis_md: str | None,
        final_output_md: str,
        llm_provider: str,
        llm_model: str,
        market_data: list[dict[str, Any]] | None = None,
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO evaluations (
                    title, decision_context, evaluation_date, options_json,
                    response_mode, used_fts5, retrieved_chunks_json, retrieved_notes_json,
                    market_data_json, manual_snapshot_json, neutral_analysis_md, styled_analysis_md,
                    final_output_md, llm_provider, llm_model, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title.strip() or "Evaluación sin título",
                    decision_context.strip(),
                    evaluation_date.strip(),
                    json.dumps(options, ensure_ascii=False),
                    response_mode,
                    1 if used_fts5 else 0,
                    json.dumps(retrieved_chunks, ensure_ascii=False),
                    json.dumps(retrieved_notes, ensure_ascii=False),
                    json.dumps(market_data or [], ensure_ascii=False),
                    json.dumps(manual_snapshot, ensure_ascii=False),
                    neutral_analysis_md,
                    styled_analysis_md,
                    final_output_md,
                    llm_provider,
                    llm_model,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_evaluation_audio(
        self,
        evaluation_id: int,
        *,
        tts_script: str,
        audio_rel_path: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE evaluations
                SET tts_script = ?, audio_rel_path = ?
                WHERE id = ?
                """,
                (tts_script.strip(), audio_rel_path.strip(), evaluation_id),
            )

    def list_evaluations(self, search_text: str = "") -> list[dict[str, Any]]:
        query = """
            SELECT id, title, evaluation_date, response_mode, used_fts5,
                   llm_provider, llm_model, audio_rel_path, created_at, options_json
            FROM evaluations
            WHERE 1 = 1
        """
        params: list[Any] = []
        if search_text.strip():
            like = f"%{search_text.strip()}%"
            query += " AND (title LIKE ? OR decision_context LIKE ? OR final_output_md LIKE ?)"
            params.extend([like, like, like])
        query += " ORDER BY created_at DESC, id DESC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                item["options"] = json.loads(item["options_json"])
                out.append(item)
            return out

    def get_evaluation(self, evaluation_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evaluations WHERE id = ?", (evaluation_id,)
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["options"] = json.loads(item["options_json"])
            item["retrieved_chunks"] = json.loads(item["retrieved_chunks_json"])
            item["retrieved_notes"] = json.loads(item["retrieved_notes_json"])
            item["market_data"] = json.loads(item.get("market_data_json") or "[]")
            item["manual_snapshot"] = json.loads(item["manual_snapshot_json"])
            return item

    def delete_evaluation(self, evaluation_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM evaluations WHERE id = ?", (evaluation_id,))

    # ------------------------------------------------------------------
    # Fusión segura desde otra base criterio_y_datos.db (copia local o conflicto Drive)
    # ------------------------------------------------------------------
    def merge_external_database(self, external_db_path: Path) -> dict[str, int]:
        """Importa fuentes nuevas (y sus chunks, notas y movimientos de cartera) desde otro archivo .db."""
        ext_path = Path(external_db_path).resolve()
        if not ext_path.exists():
            raise ValueError(f"No existe el archivo: {ext_path}")
        if ext_path == self.db_path.resolve():
            raise ValueError("Has seleccionado la misma base de datos que ya está abierta.")

        ext_conn = sqlite3.connect(f"file:{ext_path}?mode=ro", uri=True)
        ext_conn.row_factory = sqlite3.Row
        stats = {
            "sources_imported": 0,
            "sources_skipped": 0,
            "notes_imported": 0,
            "portfolio_imported": 0,
        }
        try:
            ext_tables = {
                str(r["name"])
                for r in ext_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "sources" not in ext_tables:
                raise ValueError("El archivo seleccionado no es una base de datos válida de GorkIA.")

            ext_src_cols = {
                str(r["name"]) for r in ext_conn.execute("PRAGMA table_info(sources)").fetchall()
            }
            has_notes_tbl = "knowledge_notes" in ext_tables
            has_port_tbl = "portfolio_events" in ext_tables
            has_chunks_tbl = "source_chunks" in ext_tables

            ext_sources = ext_conn.execute("SELECT * FROM sources ORDER BY id ASC").fetchall()

            for src_row in ext_sources:
                src = dict(src_row)
                c_hash = str(src.get("content_hash") or "").strip()
                existing = self.find_source_by_hash(c_hash) if c_hash else None
                old_sid = int(src["id"])

                if existing is not None:
                    target_sid = int(existing["id"])
                    stats["sources_skipped"] += 1
                    # Si localmente no tenía notas aún pero en la base externa sí fue asimilada, importar sus notas
                    local_notes = self.list_knowledge_notes(source_id=target_sid)
                    local_port = self.list_portfolio_events(source_id=target_sid)
                    need_notes = len(local_notes) == 0 and has_notes_tbl
                    need_port = len(local_port) == 0 and has_port_tbl
                    if not need_notes and not need_port:
                        continue
                else:
                    ext_chunks: list[tuple[int, str, int, int]] = []
                    if has_chunks_tbl:
                        c_rows = ext_conn.execute(
                            "SELECT chunk_index, content, char_start, char_end FROM source_chunks WHERE source_id = ? ORDER BY chunk_index ASC",
                            (old_sid,),
                        ).fetchall()
                        ext_chunks = [
                            (int(c["chunk_index"]), str(c["content"]), int(c["char_start"]), int(c["char_end"]))
                            for c in c_rows
                        ]
                    if not ext_chunks:
                        raw_txt = str(src.get("raw_content") or "")
                        ext_chunks = [(0, raw_txt, 0, len(raw_txt))]

                    target_sid = self.add_source_with_chunks(
                        title=str(src.get("title") or "Fuente importada"),
                        source_type=str(src.get("source_type") or "transcript"),
                        origin_tag=str(src.get("origin_tag") or ""),
                        source_url=str(src.get("source_url") or ""),
                        source_date=str(src.get("source_date") or ""),
                        file_name=str(src.get("file_name") or ""),
                        speaker_mode=str(src.get("speaker_mode") or "solo_gorka"),
                        other_speakers=str(src.get("other_speakers") or ""),
                        authority_level=int(src.get("authority_level") or 1),
                        raw_content=str(src.get("raw_content") or ""),
                        content_hash=c_hash,
                        chunks=ext_chunks,
                        extraction_focus=(
                            str(src.get("extraction_focus") or "general")
                            if "extraction_focus" in ext_src_cols
                            else "general"
                        ),
                        custom_instructions=(
                            str(src.get("custom_instructions") or "")
                            if "custom_instructions" in ext_src_cols
                            else ""
                        ),
                    )
                    stats["sources_imported"] += 1
                    need_notes = has_notes_tbl
                    need_port = has_port_tbl

                imported_any_knowledge = False
                if need_notes:
                    n_rows = ext_conn.execute(
                        "SELECT * FROM knowledge_notes WHERE source_id = ? ORDER BY id ASC",
                        (old_sid,),
                    ).fetchall()
                    if n_rows:
                        n_dicts = [dict(nr) for nr in n_rows]
                        self.add_knowledge_notes(target_sid, n_dicts)
                        stats["notes_imported"] += len(n_dicts)
                        imported_any_knowledge = True

                if need_port:
                    p_rows = ext_conn.execute(
                        "SELECT * FROM portfolio_events WHERE source_id = ? ORDER BY id ASC",
                        (old_sid,),
                    ).fetchall()
                    if p_rows:
                        p_dicts = [dict(pr) for pr in p_rows]
                        self.add_portfolio_events(target_sid, p_dicts)
                        stats["portfolio_imported"] += len(p_dicts)
                        imported_any_knowledge = True

                if str(src.get("assimilation_status")) == "assimilated" or imported_any_knowledge:
                    self.mark_sources_assimilated([target_sid])

            return stats
        finally:
            ext_conn.close()
