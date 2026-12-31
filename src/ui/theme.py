"""Hojas de estilo QSS nativas (Modo Oscuro y Modo Claro) y CSS para Markdown."""

from __future__ import annotations

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: -apple-system, "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #e2e8f0;
}

QTabWidget::pane {
    border: 1px solid #1e293b;
    background-color: #0f172a;
    border-radius: 6px;
    top: -1px;
}

QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    padding: 9px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
}

QTabBar::tab:hover:!selected {
    background-color: #334155;
    color: #f8fafc;
}

QGroupBox {
    border: 1px solid #263449;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #cbd5e1;
    background-color: #131d31;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #93c5fd;
}

QFrame[card="true"] {
    background-color: #131d31;
    border: 1px solid #263449;
    border-radius: 8px;
}

QLabel[role="title"] {
    font-size: 17px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel[role="subtitle"] {
    color: #94a3b8;
    font-size: 12px;
}

QLabel[role="badge"] {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
    padding: 4px 10px;
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 600;
}

QLabel[role="warning_banner"] {
    background-color: #451a03;
    border: 1px solid #b45309;
    border-radius: 6px;
    padding: 8px 10px;
    color: #fde68a;
}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #2563eb;
}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #60a5fa;
}

QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    selection-background-color: #2563eb;
}

QPushButton {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}

QPushButton:pressed {
    background-color: #0f172a;
}

QPushButton:disabled {
    background-color: #172033;
    color: #64748b;
    border-color: #1e293b;
}

QPushButton[variant="primary"] {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #3b82f6;
}

QPushButton[variant="primary"]:hover {
    background-color: #1d4ed8;
}

QPushButton[variant="accent"] {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #10b981;
}

QPushButton[variant="accent"]:hover {
    background-color: #047857;
}

QPushButton[variant="danger"] {
    background-color: #7f1d1d;
    color: #fecaca;
    border: 1px solid #b91c1c;
}

QPushButton[variant="danger"]:hover {
    background-color: #991b1b;
}

QTableWidget, QListWidget {
    background-color: #131d31;
    alternate-background-color: #18233a;
    color: #e2e8f0;
    border: 1px solid #263449;
    border-radius: 6px;
    gridline-color: #1e293b;
    selection-background-color: #1d4ed8;
    selection-color: #ffffff;
}

QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 7px 8px;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}

QTextBrowser {
    background-color: #111b2e;
    color: #e2e8f0;
    border: 1px solid #263449;
    border-radius: 6px;
    padding: 8px;
}

QStatusBar {
    background-color: #0b1220;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
}

QProgressBar {
    border: 1px solid #334155;
    border-radius: 4px;
    background-color: #1e293b;
    text-align: center;
    color: #f8fafc;
}

QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 3px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}
"""

LIGHT_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: -apple-system, "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #0f172a;
}

QTabWidget::pane {
    border: 1px solid #cbd5e1;
    background-color: #f8fafc;
    border-radius: 6px;
    top: -1px;
}

QTabBar::tab {
    background-color: #e2e8f0;
    color: #475569;
    padding: 9px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
}

QTabBar::tab:hover:!selected {
    background-color: #cbd5e1;
    color: #0f172a;
}

QGroupBox {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #1e293b;
    background-color: #ffffff;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #1d4ed8;
}

QFrame[card="true"] {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
}

QLabel[role="title"] {
    font-size: 17px;
    font-weight: 700;
    color: #0f172a;
}

QLabel[role="subtitle"] {
    color: #475569;
    font-size: 12px;
}

QLabel[role="badge"] {
    background-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 4px 10px;
    color: #1e293b;
    font-size: 12px;
    font-weight: 600;
}

QLabel[role="warning_banner"] {
    background-color: #fef3c7;
    border: 1px solid #d97706;
    border-radius: 6px;
    padding: 8px 10px;
    color: #78350f;
}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #2563eb;
}

QPushButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}

QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}

QPushButton[variant="primary"] {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #1d4ed8;
}

QPushButton[variant="primary"]:hover {
    background-color: #1d4ed8;
}

QPushButton[variant="accent"] {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #047857;
}

QPushButton[variant="accent"]:hover {
    background-color: #047857;
}

QPushButton[variant="danger"] {
    background-color: #fee2e2;
    color: #991b1b;
    border: 1px solid #fca5a5;
}

QPushButton[variant="danger"]:hover {
    background-color: #fecaca;
}

QTableWidget, QListWidget {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    gridline-color: #e2e8f0;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

QHeaderView::section {
    background-color: #f1f5f9;
    color: #334155;
    padding: 7px 8px;
    border: none;
    border-right: 1px solid #cbd5e1;
    border-bottom: 1px solid #cbd5e1;
    font-weight: 600;
}

QTextBrowser {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 8px;
}

QStatusBar {
    background-color: #e2e8f0;
    color: #334155;
    border-top: 1px solid #cbd5e1;
}

QProgressBar {
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    background-color: #e2e8f0;
    text-align: center;
    color: #0f172a;
}

QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 3px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}
"""


def get_app_stylesheet(theme: str) -> str:
    return LIGHT_STYLESHEET if theme == "light" else DARK_STYLESHEET


def get_markdown_css(theme: str) -> str:
    if theme == "light":
        return """
        body {
            font-family: -apple-system, "Segoe UI", "Inter", sans-serif;
            font-size: 13.5px;
            line-height: 1.55;
            color: #0f172a;
        }
        h1, h2, h3, h4 { color: #1e3a8a; margin-top: 14px; margin-bottom: 6px; }
        h2 { border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }
        table {
            border-collapse: collapse;
            width: 100%;
            margin: 10px 0;
        }
        th, td {
            border: 1px solid #cbd5e1;
            padding: 7px 10px;
            text-align: left;
        }
        th { background-color: #f1f5f9; color: #0f172a; font-weight: 700; }
        blockquote {
            border-left: 3px solid #2563eb;
            margin: 8px 0;
            padding: 4px 12px;
            background-color: #f1f5f9;
            color: #334155;
        }
        code {
            background-color: #e2e8f0;
            color: #0f172a;
            padding: 1px 4px;
            border-radius: 3px;
            font-family: ui-monospace, Menlo, Consolas, monospace;
        }
        pre {
            background-color: #f1f5f9;
            padding: 10px;
            border-radius: 6px;
        }
        a { color: #1d4ed8; }
        """

    return """
    body {
        font-family: -apple-system, "Segoe UI", "Inter", sans-serif;
        font-size: 13.5px;
        line-height: 1.55;
        color: #e2e8f0;
    }
    h1, h2, h3, h4 { color: #93c5fd; margin-top: 14px; margin-bottom: 6px; }
    h2 { border-bottom: 1px solid #334155; padding-bottom: 4px; }
    table {
        border-collapse: collapse;
        width: 100%;
        margin: 10px 0;
    }
    th, td {
        border: 1px solid #334155;
        padding: 7px 10px;
        text-align: left;
    }
    th { background-color: #1e293b; color: #f8fafc; font-weight: 700; }
    blockquote {
        border-left: 3px solid #60a5fa;
        margin: 8px 0;
        padding: 4px 12px;
        background-color: #1e293b;
        color: #cbd5e1;
    }
    code {
        background-color: #1e293b;
        color: #93c5fd;
        padding: 1px 4px;
        border-radius: 3px;
        font-family: ui-monospace, Menlo, Consolas, monospace;
    }
    pre {
        background-color: #0b1220;
        padding: 10px;
        border-radius: 6px;
    }
    a { color: #60a5fa; }
    """

