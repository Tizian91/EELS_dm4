"""Dialog „Verhältnis gegen Dicke“: je Binning-Stufe vier Bilder -
Verhältniskarte, Dickenkarte, Abweichung vom Dickentrend und Streudiagramm
Verhältnis gegen Dicke mit robuster Trendgeraden.

Arbeitet nur auf den numpy-Arrays aus ``ratios.compute(...)["_arrays"]``
(kein HyperSpy-Zugriff) - darf daher auch offen bleiben, waehrend ein Worker
rechnet.
"""

from __future__ import annotations

from typing import Any, Callable, Dict

import numpy as np
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)
from matplotlib.figure import Figure
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core import ratios as rmod
from . import settings


class RatioThicknessDialog(QDialog):
    def __init__(self, arrays: Dict[str, Any], label: str, title: str = "",
                 log: Callable[[str], None] = None, parent=None) -> None:
        super().__init__(parent)
        self.arrays = arrays
        self.raw_label = label
        norm = arrays.get("norm")
        self.label = f"{label} / {float(norm):.4g}" if norm else label
        self.base = rmod.base_text(arrays.get("norm_mode") if norm else None)
        self.log = log or (lambda m: None)
        self.setWindowTitle(f"{label} gegen Dicke" + (f" – {title}" if title else ""))
        self.resize(1100, 820)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Binning:"))
        self.combo = QComboBox()
        shape = np.shape(arrays["Z"])
        pixel = arrays.get("pixel")
        for b in rmod.BIN_SCALES:
            if b > min(shape):
                continue
            d = rmod.thickness_blocks(arrays, b)
            n = int(np.isfinite(d["ratio"]).sum()) if d else 0
            if b > 1 and n < rmod.MIN_BLOCKS:
                continue
            name = rmod._scale_name({"bin": b, "size": (pixel[0] * b if pixel else None),
                                     "units": (pixel[1] if pixel else None)})
            self.combo.addItem(f"{name} – {n} {'Pixel' if b == 1 else 'Blöcke'}", b)
        self.combo.currentIndexChanged.connect(self._plot)
        row.addWidget(self.combo)
        row.addStretch(1)
        btn_csv = QPushButton("Blöcke als CSV …")
        btn_csv.setToolTip("Verhältnis, Dicke und Abweichung vom Dickentrend je "
                           "Block (bzw. Pixel) der gewählten Stufe.")
        btn_csv.clicked.connect(self._csv)
        row.addWidget(btn_csv)
        v.addLayout(row)
        self.figure = Figure(figsize=(10, 7.5))
        self.canvas = FigureCanvasQTAgg(self.figure)
        v.addWidget(NavigationToolbar2QT(self.canvas, self))
        v.addWidget(self.canvas, 1)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        self._plot()

    def _b(self) -> int:
        return int(self.combo.currentData() or 1)

    def _plot(self, *_) -> None:
        self.figure.clear()
        d = rmod.thickness_blocks(self.arrays, self._b())
        if d is None:
            self.canvas.draw_idle()
            return
        tl = d["t_label"]
        axes = self.figure.subplots(2, 2)
        panels = [(axes[0, 0], d["ratio"], self.label, "viridis", None),
                  (axes[0, 1], d["t"], tl, "magma", None),
                  (axes[1, 0], d["deviation"],
                   f"Abweichung vom Dickentrend (% {self.base})", "coolwarm", "sym")]
        for ax, data, title, cmap, mode in panels:
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_title(title, fontsize=9)
            if data is None:
                ax.text(0.5, 0.5, "kein Trend bestimmbar", ha="center",
                        va="center", transform=ax.transAxes)
                continue
            fin = np.asarray(data)[np.isfinite(data)]
            lo, hi = (np.percentile(fin, [2, 98]) if fin.size else (None, None))
            if mode == "sym" and fin.size:
                m = float(max(abs(lo), abs(hi)))
                lo, hi = -m, m
            im = ax.imshow(data, cmap=cmap, origin="upper", vmin=lo, vmax=hi,
                           interpolation="nearest")
            self.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        ax = axes[1, 1]
        m = np.isfinite(d["ratio"]) & np.isfinite(d["t"])
        x, y = d["t"][m], d["ratio"][m]
        ax.scatter(x, y, s=8 if self._b() == 1 else 18, alpha=0.6, color="#1f77b4")
        tr = d["trend"]
        if tr is not None and x.size:
            xs = np.linspace(float(x.min()), float(x.max()), 50)
            ax.plot(xs, tr["slope"] * xs + tr["intercept"], color="#d62728",
                    label="robuster Trend")
            ax.legend(fontsize=8, loc="best")
            ax.set_title(f"r = {tr['r']:+.2f} ({rmod._p_text(tr['p'])}), Trend "
                         f"{tr['delta_rel']:+.1%} {self.base} über P5–P95 von {tl}",
                         fontsize=9)
        ax.set_xlabel(tl)
        ax.set_ylabel(self.label)
        ax.grid(alpha=0.3)
        self.figure.tight_layout()
        self.canvas.draw_idle()
        if tr is not None:
            self.lbl.setText(
                f"{int(m.sum())} {'Pixel' if self._b() == 1 else 'Blöcke'} · "
                f"r² = {tr['r'] ** 2:.2f} · Steigung {tr['slope']:.4g} pro {tl} · "
                f"{tl} P5–P95: {tr['t_p5']:.3g}–{tr['t_p95']:.3g}. Links unten: "
                f"Verhältnis nach Abzug des Dickentrends, in % {self.base}. "
                "Bleibt dort Struktur, kommt sie nicht von der Dicke.")
        else:
            self.lbl.setText("Zu wenige gültige Blöcke für einen Trend.")

    def _csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Blöcke als CSV", settings.last_dir("export"), "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        try:
            n = rmod.write_blocks_csv(self.arrays, self._b(), path, self.raw_label)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "CSV", f"Export fehlgeschlagen: {exc}")
            return
        self.log(f"Verhältnis gegen Dicke ({self._b()}×{self._b()}): {n} Zeilen -> {path}")
