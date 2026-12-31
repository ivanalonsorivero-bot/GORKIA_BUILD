"""Pestaña 2: Cerebro Pensante de Gorka (Manual Causal + Diagnóstico de Lagunas + Estilo opcional)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.config import AppConfig
from src.database.repositories import GorkiaRepository
from src.ui.widgets.markdown_view import MarkdownView
from src.ui.widgets.review_dialog import RevisionsHistoryDialog


class ManualTab(QWidget):
    """Cerebro Pensante editable (Bloque A + diagnóstico cognitivo) y Ficha de Estilo (Bloque B)."""

    data_changed = Signal()
    assimilate_requested = Signal(object, str, bool)  # source_ids | None, mode, reextract
    synthesize_brain_requested = Signal()
    extract_style_requested = Signal()

    def __init__(self, repo: GorkiaRepository, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.config = config
        self._sections_data: dict[str, dict[str, Any]] = {}
        self._section_buffers: dict[str, str] = {}
        self._current_key: str | None = None
        self._loading = False
        self._build_ui()
        self.refresh()

    def set_config(self, config: AppConfig) -> None:
        self.config = config
        self.preview_view.set_theme(config.theme)

    def set_theme(self, theme: str) -> None:
        self.preview_view.set_theme(theme)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        header = QFrame()
        header.setProperty("card", True)
        hl = QHBoxLayout(header)

        title_col = QVBoxLayout()
        lbl = QLabel("Cerebro Pensante de Gorka — Manual de Criterio y Mecanismo Causal")
        lbl.setProperty("role", "title")
        self.version_label = QLabel("Versión actual: sin guardar")
        self.version_label.setProperty("role", "subtitle")
        title_col.addWidget(lbl)
        title_col.addWidget(self.version_label)
        hl.addLayout(title_col, 1)

        self.btn_propose = QPushButton("Asimilar fuentes nuevas (Incremental)")
        self.btn_propose.setProperty("variant", "accent")
        self.btn_propose.clicked.connect(self._on_propose_incremental)

        self.btn_synthesize = QPushButton("Sintetizar Cerebro desde notas")
        self.btn_synthesize.setProperty("variant", "primary")
        self.btn_synthesize.setToolTip(
            "Re-sintetiza las 5 secciones y detecta lagunas cognitivas a partir de TODAS las notas asimiladas (incluidas las aprobadas de cuarentena)."
        )
        self.btn_synthesize.clicked.connect(self._on_synthesize_brain)

        self.btn_history = QPushButton("Versiones / Restaurar")
        self.btn_history.clicked.connect(self._on_open_revisions)

        hl.addWidget(self.btn_propose)
        hl.addWidget(self.btn_synthesize)
        hl.addWidget(self.btn_history)
        root.addWidget(header)

        self.subtabs = QTabWidget()
        self.subtabs.addTab(self._build_block_a(), "Bloque A — Cerebro Pensante (Manual de Criterio)")
        self.subtabs.addTab(self._build_block_b(), "Bloque B — Ficha de Estilo (Opcional)")
        root.addWidget(self.subtabs, 1)

    def _build_block_a(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # Panel compacto de Diagnóstico Cognitivo (madurez + lagunas detectadas)
        self.diag_card = QFrame()
        self.diag_card.setProperty("card", True)
        dl = QVBoxLayout(self.diag_card)
        dl.setContentsMargins(10, 8, 10, 8)
        self.diag_coverage_label = QLabel("")
        self.diag_coverage_label.setWordWrap(True)
        self.diag_gaps_label = QLabel("")
        self.diag_gaps_label.setProperty("role", "subtitle")
        self.diag_gaps_label.setWordWrap(True)
        dl.addWidget(self.diag_coverage_label)
        dl.addWidget(self.diag_gaps_label)
        layout.addWidget(self.diag_card)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.section_list = QListWidget()
        self.section_list.setMaximumWidth(300)
        self.section_list.currentItemChanged.connect(self._on_section_changed)
        splitter.addWidget(self.section_list)

        right_panel = QWidget()
        rl = QVBoxLayout(right_panel)
        rl.setContentsMargins(0, 0, 0, 0)

        self.section_desc = QLabel("")
        self.section_desc.setProperty("role", "subtitle")
        self.section_desc.setWordWrap(True)
        rl.addWidget(self.section_desc)

        edit_split = QSplitter(Qt.Orientation.Vertical)
        self.section_editor = QPlainTextEdit()
        self.section_editor.setPlaceholderText(
            "Edita en Markdown los principios, cadenas causales y excepciones de Gorka, o pulsa "
            "'Asimilar fuentes nuevas' / 'Sintetizar Cerebro desde notas'..."
        )
        self.section_editor.textChanged.connect(self._on_editor_text_changed)
        edit_split.addWidget(self.section_editor)

        self.preview_view = MarkdownView(theme=self.config.theme)
        edit_split.addWidget(self.preview_view)
        edit_split.setSizes([340, 210])
        rl.addWidget(edit_split, 1)

        footer = QHBoxLayout()
        self.save_manual_btn = QPushButton("Guardar edición manual (crea nueva versión)")
        self.save_manual_btn.setProperty("variant", "primary")
        self.save_manual_btn.clicked.connect(self._on_save_manual)
        footer.addStretch()
        footer.addWidget(self.save_manual_btn)
        rl.addLayout(footer)

        splitter.addWidget(right_panel)
        splitter.setSizes([270, 720])
        layout.addWidget(splitter, 1)
        return w

    def _build_block_b(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        info = QLabel(
            "<b>Bloque B — Ficha de Estilo (Opcional):</b> Solo se utiliza si activas el "
            "<b>Modo Estilo (2 pasos)</b> en el Evaluador. El criterio analítico nunca se mezcla con el estilo."
        )
        info.setProperty("role", "subtitle")
        info.setWordWrap(True)
        layout.addWidget(info)

        layout.addWidget(QLabel("1. Patrones de expresión (tono, ritmo, longitud de frases, formalidad, metáforas):"))
        self.style_patterns_edit = QPlainTextEdit()
        self.style_patterns_edit.setPlaceholderText(
            "Ej.: Tono cercano, sosegado y pragmático; evita jerga innecesaria; explica con sentido común..."
        )
        self.style_patterns_edit.setMaximumHeight(180)
        layout.addWidget(self.style_patterns_edit)

        layout.addWidget(QLabel("2. Ejemplos literales (few-shot — separa 3–5 párrafos reales con una línea '---'):"))
        self.style_examples_edit = QPlainTextEdit()
        self.style_examples_edit.setPlaceholderText(
            "Pega 3–5 párrafos reales extraídos de transcripciones Solo Gorka separados por una línea ---"
        )
        layout.addWidget(self.style_examples_edit, 1)

        btn_row = QHBoxLayout()
        self.btn_extract_style = QPushButton("Extraer estilo desde fuentes (Solo Gorka)")
        self.btn_extract_style.setProperty("variant", "accent")
        self.btn_extract_style.clicked.connect(lambda: self.extract_style_requested.emit())

        btn_save_style = QPushButton("Guardar Ficha de Estilo")
        btn_save_style.setProperty("variant", "primary")
        btn_save_style.clicked.connect(self._on_save_style)

        btn_row.addWidget(self.btn_extract_style)
        btn_row.addStretch()
        btn_row.addWidget(btn_save_style)
        layout.addLayout(btn_row)
        return w

    def refresh(self) -> None:
        self._loading = True
        try:
            sections = self.repo.get_criterion_manual()
            self._sections_data = {s["section_key"]: s for s in sections}
            self._section_buffers = {s["section_key"]: s["content"] for s in sections}

            selected_key = self._current_key
            self.section_list.clear()
            restore_row = 0
            for idx, s in enumerate(sections):
                filled = "●" if s["content"].strip() else "○"
                item = QListWidgetItem(f"{filled}  {s['title']}")
                item.setData(Qt.ItemDataRole.UserRole, s["section_key"])
                self.section_list.addItem(item)
                if s["section_key"] == selected_key:
                    restore_row = idx

            if self.section_list.count() > 0:
                self.section_list.setCurrentRow(restore_row)
                self._display_section(self.section_list.currentItem().data(Qt.ItemDataRole.UserRole))

            # Diagnóstico cognitivo
            stats = self.repo.get_dashboard_stats()
            by_t = stats.get("notes_by_type", {})
            self.diag_coverage_label.setText(
                f"<b>Mapa del Cerebro actual:</b> "
                f"{by_t.get('principle', 0)} principios · "
                f"{by_t.get('red_flag', 0)} red flags · "
                f"{by_t.get('heuristic', 0)} heurísticas · "
                f"{by_t.get('methodology', 0)} pasos metodológicos · "
                f"{by_t.get('asset_case', 0)} precedentes fechados "
                f"({stats['notes_with_chain']} con cadena causal completa)"
            )
            gaps = self.repo.get_brain_gaps()
            if gaps:
                self.diag_gaps_label.setText(
                    "<b>Lagunas detectadas (vídeos/temas sugeridos para reforzar):</b> "
                    + "  |  ".join(gaps[:4])
                )
            else:
                self.diag_gaps_label.setText(
                    "A medida que asimiles vídeos de @eldividendo3101, aquí aparecerán las lagunas detectadas "
                    "para saber qué temas reforzar."
                )

            revs = self.repo.list_manual_revisions("criterion")
            if revs:
                latest = revs[0]
                self.version_label.setText(
                    f"Versión actual: v{latest['version_number']} · {latest['created_at']} · "
                    f"{latest['change_summary'][:90]}"
                )
            else:
                self.version_label.setText("Versión actual: v0 (borrador inicial sin versiones guardadas)")
            self.btn_history.setText(f"Versiones / Restaurar ({len(revs)})")

            style = self.repo.get_style_profile()
            self.style_patterns_edit.setPlainText(style.get("expression_patterns", ""))
            ex_texts = [e["excerpt"] for e in style.get("examples", []) if e.get("excerpt")]
            self.style_examples_edit.setPlainText("\n\n---\n\n".join(ex_texts))
        finally:
            self._loading = False

    def _display_section(self, key: str) -> None:
        self._current_key = key
        sec = self._sections_data.get(key, {})
        self.section_desc.setText(sec.get("description", ""))
        content = self._section_buffers.get(key, "")
        self.section_editor.blockSignals(True)
        self.section_editor.setPlainText(content)
        self.section_editor.blockSignals(False)
        self.preview_view.set_markdown(content or "_(Sección vacía)_")

    def _on_section_changed(self, current: QListWidgetItem | None) -> None:
        if self._loading or not current:
            return
        self._display_section(current.data(Qt.ItemDataRole.UserRole))

    def _on_editor_text_changed(self) -> None:
        if self._loading or not self._current_key:
            return
        txt = self.section_editor.toPlainText()
        self._section_buffers[self._current_key] = txt
        self.preview_view.set_markdown(txt or "_(Sección vacía)_")

    def _on_save_manual(self) -> None:
        ver = self.repo.save_criterion_manual(
            self._section_buffers,
            create_revision=True,
            change_summary="Edición manual del usuario",
        )
        self.refresh()
        self.data_changed.emit()
        QMessageBox.information(
            self,
            "Manual guardado",
            f"Manual de Criterio de Gorka guardado como versión v{ver}.",
        )

    def _on_save_style(self) -> None:
        raw_blocks = [
            b.strip() for b in self.style_examples_edit.toPlainText().split("---") if b.strip()
        ]
        examples = [{"title": f"Ejemplo {i + 1}", "excerpt": blk} for i, blk in enumerate(raw_blocks)]
        self.repo.save_style_profile(self.style_patterns_edit.toPlainText(), examples)
        QMessageBox.information(
            self,
            "Ficha de Estilo guardada",
            f"Guardados patrones de expresión y {len(examples)} ejemplo(s) few-shot.",
        )

    def _on_propose_incremental(self) -> None:
        pending = self.repo.get_pending_sources()
        if pending:
            self.assimilate_requested.emit(None, "incremental", False)
            return
        all_sources = self.repo.list_sources()
        if not all_sources:
            QMessageBox.information(
                self,
                "Sin fuentes",
                "Importa al menos una fuente en la pestaña '1. Fuentes y Asimilación' primero.",
            )
            return
        ans = QMessageBox.question(
            self,
            "No hay fuentes pendientes",
            "Todas las fuentes ya fueron asimiladas. ¿Quieres re-consolidar el Cerebro usando todas las notas asimiladas?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.synthesize_brain_requested.emit()

    def _on_synthesize_brain(self) -> None:
        stats = self.repo.get_dashboard_stats()
        if stats["notes_assimilated"] == 0:
            QMessageBox.information(
                self,
                "Sin notas asimiladas",
                "Primero importa y asimila al menos una fuente en la Pestaña 1 para extraer notas cognitivas.",
            )
            return
        self.synthesize_brain_requested.emit()

    def _on_open_revisions(self) -> None:
        revs = self.repo.list_manual_revisions("criterion")
        if not revs:
            QMessageBox.information(
                self,
                "Sin historial todavía",
                "Aún no hay versiones guardadas del Manual de Criterio.",
            )
            return
        dlg = RevisionsHistoryDialog(revs, theme=self.config.theme, parent=self)
        if dlg.exec() == RevisionsHistoryDialog.DialogCode.Accepted and dlg.selected_restore_id:
            new_ver = self.repo.restore_manual_revision(dlg.selected_restore_id)
            self.refresh()
            self.data_changed.emit()
            QMessageBox.information(
                self,
                "Versión restaurada",
                f"Se ha restaurado el Cerebro y guardado como nueva versión v{new_ver}.",
            )
