"""Proben-Info / Notizen als frei editierbares Markdown-Fenster.

Wird ueber einen Knopf in der Kopfzeile geoeffnet (nicht als Reiter, damit der
Auswerte-Workflow ungestoert bleibt). Links Markdown-Editor, rechts
Live-Vorschau (Tabellen, Listen, Ueberschriften). Der Text lebt in
``session.notes`` und wird mit der Session gespeichert/geladen.
"""

from __future__ import annotations

from typing import Any

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QTextCursor

from .markdown_view import set_markdown
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
)

_PLACEHOLDER = (
    "# Probe MoS<sub>2</sub>\n\n"
    "- Herkunft / Prozess: \n"
    "- Beschichtung: \n\n"
    "## EDX-Referenz\n\n"
    "| Element | at% | Linien | Bedingungen |\n"
    "|---------|-----|--------|-------------|\n"
    "| Mo      |     | Mo-L   | 7 kV, Aufsicht |\n"
    "| S       |     | S-K    |              |\n"
)


class NotesDialog(QDialog):
    """Nicht-modales Markdown-Notizfenster fuer die aktuelle Session."""

    def __init__(self, main_window: Any) -> None:
        super().__init__(main_window)
        self.mw = main_window
        self.setWindowTitle("Proben-Info / Notizen (Markdown)")
        self.resize(940, 620)
        self.setModal(False)

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Freie Notizen zur Probe in <b>Markdown</b> (Tabellen, Listen, "
            "Ueberschriften). Links schreiben, rechts die Vorschau. Wird mit "
            "der Session gespeichert.<br>"
            "Tief-/Hochstellen (z. B. MoS<sub>2</sub>, E<sup>2</sup>) ueber die "
            "Knoepfe oder direkt mit <tt>&lt;sub&gt;…&lt;/sub&gt;</tt> / "
            "<tt>&lt;sup&gt;…&lt;/sup&gt;</tt>. <b>LaTeX (<tt>$…$</tt>) wird "
            "nicht unterstuetzt.</b>")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        bar = QHBoxLayout()
        btn_sub = QPushButton("x₂  Tiefstellen")
        btn_sub.setToolTip("Markierten Text tiefstellen (<sub>…</sub>), z. B. MoS₂")
        btn_sub.clicked.connect(lambda: self._wrap("sub"))
        btn_sup = QPushButton("x²  Hochstellen")
        btn_sup.setToolTip("Markierten Text hochstellen (<sup>…</sup>), z. B. E²")
        btn_sup.clicked.connect(lambda: self._wrap("sup"))
        bar.addWidget(btn_sub)
        bar.addWidget(btn_sup)
        bar.addStretch(1)
        layout.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.editor = QPlainTextEdit()
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self.editor.setFont(mono)
        self.editor.setPlaceholderText(_PLACEHOLDER)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        split.addWidget(self.editor)
        split.addWidget(self.preview)
        split.setSizes([470, 470])
        layout.addWidget(split, 1)

        self.editor.textChanged.connect(self._on_changed)
        self.load_from_session()

    def load_from_session(self) -> None:
        """Editor/Vorschau an die (ggf. neu geladene) Session angleichen."""
        text = getattr(self.mw.session, "notes", "") or ""
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        set_markdown(self.preview, text)

    def _on_changed(self) -> None:
        text = self.editor.toPlainText()
        # Direkt in die aktuelle Session schreiben -> wird mit ihr gespeichert.
        self.mw.session.notes = text
        set_markdown(self.preview, text)

    def _wrap(self, tag: str) -> None:
        """Markierten Text in <tag>…</tag> huellen (Tief-/Hochstellen)."""
        cursor = self.editor.textCursor()
        selected = cursor.selectedText()
        if selected:
            cursor.insertText(f"<{tag}>{selected}</{tag}>")
        else:
            cursor.insertText(f"<{tag}></{tag}>")
            # Cursor zwischen die Tags setzen, damit man gleich tippen kann.
            cursor.movePosition(QTextCursor.Left, QTextCursor.MoveAnchor,
                                len(f"</{tag}>"))
            self.editor.setTextCursor(cursor)
        self.editor.setFocus()
