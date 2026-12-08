"""Reiter „ROI-Karten".

Fittet nur einen **Ausschnitt** des Spektrumbilds pixelweise (eigenes Modell auf
dem ROI) - so lassen sich teure Fits (z. B. mit **Feinstruktur**, etwa um eine
Pore) auf einen kleinen Bereich beschraenken, statt die ganze Karte zu rechnen.
Zeigt die ROI-Quant-Karten mit denselben Darstellungs-/Export-Werkzeugen wie die
Vollkarten (Farbskala, Maske, Massstab, RGB, Figuren-Editor, CSV).

Das **Einblenden an der echten Position ins Uebersichtsbild** (SI-Box) sitzt im
Reiter „Uebersichtsbilder" (Overlay-Quelle „ROI-Karte").

Einstellungen (Elemente, Bereiche, GOS, Feinstruktur, Kalibrierung) kommen aus
dem Quantifizierungs-Reiter (wie beim ROI-Fit im Pixel-Inspektor).
"""

from __future__ import annotations

from typing import Callable

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import inspect as insp
from ..core import quantification as qmod
from ..core.session import EELSSession
from .layout_helpers import make_split_layout
from .map_display import MapDisplayPanel
from .mpl_canvas import ImageCanvas, SpectrumCanvas


class RoiTab(QWidget):
    def __init__(self, session: EELSSession, run_async: Callable,
                 log: Callable[[str], None], parent: QWidget = None) -> None:
        super().__init__(parent)
        self.session = session
        self.run_async = run_async
        self.log = log
        self.is_busy = lambda: False
        self.get_quant_config = None   # vom Hauptfenster gesetzt
        self._rect = None              # aktuell gezogenes ROI (Navigations-px)

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_view(), init_left=300))

    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.addWidget(QLabel("Konfiguration von Modell:"))
        self.cfg_model_combo = QComboBox()
        self.cfg_model_combo.setToolTip(
            "Welches Quantifizierungsmodell liefert die Fit-Einstellungen\n"
            "(Elemente, GOS, Bereiche, Feinstruktur)?")
        v.addWidget(self.cfg_model_combo)
        v.addWidget(QLabel("ROI auf dem Navigator ziehen, dann fitten:"))
        self.btn_fit = QPushButton("ROI-Karte fitten")
        self.btn_fit.setToolTip("Fittet NUR den gezogenen Ausschnitt pixelweise "
                                "mit den Einstellungen des Quantifizierungs-Reiters "
                                "(inkl. Feinstruktur). Fortschritt unten.")
        self.btn_fit.setEnabled(False)
        self.btn_fit.clicked.connect(self._fit)
        v.addWidget(self.btn_fit)

        v.addWidget(QLabel("Ergebnis:"))
        self.rb_at = QRadioButton("Atomprozent (at%)")
        self.rb_int = QRadioButton("Roh-Intensitaet")
        self.rb_unc = QRadioButton("Unsicherheit σ(at%)")
        self.rb_at.setChecked(True)
        for rb in (self.rb_at, self.rb_int, self.rb_unc):
            rb.toggled.connect(self._replot)
            v.addWidget(rb)

        self.lbl = QLabel("-")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        hint = QLabel("Tipp: Das Einblenden der ROI-Karte an ihrer echten Position "
                      "ins Übersichtsbild sitzt im Reiter „Übersichtsbilder\" "
                      "(Overlay-Quelle „ROI-Karte\").")
        hint.setWordWrap(True)
        v.addWidget(hint)
        v.addStretch(1)
        return panel

    def _build_view(self) -> QWidget:
        # Links: Navigator (ROI ziehen) oben, Mittel-Vorschau (Signal+Modell)
        # unten. Rechts: Karten-Panel (ROI-Fit). Alles ziehbar.
        split = QSplitter(Qt.Horizontal)
        left = QSplitter(Qt.Vertical)
        self.canvas_nav = ImageCanvas()
        self.canvas_nav.enable_rect_selection(self._on_rect)
        self.canvas_nav.set_rect_active(True)
        self.canvas_mean = SpectrumCanvas()
        left.addWidget(self.canvas_nav)
        left.addWidget(self.canvas_mean)
        left.setChildrenCollapsible(False)
        left.setStretchFactor(0, 1)
        left.setStretchFactor(1, 1)
        left.setSizes([420, 320])
        self.panel = MapDisplayPanel(
            self.log,
            signal_provider=self._roi_signal,
            export_meta_provider=self._export_meta,
            thickness_provider=self._roi_thickness,
            model_provider=self._roi_model_name,
            exclusion_provider=self._roi_exclusion)
        split.addWidget(left)
        split.addWidget(self.panel)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([500, 500])
        return split

    # ------------------------------------------------------------------
    def _roi_signal(self):
        """HL-Signal des ROI (fuer Maske/Massstab im Anzeige-Panel)."""
        roi = getattr(self.session, "roi_session", None)
        if roi is not None and roi.has_hl:
            return roi.signal_hl
        return None

    def _roi_thickness(self):
        """Dickenkarte der Vollkarte, auf den ROI zugeschnitten (oder None)."""
        loc = getattr(self.session, "roi_location", None)
        if not loc or len(loc) != 4:
            return None
        return qmod.thickness_reference(self.session, loc=loc)

    def _roi_exclusion(self, shape):
        """Pixel-Ausschluss (volles SI-Gitter) auf den ROI verschoben."""
        from ..core import exclusion as exc
        loc = getattr(self.session, "roi_location", None)
        if not loc or len(loc) != 4:
            return None
        return exc.keep_mask(self.session, shape, loc=loc)

    def _roi_model_name(self):
        roi = getattr(self.session, "roi_session", None)
        try:
            return roi.active_model_name() if roi is not None else None
        except Exception:  # noqa: BLE001
            return None

    def _export_meta(self) -> dict:
        loc = getattr(self.session, "roi_location", None)
        return {"quelle": "ROI-Karte", "roi_position": str(loc)}

    def refresh_navigator(self) -> None:
        if not self.session.has_hl:
            return
        self.canvas_nav.plot_map(insp.navigator_image(self.session.signal_hl),
                                 cmap="gray", title="Navigator - ROI ziehen")
        self.canvas_nav.set_rect_active(True)

    def _on_rect(self, x0, y0, x1, y1) -> None:
        self._rect = (x0, y0, x1, y1)
        self.btn_fit.setEnabled(True)
        self.lbl.setText(f"ROI: x {int(min(x0, x1))}–{int(max(x0, x1))}, "
                         f"y {int(min(y0, y1))}–{int(max(y0, y1))}  → fitten")
        # Sofortige Mittel-Vorschau (Signal + gefittetes Modell gemittelt) OHNE
        # neuen Fit - nutzt den vorhandenen Vollkarten-Fit.
        self._show_mean_preview()

    def _show_mean_preview(self) -> None:
        """Mittleres Spektrum + mittlere Modellkurve ueber das ROI (kein Fit).

        Signal-Mittel folgt der globalen HL-Anzeigequelle (roh/PCA). Die
        Modellkurve stammt aus dem BEREITS gefitteten Vollkarten-Modell
        (per-Pixel-Auswertung, gemittelt) - schnell, ohne teuren ROI-Fit.
        """
        if self.is_busy() or self._rect is None or not self.session.has_hl:
            return
        x0, y0, x1, y1 = self._rect
        model_name = (self.cfg_model_combo.currentText()
                      if hasattr(self, "cfg_model_combo") else None)
        src_pca = (self.session.hl_display_source == "pca"
                   and self.session.has_hl_pca())

        def fn():
            sig = self.session.hl_for_display()
            mean_sig = qmod.roi_mean_spectrum(sig, x0, y0, x1, y1)
            model_curve = insp.roi_mean_model(
                self.session, x0, y0, x1, y1, model_name=model_name)
            return mean_sig, model_curve

        def on_done(res):
            mean_sig, model_curve = res
            tag = " (PCA)" if src_pca else ""
            pairs = [(mean_sig, f"HL{tag} (ROI-Mittel)")]
            if model_curve is not None:
                pairs.append((model_curve, "Modell (ROI-Mittel)"))
            self.canvas_mean.plot_compare(pairs)

        self.run_async(fn, on_done, "ROI-Mittel (Signal + Modell) ...")

    def refresh_hl_display(self) -> None:
        """Mittel-Vorschau mit aktueller HL-Anzeigequelle neu zeichnen."""
        if self._rect is not None:
            self._show_mean_preview()

    def _fit(self) -> None:
        if self.is_busy() or self._rect is None or not self.session.has_hl:
            return
        model_name = self.cfg_model_combo.currentText() if hasattr(self, "cfg_model_combo") else None
        cfg = self.get_quant_config(model_name) if self.get_quant_config else None
        if not cfg or not cfg.get("elements"):
            self.log("Keine Elemente im Quantifizierungs-Reiter eingetragen.")
            return
        x0, y0, x1, y1 = self._rect

        def fn(progress_cb=None):
            roi, loc = qmod.fit_roi_maps(
                self.session, x0, y0, x1, y1,
                elements=cfg["elements"], gos=cfg["gos"],
                fit_ranges=cfg["fit_ranges"] or None,
                fine_structure=cfg["fine_structure"],
                use_low_loss=cfg["use_low_loss"], method=cfg["method"],
                beam_energy=cfg.get("beam_energy"),
                convergence_angle=cfg.get("convergence_angle"),
                collection_angle=cfg.get("collection_angle"),
                free_edge_onsets=cfg.get("free_edge_onsets"),
                progress_cb=progress_cb, reference=cfg.get("reference"))
            self.session.roi_session = roi
            self.session.roi_location = loc
            return True

        def on_done(_):
            self.log("ROI-Karte gefittet.")
            self._replot()

        self.run_async(fn, on_done, "Fitte ROI-Karte ...", with_progress=True)

    # -- Anzeige -----------------------------------------------------
    def _roi_maps(self):
        roi = getattr(self.session, "roi_session", None)
        if roi is None or roi.model is None:
            return None, "at%"
        model_name = self.cfg_model_combo.currentText() if hasattr(self, "cfg_model_combo") else None
        cfg = self.get_quant_config(model_name) if self.get_quant_config else {}
        exclude, k = cfg.get("exclude"), cfg.get("k_factors")
        as_at = self.rb_at.isChecked()
        unc = self.rb_unc.isChecked()
        use = as_at or unc
        maps = qmod.compute_maps(
            roi, as_atomic_percent=as_at, uncertainty=unc,
            exclude=(exclude if use else None), k_factors=(k if use else None))
        kind = "σ(at%)" if unc else ("at%" if as_at else "Intensitaet")
        return maps, kind

    def _replot(self, *_) -> None:
        maps, kind = self._roi_maps()
        if not maps:
            self.panel.clear()
            return
        self.panel.set_maps(maps, kind)

    # ------------------------------------------------------------------
    def _refresh_model_combo(self) -> None:
        """Konfigurations-Modell-Combo mit aktuellen Session-Modellen befuellen."""
        if not hasattr(self, "cfg_model_combo"):
            return
        names = self.session.model_names()
        if not names:
            return
        cur = self.cfg_model_combo.currentText()
        self.cfg_model_combo.blockSignals(True)
        self.cfg_model_combo.clear()
        self.cfg_model_combo.addItems(names)
        if cur in names:
            self.cfg_model_combo.setCurrentText(cur)
        self.cfg_model_combo.blockSignals(False)

    def reset(self) -> None:
        self._rect = None
        self.btn_fit.setEnabled(False)
        self.session.roi_session = None
        self.session.roi_location = None
        self.canvas_nav.clear()
        self.canvas_mean.clear()
        self.panel.clear()
        self.lbl.setText("-")
        if hasattr(self, "cfg_model_combo"):
            self.cfg_model_combo.blockSignals(True)
            self.cfg_model_combo.clear()
            self.cfg_model_combo.blockSignals(False)

    def refresh_after_load(self) -> None:
        self.refresh_navigator()
        self._refresh_model_combo()
        if getattr(self.session, "roi_session", None) is not None:
            self.session.roi_location = tuple(self.session.roi_location or ())
            self._replot()   # gespeicherte ROI-Karte wieder anzeigen
