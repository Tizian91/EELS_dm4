"""Metadaten-Fenster: Mess-Kenngroessen fuer Publikationen + kompletter Baum.

Reiter „Übersicht (Publikation)“: kuratierte Angaben aus Low-/High-Loss
(Mikroskop, Winkel, Spektrometer, Detektor, Dispersion, Belichtung ...) plus
aus den Daten bestimmte Groessen (Energieaufloesung = ZLP-FWHM, Dosis, t/λ).
Fehlende Pflichtangaben sind markiert. Reiter „Alle Metadaten“: der
vollstaendige ``metadata``/``original_metadata``-Baum mit Suchfeld.

Liest die Signale direkt -> waehrend einer Berechnung (``busy``) gesperrt
(HyperSpy ist nicht thread-sicher).
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QFont
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import metadata as meta
from . import settings

_LEVEL_TXT = {meta.ESSENTIAL: "● Pflicht", meta.RECOMMENDED: "○ empfohlen",
              meta.INFO: ""}
_MISSING_ESSENTIAL = QColor(214, 120, 0)     # orange: Pflichtangabe fehlt
_MISSING = QColor(140, 140, 140)             # grau: sonstige fehlen
_MAX_VALUE_CHARS = 300


class MetadataDialog(QDialog):
    """Nicht-modales Metadaten-Fenster fuer die aktuelle Session."""

    def __init__(self, main_window: Any) -> None:
        super().__init__(main_window)
        self.mw = main_window
        self.setWindowTitle("Metadaten / Messparameter")
        self.resize(1300, 760)
        self.setModal(False)
        self._rows: List[Any] = []
        self._fwhm: Any = None
        self._fwhm_for: Any = None     # Low-Loss, fuer das _fwhm gilt (Cache)
        self._filling = False          # itemChanged waehrend des Aufbaus ignorieren

        layout = QVBoxLayout(self)
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overview(), "Übersicht (Publikation)")
        self.tabs.addTab(self._build_full(), "Alle Metadaten")
        layout.addWidget(self.tabs, 1)
        self.refresh()

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_overview(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        hint = QLabel(
            "Spalte <b>„Manuell (Vorrang)“</b> per Doppelklick bearbeiten - für "
            "Angaben, die in den Dateien fehlen oder falsch sind (separat "
            "gemessene Energieauflösung, Strahlstrom, geprüfte Winkel …). Mit "
            "Einheit eingeben, z. B. „0.38 nA“. Wird mit der Session gespeichert "
            "und geht in die Zusammenfassung ein. <i>Wirkt nicht auf den Fit</i> "
            "(dafür die Mikroskop-Parameter im Quant-Reiter).")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.tree_over = QTreeWidget()
        self.tree_over.setColumnCount(6)
        self.tree_over.setHeaderLabels(
            ["Angabe", "Low-Loss", "High-Loss", "Manuell (Vorrang)", "Paper",
             "Quelle / Hinweis"])
        self.tree_over.setAlternatingRowColors(True)
        # Nur die Spalte „Manuell“ ist editierbar -> Editor gezielt oeffnen
        # (das Item-Flag gilt sonst fuer alle Spalten).
        self.tree_over.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree_over.itemDoubleClicked.connect(self._edit_manual)
        hdr = self.tree_over.header()
        for col, width in ((0, 260), (1, 200), (2, 200), (3, 190), (4, 110)):
            hdr.resizeSection(col, width)
        hdr.setStretchLastSection(True)
        self.tree_over.itemChanged.connect(self._on_manual_edited)
        v.addWidget(self.tree_over, 1)

        bar = QHBoxLayout()
        btn_ref = QPushButton("Aktualisieren")
        btn_ref.setToolTip("Neu einlesen (z. B. nach ZLP-Ausrichtung, Dicke, "
                           "geänderten Mikroskop-Parametern).")
        btn_ref.clicked.connect(self.refresh)
        btn_copy = QPushButton("Als Markdown kopieren")
        btn_copy.clicked.connect(self._copy_markdown)
        btn_save = QPushButton("Speichern …")
        btn_save.setToolTip("Übersicht als Markdown-Datei (.md) speichern.")
        btn_save.clicked.connect(self._save_markdown)
        for b in (btn_ref, btn_copy, btn_save):
            bar.addWidget(b)
        bar.addStretch(1)
        legend = QLabel("<span style='color:#d67800'>— fehlt (Pflicht)</span>"
                        " &nbsp; <span style='color:#8c8c8c'>— fehlt</span>")
        bar.addWidget(legend)
        v.addLayout(bar)
        return w

    def _build_full(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Signal:"))
        self.combo_sig = QComboBox()
        self.combo_sig.currentIndexChanged.connect(self._fill_full_tree)
        top.addWidget(self.combo_sig, 1)
        top.addWidget(QLabel("Suche:"))
        self.edit_filter = QLineEdit()
        self.edit_filter.setPlaceholderText(
            "z. B. dispersion, aperture, detector, convergence …")
        self.edit_filter.setClearButtonEnabled(True)
        self.edit_filter.textChanged.connect(self._apply_filter)
        top.addWidget(self.edit_filter, 2)
        v.addLayout(top)

        self.tree_full = QTreeWidget()
        self.tree_full.setColumnCount(2)
        self.tree_full.setHeaderLabels(["Schlüssel", "Wert"])
        self.tree_full.header().resizeSection(0, 420)
        self.tree_full.setSelectionMode(QTreeWidget.ExtendedSelection)
        v.addWidget(self.tree_full, 1)

        bar = QHBoxLayout()
        btn_exp = QPushButton("Alles aufklappen")
        btn_exp.clicked.connect(self.tree_full.expandAll)
        btn_col = QPushButton("Alles zuklappen")
        btn_col.clicked.connect(self.tree_full.collapseAll)
        btn_cp = QPushButton("Auswahl kopieren")
        btn_cp.setToolTip("Markierte Einträge als „Pfad = Wert“ kopieren.")
        btn_cp.clicked.connect(self._copy_selection)
        for b in (btn_exp, btn_col, btn_cp):
            bar.addWidget(b)
        bar.addStretch(1)
        v.addLayout(bar)
        return w

    # ------------------------------------------------------------------
    # Daten
    # ------------------------------------------------------------------
    def _signals(self) -> List[Tuple[str, Any]]:
        """Alle anzeigbaren Signale der Session (Name, Signal)."""
        s = self.mw.session
        out = []
        if getattr(s, "signal_ll", None) is not None:
            out.append(("Low-Loss", s.signal_ll))
        if getattr(s, "signal_hl", None) is not None:
            out.append(("High-Loss", s.signal_hl))
        for name, img in (getattr(s, "reference_images", None) or {}).items():
            out.append((f"Übersichtsbild: {name}", img))
        return out

    def _results(self) -> Dict[str, Any]:
        s = self.mw.session
        res = dict(getattr(s, "results", None) or {})
        tl = getattr(s, "thickness_tlambda", None)
        if tl is not None:
            try:
                res["t_lambda_std"] = float(np.nanstd(np.asarray(tl.data, float)))
            except Exception:  # noqa: BLE001
                pass
        return res

    def refresh(self) -> None:
        """Beide Reiter aus der aktuellen Session neu aufbauen."""
        if not self._refresh_overview():
            return
        # Signal-Auswahl fuer den Vollbaum (Auswahl halten)
        cur = self.combo_sig.currentText()
        self.combo_sig.blockSignals(True)
        self.combo_sig.clear()
        for name, _sig in self._signals():
            self.combo_sig.addItem(name)
        if cur and self.combo_sig.findText(cur) >= 0:
            self.combo_sig.setCurrentText(cur)
        self.combo_sig.blockSignals(False)
        self._fill_full_tree()

    def _refresh_overview(self) -> bool:
        """Nur die Publikations-Uebersicht neu (False, wenn gerade busy)."""
        if getattr(self.mw, "busy", False):
            self.lbl_status.setText(
                "<b>Es läuft eine Berechnung</b> - die Metadaten werden nicht "
                "gelesen (HyperSpy ist nicht thread-sicher). Danach "
                "„Aktualisieren“ klicken.")
            return False
        s = self.mw.session
        ll = getattr(s, "signal_ll", None)
        hl = getattr(s, "signal_hl", None)
        if ll is None and hl is None:
            self.lbl_status.setText("Noch keine Daten geladen.")
            self.tree_over.clear()
            self._rows = []
        else:
            # ZLP-Messung nur neu, wenn sich das Low-Loss geaendert hat (nicht
            # bei jeder manuellen Eingabe).
            if self._fwhm_for is not ll:
                self._fwhm = meta.zlp_fwhm(ll) if ll is not None else None
                self._fwhm_for = ll
            self._rows = meta.overview(ll, hl, self._results(), self._fwhm,
                                       self._manual())
            self._fill_overview()
            missing = meta.missing_essentials(self._rows)
            if missing:
                self.lbl_status.setText(
                    "<b>Session:</b> {}<br><span style='color:#d67800'><b>"
                    "Pflichtangaben fehlen:</b> {}</span> - in der Spalte "
                    "„Manuell“ ergänzen.".format(s.name, ", ".join(missing)))
            else:
                self.lbl_status.setText(
                    f"<b>Session:</b> {s.name} - alle Pflichtangaben vorhanden. "
                    "Werte mit Hinweis bitte prüfen.")
        return True

    def _manual(self) -> Dict[str, str]:
        s = self.mw.session
        if not isinstance(getattr(s, "manual_metadata", None), dict):
            s.manual_metadata = {}
        return s.manual_metadata

    def _fill_overview(self) -> None:
        self._filling = True
        try:
            self._fill_overview_items()
        finally:
            self._filling = False

    def _fill_overview_items(self) -> None:
        # Scrollposition halten (Neuaufbau nach jeder manuellen Eingabe)
        scroll = self.tree_over.verticalScrollBar().value()
        self.tree_over.clear()
        bold = QFont()
        bold.setBold(True)
        sections: Dict[str, QTreeWidgetItem] = {}
        for r in self._rows:
            parent = sections.get(r.section)
            if parent is None:
                parent = QTreeWidgetItem([r.section])
                parent.setFont(0, bold)
                self.tree_over.addTopLevelItem(parent)
                sections[r.section] = parent
            src = r.ll.source or r.hl.source
            info = "; ".join(x for x in (src, r.note) if x)
            item = QTreeWidgetItem([r.label, r.ll.value or "—", r.hl.value or "—",
                                    r.manual or "", _LEVEL_TXT[r.level], info])
            item.setData(0, Qt.UserRole, r.key)
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            item.setToolTip(5, info)
            item.setToolTip(3, "Doppelklick: von Hand ergänzen/überschreiben "
                               "(mit Einheit). Leeren = Dateiwert gilt.")
            missing = not r.final
            for col, it in ((1, r.ll), (2, r.hl)):
                if not it.value:
                    color = (_MISSING_ESSENTIAL if (r.level == meta.ESSENTIAL
                                                    and missing) else _MISSING)
                    item.setForeground(col, QBrush(color))
                item.setToolTip(col, it.value or "fehlt")
            if r.manual:
                f = QFont()
                f.setBold(True)
                item.setFont(3, f)
            if r.level == meta.ESSENTIAL:
                item.setFont(0, bold)
            parent.addChild(item)
        self.tree_over.expandAll()
        self.tree_over.verticalScrollBar().setValue(scroll)

    def _edit_manual(self, item: QTreeWidgetItem, _column: int = 3) -> None:
        if item.data(0, Qt.UserRole):
            self.tree_over.editItem(item, 3)

    def _on_manual_edited(self, item: QTreeWidgetItem, column: int) -> None:
        """Manuelle Spalte bearbeitet -> session.manual_metadata + neu aufbauen."""
        if self._filling or column != 3:
            return
        key = item.data(0, Qt.UserRole)
        if not key:
            return
        text = item.text(3).strip()
        manual = self._manual()
        if text:
            manual[key] = text
        else:
            manual.pop(key, None)
        # Nach dem Edit-Ereignis neu aufbauen (Dosis/Fehlend-Status aktualisieren)
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(0, self._refresh_overview)

    def _fill_full_tree(self, *_args) -> None:
        self.tree_full.clear()
        if getattr(self.mw, "busy", False):
            return
        sigs = dict(self._signals())
        sig = sigs.get(self.combo_sig.currentText())
        if sig is None:
            return
        tree = meta.full_tree(sig)
        for root_name, d in tree.items():
            root = QTreeWidgetItem([root_name])
            f = QFont()
            f.setBold(True)
            root.setFont(0, f)
            root.setData(0, Qt.UserRole, root_name)
            self.tree_full.addTopLevelItem(root)
            self._add_children(root, d, root_name)
        if self.tree_full.topLevelItemCount():
            self.tree_full.topLevelItem(0).setExpanded(True)
        self._apply_filter(self.edit_filter.text())

    def _add_children(self, parent: QTreeWidgetItem, d: Any, path: str) -> None:
        if isinstance(d, dict):
            for k, v in d.items():
                p = f"{path}.{k}"
                if isinstance(v, dict):
                    item = QTreeWidgetItem([str(k)])
                    item.setData(0, Qt.UserRole, p)
                    parent.addChild(item)
                    self._add_children(item, v, p)
                else:
                    self._add_leaf(parent, str(k), v, p)

    @staticmethod
    def _add_leaf(parent: QTreeWidgetItem, key: str, value: Any, path: str) -> None:
        txt = str(value)
        if isinstance(value, (list, tuple)) and len(value) > 16:
            txt = f"[{len(value)} Werte] " + str(list(value[:8]))[:-1] + ", …]"
        short = txt if len(txt) <= _MAX_VALUE_CHARS else txt[:_MAX_VALUE_CHARS] + " …"
        item = QTreeWidgetItem([key, short])
        item.setData(0, Qt.UserRole, path)
        item.setData(1, Qt.UserRole, txt)
        item.setToolTip(1, txt[:4000])
        item.setToolTip(0, path)
        parent.addChild(item)

    def _apply_filter(self, text: str) -> None:
        needle = (text or "").strip().lower()

        def visit(item: QTreeWidgetItem) -> bool:
            path = str(item.data(0, Qt.UserRole) or item.text(0)).lower()
            value = str(item.data(1, Qt.UserRole) or "").lower()
            own = not needle or needle in path or needle in value
            child_hit = False
            for i in range(item.childCount()):
                child_hit = visit(item.child(i)) or child_hit
            # Treffer im Knoten selbst -> ganzen Unterbaum zeigen
            if own and needle and item.childCount():
                for i in range(item.childCount()):
                    _show_all(item.child(i))
            visible = own or child_hit
            item.setHidden(not visible)
            if needle and child_hit:
                item.setExpanded(True)
            return visible

        def _show_all(item: QTreeWidgetItem) -> None:
            item.setHidden(False)
            for i in range(item.childCount()):
                _show_all(item.child(i))

        for i in range(self.tree_full.topLevelItemCount()):
            visit(self.tree_full.topLevelItem(i))

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    def _markdown(self) -> str:
        return meta.overview_markdown(
            self._rows, f"Messparameter - {self.mw.session.name}")

    def _copy_markdown(self) -> None:
        if self._rows:
            QApplication.clipboard().setText(self._markdown())
            self.mw.log("Messparameter als Markdown in die Zwischenablage kopiert.")

    def _save_markdown(self) -> None:
        if not self._rows:
            return
        start = (getattr(self.mw, "session_path", None)
                 or settings.last_dir("session") or "")
        path, _ = QFileDialog.getSaveFileName(
            self, "Messparameter speichern",
            os.path.join(start, "messparameter.md"), "Markdown (*.md)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self._markdown())
        self.mw.log(f"Messparameter gespeichert: {path}")

    def _copy_selection(self) -> None:
        lines = []
        for item in self.tree_full.selectedItems():
            path = item.data(0, Qt.UserRole) or item.text(0)
            val = item.data(1, Qt.UserRole)
            lines.append(f"{path} = {val}" if val is not None else str(path))
        if lines:
            QApplication.clipboard().setText("\n".join(lines))
