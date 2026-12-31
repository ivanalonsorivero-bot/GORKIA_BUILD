"""Pestaña 1: Fuentes (Base de Conocimiento), Inbox Portable y Notas Cognitivas / Cuarentena."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.config import AppConfig
from src.core.ingestion import ingest_file, ingest_text, scan_inbox_files
from src.database.repositories import GorkiaRepository
from src.paths import get_base_dir, get_inbox_dir
from src.ui.widgets.review_dialog import (
    ImportMetadataDialog,
    NoteEditorDialog,
    PasteSourceDialog,
    SourceViewerDialog,
)

NOTE_TYPE_LABELS = {
    "principle": "Principio",
    "red_flag": "Red Flag",
    "heuristic": "Heurística",
    "methodology": "Metodología",
    "asset_case": "Caso histórico",
    "style_cue": "Estilo",
}

NOTE_STATUS_LABELS = {
    "assimilated": "Asimilada",
    "quarantine": "Cuarentena",
    "rejected": "Descartada",
}

FOCUS_SHORT_BADGES = {
    "general": "",
    "portfolio_moves": "[Rotación] ",
    "asset_deep_dive": "[Análisis] ",
    "qa_stream": "[Q&A] ",
}

PORTFOLIO_ACTION_UI_LABELS = {
    "buy": "Compra / Entrada",
    "add": "Ampliación",
    "hold": "En cartera (Mantiene)",
    "trim": "Reducción parcial",
    "sell": "Venta / Salida",
    "rotate": "Rotación",
    "watchlist": "En radar / Vigilancia",
}


class SourcesTab(QWidget):
    """Gestión de fuentes, bandeja portable inbox_contexto/ y notas cognitivas causales de Gorka."""

    data_changed = Signal()
    assimilate_requested = Signal(object, str, bool)  # source_ids | None, mode, reextract

    def __init__(self, repo: GorkiaRepository, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.config = config
        self._build_ui()
        self.refresh()

    def set_config(self, config: AppConfig) -> None:
        self.config = config

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        header_card = QFrame()
        header_card.setProperty("card", True)
        h_layout = QVBoxLayout(header_card)

        top_row = QHBoxLayout()
        title_box = QVBoxLayout()
        lbl_title = QLabel("Fuentes de Gorka y Extracción Cognitiva")
        lbl_title.setProperty("role", "title")
        self.stats_label = QLabel("")
        self.stats_label.setProperty("role", "subtitle")
        title_box.addWidget(lbl_title)
        title_box.addWidget(self.stats_label)
        top_row.addLayout(title_box, 1)

        self.btn_assimilate_pending = QPushButton("Asimilar fuentes pendientes")
        self.btn_assimilate_pending.setProperty("variant", "accent")
        self.btn_assimilate_pending.clicked.connect(self._on_assimilate_pending)
        top_row.addWidget(self.btn_assimilate_pending)
        h_layout.addLayout(top_row)

        action_row = QHBoxLayout()
        btn_youtube = QPushButton("Extraer desde URL de YouTube")
        btn_youtube.setProperty("variant", "primary")
        btn_youtube.setToolTip(
            "Pega el enlace de un vídeo de YouTube para extraer automáticamente título, fecha y transcripción."
        )
        btn_youtube.clicked.connect(lambda: self._on_paste_source(focus_youtube_url=True))

        btn_import = QPushButton("Importar archivos (.txt / .md / .pdf / .srt / .vtt)")
        btn_import.clicked.connect(self._on_import_files)

        btn_paste = QPushButton("Pegar texto / nota libre")
        btn_paste.clicked.connect(lambda: self._on_paste_source(focus_youtube_url=False))

        btn_inbox = QPushButton("Escanear inbox_contexto/")
        btn_inbox.setToolTip(
            "Escanea la carpeta portable inbox_contexto/ junto al ejecutable e importa archivos nuevos."
        )
        btn_inbox.clicked.connect(self._on_scan_inbox)

        btn_merge_db = QPushButton("Fusionar otra base (.db)")
        btn_merge_db.setToolTip(
            "Importa vídeos, notas y movimientos de cartera nuevos desde otro archivo criterio_y_datos.db "
            "(ideal si alguien trabajó en una copia en su disco duro o hubo una copia en conflicto)."
        )
        btn_merge_db.clicked.connect(self._on_merge_external_db)

        action_row.addWidget(btn_youtube)
        action_row.addWidget(btn_import)
        action_row.addWidget(btn_paste)
        action_row.addWidget(btn_inbox)
        action_row.addWidget(btn_merge_db)
        action_row.addStretch()
        h_layout.addLayout(action_row)
        root.addWidget(header_card)

        self.subtabs = QTabWidget()
        self.subtabs.addTab(self._build_sources_subtab(), "Fuentes indexadas (FTS5)")
        self.subtabs.addTab(self._build_notes_subtab(), "Notas cognitivas y Cuarentena")
        self.subtabs.addTab(self._build_portfolio_subtab(), "Cartera y Movimientos de Gorka")
        root.addWidget(self.subtabs, 1)

    def _build_sources_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        filter_row = QHBoxLayout()
        self.src_search = QLineEdit()
        self.src_search.setPlaceholderText("Buscar por título, origen, fecha o contenido...")
        self.src_search.textChanged.connect(self.refresh_sources_table)

        self.src_status_filter = QComboBox()
        self.src_status_filter.addItem("Todas las fuentes", "all")
        self.src_status_filter.addItem("Pendientes de asimilar", "pending")
        self.src_status_filter.addItem("Ya asimiladas", "assimilated")
        self.src_status_filter.currentIndexChanged.connect(self.refresh_sources_table)

        filter_row.addWidget(self.src_search, 1)
        filter_row.addWidget(self.src_status_filter)
        layout.addLayout(filter_row)

        self.sources_table = QTableWidget(0, 8)
        self.sources_table.setHorizontalHeaderLabels(
            ["ID", "Título", "Fecha", "Origen", "Interlocutores", "Estado", "Frag.", "Notas"]
        )
        self.sources_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sources_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.sources_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sources_table.setAlternatingRowColors(True)
        self.sources_table.verticalHeader().setVisible(False)
        self.sources_table.doubleClicked.connect(self._on_view_source)

        hdr = self.sources_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.sources_table, 1)

        btn_row = QHBoxLayout()
        btn_view = QPushButton("Ver / Editar metadatos")
        btn_view.clicked.connect(self._on_view_source)

        btn_assim_sel = QPushButton("Asimilar seleccionadas")
        btn_assim_sel.setProperty("variant", "accent")
        btn_assim_sel.clicked.connect(self._on_assimilate_selected)

        btn_reset = QPushButton("Re-marcar como pendiente")
        btn_reset.clicked.connect(self._on_reset_pending)

        btn_del = QPushButton("Eliminar fuente")
        btn_del.setProperty("variant", "danger")
        btn_del.clicked.connect(self._on_delete_source)

        btn_row.addWidget(btn_view)
        btn_row.addWidget(btn_assim_sel)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch()
        btn_row.addWidget(btn_del)
        layout.addLayout(btn_row)
        return w

    def _build_notes_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        filter_row = QHBoxLayout()
        self.note_search = QLineEdit()
        self.note_search.setPlaceholderText("Buscar en principios, cadenas causales, excepciones, activos o citas...")
        self.note_search.textChanged.connect(self.refresh_notes_table)

        self.note_status_filter = QComboBox()
        self.note_status_filter.addItem("Todos los estados", "all")
        self.note_status_filter.addItem("Asimiladas (activas)", "assimilated")
        self.note_status_filter.addItem("Cuarentena (revisar dudas)", "quarantine")
        self.note_status_filter.addItem("Descartadas", "rejected")
        self.note_status_filter.currentIndexChanged.connect(self.refresh_notes_table)

        self.note_type_filter = QComboBox()
        self.note_type_filter.addItem("Todos los tipos", "all")
        for key, label in NOTE_TYPE_LABELS.items():
            self.note_type_filter.addItem(label, key)
        self.note_type_filter.currentIndexChanged.connect(self.refresh_notes_table)

        filter_row.addWidget(self.note_search, 1)
        filter_row.addWidget(self.note_status_filter)
        filter_row.addWidget(self.note_type_filter)
        layout.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Vertical)

        self.notes_table = QTableWidget(0, 7)
        self.notes_table.setHorizontalHeaderLabels(
            ["ID", "Tipo", "Estado", "Fecha", "Activo / Tema", "Título / Patrón cognitivo", "Fuente"]
        )
        self.notes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.notes_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.notes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.notes_table.setAlternatingRowColors(True)
        self.notes_table.verticalHeader().setVisible(False)
        self.notes_table.itemSelectionChanged.connect(self._on_note_selected)
        self.notes_table.doubleClicked.connect(self._on_edit_note)

        nhdr = self.notes_table.horizontalHeader()
        nhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        nhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        nhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        nhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        nhdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        nhdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        nhdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        splitter.addWidget(self.notes_table)

        self.note_detail = QPlainTextEdit()
        self.note_detail.setReadOnly(True)
        self.note_detail.setPlaceholderText(
            "Selecciona una nota para inspeccionar CÓMO llega Gorka a esa conclusión (cadena causal, excepciones, condiciones y cita literal)..."
        )
        splitter.addWidget(self.note_detail)
        splitter.setSizes([310, 190])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_approve = QPushButton("Aprobar al cerebro")
        btn_approve.setProperty("variant", "accent")
        btn_approve.clicked.connect(lambda: self._change_selected_note_status("assimilated"))

        btn_edit = QPushButton("Editar nota")
        btn_edit.clicked.connect(self._on_edit_note)

        btn_reject = QPushButton("Descartar nota")
        btn_reject.clicked.connect(lambda: self._change_selected_note_status("rejected"))

        btn_del = QPushButton("Eliminar nota")
        btn_del.setProperty("variant", "danger")
        btn_del.clicked.connect(self._on_delete_note)

        btn_row.addWidget(btn_approve)
        btn_row.addWidget(btn_edit)
        btn_row.addWidget(btn_reject)
        btn_row.addStretch()
        btn_row.addWidget(btn_del)
        layout.addLayout(btn_row)
        return w

    def _build_portfolio_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        filter_row = QHBoxLayout()
        self.port_search = QLineEdit()
        self.port_search.setPlaceholderText(
            "Buscar por empresa/activo, ticker, activo contraparte de rotación o motivo..."
        )
        self.port_search.textChanged.connect(self.refresh_portfolio_table)

        self.port_action_filter = QComboBox()
        self.port_action_filter.addItem("Todos los movimientos", "all")
        for key, label in PORTFOLIO_ACTION_UI_LABELS.items():
            self.port_action_filter.addItem(label, key)
        self.port_action_filter.currentIndexChanged.connect(self.refresh_portfolio_table)

        self.port_status_filter = QComboBox()
        self.port_status_filter.addItem("Todos los estados", "all")
        self.port_status_filter.addItem("Confirmados (activos)", "assimilated")
        self.port_status_filter.addItem("Cuarentena (dudas)", "quarantine")
        self.port_status_filter.addItem("Descartados", "rejected")
        self.port_status_filter.currentIndexChanged.connect(self.refresh_portfolio_table)

        filter_row.addWidget(self.port_search, 1)
        filter_row.addWidget(self.port_action_filter)
        filter_row.addWidget(self.port_status_filter)
        layout.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Vertical)

        self.portfolio_table = QTableWidget(0, 8)
        self.portfolio_table.setHorizontalHeaderLabels(
            [
                "ID",
                "Fecha",
                "Activo / Empresa",
                "Movimiento",
                "Contraparte rotación",
                "Condiciones / Peso",
                "Motivo de Gorka",
                "Fuente",
            ]
        )
        self.portfolio_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.portfolio_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.portfolio_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.portfolio_table.setAlternatingRowColors(True)
        self.portfolio_table.verticalHeader().setVisible(False)
        self.portfolio_table.itemSelectionChanged.connect(self._on_portfolio_selected)

        phdr = self.portfolio_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        splitter.addWidget(self.portfolio_table)

        self.portfolio_detail = QPlainTextEdit()
        self.portfolio_detail.setReadOnly(True)
        self.portfolio_detail.setPlaceholderText(
            "Selecciona un movimiento para ver el motivo completo de Gorka, condiciones/precio en esa fecha y la cita literal..."
        )
        splitter.addWidget(self.portfolio_detail)
        splitter.setSizes([320, 170])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_p_approve = QPushButton("Confirmar movimiento")
        btn_p_approve.setProperty("variant", "accent")
        btn_p_approve.clicked.connect(lambda: self._change_selected_portfolio_status("assimilated"))

        btn_p_reject = QPushButton("Descartar")
        btn_p_reject.clicked.connect(lambda: self._change_selected_portfolio_status("rejected"))

        btn_p_del = QPushButton("Eliminar registro")
        btn_p_del.setProperty("variant", "danger")
        btn_p_del.clicked.connect(self._on_delete_portfolio_event)

        btn_row.addWidget(btn_p_approve)
        btn_row.addWidget(btn_p_reject)
        btn_row.addStretch()
        btn_row.addWidget(btn_p_del)
        layout.addLayout(btn_row)
        return w

    def refresh(self) -> None:
        stats = self.repo.get_dashboard_stats()
        self.stats_label.setText(
            f"{stats['sources_total']} fuentes · "
            f"{stats['sources_pending']} pendientes · "
            f"{stats['notes_assimilated']} notas ({stats['notes_with_chain']} causales) · "
            f"{stats.get('portfolio_events_total', 0)} movs. cartera · "
            f"{stats['notes_quarantine']} en cuarentena"
        )
        pending = stats["sources_pending"]
        self.btn_assimilate_pending.setText(
            f"Asimilar {pending} fuente(s) pendiente(s)"
            if pending > 0
            else "Asimilar fuentes pendientes (0)"
        )
        self.btn_assimilate_pending.setEnabled(pending > 0)

        quarantine_suffix = f" ({stats['notes_quarantine']} dudas)" if stats["notes_quarantine"] > 0 else ""
        self.subtabs.setTabText(1, f"Notas cognitivas y Cuarentena{quarantine_suffix}")
        port_total = stats.get("portfolio_events_total", 0)
        self.subtabs.setTabText(
            2,
            f"Cartera y Movimientos de Gorka ({port_total})"
            if port_total > 0
            else "Cartera y Movimientos de Gorka",
        )

        self.refresh_sources_table()
        self.refresh_notes_table()
        self.refresh_portfolio_table()

    def refresh_sources_table(self) -> None:
        rows = self.repo.list_sources(
            search_text=self.src_search.text(),
            status_filter=self.src_status_filter.currentData(),
        )
        self.sources_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            speaker = (
                "Solo Gorka"
                if row["speaker_mode"] == "solo_gorka"
                else f"Con invitados ({row['other_speakers'] or '?'})"
            )
            status_txt = "Pendiente" if row["assimilation_status"] == "pending" else "Asimilada"
            notes_txt = f"{row['note_count']}N"
            if row.get("portfolio_count"):
                notes_txt += f" / {row['portfolio_count']}C"
            if row["quarantine_count"]:
                notes_txt += f" (+{row['quarantine_count']}?)"

            title_prefix = "[Clave] " if int(row["authority_level"]) >= 2 else ""
            focus_prefix = FOCUS_SHORT_BADGES.get(str(row.get("extraction_focus") or "general"), "")
            values = [
                f"#{row['id']}",
                f"{title_prefix}{focus_prefix}{row['title']}",
                row["source_date"] or "—",
                row["origin_tag"] or "—",
                speaker,
                status_txt,
                str(row["chunk_count"]),
                notes_txt,
            ]
            for c_idx, val in enumerate(values):
                item = QTableWidgetItem(val)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
                self.sources_table.setItem(r_idx, c_idx, item)

    def refresh_notes_table(self) -> None:
        rows = self.repo.list_knowledge_notes(
            status_filter=self.note_status_filter.currentData(),
            note_type_filter=self.note_type_filter.currentData(),
            search_text=self.note_search.text(),
        )
        self._notes_cache = rows
        self.notes_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            has_chain = "⚡ " if str(row.get("reasoning_chain", "")).strip() else ""
            values = [
                f"#{row['id']}",
                NOTE_TYPE_LABELS.get(row["note_type"], row["note_type"]),
                NOTE_STATUS_LABELS.get(row["status"], row["status"]),
                row["context_date"] or row["source_date"] or "—",
                row["asset_or_topic"] or "—",
                f"{has_chain}{row['title']}",
                f"#{row['source_id']} {row['source_title'][:28]}",
            ]
            for c_idx, val in enumerate(values):
                item = QTableWidgetItem(val)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
                self.notes_table.setItem(r_idx, c_idx, item)
        self.note_detail.clear()

    def _selected_source_ids(self) -> list[int]:
        ids: list[int] = []
        for idx in self.sources_table.selectionModel().selectedRows():
            item = self.sources_table.item(idx.row(), 0)
            if item:
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return ids

    def _on_import_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleccionar fuentes de Gorka",
            str(get_inbox_dir()),
            "Documentos y subtítulos (*.txt *.md *.pdf *.srt *.vtt)",
        )
        if not paths:
            return

        meta_dlg = ImportMetadataDialog(len(paths), self)
        if meta_dlg.exec() != ImportMetadataDialog.DialogCode.Accepted:
            return
        self._ingest_file_list([Path(p) for p in paths], meta_dlg.get_metadata())

    def _on_scan_inbox(self) -> None:
        inbox = get_inbox_dir(create=True)
        files = scan_inbox_files(inbox)
        if not files:
            QMessageBox.information(
                self,
                "Carpeta inbox_contexto/ vacía",
                f"No hay archivos compatibles (.txt, .md, .pdf, .srt, .vtt) en:\n{inbox}\n\n"
                "Suelta ahí transcripciones o documentos y pulsa este botón para importarlos en lote.",
            )
            return

        meta_dlg = ImportMetadataDialog(len(files), self)
        if meta_dlg.exec() != ImportMetadataDialog.DialogCode.Accepted:
            return
        self._ingest_file_list(files, meta_dlg.get_metadata())

    def _on_merge_external_db(self) -> None:
        db_file, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar otra base de datos de GorkIA (.db) para fusionar",
            str(get_base_dir()),
            "Base de datos SQLite (*.db)",
        )
        if not db_file:
            return
        try:
            stats = self.repo.merge_external_database(Path(db_file))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error al fusionar base de datos", str(exc))
            return

        self.refresh()
        self.data_changed.emit()
        QMessageBox.information(
            self,
            "Fusión completada",
            f"Resultado de la fusión desde '{Path(db_file).name}':\n\n"
            f"• Fuentes nuevas importadas: {stats['sources_imported']}\n"
            f"• Fuentes ya existentes (sin duplicar): {stats['sources_skipped']}\n"
            f"• Notas cognitivas importadas: {stats['notes_imported']}\n"
            f"• Movimientos de cartera importados: {stats['portfolio_imported']}\n\n"
            "Consejo: si se importaron notas nuevas, puedes pulsar 'Sintetizar Cerebro desde notas' "
            "en la Pestaña 2 para actualizar el Manual con todo el conocimiento combinado.",
        )

    def _ingest_file_list(self, files: list[Path], meta: dict[str, Any]) -> None:
        imported_ids: list[int] = []
        duplicates: list[str] = []
        errors: list[str] = []

        for fpath in files:
            try:
                res = ingest_file(self.repo, fpath, **meta)
                if res.duplicate_of:
                    duplicates.append(f"{fpath.name} (ya existe como #{res.duplicate_of['id']})")
                else:
                    imported_ids.append(res.source_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{fpath.name}: {exc}")

        self.refresh()
        self.data_changed.emit()

        summary_parts = [f"Importadas correctamente: {len(imported_ids)}"]
        if duplicates:
            summary_parts.append("Duplicadas omitidas:\n- " + "\n- ".join(duplicates[:6]))
        if errors:
            summary_parts.append("Errores:\n- " + "\n- ".join(errors[:6]))
        QMessageBox.information(self, "Resultado de importación", "\n\n".join(summary_parts))

        if imported_ids and self.config.auto_assimilate_on_import and self.config.is_llm_configured():
            self.assimilate_requested.emit(imported_ids, "incremental", False)

    def _on_paste_source(self, *, focus_youtube_url: bool = False) -> None:
        dlg = PasteSourceDialog(self, focus_youtube_url=focus_youtube_url)
        if dlg.exec() != PasteSourceDialog.DialogCode.Accepted:
            return
        res = ingest_text(self.repo, **dlg.get_data())
        if res.duplicate_of:
            QMessageBox.information(
                self,
                "Contenido duplicado",
                f"Este texto ya estaba indexado en la fuente #{res.duplicate_of['id']} ({res.duplicate_of['title']}).",
            )
            return
        self.refresh()
        self.data_changed.emit()
        QMessageBox.information(
            self,
            "Fuente indexada",
            f"Fuente #{res.source_id} guardada con {res.chunk_count} fragmentos en SQLite FTS5.",
        )
        if self.config.auto_assimilate_on_import and self.config.is_llm_configured():
            self.assimilate_requested.emit([res.source_id], "incremental", False)

    def _on_view_source(self) -> None:
        ids = self._selected_source_ids()
        if not ids:
            return
        source = self.repo.get_source(ids[0])
        if not source:
            return
        dlg = SourceViewerDialog(source, self)
        if dlg.exec() == SourceViewerDialog.DialogCode.Accepted:
            self.repo.update_source_metadata(ids[0], **dlg.get_updated_metadata())
            self.refresh()
            self.data_changed.emit()

    def _on_assimilate_pending(self) -> None:
        self.assimilate_requested.emit(None, "incremental", False)

    def _on_assimilate_selected(self) -> None:
        ids = self._selected_source_ids()
        if not ids:
            QMessageBox.information(self, "Sin selección", "Selecciona una o más fuentes en la tabla.")
            return
        self.assimilate_requested.emit(ids, "incremental", True)

    def _on_reset_pending(self) -> None:
        ids = self._selected_source_ids()
        if not ids:
            return
        for sid in ids:
            self.repo.reset_source_to_pending(sid)
        self.refresh()
        self.data_changed.emit()

    def _on_delete_source(self) -> None:
        ids = self._selected_source_ids()
        if not ids:
            return
        ans = QMessageBox.question(
            self,
            "Eliminar fuentes",
            f"¿Eliminar {len(ids)} fuente(s) y sus fragmentos/notas asociadas?\n"
            "El Manual de Criterio consolidado no se borra.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        for sid in ids:
            self.repo.delete_source(sid)
        self.refresh()
        self.data_changed.emit()

    def _selected_note(self) -> dict[str, Any] | None:
        row_idx = self.notes_table.currentRow()
        if row_idx < 0 or row_idx >= len(getattr(self, "_notes_cache", [])):
            return None
        return self._notes_cache[row_idx]

    def _on_note_selected(self) -> None:
        note = self._selected_note()
        if not note:
            self.note_detail.clear()
            return
        lines = [
            f"[{NOTE_TYPE_LABELS.get(note['note_type'], note['note_type'])} · "
            f"Hablante: {note['speaker_confidence']} · Estado: {NOTE_STATUS_LABELS.get(note['status'], note['status'])}]",
            f"Fuente: #{note['source_id']} {note['source_title']} ({note['context_date'] or note['source_date'] or 'Sin fecha'})",
            f"\nREGLA TRANSFERIBLE:\n{note['abstract_rule']}",
        ]
        if note.get("reasoning_chain"):
            lines.append(f"\nCÓMO LLEGA A LA CONCLUSIÓN (CADENA CAUSAL):\n{note['reasoning_chain']}")
        if note.get("exceptions_or_nuances"):
            lines.append(f"\nEXCEPCIONES / MATICES:\n{note['exceptions_or_nuances']}")
        if note.get("conditions_at_time"):
            lines.append(f"\nCONDICIONES EN AQUELLA FECHA:\n{note['conditions_at_time']}")
        if note.get("exact_quote"):
            lines.append(f'\nCITA LITERAL:\n"{note["exact_quote"]}"')
        self.note_detail.setPlainText("\n".join(lines))

    def _on_edit_note(self) -> None:
        note = self._selected_note()
        if not note:
            return
        dlg = NoteEditorDialog(note, self)
        if dlg.exec() == NoteEditorDialog.DialogCode.Accepted:
            self.repo.update_knowledge_note(int(note["id"]), **dlg.get_updated_data())
            self.refresh()
            self.data_changed.emit()

    def _change_selected_note_status(self, new_status: str) -> None:
        note = self._selected_note()
        if not note:
            return
        self.repo.set_note_status(int(note["id"]), new_status)
        self.refresh()
        self.data_changed.emit()

    def _on_delete_note(self) -> None:
        note = self._selected_note()
        if not note:
            return
        ans = QMessageBox.question(
            self, "Eliminar nota", f"¿Eliminar permanentemente la nota #{note['id']}?"
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.repo.delete_knowledge_note(int(note["id"]))
            self.refresh()
            self.data_changed.emit()

    # ------------------------------------------------------------------
    # Cartera y Movimientos de Gorka
    # ------------------------------------------------------------------
    def refresh_portfolio_table(self) -> None:
        rows = self.repo.list_portfolio_events(
            status_filter=self.port_status_filter.currentData(),
            action_filter=self.port_action_filter.currentData(),
            search_text=self.port_search.text(),
        )
        self._portfolio_cache = rows
        self.portfolio_table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            act_lbl = PORTFOLIO_ACTION_UI_LABELS.get(row["action_type"], row["action_type"])
            if row["status"] == "quarantine":
                act_lbl = f"[?] {act_lbl}"
            elif row["status"] == "rejected":
                act_lbl = f"[X] {act_lbl}"
            values = [
                f"#{row['id']}",
                row["event_date"] or row["source_date"] or "—",
                row["asset_name"],
                act_lbl,
                row["paired_asset"] or "—",
                (row["conditions_or_price"] or "—")[:45],
                row["rationale"] or "—",
                f"#{row['source_id']} {row['source_title'][:24]}",
            ]
            for c_idx, val in enumerate(values):
                item = QTableWidgetItem(val)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
                self.portfolio_table.setItem(r_idx, c_idx, item)
        self.portfolio_detail.clear()

    def _selected_portfolio_event(self) -> dict[str, Any] | None:
        row_idx = self.portfolio_table.currentRow()
        if row_idx < 0 or row_idx >= len(getattr(self, "_portfolio_cache", [])):
            return None
        return self._portfolio_cache[row_idx]

    def _on_portfolio_selected(self) -> None:
        ev = self._selected_portfolio_event()
        if not ev:
            self.portfolio_detail.clear()
            return
        act_lbl = PORTFOLIO_ACTION_UI_LABELS.get(ev["action_type"], ev["action_type"])
        lines = [
            f"[{act_lbl} · Hablante: {ev['speaker_confidence']} · Estado: {NOTE_STATUS_LABELS.get(ev['status'], ev['status'])}]",
            f"Activo: {ev['asset_name']}"
            + (f"  |  Contraparte rotación: {ev['paired_asset']}" if ev.get("paired_asset") else ""),
            f"Fecha: {ev['event_date'] or ev['source_date'] or 'Sin fecha'}  |  Fuente: #{ev['source_id']} {ev['source_title']}",
            f"\nMOTIVO DE GORKA:\n{ev.get('rationale') or 'No especificado'}",
        ]
        if ev.get("conditions_or_price"):
            lines.append(f"\nCONDICIONES / VALORACIÓN / PESO EN ESA FECHA:\n{ev['conditions_or_price']}")
        if ev.get("exact_quote"):
            lines.append(f'\nCITA LITERAL:\n"{ev["exact_quote"]}"')
        self.portfolio_detail.setPlainText("\n".join(lines))

    def _change_selected_portfolio_status(self, new_status: str) -> None:
        ev = self._selected_portfolio_event()
        if not ev:
            return
        self.repo.set_portfolio_event_status(int(ev["id"]), new_status)
        self.refresh()
        self.data_changed.emit()

    def _on_delete_portfolio_event(self) -> None:
        ev = self._selected_portfolio_event()
        if not ev:
            return
        ans = QMessageBox.question(
            self,
            "Eliminar movimiento",
            f"¿Eliminar el registro #{ev['id']} ({ev['asset_name']})?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.repo.delete_portfolio_event(int(ev["id"]))
            self.refresh()
            self.data_changed.emit()
