"""Auswertungs-Zusammenfassung: was an den Daten gemacht wurde (fuer Paper).

Zeigt ``core.report``: Messung (inkl. manueller Angaben aus dem Metadaten-
Fenster), Vorverarbeitung, Quantifizierung je Modell, ROI/ELNES, Software,
chronologisches Protokoll und einen englischen Methods-Textbaustein. Liest
Signale/Modelle -> waehrend einer Berechnung (``busy``) gesperrt.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
)

from ..core import report
from . import settings
from .markdown_view import set_markdown


class SummaryDialog(QDialog):
    """Nicht-modales Fenster mit der Auswertungs-Zusammenfassung."""

    def __init__(self, main_window: Any) -> None:
        super().__init__(main_window)
        self.mw = main_window
        self.setWindowTitle("Auswertungs-Zusammenfassung")
        self.resize(1000, 760)
        self.setModal(False)
        self._rep: Optional[Dict[str, Any]] = None

        layout = QVBoxLayout(self)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.tabs = QTabWidget()
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.methods = QPlainTextEdit()
        self.methods.setToolTip(
            "Automatisch erzeugter Entwurf - hier frei editierbar zum Kopieren "
            "(Änderungen werden nicht gespeichert). Platzhalter in [eckigen "
            "Klammern] ergänzen, Zitate prüfen.")
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self.raw.setFont(mono)
        self.tabs.addTab(self.view, "Zusammenfassung")
        self.tabs.addTab(self.methods, "Methods-Text (englisch)")
        self.tabs.addTab(self.raw, "Markdown")
        layout.addWidget(self.tabs, 1)

        bar = QHBoxLayout()
        btn_ref = QPushButton("Aktualisieren")
        btn_ref.clicked.connect(self.refresh)
        btn_meth = QPushButton("Methods-Text kopieren")
        btn_meth.clicked.connect(
            lambda: self._copy(self.methods.toPlainText(), "Methods-Text"))
        btn_md = QPushButton("Markdown kopieren")
        btn_md.clicked.connect(
            lambda: self._copy(self.raw.toPlainText(), "Zusammenfassung"))
        btn_save = QPushButton("Speichern …")
        btn_save.setToolTip("Zusammenfassung als .md (+ processing.json daneben) "
                            "speichern. Beim Session-Speichern passiert das "
                            "automatisch im Session-Ordner.")
        btn_save.clicked.connect(self._save)
        btn_meta = QPushButton("Messparameter ergänzen …")
        btn_meta.setToolTip("Öffnet das Metadaten-Fenster (Spalte „Manuell“), "
                            "z. B. für Energieauflösung oder Strahlstrom.")
        btn_meta.clicked.connect(self._open_metadata)
        for b in (btn_ref, btn_meth, btn_md, btn_save, btn_meta):
            bar.addWidget(b)
        bar.addStretch(1)
        layout.addLayout(bar)
        self.refresh()

    def refresh(self) -> None:
        if getattr(self.mw, "busy", False):
            self.lbl_status.setText(
                "<b>Es läuft eine Berechnung</b> - die Zusammenfassung wird "
                "danach über „Aktualisieren“ erstellt.")
            return
        s = self.mw.session
        if getattr(s, "signal_ll", None) is None and getattr(s, "signal_hl", None) is None:
            self.lbl_status.setText("Noch keine Daten geladen.")
            self._rep = None
            for w in (self.view, self.methods, self.raw):
                w.clear()
            return
        try:
            self._rep = report.build_report(s)
        except Exception as exc:  # noqa: BLE001
            self.lbl_status.setText(f"Zusammenfassung fehlgeschlagen: {exc}")
            return
        md = report.report_markdown(self._rep)
        set_markdown(self.view, md)
        self.raw.setPlainText(md)
        self.methods.setPlainText(report.methods_text(self._rep))
        missing = [a["label"] for k, a in (self._rep.get("acquisition") or {}).items()
                   if not k.startswith("_") and a.get("level") == "essential"
                   and not a.get("value")]
        n_log = len(self._rep.get("processing_log") or [])
        txt = (f"<b>Session:</b> {s.name} - {len(self._rep.get('models') or [])} "
               f"Modell(e), {n_log} protokollierte Schritte.")
        if not n_log:
            txt += (" <i>Ältere Session ohne Protokoll: die Angaben stammen aus "
                    "dem gespeicherten Zustand.</i>")
        if missing:
            txt += ("<br><span style='color:#d67800'><b>Fehlende Pflichtangaben:"
                    f"</b> {', '.join(missing)}</span> - über „Messparameter "
                    "ergänzen …“ nachtragen.")
        self.lbl_status.setText(txt)

    def _copy(self, text: str, what: str) -> None:
        if text:
            QApplication.clipboard().setText(text)
            self.mw.log(f"{what} in die Zwischenablage kopiert.")

    def _save(self) -> None:
        if not self._rep:
            return
        start = (getattr(self.mw, "session_path", None)
                 or settings.last_dir("session") or "")
        path, _ = QFileDialog.getSaveFileName(
            self, "Zusammenfassung speichern",
            os.path.join(start, "summary.md"), "Markdown (*.md)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(report.report_markdown(self._rep))
        js = os.path.splitext(path)[0] + "_processing.json"
        with open(js, "w", encoding="utf-8") as f:
            json.dump(self._rep, f, indent=2, ensure_ascii=False,
                      default=report._json_default)
        self.mw.log(f"Zusammenfassung gespeichert: {path} (+ {os.path.basename(js)})")

    def _open_metadata(self) -> None:
        if hasattr(self.mw, "open_metadata"):
            self.mw.open_metadata()
