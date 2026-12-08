"""Diagnose-Dialog: Korrelation von at%-Karten mit der Dickenkarte.

Zeigt fuer jede (angezeigte) Element-Karte ein Streudiagramm gegen die
Dicke (t/lambda oder t in nm) samt Pearson-Korrelationskoeffizient und
Regressionsgerade. Nutzen: erkennen, ob eine at%-Karte - besonders eine auf
PCA-Daten gefittete - ein dickenkorreliertes Muster traegt (Warnsignal fuer
systematischen Dickeneinfluss statt echter Chemie).

Links laesst sich auf einer Karte ein **ROI-Rechteck** ziehen (Backdrop frei
waehlbar: Dickenkarte oder eine Elementkarte). Das ROI ist rein raeumlich und
gilt - da alle Karten dasselbe Pixelgitter teilen - fuer ALLE Streudiagramme
gleichzeitig. So laesst sich featuregenau pruefen, ob eine Dickenkorrelation
nur lokal (z. B. an einer Pore) oder global besteht.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import numpy as np
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)
from matplotlib.figure import Figure
from matplotlib.widgets import RectangleSelector
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import quantification as qt


class MapCorrelationDialog(QDialog):
    def __init__(self, session, maps: Dict[str, Any], kind: str,
                 mask=None, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.session = session
        self.maps = maps or {}
        self.kind = kind
        self.mask = mask
        # ROI in Pixel-Indizes (row0, row1, col0, col1) oder None = ganze Karte.
        self._roi: Optional[Tuple[int, int, int, int]] = None
        self.setWindowTitle("Dicke-Korrelation der Karten")
        self.resize(1180, 640)

        root = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Dicke-Referenz:"))
        self.ref_combo = QComboBox()
        self._refs = self._available_refs()
        self.ref_combo.addItems(list(self._refs.keys()))
        self.ref_combo.currentTextChanged.connect(self._replot)
        row.addWidget(self.ref_combo)
        row.addSpacing(16)
        row.addWidget(QLabel("ROI-Karte:"))
        self.backdrop_combo = QComboBox()
        self.backdrop_combo.addItems(self._backdrop_names())
        self.backdrop_combo.currentTextChanged.connect(self._draw_backdrop)
        row.addWidget(self.backdrop_combo)
        self.btn_reset_roi = QPushButton("ROI zurücksetzen")
        self.btn_reset_roi.clicked.connect(self._reset_roi)
        self.btn_reset_roi.setEnabled(False)
        row.addWidget(self.btn_reset_roi)
        row.addStretch(1)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        row.addWidget(self.lbl, 2)
        root.addLayout(row)

        content = QHBoxLayout()
        # Links: Karte zum ROI-Ziehen.
        left = QVBoxLayout()
        left.addWidget(QLabel("Rechteck ziehen → ROI für alle Diagramme:"))
        self.map_figure = Figure(figsize=(3.4, 3.4))
        self.map_figure.set_layout_engine("constrained")
        self.map_canvas = FigureCanvasQTAgg(self.map_figure)
        self.map_canvas.setMinimumWidth(320)
        left.addWidget(self.map_canvas, 1)
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setMaximumWidth(360)
        content.addWidget(left_w)

        # Rechts: Streudiagramm-Gitter.
        right = QVBoxLayout()
        self.figure = Figure(figsize=(7, 5))
        self.figure.set_layout_engine("constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        right.addWidget(NavigationToolbar2QT(self.canvas, self))
        right.addWidget(self.canvas, 1)
        right_w = QWidget()
        right_w.setLayout(right)
        content.addWidget(right_w, 1)
        root.addLayout(content, 1)

        self._rect_selector: Optional[RectangleSelector] = None
        self._draw_backdrop()
        self._replot()

    def _available_refs(self) -> Dict[str, Any]:
        refs: Dict[str, Any] = {}
        if getattr(self.session, "thickness_tlambda", None) is not None:
            refs["t/lambda"] = self.session.thickness_tlambda
        if getattr(self.session, "thickness_t", None) is not None:
            refs["t (nm)"] = self.session.thickness_t
        return refs

    def _backdrop_names(self) -> list:
        """Karten, auf denen sich das ROI ziehen laesst (Dicke + Elemente)."""
        names = list(self._refs.keys())
        names += [f"Karte: {el}" for el in self.maps.keys()]
        return names

    def _backdrop_data(self) -> Tuple[Optional[np.ndarray], str]:
        name = self.backdrop_combo.currentText()
        if name in self._refs:
            data = self._refs[name]
        elif name.startswith("Karte: "):
            data = self.maps.get(name[len("Karte: "):])
        else:
            data = None
        arr = np.asarray(getattr(data, "data", data), dtype=float) \
            if data is not None else None
        return arr, name

    # -- ROI-Backdrop ------------------------------------------------
    def _draw_backdrop(self, *_) -> None:
        self.map_figure.clear()
        arr, name = self._backdrop_data()
        ax = self.map_figure.add_subplot(111)
        if arr is None or arr.ndim != 2:
            ax.text(0.5, 0.5, "keine Karte", ha="center", va="center")
            ax.axis("off")
            self.map_canvas.draw_idle()
            self._rect_selector = None
            return
        im = ax.imshow(arr, origin="upper", cmap="viridis")
        self.map_figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        ax.set_title(name, fontsize=9)
        ax.set_xlabel("x (px)", fontsize=8)
        ax.set_ylabel("y (px)", fontsize=8)
        ax.tick_params(labelsize=7)
        self._install_selector(ax)
        # Bestehendes ROI als Rechteck sichtbar halten.
        if self._roi is not None:
            r0, r1, c0, c1 = self._roi
            self._rect_selector.extents = (c0 - 0.5, c1 + 0.5, r0 - 0.5, r1 + 0.5)
        self.map_canvas.draw_idle()

    def _install_selector(self, ax) -> None:
        def onselect(eclick, erelease):
            arr, _ = self._backdrop_data()
            if arr is None:
                return
            xs = sorted((eclick.xdata, erelease.xdata))
            ys = sorted((eclick.ydata, erelease.ydata))
            if None in xs or None in ys:
                return
            h, w = arr.shape
            c0 = int(np.clip(round(xs[0]), 0, w - 1))
            c1 = int(np.clip(round(xs[1]), 0, w - 1))
            r0 = int(np.clip(round(ys[0]), 0, h - 1))
            r1 = int(np.clip(round(ys[1]), 0, h - 1))
            if c1 < c0 or r1 < r0:
                return
            self._roi = (r0, r1, c0, c1)
            self.btn_reset_roi.setEnabled(True)
            self._replot()

        self._rect_selector = RectangleSelector(
            ax, onselect, useblit=True, interactive=True, button=[1],
            props=dict(facecolor="tab:orange", alpha=0.2,
                       edgecolor="tab:orange"))

    def _reset_roi(self) -> None:
        self._roi = None
        self.btn_reset_roi.setEnabled(False)
        self._draw_backdrop()
        self._replot()

    def _roi_mask(self, shape) -> Optional[np.ndarray]:
        """Bool-Maske aus dem ROI-Rechteck (True = im ROI)."""
        if self._roi is None:
            return None
        r0, r1, c0, c1 = self._roi
        m = np.zeros(shape, dtype=bool)
        m[r0:r1 + 1, c0:c1 + 1] = True
        return m

    def _effective_mask(self, shape) -> Optional[np.ndarray]:
        """Vakuum-Maske ∩ ROI (beide raeumlich, gleiche Form)."""
        roi = self._roi_mask(shape)
        base = None
        if self.mask is not None and getattr(self.mask, "shape", None) == shape:
            base = np.asarray(self.mask, dtype=bool)
        if roi is None:
            return base
        return roi if base is None else (base & roi)

    # -- Streudiagramme ----------------------------------------------
    def _replot(self, *_) -> None:
        self.figure.clear()
        if not self._refs:
            self.lbl.setText("Keine Dickenkarte vorhanden - bitte zuerst im "
                             "Reiter 'Vorverarbeitung' die Dicke bestimmen.")
            self.canvas.draw_idle()
            return
        if not self.maps:
            self.lbl.setText("Keine Karten vorhanden - bitte zuerst 'Karten "
                             "berechnen'.")
            self.canvas.draw_idle()
            return
        ref_name = self.ref_combo.currentText()
        ref = self._refs.get(ref_name)
        ref_arr = np.asarray(getattr(ref, "data", ref), dtype=float)
        mask = self._effective_mask(ref_arr.shape)
        elements = list(self.maps.keys())
        n = len(elements)
        ncols = min(3, n)
        nrows = int(np.ceil(n / ncols))
        results = []
        for i, el in enumerate(elements):
            ax = self.figure.add_subplot(nrows, ncols, i + 1)
            res = qt.map_correlation(self.maps[el], ref, mask=mask)
            if res is None:
                ax.set_title(f"{el}: Form passt nicht", fontsize=9)
                ax.axis("off")
                results.append((el, float("nan")))
                continue
            x, y, r = res["x"], res["y"], res["r"]
            ax.scatter(x, y, s=4, alpha=0.25, edgecolors="none", color="tab:blue")
            if np.isfinite(res["slope"]):
                xs = np.array([np.nanmin(x), np.nanmax(x)])
                ax.plot(xs, res["slope"] * xs + res["intercept"],
                        color="tab:red", lw=1.2)
            ax.set_title(f"{el}:  r = {r:+.2f}  (n={res['n']})", fontsize=9)
            ax.set_xlabel(ref_name, fontsize=8)
            ax.set_ylabel(self.kind, fontsize=8)
            ax.tick_params(labelsize=7)
            results.append((el, r))
        # Zusammenfassung + Einordnung
        roi_note = ""
        if self._roi is not None:
            r0, r1, c0, c1 = self._roi
            roi_note = (f"  [ROI x{c0}–{c1}, y{r0}–{r1}]")
        parts = [f"{el}: r={r:+.2f}" for el, r in results]
        strong = [el for el, r in results if np.isfinite(r) and abs(r) >= 0.5]
        note = ("  →  |r|≥0.5 deutet auf spuerbaren Dickeneinfluss: "
                + ", ".join(strong)) if strong else \
               "  →  schwache Korrelation (|r|<0.5) fuer alle Elemente."
        self.lbl.setText(
            f"Pearson r ({self.kind} vs. {ref_name}){roi_note}:  "
            + " · ".join(parts) + note)
        self.canvas.draw_idle()
