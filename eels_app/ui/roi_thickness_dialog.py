"""Dialog „Dickenkarte der ROI“: t/λ (und t in nm, falls bestimmt) nur für
das Rechteck einer ROI zeigen und exportieren - ohne Fit, auch für ROIs ohne
Pixelkarte.

Alles, was HyperSpy-Signale der Session braucht (Zuschnitt, Gesamtsignal für
die Vakuum-Maske, Ausschluss/t/λ-Fenster), wird beim Öffnen EINMAL gerechnet;
danach arbeitet der Dialog nur auf Kopien - er darf daher offen bleiben,
während ein Worker rechnet.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
from PyQt5.QtWidgets import QDialog, QLabel, QVBoxLayout

from ..core import rois as roimod
from ..core.session import EELSSession
from .map_display import MapDisplayPanel


def _total_signal(session: EELSSession, loc, template):
    """Kleines Ersatz-Signal (Gesamtintensität je Pixel des Ausschnitts) für
    Vakuum-Maske und Maßstab des Panels - Kopie, keine Sicht auf die Daten."""
    import hyperspy.api as hs
    if not getattr(session, "has_hl", False):
        return None
    try:
        a, c, b, d = (int(v) for v in loc)
        data = np.asarray(session.signal_hl.data)
        if data.ndim != 3:
            return None
        total = np.asarray(data[c:d, a:b].sum(axis=-1), dtype=float)
        sig = hs.signals.Signal1D(total[..., None])
        for nav, src in zip(sig.axes_manager.navigation_axes,
                            template.axes_manager.signal_axes):
            nav.scale, nav.offset, nav.units = src.scale, src.offset, src.units
        return sig
    except Exception:  # noqa: BLE001
        return None


class RoiThicknessDialog(QDialog):
    def __init__(self, session: EELSSession, roi_name: str,
                 log: Callable[[str], None] = None, parent=None) -> None:
        super().__init__(parent)
        self.roi_name = roi_name
        self.log = log or (lambda m: None)
        self.loc = roimod.roi_loc(session, roi_name)
        self.maps = roimod.thickness_maps(session, loc=self.loc)
        if not self.maps:
            raise ValueError("Keine Dickenkarte vorhanden - zuerst im Reiter "
                             "„Vorverarbeitung“ die Dicke bestimmen.")
        first = next(iter(self.maps.values()))
        shape = first.data.shape
        try:
            keep = roimod.map_keep_mask(session, roi_name, shape, self.loc)
        except Exception:  # noqa: BLE001
            keep = None
        self._keep = None if keep is None else np.asarray(keep, dtype=bool).copy()
        self._total = _total_signal(session, self.loc, first)
        a, c, b, d = self.loc
        self._meta = {"quelle": "Dickenkarte (ROI-Ausschnitt)", "roi": roi_name,
                      "roi_position": f"Spalten {a}-{b - 1}, Zeilen {c}-{d - 1}"}

        self.setWindowTitle(f"Dickenkarte – ROI „{roi_name}“")
        self.resize(900, 640)
        v = QVBoxLayout(self)
        info = QLabel(
            f"ROI „{roi_name}“: Spalten {a}–{b - 1}, Zeilen {c}–{d - 1} "
            f"({shape[1]}×{shape[0]} px). Ausgeschlossene Pixel und Pixel "
            "außerhalb des t/λ-Fensters der ROI sind ausgeblendet und stehen im "
            "CSV mit Maske = 0. x/y im CSV = Position in der Gesamtkarte (wie "
            "bei den ROI-Elementkarten).")
        info.setWordWrap(True)
        v.addWidget(info)
        self.panel = MapDisplayPanel(
            self.log, signal_provider=lambda: self._total,
            export_meta_provider=lambda: dict(self._meta),
            exclusion_provider=self._exclusion, compact=True)
        self.panel.set_maps(self.maps, "", own_scale={k: k for k in self.maps})
        v.addWidget(self.panel, 1)

    def _exclusion(self, shape):
        if self._keep is not None and self._keep.shape == tuple(shape):
            return self._keep
        return None
