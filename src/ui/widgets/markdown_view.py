"""Visor Markdown con soporte completo de tablas y cambio de tema claro/oscuro."""

from __future__ import annotations

import markdown
from PySide6.QtWidgets import QTextBrowser

from src.ui.theme import get_markdown_css


class MarkdownView(QTextBrowser):
    """Renderiza Markdown (incluidas tablas GFM) a HTML estilizado nativo en Qt."""

    def __init__(self, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._raw_markdown = ""
        self.setOpenExternalLinks(True)
        self.setReadOnly(True)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        if self._raw_markdown:
            self.set_markdown(self._raw_markdown)

    def set_markdown(self, md_text: str) -> None:
        self._raw_markdown = md_text or ""
        if not self._raw_markdown.strip():
            self.setHtml("")
            return
        body_html = markdown.markdown(
            self._raw_markdown,
            extensions=["tables", "fenced_code", "sane_lists", "nl2br"],
        )
        css = get_markdown_css(self._theme)
        html = f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{css}</style></head><body>{body_html}</body></html>"
        self.setHtml(html)

    def raw_markdown(self) -> str:
        return self._raw_markdown

