"""Diálogos interactivos de GorkIA (YouTube URL, ingesta, notas causales, revisión de propuestas y versiones)."""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
)

from src import PRIMARY_CHANNEL_URL
from src.core.assimilator import ConsolidationProposal, StyleProposal
from src.database.connection import DEFAULT_MANUAL_SECTIONS
from src.services.youtube_client import YouTubeTranscriptData, fetch_youtube_transcript
from src.ui.widgets.markdown_view import MarkdownView
from src.ui.workers import TaskWorker

SECTION_TITLES = {key: title for key, title, _, _ in DEFAULT_MANUAL_SECTIONS}

EXTRACTION_FOCUS_OPTIONS: list[tuple[str, str]] = [
    ("general", "General — Filosofía y Criterio de decisión"),
    ("portfolio_moves", "Movimientos y Rotaciones de Cartera (Compras / Ventas / Posiciones)"),
    ("asset_deep_dive", "Análisis profundo de empresa o sector concreto"),
    ("qa_stream", "Directo Q&A variado (múltiples preguntas y activos)"),
]


def _create_focus_combo(selected: str = "general") -> QComboBox:
    combo = QComboBox()
    for key, label in EXTRACTION_FOCUS_OPTIONS:
        combo.addItem(label, key)
    idx = combo.findData(selected)
    if idx >= 0:
        combo.setCurrentIndex(idx)
    return combo


class PasteSourceDialog(QDialog):
    """Permite extraer transcripción desde URL de YouTube o pegar texto/notas manualmente."""

    def __init__(self, parent=None, *, focus_youtube_url: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "Extraer transcripción de YouTube"
            if focus_youtube_url
            else "Añadir transcripción o contexto de Gorka"
        )
        self.resize(820, 680)
        self._yt_worker: TaskWorker | None = None

        layout = QVBoxLayout(self)

        # Bloque protagonista de extracción directa desde URL de YouTube
        yt_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(
            "Pega aquí la URL del vídeo de YouTube (ej.: https://www.youtube.com/watch?v=... o https://youtu.be/...)"
        )
        self.btn_fetch_yt = QPushButton("Extraer transcripción de YouTube")
        self.btn_fetch_yt.setProperty("variant", "accent")
        self.btn_fetch_yt.clicked.connect(self._on_fetch_youtube)
        yt_row.addWidget(self.url_edit, 1)
        yt_row.addWidget(self.btn_fetch_yt)

        self.yt_status_label = QLabel(
            f"Pega un enlace de {PRIMARY_CHANNEL_URL} y pulsa 'Extraer transcripción de YouTube' "
            "para rellenar título, fecha y texto automáticamente (o pega el texto manualmente abajo)."
        )
        self.yt_status_label.setProperty("role", "subtitle")
        self.yt_status_label.setWordWrap(True)

        form = QFormLayout()
        form.addRow("URL de YouTube:", yt_row)
        form.addRow("", self.yt_status_label)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Ej.: Directo Q&A — Cómo detectar trampas de dividendo")
        form.addRow("Título *:", self.title_edit)

        self.type_combo = QComboBox()
        self.type_combo.addItem("Transcripción de vídeo (YouTube)", "transcript")
        self.type_combo.addItem("Nota / Contexto libre", "note")
        self.type_combo.addItem("Artículo / Curso (texto)", "md")
        form.addRow("Tipo de fuente:", self.type_combo)

        self.origin_edit = QLineEdit("YouTube @eldividendo3101")
        form.addRow("Etiqueta / Origen:", self.origin_edit)

        self.date_edit = QLineEdit(date.today().isoformat())
        self.date_edit.setPlaceholderText("YYYY-MM-DD (clave para validez temporal en bolsa)")
        form.addRow("Fecha del contenido:", self.date_edit)

        self.speaker_combo = QComboBox()
        self.speaker_combo.addItem("Solo Gorka (monólogo / material exclusivo)", "solo_gorka")
        self.speaker_combo.addItem("Varios interlocutores (Gorka + invitados — filtrar terceros)", "multi_speaker")
        self.speaker_combo.currentIndexChanged.connect(self._toggle_other_speakers)
        form.addRow("Interlocutores:", self.speaker_combo)

        self.other_speakers_edit = QLineEdit()
        self.other_speakers_edit.setPlaceholderText("Ej.: Loco del Dividendo, entrevistador...")
        self.other_speakers_edit.setEnabled(False)
        form.addRow("Otros ponentes (ignorar):", self.other_speakers_edit)

        self.authority_combo = QComboBox()
        self.authority_combo.addItem("Normal (vídeo / directo habitual)", 1)
        self.authority_combo.addItem("Alta — Fuente clave / Curso troncal", 2)
        form.addRow("Nivel de autoridad:", self.authority_combo)

        self.focus_combo = _create_focus_combo("general")
        form.addRow("Enfoque del vídeo:", self.focus_combo)

        self.custom_instr_edit = QPlainTextEdit()
        self.custom_instr_edit.setMaximumHeight(56)
        self.custom_instr_edit.setPlaceholderText(
            "Opcional — Instrucciones concretas para la IA en este vídeo (ej.: 'Vídeo de rotaciones: "
            "anota qué acciones vende, cuáles compra/amplía, cuáles mantiene en cartera y por qué')."
        )
        form.addRow("Instrucciones vídeo:", self.custom_instr_edit)

        layout.addLayout(form)

        layout.addWidget(
            QLabel(
                "Contenido / Transcripción * (si pegas directamente de YouTube con marcas 01:23, se limpian solas):"
            )
        )
        self.content_edit = QPlainTextEdit()
        self.content_edit.setPlaceholderText(
            "La transcripción extraída aparecerá aquí lista para revisar, o pégala manualmente..."
        )
        layout.addWidget(self.content_edit, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Guardar e indexar en FTS5")
        self.ok_btn.setProperty("variant", "primary")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if focus_youtube_url:
            self.url_edit.setFocus()

    def _toggle_other_speakers(self) -> None:
        is_multi = self.speaker_combo.currentData() == "multi_speaker"
        self.other_speakers_edit.setEnabled(is_multi)

    def _on_fetch_youtube(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "Falta URL", "Pega primero el enlace del vídeo de YouTube.")
            return
        if self._yt_worker and self._yt_worker.isRunning():
            return

        self.btn_fetch_yt.setEnabled(False)
        self.ok_btn.setEnabled(False)
        self.yt_status_label.setText("Descargando transcripción y metadatos desde YouTube...")

        self._yt_worker = TaskWorker(fetch_youtube_transcript, url)
        self._yt_worker.succeeded.connect(self._on_yt_fetched)
        self._yt_worker.failed.connect(self._on_yt_failed)
        self._yt_worker.start()

    def _on_yt_fetched(self, data: YouTubeTranscriptData) -> None:
        self.btn_fetch_yt.setEnabled(True)
        self.ok_btn.setEnabled(True)

        self.url_edit.setText(data.canonical_url)
        if data.title and not self.title_edit.text().strip():
            self.title_edit.setText(data.title)
        elif data.title:
            self.title_edit.setText(data.title)

        if data.publish_date:
            self.date_edit.setText(data.publish_date)
        if data.channel_name:
            if "dividendo" in data.channel_name.lower() and "loco" not in data.channel_name.lower():
                self.origin_edit.setText("YouTube @eldividendo3101")
            else:
                self.origin_edit.setText(f"YouTube ({data.channel_name})")

        self.type_combo.setCurrentIndex(0)  # Transcripción de vídeo
        self.content_edit.setPlainText(data.transcript_text)

        origin_kind = "autogenerada" if data.is_generated else "manual"
        date_info = data.publish_date or "no detectada (revisar)"
        self.yt_status_label.setText(
            f"Transcripción lista ({data.language}, {origin_kind}) · "
            f"{len(data.transcript_text):,} caracteres · Fecha detectada: {date_info}. "
            "Revisa si es 'Solo Gorka' o 'Con invitados' y pulsa Guardar."
        )

    def _on_yt_failed(self, err_msg: str) -> None:
        self.btn_fetch_yt.setEnabled(True)
        self.ok_btn.setEnabled(True)
        self.yt_status_label.setText("No se pudo extraer automáticamente. Puedes pegarla manualmente abajo.")
        QMessageBox.warning(self, "Error extrayendo de YouTube", err_msg)

    def _validate_and_accept(self) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "Campo obligatorio", "Introduce un título para esta fuente.")
            return
        if not self.content_edit.toPlainText().strip():
            QMessageBox.warning(self, "Campo obligatorio", "El texto de la fuente no puede estar vacío.")
            return
        self.accept()

    def get_data(self) -> dict[str, Any]:
        return {
            "title": self.title_edit.text().strip(),
            "source_type": self.type_combo.currentData(),
            "origin_tag": self.origin_edit.text().strip() or "YouTube @eldividendo3101",
            "source_url": self.url_edit.text().strip(),
            "source_date": self.date_edit.text().strip(),
            "speaker_mode": self.speaker_combo.currentData(),
            "other_speakers": self.other_speakers_edit.text().strip(),
            "authority_level": int(self.authority_combo.currentData()),
            "extraction_focus": self.focus_combo.currentData(),
            "custom_instructions": self.custom_instr_edit.toPlainText().strip(),
            "raw_content": self.content_edit.toPlainText(),
        }


class ImportMetadataDialog(QDialog):
    """Pide metadatos comunes al importar uno o varios archivos (.txt/.md/.pdf/.srt/.vtt)."""

    def __init__(self, file_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Metadatos para {file_count} archivo(s) a importar")
        self.resize(540, 330)

        layout = QVBoxLayout(self)
        info = QLabel(
            f"Se indexarán {file_count} archivo(s) en SQLite FTS5. "
            "Si dejas la fecha vacía, se intentará detectar automáticamente del nombre del archivo (YYYY-MM-DD)."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.origin_edit = QLineEdit("YouTube @eldividendo3101")
        form.addRow("Etiqueta / Origen:", self.origin_edit)

        self.date_edit = QLineEdit("")
        self.date_edit.setPlaceholderText("YYYY-MM-DD (vacío = autodetectar del nombre)")
        form.addRow("Fecha del contenido:", self.date_edit)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(PRIMARY_CHANNEL_URL)
        form.addRow("URL de referencia:", self.url_edit)

        self.speaker_combo = QComboBox()
        self.speaker_combo.addItem("Solo Gorka", "solo_gorka")
        self.speaker_combo.addItem("Varios interlocutores (filtrar terceros)", "multi_speaker")
        self.speaker_combo.currentIndexChanged.connect(
            lambda: self.other_speakers_edit.setEnabled(
                self.speaker_combo.currentData() == "multi_speaker"
            )
        )
        form.addRow("Interlocutores:", self.speaker_combo)

        self.other_speakers_edit = QLineEdit()
        self.other_speakers_edit.setPlaceholderText("Ej.: Loco del Dividendo")
        self.other_speakers_edit.setEnabled(False)
        form.addRow("Otros ponentes:", self.other_speakers_edit)

        self.authority_combo = QComboBox()
        self.authority_combo.addItem("Normal", 1)
        self.authority_combo.addItem("Alta — Fuente clave / Curso", 2)
        form.addRow("Autoridad:", self.authority_combo)

        self.focus_combo = _create_focus_combo("general")
        form.addRow("Enfoque del vídeo:", self.focus_combo)

        self.custom_instr_edit = QPlainTextEdit()
        self.custom_instr_edit.setMaximumHeight(54)
        self.custom_instr_edit.setPlaceholderText(
            "Opcional: instrucciones concretas sobre qué extraer de estos archivos..."
        )
        form.addRow("Instrucciones:", self.custom_instr_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Importar archivos")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_metadata(self) -> dict[str, Any]:
        return {
            "origin_tag": self.origin_edit.text().strip() or "YouTube @eldividendo3101",
            "source_date": self.date_edit.text().strip(),
            "source_url": self.url_edit.text().strip(),
            "speaker_mode": self.speaker_combo.currentData(),
            "other_speakers": self.other_speakers_edit.text().strip(),
            "authority_level": int(self.authority_combo.currentData()),
            "extraction_focus": self.focus_combo.currentData(),
            "custom_instructions": self.custom_instr_edit.toPlainText().strip(),
        }


class SourceViewerDialog(QDialog):
    """Permite inspeccionar una fuente completa y editar sus metadatos."""

    def __init__(self, source: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.source = source
        self.setWindowTitle(f"Fuente #{source['id']} — {source['title']}")
        self.resize(820, 650)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.title_edit = QLineEdit(source.get("title", ""))
        form.addRow("Título:", self.title_edit)

        self.origin_edit = QLineEdit(source.get("origin_tag", ""))
        form.addRow("Origen / Etiqueta:", self.origin_edit)

        self.url_edit = QLineEdit(source.get("source_url", ""))
        form.addRow("URL:", self.url_edit)

        self.date_edit = QLineEdit(source.get("source_date", ""))
        form.addRow("Fecha:", self.date_edit)

        self.speaker_combo = QComboBox()
        self.speaker_combo.addItem("Solo Gorka", "solo_gorka")
        self.speaker_combo.addItem("Varios interlocutores (filtrar terceros)", "multi_speaker")
        idx = self.speaker_combo.findData(source.get("speaker_mode", "solo_gorka"))
        if idx >= 0:
            self.speaker_combo.setCurrentIndex(idx)
        form.addRow("Interlocutores:", self.speaker_combo)

        self.other_speakers_edit = QLineEdit(source.get("other_speakers", ""))
        form.addRow("Otros ponentes:", self.other_speakers_edit)

        self.authority_combo = QComboBox()
        self.authority_combo.addItem("Normal", 1)
        self.authority_combo.addItem("Alta — Fuente clave", 2)
        idx_a = self.authority_combo.findData(int(source.get("authority_level", 1)))
        if idx_a >= 0:
            self.authority_combo.setCurrentIndex(idx_a)
        form.addRow("Autoridad:", self.authority_combo)

        self.focus_combo = _create_focus_combo(str(source.get("extraction_focus") or "general"))
        form.addRow("Enfoque del vídeo:", self.focus_combo)

        self.custom_instr_edit = QPlainTextEdit(str(source.get("custom_instructions") or ""))
        self.custom_instr_edit.setMaximumHeight(56)
        self.custom_instr_edit.setPlaceholderText(
            "Opcional: instrucciones concretas sobre qué extraer de este vídeo..."
        )
        form.addRow("Instrucciones vídeo:", self.custom_instr_edit)

        layout.addLayout(form)

        layout.addWidget(QLabel(f"Texto indexado ({source.get('char_count', 0):,} caracteres):"))
        viewer = QPlainTextEdit(source.get("raw_content", ""))
        viewer.setReadOnly(True)
        layout.addWidget(viewer, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar metadatos")
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_updated_metadata(self) -> dict[str, Any]:
        return {
            "title": self.title_edit.text().strip() or self.source["title"],
            "origin_tag": self.origin_edit.text().strip(),
            "source_url": self.url_edit.text().strip(),
            "source_date": self.date_edit.text().strip(),
            "speaker_mode": self.speaker_combo.currentData(),
            "other_speakers": self.other_speakers_edit.text().strip(),
            "authority_level": int(self.authority_combo.currentData()),
            "extraction_focus": self.focus_combo.currentData(),
            "custom_instructions": self.custom_instr_edit.toPlainText().strip(),
        }


class NoteEditorDialog(QDialog):
    """Edita o audita una Nota Cognitiva (regla + cadena causal + excepciones + condiciones temporales)."""

    def __init__(self, note: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.note = note
        self.setWindowTitle(f"Nota cognitiva #{note['id']} — Cómo razona Gorka")
        self.resize(760, 680)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox()
        for key, label in [
            ("principle", "Principio innegociable"),
            ("red_flag", "Red flag / Descarte"),
            ("heuristic", "Heurística / Criterio"),
            ("methodology", "Metodología / Árbol causal"),
            ("asset_case", "Caso histórico de empresa/activo"),
            ("style_cue", "Rasgo de estilo"),
        ]:
            self.type_combo.addItem(label, key)
        idx = self.type_combo.findData(note.get("note_type", "principle"))
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        form.addRow("Tipo:", self.type_combo)

        self.status_combo = QComboBox()
        self.status_combo.addItem("Asimilada (activa en el cerebro)", "assimilated")
        self.status_combo.addItem("Cuarentena (dudosa / revisar)", "quarantine")
        self.status_combo.addItem("Descartada (ignorar)", "rejected")
        s_idx = self.status_combo.findData(note.get("status", "assimilated"))
        if s_idx >= 0:
            self.status_combo.setCurrentIndex(s_idx)
        form.addRow("Estado:", self.status_combo)

        self.title_edit = QLineEdit(note.get("title", ""))
        form.addRow("Título:", self.title_edit)

        self.asset_edit = QLineEdit(note.get("asset_or_topic", ""))
        form.addRow("Activo / Tema:", self.asset_edit)

        self.date_edit = QLineEdit(note.get("context_date", ""))
        form.addRow("Fecha del comentario:", self.date_edit)

        layout.addLayout(form)

        layout.addWidget(QLabel("Regla / Principio transferible (extrapolable a activos nuevos):"))
        self.rule_edit = QPlainTextEdit(note.get("abstract_rule", ""))
        self.rule_edit.setMaximumHeight(85)
        layout.addWidget(self.rule_edit)

        layout.addWidget(QLabel("Cómo llega a la conclusión (Cadena causal: Señal → Comprobación → Lógica → Conclusión):"))
        self.chain_edit = QPlainTextEdit(note.get("reasoning_chain", ""))
        self.chain_edit.setMaximumHeight(95)
        layout.addWidget(self.chain_edit)

        layout.addWidget(QLabel("Excepciones, umbrales o matices:"))
        self.exc_edit = QPlainTextEdit(note.get("exceptions_or_nuances", ""))
        self.exc_edit.setMaximumHeight(70)
        layout.addWidget(self.exc_edit)

        layout.addWidget(QLabel("Condiciones de mercado / empresa en aquella fecha:"))
        self.cond_edit = QPlainTextEdit(note.get("conditions_at_time", ""))
        self.cond_edit.setMaximumHeight(70)
        layout.addWidget(self.cond_edit)

        layout.addWidget(QLabel("Cita literal de respaldo:"))
        self.quote_edit = QPlainTextEdit(note.get("exact_quote", ""))
        self.quote_edit.setMaximumHeight(75)
        layout.addWidget(self.quote_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_updated_data(self) -> dict[str, Any]:
        return {
            "note_type": self.type_combo.currentData(),
            "status": self.status_combo.currentData(),
            "title": self.title_edit.text().strip(),
            "asset_or_topic": self.asset_edit.text().strip(),
            "context_date": self.date_edit.text().strip(),
            "abstract_rule": self.rule_edit.toPlainText().strip(),
            "reasoning_chain": self.chain_edit.toPlainText().strip(),
            "exceptions_or_nuances": self.exc_edit.toPlainText().strip(),
            "conditions_at_time": self.cond_edit.toPlainText().strip(),
            "exact_quote": self.quote_edit.toPlainText().strip(),
        }


class ConsolidationReviewDialog(QDialog):
    """Permite revisar y editar el Cerebro Pensante propuesto antes de guardar nueva versión."""

    def __init__(self, proposal: ConsolidationProposal, parent=None) -> None:
        super().__init__(parent)
        self.proposal = proposal
        self.setWindowTitle("Revisar y aprobar evolución del Cerebro Pensante de Gorka")
        self.resize(960, 760)

        layout = QVBoxLayout(self)

        meta = QLabel(
            f"Modo: <b>{proposal.mode}</b> · Proveedor: <b>{proposal.provider}</b> · "
            f"Extracción: <code>{proposal.extraction_model}</code> · "
            f"Cerebro: <code>{proposal.reasoning_model}</code> · "
            f"Notas integradas: <b>{proposal.notes_assimilated}</b> · "
            f"En cuarentena: <b>{proposal.notes_quarantined}</b>"
        )
        meta.setWordWrap(True)
        layout.addWidget(meta)

        if proposal.contradictions:
            warn = QLabel(
                "<b>Evolución temporal / posibles contradicciones detectadas:</b><br>• "
                + "<br>• ".join(proposal.contradictions)
            )
            warn.setProperty("role", "warning_banner")
            warn.setWordWrap(True)
            layout.addWidget(warn)

        if proposal.knowledge_gaps:
            gaps = QLabel(
                "<b>Lagunas detectadas (qué vídeos/contexto conviene añadir para mayor precisión):</b><br>• "
                + "<br>• ".join(proposal.knowledge_gaps)
            )
            gaps.setProperty("role", "subtitle")
            gaps.setWordWrap(True)
            layout.addWidget(gaps)

        layout.addWidget(QLabel("Resumen de cambios para el historial de versiones (changelog):"))
        self.summary_edit = QLineEdit(proposal.change_summary)
        layout.addWidget(self.summary_edit)

        self.tabs = QTabWidget()
        self.editors: dict[str, QPlainTextEdit] = {}
        for key, title, _, _ in DEFAULT_MANUAL_SECTIONS:
            editor = QPlainTextEdit(proposal.sections.get(key, ""))
            self.editors[key] = editor
            self.tabs.addTab(editor, title)
        layout.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(
            "Aprobar y guardar nueva versión"
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("variant", "accent")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_approved_sections(self) -> dict[str, str]:
        return {k: ed.toPlainText().strip() for k, ed in self.editors.items()}

    def get_summary(self) -> str:
        return self.summary_edit.text().strip() or self.proposal.change_summary


class StyleReviewDialog(QDialog):
    """Permite revisar y editar la Ficha de Estilo propuesta antes de guardarla."""

    def __init__(self, proposal: StyleProposal, parent=None) -> None:
        super().__init__(parent)
        self.proposal = proposal
        self.setWindowTitle("Revisar Ficha de Estilo propuesta (fuentes Solo Gorka)")
        self.resize(840, 640)

        layout = QVBoxLayout(self)
        info = QLabel(
            f"Extraído exclusivamente de {len(proposal.source_ids)} fuente(s) 'Solo Gorka' "
            f"con <code>{proposal.model_used}</code>. Revisa y ajusta antes de guardar:"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        layout.addWidget(QLabel("1. Patrones de expresión:"))
        self.patterns_edit = QPlainTextEdit(proposal.expression_patterns)
        self.patterns_edit.setMaximumHeight(190)
        layout.addWidget(self.patterns_edit)

        layout.addWidget(QLabel("2. Ejemplos literales (few-shot — separados por '---'):"))
        ex_blocks = [ex.get("excerpt", "").strip() for ex in proposal.examples if ex.get("excerpt")]
        self.examples_edit = QPlainTextEdit("\n\n---\n\n".join(ex_blocks))
        layout.addWidget(self.examples_edit, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar Ficha de Estilo")
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("variant", "accent")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_approved_style(self) -> tuple[str, list[dict[str, Any]]]:
        patterns = self.patterns_edit.toPlainText().strip()
        blocks = [b.strip() for b in self.examples_edit.toPlainText().split("---") if b.strip()]
        examples = [{"title": f"Ejemplo {i + 1}", "excerpt": blk} for i, blk in enumerate(blocks)]
        return patterns, examples


class RevisionsHistoryDialog(QDialog):
    """Muestra las versiones guardadas del Cerebro de Gorka y permite restaurar en 1 clic."""

    def __init__(self, revisions: list[dict[str, Any]], theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self.revisions = revisions
        self.selected_restore_id: int | None = None
        self.setWindowTitle("Historial de versiones del Cerebro de Gorka (Rollback)")
        self.resize(920, 640)

        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.list_widget = QListWidget()
        for rev in revisions:
            label = f"v{rev['version_number']}  ·  {rev['created_at']}\n{rev['change_summary'][:70]}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, rev)
            self.list_widget.addItem(item)
        self.list_widget.currentItemChanged.connect(self._on_select)
        splitter.addWidget(self.list_widget)

        self.preview = MarkdownView(theme=theme)
        splitter.addWidget(self.preview)
        splitter.setSizes([310, 610])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        self.restore_btn = QPushButton("Restaurar esta versión")
        self.restore_btn.setProperty("variant", "primary")
        self.restore_btn.setEnabled(False)
        self.restore_btn.clicked.connect(self._confirm_restore)
        close_btn = QPushButton("Cerrar")
        close_btn.clicked.connect(self.reject)
        btn_row.addStretch()
        btn_row.addWidget(self.restore_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _on_select(self, current: QListWidgetItem | None) -> None:
        if not current:
            self.restore_btn.setEnabled(False)
            return
        rev = current.data(Qt.ItemDataRole.UserRole)
        self.restore_btn.setEnabled(True)
        lines = [
            f"# Versión v{rev['version_number']} ({rev['created_at']})",
            f"**Cambios:** {rev['change_summary']}",
        ]
        if rev.get("source_ids"):
            lines.append(f"**Fuentes integradas:** {', '.join(f'#{s}' for s in rev['source_ids'])}")
        if rev.get("contradictions"):
            lines.append("\n### Contradicciones / evolución temporal")
            for c in rev["contradictions"]:
                lines.append(f"- {c}")
        if rev.get("knowledge_gaps"):
            lines.append("\n### Lagunas cognitivas detectadas en esta versión")
            for g in rev["knowledge_gaps"]:
                lines.append(f"- {g}")
        lines.append("\n---")
        snap = rev.get("snapshot", {})
        for key, title, _, _ in DEFAULT_MANUAL_SECTIONS:
            lines.append(f"## {title}")
            lines.append(snap.get(key) or "_(Vacío)_")
        self.preview.set_markdown("\n\n".join(lines))

    def _confirm_restore(self) -> None:
        item = self.list_widget.currentItem()
        if not item:
            return
        rev = item.data(Qt.ItemDataRole.UserRole)
        answer = QMessageBox.question(
            self,
            "Confirmar restauración",
            f"¿Restaurar el Cerebro de Gorka a la versión v{rev['version_number']}?\n"
            "(Se creará una nueva versión en el historial para no perder tu estado actual.)",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.selected_restore_id = int(rev["id"])
            self.accept()
