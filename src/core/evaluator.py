"""Evaluador de Opciones: Fundamentales en tiempo real (Yahoo) + Paso 1 Neutro + Paso 2 Estilo + Voz TTS."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from src.config import AppConfig
from src.core.prompts import (
    NEUTRAL_EVALUATION_SYSTEM,
    OPEN_CONSULTATION_SYSTEM,
    SPOKEN_SUMMARY_SYSTEM,
    STYLE_REWRITE_SYSTEM,
    build_neutral_evaluation_prompt,
    build_open_consultation_prompt,
    build_spoken_summary_prompt,
    build_style_rewrite_prompt,
)
from src.core.retrieval import RetrievalBundle, retrieve_context
from src.database.repositories import GorkiaRepository
from src.paths import get_audio_cache_dir, get_base_dir
from src.services.finance_client import (
    CompanyFundamentals,
    YahooFinanceClient,
    split_ticker_queries,
)
from src.services.llm_client import LLMClient, LLMError
from src.services.tts_client import TTSClient, strip_markdown_for_tts

ProgressCallback = Callable[[str], None]

_NON_ASSET_KEYWORDS = (
    "mantener liquidez",
    "liquidez",
    "efectivo",
    "no comprar",
    "no hacer nada",
    "esperar",
    "ninguna",
    "amortizar hipoteca",
    "pagar deuda",
    "cuenta remunerada",
    "deposito",
    "depósito",
)


def _is_non_asset_option(name: str) -> bool:
    low = (name or "").strip().lower()
    if not low or len(low) > 55:
        return True
    return any(kw in low for kw in _NON_ASSET_KEYWORDS)


@dataclass
class EvaluationResult:
    evaluation_id: int
    title: str
    evaluation_date: str
    response_mode: str
    used_fts5: bool
    neutral_analysis_md: str
    styled_analysis_md: str | None
    final_output_md: str
    retrieved_chunks: list[dict[str, Any]]
    retrieved_notes: list[dict[str, Any]]
    llm_provider: str
    llm_model: str
    market_data: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AudioGenerationResult:
    evaluation_id: int
    audio_abs_path: Path
    audio_rel_path: str
    tts_script: str
    provider: str
    from_cache: bool


class OptionEvaluator:
    """Evalúa alternativas o consultas abiertas combinando datos reales (Yahoo Finance) + Cerebro de Gorka."""

    def __init__(
        self,
        repo: GorkiaRepository,
        config: AppConfig,
        finance_client: YahooFinanceClient | None = None,
    ) -> None:
        self.repo = repo
        self.config = config
        self.llm = LLMClient(config)
        self.finance = finance_client or YahooFinanceClient()

    def evaluate(
        self,
        *,
        title: str,
        decision_context: str,
        options: list[dict[str, str]],
        use_fts5: bool = True,
        extra_keywords: str = "",
        market_queries: str = "",
        auto_fetch_option_fundamentals: bool = False,
        evaluation_date: str | None = None,
        response_mode: str = "neutral",
        progress_cb: ProgressCallback | None = None,
    ) -> EvaluationResult:
        valid_options = [
            opt for opt in options if opt.get("name", "").strip() or opt.get("details", "").strip()
        ]
        clean_context = decision_context.strip()
        if not valid_options and not clean_context and not market_queries.strip():
            raise LLMError(
                "Escribe una pregunta o consulta para el Cerebro de Gorka (o añade opciones / tickers para evaluar)."
            )

        if not clean_context and market_queries.strip() and not valid_options:
            clean_context = (
                f"Analiza con el marco mental de Gorka la empresa o empresas indicadas "
                f"({market_queries.strip()}) a partir de sus fundamentales actuales en tiempo real."
            )

        manual = self.repo.get_criterion_manual_dict()
        has_manual = any(v.strip() for v in manual.values())
        eval_date = (evaluation_date or "").strip() or date.today().isoformat()

        # ---- PASO 0 (OPCIONAL): Obtener fundamentales objetivos en tiempo real desde Yahoo Finance ----
        queries_to_fetch = split_ticker_queries(market_queries)
        seen_q = {q.lower() for q in queries_to_fetch}
        if auto_fetch_option_fundamentals:
            for opt in valid_options:
                opt_name = opt.get("name", "").strip()
                # Evitar volver a pedir si la tarjeta ya tiene incrustados los datos de Yahoo o no es una empresa
                already_embedded = "[Datos Yahoo Finance en tiempo real" in (opt.get("details") or "")
                if opt_name and not already_embedded and not _is_non_asset_option(opt_name):
                    if opt_name.lower() not in seen_q:
                        seen_q.add(opt_name.lower())
                        queries_to_fetch.append(opt_name)

        fetched_fundamentals: list[CompanyFundamentals] = []
        if queries_to_fetch:
            if progress_cb:
                progress_cb(
                    f"Obteniendo fundamentales en tiempo real en Yahoo Finance ({', '.join(queries_to_fetch)})..."
                )
            fetched_fundamentals, _warnings = self.finance.fetch_multiple(queries_to_fetch)

        market_data_md = "\n\n".join(f.to_prompt_markdown() for f in fetched_fundamentals)
        market_data_dicts = [f.as_dict() for f in fetched_fundamentals]

        # ---- Búsqueda en SQLite FTS5 (enriquecida con nombres/tickers resueltos) ----
        bundle = RetrievalBundle(fts_query="", chunks=[], notes=[], portfolio_events=[])
        if use_fts5:
            if progress_cb:
                progress_cb("Buscando cadenas de razonamiento, cartera y fragmentos de Gorka en SQLite FTS5...")
            query_parts = [clean_context, extra_keywords, market_queries]
            for opt in valid_options:
                query_parts.append(opt.get("name", ""))
                query_parts.append(opt.get("details", ""))
            for fund in fetched_fundamentals:
                query_parts.append(fund.name)
                query_parts.append(fund.symbol)
                query_parts.append(fund.sector)
            full_query_text = "\n".join(p for p in query_parts if p.strip())
            bundle = retrieve_context(
                self.repo,
                full_query_text,
                top_k_chunks=self.config.fts_top_k_chunks,
                top_k_notes=self.config.fts_top_k_notes,
            )

        if not has_manual and not bundle.chunks and not bundle.notes and not bundle.portfolio_events:
            raise LLMError(
                "El Manual de Criterio está vacío y no se encontraron fuentes en SQLite.\n"
                "Importa y asimila al menos una fuente de Gorka o rellena el Manual antes de consultar."
            )

        # ---- PASO 1 (SIEMPRE): Análisis riguroso y frío en Modo Neutro ----
        if progress_cb:
            step_label = (
                "Paso 1/2: Ejecutando razonamiento neutro (Caja de Cristal)"
                if response_mode == "styled"
                else "Ejecutando razonamiento neutro (Caja de Cristal)"
            )
            progress_cb(f"{step_label} con {self.config.active_model(role='reasoning')}...")

        if valid_options:
            sys_prompt = NEUTRAL_EVALUATION_SYSTEM
            user_prompt = build_neutral_evaluation_prompt(
                decision_context=clean_context,
                evaluation_date=eval_date,
                options=valid_options,
                manual=manual,
                retrieved_context_text=bundle.format_for_prompt(),
                used_fts5=use_fts5,
                market_data_markdown=market_data_md,
            )
        else:
            sys_prompt = OPEN_CONSULTATION_SYSTEM
            user_prompt = build_open_consultation_prompt(
                question_or_context=clean_context,
                evaluation_date=eval_date,
                manual=manual,
                retrieved_context_text=bundle.format_for_prompt(),
                used_fts5=use_fts5,
                market_data_markdown=market_data_md,
            )

        resp_step1 = self.llm.complete(
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            role="reasoning",
            temperature=self.config.llm_temperature,
        )

        neutral_md = resp_step1.text.strip()
        styled_md: str | None = None
        final_md = neutral_md
        effective_mode = "neutral"

        # ---- PASO 2 (OPCIONAL): Reescritura de estilo preservando intacto el criterio ----
        if response_mode == "styled":
            style = self.repo.get_style_profile()
            if progress_cb:
                progress_cb(
                    "Paso 2/2: Reescribiendo explicación con la Ficha de Estilo (sin alterar veredicto ni citas)..."
                )
            rewrite_prompt = build_style_rewrite_prompt(
                neutral_analysis_md=neutral_md,
                expression_patterns=style.get("expression_patterns", ""),
                few_shot_examples=style.get("examples", []),
            )
            resp_step2 = self.llm.complete(
                system_prompt=STYLE_REWRITE_SYSTEM,
                user_prompt=rewrite_prompt,
                role="reasoning",
                temperature=min(0.55, max(0.3, self.config.llm_temperature + 0.15)),
            )
            styled_md = resp_step2.text.strip()
            final_md = styled_md
            effective_mode = "styled"

        if title.strip():
            auto_title = title.strip()
        elif valid_options:
            auto_title = " vs ".join(
                opt.get("name", "").strip() or opt.get("label", "") for opt in valid_options[:3]
            )
        else:
            first_line = clean_context.splitlines()[0].strip()
            auto_title = (first_line[:68] + "...") if len(first_line) > 68 else first_line

        eval_id = self.repo.save_evaluation(
            title=auto_title,
            decision_context=clean_context,
            evaluation_date=eval_date,
            options=valid_options,
            response_mode=effective_mode,
            used_fts5=use_fts5,
            retrieved_chunks=bundle.chunks_as_dicts(),
            retrieved_notes=bundle.notes_as_dicts(),
            manual_snapshot=manual,
            neutral_analysis_md=neutral_md,
            styled_analysis_md=styled_md,
            final_output_md=final_md,
            llm_provider=resp_step1.provider,
            llm_model=resp_step1.model,
            market_data=market_data_dicts,
        )

        return EvaluationResult(
            evaluation_id=eval_id,
            title=auto_title,
            evaluation_date=eval_date,
            response_mode=effective_mode,
            used_fts5=use_fts5,
            neutral_analysis_md=neutral_md,
            styled_analysis_md=styled_md,
            final_output_md=final_md,
            retrieved_chunks=bundle.chunks_as_dicts(),
            retrieved_notes=bundle.notes_as_dicts(),
            llm_provider=resp_step1.provider,
            llm_model=resp_step1.model,
            market_data=market_data_dicts,
        )

    def synthesize_evaluation_audio(
        self,
        evaluation_id: int,
        *,
        force_regenerate: bool = False,
        progress_cb: ProgressCallback | None = None,
    ) -> AudioGenerationResult:
        """Genera (o recupera de caché portable) el audio MP3 de una evaluación."""
        record = self.repo.get_evaluation(evaluation_id)
        if not record:
            raise LLMError(f"No se encontró la evaluación #{evaluation_id}.")

        # Reutilizar audio cacheado portable si existe
        existing_rel = (record.get("audio_rel_path") or "").strip()
        if existing_rel and not force_regenerate:
            abs_candidate = get_base_dir() / existing_rel
            if abs_candidate.exists() and abs_candidate.stat().st_size > 100:
                return AudioGenerationResult(
                    evaluation_id=evaluation_id,
                    audio_abs_path=abs_candidate,
                    audio_rel_path=existing_rel,
                    tts_script=record.get("tts_script") or "",
                    provider=self.config.tts_provider,
                    from_cache=True,
                )

        report_md = record.get("final_output_md", "").strip()
        if not report_md:
            raise LLMError("La evaluación no tiene texto para locutar.")

        # Paso previo opcional: crear resumen locutable limpio sin tablas Markdown
        if self.config.tts_use_spoken_summary and self.config.is_llm_configured():
            if progress_cb:
                progress_cb("Preparando resumen locutable limpio (sin tablas Markdown)...")
            style = self.repo.get_style_profile()
            spoken_resp = self.llm.complete(
                system_prompt=SPOKEN_SUMMARY_SYSTEM,
                user_prompt=build_spoken_summary_prompt(
                    report_md, style.get("expression_patterns", "")
                ),
                role="extraction",
                temperature=0.25,
                max_output_tokens=900,
            )
            script = spoken_resp.text.strip()
        else:
            script = strip_markdown_for_tts(report_md)[:3500]

        provider_label = (
            f"Microsoft Neural ({self.config.edge_tts_voice})"
            if self.config.tts_provider == "edge_tts"
            else self.config.tts_provider
        )
        if progress_cb:
            progress_cb(f"Generando audio MP3 mediante {provider_label}...")

        tts_client = TTSClient(self.config)
        audio_dir = get_audio_cache_dir(create=True)
        dest_path = audio_dir / f"eval_{evaluation_id}.mp3"
        tts_res = tts_client.synthesize_to_file(script, dest_path)

        rel_path = f"audio_cache/{dest_path.name}"
        self.repo.update_evaluation_audio(
            evaluation_id,
            tts_script=script,
            audio_rel_path=rel_path,
        )

        return AudioGenerationResult(
            evaluation_id=evaluation_id,
            audio_abs_path=dest_path,
            audio_rel_path=rel_path,
            tts_script=script,
            provider=tts_res.provider,
            from_cache=False,
        )
