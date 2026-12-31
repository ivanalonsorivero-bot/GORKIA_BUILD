"""Exportación de evaluaciones a Markdown (.md) limpio, incluyendo fundamentales Yahoo, Paso 1 neutro y citas."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.services.finance_client import CompanyFundamentals


def build_evaluation_markdown(evaluation: dict[str, Any]) -> str:
    """Construye un documento Markdown completo y autocontenido para exportar."""
    lines: list[str] = []
    lines.append(f"# GorkIA — {evaluation.get('title', 'Evaluación')}")
    lines.append("")
    lines.append(f"- **Fecha de evaluación:** {evaluation.get('evaluation_date') or evaluation.get('created_at', '')}")
    lines.append(f"- **Modo de respuesta:** {evaluation.get('response_mode', 'neutral')}")
    lines.append(
        f"- **Motor IA:** {evaluation.get('llm_provider', '')} (`{evaluation.get('llm_model', '')}`)"
    )
    lines.append(
        f"- **Búsqueda en fuentes (FTS5):** {'Activada' if evaluation.get('used_fts5') else 'Desactivada (solo Manual)'}"
    )
    lines.append("")
    lines.append("## Consulta / Contexto")
    lines.append("")
    lines.append(evaluation.get("decision_context", "").strip() or "_Sin contexto especificado._")
    lines.append("")
    opts = evaluation.get("options") or []
    if opts:
        lines.append("## Opciones evaluadas")
        lines.append("")
        for opt in opts:
            label = opt.get("label", "Opción")
            name = opt.get("name", "")
            details = opt.get("details", "").strip()
            lines.append(f"### {label}: {name}")
            if details:
                lines.append("")
                lines.append(details)
            lines.append("")

    market_data = evaluation.get("market_data") or []
    if market_data:
        lines.append("## Datos fundamentales objetivos en tiempo real (Yahoo Finance)")
        lines.append("")
        for md_item in market_data:
            if isinstance(md_item, dict):
                lines.append(CompanyFundamentals.from_dict(md_item).to_prompt_markdown())
                lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("## Informe de evaluación")
    lines.append("")
    lines.append(evaluation.get("final_output_md", "").strip())
    lines.append("")

    # Si fue Modo Estilo, incluir también el Paso 1 Neutro para auditoría "caja de cristal"
    if evaluation.get("response_mode") == "styled" and evaluation.get("neutral_analysis_md"):
        lines.append("---")
        lines.append("")
        lines.append("## Auditoría: Análisis Neutro original (Paso 1 sin estilo)")
        lines.append("")
        lines.append(evaluation.get("neutral_analysis_md", "").strip())
        lines.append("")

    notes = evaluation.get("retrieved_notes") or []
    chunks = evaluation.get("retrieved_chunks") or []
    if notes or chunks:
        lines.append("---")
        lines.append("")
        lines.append("## Apéndice: Trazabilidad (Notas cognitivas y Fuentes consultadas)")
        lines.append("")
        if notes:
            lines.append("### Notas cognitivas recuperadas")
            for n in notes:
                fecha = n.get("context_date") or n.get("source_date") or "Sin fecha"
                chain = f" | *Cadena causal:* {n['reasoning_chain']}" if n.get("reasoning_chain") else ""
                lines.append(
                    f"- **[Nota #{n.get('note_id')} · {n.get('note_type')}]** {n.get('title')} "
                    f"— {n.get('abstract_rule')}{chain} *(Fuente #{n.get('source_id')}: {n.get('source_title')}, {fecha})*"
                )
            lines.append("")
        if chunks:
            lines.append("### Fragmentos literales recuperados")
            for c in chunks:
                fecha = c.get("source_date") or "Sin fecha"
                snippet = str(c.get("content", "")).replace("\n", " ")[:240]
                lines.append(
                    f"- **[Fuente #{c.get('source_id')} · Frag. {int(c.get('chunk_index', 0)) + 1}]** "
                    f"*{c.get('source_title')}* ({c.get('origin_tag', '')}, {fecha}): \"{snippet}...\""
                )
            lines.append("")

    return "\n".join(lines).strip() + "\n"


def export_evaluation_to_file(evaluation: dict[str, Any], destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = build_evaluation_markdown(evaluation)
    destination.write_text(content, encoding="utf-8")
    return destination
