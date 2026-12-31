"""Motor de asimilación cognitiva profunda (Cerebro Pensante) y extracción opcional de Estilo."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from src.config import AppConfig
from src.logger import log_event
from src.core.prompts import (
    MANUAL_CONSOLIDATION_SYSTEM,
    NOTE_EXTRACTION_SYSTEM,
    STYLE_EXTRACTION_SYSTEM,
    build_manual_consolidation_prompt,
    build_note_extraction_prompt,
    build_style_extraction_prompt,
)
from src.database.repositories import GorkiaRepository
from src.services.llm_client import LLMClient, LLMError

ProgressCallback = Callable[[str], None]

VALID_NOTE_TYPES = {
    "principle",
    "red_flag",
    "heuristic",
    "methodology",
    "asset_case",
    "style_cue",
}

VALID_PORTFOLIO_ACTIONS = {
    "buy",
    "add",
    "hold",
    "trim",
    "sell",
    "rotate",
    "watchlist",
}

MANUAL_SECTION_KEYS = (
    "non_negotiables",
    "red_flags",
    "evaluation_criteria",
    "methodology",
    "real_examples",
)


@dataclass
class ConsolidationProposal:
    sections: dict[str, str]
    change_summary: str
    contradictions: list[str]
    knowledge_gaps: list[str]
    source_ids: list[int]
    notes_assimilated: int
    notes_quarantined: int
    extraction_model: str
    reasoning_model: str
    provider: str
    mode: str


@dataclass
class AssimilationReport:
    processed_source_ids: list[int] = field(default_factory=list)
    notes_assimilated: int = 0
    notes_quarantined: int = 0
    portfolio_events_assimilated: int = 0
    portfolio_events_quarantined: int = 0
    new_manual_version: int | None = None
    applied: bool = False
    proposal: ConsolidationProposal | None = None


@dataclass
class StyleProposal:
    expression_patterns: str
    examples: list[dict[str, Any]]
    source_ids: list[int]
    model_used: str
    provider: str


def _split_for_extraction(text: str, max_chars: int = 14000, overlap: int = 600) -> list[str]:
    """Divide textos largos (directos de 2h) en bloques sin saturar la salida JSON."""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return [cleaned]

    blocks: list[str] = []
    start = 0
    n = len(cleaned)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            cut = cleaned.rfind("\n\n", start + int(max_chars * 0.6), end)
            if cut == -1:
                cut = cleaned.rfind("\n", start + int(max_chars * 0.6), end)
            if cut == -1:
                cut = cleaned.rfind(". ", start + int(max_chars * 0.6), end)
            if cut != -1:
                end = cut + 1
        blocks.append(cleaned[start:end].strip())
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return blocks


def _normalize_dedupe_key(note: dict[str, Any]) -> str:
    raw = f"{note.get('note_type','')}|{note.get('title','')}|{note.get('abstract_rule','')[:80]}"
    return re.sub(r"\s+", " ", raw.lower()).strip()


def _normalize_portfolio_dedupe_key(ev: dict[str, Any]) -> str:
    raw = f"{ev.get('asset_name','')}|{ev.get('action_type','')}|{ev.get('event_date','')}|{ev.get('paired_asset','')}"
    return re.sub(r"\s+", " ", raw.lower()).strip()


class KnowledgeAssimilator:
    """Extrae cadenas causales de pensamiento de Gorka (filtrando invitados) y consolida el Cerebro."""

    def __init__(
        self,
        repo: GorkiaRepository,
        config: AppConfig,
        *,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.repo = repo
        self.config = config
        self.cancel_event = cancel_event
        self.llm = LLMClient(config, cancel_event=cancel_event)

    def extract_notes_for_source(
        self,
        source: dict[str, Any],
        *,
        persist_incrementally: bool = False,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        """Extrae notas cognitivas (regla + cadena causal + excepciones + condiciones) bloque a bloque."""
        self.llm.status_cb = progress_cb
        sid = int(source["id"])
        blocks = _split_for_extraction(source["raw_content"])
        collected: list[dict[str, Any]] = []
        collected_portfolio: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        seen_portfolio_keys: set[str] = set()
        running_topics: list[str] = []
        used_model = self.config.active_model(role="extraction")
        is_free_model = used_model == "openrouter/free" or used_model.endswith(":free")
        failed_blocks = 0
        last_block_error: LLMError | None = None
        cleared_old_notes = False
        cleared_old_portfolio = False

        log_event(
            f"Asimilando fuente #{sid} '{source['title']}' ({len(blocks)} bloques, "
            f"enfoque={source.get('extraction_focus', 'general')}) con modelo '{used_model}'"
        )

        for idx, block in enumerate(blocks):
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise LLMError("Asimilación cancelada por el usuario.")
            if idx > 0 and is_free_model:
                time.sleep(1.0)
            if progress_cb:
                progress_cb(
                    f"[{used_model}] '{source['title']}' · bloque {idx + 1}/{len(blocks)} "
                    f"({len(collected)} notas, {len(collected_portfolio)} movs. cartera)..."
                )
            prompt = build_note_extraction_prompt(
                source=source,
                block_text=block,
                block_index=idx,
                total_blocks=len(blocks),
                running_topics=running_topics,
            )
            try:
                data, resp = self.llm.complete_json(
                    system_prompt=NOTE_EXTRACTION_SYSTEM,
                    user_prompt=prompt,
                    role="extraction",
                    temperature=0.1,
                )
                used_model = resp.model
            except LLMError as exc:
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise
                failed_blocks += 1
                last_block_error = exc
                log_event(f"Bloque {idx + 1}/{len(blocks)} omitido: {exc}")
                if progress_cb:
                    progress_cb(
                        f"Aviso: bloque {idx + 1}/{len(blocks)} omitido ({exc}); continuando..."
                    )
                continue

            raw_notes = (
                data.get("notes", [])
                if isinstance(data, dict)
                else (data if isinstance(data, list) else [])
            )
            block_new_notes: list[dict[str, Any]] = []
            for item in raw_notes:
                if not isinstance(item, dict):
                    continue
                abstract_rule = str(item.get("abstract_rule", "")).strip()
                if not abstract_rule:
                    continue

                note_type = str(item.get("note_type", "principle")).strip().lower()
                if note_type not in VALID_NOTE_TYPES:
                    note_type = "principle"

                speaker_conf = str(item.get("speaker_confidence", "")).strip().lower()
                if source.get("speaker_mode") == "solo_gorka":
                    speaker_conf = "solo_gorka"
                elif speaker_conf not in ("gorka_confirmado", "dudoso"):
                    speaker_conf = "dudoso"

                status = "quarantine" if speaker_conf == "dudoso" else "assimilated"

                try:
                    conf_score = max(0.0, min(1.0, float(item.get("confidence_score", 0.85))))
                except (TypeError, ValueError):
                    conf_score = 0.85

                title = str(item.get("title", "")).strip() or abstract_rule[:60]
                normalized_note = {
                    "chunk_index": idx,
                    "note_type": note_type,
                    "title": title,
                    "abstract_rule": abstract_rule,
                    "reasoning_chain": str(item.get("reasoning_chain", "")).strip(),
                    "exceptions_or_nuances": str(item.get("exceptions_or_nuances", "")).strip(),
                    "confidence_score": conf_score,
                    "asset_or_topic": str(item.get("asset_or_topic", "")).strip(),
                    "context_date": str(item.get("context_date", "")).strip()
                    or str(source.get("source_date", "")).strip(),
                    "conditions_at_time": str(item.get("conditions_at_time", "")).strip(),
                    "speaker_confidence": speaker_conf,
                    "status": status,
                    "exact_quote": str(item.get("exact_quote", "")).strip(),
                }

                key = _normalize_dedupe_key(normalized_note)
                if key not in seen_keys:
                    seen_keys.add(key)
                    collected.append(normalized_note)
                    block_new_notes.append(normalized_note)
                    running_topics.append(title)

            if persist_incrementally and block_new_notes:
                self.repo.add_knowledge_notes(
                    sid,
                    block_new_notes,
                    replace_existing_for_source=(not cleared_old_notes),
                )
                cleared_old_notes = True

            # Procesar movimientos de cartera extraídos en este mismo bloque
            raw_portfolio = data.get("portfolio_events", []) if isinstance(data, dict) else []
            block_new_portfolio: list[dict[str, Any]] = []
            for pev in raw_portfolio:
                if not isinstance(pev, dict):
                    continue
                asset_name = str(pev.get("asset_name", "")).strip()
                if not asset_name:
                    continue
                action_type = str(pev.get("action_type", "hold")).strip().lower()
                if action_type not in VALID_PORTFOLIO_ACTIONS:
                    action_type = "hold"

                p_conf = str(pev.get("speaker_confidence", "")).strip().lower()
                if source.get("speaker_mode") == "solo_gorka":
                    p_conf = "solo_gorka"
                elif p_conf not in ("gorka_confirmado", "dudoso"):
                    p_conf = "dudoso"
                p_status = "quarantine" if p_conf == "dudoso" else "assimilated"

                norm_ev = {
                    "asset_name": asset_name,
                    "action_type": action_type,
                    "event_date": str(pev.get("event_date", "")).strip()
                    or str(source.get("source_date", "")).strip(),
                    "conditions_or_price": str(pev.get("conditions_or_price", "")).strip(),
                    "rationale": str(pev.get("rationale", "")).strip(),
                    "paired_asset": str(pev.get("paired_asset", "")).strip(),
                    "speaker_confidence": p_conf,
                    "status": p_status,
                    "exact_quote": str(pev.get("exact_quote", "")).strip(),
                }
                pkey = _normalize_portfolio_dedupe_key(norm_ev)
                if pkey not in seen_portfolio_keys:
                    seen_portfolio_keys.add(pkey)
                    collected_portfolio.append(norm_ev)
                    block_new_portfolio.append(norm_ev)
                    running_topics.append(f"{action_type}:{asset_name}")

            if persist_incrementally and block_new_portfolio:
                self.repo.add_portfolio_events(
                    sid,
                    block_new_portfolio,
                    replace_existing_for_source=(not cleared_old_portfolio),
                )
                cleared_old_portfolio = True

            log_event(
                f"Bloque {idx + 1}/{len(blocks)} completado: +{len(block_new_notes)} notas, "
                f"+{len(block_new_portfolio)} movs. cartera (totales: {len(collected)} notas, {len(collected_portfolio)} movs.)"
            )

        if failed_blocks == len(blocks) and last_block_error is not None:
            raise last_block_error

        if persist_incrementally and not collected_portfolio:
            self.repo.add_portfolio_events(sid, [], replace_existing_for_source=True)

        return collected, used_model

    def consolidate_manual_from_notes(
        self,
        *,
        notes: list[dict[str, Any]],
        source_ids: list[int],
        notes_quarantined: int = 0,
        mode: str = "incremental",
        extraction_model: str = "",
        progress_cb: ProgressCallback | None = None,
    ) -> ConsolidationProposal:
        """Usa el modelo principal ('Cerebro') para consolidar el Manual y detectar lagunas."""
        if not notes:
            raise LLMError(
                "No se encontraron notas de criterio confirmadas de Gorka para integrar en el Cerebro."
            )

        if progress_cb:
            progress_cb(
                f"Sintetizando el Cerebro Pensante ({mode}) con {len(notes)} notas usando "
                f"{self.config.active_model(role='reasoning')}..."
            )

        current_manual = self.repo.get_criterion_manual_dict()
        # Priorizar notas cognitivas (principios, red flags, heurísticas, metodología, casos) sobre rasgos de estilo
        criterion_notes = [n for n in notes if n.get("note_type") != "style_cue"] or notes
        # Ordenar dando prioridad a fuentes clave y notas con cadena causal rica
        criterion_notes.sort(
            key=lambda n: (
                int(n.get("authority_level", 1)),
                1 if str(n.get("reasoning_chain", "")).strip() else 0,
                float(n.get("confidence_score", 0.8)),
            ),
            reverse=True,
        )

        prompt = build_manual_consolidation_prompt(
            current_manual=current_manual,
            notes=criterion_notes[:140],
            mode=mode,
        )
        data, resp = self.llm.complete_json(
            system_prompt=MANUAL_CONSOLIDATION_SYSTEM,
            user_prompt=prompt,
            role="reasoning",
            temperature=0.15,
        )

        if not isinstance(data, dict) or not isinstance(data.get("sections"), dict):
            raise LLMError(
                "La respuesta de consolidación no incluye el bloque esperado 'sections'."
            )

        raw_sections = data["sections"]
        merged_sections: dict[str, str] = {}
        for key in MANUAL_SECTION_KEYS:
            val = raw_sections.get(key)
            if isinstance(val, str) and val.strip():
                merged_sections[key] = val.strip()
            else:
                merged_sections[key] = current_manual.get(key, "")

        contradictions = [
            str(c).strip() for c in (data.get("contradictions") or []) if str(c).strip()
        ]
        knowledge_gaps = [
            str(g).strip() for g in (data.get("knowledge_gaps") or []) if str(g).strip()
        ]
        change_summary = str(data.get("change_summary", "")).strip() or (
            f"Consolidación ({mode}) de {len(criterion_notes)} notas cognitivas de Gorka."
        )

        return ConsolidationProposal(
            sections=merged_sections,
            change_summary=change_summary,
            contradictions=contradictions,
            knowledge_gaps=knowledge_gaps,
            source_ids=source_ids,
            notes_assimilated=len(notes),
            notes_quarantined=notes_quarantined,
            extraction_model=extraction_model or self.config.active_model(role="extraction"),
            reasoning_model=resp.model,
            provider=resp.provider,
            mode=mode,
        )

    def synthesize_brain_from_assimilated_notes(
        self,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> ConsolidationProposal:
        """Re-sintetiza en profundidad TODO el Cerebro Pensante desde las notas ya asimiladas (incluidas aprobaciones de cuarentena)."""
        notes = self.repo.list_knowledge_notes(status_filter="assimilated")
        if not notes:
            raise LLMError(
                "Aún no hay notas asimiladas en la base de datos. Importa y asimila al menos una fuente primero."
            )
        quarantined = len(self.repo.list_knowledge_notes(status_filter="quarantine"))
        source_ids = sorted({int(n["source_id"]) for n in notes})
        return self.consolidate_manual_from_notes(
            notes=notes,
            source_ids=source_ids,
            notes_quarantined=quarantined,
            mode="rebuild",
            extraction_model="notas ya extraídas",
            progress_cb=progress_cb,
        )

    def run_assimilation(
        self,
        *,
        source_ids: list[int] | None = None,
        mode: str = "incremental",
        auto_apply: bool | None = None,
        reextract_existing: bool = False,
        progress_cb: ProgressCallback | None = None,
    ) -> AssimilationReport:
        """Pipeline completo: extrae notas causales de fuentes pendientes/seleccionadas y consolida el Cerebro."""
        if source_ids is not None:
            sources = self.repo.get_sources_by_ids(source_ids)
        else:
            sources = self.repo.get_pending_sources()

        if not sources:
            raise LLMError("No hay fuentes pendientes o seleccionadas para asimilar.")

        if auto_apply is None:
            auto_apply = self.config.automation_mode == "auto_with_quarantine"

        report = AssimilationReport(processed_source_ids=[int(s["id"]) for s in sources])
        extracted_for_consolidation: list[dict[str, Any]] = []
        extraction_model = self.config.active_model(role="extraction")

        for source in sources:
            sid = int(source["id"])
            existing_notes = self.repo.list_knowledge_notes(source_id=sid)

            if (
                existing_notes
                and not reextract_existing
                and source.get("assimilation_status") == "assimilated"
            ):
                assimilated = [n for n in existing_notes if n["status"] == "assimilated"]
                quarantined = [n for n in existing_notes if n["status"] == "quarantine"]
                extracted_for_consolidation.extend(assimilated)
                report.notes_assimilated += len(assimilated)
                report.notes_quarantined += len(quarantined)
                continue

            notes, extraction_model = self.extract_notes_for_source(
                source,
                persist_incrementally=True,
                progress_cb=progress_cb,
            )
            if not notes:
                # Limpiar notas previas si había y la re-extracción no devolvió ninguna
                self.repo.add_knowledge_notes(sid, [], replace_existing_for_source=True)
            saved_notes = self.repo.list_knowledge_notes(source_id=sid)
            assimilated = [n for n in saved_notes if n["status"] == "assimilated"]
            quarantined = [n for n in saved_notes if n["status"] == "quarantine"]
            extracted_for_consolidation.extend(assimilated)
            report.notes_assimilated += len(assimilated)
            report.notes_quarantined += len(quarantined)

            saved_pevs = self.repo.list_portfolio_events(source_id=sid)
            report.portfolio_events_assimilated += sum(
                1 for e in saved_pevs if e["status"] == "assimilated"
            )
            report.portfolio_events_quarantined += sum(
                1 for e in saved_pevs if e["status"] == "quarantine"
            )

        if not extracted_for_consolidation:
            self.repo.mark_sources_assimilated(report.processed_source_ids)
            return report

        proposal = self.consolidate_manual_from_notes(
            notes=extracted_for_consolidation,
            source_ids=report.processed_source_ids,
            notes_quarantined=report.notes_quarantined,
            mode=mode,
            extraction_model=extraction_model,
            progress_cb=progress_cb,
        )
        report.proposal = proposal

        if auto_apply:
            new_ver = self.apply_proposal(proposal)
            report.new_manual_version = new_ver
            report.applied = True

        return report

    def apply_proposal(
        self,
        proposal: ConsolidationProposal,
        *,
        edited_sections: dict[str, str] | None = None,
        edited_summary: str | None = None,
    ) -> int:
        """Guarda las secciones revisadas del Manual creando nueva versión y actualiza lagunas detectadas."""
        sections = edited_sections or proposal.sections
        summary = (edited_summary or proposal.change_summary).strip()
        new_ver = self.repo.save_criterion_manual(
            sections,
            create_revision=True,
            change_summary=summary,
            contradictions=proposal.contradictions,
            knowledge_gaps=proposal.knowledge_gaps,
            source_ids=proposal.source_ids,
        )
        self.repo.mark_sources_assimilated(proposal.source_ids)
        return int(new_ver or 1)

    # ------------------------------------------------------------------
    # Fase 2 (Opcional): Extracción de Ficha de Estilo solo de fuentes Solo Gorka
    # ------------------------------------------------------------------
    def extract_style_from_sources(
        self,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> StyleProposal:
        """Extrae patrones de expresión y 3–5 ejemplos literales exclusivamente de fuentes Solo Gorka."""
        solo_sources = self.repo.get_solo_gorka_sources(limit=6)
        if not solo_sources:
            raise LLMError(
                "No hay fuentes marcadas como 'Solo Gorka' para extraer su estilo sin contaminación de invitados."
            )

        if progress_cb:
            progress_cb(
                f"Analizando estilo de expresión desde {len(solo_sources)} fuente(s) 'Solo Gorka'..."
            )

        style_notes = self.repo.list_knowledge_notes(
            status_filter="assimilated", note_type_filter="style_cue"
        )
        prompt = build_style_extraction_prompt(solo_sources=solo_sources, style_notes=style_notes)
        data, resp = self.llm.complete_json(
            system_prompt=STYLE_EXTRACTION_SYSTEM,
            user_prompt=prompt,
            role="reasoning",
            temperature=0.2,
        )
        if not isinstance(data, dict):
            raise LLMError("El modelo no devolvió un JSON válido para la Ficha de Estilo.")

        patterns = str(data.get("expression_patterns", "")).strip()
        raw_examples = data.get("examples") or []
        examples: list[dict[str, Any]] = []
        valid_source_ids = {int(s["id"]) for s in solo_sources}
        for idx, ex in enumerate(raw_examples[:5], start=1):
            if not isinstance(ex, dict):
                continue
            excerpt = str(ex.get("excerpt", "")).strip()
            if not excerpt:
                continue
            sid = ex.get("source_id")
            sid_int = int(sid) if isinstance(sid, int) and sid in valid_source_ids else None
            examples.append(
                {
                    "title": str(ex.get("title", f"Ejemplo {idx}")).strip(),
                    "source_id": sid_int,
                    "excerpt": excerpt,
                }
            )

        return StyleProposal(
            expression_patterns=patterns,
            examples=examples,
            source_ids=[int(s["id"]) for s in solo_sources],
            model_used=resp.model,
            provider=resp.provider,
        )
