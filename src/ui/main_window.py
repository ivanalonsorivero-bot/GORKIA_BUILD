"""Ventana principal de GorkIA — Pensamiento Virtual de Gorka."""

from __future__ import annotations

import threading

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src import APP_FULL_TITLE, APP_VERSION, PRIMARY_CHANNEL_URL
from src.config import AppConfig, load_config, save_config
from src.core.session_lock import (
    HEARTBEAT_INTERVAL_MS,
    SessionLockManager,
    find_drive_conflict_databases,
)
from src.core.assimilator import (
    AssimilationReport,
    ConsolidationProposal,
    KnowledgeAssimilator,
    StyleProposal,
)
from src.database.repositories import GorkiaRepository
from src.paths import get_base_dir
from src.ui.tabs.evaluator_tab import EvaluatorTab
from src.ui.tabs.history_settings_tab import HistorySettingsTab
from src.ui.tabs.manual_tab import ManualTab
from src.ui.tabs.sources_tab import SourcesTab
from src.ui.theme import get_app_stylesheet
from src.ui.widgets.review_dialog import ConsolidationReviewDialog, StyleReviewDialog
from src.ui.workers import TaskWorker


class MainWindow(QMainWindow):
    """Ventana nativa principal con 4 pestañas, barra de progreso y coordinación de QThreads."""

    def __init__(self, session_lock: SessionLockManager | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_FULL_TITLE}  (v{APP_VERSION})")
        self.resize(1260, 840)

        self.session_lock = session_lock
        self.config: AppConfig = load_config()
        self.repo = GorkiaRepository()
        self._assim_worker: TaskWorker | None = None
        self._synth_worker: TaskWorker | None = None
        self._style_worker: TaskWorker | None = None
        self._cancel_event: threading.Event | None = None

        self._build_ui()
        self._apply_theme(self.config.theme)
        self._refresh_header_badges()

        if self.session_lock is not None:
            self._heartbeat_timer = QTimer(self)
            self._heartbeat_timer.setInterval(HEARTBEAT_INTERVAL_MS)
            self._heartbeat_timer.timeout.connect(self.session_lock.heartbeat)
            self._heartbeat_timer.start()

        QTimer.singleShot(400, self._warn_if_drive_conflict_files)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 10, 12, 8)
        main_layout.setSpacing(8)

        top_bar = QHBoxLayout()
        lbl_brand = QLabel("GorkIA")
        lbl_brand.setProperty("role", "title")
        lbl_sub = QLabel(f"Pensamiento Virtual de Gorka · {PRIMARY_CHANNEL_URL}")
        lbl_sub.setProperty("role", "subtitle")

        self.badge_provider = QLabel("")
        self.badge_provider.setProperty("role", "badge")

        self.btn_theme = QPushButton("Tema Claro" if self.config.theme == "dark" else "Tema Oscuro")
        self.btn_theme.clicked.connect(self._toggle_theme)

        top_bar.addWidget(lbl_brand)
        top_bar.addSpacing(8)
        top_bar.addWidget(lbl_sub, 1)
        top_bar.addWidget(self.badge_provider)
        top_bar.addWidget(self.btn_theme)
        main_layout.addLayout(top_bar)

        self.tabs = QTabWidget()

        self.sources_tab = SourcesTab(self.repo, self.config)
        self.manual_tab = ManualTab(self.repo, self.config)
        self.evaluator_tab = EvaluatorTab(self.repo, self.config)
        self.history_settings_tab = HistorySettingsTab(self.repo, self.config)

        self.tabs.addTab(self.sources_tab, "1. Fuentes y Extracción")
        self.tabs.addTab(self.manual_tab, "2. Cerebro Pensante (Manual)")
        self.tabs.addTab(self.evaluator_tab, "3. Consultar / Evaluar")
        self.tabs.addTab(self.history_settings_tab, "4. Historial y Configuración")
        main_layout.addWidget(self.tabs, 1)

        status = QStatusBar()
        self.setStatusBar(status)
        self.status_label = QLabel(f"Portable listo en: {get_base_dir()}")
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(False)
        self.btn_cancel_task = QPushButton("Cancelar")
        self.btn_cancel_task.setProperty("variant", "danger")
        self.btn_cancel_task.setVisible(False)
        self.btn_cancel_task.clicked.connect(self._on_cancel_task)
        status.addWidget(self.status_label, 1)
        status.addPermanentWidget(self.progress_bar)
        status.addPermanentWidget(self.btn_cancel_task)

        # Conexión de señales entre pestañas
        self.sources_tab.data_changed.connect(self._on_data_changed)
        self.sources_tab.assimilate_requested.connect(self._start_assimilation)

        self.manual_tab.data_changed.connect(self._on_data_changed)
        self.manual_tab.assimilate_requested.connect(self._start_assimilation)
        self.manual_tab.synthesize_brain_requested.connect(self._start_brain_synthesis)
        self.manual_tab.extract_style_requested.connect(self._start_style_extraction)

        self.evaluator_tab.evaluation_saved.connect(
            lambda _eid: self.history_settings_tab.refresh_history()
        )
        self.evaluator_tab.busy_changed.connect(self._set_busy)

        self.history_settings_tab.config_changed.connect(self._on_config_changed)
        self.history_settings_tab.theme_changed.connect(self._apply_theme)
        self.history_settings_tab.open_evaluation_requested.connect(self._open_evaluation_in_tab)
        self.history_settings_tab.busy_changed.connect(self._set_busy)

    # ------------------------------------------------------------------
    # Tema, estado y configuración
    # ------------------------------------------------------------------
    def _apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app:
            app.setStyleSheet(get_app_stylesheet(theme))
        self.manual_tab.set_theme(theme)
        self.evaluator_tab.set_theme(theme)
        self.history_settings_tab.set_theme(theme)
        self.btn_theme.setText("Tema Claro" if theme == "dark" else "Tema Oscuro")

    def _toggle_theme(self) -> None:
        self.config.theme = "light" if self.config.theme == "dark" else "dark"
        save_config(self.config)
        self._apply_theme(self.config.theme)
        idx = self.history_settings_tab.theme_combo.findData(self.config.theme)
        if idx >= 0:
            self.history_settings_tab.theme_combo.setCurrentIndex(idx)

    def _refresh_header_badges(self) -> None:
        if self.config.is_llm_configured():
            main_p = self.config.active_provider("reasoning")
            main_m = self.config.active_model("reasoning")
            ext_p = self.config.active_provider("extraction")
            ext_m = self.config.active_model("extraction")
            n_keys = len(self.config.provider_api_keys(main_p))
            k_tag = " [2 Keys]" if n_keys >= 2 else ""
            if ext_p != main_p or ext_m != main_m:
                txt = f"IA: {main_p} ({main_m}){k_tag} | Ingesta: {ext_p} ({ext_m})"
            else:
                txt = f"IA: {main_p} · {main_m}{k_tag}"
        else:
            txt = "IA sin configurar (ve a Pestaña 4)"
        self.badge_provider.setText(txt)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.progress_bar.setVisible(busy)
        self.btn_cancel_task.setVisible(busy and self._cancel_event is not None)
        if not busy:
            self._cancel_event = None
            self.btn_cancel_task.setVisible(False)
        if message:
            self.status_label.setText(message)

    def _on_cancel_task(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.btn_cancel_task.setEnabled(False)
            self.status_label.setText("Cancelando tras terminar la petición actual...")

    def _on_data_changed(self) -> None:
        self.sources_tab.refresh()
        self.manual_tab.refresh()

    def _on_config_changed(self, new_config: AppConfig) -> None:
        self.config = new_config
        self.sources_tab.set_config(new_config)
        self.manual_tab.set_config(new_config)
        self.evaluator_tab.set_config(new_config)
        self._refresh_header_badges()

    def _open_evaluation_in_tab(self, evaluation_id: int) -> None:
        record = self.repo.get_evaluation(evaluation_id)
        if not record:
            return
        self.evaluator_tab.load_evaluation(record)
        self.tabs.setCurrentIndex(2)

    def _ensure_llm_configured(self) -> bool:
        if self.config.is_llm_configured():
            return True
        QMessageBox.warning(
            self,
            "Configura una API de IA primero",
            "Ve a la pestaña '4. Historial y Configuración' y añade tu API Key de "
            "Google Gemini, Anthropic Claude u OpenRouter.",
        )
        self.tabs.setCurrentIndex(3)
        return False

    # ------------------------------------------------------------------
    # Pipeline 1: Asimilación Automática / Asistida de Fuentes
    # ------------------------------------------------------------------
    def _start_assimilation(self, source_ids: object, mode: str, reextract: bool) -> None:
        if self._assim_worker and self._assim_worker.isRunning():
            QMessageBox.information(
                self, "Proceso en curso", "Ya hay una asimilación ejecutándose en segundo plano."
            )
            return
        if not self._ensure_llm_configured():
            return

        auto_apply = (
            self.config.automation_mode == "auto_with_quarantine" and mode == "incremental"
        )
        self._cancel_event = threading.Event()
        self.btn_cancel_task.setEnabled(True)
        self._set_busy(True, "Extrayendo razonamiento causal de Gorka...")

        assimilator = KnowledgeAssimilator(
            self.repo, self.config, cancel_event=self._cancel_event
        )
        self._assim_worker = TaskWorker(
            assimilator.run_assimilation,
            source_ids=source_ids if isinstance(source_ids, list) else None,
            mode=mode,
            auto_apply=auto_apply,
            reextract_existing=reextract,
            pass_progress=True,
        )
        self._assim_worker.progress.connect(lambda msg: self._set_busy(True, msg))
        self._assim_worker.succeeded.connect(self._on_assimilation_succeeded)
        self._assim_worker.failed.connect(self._on_background_error)
        self._assim_worker.start()

    def _on_assimilation_succeeded(self, report: AssimilationReport) -> None:
        self._set_busy(False, "Asimilación cognitiva finalizada.")
        self._on_data_changed()

        if report.proposal is None:
            if report.portfolio_events_assimilated > 0:
                QMessageBox.information(
                    self,
                    "Movimientos de cartera registrados",
                    f"Fuentes procesadas: {len(report.processed_source_ids)}\n"
                    f"Movimientos de cartera de Gorka registrados: {report.portfolio_events_assimilated}\n"
                    f"En cuarentena: {report.portfolio_events_quarantined + report.notes_quarantined}\n\n"
                    "Como el vídeo era de movimientos tácticos sin reglas generales nuevas, "
                    "el Manual general no se alteró y tus posiciones se guardaron en 'Cartera y Movimientos de Gorka'.",
                )
                self.tabs.setCurrentIndex(0)
                self.sources_tab.subtabs.setCurrentIndex(2)
                return

            QMessageBox.information(
                self,
                "Sin notas nuevas para el Cerebro",
                f"Se procesaron {len(report.processed_source_ids)} fuente(s).\n"
                f"Notas en cuarentena (dudas de interlocutor): {report.notes_quarantined}.\n"
                "Revisa la subpestaña 'Notas cognitivas y Cuarentena' en la Pestaña 1.",
            )
            return

        if report.applied:
            extra_blocks = []
            if report.proposal.contradictions:
                extra_blocks.append(
                    "Evolución temporal / contradicciones:\n- "
                    + "\n- ".join(report.proposal.contradictions)
                )
            if report.proposal.knowledge_gaps:
                extra_blocks.append(
                    "Lagunas detectadas (temas a reforzar):\n- "
                    + "\n- ".join(report.proposal.knowledge_gaps[:3])
                )
            extra = ("\n\n" + "\n\n".join(extra_blocks)) if extra_blocks else ""
            QMessageBox.information(
                self,
                f"Cerebro Pensante actualizado (v{report.new_manual_version})",
                f"Fuentes procesadas: {len(report.processed_source_ids)}\n"
                f"Notas confirmadas de Gorka asimiladas: {report.notes_assimilated}\n"
                f"Movimientos de cartera detectados: {report.portfolio_events_assimilated}\n"
                f"Apartados a cuarentena: {report.notes_quarantined + report.portfolio_events_quarantined}\n"
                f"Resumen: {report.proposal.change_summary}{extra}\n\n"
                "Puedes inspeccionar el Manual en la Pestaña 2 y la Cartera en la Pestaña 1.",
            )
            self.tabs.setCurrentIndex(1)
            return

        self._review_and_commit_proposal(report.proposal)

    # ------------------------------------------------------------------
    # Pipeline 2: Síntesis profunda del Cerebro desde TODAS las notas asimiladas
    # ------------------------------------------------------------------
    def _start_brain_synthesis(self) -> None:
        if self._synth_worker and self._synth_worker.isRunning():
            return
        if not self._ensure_llm_configured():
            return
        self._set_busy(True, "Sintetizando el Cerebro Pensante desde todas las notas asimiladas...")
        assimilator = KnowledgeAssimilator(self.repo, self.config)
        self._synth_worker = TaskWorker(
            assimilator.synthesize_brain_from_assimilated_notes,
            pass_progress=True,
        )
        self._synth_worker.progress.connect(lambda msg: self._set_busy(True, msg))
        self._synth_worker.succeeded.connect(self._on_synthesis_succeeded)
        self._synth_worker.failed.connect(self._on_background_error)
        self._synth_worker.start()

    def _on_synthesis_succeeded(self, proposal: ConsolidationProposal) -> None:
        self._set_busy(False, "Síntesis del Cerebro lista para revisión.")
        self._review_and_commit_proposal(proposal)

    def _review_and_commit_proposal(self, proposal: ConsolidationProposal) -> None:
        dlg = ConsolidationReviewDialog(proposal, self)
        if dlg.exec() == ConsolidationReviewDialog.DialogCode.Accepted:
            assimilator = KnowledgeAssimilator(self.repo, self.config)
            new_ver = assimilator.apply_proposal(
                proposal,
                edited_sections=dlg.get_approved_sections(),
                edited_summary=dlg.get_summary(),
            )
            self._on_data_changed()
            QMessageBox.information(
                self,
                "Cerebro Pensante actualizado",
                f"Se guardó la versión v{new_ver} del Manual de Criterio de Gorka.",
            )
            self.tabs.setCurrentIndex(1)

    # ------------------------------------------------------------------
    # Pipeline 3 (Fase 2 opcional): Extracción de Ficha de Estilo (Solo Gorka)
    # ------------------------------------------------------------------
    def _start_style_extraction(self) -> None:
        if self._style_worker and self._style_worker.isRunning():
            return
        if not self._ensure_llm_configured():
            return
        self._set_busy(True, "Extrayendo Ficha de Estilo desde fuentes Solo Gorka...")
        assimilator = KnowledgeAssimilator(self.repo, self.config)
        self._style_worker = TaskWorker(
            assimilator.extract_style_from_sources,
            pass_progress=True,
        )
        self._style_worker.progress.connect(lambda msg: self._set_busy(True, msg))
        self._style_worker.succeeded.connect(self._on_style_extracted)
        self._style_worker.failed.connect(self._on_background_error)
        self._style_worker.start()

    def _on_style_extracted(self, proposal: StyleProposal) -> None:
        self._set_busy(False, "Propuesta de estilo lista.")
        dlg = StyleReviewDialog(proposal, self)
        if dlg.exec() == StyleReviewDialog.DialogCode.Accepted:
            patterns, examples = dlg.get_approved_style()
            self.repo.save_style_profile(patterns, examples)
            self.repo.mark_sources_style_extracted(proposal.source_ids)
            self.manual_tab.refresh()
            QMessageBox.information(
                self,
                "Ficha de Estilo guardada",
                f"Guardados patrones de expresión y {len(examples)} ejemplo(s) literales.",
            )

    def _on_background_error(self, err_msg: str) -> None:
        self._set_busy(False, "Operación detenida por error.")
        QMessageBox.critical(self, "Error de proceso IA", err_msg)

    def _warn_if_drive_conflict_files(self) -> None:
        conflicts = find_drive_conflict_databases()
        if not conflicts:
            return
        names = "\n".join(f"• {p.name}" for p in conflicts)
        QMessageBox.warning(
            self,
            "Copia en conflicto de Google Drive detectada",
            f"Se ha detectado al menos una copia duplicada de la base de datos en esta carpeta:\n\n"
            f"{names}\n\n"
            "Esto ocurre si dos ordenadores modificaron la base sin conexión al mismo tiempo.\n"
            "Puedes rescatar cualquier vídeo o nota nueva de ese archivo pulsando "
            "'Fusionar otra base (.db)' en la Pestaña 1 y luego borrar la copia duplicada.",
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.session_lock is not None:
            self.session_lock.release()
        super().closeEvent(event)
