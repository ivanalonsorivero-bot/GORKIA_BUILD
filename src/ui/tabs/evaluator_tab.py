"""Pestaña 3: Consultar / Evaluar (Datos en tiempo real Yahoo Finance + Cerebro Gorka + Voz TTS gratuita)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.config import AppConfig
from src.core.evaluator import AudioGenerationResult, EvaluationResult, OptionEvaluator
from src.core.exporter import export_evaluation_to_file
from src.database.repositories import GorkiaRepository
from src.paths import get_base_dir, get_exports_dir
from src.services.finance_client import (
    CompanyFundamentals,
    YahooFinanceClient,
    split_ticker_queries,
)
from src.ui.widgets.audio_player import AudioPlayerBar
from src.ui.widgets.markdown_view import MarkdownView
from src.ui.workers import TaskWorker


class OptionCard(QFrame):
    """Tarjeta editable para una alternativa (Opción A, Opción B, etc.) con autocompletado Yahoo Finance."""

    remove_requested = Signal(object)
    yahoo_requested = Signal(object)

    def __init__(self, label: str, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        top = QHBoxLayout()
        self.lbl_badge = QLabel(label)
        self.lbl_badge.setProperty("role", "badge")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Empresa / ticker / alternativa (ej.: Enagás, Novo Nordisk, PEP)")

        self.btn_yahoo = QPushButton("Traer datos Yahoo")
        self.btn_yahoo.setToolTip(
            "Descarga en tiempo real PER, EV/EBITDA, ROIC, ROE, Deuda Neta/EBITDA, Payout FCF y caja desde Yahoo Finance"
        )
        self.btn_yahoo.clicked.connect(lambda: self.yahoo_requested.emit(self))

        self.btn_remove = QPushButton("×")
        self.btn_remove.setFixedWidth(30)
        self.btn_remove.setToolTip("Quitar esta opción")
        self.btn_remove.clicked.connect(lambda: self.remove_requested.emit(self))

        top.addWidget(self.lbl_badge)
        top.addWidget(self.name_edit, 1)
        top.addWidget(self.btn_yahoo)
        top.addWidget(self.btn_remove)
        layout.addLayout(top)

        self.details_edit = QPlainTextEdit()
        self.details_edit.setMinimumHeight(94)
        self.details_edit.setMaximumHeight(135)
        self.details_edit.setPlaceholderText(
            "Pulsa 'Traer datos Yahoo' arriba para rellenar los fundamentales reales de hoy automáticamente, "
            "o añade aquí tu tesis / notas adicionales..."
        )
        layout.addWidget(self.details_edit)

    def set_label(self, label: str) -> None:
        self.lbl_badge.setText(label)

    def set_removable(self, removable: bool) -> None:
        self.btn_remove.setEnabled(removable)

    def get_data(self) -> dict[str, str]:
        return {
            "label": self.lbl_badge.text(),
            "name": self.name_edit.text().strip(),
            "details": self.details_edit.toPlainText().strip(),
        }

    def set_data(self, name: str, details: str) -> None:
        self.name_edit.setText(name)
        self.details_edit.setPlainText(details)

    def apply_yahoo_fundamentals(self, fund: CompanyFundamentals) -> None:
        self.name_edit.setText(f"{fund.name} ({fund.symbol})")
        existing = self.details_edit.toPlainText().strip()
        summary = fund.to_card_summary()
        if not existing or existing.startswith("[Datos Yahoo Finance en tiempo real"):
            self.details_edit.setPlainText(summary)
        else:
            self.details_edit.setPlainText(f"{summary}\n\nNotas propias:\n{existing}")


class EvaluatorTab(QWidget):
    """Evalúa empresas o consultas con datos objetivos Yahoo Finance + Cerebro de Gorka + Voz TTS nativa."""

    evaluation_saved = Signal(int)
    busy_changed = Signal(bool, str)

    def __init__(self, repo: GorkiaRepository, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.config = config
        self._option_cards: list[OptionCard] = []
        self._current_eval_record: dict[str, Any] | None = None
        self._eval_worker: TaskWorker | None = None
        self._tts_worker: TaskWorker | None = None
        self._yahoo_worker: TaskWorker | None = None
        self._build_ui()

    def set_config(self, config: AppConfig) -> None:
        self.config = config
        self.set_theme(config.theme)

    def set_theme(self, theme: str) -> None:
        self.report_view.set_theme(theme)
        self.neutral_audit_view.set_theme(theme)
        self.trace_view.set_theme(theme)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ---- Panel izquierdo: entrada de consulta, datos Yahoo y opciones ----
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setSpacing(10)

        lbl_head = QLabel("¿Cómo pensaría y qué concluiría Gorka hoy?")
        lbl_head.setProperty("role", "title")
        left_layout.addWidget(lbl_head)

        meta_row = QHBoxLayout()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Título de la consulta (opcional, se autogenera)")
        self.date_edit = QLineEdit(date.today().isoformat())
        self.date_edit.setFixedWidth(120)
        self.date_edit.setToolTip("Fecha actual usada para contrastar validez temporal frente a comentarios pasados.")
        meta_row.addWidget(self.title_edit, 1)
        meta_row.addWidget(QLabel("Fecha:"))
        meta_row.addWidget(self.date_edit)
        left_layout.addLayout(meta_row)

        left_layout.addWidget(
            QLabel("<b>Tu pregunta, dilema o contexto de decisión</b> (puedes preguntar libremente sin añadir opciones):")
        )
        self.context_edit = QPlainTextEdit()
        self.context_edit.setMinimumHeight(120)
        self.context_edit.setMaximumHeight(175)
        self.context_edit.setPlaceholderText(
            "Ejemplos:\n"
            "• Empresa hoy: '¿Tendría sentido incorporar Novo Nordisk o Enagás hoy según el criterio de Gorka?'\n"
            "• Filosofía libre: '¿Cómo ve Gorka superar el 10% de peso en una sola empresa o rotar por motivos fiscales?'\n"
            "• O escribe tu contexto de cartera y añade abajo Opciones A / B para enfrentar alternativas."
        )
        left_layout.addWidget(self.context_edit)

        # Barra rápida de datos en tiempo real (Yahoo Finance)
        yahoo_card = QFrame()
        yahoo_card.setProperty("card", True)
        yl = QVBoxLayout(yahoo_card)
        yl.setSpacing(6)
        yl.addWidget(
            QLabel(
                "<b>Datos objetivos en tiempo real — Yahoo Finance</b> "
                "<i>(PER, ROIC, ROE, EBITDA, Deuda Neta, Payout FCF)</i>:"
            )
        )
        yahoo_row = QHBoxLayout()
        self.market_tickers_edit = QLineEdit()
        self.market_tickers_edit.setPlaceholderText(
            "Empresa(s) o ticker(s) opcionales (ej.: Enagás, Novo Nordisk, PEP, ITX.MC)"
        )
        self.btn_preview_yahoo = QPushButton("Ver datos ahora")
        self.btn_preview_yahoo.setToolTip(
            "Consulta Yahoo Finance al instante y muestra todas las métricas fundamentales en la pestaña Trazabilidad"
        )
        self.btn_preview_yahoo.clicked.connect(self._on_preview_yahoo)
        yahoo_row.addWidget(self.market_tickers_edit, 1)
        yahoo_row.addWidget(self.btn_preview_yahoo)
        yl.addLayout(yahoo_row)
        left_layout.addWidget(yahoo_card)

        opt_header = QHBoxLayout()
        opt_header.addWidget(QLabel("<b>Opciones a comparar</b> <i>(Opcional)</i>"))
        opt_header.addStretch()
        btn_add_pair = QPushButton("+ Comparar A vs B")
        btn_add_pair.setToolTip("Añade 2 tarjetas rápidas para enfrentar dos alternativas")
        btn_add_pair.clicked.connect(self._add_ab_pair)
        btn_add_opt = QPushButton("+ Añadir opción")
        btn_add_opt.clicked.connect(lambda: self._add_option_card())
        opt_header.addWidget(btn_add_pair)
        opt_header.addWidget(btn_add_opt)
        left_layout.addLayout(opt_header)

        self.no_options_hint = QLabel(
            "Sin opciones añadidas (modo consulta abierta). "
            "Si pones arriba una empresa en la barra de Yahoo Finance, la API pondrá sus números reales de hoy "
            "y el Cerebro de Gorka pondrá el criterio."
        )
        self.no_options_hint.setProperty("role", "subtitle")
        self.no_options_hint.setWordWrap(True)
        left_layout.addWidget(self.no_options_hint)

        self.options_box = QVBoxLayout()
        self.options_box.setSpacing(8)
        left_layout.addLayout(self.options_box)

        controls = QFrame()
        controls.setProperty("card", True)
        cl = QVBoxLayout(controls)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("<b>Modo:</b>"))
        self.mode_group = QButtonGroup(self)
        self.radio_neutral = QRadioButton("Modo Neutro (Recomendado · Caja de Cristal)")
        self.radio_neutral.setChecked(True)
        self.radio_style = QRadioButton("Modo Estilo (2 pasos: Criterio → Estilo)")
        self.radio_style.setToolTip(
            "Paso 1: análisis frío sin contaminar el criterio. Paso 2: reescritura con la Ficha de Estilo."
        )
        self.mode_group.addButton(self.radio_neutral)
        self.mode_group.addButton(self.radio_style)
        mode_row.addWidget(self.radio_neutral)
        mode_row.addWidget(self.radio_style)
        mode_row.addStretch()
        cl.addLayout(mode_row)

        self.chk_auto_yahoo = QCheckBox(
            "Obtener fundamentales en tiempo real automáticamente para las opciones/empresas (Yahoo Finance)"
        )
        self.chk_auto_yahoo.setChecked(True)
        cl.addWidget(self.chk_auto_yahoo)

        self.chk_fts5 = QCheckBox("Buscar notas causales, cartera y fragmentos relevantes en fuentes (SQLite FTS5)")
        self.chk_fts5.setChecked(True)
        cl.addWidget(self.chk_fts5)

        self.extra_kw_edit = QLineEdit()
        self.extra_kw_edit.setPlaceholderText(
            "Palabras clave extra para FTS5 (opcional, ej.: payout deuda cíclicas utilities)"
        )
        cl.addWidget(self.extra_kw_edit)
        left_layout.addWidget(controls)

        btn_row = QHBoxLayout()
        self.btn_evaluate = QPushButton("Consultar al Cerebro de Gorka")
        self.btn_evaluate.setProperty("variant", "primary")
        self.btn_evaluate.setMinimumHeight(40)
        self.btn_evaluate.clicked.connect(self._on_evaluate)

        btn_clear = QPushButton("Limpiar")
        btn_clear.clicked.connect(self._on_clear)

        btn_row.addWidget(self.btn_evaluate, 1)
        btn_row.addWidget(btn_clear)
        left_layout.addLayout(btn_row)
        left_layout.addStretch()

        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        # ---- Panel derecho: informe, auditoría Paso 1, trazabilidad y audio ----
        right_panel = QWidget()
        rl = QVBoxLayout(right_panel)

        out_header = QHBoxLayout()
        self.result_meta_label = QLabel("Escribe tu consulta (con o sin empresas/opciones) y pulsa Consultar.")
        self.result_meta_label.setProperty("role", "subtitle")

        self.btn_speak = QPushButton("Escuchar respuesta")
        self.btn_speak.setProperty("variant", "accent")
        self.btn_speak.setToolTip("Locuta la respuesta en español (gratis por defecto con Microsoft Neural)")
        self.btn_speak.setEnabled(False)
        self.btn_speak.clicked.connect(self._on_speak_response)

        self.btn_export = QPushButton("Exportar a .md")
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._on_export_md)

        out_header.addWidget(self.result_meta_label, 1)
        out_header.addWidget(self.btn_speak)
        out_header.addWidget(self.btn_export)
        rl.addLayout(out_header)

        self.audio_bar = AudioPlayerBar()
        self.audio_bar.setVisible(False)
        rl.addWidget(self.audio_bar)

        self.out_tabs = QTabWidget()
        self.report_view = MarkdownView(theme=self.config.theme)
        self.neutral_audit_view = MarkdownView(theme=self.config.theme)
        self.trace_view = MarkdownView(theme=self.config.theme)

        self.out_tabs.addTab(self.report_view, "Informe de Evaluación")
        self.out_tabs.addTab(self.neutral_audit_view, "Auditoría: Paso 1 Neutro")
        self.out_tabs.addTab(self.trace_view, "Trazabilidad y Datos Yahoo")
        rl.addWidget(self.out_tabs, 1)

        splitter.addWidget(right_panel)
        splitter.setSizes([485, 650])
        root.addWidget(splitter, 1)

    # ------------------------------------------------------------------
    # Tarjetas de opciones (100% opcionales: 0, 1, 2 o más)
    # ------------------------------------------------------------------
    def _add_ab_pair(self) -> None:
        while len(self._option_cards) < 2:
            self._add_option_card()

    def _add_option_card(self, name: str = "", details: str = "") -> None:
        letter = chr(ord("A") + len(self._option_cards))
        card = OptionCard(f"Opción {letter}")
        if name or details:
            card.set_data(name, details)
        card.remove_requested.connect(self._remove_option_card)
        card.yahoo_requested.connect(self._on_fetch_card_yahoo)
        self._option_cards.append(card)
        self.options_box.addWidget(card)
        self._relabel_options()

    def _remove_option_card(self, card: OptionCard) -> None:
        if card not in self._option_cards:
            return
        self._option_cards.remove(card)
        self.options_box.removeWidget(card)
        card.deleteLater()
        self._relabel_options()

    def _relabel_options(self) -> None:
        self.no_options_hint.setVisible(len(self._option_cards) == 0)
        for idx, card in enumerate(self._option_cards):
            label = f"Opción {chr(ord('A') + idx)}" if idx < 26 else f"Opción {idx + 1}"
            card.set_label(label)
            card.set_removable(True)

    def _on_clear(self) -> None:
        self.title_edit.clear()
        self.context_edit.clear()
        self.market_tickers_edit.clear()
        self.extra_kw_edit.clear()
        self.date_edit.setText(date.today().isoformat())
        while self._option_cards:
            self._remove_option_card(self._option_cards[-1])
        self._current_eval_record = None
        self.report_view.set_markdown("")
        self.neutral_audit_view.set_markdown("")
        self.trace_view.set_markdown("")
        self.audio_bar.clear()
        self.audio_bar.setVisible(False)
        self.btn_export.setEnabled(False)
        self.btn_speak.setEnabled(False)
        self.result_meta_label.setText("Escribe tu consulta (con o sin empresas/opciones) y pulsa Consultar.")

    # ------------------------------------------------------------------
    # Consulta directa de fundamentales en Yahoo Finance (QThread)
    # ------------------------------------------------------------------
    def _on_fetch_card_yahoo(self, card: OptionCard) -> None:
        query = card.name_edit.text().strip()
        if not query:
            QMessageBox.information(
                self,
                "Nombre o ticker vacío",
                "Escribe primero el nombre o ticker de la empresa en la tarjeta (ej.: Enagás, Novo Nordisk, PEP).",
            )
            return

        card.btn_yahoo.setEnabled(False)
        self.busy_changed.emit(True, f"Consultando fundamentales de '{query}' en Yahoo Finance...")

        client = YahooFinanceClient()
        self._yahoo_worker = TaskWorker(client.fetch_fundamentals, query)
        self._yahoo_worker.succeeded.connect(lambda fund: self._on_card_yahoo_ok(card, fund))
        self._yahoo_worker.failed.connect(lambda err: self._on_card_yahoo_err(card, err))
        self._yahoo_worker.start()

    def _on_card_yahoo_ok(self, card: OptionCard, fund: CompanyFundamentals) -> None:
        card.btn_yahoo.setEnabled(True)
        card.apply_yahoo_fundamentals(fund)
        self.busy_changed.emit(False, f"Datos cargados desde Yahoo Finance: {fund.name} ({fund.symbol})")

    def _on_card_yahoo_err(self, card: OptionCard, err_msg: str) -> None:
        card.btn_yahoo.setEnabled(True)
        self.busy_changed.emit(False, "No se pudieron obtener datos de Yahoo Finance.")
        QMessageBox.warning(self, "Yahoo Finance", err_msg)

    def _on_preview_yahoo(self) -> None:
        queries = split_ticker_queries(self.market_tickers_edit.text())
        if not queries:
            QMessageBox.information(
                self,
                "Indica una empresa o ticker",
                "Escribe al menos una empresa o ticker (ej.: Enagás, Novo Nordisk, PEP, ITX.MC).",
            )
            return

        self.btn_preview_yahoo.setEnabled(False)
        self.busy_changed.emit(
            True, f"Descargando fundamentales en tiempo real ({', '.join(queries)})..."
        )
        client = YahooFinanceClient()
        self._yahoo_worker = TaskWorker(client.fetch_multiple, queries)
        self._yahoo_worker.succeeded.connect(self._on_preview_yahoo_ok)
        self._yahoo_worker.failed.connect(self._on_preview_yahoo_err)
        self._yahoo_worker.start()

    def _on_preview_yahoo_ok(self, payload: tuple[list[CompanyFundamentals], list[str]]) -> None:
        self.btn_preview_yahoo.setEnabled(True)
        funds, warnings = payload
        if not funds:
            self.busy_changed.emit(False, "Sin resultados en Yahoo Finance.")
            QMessageBox.warning(
                self,
                "Sin datos en Yahoo Finance",
                "\n".join(warnings) if warnings else "No se encontraron empresas.",
            )
            return

        md_parts = ["# Vista previa — Fundamentales en tiempo real (Yahoo Finance)"]
        for f in funds:
            md_parts.append(f.to_prompt_markdown())
        if warnings:
            md_parts.append("## Avisos\n" + "\n".join(f"- {w}" for w in warnings))

        self.trace_view.set_markdown("\n\n".join(md_parts))
        self.out_tabs.setCurrentWidget(self.trace_view)
        self.busy_changed.emit(
            False,
            f"Fundamentales en tiempo real listos para: {', '.join(f'{f.name} ({f.symbol})' for f in funds)}",
        )

    def _on_preview_yahoo_err(self, err_msg: str) -> None:
        self.btn_preview_yahoo.setEnabled(True)
        self.busy_changed.emit(False, "Error consultando Yahoo Finance.")
        QMessageBox.warning(self, "Error en Yahoo Finance", err_msg)

    # ------------------------------------------------------------------
    # Evaluación / Consulta libre en QThread
    # ------------------------------------------------------------------
    def _on_evaluate(self) -> None:
        if not self.config.is_llm_configured():
            QMessageBox.warning(
                self,
                "API de IA no configurada",
                "Configura tu API Key (Google Gemini, Anthropic Claude u OpenRouter) en la pestaña "
                "'4. Historial y Configuración' antes de consultar.",
            )
            return

        options = [card.get_data() for card in self._option_cards]
        has_options = any(o["name"] or o["details"] for o in options)
        has_question = bool(self.context_edit.toPlainText().strip())
        market_q = self.market_tickers_edit.text().strip()
        if not has_question and not has_options and not market_q:
            QMessageBox.warning(
                self,
                "Consulta vacía",
                "Escribe tu pregunta/dilema, indica una empresa en la barra de Yahoo Finance o añade opciones.",
            )
            return

        mode = "styled" if self.radio_style.isChecked() else "neutral"
        self.btn_evaluate.setEnabled(False)
        self.btn_speak.setEnabled(False)
        self.busy_changed.emit(True, "Consultando al Cerebro Pensante de Gorka...")

        evaluator = OptionEvaluator(self.repo, self.config)
        self._eval_worker = TaskWorker(
            evaluator.evaluate,
            title=self.title_edit.text().strip(),
            decision_context=self.context_edit.toPlainText(),
            options=options,
            use_fts5=self.chk_fts5.isChecked(),
            extra_keywords=self.extra_kw_edit.text().strip(),
            market_queries=market_q,
            auto_fetch_option_fundamentals=self.chk_auto_yahoo.isChecked(),
            evaluation_date=self.date_edit.text().strip() or date.today().isoformat(),
            response_mode=mode,
            pass_progress=True,
        )
        self._eval_worker.progress.connect(lambda msg: self.busy_changed.emit(True, msg))
        self._eval_worker.succeeded.connect(self._on_eval_succeeded)
        self._eval_worker.failed.connect(self._on_eval_failed)
        self._eval_worker.start()

    def _on_eval_succeeded(self, result: EvaluationResult) -> None:
        self.btn_evaluate.setEnabled(True)
        self.busy_changed.emit(False, f"Evaluación #{result.evaluation_id} completada y guardada.")
        record = self.repo.get_evaluation(result.evaluation_id)
        if record:
            self._display_evaluation_record(record)
            self.out_tabs.setCurrentWidget(self.report_view)
        self.evaluation_saved.emit(result.evaluation_id)

    def _on_eval_failed(self, err_msg: str) -> None:
        self.btn_evaluate.setEnabled(True)
        self.busy_changed.emit(False, "Error en la evaluación.")
        QMessageBox.critical(self, "Error al evaluar", err_msg)

    # ------------------------------------------------------------------
    # Voz / TTS nativo en QThread (funciona gratis sin API Key con edge_tts)
    # ------------------------------------------------------------------
    def _on_speak_response(self) -> None:
        if not self._current_eval_record:
            return
        if not self.config.is_tts_ready():
            QMessageBox.warning(
                self,
                "Voz / TTS no configurada",
                "En la pestaña '4. Historial y Configuración', elige la voz gratuita integrada "
                "(Microsoft Edge Neural) o introduce tu API Key y voice_id de ElevenLabs / Fish Audio.",
            )
            return

        eid = int(self._current_eval_record["id"])
        self.btn_speak.setEnabled(False)
        self.busy_changed.emit(True, "Preparando audio en español de la respuesta...")

        evaluator = OptionEvaluator(self.repo, self.config)
        self._tts_worker = TaskWorker(
            evaluator.synthesize_evaluation_audio,
            eid,
            pass_progress=True,
        )
        self._tts_worker.progress.connect(lambda msg: self.busy_changed.emit(True, msg))
        self._tts_worker.succeeded.connect(self._on_tts_succeeded)
        self._tts_worker.failed.connect(self._on_tts_failed)
        self._tts_worker.start()

    def _on_tts_succeeded(self, res: AudioGenerationResult) -> None:
        self.btn_speak.setEnabled(True)
        prov_txt = "Voz Neural ES" if res.provider == "edge_tts" else res.provider
        label = "Desde caché portable" if res.from_cache else f"Generado ({prov_txt})"
        self.busy_changed.emit(False, f"Audio listo: {res.audio_rel_path}")
        self.audio_bar.setVisible(True)
        self.audio_bar.load_file(res.audio_abs_path, auto_play=True, label=label)
        if self._current_eval_record and int(self._current_eval_record["id"]) == res.evaluation_id:
            self._current_eval_record["audio_rel_path"] = res.audio_rel_path
            self._current_eval_record["tts_script"] = res.tts_script

    def _on_tts_failed(self, err_msg: str) -> None:
        self.btn_speak.setEnabled(True)
        self.busy_changed.emit(False, "Error generando audio.")
        QMessageBox.critical(self, "Error de Voz / TTS", err_msg)

    # ------------------------------------------------------------------
    # Carga, trazabilidad y exportación
    # ------------------------------------------------------------------
    def load_evaluation(self, evaluation: dict[str, Any]) -> None:
        self.title_edit.setText(evaluation.get("title", ""))
        self.date_edit.setText(evaluation.get("evaluation_date", "") or date.today().isoformat())
        self.context_edit.setPlainText(evaluation.get("decision_context", ""))
        self.chk_fts5.setChecked(bool(evaluation.get("used_fts5", 1)))
        if evaluation.get("response_mode") == "styled":
            self.radio_style.setChecked(True)
        else:
            self.radio_neutral.setChecked(True)

        m_data = evaluation.get("market_data") or []
        self.market_tickers_edit.setText(
            ", ".join(str(d.get("symbol", "")) for d in m_data if isinstance(d, dict) and d.get("symbol"))
        )

        opts = evaluation.get("options") or []
        while len(self._option_cards) > len(opts):
            self._remove_option_card(self._option_cards[-1])
        while len(self._option_cards) < len(opts):
            self._add_option_card()
        for card, opt in zip(self._option_cards, opts):
            card.set_data(opt.get("name", ""), opt.get("details", ""))

        self._display_evaluation_record(evaluation)

    def _display_evaluation_record(self, record: dict[str, Any]) -> None:
        self._current_eval_record = record
        self.report_view.set_markdown(record.get("final_output_md", ""))
        self.neutral_audit_view.set_markdown(record.get("neutral_analysis_md", ""))

        mode_label = "Estilo (2 pasos)" if record.get("response_mode") == "styled" else "Neutro"
        market_items = record.get("market_data") or []
        yahoo_badge = f" · Yahoo ({len(market_items)})" if market_items else ""
        self.result_meta_label.setText(
            f"Evaluación #{record['id']} · {record.get('evaluation_date') or record.get('created_at', '')} · "
            f"Modo: {mode_label}{yahoo_badge} · {record.get('llm_provider', '')} ({record.get('llm_model', '')})"
        )
        self.btn_export.setEnabled(True)
        self.btn_speak.setEnabled(True)

        audio_rel = (record.get("audio_rel_path") or "").strip()
        if audio_rel and (get_base_dir() / audio_rel).exists():
            self.audio_bar.setVisible(True)
            self.audio_bar.load_file(get_base_dir() / audio_rel, auto_play=False, label="Audio guardado")
        else:
            self.audio_bar.clear()
            self.audio_bar.setVisible(False)

        # Vista de Trazabilidad ("Caja de Cristal": Datos objetivos Yahoo + Notas causales + Fragmentos)
        trace_lines: list[str] = [
            f"# Trazabilidad — Evaluación #{record['id']}",
            f"- **Fecha de referencia:** {record.get('evaluation_date', '')}",
            f"- **FTS5 activado:** {'Sí' if record.get('used_fts5') else 'No (solo Manual)'}",
            f"- **Empresas consultadas en tiempo real (Yahoo Finance):** {len(market_items)}",
        ]

        if market_items:
            trace_lines.append("\n## Datos fundamentales objetivos utilizados (Yahoo Finance)")
            for md_dict in market_items:
                if isinstance(md_dict, dict):
                    trace_lines.append(CompanyFundamentals.from_dict(md_dict).to_prompt_markdown())

        notes = record.get("retrieved_notes") or []
        chunks = record.get("retrieved_chunks") or []
        trace_lines.append(f"\n## Notas cognitivas recuperadas ({len(notes)})")
        if notes:
            for n in notes:
                fecha = n.get("context_date") or n.get("source_date") or "Sin fecha"
                chain = f"\n  - *Cómo razona (cadena causal):* {n['reasoning_chain']}" if n.get("reasoning_chain") else ""
                exc = f"\n  - *Excepciones/matices:* {n['exceptions_or_nuances']}" if n.get("exceptions_or_nuances") else ""
                cond = f"\n  - *Condiciones entonces:* {n['conditions_at_time']}" if n.get("conditions_at_time") else ""
                trace_lines.append(
                    f"- **[Nota #{n.get('note_id')} · {n.get('note_type')}] {n.get('title')}** "
                    f"*(Fuente #{n.get('source_id')}, {fecha})*\n  - {n.get('abstract_rule')}{chain}{exc}{cond}"
                )
        else:
            trace_lines.append("_(No se recuperaron notas adicionales.)_")

        trace_lines.append(f"\n## Fragmentos literales recuperados ({len(chunks)})")
        if chunks:
            for c in chunks:
                fecha = c.get("source_date") or "Sin fecha"
                trace_lines.append(
                    f"### [Fuente #{c.get('source_id')} · Frag. {int(c.get('chunk_index', 0)) + 1}] "
                    f"{c.get('source_title')} ({fecha})\n> {c.get('content', '').replace(chr(10), ' ')}"
                )
        else:
            trace_lines.append("_(No se recuperaron fragmentos literales.)_")

        self.trace_view.set_markdown("\n\n".join(trace_lines))

    def _on_export_md(self) -> None:
        if not self._current_eval_record:
            return
        exports_dir = get_exports_dir(create=True)
        default_name = f"evaluacion_{self._current_eval_record['id']}.md"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar informe a Markdown",
            str(exports_dir / default_name),
            "Markdown (*.md)",
        )
        if not dest:
            return
        export_evaluation_to_file(self._current_eval_record, Path(dest))
        QMessageBox.information(self, "Exportado", f"Informe exportado a:\n{dest}")
