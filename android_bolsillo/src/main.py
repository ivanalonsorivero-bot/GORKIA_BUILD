"""GorkIA Bolsillo (Android / Móvil) — Versión ligera de SOLO CONSULTA con Yahoo Finance en tiempo real.

Características:
- 100% solo lectura respecto a Google Drive: importa una copia local de criterio_y_datos.db y config.json
  usando el selector nativo de archivos de Android (donde aparece Google Drive directamente).
- Cero escritura de fuentes ni voz TTS: ligero, rápido e imposible de generar conflictos en Drive.
- Consulta activos en tiempo real con Yahoo Finance + aplica el Cerebro entrenado de Gorka.
"""

from __future__ import annotations

import asyncio
from datetime import date
import os
from pathlib import Path
import shutil
import sqlite3
import sys

# Configurar almacenamiento local aislado ANTES de importar src.paths
_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent
if not (_HERE / "src").exists() and (_REPO_ROOT / "src").exists():
    sys.path.insert(0, str(_REPO_ROOT))

if not os.environ.get("GORKIA_BASE_DIR"):
    _flet_storage = os.environ.get("FLET_APP_STORAGE_DATA", "").strip()
    if _flet_storage:
        os.environ["GORKIA_BASE_DIR"] = _flet_storage
    else:
        # En previsualización local de escritorio usamos carpeta separada para no tocar nunca Drive
        _preview_dir = Path.home() / ".gorkia_bolsillo"
        _preview_dir.mkdir(parents=True, exist_ok=True)
        os.environ["GORKIA_BASE_DIR"] = str(_preview_dir)

import flet as ft  # noqa: E402

from src.config import AppConfig, load_config, save_config  # noqa: E402
from src.core.evaluator import EvaluationResult, OptionEvaluator  # noqa: E402
from src.database.repositories import GorkiaRepository  # noqa: E402
from src.paths import get_base_dir, get_config_path, get_db_path  # noqa: E402
from src.services.finance_client import (  # noqa: E402
    CompanyFundamentals,
    YahooFinanceClient,
    split_ticker_queries,
)
from src.services.llm_client import LLMClient  # noqa: E402

ACTION_LABELS_ES = {
    "buy": "Compra",
    "add": "Ampliación",
    "hold": "Mantiene",
    "trim": "Reducción",
    "sell": "Venta",
    "rotate": "Rotación",
    "watchlist": "En radar",
}

DEFAULT_MODEL_BY_PROVIDER = {
    "gemini": "gemini-3.5-flash-lite",
    "openrouter": "openrouter/free",
    "anthropic": "claude-sonnet-4-20250514",
}


def validate_sqlite_gorkia_db(candidate_path: Path) -> tuple[int, int]:
    """Verifica que un archivo sea un SQLite válido de GorkIA y devuelve (n_fuentes, n_notas)."""
    conn = sqlite3.connect(f"file:{candidate_path}?mode=ro", uri=True)
    try:
        tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "sources" not in tables or "criterion_manual" not in tables:
            raise ValueError("El archivo seleccionado no parece ser un criterio_y_datos.db de GorkIA.")
        n_sources = int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
        n_notes = (
            int(conn.execute("SELECT COUNT(*) FROM knowledge_notes WHERE status='assimilated'").fetchone()[0])
            if "knowledge_notes" in tables
            else 0
        )
        return n_sources, n_notes
    finally:
        conn.close()


def build_trace_markdown(result: EvaluationResult) -> str:
    """Construye la vista móvil de Datos Yahoo Finance + citas recuperadas de Gorka."""
    parts: list[str] = []
    if result.market_data:
        parts.append("## Datos en tiempo real (Yahoo Finance)")
        for item in result.market_data:
            if isinstance(item, dict):
                parts.append(CompanyFundamentals.from_dict(item).to_prompt_markdown())
    else:
        parts.append("_(No se solicitaron o no se encontraron tickers concretos en Yahoo Finance.)_")

    parts.append(f"## Notas de Gorka aplicadas ({len(result.retrieved_notes)})")
    if result.retrieved_notes:
        for n in result.retrieved_notes:
            fecha = n.get("context_date") or n.get("source_date") or "Sin fecha"
            chain = f"\n  - *Cadena causal:* {n['reasoning_chain']}" if n.get("reasoning_chain") else ""
            parts.append(
                f"- **[Nota #{n.get('note_id')} · {n.get('note_type')}] {n.get('title')}** "
                f"*(Fuente #{n.get('source_id')}, {fecha})*\n  - {n.get('abstract_rule')}{chain}"
            )
    else:
        parts.append("_(Sin notas adicionales recuperadas por FTS5.)_")

    if result.retrieved_chunks:
        parts.append(f"## Fragmentos literales ({len(result.retrieved_chunks)})")
        for c in result.retrieved_chunks[:6]:
            fecha = c.get("source_date") or "Sin fecha"
            snippet = str(c.get("content", "")).replace("\n", " ")[:240]
            parts.append(
                f"- **[Fuente #{c.get('source_id')}] {c.get('source_title')} ({fecha}):** \"{snippet}...\""
            )
    return "\n\n".join(parts)


def main(page: ft.Page) -> None:
    page.title = "GorkIA Bolsillo"
    page.padding = 0

    config: AppConfig = load_config()
    repo = GorkiaRepository()

    page.theme_mode = ft.ThemeMode.DARK if config.theme == "dark" else ft.ThemeMode.LIGHT

    file_picker = ft.FilePicker()
    page.services.append(file_picker)

    # Estado en memoria de la última respuesta
    last_report_md = {"report": "", "trace": "", "active_view": "report"}

    def notify(msg: str, error: bool = False) -> None:
        sb = ft.SnackBar(
            content=ft.Text(msg),
            bgcolor=ft.Colors.RED_800 if error else None,
        )
        page.show_dialog(sb)

    # ==================================================================
    # Cabecera compacta de estado
    # ==================================================================
    lbl_brain_status = ft.Text(size=12, weight=ft.FontWeight.W_500)
    lbl_ai_status = ft.Text(size=11, color=ft.Colors.GREY_400)

    def refresh_status_banner() -> dict:
        stats = repo.get_dashboard_stats()
        manual = repo.get_criterion_manual_dict()
        has_manual = any(v.strip() for v in manual.values())
        if stats["sources_total"] == 0 and not has_manual:
            lbl_brain_status.value = "Cerebro vacío — Carga tu criterio_y_datos.db en 'Datos / IA'"
            lbl_brain_status.color = ft.Colors.AMBER_400
        else:
            lbl_brain_status.value = (
                f"Cerebro: {stats['sources_total']} fuentes · "
                f"{stats['notes_assimilated']} notas · "
                f"{stats['portfolio_events_total']} mov. cartera"
            )
            lbl_brain_status.color = ft.Colors.GREEN_400

        if config.is_llm_configured():
            lbl_ai_status.value = f"IA lista: {config.llm_provider} · {config.active_model('reasoning')}"
        else:
            lbl_ai_status.value = "Falta API Key de IA (configúrala en 'Datos / IA')"
        return stats

    # ==================================================================
    # PESTAÑA 1: CONSULTAR ACTIVOS (YAHOO FINANCE + CEREBRO GORKA)
    # ==================================================================
    tf_tickers = ft.TextField(
        label="Empresa(s) o ticker(s) — Yahoo Finance hoy",
        hint_text="Ej.: Novo Nordisk, Enagás, PEP, ITX.MC",
        prefix_icon=ft.Icons.TRENDING_UP,
        border_radius=10,
    )
    sw_auto_yahoo = ft.Switch(label="Datos reales Yahoo", value=True)

    tf_question = ft.TextField(
        label="Tu consulta para el Cerebro de Gorka",
        hint_text="Opcional si pusiste empresa arriba (ej.: ¿Compraría a estos precios o esperaría?)",
        multiline=True,
        min_lines=2,
        max_lines=4,
        border_radius=10,
    )

    progress_ring = ft.ProgressBar(visible=False)
    lbl_progress = ft.Text("", size=12, italic=True, visible=False)

    md_output = ft.Markdown(
        value="_Escribe arriba una empresa (o cualquier pregunta sobre su filosofía) y pulsa **Consultar a GorkIA**._",
        selectable=True,
        extension_set=ft.MarkdownExtensionSet.GITHUB_WEB,
    )

    def _update_result_markdown() -> None:
        if last_report_md["active_view"] == "trace":
            md_output.value = last_report_md["trace"] or "_Sin datos adicionales._"
        else:
            md_output.value = last_report_md["report"] or "_Sin informe todavía._"
        page.update()

    def on_switch_result_view(view_name: str) -> None:
        last_report_md["active_view"] = view_name
        btn_view_report.style = ft.ButtonStyle(
            bgcolor=ft.Colors.BLUE_700 if view_name == "report" else None,
            color=ft.Colors.WHITE if view_name == "report" else None,
        )
        btn_view_trace.style = ft.ButtonStyle(
            bgcolor=ft.Colors.BLUE_700 if view_name == "trace" else None,
            color=ft.Colors.WHITE if view_name == "trace" else None,
        )
        _update_result_markdown()

    btn_view_report = ft.OutlinedButton(
        "Informe GorkIA",
        icon=ft.Icons.ARTICLE,
        expand=True,
        on_click=lambda _: on_switch_result_view("report"),
    )
    btn_view_trace = ft.OutlinedButton(
        "Datos Yahoo y Citas",
        icon=ft.Icons.ANALYTICS,
        expand=True,
        on_click=lambda _: on_switch_result_view("trace"),
    )
    result_switcher_row = ft.Row([btn_view_report, btn_view_trace], visible=False)

    def set_busy(busy: bool, text: str = "") -> None:
        progress_ring.visible = busy
        lbl_progress.visible = busy
        lbl_progress.value = text
        btn_consult.disabled = busy
        btn_yahoo_only.disabled = busy
        page.update()

    async def on_only_yahoo(_e=None) -> None:
        queries = split_ticker_queries(tf_tickers.value or "")
        if not queries:
            notify("Escribe primero una empresa o ticker (ej.: Enagás, Novo Nordisk, PEP).", error=True)
            return

        set_busy(True, f"Consultando Yahoo Finance ({', '.join(queries)})...")
        try:
            yf = YahooFinanceClient()
            funds, warnings = await asyncio.to_thread(yf.fetch_multiple, queries)
            if not funds:
                msg = "\n".join(warnings) if warnings else "No se encontraron datos en Yahoo Finance."
                notify(msg, error=True)
                return

            blocks = ["# Radiografía en tiempo real (Yahoo Finance)"]
            for f in funds:
                blocks.append(f.to_prompt_markdown())
            if warnings:
                blocks.append("## Avisos\n" + "\n".join(f"- {w}" for w in warnings))

            md_txt = "\n\n".join(blocks)
            last_report_md["report"] = md_txt
            last_report_md["trace"] = md_txt
            result_switcher_row.visible = False
            md_output.value = md_txt
        except Exception as exc:  # noqa: BLE001
            notify(str(exc), error=True)
        finally:
            set_busy(False)

    async def on_consult(_e=None) -> None:
        nonlocal config
        if not config.is_llm_configured():
            notify("Configura o importa primero tu API Key en la pestaña 'Datos / IA'.", error=True)
            nav_bar.selected_index = 2
            switch_tab(2)
            return

        tickers_raw = (tf_tickers.value or "").strip() if sw_auto_yahoo.value else ""
        question_raw = (tf_question.value or "").strip()
        if not tickers_raw and not (tf_tickers.value or "").strip() and not question_raw:
            notify("Escribe una empresa/ticker o una pregunta para Gorka.", error=True)
            return

        if not question_raw and (tf_tickers.value or "").strip():
            question_raw = (
                f"Analiza con el criterio y marco mental de Gorka la empresa "
                f"{(tf_tickers.value or '').strip()} a día de hoy: calidad del negocio, cobertura real del "
                f"dividendo por FCF, deuda, valoración actual y qué haría Gorka hoy."
            )

        set_busy(True, "Consultando Yahoo Finance y el Cerebro de Gorka...")

        def _run_eval_sync() -> EvaluationResult:
            evaluator = OptionEvaluator(repo, config)
            return evaluator.evaluate(
                title="",
                decision_context=question_raw,
                options=[],
                use_fts5=True,
                market_queries=tickers_raw,
                auto_fetch_option_fundamentals=False,
                evaluation_date=date.today().isoformat(),
                response_mode="neutral",
            )

        try:
            res = await asyncio.to_thread(_run_eval_sync)
            last_report_md["report"] = res.final_output_md
            last_report_md["trace"] = build_trace_markdown(res)
            result_switcher_row.visible = True
            on_switch_result_view("report")
        except Exception as exc:  # noqa: BLE001
            notify(str(exc), error=True)
        finally:
            set_busy(False)

    def on_clear(_e=None) -> None:
        tf_tickers.value = ""
        tf_question.value = ""
        last_report_md["report"] = ""
        last_report_md["trace"] = ""
        result_switcher_row.visible = False
        md_output.value = "_Escribe arriba una empresa o consulta y pulsa **Consultar a GorkIA**._"
        page.update()

    btn_yahoo_only = ft.OutlinedButton(
        "Solo Yahoo",
        icon=ft.Icons.QUERY_STATS,
        on_click=on_only_yahoo,
    )
    btn_consult = ft.FilledButton(
        "Consultar a GorkIA",
        icon=ft.Icons.PSYCHOLOGY,
        expand=True,
        height=46,
        on_click=on_consult,
    )
    btn_clear = ft.IconButton(
        icon=ft.Icons.DELETE_SWEEP_OUTLINED,
        tooltip="Limpiar pantalla",
        on_click=on_clear,
    )

    consult_view = ft.ListView(
        expand=True,
        spacing=10,
        padding=14,
        controls=[
            ft.Container(
                padding=10,
                border_radius=10,
                bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.BLUE_400),
                content=ft.Column([lbl_brain_status, lbl_ai_status], spacing=2),
            ),
            tf_tickers,
            ft.Row(
                [sw_auto_yahoo, btn_yahoo_only],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            ),
            tf_question,
            ft.Row([btn_consult, btn_clear]),
            progress_ring,
            lbl_progress,
            result_switcher_row,
            ft.Container(
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.with_opacity(0.2, ft.Colors.GREY_500)),
                content=md_output,
            ),
        ],
    )

    # ==================================================================
    # PESTAÑA 2: CEREBRO Y CARTERA (LECTURA RÁPIDA EN EL MÓVIL)
    # ==================================================================
    tf_brain_search = ft.TextField(
        label="Filtrar notas o movimientos de cartera",
        hint_text="Ej.: deuda, REIT, Novo Nordisk, rotación...",
        prefix_icon=ft.Icons.SEARCH,
        border_radius=10,
    )
    md_brain_reader = ft.Markdown(
        value="",
        selectable=True,
        extension_set=ft.MarkdownExtensionSet.GITHUB_WEB,
    )
    brain_mode = {"tab": "manual"}

    def render_brain_reader() -> None:
        needle = (tf_brain_search.value or "").strip()
        if brain_mode["tab"] == "manual":
            sections = repo.get_criterion_manual()
            blocks = ["# Manual de Criterio de Gorka"]
            for sec in sections:
                body = (sec.get("content") or "").strip() or "_(Sección aún vacía)_"
                if needle and needle.lower() not in body.lower() and needle.lower() not in sec["title"].lower():
                    continue
                blocks.append(f"## {sec['title']}\n\n{body}")
            md_brain_reader.value = "\n\n---\n\n".join(blocks)
        elif brain_mode["tab"] == "portfolio":
            events = repo.list_portfolio_events(status_filter="assimilated", search_text=needle)
            blocks = [f"# Cartera y Movimientos de Gorka ({len(events)})"]
            if not events:
                blocks.append("_(No hay movimientos registrados con ese filtro.)_")
            for ev in events[:60]:
                act = ACTION_LABELS_ES.get(ev.get("action_type", ""), ev.get("action_type", ""))
                fecha = ev.get("event_date") or ev.get("source_date") or "Sin fecha"
                pair = f" · Contraparte: *{ev['paired_asset']}*" if ev.get("paired_asset") else ""
                cond = f"\n  - *Condiciones:* {ev['conditions_or_price']}" if ev.get("conditions_or_price") else ""
                blocks.append(
                    f"- **{ev.get('asset_name')}** — `{act}` ({fecha}){pair}\n"
                    f"  - *Motivo:* {ev.get('rationale') or 'Sin detalle'}{cond}"
                )
            md_brain_reader.value = "\n\n".join(blocks)
        else:
            notes = repo.list_knowledge_notes(status_filter="assimilated", search_text=needle)
            blocks = [f"# Notas Cognitivas ({len(notes)})"]
            if not notes:
                blocks.append("_(No hay notas con ese filtro.)_")
            for n in notes[:50]:
                fecha = n.get("context_date") or n.get("source_date") or "Sin fecha"
                chain = f"\n  - *Cadena causal:* {n['reasoning_chain']}" if n.get("reasoning_chain") else ""
                blocks.append(
                    f"- **[{n.get('note_type')}] {n.get('title')}** *({fecha})*\n"
                    f"  - {n.get('abstract_rule')}{chain}"
                )
            md_brain_reader.value = "\n\n".join(blocks)
        page.update()

    def set_brain_subtab(name: str) -> None:
        brain_mode["tab"] = name
        render_brain_reader()

    tf_brain_search.on_change = lambda _: render_brain_reader()

    brain_view = ft.ListView(
        expand=True,
        spacing=10,
        padding=14,
        visible=False,
        controls=[
            ft.Row(
                [
                    ft.OutlinedButton("Manual", expand=True, on_click=lambda _: set_brain_subtab("manual")),
                    ft.OutlinedButton("Cartera", expand=True, on_click=lambda _: set_brain_subtab("portfolio")),
                    ft.OutlinedButton("Notas", expand=True, on_click=lambda _: set_brain_subtab("notes")),
                ]
            ),
            tf_brain_search,
            ft.Container(
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.with_opacity(0.2, ft.Colors.GREY_500)),
                content=md_brain_reader,
            ),
        ],
    )

    # ==================================================================
    # PESTAÑA 3: DATOS (IMPORTAR DESDE GOOGLE DRIVE) Y CONFIGURACIÓN IA
    # ==================================================================
    lbl_db_summary = ft.Text("", size=13)

    def refresh_db_summary_card() -> None:
        stats = refresh_status_banner()
        db_file = get_db_path()
        size_kb = (db_file.stat().st_size / 1024.0) if db_file.exists() else 0.0
        lbl_db_summary.value = (
            f"Fuentes cargadas: {stats['sources_total']} · Notas: {stats['notes_assimilated']} · "
            f"Cartera: {stats['portfolio_events_total']}\n"
            f"Copia local en móvil: {size_kb:,.0f} KB (modo solo lectura respecto a tu Drive)"
        )

    async def on_pick_db_from_drive(_e=None) -> None:
        files = await file_picker.pick_files(
            dialog_title="Selecciona criterio_y_datos.db desde Google Drive",
            allow_multiple=False,
            with_data=True,
        )
        if not files:
            return
        picked = files[0]
        tmp_dest = get_base_dir() / "import_candidate.db"
        try:
            if picked.path and Path(picked.path).exists():
                shutil.copy2(picked.path, tmp_dest)
            elif picked.bytes:
                tmp_dest.write_bytes(picked.bytes)
            else:
                notify("Android no entregó el contenido del archivo. Inténtalo de nuevo.", error=True)
                return

            n_src, n_notes = await asyncio.to_thread(validate_sqlite_gorkia_db, tmp_dest)
            final_db = get_db_path()
            os.replace(tmp_dest, final_db)
            # Ejecutar init/migración por si venía de versión previa
            nonlocal repo
            repo = GorkiaRepository(final_db)
            refresh_db_summary_card()
            render_brain_reader()
            page.update()
            notify(f"Cerebro actualizado: {n_src} fuentes y {n_notes} notas listas en tu móvil.")
        except Exception as exc:  # noqa: BLE001
            tmp_dest.unlink(missing_ok=True)
            notify(f"Archivo inválido: {exc}", error=True)

    dd_provider = ft.Dropdown(
        label="Proveedor de IA",
        value=config.llm_provider if config.llm_provider in DEFAULT_MODEL_BY_PROVIDER else "gemini",
        options=[
            ft.DropdownOption(key="gemini", text="Google Gemini (Recomendado)"),
            ft.DropdownOption(key="openrouter", text="OpenRouter"),
            ft.DropdownOption(key="anthropic", text="Anthropic Claude"),
        ],
    )
    tf_model = ft.TextField(
        label="Modelo",
        value=config.active_model("reasoning"),
        border_radius=10,
    )
    tf_api_key = ft.TextField(
        label="API Key principal",
        value=config.active_api_key("reasoning"),
        password=True,
        can_reveal_password=True,
        border_radius=10,
    )
    tf_api_key2 = ft.TextField(
        label="API Key 2 de respaldo (opcional)",
        value=(
            config.gemini_api_key_backup
            if config.llm_provider == "gemini"
            else (
                config.openrouter_api_key_backup
                if config.llm_provider == "openrouter"
                else config.anthropic_api_key_backup
            )
        ),
        password=True,
        can_reveal_password=True,
        border_radius=10,
    )

    def sync_fields_from_config() -> None:
        prov = config.llm_provider if config.llm_provider in DEFAULT_MODEL_BY_PROVIDER else "gemini"
        dd_provider.value = prov
        if prov == "openrouter":
            tf_model.value = config.openrouter_model or DEFAULT_MODEL_BY_PROVIDER["openrouter"]
            tf_api_key.value = config.openrouter_api_key
            tf_api_key2.value = config.openrouter_api_key_backup
        elif prov == "anthropic":
            tf_model.value = config.anthropic_model or DEFAULT_MODEL_BY_PROVIDER["anthropic"]
            tf_api_key.value = config.anthropic_api_key
            tf_api_key2.value = config.anthropic_api_key_backup
        else:
            tf_model.value = config.gemini_model or DEFAULT_MODEL_BY_PROVIDER["gemini"]
            tf_api_key.value = config.gemini_api_key
            tf_api_key2.value = config.gemini_api_key_backup

    def on_provider_select(_e=None) -> None:
        prov = dd_provider.value or "gemini"
        if prov == "openrouter":
            tf_model.value = config.openrouter_model or DEFAULT_MODEL_BY_PROVIDER["openrouter"]
            tf_api_key.value = config.openrouter_api_key
            tf_api_key2.value = config.openrouter_api_key_backup
        elif prov == "anthropic":
            tf_model.value = config.anthropic_model or DEFAULT_MODEL_BY_PROVIDER["anthropic"]
            tf_api_key.value = config.anthropic_api_key
            tf_api_key2.value = config.anthropic_api_key_backup
        else:
            tf_model.value = config.gemini_model or DEFAULT_MODEL_BY_PROVIDER["gemini"]
            tf_api_key.value = config.gemini_api_key
            tf_api_key2.value = config.gemini_api_key_backup
        page.update()

    dd_provider.on_select = on_provider_select

    def apply_ui_to_config() -> None:
        prov = dd_provider.value or "gemini"
        config.llm_provider = prov
        k1 = (tf_api_key.value or "").strip()
        k2 = (tf_api_key2.value or "").strip()
        mdl = (tf_model.value or "").strip() or DEFAULT_MODEL_BY_PROVIDER.get(prov, "gemini-3.5-flash-lite")
        if prov == "openrouter":
            config.openrouter_api_key = k1
            config.openrouter_api_key_backup = k2
            config.openrouter_model = mdl
        elif prov == "anthropic":
            config.anthropic_api_key = k1
            config.anthropic_api_key_backup = k2
            config.anthropic_model = mdl
        else:
            config.gemini_api_key = k1
            config.gemini_api_key_backup = k2
            config.gemini_model = mdl

    def on_save_settings(_e=None) -> None:
        apply_ui_to_config()
        save_config(config)
        refresh_status_banner()
        page.update()
        notify("Configuración guardada en el teléfono.")

    async def on_test_ai(_e=None) -> None:
        apply_ui_to_config()
        save_config(config)
        refresh_status_banner()
        page.update()
        try:
            client = LLMClient(config)
            msg = await asyncio.to_thread(client.test_connection)
            notify(msg)
        except Exception as exc:  # noqa: BLE001
            notify(str(exc), error=True)

    async def on_pick_config_from_drive(_e=None) -> None:
        nonlocal config
        files = await file_picker.pick_files(
            dialog_title="Selecciona config.json desde tu carpeta GORKIA de Google Drive",
            allow_multiple=False,
            with_data=True,
        )
        if not files:
            return
        picked = files[0]
        tmp_cfg = get_base_dir() / "import_config_candidate.json"
        try:
            if picked.path and Path(picked.path).exists():
                shutil.copy2(picked.path, tmp_cfg)
            elif picked.bytes:
                tmp_cfg.write_bytes(picked.bytes)
            else:
                notify("No se pudo leer config.json.", error=True)
                return

            imported = load_config(tmp_cfg)
            save_config(imported, get_config_path())
            tmp_cfg.unlink(missing_ok=True)
            config = load_config()
            sync_fields_from_config()
            page.theme_mode = ft.ThemeMode.DARK if config.theme == "dark" else ft.ThemeMode.LIGHT
            sw_dark.value = config.theme == "dark"
            refresh_status_banner()
            page.update()
            notify("API Keys y ajustes importados desde config.json correctamente.")
        except Exception as exc:  # noqa: BLE001
            tmp_cfg.unlink(missing_ok=True)
            notify(f"No se pudo importar config.json: {exc}", error=True)

    def on_toggle_theme(_e=None) -> None:
        config.theme = "dark" if sw_dark.value else "light"
        page.theme_mode = ft.ThemeMode.DARK if sw_dark.value else ft.ThemeMode.LIGHT
        save_config(config)
        page.update()

    sw_dark = ft.Switch(
        label="Modo Oscuro",
        value=(config.theme == "dark"),
        on_change=on_toggle_theme,
    )

    settings_view = ft.ListView(
        expand=True,
        spacing=12,
        padding=14,
        visible=False,
        controls=[
            ft.Container(
                padding=14,
                border_radius=12,
                border=ft.border.all(1, ft.Colors.with_opacity(0.25, ft.Colors.BLUE_400)),
                content=ft.Column(
                    [
                        ft.Text("1. Base de Conocimiento (Solo lectura)", size=16, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "Pulsa el botón y elige 'criterio_y_datos.db' desde Google Drive en el menú de Android. "
                            "Se guarda una copia local en tu móvil sin bloquear ni modificar tu Google Drive.",
                            size=12,
                        ),
                        lbl_db_summary,
                        ft.FilledButton(
                            "Cargar criterio_y_datos.db desde Drive",
                            icon=ft.Icons.CLOUD_DOWNLOAD,
                            on_click=on_pick_db_from_drive,
                        ),
                    ],
                    spacing=8,
                ),
            ),
            ft.Container(
                padding=14,
                border_radius=12,
                border=ft.border.all(1, ft.Colors.with_opacity(0.25, ft.Colors.GREY_500)),
                content=ft.Column(
                    [
                        ft.Text("2. API de IA (Gemini / OpenRouter / Claude)", size=16, weight=ft.FontWeight.BOLD),
                        ft.OutlinedButton(
                            "Importar config.json desde Drive (sin teclear claves)",
                            icon=ft.Icons.KEY,
                            on_click=on_pick_config_from_drive,
                        ),
                        dd_provider,
                        tf_model,
                        tf_api_key,
                        tf_api_key2,
                        ft.Row(
                            [
                                ft.FilledButton("Guardar ajustes", icon=ft.Icons.SAVE, on_click=on_save_settings),
                                ft.OutlinedButton("Probar IA", icon=ft.Icons.CHECK_CIRCLE_OUTLINE, on_click=on_test_ai),
                            ]
                        ),
                    ],
                    spacing=10,
                ),
            ),
            ft.Container(
                padding=14,
                border_radius=12,
                border=ft.border.all(1, ft.Colors.with_opacity(0.2, ft.Colors.GREY_500)),
                content=sw_dark,
            ),
        ],
    )

    # ==================================================================
    # Barra inferior Material 3 para navegación con el pulgar
    # ==================================================================
    def switch_tab(idx: int) -> None:
        consult_view.visible = idx == 0
        brain_view.visible = idx == 1
        settings_view.visible = idx == 2
        if idx == 1:
            render_brain_reader()
        elif idx == 2:
            refresh_db_summary_card()
        page.update()

    nav_bar = ft.NavigationBar(
        selected_index=0,
        on_change=lambda e: switch_tab(int(e.control.selected_index or 0)),
        destinations=[
            ft.NavigationBarDestination(
                icon=ft.Icons.PSYCHOLOGY_OUTLINED,
                selected_icon=ft.Icons.PSYCHOLOGY,
                label="Consultar",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.MENU_BOOK_OUTLINED,
                selected_icon=ft.Icons.MENU_BOOK,
                label="Cerebro",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.SETTINGS_OUTLINED,
                selected_icon=ft.Icons.SETTINGS,
                label="Datos / IA",
            ),
        ],
    )

    page.appbar = ft.AppBar(
        title=ft.Text("GorkIA Bolsillo", weight=ft.FontWeight.BOLD),
        center_title=False,
    )
    page.navigation_bar = nav_bar

    refresh_db_summary_card()
    render_brain_reader()
    page.add(
        ft.Column(
            expand=True,
            spacing=0,
            controls=[consult_view, brain_view, settings_view],
        )
    )


if __name__ == "__main__":
    ft.run(main)

