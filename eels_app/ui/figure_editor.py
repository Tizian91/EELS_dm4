"""Figuren-Editor: Popup mit voller Kontrolle über eine Abbildung + Export.

Öffnet die aktuell gezeigte Abbildung (als Spec) in einem Fenster mit
Live-Vorschau. Einstellbar: Größe (cm), Schrift/-größe, Farbskala,
Liniendicke/-farbe, x/y-Limits, Spalten. Export: gesamt oder Subfiguren
einzeln (+ Colorbar als eigenes Bild), mit DPI/Format.
"""

from __future__ import annotations

import os
from typing import Optional

import numpy as np
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)
from matplotlib.figure import Figure
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from . import settings
from .figure_render import default_style, render_figure

_CMAPS = ["viridis", "plasma", "inferno", "magma", "cividis",
          "gray", "hot", "afmhot", "turbo", "jet", "coolwarm"]
_FONTS = ["", "DejaVu Sans", "Arial", "Times New Roman", "Calibri",
          "serif", "sans-serif"]

# Seiten-Presets (Breite_cm, Höhe_cm)
_PAGES = {
    "aus": None,
    "A4 quer": (29.7, 21.0),
    "A4 hoch": (21.0, 29.7),
    "A5 quer": (21.0, 14.85),
    "A5 hoch": (14.85, 21.0),
    "PowerPoint 16:9": (33.87, 19.05),
    "PowerPoint 4:3": (25.4, 19.05),
    "Benutzerdefiniert": "custom",
}


class FigureEditorDialog(QDialog):
    def __init__(self, spec: dict, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Abbildung bearbeiten & exportieren")
        # Maximieren/Minimieren zulassen (QDialog blendet die Knoepfe sonst aus).
        self.setWindowFlags(self.windowFlags()
                            | Qt.WindowMaximizeButtonHint
                            | Qt.WindowMinimizeButtonHint)
        self.resize(1200, 720)
        self.spec = spec
        self.style = default_style()
        if spec.get("cmap"):
            self.style["cmap"] = spec["cmap"]
        n_series = len(spec.get("series", [])) if spec.get("kind") == "spectrum" else 0
        self.style["colors"] = [None] * n_series
        if spec.get("linestyles"):          # Startwerte aus dem Canvas
            self.style["linestyles"] = list(spec["linestyles"])

        # Ziehbarer Splitter: Steuerspalte breiter ziehbar (statt fixer Breite).
        root = QHBoxLayout(self)
        self._split = QSplitter()  # horizontal (Standard)
        self._split.addWidget(self._build_controls())
        self._split.addWidget(self._build_preview())
        self._split.setStretchFactor(0, 0)
        self._split.setStretchFactor(1, 1)
        self._split.setChildrenCollapsible(False)
        self._split.setSizes([380, 820])
        root.addWidget(self._split)
        self._sync()

    # ------------------------------------------------------------------
    def _build_preview(self) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        self.fig = Figure()
        self.canvas = FigureCanvasQTAgg(self.fig)
        bar = QHBoxLayout()
        tb = NavigationToolbar2QT(self.canvas, self)
        # WICHTIG: Der Speichern-Knopf der Vorschau-Toolbar wuerde die
        # A4-GERAHMTE Vorschau (Seitenrahmen, winzige zentrierte Figur)
        # speichern. Er wird auf den echten Export umgeleitet (Bildgroesse,
        # ohne Seitenrahmen) - die 'Vorlage' ist reine Editor-Referenz.
        tb.save_figure = lambda *a: self._export_whole()
        bar.addWidget(tb, 1)
        self.btn_full = QPushButton("Vollbild")
        self.btn_full.setToolTip("Editor als Vollbild anzeigen (F11; Esc oder "
                                 "erneut fuer zurueck).")
        self.btn_full.clicked.connect(self._toggle_full)
        bar.addWidget(self.btn_full)
        v.addLayout(bar)
        v.addWidget(self.canvas, 1)
        return wrap

    def _toggle_full(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.btn_full.setText("Vollbild")
        else:
            self.showFullScreen()
            self.btn_full.setText("Vollbild verlassen")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_F11:
            self._toggle_full()
            return
        if event.key() == Qt.Key_Escape and self.isFullScreen():
            self._toggle_full()  # Esc verlaesst Vollbild, statt Dialog zu schliessen
            return
        super().keyPressEvent(event)

    def _build_controls(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        # Mindestbreite statt fester Breite -> per Splitter breiter ziehbar.
        scroll.setMinimumWidth(300)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        kind = self.spec.get("kind")

        # Größe
        g = QGroupBox("Größe")
        f = QFormLayout(g)
        self.w = self._d(self.style["width_cm"], 1, 60, " cm")
        self.h = self._d(self.style["height_cm"], 1, 60, " cm")
        f.addRow("Breite", self.w)
        f.addRow("Höhe", self.h)
        layout.addWidget(g)

        # Seitenrahmen (Referenz)
        g = QGroupBox("Seitenrahmen (Referenz)")
        f = QFormLayout(g)
        self.page_combo = QComboBox()
        self.page_combo.addItems(list(_PAGES.keys()))
        self.page_combo.currentTextChanged.connect(self._sync)
        self.page_w = self._d(21.0, 1, 200, " cm")
        self.page_h = self._d(29.7, 1, 200, " cm")
        self.page_w.valueChanged.connect(self._sync)
        self.page_h.valueChanged.connect(self._sync)
        f.addRow("Vorlage", self.page_combo)
        f.addRow("Breite", self.page_w)
        f.addRow("Höhe", self.page_h)
        layout.addWidget(g)

        # Schrift
        g = QGroupBox("Schrift")
        f = QFormLayout(g)
        self.font = QComboBox(); self.font.addItems(_FONTS)
        self.font.currentTextChanged.connect(self._sync)
        self.title_pt = self._d(self.style["title_pt"], 4, 40, " pt")
        self.label_pt = self._d(self.style["label_pt"], 4, 40, " pt")
        self.tick_pt = self._d(self.style["tick_pt"], 4, 40, " pt")
        self.legend_pt = self._d(self.style["legend_pt"], 4, 40, " pt")
        f.addRow("Familie", self.font)
        f.addRow("Titel", self.title_pt)
        f.addRow("Beschriftung", self.label_pt)
        f.addRow("Ticks", self.tick_pt)
        f.addRow("Legende", self.legend_pt)
        if kind == "spectrum":
            self.chk_edges = QCheckBox("Kanten-Marker zeigen")
            self.chk_edges.setChecked(bool(self.spec.get("show_edges")))
            self.chk_edges.setToolTip(
                "Uebernimmt die im Plot aktiven Kanten-Marker (Onset-Linien + "
                "Element-Labels) in die Abbildung - so wie 'Kanten zeigen'.")
            self.chk_edges.stateChanged.connect(self._sync)
            self.edge_pt = self._d(self.style["edge_pt"], 4, 40, " pt")
            f.addRow(self.chk_edges)
            f.addRow("Kanten-Text", self.edge_pt)
            self.chk_grid = QCheckBox("Gitter zeigen")
            self.chk_grid.setChecked(bool(self.style.get("grid")))
            self.chk_grid.setToolTip("Blendet ein Hilfsgitter (x/y) hinter der Kurve ein.")
            self.chk_grid.stateChanged.connect(self._sync)
            f.addRow(self.chk_grid)
        layout.addWidget(g)

        # Achsen-Limits
        g = QGroupBox("Achsen-Limits (leer = auto)")
        f = QFormLayout(g)
        self.xmin = QLineEdit(); self.xmax = QLineEdit()
        self.ymin = QLineEdit(); self.ymax = QLineEdit()
        for e in (self.xmin, self.xmax, self.ymin, self.ymax):
            e.setPlaceholderText("auto")
            e.editingFinished.connect(self._sync)
        rx = QHBoxLayout(); rx.addWidget(self.xmin); rx.addWidget(self.xmax)
        ry = QHBoxLayout(); ry.addWidget(self.ymin); ry.addWidget(self.ymax)
        wx = QWidget(); wx.setLayout(rx); wy = QWidget(); wy.setLayout(ry)
        f.addRow("x (min/max)", wx)
        f.addRow("y (min/max)", wy)
        layout.addWidget(g)

        # Beschriftung (Titel/Achsen) - für englische Publikationen editierbar
        g = QGroupBox("Beschriftung")
        f = QFormLayout(g)
        self._title_edits = {}
        if kind == "spectrum":
            self.e_title = QLineEdit(); self.e_title.setText(self.spec.get("title", "") or "")
            self.e_xlabel = QLineEdit(self.spec.get("xlabel", ""))
            self.e_ylabel = QLineEdit(self.spec.get("ylabel", ""))
            for e in (self.e_title, self.e_xlabel, self.e_ylabel):
                e.editingFinished.connect(self._sync)
            f.addRow("Titel", self.e_title)
            f.addRow("x-Achse", self.e_xlabel)
            f.addRow("y-Achse", self.e_ylabel)
        elif kind in ("maps", "rgb"):
            self.e_cblabel = QLineEdit(self.spec.get("colorbar_label", "") or "")
            self.e_cblabel.editingFinished.connect(self._sync)
            f.addRow("Colorbar-Titel", self.e_cblabel)
            if kind == "maps":
                for name in self.spec.get("maps", {}):
                    e = QLineEdit(str(name))
                    e.editingFinished.connect(self._sync)
                    f.addRow(f"Titel '{name}'", e)
                    self._title_edits[name] = e
            else:
                self.e_title = QLineEdit()
                self.e_title.setPlaceholderText("(automatisch)")
                self.e_title.editingFinished.connect(self._sync)
                f.addRow("Titel", self.e_title)
        layout.addWidget(g)

        if kind in ("maps", "rgb"):
            g = QGroupBox("Karte")
            f = QFormLayout(g)
            self.cmap = QComboBox(); self.cmap.addItems(_CMAPS)
            if self.style["cmap"] in _CMAPS:
                self.cmap.setCurrentText(self.style["cmap"])
            self.cmap.currentTextChanged.connect(self._sync)
            f.addRow("Farbskala", self.cmap)
            self.cbar_w = self._d(0.046, 0.02, 0.30, "", 3, step=0.005)
            self.cbar_w.setToolTip("Dicke der Farbskala - groesserer Wert = "
                                   "breiterer Balken (wirkt am deutlichsten beim "
                                   "gemeinsamen Farbbalken / wenigen Spalten).")
            self.cbar_w.valueChanged.connect(self._sync)
            f.addRow("Colorbar-Breite", self.cbar_w)
            if kind == "maps":
                self.ncols = QSpinBox(); self.ncols.setRange(0, 8)
                self.ncols.setSpecialValueText("auto")
                self.ncols.valueChanged.connect(self._sync)
                f.addRow("Spalten", self.ncols)
            layout.addWidget(g)

        if kind == "spectrum":
            g = QGroupBox("Linien (je Kurve)")
            f = QFormLayout(g)
            self._color_btns = []
            self._lw_spins = []
            self._ls_combos = []
            for i, (_, _, label) in enumerate(self.spec["series"]):
                btn = QPushButton(f"Farbe: {label or f'Linie {i+1}'}")
                btn.clicked.connect(lambda _=False, idx=i: self._pick_color(idx))
                lw = self._d(self.style["linewidth"], 0.2, 6, "", 1)
                lw.valueChanged.connect(self._sync)
                ls = QComboBox()
                for name, code in (("durchgezogen", "-"), ("gestrichelt", "--"),
                                   ("Strichpunkt", "-."), ("gepunktet", ":")):
                    ls.addItem(name, code)
                init_ls = (self.style.get("linestyles") or [])
                if i < len(init_ls) and init_ls[i]:
                    j = ls.findData(init_ls[i])
                    if j >= 0:
                        ls.setCurrentIndex(j)
                ls.currentIndexChanged.connect(self._sync)
                rw = QWidget(); rl = QHBoxLayout(rw)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.addWidget(btn, 1)
                rl.addWidget(QLabel("Dicke")); rl.addWidget(lw)
                rl.addWidget(QLabel("Stil")); rl.addWidget(ls)
                f.addRow(rw)
                self._color_btns.append(btn)
                self._lw_spins.append(lw)
                self._ls_combos.append(ls)
            layout.addWidget(g)

        layout.addStretch(1)

        # Export
        gx = QGroupBox("Export")
        fx = QVBoxLayout(gx)
        row = QHBoxLayout()
        self.dpi = QSpinBox(); self.dpi.setRange(72, 1200); self.dpi.setValue(300)
        self.fmt = QComboBox(); self.fmt.addItems(["png", "pdf", "svg", "tif"])
        row.addWidget(QLabel("DPI")); row.addWidget(self.dpi)
        row.addWidget(QLabel("Format")); row.addWidget(self.fmt)
        fx.addLayout(row)
        btn_all = QPushButton("Gesamt exportieren ...")
        btn_all.clicked.connect(self._export_whole)
        fx.addWidget(btn_all)
        if kind == "maps":
            btn_each = QPushButton("Subfiguren einzeln (+ Colorbar) ...")
            btn_each.clicked.connect(self._export_individual)
            fx.addWidget(btn_each)
        layout.addWidget(gx)

        # Live-Updates verdrahten
        for wdg in (self.w, self.h, self.title_pt, self.label_pt, self.tick_pt,
                    self.legend_pt):
            wdg.valueChanged.connect(self._sync)
        if hasattr(self, "edge_pt"):
            self.edge_pt.valueChanged.connect(self._sync)

        scroll.setWidget(panel)
        return scroll

    # ------------------------------------------------------------------
    def _sync(self) -> None:
        self.style["width_cm"] = self.w.value()
        self.style["height_cm"] = self.h.value()
        self.style["font_family"] = self.font.currentText()
        self.style["title_pt"] = self.title_pt.value()
        self.style["label_pt"] = self.label_pt.value()
        self.style["tick_pt"] = self.tick_pt.value()
        self.style["legend_pt"] = self.legend_pt.value()
        if hasattr(self, "chk_edges"):
            self.style["show_edges"] = self.chk_edges.isChecked()
            self.style["edge_pt"] = self.edge_pt.value()
        if hasattr(self, "chk_grid"):
            self.style["grid"] = self.chk_grid.isChecked()
        self.style["xlim"] = self._lim(self.xmin, self.xmax)
        self.style["ylim"] = self._lim(self.ymin, self.ymax)
        if hasattr(self, "cmap"):
            self.style["cmap"] = self.cmap.currentText()
        if hasattr(self, "cbar_w"):
            self.style["cbar_width"] = self.cbar_w.value()
        if hasattr(self, "ncols"):
            self.style["ncols"] = self.ncols.value()
        if hasattr(self, "_lw_spins"):
            self.style["linewidths"] = [s.value() for s in self._lw_spins]
            self.style["linestyles"] = [c.currentData() for c in self._ls_combos]

        # Seitenrahmen
        preset = _PAGES.get(self.page_combo.currentText())
        custom = preset == "custom"
        self.page_w.setEnabled(custom)
        self.page_h.setEnabled(custom)
        if preset is None:
            self.style["page"] = None
        elif custom:
            self.style["page"] = (self.page_w.value(), self.page_h.value())
        else:
            self.style["page"] = preset

        # Beschriftung
        if hasattr(self, "e_title") and self.spec.get("kind") in ("spectrum", "rgb"):
            self.style["title"] = self.e_title.text() or None
        if hasattr(self, "e_xlabel"):
            self.style["xlabel"] = self.e_xlabel.text()
            self.style["ylabel"] = self.e_ylabel.text()
        if hasattr(self, "e_cblabel"):
            self.style["colorbar_label"] = self.e_cblabel.text()
        if self._title_edits:
            self.style["titles"] = {n: e.text() for n, e in self._title_edits.items()}

        self._update_preview()

    def _update_preview(self) -> None:
        try:
            render_figure(self.fig, self.spec, self.style)
            self.canvas.draw_idle()
        except Exception as exc:  # noqa: BLE001
            self.window().statusBar().showMessage(str(exc), 4000) \
                if self.window() and hasattr(self.window(), "statusBar") else None

    def _pick_color(self, idx: int) -> None:
        col = QColorDialog.getColor(QColor("#1f77b4"), self, "Linienfarbe")
        if col.isValid():
            self.style["colors"][idx] = col.name()
            self._color_btns[idx].setStyleSheet(f"color: {col.name()}")
            self._update_preview()

    # ------------------------------------------------------------------
    def _export_whole(self) -> None:
        ext = self.fmt.currentText()
        path, _ = QFileDialog.getSaveFileName(
            self, "Abbildung exportieren",
            os.path.join(settings.last_dir("export"), f"abbildung.{ext}"),
            f"{ext.upper()} (*.{ext})")
        if not path:
            return
        settings.remember_path(path, "export")
        self._render_to_file(path, self.spec, self.style)
        QMessageBox.information(self, "Export", f"Gespeichert:\n{path}")

    def _export_individual(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Zielordner", settings.last_dir("export"))
        if not folder:
            return
        settings.remember_path(folder, "export")
        ext = self.fmt.currentText()
        maps = self.spec["maps"]
        # gemeinsame Skala für vergleichbare Einzelbilder + eine Colorbar
        from .mpl_canvas import _scale_limits
        allv = np.concatenate([np.asarray(a, float).ravel() for a in maps.values()])
        lo, hi = _scale_limits(allv, self.spec.get("clip_percentile"))
        if self.spec.get("zero_floor") and lo is not None:
            lo = 0.0
        shared_style = dict(self.style)
        shared_style["vmin"], shared_style["vmax"] = lo, hi
        shared_style["ncols"] = 1
        titles = self.style.get("titles") or {}
        for name, arr in maps.items():
            sub = dict(self.spec)
            sub["maps"] = {name: arr}
            sub["shared_scale"] = False
            out = os.path.join(folder, f"{_safe(titles.get(name, name))}.{ext}")
            self._render_to_file(out, sub, shared_style)
        self._export_colorbar(os.path.join(folder, f"colorbar.{ext}"))
        QMessageBox.information(
            self, "Export",
            f"{len(maps)} Karten + Colorbar gespeichert in\n{folder}")

    def _export_colorbar(self, path: str) -> None:
        import matplotlib as mpl
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from .mpl_canvas import _scale_limits

        maps = self.spec["maps"]
        allv = np.concatenate([np.asarray(a, float).ravel() for a in maps.values()])
        lo, hi = _scale_limits(allv, self.spec.get("clip_percentile"))
        if self.spec.get("zero_floor") and lo is not None:
            lo = 0.0
        fig = Figure(figsize=(self.style["height_cm"] / 2.54 * 0.4,
                              self.style["height_cm"] / 2.54))
        FigureCanvasAgg(fig)
        ax = fig.add_axes([0.1, 0.06, 0.35, 0.88])
        norm = mpl.colors.Normalize(vmin=lo, vmax=hi)
        cb = mpl.colorbar.ColorbarBase(
            ax, cmap=mpl.colormaps[self.style["cmap"]], norm=norm)
        cb.set_label(self.spec.get("colorbar_label", ""),
                     fontsize=self.style["label_pt"])
        cb.ax.tick_params(labelsize=self.style["tick_pt"])
        if self.style.get("font_family"):
            for t in fig.findobj(match=lambda o: hasattr(o, "set_fontfamily")):
                try:
                    t.set_fontfamily(self.style["font_family"])
                except Exception:  # noqa: BLE001
                    pass
        fig.savefig(path, dpi=self.style["dpi"], bbox_inches="tight")

    def _render_to_file(self, path: str, spec: dict, style: dict) -> None:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        fig = Figure()
        FigureCanvasAgg(fig)
        # Export in Bildgröße - der Seitenrahmen ist nur Editor-Referenz.
        render_figure(fig, spec, style, for_export=True)
        fig.savefig(path, dpi=int(self.dpi.value()), bbox_inches="tight")

    # ------------------------------------------------------------------
    @staticmethod
    def _d(value, lo, hi, suffix="", decimals=1, step=None) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi); s.setDecimals(decimals); s.setValue(float(value))
        # Ohne expliziten Schritt nutzt QDoubleSpinBox 1.0 - bei kleinen
        # Wertebereichen (z. B. Colorbar-Breite 0.02-0.30) springt der Pfeil
        # dann sofort ans Min/Max. Sinnvoll: 10^-decimals, sonst uebergeben.
        s.setSingleStep(step if step is not None else 10 ** -decimals)
        if suffix:
            s.setSuffix(suffix)
        return s

    @staticmethod
    def _lim(emin: QLineEdit, emax: QLineEdit):
        try:
            a, b = emin.text().strip(), emax.text().strip()
            if a == "" or b == "":
                return None
            return (float(a.replace(",", ".")), float(b.replace(",", ".")))
        except ValueError:
            return None


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name))


def open_figure_editor(canvas, parent: Optional[QWidget] = None) -> None:
    """Öffnet den Figuren-Editor mit dem aktuell im Canvas gezeigten Plot."""
    spec = canvas.current_spec() if hasattr(canvas, "current_spec") else None
    if not spec:
        QMessageBox.information(parent, "Hinweis",
                               "Kein Plot vorhanden - bitte zuerst etwas anzeigen.")
        return
    FigureEditorDialog(spec, parent).exec_()
