"""Galerie der PCA-Komponenten: je Zeile Loading-Karte + Factor-Spektrum.

Dient der Beurteilung, wie viele Komponenten echtes Signal sind:

- echte Komponente: Karte mit Probenstruktur (Partikel, Raender,
  Dickengradient), Spektrum mit erkennbaren Kanten/Verlaeufen;
- Rauschen: Karte als strukturloses "Salz und Pfeffer", Spektrum als
  hochfrequentes Zittern.

Die Kennzahlen aus :func:`preprocessing.pca_component_metrics` stehen im
Titel jeder Zeile; Komponenten bis zum gewaehlten n sind als "behalten"
markiert.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PyQt5.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from .mpl_canvas import _CanvasBase

_KEEP_COLOR = "#1a7f37"
_DROP_COLOR = "#9a6700"


class PCAComponentCanvas(_CanvasBase):
    """Zeilen ``Karte | Spektrum`` je Komponente, scrollbar."""

    _ROW_H = 210
    _MIN_W = 640

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, constrained=True)

    def _build_layout(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self.canvas)
        layout.addWidget(self._scroll)

    def plot_components(self, comps: list, n_keep: int,
                        metrics: Optional[dict] = None) -> None:
        """``comps`` aus :func:`preprocessing.pca_component_data`."""
        self.figure.clear()
        self._last_spec = None
        if not comps:
            self.canvas.draw_idle()
            return
        rows = len(comps)
        self.canvas.setMinimumSize(self._MIN_W, rows * self._ROW_H)
        gs = self.figure.add_gridspec(rows, 2, width_ratios=[1, 1.6])
        sp = metrics.get("spatial") if metrics else None
        sc = metrics.get("spectral") if metrics else None
        structured = metrics.get("structured") if metrics else None
        tr = metrics.get("thickness_r") if metrics else None
        for r, c in enumerate(comps):
            i = c["index"]
            keep = i <= n_keep
            color = _KEEP_COLOR if keep else _DROP_COLOR
            tag = "behalten" if keep else "verworfen"
            info = ""
            if sp is not None and i - 1 < len(sp):
                verdict = ("Struktur" if structured[i - 1] else "kein Muster")
                thick = ""
                if tr is not None and i - 1 < len(tr) and np.isfinite(tr[i - 1]):
                    thick = f", r Dicke {tr[i - 1]:+.2f}"
                info = (f"  |  r räumlich {sp[i - 1]:.2f}, "
                        f"r spektral {sc[i - 1]:.2f}{thick}  →  {verdict}")

            ax_m = self.figure.add_subplot(gs[r, 0])
            load = np.asarray(c["loading"], dtype=float)
            if load.ndim >= 2 and min(load.shape[-2:]) > 1:
                img = load.reshape(load.shape[-2:]) if load.ndim > 2 else load
                lim = float(np.nanpercentile(np.abs(img), 99.5)) or 1.0
                im = ax_m.imshow(img, cmap="RdBu_r", vmin=-lim, vmax=lim)
                ax_m.set_xticks([])
                ax_m.set_yticks([])
                self.figure.colorbar(im, ax=ax_m, fraction=0.046, pad=0.02)
            else:
                ax_m.plot(np.ravel(load), lw=0.8, color=color)
                ax_m.axhline(0, color="0.6", lw=0.6)
                ax_m.set_xlabel("Pixel", fontsize=8)
                ax_m.tick_params(labelsize=7)
            ax_m.set_title(f"#{i} Karte ({tag})", fontsize=9, color=color)

            ax_s = self.figure.add_subplot(gs[r, 1])
            ax_s.plot(c["energy"], c["factor"], lw=0.8, color=color)
            ax_s.axhline(0, color="0.6", lw=0.6)
            ax_s.set_title(f"#{i} Spektrum{info}", fontsize=9, color=color)
            ax_s.tick_params(labelsize=7)
            if r == rows - 1:
                ax_s.set_xlabel(c.get("energy_label", "Energy loss (eV)"),
                                fontsize=8)
        self.canvas.draw_idle()
