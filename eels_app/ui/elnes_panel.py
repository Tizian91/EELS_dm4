"""Reiter „ELNES" im ROI-Reiter: Vorschau + festgehaltene Netto-Kanten.

Oben der Plot (Vorschau gestrichelt, festgehaltene Kurven durchgezogen),
darunter die Liste der festgehaltenen Eintraege (Haekchen = im Plot zeigen,
Name editierbar). Normierung auf die Flaeche der Netto-Kante in einem Fenster
relativ zum Onset; Export als CSV (normiert, falls eingeschaltet).
"""

from __future__ import annotations

import os
from typing import Callable, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import elnes as elmod
from ..core import elnes_recipe as erm
from ..core import rois as roimod
from . import settings
from .mpl_canvas import SpectrumCanvas

_CYCLE = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b",
          "#e377c2", "#17becf", "#bcbd22", "#7f7f7f"]

COLUMNS = ["", "Name", "Element", "ROI", "Modell", "Methode", "Signal",
           "Pixel", "S/N", "Festgehalten", "Rezept", "Status"]
_COL_RECIPE = len(COLUMNS) - 2


def _swatch(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class ElnesPanel(QWidget):
    def __init__(self, get_session: Callable, log: Callable[[str], None],
                 elements_provider: Optional[Callable] = None,
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self._get_session = get_session
        self.log = log
        self._elements_provider = elements_provider
        self._preview: List[dict] = []
        self._filling = False
        self.on_hold: Optional[Callable[[], None]] = None
        # Wird nach jeder Aenderung eines Normierfensters gerufen (Rezept-Status).
        self.on_norm_changed: Optional[Callable[[], None]] = None

        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        split = QSplitter(Qt.Vertical)

        top = QWidget()
        tv = QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        self.canvas = SpectrumCanvas()
        tv.addWidget(self.canvas, 1)
        opt = QHBoxLayout()
        self.chk_sub = QCheckBox("Daten + abgezogene Kurven")
        self.chk_sub.setToolTip("Zu jeder Netto-Kante das gefittete Spektrum "
                                "und die abgezogene Kurve mitzeigen.")
        self.chk_sub.toggled.connect(lambda *_: self.replot())
        opt.addWidget(self.chk_sub)
        self.chk_norm = QCheckBox("Normieren")
        self.chk_norm.setToolTip(
            "Jede Kurve durch die Fläche ihrer Netto-Kante im Fenster "
            "(relativ zum Onset) teilen - macht ROIs unterschiedlicher Dicke "
            "bzw. Elementmenge in der FORM vergleichbar. Das Fenster sollte "
            "hinter der Feinstruktur liegen und vor der nächsten Kante enden.")
        self.chk_norm.toggled.connect(lambda *_: self.replot())
        opt.addWidget(self.chk_norm)
        opt.addWidget(QLabel("Fenster für"))
        self.norm_el = QComboBox()
        self.norm_el.setToolTip(
            "Das Normierfenster wird je Element gemerkt (auch über "
            "Programmstarts): z. B. S-L2,3 +30…+50 eV, Mo-M4,5 (verzögerte "
            "Kante) +0…+50 eV. Hier das Element wählen, dessen Fenster "
            "bearbeitet wird.")
        self.norm_el.currentIndexChanged.connect(lambda *_: self._norm_el_changed())
        opt.addWidget(self.norm_el)
        opt.addWidget(QLabel(": Onset"))
        self._norm_windows = dict(settings.get_json("elnes_norm_windows", {})
                                  or {})
        self.norm_lo = QDoubleSpinBox()
        self.norm_hi = QDoubleSpinBox()
        for sb, val in ((self.norm_lo, 30.0), (self.norm_hi, 50.0)):
            sb.setRange(-50.0, 300.0)
            sb.setDecimals(1)
            sb.setSingleStep(5.0)
            sb.setValue(val)
            sb.setSuffix(" eV")
            sb.valueChanged.connect(lambda *_: self._norm_changed())
        opt.addWidget(self.norm_lo)
        opt.addWidget(QLabel("…"))
        opt.addWidget(self.norm_hi)
        self.chk_norm_show = QCheckBox("Fenster zeigen")
        self.chk_norm_show.setChecked(True)
        self.chk_norm_show.setToolTip(
            "Normierfenster im Plot grau hinterlegen (je Onset ein Band) - zum "
            "Prüfen, ob es hinter der Feinstruktur und vor der nächsten Kante "
            "liegt. Nur Anzeige: nicht im CSV und nicht im Figuren-Editor.")
        self.chk_norm_show.toggled.connect(lambda *_: self.replot())
        opt.addWidget(self.chk_norm_show)
        opt.addStretch(1)
        tv.addLayout(opt)
        self.lbl_preview = QLabel("")
        self.lbl_preview.setWordWrap(True)
        tv.addWidget(self.lbl_preview)
        split.addWidget(top)

        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 0, 0, 0)
        hb = QHBoxLayout()
        self.btn_hold = QPushButton("Vorschau festhalten")
        self.btn_hold.setToolTip(
            "Die gestrichelten Vorschau-Kurven mit ihren Einstellungen in die "
            "Liste übernehmen. Festgehaltene Kurven werden mit der Session "
            "gespeichert.")
        self.btn_hold.clicked.connect(self.hold_preview)
        self.btn_hold.setEnabled(False)
        hb.addWidget(self.btn_hold)
        self.btn_drop = QPushButton("Vorschau verwerfen")
        self.btn_drop.clicked.connect(self.clear_preview)
        self.btn_drop.setEnabled(False)
        hb.addWidget(self.btn_drop)
        hb.addStretch(1)
        self.btn_del = QPushButton("Löschen")
        self.btn_del.setToolTip("Markierte Einträge aus der Liste entfernen.")
        self.btn_del.clicked.connect(self._delete_selected)
        hb.addWidget(self.btn_del)
        btn_csv = QPushButton("CSV …")
        btn_csv.setToolTip("Angehakte Einträge als CSV (mit Einstellungen; "
                           "normiert, wenn Normieren an ist; mit Daten, "
                           "abgezogener Kurve und Untergrund, wenn „Daten + "
                           "abgezogene Kurven“ an ist).")
        btn_csv.clicked.connect(self._export_csv)
        hb.addWidget(btn_csv)
        bv.addLayout(hb)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)
        bv.addWidget(self.table, 1)
        self.lbl_info = QLabel(
            "Festgehaltene Netto-Kanten (werden mit der Session gespeichert). "
            "Häkchen = im Plot zeigen, Doppelklick auf den Namen = umbenennen.")
        self.lbl_info.setWordWrap(True)
        bv.addWidget(self.lbl_info)
        split.addWidget(bottom)
        split.setSizes([420, 260])
        split.setChildrenCollapsible(False)
        v.addWidget(split)

    # ------------------------------------------------------------------
    @property
    def session(self):
        return self._get_session()

    def window_of(self, element: Optional[str]) -> List[float]:
        """Gemerktes Normierfenster des Elements (sonst Standard)."""
        w = self._norm_windows.get(element or "")
        if w and len(w) == 2:
            return sorted(float(v) for v in w)
        return elmod.default_norm_window(element)

    def norm_windows(self) -> Optional[dict]:
        """``{element: fenster}`` der geplotteten Elemente, None = aus."""
        if not self.chk_norm.isChecked():
            return None
        els = {e.get("element") for e in self._plotted()}
        return {el: self.window_of(el) for el in els}

    def set_norm_window(self, element: str, window) -> None:
        """Normierfenster eines Elements von aussen setzen (z. B. aus einem
        ELNES-Rezept); wird wie eine Eingabe gemerkt."""
        if not element or not window:
            return
        w = sorted(float(v) for v in window)
        self._norm_windows[element] = w
        try:
            settings.set_json("elnes_norm_windows", self._norm_windows)
        except Exception:  # noqa: BLE001 - nur Komfort
            pass
        if self.norm_el.currentText() == element:
            for sb, v in ((self.norm_lo, w[0]), (self.norm_hi, w[1])):
                sb.blockSignals(True)
                sb.setValue(v)
                sb.blockSignals(False)
        self.refresh()

    def _norm_el_changed(self) -> None:
        if self._filling:
            return
        lo, hi = self.window_of(self.norm_el.currentText())
        for sb, v in ((self.norm_lo, lo), (self.norm_hi, hi)):
            sb.blockSignals(True)
            sb.setValue(v)
            sb.blockSignals(False)
        self.replot()

    def _norm_changed(self) -> None:
        el = self.norm_el.currentText()
        if el:
            w = sorted([float(self.norm_lo.value()), float(self.norm_hi.value())])
            if w != self.window_of(el):
                self._norm_windows[el] = w
                try:
                    settings.set_json("elnes_norm_windows", self._norm_windows)
                except Exception:  # noqa: BLE001 - nur Komfort
                    pass
        self._refresh_recipe_column()
        if self.chk_norm.isChecked() or self.chk_norm_show.isChecked():
            self.replot()
        if self.on_norm_changed:
            self.on_norm_changed()

    def _plotted(self) -> List[dict]:
        sess = self.session
        held = [e for e in (elmod.entries(sess) if sess is not None else [])
                if e.get("visible", True)]
        return held + list(self._preview)

    def _sync_norm_elements(self) -> None:
        """Element-Auswahl des Normierfensters = Elemente im Plot."""
        els = []
        for e in self._plotted():
            if e.get("element") and e["element"] not in els:
                els.append(e["element"])
        cur = self.norm_el.currentText()
        if [self.norm_el.itemText(i) for i in range(self.norm_el.count())] == els:
            return
        was = self._filling
        self._filling = True
        try:
            self.norm_el.clear()
            self.norm_el.addItems(els)
            if cur in els:
                self.norm_el.setCurrentText(cur)
        finally:
            self._filling = was
        if self.norm_el.currentText() != cur:
            lo, hi = self.window_of(self.norm_el.currentText())
            for sb, v in ((self.norm_lo, lo), (self.norm_hi, hi)):
                sb.blockSignals(True)
                sb.setValue(v)
                sb.blockSignals(False)

    # ------------------------------------------------------------------
    # Vorschau
    # ------------------------------------------------------------------
    def set_preview(self, curves: List[dict], info: str = "") -> None:
        self._preview = list(curves or [])
        self.lbl_preview.setText(info if self._preview else "")
        self.btn_hold.setEnabled(bool(self._preview))
        self.btn_drop.setEnabled(bool(self._preview))
        self.replot()

    def preview(self) -> List[dict]:
        return list(self._preview)

    def clear_preview(self) -> None:
        self.set_preview([])

    def hold_preview(self) -> int:
        if not self._preview:
            return 0
        held = [elmod.hold(self.session, c) for c in self._preview]
        for e in held:
            self.log(f"ELNES festgehalten: {e['label']}.")
        self._preview = []
        self.lbl_preview.setText("")
        self.btn_hold.setEnabled(False)
        self.btn_drop.setEnabled(False)
        self.refresh()
        if self.on_hold:
            self.on_hold()
        return len(held)

    # ------------------------------------------------------------------
    # Liste
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Tabelle aus ``session.elnes`` neu aufbauen und neu zeichnen."""
        sess = self.session
        items = elmod.entries(sess) if sess is not None else []
        roi_names = set(roimod.names(sess)) if sess is not None else set()
        self._filling = True
        try:
            self.table.setRowCount(len(items))
            for i, e in enumerate(items):
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled
                             | Qt.ItemIsSelectable)
                chk.setCheckState(Qt.Checked if e.get("visible", True)
                                  else Qt.Unchecked)
                chk.setData(Qt.UserRole, e.get("id"))
                chk.setIcon(_swatch(self._color_of(e)))
                self.table.setItem(i, 0, chk)
                name = QTableWidgetItem(e.get("label") or elmod.auto_label(e))
                name.setFlags(Qt.ItemIsEditable | Qt.ItemIsEnabled
                              | Qt.ItemIsSelectable)
                self.table.setItem(i, 1, name)
                vals = [e.get("element", ""), e.get("roi", ""), e.get("model", ""),
                        elmod.method_text(e),
                        "PCA" if e.get("source") == "pca" else "Roh",
                        str(e.get("n_pixels", "")),
                        "" if e.get("snr") is None else f"{float(e['snr']):.0f}",
                        e.get("held", "")]
                for j, txt in enumerate(vals, start=2):
                    it = QTableWidgetItem(str(txt))
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    if j == 3 and e.get("selection"):
                        it.setToolTip(e["selection"])
                    self.table.setItem(i, j, it)
                self._set_recipe_item(i, e)
                status, tip = self._status(sess, e, roi_names)
                st = QTableWidgetItem(status)
                st.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                if tip:
                    st.setToolTip(tip)
                if status != "✓":
                    st.setForeground(QBrush(QColor("#9a6700")))
                self.table.setItem(i, len(COLUMNS) - 1, st)
        finally:
            self._filling = False
        self.replot()

    def _set_recipe_item(self, row: int, e: dict) -> None:
        ok, diffs = erm.entry_status(e, self.window_of(e.get("element")))
        r = e.get("recipe") or {}
        if ok is None:
            it = QTableWidgetItem("–")
            it.setToolTip("Ohne ELNES-Rezept berechnet.")
        else:
            it = QTableWidgetItem(("✓ " if ok else "⚠ ") + str(r.get("name", "")))
            tip = f"Rezept „{r.get('name', '')}“ (Fingerabdruck {r.get('fingerprint', '')})"
            if diffs:
                tip += "\nAbweichend: " + "; ".join(diffs)
                it.setForeground(QBrush(QColor("#9a6700")))
            it.setToolTip(tip)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row, _COL_RECIPE, it)

    def _refresh_recipe_column(self) -> None:
        sess = self.session
        if sess is None:
            return
        was = self._filling
        self._filling = True
        try:
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                e = elmod.get(sess, it.data(Qt.UserRole)) if it else None
                if e is not None:
                    self._set_recipe_item(r, e)
        finally:
            self._filling = was

    @staticmethod
    def _status(sess, e, roi_names):
        notes, tips = [], []
        if e.get("roi") not in roi_names:
            notes.append("ROI gelöscht")
            tips.append("Die ROI existiert nicht mehr; die Kurve bleibt erhalten.")
        stale = elmod.is_stale(sess, e) if sess is not None else None
        if e.get("model") not in (sess.model_names() if sess is not None else []):
            notes.append("Modell gelöscht")
        elif stale:
            notes.append("≠ Einstellungen")
            tips.append("Die Einstellungen des Modells wurden nach dem "
                        "Festhalten geändert - die Kurve entspricht dem alten "
                        "Stand. Neu berechnen und erneut festhalten, falls "
                        "nötig.")
        return (", ".join(notes) or "✓"), "\n".join(tips)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        eid = self.table.item(item.row(), 0).data(Qt.UserRole)
        e = elmod.get(self.session, eid)
        if e is None:
            return
        if item.column() == 0:
            e["visible"] = item.checkState() == Qt.Checked
            self.replot()
        elif item.column() == 1:
            txt = item.text().strip()
            e["label"] = txt or elmod.auto_label(e)
            self.replot()

    def _selected_ids(self) -> List[str]:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [self.table.item(r, 0).data(Qt.UserRole) for r in rows]

    def _delete_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        if QMessageBox.question(
                self, "ELNES löschen",
                f"{len(ids)} festgehaltene Netto-Kante(n) löschen?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        for eid in ids:
            elmod.remove(self.session, eid)
        self.refresh()

    def _export_csv(self) -> None:
        items = [e for e in elmod.entries(self.session) if e.get("visible", True)]
        if not items:
            QMessageBox.information(self, "Hinweis",
                                    "Keine angehakten festgehaltenen Netto-Kanten.")
            return
        base = (getattr(self.session, "name", "") or "elnes").strip() or "elnes"
        path, _ = QFileDialog.getSaveFileName(
            self, "Netto-Kanten als CSV",
            os.path.join(settings.last_dir("export"), f"{base}_elnes.csv"),
            "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        try:
            norm = ({e.get("element"): self.window_of(e.get("element"))
                     for e in items} if self.chk_norm.isChecked() else None)
            with_sub = self.chk_sub.isChecked()
            n = elmod.write_csv(items, path, norm, with_sub=with_sub)
        except ValueError as exc:
            QMessageBox.warning(self, "Hinweis", str(exc))
            return
        extra = " (mit Daten, abgezogener Kurve und Untergrund)" if with_sub else ""
        self.log(f"{n} Netto-Kante(n) exportiert{extra}: {path}")

    # ------------------------------------------------------------------
    # Plot
    # ------------------------------------------------------------------
    def _color_of(self, e: dict) -> str:
        return e.get("_plot_color") or e.get("color") or "#888888"

    def _assign_colors(self, curves: List[dict]) -> None:
        used = set()
        k = 0
        for e in curves:
            col = e.get("color") or _CYCLE[0]
            while col in used:
                col = _CYCLE[k % len(_CYCLE)]
                k += 1
            used.add(col)
            e["_plot_color"] = col

    def replot(self) -> None:
        from .edge_tools import element_edge_markers

        sess = self.session
        held = [e for e in (elmod.entries(sess) if sess is not None else [])
                if e.get("visible", True)]
        curves = [(e, "-", e.get("label") or elmod.auto_label(e)) for e in held]
        curves += [(e, "--", "Vorschau · " + elmod.auto_label(e))
                   for e in self._preview]
        self._assign_colors([c[0] for c in curves])
        # Farbsymbole der Tabelle nachziehen (ohne itemChanged -> Rekursion)
        was = self._filling
        self._filling = True
        try:
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                e = elmod.get(sess, it.data(Qt.UserRole)) if it else None
                if e is not None:
                    it.setIcon(_swatch(self._color_of(e)))
        finally:
            self._filling = was
        self._sync_norm_elements()
        if not curves:
            self.canvas.clear()
            return
        norm = self.norm_windows()
        with_sub = self.chk_sub.isChecked()
        series, colors, styles = [], [], []
        for e, ls, label in curves:
            try:
                y = elmod.normalized(e, elmod.window_for(e, norm))
            except ValueError as exc:
                self.log(f"Normierung: {exc}")
                y = elmod.normalized(e, None)
                norm_e = None
            else:
                norm_e = elmod.window_for(e, norm)
            snr = f", S/N {float(e['snr']):.0f}" if e.get("snr") is not None else ""
            series.append((e["energy"], y,
                           f"{label} ({e.get('n_pixels', '?')} px{snr})"))
            colors.append(self._color_of(e))
            styles.append(ls)
            if with_sub:
                for key_, lbl, sls in (("data", "Daten", "-"),
                                       ("subtracted", "abgezogen", "--"),
                                       ("background", "Untergrund", ":")):
                    if e.get(key_) is None:
                        continue
                    try:
                        ys = elmod.normalized(e, norm_e, key_)
                    except ValueError:
                        ys = elmod.normalized(e, None, key_)
                    series.append((e["energy"], ys, f"{lbl} · {e.get('roi')}"))
                    colors.append(self._color_of(e))
                    styles.append(sls)
        ylabel = ("Intensität / Fläche (a.u.)" if norm else "Intensität (a.u.)")
        self.canvas.plot_xy_multi(series, xlabel="Energy loss (eV)",
                                  ylabel=ylabel, markers=False)
        for line, col, ls, (_, _, lbl) in zip(self.canvas.ax.get_lines(),
                                              colors, styles, series):
            line.set_color(col)
            line.set_linestyle(ls)
            if lbl.startswith(("Daten", "abgezogen", "Untergrund")):
                line.set_alpha(0.55)
        spec = self.canvas.current_spec()
        if spec is not None:
            spec["linestyles"] = styles
        self.canvas.ax.legend(fontsize=7)
        self.canvas.ax.axhline(0, color="0.6", lw=0.6)
        onsets = [float(e.get("onset") or 0.0) for e, _, _ in curves]
        x_hi = max(onsets) + 35
        if self.chk_norm_show.isChecked():
            # je (Element, Onset) ein Band mit dem Fenster DIESES Elements
            bands = {(e.get("element"), round(float(e.get("onset") or 0.0), 1))
                     for e, _, _ in curves}
            for el, on in sorted(bands, key=lambda b: b[1]):
                lo, hi = self.window_of(el)
                # +15 eV: naechste Kante (Marker) hinter dem Fenster sichtbar
                x_hi = max(x_hi, on + hi + 15)
                self.canvas.ax.axvspan(
                    on + lo, on + hi, color="0.5",
                    alpha=0.18 if self.chk_norm.isChecked() else 0.10,
                    lw=0, zorder=0, label="_nolegend_")
        self.canvas.ax.set_xlim(min(onsets) - 20, x_hi)
        els = []
        for e, _, _ in curves:
            more = None
            if self._elements_provider is not None:
                try:
                    more = self._elements_provider(e.get("model"))
                except Exception:  # noqa: BLE001
                    more = None
            for el in (more or [e.get("element")]):
                if el and el not in els:
                    els.append(el)
        if els:
            self.canvas.set_edge_markers(
                element_edge_markers(els, all_subshells=True), True)
        self.canvas.autoscale_y_visible()
