"""Eingebetteter Markdown-Betrachter (fuer Manual/README im Programm).

WICHTIG: ``QTextEdit.setMarkdown`` (Qt 5.15) ist fuer laengere deutsche Texte
unbrauchbar - der Import verrechnet sich (u. a. bei Nicht-ASCII-Zeichen) und
verwirft ab einer Stelle den gesamten Fliesstext (beim Manual kamen nur ~19 von
68 k Zeichen an). Darum wird, wenn verfuegbar, mit ``markdown-it-py``
(CommonMark + Tabellen) nach HTML konvertiert und per ``setHtml`` angezeigt.
Fehlt das Paket, faellt :func:`set_markdown` auf Qt zurueck.

Installation:  ``conda install -n HyperSpy -c conda-forge markdown-it-py``
"""

from __future__ import annotations

import os
from typing import Optional

from PyQt5.QtWidgets import (
    QDialog,
    QMessageBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

# Qt-Rich-Text versteht nur eine CSS-Teilmenge (keine Rahmen per CSS -> Tabellen-
# Rahmen ueber das border-Attribut, s. markdown_to_html).
_CSS = """
body { font-family: 'Segoe UI', sans-serif; font-size: 10pt; }
h1 { font-size: 18pt; color: #1f3b57; }
h2 { font-size: 14pt; color: #1f3b57; margin-top: 18px; }
h3 { font-size: 12pt; color: #2b5278; margin-top: 12px; }
h4 { font-size: 10.5pt; color: #2b5278; }
code { font-family: Consolas, monospace; background-color: #eef1f4; }
pre { font-family: Consolas, monospace; background-color: #f4f6f8; }
blockquote { margin-left: 14px; margin-right: 8px; color: #3a3a3a;
             background-color: #f6f8fa; }
th { background-color: #e6ebf0; }
"""


def has_markdown_renderer() -> bool:
    try:
        import markdown_it  # noqa: F401
        return True
    except ImportError:
        return False


def markdown_to_html(text: str) -> Optional[str]:
    """Markdown -> HTML (CommonMark + Tabellen, Roh-HTML wie <sub> erlaubt).

    ``None``, wenn ``markdown-it-py`` nicht installiert ist.
    """
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        return None
    md = MarkdownIt("commonmark", {"html": True}).enable("table")
    body = md.render(text)
    body = body.replace("<table>", '<table border="1" cellspacing="0" cellpadding="4">')
    return f"<html><head><style>{_CSS}</style></head><body>{body}</body></html>"


def set_markdown(view, text: str) -> None:
    """Zeigt Markdown in einem QTextEdit/QTextBrowser an (HTML-Weg bevorzugt)."""
    html = markdown_to_html(text)
    if html is None:
        view.setMarkdown(text)   # Fallback: Qt-Import (bei langen Texten fehlerhaft)
    else:
        view.setHtml(html)


class MarkdownDialog(QDialog):
    def __init__(self, title: str, markdown_text: str,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 720)
        self.setModal(False)
        layout = QVBoxLayout(self)
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        set_markdown(self.view, markdown_text)
        layout.addWidget(self.view)


def project_doc_path(filename: str) -> str:
    """Absoluter Pfad zu einer Doku-Datei im Projektwurzel-Verzeichnis."""
    here = os.path.dirname(os.path.abspath(__file__))       # eels_app/ui
    root = os.path.abspath(os.path.join(here, "..", ".."))  # Projektwurzel
    return os.path.join(root, filename)


def show_markdown_file(parent: QWidget, path: str, title: str) -> Optional[MarkdownDialog]:
    """Oeffnet ``path`` als Markdown-Fenster; gibt den Dialog zurueck (Referenz halten)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(parent, "Hinweis",
                            f"Konnte '{title}' nicht laden:\n{exc}")
        return None
    if not has_markdown_renderer():
        QMessageBox.information(
            parent, "Hinweis",
            "Fuer eine vollstaendige Anzeige bitte 'markdown-it-py' installieren:\n"
            "conda install -n HyperSpy -c conda-forge markdown-it-py\n\n"
            "Ohne das Paket schneidet Qt laengere Texte ab.")
    dlg = MarkdownDialog(title, text, parent)
    dlg.show()
    return dlg
