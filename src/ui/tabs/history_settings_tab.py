"""Pestaña 4: Historial de Evaluaciones y Configuración (2 API Keys con respaldo 429, Proveedor Dual y Voz TTS)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src import PRIMARY_CHANNEL_URL
from src.config import (
    ANTHROPIC_SUGGESTED_MODELS,
    EDGE_TTS_SPANISH_VOICES,
    GEMINI_SUGGESTED_MODELS,
    OPENROUTER_SUGGESTED_MODELS,
    AppConfig,
    save_config,
)
from src.core.exporter import export_evaluation_to_file
from src.database.repositories import GorkiaRepository
from src.paths import get_audio_cache_dir, get_base_dir, get_config_path, get_db_path, get_exports_dir
from src.services.llm_client import LLMClient
from src.services.tts_client import TTSClient
from src.ui.widgets.audio_player import AudioPlayerBar
from src.ui.widgets.markdown_view import MarkdownView
from src.ui.workers import TaskWorker


class HistorySettingsTab(QWidget):
    """Gestiona el historial de evaluaciones y toda la configuración portable."""

    config_changed = Signal(object)
    theme_changed = Signal(str)
    open_evaluation_requested = Signal(int)
    busy_changed = Signal(bool, str)

    def __init__(self, repo: GorkiaRepository, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.config = replace(config)
        self._draft_config = replace(config)
        self._worker: TaskWorker | None = None
        self._tts_worker: TaskWorker | None = None
        self._loading_provider = False
        self._fetched_models_cache: dict[str, list[str]] = {}
        self._build_ui()
        self.refresh_history()
        self._populate_settings_from_config()

    def set_theme(self, theme: str) -> None:
        self.history_preview.set_theme(theme)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        self.subtabs = QTabWidget()
        self.subtabs.addTab(self._build_history_subtab(), "Historial de Evaluaciones")
        self.subtabs.addTab(self._build_settings_subtab(), "Configuración de IA, Automatización y Voz")
        root.addWidget(self.subtabs, 1)

    # ------------------------------------------------------------------
    # Subpestaña 4A: Historial
    # ------------------------------------------------------------------
    def _build_history_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        top = QHBoxLayout()
        self.hist_search = QLineEdit()
        self.hist_search.setPlaceholderText("Buscar en evaluaciones pasadas...")
        self.hist_search.textChanged.connect(self.refresh_history)
        top.addWidget(self.hist_search, 1)
        layout.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(["ID", "Fecha", "Título", "Modo", "Modelo IA"])
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.itemSelectionChanged.connect(self._on_history_selected)
        self.history_table.doubleClicked.connect(self._on_open_in_evaluator)

        hh = self.history_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        splitter.addWidget(self.history_table)

        self.history_preview = MarkdownView(theme=self.config.theme)
        splitter.addWidget(self.history_preview)
        splitter.setSizes([440, 580])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_open = QPushButton("Reabrir en Evaluador")
        btn_open.setProperty("variant", "primary")
        btn_open.clicked.connect(self._on_open_in_evaluator)

        btn_export = QPushButton("Exportar a .md")
        btn_export.clicked.connect(self._on_export_selected)

        btn_delete = QPushButton("Eliminar evaluación")
        btn_delete.setProperty("variant", "danger")
        btn_delete.clicked.connect(self._on_delete_evaluation)

        btn_row.addWidget(btn_open)
        btn_row.addWidget(btn_export)
        btn_row.addStretch()
        btn_row.addWidget(btn_delete)
        layout.addLayout(btn_row)
        return w

    # ------------------------------------------------------------------
    # Subpestaña 4B: Configuración
    # ------------------------------------------------------------------
    def _build_settings_subtab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSpacing(12)

        portable_card = QFrame()
        portable_card.setProperty("card", True)
        pl = QVBoxLayout(portable_card)
        lbl_p = QLabel(
            f"<b>Almacenamiento 100% portable activo</b><br>"
            f"Carpeta raíz: <code>{get_base_dir()}</code><br>"
            f"Base de datos: <code>{get_db_path().name}</code> · "
            f"Configuración: <code>{get_config_path().name}</code> · "
            f"Canal base: <a href='{PRIMARY_CHANNEL_URL}'>{PRIMARY_CHANNEL_URL}</a>"
        )
        lbl_p.setOpenExternalLinks(True)
        lbl_p.setWordWrap(True)
        pl.addWidget(lbl_p)
        layout.addWidget(portable_card)

        # Grupo 1: API de IA (soporte de 2 API Keys con failover automático + proveedor dual)
        grp_llm = QGroupBox("1. API de Inteligencia Artificial (2 API Keys de respaldo + Doble Nivel)")
        llm_form = QFormLayout(grp_llm)
        llm_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.provider_combo = QComboBox()
        self.provider_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.provider_combo.setMinimumWidth(460)
        self.provider_combo.addItem("Google Gemini (API directa — 1M contexto)", "gemini")
        self.provider_combo.addItem("Anthropic Claude (API directa — máxima precisión)", "anthropic")
        self.provider_combo.addItem("OpenRouter (multi-modelo: Claude, Gemini, DeepSeek...)", "openrouter")
        self.provider_combo.addItem("Servidor OpenAI-compatible (Ollama / LM Studio / Proxy)", "openai_compatible")
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        llm_form.addRow("Proveedor principal ('Cerebro'):", self.provider_combo)

        self.custom_url_label = QLabel("URL base API:")
        self.custom_url_edit = QLineEdit()
        self.custom_url_edit.setPlaceholderText("http://localhost:11434/v1")
        llm_form.addRow(self.custom_url_label, self.custom_url_edit)

        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("API Key 1 (principal — guardada solo en config.json local)")
        self.btn_toggle_key = QPushButton("Mostrar")
        self.btn_toggle_key.setFixedWidth(85)
        self.btn_toggle_key.clicked.connect(self._toggle_api_key_visibility)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.btn_toggle_key)
        llm_form.addRow("API Key 1 (principal):", key_row)

        key2_row = QHBoxLayout()
        self.api_key2_edit = QLineEdit()
        self.api_key2_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key2_edit.setPlaceholderText(
            "API Key 2 opcional (respaldo automático si la 1 llega a límite 429 / cuota)"
        )
        self.btn_toggle_key2 = QPushButton("Mostrar")
        self.btn_toggle_key2.setFixedWidth(85)
        self.btn_toggle_key2.clicked.connect(self._toggle_api_key2_visibility)
        key2_row.addWidget(self.api_key2_edit, 1)
        key2_row.addWidget(self.btn_toggle_key2)
        llm_form.addRow("API Key 2 (respaldo opcional):", key2_row)

        # Filtro rápido de modelos (especialmente útil con +300 modelos en OpenRouter)
        filter_row = QHBoxLayout()
        self.model_filter_edit = QLineEdit()
        self.model_filter_edit.setPlaceholderText(
            "Filtrar lista de modelos (ej.: free, deepseek, qwen, gemini, llama)..."
        )
        self.model_filter_edit.textChanged.connect(self._apply_model_list_filter)
        self.chk_only_free = QCheckBox("Solo gratuitos (:free)")
        self.chk_only_free.toggled.connect(self._apply_model_list_filter)
        filter_row.addWidget(self.model_filter_edit, 1)
        filter_row.addWidget(self.chk_only_free)
        llm_form.addRow("Filtrar modelos:", filter_row)

        self.main_model_combo = self._create_wide_model_combo()
        llm_form.addRow("Modelo principal ('Cerebro'):", self.main_model_combo)

        self.fast_model_combo = self._create_wide_model_combo()
        self.fast_model_combo.setToolTip(
            "Opcional: modelo rápido/económico para extraer notas de vídeos largos en este proveedor."
        )
        llm_form.addRow("Modelo extracción rápida (opcional):", self.fast_model_combo)

        self.ext_provider_combo = QComboBox()
        self.ext_provider_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ext_provider_combo.setMinimumWidth(460)
        self.ext_provider_combo.addItem("Usar el mismo proveedor que el principal", "same")
        self.ext_provider_combo.addItem("Usar Google Gemini (con su propia API Key) para leer vídeos", "gemini")
        self.ext_provider_combo.addItem("Usar Anthropic Claude (con su propia API Key) para leer vídeos", "anthropic")
        self.ext_provider_combo.addItem("Usar OpenRouter (con su propia API Key) para leer vídeos", "openrouter")
        self.ext_provider_combo.addItem("Usar OpenAI-compatible para leer vídeos", "openai_compatible")
        self.ext_provider_combo.setToolTip(
            "Te permite combinar 2 proveedores distintos (ej. API Key de Gemini leyendo vídeos + API Key de Claude/OpenRouter pensando)."
        )
        llm_form.addRow("Proveedor para extracción de vídeos:", self.ext_provider_combo)

        hint_keys = QLabel(
            "Tip: Cada proveedor guarda sus propias API Keys por separado. Puedes poner 2 claves en el "
            "mismo proveedor (salto automático ante error 429) y/o combinar un proveedor leyendo vídeos y otro como Cerebro."
        )
        hint_keys.setProperty("role", "subtitle")
        hint_keys.setWordWrap(True)
        llm_form.addRow("", hint_keys)

        temp_row = QHBoxLayout()
        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 1.0)
        self.temp_spin.setSingleStep(0.05)
        self.temp_spin.setDecimals(2)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(20, 600)
        self.timeout_spin.setSuffix(" s")
        temp_row.addWidget(QLabel("Temperatura:"))
        temp_row.addWidget(self.temp_spin)
        temp_row.addSpacing(16)
        temp_row.addWidget(QLabel("Timeout:"))
        temp_row.addWidget(self.timeout_spin)
        temp_row.addStretch()
        llm_form.addRow("Parámetros:", temp_row)

        llm_btn_row = QHBoxLayout()
        self.btn_fetch_models = QPushButton("Cargar modelos disponibles de la API")
        self.btn_fetch_models.clicked.connect(self._on_fetch_models)
        self.btn_test_llm = QPushButton("Probar conexión")
        self.btn_test_llm.setProperty("variant", "accent")
        self.btn_test_llm.clicked.connect(self._on_test_connection)
        llm_btn_row.addWidget(self.btn_fetch_models)
        llm_btn_row.addWidget(self.btn_test_llm)
        llm_btn_row.addStretch()
        llm_form.addRow("", llm_btn_row)
        layout.addWidget(grp_llm)

        # Grupo 2: Automatización y FTS5
        grp_auto = QGroupBox("2. Capa de Automatización de Contexto y FTS5")
        auto_form = QFormLayout(grp_auto)
        auto_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.auto_mode_combo = QComboBox()
        self.auto_mode_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.auto_mode_combo.setMinimumWidth(460)
        self.auto_mode_combo.addItem(
            "Automático con respaldo y cuarentena de dudas (Recomendado)",
            "auto_with_quarantine",
        )
        self.auto_mode_combo.addItem(
            "Asistido (mostrar diálogo de revisión siempre antes de guardar)",
            "assisted",
        )
        auto_form.addRow("Modo de asimilación:", self.auto_mode_combo)

        self.chk_auto_on_import = QCheckBox(
            "Lanzar asimilación automáticamente justo después de importar una fuente nueva"
        )
        auto_form.addRow("", self.chk_auto_on_import)

        fts_row = QHBoxLayout()
        self.spin_top_notes = QSpinBox()
        self.spin_top_notes.setRange(0, 40)
        self.spin_top_chunks = QSpinBox()
        self.spin_top_chunks.setRange(0, 30)
        fts_row.addWidget(QLabel("Top notas FTS5:"))
        fts_row.addWidget(self.spin_top_notes)
        fts_row.addSpacing(16)
        fts_row.addWidget(QLabel("Top fragmentos FTS5:"))
        fts_row.addWidget(self.spin_top_chunks)
        fts_row.addStretch()
        auto_form.addRow("Recuperación:", fts_row)
        layout.addWidget(grp_auto)

        # Grupo 3: Voz / TTS (Gratis integrada con Microsoft Edge Neural + ElevenLabs / Fish Audio)
        grp_tts = QGroupBox("3. Configuración de Voz / TTS (Gratis integrada en español + APIs opcionales)")
        tts_form = QFormLayout(grp_tts)
        tts_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.tts_provider_combo = QComboBox()
        self.tts_provider_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tts_provider_combo.setMinimumWidth(460)
        self.tts_provider_combo.addItem(
            "Gratis integrado — Microsoft Edge Neural (Español, sin API Key · 0 €)",
            "edge_tts",
        )
        self.tts_provider_combo.addItem("ElevenLabs (HTTP — API Key propia / voz clonada)", "elevenlabs")
        self.tts_provider_combo.addItem("Fish Audio (HTTP — API Key propia / voz clonada)", "fish_audio")
        self.tts_provider_combo.currentIndexChanged.connect(self._on_tts_provider_changed)
        tts_form.addRow("Proveedor TTS:", self.tts_provider_combo)

        self.lbl_edge_voice = QLabel("Voz gratuita en español:")
        self.edge_voice_combo = QComboBox()
        self.edge_voice_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.edge_voice_combo.setMinimumWidth(460)
        for voice_code, voice_label in EDGE_TTS_SPANISH_VOICES:
            self.edge_voice_combo.addItem(f"{voice_label} [{voice_code}]", voice_code)
        tts_form.addRow(self.lbl_edge_voice, self.edge_voice_combo)

        self.lbl_tts_key = QLabel("API Key TTS:")
        self.tts_key_container = QWidget()
        tts_key_row = QHBoxLayout(self.tts_key_container)
        tts_key_row.setContentsMargins(0, 0, 0, 0)
        self.tts_key_edit = QLineEdit()
        self.tts_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.tts_key_edit.setPlaceholderText("API Key de ElevenLabs o Fish Audio")
        self.btn_toggle_tts_key = QPushButton("Mostrar")
        self.btn_toggle_tts_key.setFixedWidth(85)
        self.btn_toggle_tts_key.clicked.connect(self._toggle_tts_key_visibility)
        tts_key_row.addWidget(self.tts_key_edit, 1)
        tts_key_row.addWidget(self.btn_toggle_tts_key)
        tts_form.addRow(self.lbl_tts_key, self.tts_key_container)

        self.lbl_tts_voice_id = QLabel("Voice ID:")
        self.tts_voice_edit = QLineEdit()
        self.tts_voice_edit.setPlaceholderText("voice_id / reference_id")
        tts_form.addRow(self.lbl_tts_voice_id, self.tts_voice_edit)

        self.chk_tts_summary = QCheckBox(
            "Generar versión locutable limpia (sin tablas Markdown) antes de enviar a voz"
        )
        tts_form.addRow("", self.chk_tts_summary)

        tts_btn_row = QHBoxLayout()
        self.btn_test_tts = QPushButton("Probar voz ahora")
        self.btn_test_tts.setProperty("variant", "accent")
        self.btn_test_tts.clicked.connect(self._on_test_voice)
        tts_btn_row.addWidget(self.btn_test_tts)
        tts_btn_row.addStretch()
        tts_form.addRow("", tts_btn_row)

        self.tts_test_player = AudioPlayerBar()
        self.tts_test_player.setVisible(False)
        tts_form.addRow("", self.tts_test_player)
        layout.addWidget(grp_tts)

        # Grupo 4: Apariencia
        grp_ui = QGroupBox("4. Apariencia")
        ui_form = QFormLayout(grp_ui)
        ui_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Modo Oscuro", "dark")
        self.theme_combo.addItem("Modo Claro", "light")
        ui_form.addRow("Tema visual:", self.theme_combo)
        layout.addWidget(grp_ui)

        save_row = QHBoxLayout()
        save_row.addStretch()
        btn_save = QPushButton("Guardar configuración en config.json")
        btn_save.setProperty("variant", "primary")
        btn_save.setMinimumHeight(38)
        btn_save.clicked.connect(self._on_save_settings)
        save_row.addWidget(btn_save)
        layout.addLayout(save_row)
        layout.addStretch()

        scroll.setWidget(container)
        return scroll

    # ------------------------------------------------------------------
    # Historial
    # ------------------------------------------------------------------
    def refresh_history(self) -> None:
        rows = self.repo.list_evaluations(self.hist_search.text())
        self._history_cache = rows
        self.history_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            mode_txt = "Estilo (2p)" if row["response_mode"] == "styled" else "Neutro"
            if row.get("audio_rel_path"):
                mode_txt += " · MP3"
            values = [
                f"#{row['id']}",
                row["evaluation_date"] or row["created_at"][:10],
                row["title"],
                mode_txt,
                f"{row['llm_provider']} · {row['llm_model']}",
            ]
            for c_idx, val in enumerate(values):
                item = QTableWidgetItem(val)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
                self.history_table.setItem(r_idx, c_idx, item)

    def _selected_eval_id(self) -> int | None:
        row = self.history_table.currentRow()
        if row < 0:
            return None
        item = self.history_table.item(row, 0)
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _on_history_selected(self) -> None:
        eid = self._selected_eval_id()
        if not eid:
            self.history_preview.set_markdown("")
            return
        record = self.repo.get_evaluation(eid)
        if record:
            self.history_preview.set_markdown(record.get("final_output_md", ""))

    def _on_open_in_evaluator(self) -> None:
        eid = self._selected_eval_id()
        if eid:
            self.open_evaluation_requested.emit(eid)

    def _on_export_selected(self) -> None:
        eid = self._selected_eval_id()
        if not eid:
            return
        record = self.repo.get_evaluation(eid)
        if not record:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar evaluación a Markdown",
            str(get_exports_dir(create=True) / f"evaluacion_{eid}.md"),
            "Markdown (*.md)",
        )
        if dest:
            export_evaluation_to_file(record, Path(dest))
            QMessageBox.information(self, "Exportado", f"Guardado en:\n{dest}")

    def _on_delete_evaluation(self) -> None:
        eid = self._selected_eval_id()
        if not eid:
            return
        ans = QMessageBox.question(self, "Eliminar evaluación", f"¿Eliminar la evaluación #{eid}?")
        if ans == QMessageBox.StandardButton.Yes:
            self.repo.delete_evaluation(eid)
            self.history_preview.set_markdown("")
            self.refresh_history()

    # ------------------------------------------------------------------
    # Configuración multi-proveedor (2 API Keys + proveedor extracción dual)
    # ------------------------------------------------------------------
    def _populate_settings_from_config(self) -> None:
        self._loading_provider = True
        try:
            self._draft_config = replace(self.config)
            idx = self.provider_combo.findData(self._draft_config.llm_provider)
            if idx >= 0:
                self.provider_combo.setCurrentIndex(idx)
            self._current_provider_key = self._draft_config.llm_provider
            self._load_provider_fields(self._current_provider_key)

            ext_idx = self.ext_provider_combo.findData(self._draft_config.extraction_provider)
            if ext_idx >= 0:
                self.ext_provider_combo.setCurrentIndex(ext_idx)

            self.temp_spin.setValue(float(self._draft_config.llm_temperature))
            self.timeout_spin.setValue(int(self._draft_config.llm_timeout_seconds))

            am_idx = self.auto_mode_combo.findData(self._draft_config.automation_mode)
            if am_idx >= 0:
                self.auto_mode_combo.setCurrentIndex(am_idx)
            self.chk_auto_on_import.setChecked(bool(self._draft_config.auto_assimilate_on_import))
            self.spin_top_notes.setValue(int(self._draft_config.fts_top_k_notes))
            self.spin_top_chunks.setValue(int(self._draft_config.fts_top_k_chunks))

            tp_idx = self.tts_provider_combo.findData(self._draft_config.tts_provider)
            if tp_idx >= 0:
                self.tts_provider_combo.setCurrentIndex(tp_idx)
            ev_idx = self.edge_voice_combo.findData(self._draft_config.edge_tts_voice)
            if ev_idx >= 0:
                self.edge_voice_combo.setCurrentIndex(ev_idx)
            self.tts_key_edit.setText(self._draft_config.tts_api_key)
            self.tts_voice_edit.setText(self._draft_config.tts_voice_id)
            self.chk_tts_summary.setChecked(bool(self._draft_config.tts_use_spoken_summary))
            self._on_tts_provider_changed()

            th_idx = self.theme_combo.findData(self._draft_config.theme)
            if th_idx >= 0:
                self.theme_combo.setCurrentIndex(th_idx)
        finally:
            self._loading_provider = False

    def _stash_current_provider_fields(self) -> None:
        prov = getattr(self, "_current_provider_key", self._draft_config.llm_provider)
        key1 = self.api_key_edit.text().strip()
        key2 = self.api_key2_edit.text().strip()
        main_m = self.main_model_combo.currentText().strip()
        fast_m = self.fast_model_combo.currentText().strip()

        if prov == "gemini":
            self._draft_config.gemini_api_key = key1
            self._draft_config.gemini_api_key_backup = key2
            self._draft_config.gemini_model = main_m
            self._draft_config.gemini_extraction_model = fast_m
        elif prov == "anthropic":
            self._draft_config.anthropic_api_key = key1
            self._draft_config.anthropic_api_key_backup = key2
            self._draft_config.anthropic_model = main_m
            self._draft_config.anthropic_extraction_model = fast_m
        elif prov == "openrouter":
            self._draft_config.openrouter_api_key = key1
            self._draft_config.openrouter_api_key_backup = key2
            self._draft_config.openrouter_model = main_m
            self._draft_config.openrouter_extraction_model = fast_m
        elif prov == "openai_compatible":
            self._draft_config.custom_base_url = self.custom_url_edit.text().strip()
            self._draft_config.custom_api_key = key1
            self._draft_config.custom_api_key_backup = key2
            self._draft_config.custom_model = main_m
            self._draft_config.custom_extraction_model = fast_m

    def _create_wide_model_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.setMinimumWidth(480)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(46)
        combo.setMaxVisibleItems(18)
        combo.view().setMinimumWidth(640)
        combo.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        completer = combo.completer()
        if completer:
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        return combo

    def _default_models_for_provider(self, prov: str) -> list[str]:
        if prov == "gemini":
            return list(GEMINI_SUGGESTED_MODELS)
        if prov == "anthropic":
            return list(ANTHROPIC_SUGGESTED_MODELS)
        if prov == "openrouter":
            return list(OPENROUTER_SUGGESTED_MODELS)
        return []

    def _populate_model_combos(
        self,
        model_list: list[str],
        *,
        keep_main: str,
        keep_fast: str,
    ) -> None:
        self.main_model_combo.blockSignals(True)
        self.fast_model_combo.blockSignals(True)
        try:
            self.main_model_combo.clear()
            self.fast_model_combo.clear()
            self.fast_model_combo.addItem("")
            for m in model_list:
                self.main_model_combo.addItem(m)
                self.fast_model_combo.addItem(m)
            self.main_model_combo.setCurrentText(keep_main)
            self.fast_model_combo.setCurrentText(keep_fast)
            self.main_model_combo.setToolTip(keep_main)
            self.fast_model_combo.setToolTip(keep_fast)
        finally:
            self.main_model_combo.blockSignals(False)
            self.fast_model_combo.blockSignals(False)

    def _apply_model_list_filter(self) -> None:
        prov = getattr(self, "_current_provider_key", self._draft_config.llm_provider)
        base_list = self._fetched_models_cache.get(prov) or self._default_models_for_provider(prov)
        needle = self.model_filter_edit.text().strip().lower()
        only_free = self.chk_only_free.isVisible() and self.chk_only_free.isChecked()

        filtered: list[str] = []
        for m in base_list:
            ml = m.lower()
            if only_free and not (ml.endswith(":free") or ml == "openrouter/free"):
                continue
            if needle and needle not in ml:
                continue
            filtered.append(m)

        # Poner primero openrouter/free y modelos gratuitos para comodidad
        if prov == "openrouter":
            filtered.sort(
                key=lambda x: (
                    0 if x == "openrouter/free" else (1 if x.endswith(":free") else 2),
                    x.lower(),
                )
            )

        self._populate_model_combos(
            filtered,
            keep_main=self.main_model_combo.currentText(),
            keep_fast=self.fast_model_combo.currentText(),
        )

    def _load_provider_fields(self, prov: str, fetched_models: list[str] | None = None) -> None:
        is_custom = prov == "openai_compatible"
        self.custom_url_label.setVisible(is_custom)
        self.custom_url_edit.setVisible(is_custom)
        self.chk_only_free.setVisible(prov == "openrouter")

        if prov == "gemini":
            key1 = self._draft_config.gemini_api_key
            key2 = self._draft_config.gemini_api_key_backup
            main_m = self._draft_config.gemini_model
            fast_m = self._draft_config.gemini_extraction_model
        elif prov == "anthropic":
            key1 = self._draft_config.anthropic_api_key
            key2 = self._draft_config.anthropic_api_key_backup
            main_m = self._draft_config.anthropic_model
            fast_m = self._draft_config.anthropic_extraction_model
        elif prov == "openrouter":
            key1 = self._draft_config.openrouter_api_key
            key2 = self._draft_config.openrouter_api_key_backup
            main_m = self._draft_config.openrouter_model
            fast_m = self._draft_config.openrouter_extraction_model
        else:
            self.custom_url_edit.setText(self._draft_config.custom_base_url)
            key1 = self._draft_config.custom_api_key
            key2 = self._draft_config.custom_api_key_backup
            main_m = self._draft_config.custom_model
            fast_m = self._draft_config.custom_extraction_model

        self.api_key_edit.setText(key1)
        self.api_key2_edit.setText(key2)
        if fetched_models is not None:
            self._fetched_models_cache[prov] = list(fetched_models)

        base_list = self._fetched_models_cache.get(prov) or self._default_models_for_provider(prov)
        self._populate_model_combos(base_list, keep_main=main_m, keep_fast=fast_m)
        if self.model_filter_edit.text().strip() or (self.chk_only_free.isVisible() and self.chk_only_free.isChecked()):
            self._apply_model_list_filter()

    def _on_provider_changed(self) -> None:
        if self._loading_provider:
            return
        self._stash_current_provider_fields()
        new_prov = self.provider_combo.currentData()
        self._current_provider_key = new_prov
        self._draft_config.llm_provider = new_prov
        self._load_provider_fields(new_prov)

    def _toggle_api_key_visibility(self) -> None:
        if self.api_key_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_key.setText("Ocultar")
        else:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_key.setText("Mostrar")

    def _toggle_api_key2_visibility(self) -> None:
        if self.api_key2_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.api_key2_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_key2.setText("Ocultar")
        else:
            self.api_key2_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_key2.setText("Mostrar")

    def _on_tts_provider_changed(self) -> None:
        is_free_edge = self.tts_provider_combo.currentData() == "edge_tts"
        self.lbl_edge_voice.setVisible(is_free_edge)
        self.edge_voice_combo.setVisible(is_free_edge)
        self.lbl_tts_key.setVisible(not is_free_edge)
        self.tts_key_container.setVisible(not is_free_edge)
        self.lbl_tts_voice_id.setVisible(not is_free_edge)
        self.tts_voice_edit.setVisible(not is_free_edge)

    def _toggle_tts_key_visibility(self) -> None:
        if self.tts_key_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.tts_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_tts_key.setText("Ocultar")
        else:
            self.tts_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_tts_key.setText("Mostrar")

    def _collect_config_from_ui(self) -> AppConfig:
        self._stash_current_provider_fields()
        cfg = replace(self._draft_config)
        cfg.llm_provider = self.provider_combo.currentData()
        cfg.extraction_provider = self.ext_provider_combo.currentData()
        cfg.llm_temperature = round(float(self.temp_spin.value()), 2)
        cfg.llm_timeout_seconds = int(self.timeout_spin.value())
        cfg.automation_mode = self.auto_mode_combo.currentData()
        cfg.auto_assimilate_on_import = self.chk_auto_on_import.isChecked()
        cfg.fts_top_k_notes = int(self.spin_top_notes.value())
        cfg.fts_top_k_chunks = int(self.spin_top_chunks.value())
        cfg.tts_provider = self.tts_provider_combo.currentData()
        cfg.edge_tts_voice = self.edge_voice_combo.currentData() or "es-ES-AlvaroNeural"
        cfg.tts_api_key = self.tts_key_edit.text().strip()
        cfg.tts_voice_id = self.tts_voice_edit.text().strip()
        cfg.tts_use_spoken_summary = self.chk_tts_summary.isChecked()
        cfg.theme = self.theme_combo.currentData()
        return cfg

    def _on_save_settings(self) -> None:
        old_theme = self.config.theme
        self.config = self._collect_config_from_ui()
        self._draft_config = replace(self.config)
        save_config(self.config)
        self.config_changed.emit(self.config)
        if self.config.theme != old_theme:
            self.theme_changed.emit(self.config.theme)
        QMessageBox.information(
            self,
            "Configuración guardada",
            f"Ajustes guardados de forma portable en:\n{get_config_path()}",
        )

    def _on_fetch_models(self) -> None:
        cfg = self._collect_config_from_ui()
        self.btn_fetch_models.setEnabled(False)
        self.busy_changed.emit(True, f"Consultando modelos disponibles en {cfg.llm_provider}...")

        client = LLMClient(cfg)
        self._worker = TaskWorker(client.list_available_models)
        self._worker.succeeded.connect(self._on_models_loaded)
        self._worker.failed.connect(self._on_net_error)
        self._worker.start()

    def _on_models_loaded(self, models: list[str]) -> None:
        self.btn_fetch_models.setEnabled(True)
        prov = getattr(self, "_current_provider_key", self._draft_config.llm_provider)
        self._fetched_models_cache[prov] = list(models)
        free_count = sum(1 for m in models if m.endswith(":free") or m == "openrouter/free")
        self.busy_changed.emit(False, f"Se cargaron {len(models)} modelos desde la API.")
        if not models:
            QMessageBox.information(self, "Sin modelos", "La API no devolvió ningún modelo.")
            return
        self._apply_model_list_filter()
        extra = (
            f"\n({free_count} modelos gratuitos disponibles — marca 'Solo gratuitos (:free)' para ver solo esos.)"
            if prov == "openrouter" and free_count > 0
            else ""
        )
        QMessageBox.information(
            self,
            "Modelos actualizados",
            f"Se cargaron {len(models)} modelos disponibles en directo desde la API.{extra}",
        )

    def _on_test_connection(self) -> None:
        cfg = self._collect_config_from_ui()
        self.btn_test_llm.setEnabled(False)
        self.busy_changed.emit(True, f"Probando conexión con {cfg.llm_provider}...")

        client = LLMClient(cfg)
        self._worker = TaskWorker(client.test_connection)
        self._worker.succeeded.connect(self._on_test_ok)
        self._worker.failed.connect(self._on_net_error)
        self._worker.start()

    def _on_test_ok(self, message: str) -> None:
        self.btn_test_llm.setEnabled(True)
        self.busy_changed.emit(False, message)
        QMessageBox.information(self, "Conexión exitosa", message)

    def _on_test_voice(self) -> None:
        cfg = self._collect_config_from_ui()
        self.btn_test_tts.setEnabled(False)
        self.busy_changed.emit(True, f"Probando voz en {cfg.tts_provider}...")

        out_path = get_audio_cache_dir(create=True) / "voice_test.mp3"
        client = TTSClient(cfg)
        self._tts_worker = TaskWorker(client.test_voice, out_path)
        self._tts_worker.succeeded.connect(lambda _res: self._on_voice_test_ok(out_path))
        self._tts_worker.failed.connect(self._on_voice_test_error)
        self._tts_worker.start()

    def _on_voice_test_ok(self, out_path: Path) -> None:
        self.btn_test_tts.setEnabled(True)
        self.busy_changed.emit(False, "Prueba de voz generada correctamente.")
        self.tts_test_player.setVisible(True)
        self.tts_test_player.load_file(out_path, auto_play=True, label="Prueba de voz")

    def _on_voice_test_error(self, err_msg: str) -> None:
        self.btn_test_tts.setEnabled(True)
        self.busy_changed.emit(False, "Error en prueba de voz.")
        QMessageBox.critical(self, "Error de Voz / TTS", err_msg)

    def _on_net_error(self, err_msg: str) -> None:
        self.btn_fetch_models.setEnabled(True)
        self.btn_test_llm.setEnabled(True)
        self.busy_changed.emit(False, "Error de conexión.")
        QMessageBox.critical(self, "Error de API", err_msg)
