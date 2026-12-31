"""Recuperación FTS5 en español (BM25) sobre cadenas causales, cartera histórica y fragmentos."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from src.database.repositories import (
    ChunkHit,
    GorkiaRepository,
    NoteHit,
    PortfolioEventHit,
)

PORTFOLIO_ACTION_LABELS = {
    "buy": "COMPRA / NUEVA ENTRADA",
    "add": "AMPLIACIÓN",
    "hold": "EN CARTERA (MANTIENE)",
    "trim": "REDUCCIÓN PARCIAL",
    "sell": "VENTA / SALIDA",
    "rotate": "ROTACIÓN",
    "watchlist": "EN RADAR / VIGILANCIA",
}

SPANISH_STOPWORDS = {
    "a", "al", "algo", "algunas", "algunos", "ante", "antes", "asi", "aun", "aunque",
    "bajo", "bien", "cada", "casi", "como", "con", "contra", "cual", "cuando", "de",
    "del", "desde", "donde", "dos", "el", "ella", "ellas", "ellos", "en", "entre",
    "era", "eres", "es", "esa", "esas", "ese", "eso", "esos", "esta", "estaba",
    "estado", "estan", "estar", "estas", "este", "esto", "estos", "estoy", "fue",
    "fueron", "ha", "haber", "habia", "hace", "hacer", "hacia", "han", "hasta",
    "hay", "he", "hemos", "hoy", "la", "las", "le", "les", "lo", "los", "mas", "me",
    "mi", "mis", "mismo", "mucho", "muy", "nada", "ni", "no", "nos", "nosotros",
    "nuestra", "nuestro", "o", "opcion", "opciones", "otra", "otro", "otros", "para",
    "pero", "poco", "por", "porque", "puede", "pueden", "puedo", "que", "quien",
    "quiere", "se", "sea", "segun", "ser", "si", "sido", "siempre", "sin", "sobre",
    "solo", "somos", "son", "soy", "su", "sus", "tambien", "tan", "tanto", "te",
    "tendria", "tengo", "tener", "tiene", "tienen", "toda", "todas", "todo", "todos",
    "tras", "tu", "tus", "un", "una", "unas", "uno", "unos", "usted", "va", "vamos",
    "van", "ver", "vez", "y", "ya", "yo",
}

_TOKEN_RE = re.compile(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}")


def _strip_accents_basic(token: str) -> str:
    table = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")
    return token.translate(table).lower()


def build_fts5_query(text: str, *, max_terms: int = 22) -> str:
    """Construye una consulta FTS5 segura (OR entre tokens limpios citados)."""
    raw_tokens = _TOKEN_RE.findall(text or "")
    seen: set[str] = set()
    selected: list[str] = []

    for tok in raw_tokens:
        norm = _strip_accents_basic(tok)
        if norm in SPANISH_STOPWORDS:
            continue
        if norm.isdigit() and len(norm) < 4:
            continue
        if norm in seen:
            continue
        seen.add(norm)
        safe = tok.replace('"', "")
        selected.append(f'"{safe}"')
        if len(selected) >= max_terms:
            break

    return " OR ".join(selected)


@dataclass
class RetrievalBundle:
    fts_query: str
    chunks: list[ChunkHit]
    notes: list[NoteHit]
    portfolio_events: list[PortfolioEventHit] = field(default_factory=list)

    def chunks_as_dicts(self) -> list[dict[str, Any]]:
        return [asdict(c) for c in self.chunks]

    def notes_as_dicts(self) -> list[dict[str, Any]]:
        return [asdict(n) for n in self.notes]

    def portfolio_as_dicts(self) -> list[dict[str, Any]]:
        return [asdict(p) for p in self.portfolio_events]

    def format_for_prompt(self) -> str:
        blocks: list[str] = []

        if self.portfolio_events:
            blocks.append(
                "### HISTORIAL DE CARTERA Y MOVIMIENTOS REALES DE GORKA (FTS5 · REVISAR FECHA Y CONDICIONES)"
            )
            for p in self.portfolio_events:
                fecha = p.event_date or p.source_date or "Fecha no indicada"
                act = PORTFOLIO_ACTION_LABELS.get(p.action_type, p.action_type.upper())
                paired = f" | Contraparte rotación: {p.paired_asset}" if p.paired_asset else ""
                cond = f"\n  - Condiciones / valoración en {fecha}: {p.conditions_or_price}" if p.conditions_or_price else ""
                quote = f'\n  - Cita literal: "{p.exact_quote}"' if p.exact_quote else ""
                blocks.append(
                    f"- **[Cartera #{p.event_id} · {act} · {fecha}] {p.asset_name}**{paired}\n"
                    f"  - Motivo de Gorka: {p.rationale or 'No detallado'}{cond}{quote}\n"
                    f"  - Origen: [Fuente #{p.source_id} · {p.source_title}]"
                )

        if self.notes:
            blocks.append("### NOTAS COGNITIVAS ASIMILADAS DE GORKA (CÓMO RAZONA · FTS5)")
            for n in self.notes:
                fecha = n.context_date or n.source_date or "Fecha no indicada"
                asset = f" | Tema/Activo: {n.asset_or_topic}" if n.asset_or_topic else ""
                chain = f"\n  - Cómo llega a la conclusión (cadena causal): {n.reasoning_chain}" if n.reasoning_chain else ""
                exc = f"\n  - Excepciones / matices: {n.exceptions_or_nuances}" if n.exceptions_or_nuances else ""
                cond = f"\n  - Condiciones en aquel momento ({fecha}): {n.conditions_at_time}" if n.conditions_at_time else ""
                quote = f'\n  - Cita literal: "{n.exact_quote}"' if n.exact_quote else ""
                blocks.append(
                    f"- **[Nota #{n.note_id} · {n.note_type}{asset}]** {n.title}\n"
                    f"  - Principio/Regla transferible: {n.abstract_rule}{chain}{exc}{cond}{quote}\n"
                    f"  - Origen: [Fuente #{n.source_id} · {n.source_title} · {n.origin_tag} · {fecha}]"
                )

        if self.chunks:
            blocks.append("\n### FRAGMENTOS ORIGINALES RECUPERADOS DE LAS FUENTES (FTS5)")
            for c in self.chunks:
                fecha = c.source_date or "Fecha no indicada"
                speaker_note = (
                    " (ATENCIÓN: fuente con varios interlocutores, aislar solo el criterio de Gorka)"
                    if c.speaker_mode == "multi_speaker"
                    else ""
                )
                blocks.append(
                    f"#### [Fuente #{c.source_id} · Frag. {c.chunk_index + 1}] "
                    f"{c.source_title} ({c.origin_tag} · {fecha}){speaker_note}\n"
                    f"{c.content}"
                )

        if not blocks:
            return "(No se recuperaron fragmentos, movimientos de cartera ni notas adicionales para esta consulta.)"

        return "\n\n".join(blocks)


def retrieve_context(
    repo: GorkiaRepository,
    query_text: str,
    *,
    top_k_chunks: int = 10,
    top_k_notes: int = 12,
    top_k_portfolio: int = 12,
) -> RetrievalBundle:
    fts_query = build_fts5_query(query_text)
    if not fts_query:
        return RetrievalBundle(fts_query="", chunks=[], notes=[], portfolio_events=[])

    notes = repo.search_notes_fts(fts_query, limit=top_k_notes, only_assimilated=True)
    portfolio_events = repo.search_portfolio_fts(
        fts_query, limit=top_k_portfolio, only_assimilated=True
    )
    chunks = repo.search_chunks_fts(fts_query, limit=top_k_chunks)
    return RetrievalBundle(
        fts_query=fts_query,
        chunks=chunks,
        notes=notes,
        portfolio_events=portfolio_events,
    )
