"""Editor fuer ausgeschlossene Pixel (z. B. Pt-Schutzschicht der FIB-Lamelle).

Rechtecke oder Polygone auf einem waehlbaren Hintergrund (Navigator, Dicke,
Element-Karten) zeichnen. Die Formen gelten im Pixelgitter des vollen SI und
wirken - solange „Ausschluss aktiv" - in allen Karten-Reitern auf Anzeige,
Mittelwerte, Trend-Fit, Dicke-Korrelation, Kalibrierung und Anker-Faktoren.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Tuple

import numpy as np
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)
from matplotlib.figure import Figure
from matplotlib.patches import Polygon as MplPolygon
from matplotlib.patches import Rectangle
from matplotlib.widgets import PolygonSelector, RectangleSelector
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..core import exclusion as exc


class ExclusionDialog(QDialog):
    """Bearbeitet eine KOPIE der Formen; ``result_regions()`` nach OK lesen."""

    def __init__(self, regions: List[Dict[str, Any]], enabled: bool,
                 backdrops: Dict[str, np.ndarray], parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pixel von der Auswertung ausschliessen")
        self.resize(1050, 680)
        self._regions: List[Dict[str, Any]] = copy.deepcopy(list(regions or []))
        self._backdrops = backdrops
        self._selector = None
        self._shape: Tuple[int, int] = (
            next(iter(backdrops.values())).shape if backdrops else (1, 1))

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Hintergrund:"))
        self.combo = QComboBox()
        self.combo.addItems(list(backdrops.keys()))
        self.combo.currentTextChanged.connect(self._redraw)
        top.addWidget(self.combo, 1)
        top.addSpacing(12)
        top.addWidget(QLabel("Werkzeug:"))
        self.rb_rect = QRadioButton("Rechteck")
        self.rb_poly = QRadioButton("Polygon")
        self.rb_rect.setChecked(True)
        self.rb_rect.toggled.connect(self._redraw)
        top.addWidget(self.rb_rect)
        top.addWidget(self.rb_poly)
        top.addSpacing(12)
        self.chk_enabled = QCheckBox("Ausschluss aktiv")
        self.chk_enabled.setChecked(bool(enabled))
        self.chk_enabled.setToolTip(
            "Aus: Formen bleiben gespeichert, wirken aber nicht (Vergleich "
            "mit/ohne Ausschluss).")
        top.addWidget(self.chk_enabled)
        root.addLayout(top)

        content = QHBoxLayout()
        left = QVBoxLayout()
        self.figure = Figure(figsize=(6, 5))
        self.figure.set_layout_engine("constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        left.addWidget(NavigationToolbar2QT(self.canvas, self))
        left.addWidget(self.canvas, 1)
        content.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel("Ausgeschlossene Bereiche:"))
        self.list = QListWidget()
        right.addWidget(self.list, 1)
        btn_del = QPushButton("Markierten entfernen")
        btn_del.clicked.connect(self._remove_selected)
        right.addWidget(btn_del)
        btn_clear = QPushButton("Alle entfernen")
        btn_clear.clicked.connect(self._clear)
        right.addWidget(btn_clear)
        self.lbl_count = QLabel("")
        self.lbl_count.setWordWrap(True)
        right.addWidget(self.lbl_count)
        hint = QLabel(
            "Rechteck: Maustaste gedrueckt halten und ziehen.\n"
            "Polygon: Ecken anklicken, zum Schliessen den ersten Punkt "
            "erneut anklicken (Esc verwirft das angefangene Polygon).\n"
            "Ein Pixel zaehlt als ausgeschlossen, wenn sein Zentrum in der "
            "Form liegt. Zoom/Verschieben ueber die Werkzeugleiste - dabei "
            "das Zoom-Werkzeug danach wieder abwaehlen.")
        hint.setWordWrap(True)
        right.addWidget(hint)
        right_w = QWidget()
        right_w.setLayout(right)
        right_w.setMaximumWidth(320)
        content.addWidget(right_w)
        root.addLayout(content, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._refresh_list()
        self._redraw()

    # ------------------------------------------------------------------
    def result_regions(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self._regions)

    def result_enabled(self) -> bool:
        return self.chk_enabled.isChecked()

    def add_region(self, region: Dict[str, Any]) -> None:
        if region is None:
            return
        self._regions.append(region)
        self._refresh_list()
        # Selector nicht in seinem eigenen Callback neu aufbauen.
        QTimer.singleShot(0, self._redraw)

    # ------------------------------------------------------------------
    def _refresh_list(self) -> None:
        self.list.clear()
        for reg in self._regions:
            self.list.addItem(exc.describe(reg))
        ex = exc.excluded_mask(self._regions, self._shape)
        n = int(ex.sum()) if ex is not None else 0
        total = int(self._shape[0] * self._shape[1])
        self.lbl_count.setText(f"{n} von {total} Pixeln ausgeschlossen "
                               f"({100.0 * n / max(total, 1):.1f} %).")

    def _remove_selected(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._regions):
            self._regions.pop(row)
            self._refresh_list()
            self._redraw()

    def _clear(self) -> None:
        self._regions = []
        self._refresh_list()
        self._redraw()

    def _redraw(self, *_) -> None:
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        name = self.combo.currentText()
        arr = self._backdrops.get(name)
        if arr is None:
            ax.text(0.5, 0.5, "kein Hintergrund", ha="center", va="center")
            ax.axis("off")
            self.canvas.draw_idle()
            return
        arr = np.asarray(arr, dtype=float)
        finite = arr[np.isfinite(arr)]
        lo, hi = (np.percentile(finite, (2, 98)) if finite.size else (None, None))
        im = ax.imshow(arr, origin="upper", cmap="gray", vmin=lo, vmax=hi)
        self.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        ax.set_title(name, fontsize=9)
        ax.set_xlabel("x (px)", fontsize=8)
        ax.set_ylabel("y (px)", fontsize=8)
        # Ausgeschlossene Pixel rot einfaerben + Umrisse.
        ex = exc.excluded_mask(self._regions, arr.shape)
        if ex is not None and ex.any():
            rgba = np.zeros(arr.shape + (4,))
            rgba[ex] = (0.85, 0.1, 0.1, 0.45)
            ax.imshow(rgba, origin="upper", interpolation="nearest")
        for reg in self._regions:
            if reg.get("type") == "rect":
                ax.add_patch(Rectangle(
                    (reg["x0"] - 0.5, reg["y0"] - 0.5),
                    reg["x1"] - reg["x0"] + 1, reg["y1"] - reg["y0"] + 1,
                    fill=False, edgecolor="red", lw=1.2))
            elif reg.get("type") == "polygon":
                ax.add_patch(MplPolygon(np.asarray(reg["points"]), closed=True,
                                        fill=False, edgecolor="red", lw=1.2))
        ax.set_xlim(-0.5, arr.shape[1] - 0.5)
        ax.set_ylim(arr.shape[0] - 0.5, -0.5)
        self._install_selector(ax)
        self.canvas.draw_idle()

    def _install_selector(self, ax) -> None:
        if self.rb_poly.isChecked():
            def on_poly(verts):
                self.add_region(exc.make_polygon(verts))

            self._selector = PolygonSelector(
                ax, on_poly, useblit=True,
                props=dict(color="tab:red", linewidth=1.5))
        else:
            def on_rect(eclick, erelease):
                if None in (eclick.xdata, erelease.xdata,
                            eclick.ydata, erelease.ydata):
                    return
                self.add_region(exc.make_rect(eclick.xdata, erelease.xdata,
                                              eclick.ydata, erelease.ydata))

            self._selector = RectangleSelector(
                ax, on_rect, useblit=True, interactive=False, button=[1],
                minspanx=0.5, minspany=0.5, spancoords="data",
                props=dict(facecolor="tab:red", alpha=0.25,
                           edgecolor="tab:red"))
