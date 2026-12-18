"""Wiederverwendbares Anzeige-Panel fuer Ergebnis-Karten.

Kapselt die :class:`MultiMapCanvas` samt aller Darstellungs-Optionen (Farbskala,
gemeinsame Skala, Spalten, Element-Auswahl + at%-Renormierung, Perzentil-
Kontrast, Vakuum-Maske, Massstab, Nullpunkt, RGB-Komposit) und der Export-
Knoepfe (Figuren-Editor, CSV). So teilen sich Quantifizierungs- und ROI-Karten
dieselben Werkzeuge.

Benutzung: ``set_maps(maps, kind)`` uebergibt das aktuelle Karten-Dict
(``{Element: Signal}``) und die Art (``"at%"`` / ``"Intensitaet"`` / ``"σ(at%)"``);
das Panel kuemmert sich um Auswahl, Renormierung und Neuzeichnen. ``mask``/
``Massstab`` werden aus dem via ``signal_provider`` gelieferten HL-Signal
bestimmt (fuer ROI-Karten das ROI-Signal, fuer die Vollkarte das Gesamtsignal).
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import settings
from .mpl_canvas import MultiMapCanvas

_CMAPS = ["viridis", "plasma", "inferno", "magma", "cividis", "gray",
          "hot", "afmhot", "turbo", "jet", "coolwarm"]

EXCLUSION_TOOLTIP = (
    "Bereiche, die nicht zur Auswertung gehoeren (z. B. Pt-Schutzschicht der\n"
    "FIB-Lamelle), per Rechteck/Polygon ausschliessen. Gilt fuer ALLE\n"
    "Karten-Reiter und wird mit der Session gespeichert: Anzeige,\n"
    "Mittelwerte, summary.csv, Dicken-Trend-Fit, Dicke-Korrelation,\n"
    "Kalibrierung (k-Faktoren), Anker/Konsistenz und Uebersichtsbild-Overlay.")


def _set_layout_visible(layout, visible: bool) -> None:
    """Alle Widgets einer (verschachtelten) Layout-Zeile ein-/ausblenden."""
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            item.widget().setVisible(visible)
        elif item.layout() is not None:
            _set_layout_visible(item.layout(), visible)


def smooth_display(maps: dict, window) -> dict:
    """Anzeige-Kopien mit Box-Glättung (``window`` None/<=1 -> unveraendert)."""
    from ..core import quantification as qmod

    if not window or window <= 1:
        return maps
    out = {}
    for el, m in maps.items():
        data = qmod.smooth_map(getattr(m, "data", m), window)
        if hasattr(m, "deepcopy"):
            sm = m.deepcopy()
            sm.data = data
            out[el] = sm
        else:
            out[el] = data
    return out


# Dicken-Normierung: (Anzeige-Text, Modus-Key fuer quantification)
THICK_NORM_ITEMS = [("aus", "off"),
                    ("I / t  (Volumendichte)", "ratio"),
                    ("Abweichung vom Dicken-Trend (%)", "trend")]


def build_thickness_norm_row(on_change: Callable):
    """Steuerzeile „Dicken-Normierung" (geteilt von Quant-Reiter + Panel).

    Rueckgabe ``(layout, combo, spin)``; ``combo.currentData()`` = Modus-Key.
    """
    row = QHBoxLayout()
    row.addWidget(QLabel("Dicken-Normierung:"))
    combo = QComboBox()
    for text, key in THICK_NORM_ITEMS:
        combo.addItem(text, key)
    combo.setToolTip(
        "Nur fuer INTENSITAETS-Karten (reine Anzeige, kein Neu-Fit).\n"
        "Mit Low-Loss-Faltung ist die Kanten-Intensitaet ∝ Flaechendichte\n"
        "= Volumendichte × Dicke. Die Dicke steckt also als FAKTOR drin:\n\n"
        "  I / t: teilt pixelweise durch die Dickenkarte (t in nm, sonst t/λ)\n"
        "    -> ∝ Volumendichte des Elements; der Dickenkontrast verschwindet.\n"
        "  Abweichung vom Dicken-Trend: fittet je Element robust I ≈ a·t + b\n"
        "    (Sigma-Clipping, Vakuum-Maske) und zeigt (I/(a·t+b) − 1)·100 %.\n"
        "    Der Achsenabschnitt b faengt eine amorphe/kontaminierte Deck-\n"
        "    schicht ohne das Element ab, die I/t an duennen Stellen (Poren-\n"
        "    rand!) kuenstlich absenkt.\n\n"
        "Wirkt auf Karten, Mittelwerte, RGB, CSV, Figur-Editor, Dicke-\n"
        "Korrelation, Linienprofil und das Uebersichtsbild-Overlay.")
    combo.currentIndexChanged.connect(on_change)
    row.addWidget(combo)
    row.addWidget(QLabel("t-Schwelle:"))
    spin = QSpinBox()
    spin.setRange(0, 90)
    spin.setValue(20)
    spin.setSuffix(" % vom Median")
    spin.setToolTip(
        "Pixel duenner als dieser Anteil der Median-Dicke werden verworfen -\n"
        "dort (Porenrand, Vakuum) explodiert I/t im Rauschen.")
    spin.valueChanged.connect(on_change)
    row.addWidget(spin)
    row.addStretch(1)
    return row, combo, spin


def apply_thickness_norm_display(maps: dict, kind: str, label: str, mode: str,
                                 t_min_pct: int, thickness, mask=None):
    """Dicken-Normierung fuer die Anzeige anwenden.

    ``thickness``: ``(2D-Array, Label)`` aus ``quantification.thickness_
    reference`` oder ``None``. Rueckgabe ``(maps, label, info)``; ``info`` ist
    ``None`` (aus), ``{"error": text}`` (nicht anwendbar) oder das Spec-Dict
    ``{mode, kind, t_label, t_min_frac, params}`` (fuer Overlay/Statuszeile).
    """
    from ..core import quantification as qmod

    if not mode or mode == "off" or not maps:
        return maps, label, None
    if not str(kind).startswith("Intensitaet"):
        return maps, label, {"error": "Dicken-Normierung nur fuer Intensitaets-"
                                      "Karten (at% ist bereits dickenfrei)"}
    if thickness is None:
        return maps, label, {"error": "keine Dickenkarte - zuerst im Reiter "
                                      "'Vorverarbeitung' die Dicke bestimmen"}
    t_arr, t_label = thickness
    first = next(iter(maps.values()))
    shape = np.asarray(getattr(first, "data", first)).shape
    if t_arr.shape != shape:
        return maps, label, {"error": f"Dickenkarte {t_arr.shape} passt nicht "
                                      f"zu den Karten {shape}"}
    frac = max(0, int(t_min_pct)) / 100.0
    norm, params = qmod.thickness_normalize_maps(maps, t_arr, mode, mask=mask,
                                                 t_min_frac=frac)
    if not norm:
        return maps, label, {"error": "Dicken-Trend nicht bestimmbar "
                                      "(zu wenige gueltige Pixel)"}
    info = {"mode": mode, "kind": str(kind), "t_label": t_label,
            "t_min_frac": frac, "params": params}
    return norm, qmod.thickness_norm_label(mode, label, t_label), info


def exclusion_note(keep) -> str:
    """Statuszeilen-Hinweis zum Pixel-Ausschluss."""
    if keep is None:
        return ""
    n = int((~np.asarray(keep, dtype=bool)).sum())
    return f"  ·  {n} Pixel ausgeschlossen" if n else ""


def _tn_meta(info) -> str:
    """Einzeilige Beschreibung fuer CSV-Metadaten."""
    txt = (f"{info['mode']} ({info['t_label']}, Schwelle "
           f"{info['t_min_frac'] * 100:.0f} % vom Median)")
    if info["mode"] == "trend":
        txt += "; " + "; ".join(
            f"{el}: a={p['slope']:.4g}, b={p['intercept']:.4g}, r={p['r']:+.3f}"
            for el, p in info["params"].items())
    return txt


def thickness_norm_note(info) -> str:
    """Kurztext fuer die Statuszeile."""
    if not info:
        return ""
    if "error" in info:
        return f"  ·  Dicken-Normierung: {info['error']}"
    parts = [f"{el} r={p['r']:+.2f}" for el, p in info["params"].items()
             if np.isfinite(p.get("r", np.nan))]
    if info["mode"] == "ratio":
        txt = f"  ·  geteilt durch {info['t_label']}"
        if parts:
            txt += " · Rest-Korrelation mit t: " + ", ".join(parts)
            if any(abs(p.get("r", 0)) >= 0.3 for p in info["params"].values()
                   if np.isfinite(p.get("r", np.nan))):
                txt += (" → I ∝ t gilt nicht (Achsenabschnitt, z. B. Deck-"
                        "schicht) - 'Abweichung vom Dicken-Trend' probieren")
        return txt
    return "  ·  Dicken-Trend (r der Rohkarte mit t): " + ", ".join(parts)


class MapDisplayPanel(QWidget):
    """Karten-Canvas + Darstellungs-/Exportsteuerung (fuer Quant- und ROI-Karten)."""

    def __init__(self, log: Callable[[str], None], *,
                 signal_provider: Optional[Callable] = None,
                 export_meta_provider: Optional[Callable[[], dict]] = None,
                 thickness_provider: Optional[Callable] = None,
                 model_provider: Optional[Callable[[], str]] = None,
                 exclusion_provider: Optional[Callable] = None,
                 extra_maps_provider: Optional[Callable[[], dict]] = None,
                 extra_label: str = "Dickenkarte mitzeigen",
                 compact: bool = False,
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        # compact: ohne Element-Auswahl/at%-Renorm, Glätten, Dicken-Normierung
        # und RGB (z. B. fuer Verhaeltniskarten, die schon fertig gerechnet sind).
        self._compact = bool(compact)
        # exclusion_provider(shape) -> Behalten-Maske (True = behalten) oder None
        self._exclusion_provider = exclusion_provider or (lambda shape: None)
        # Vom Hauptfenster gesetzt: oeffnet den Ausschluss-Editor.
        self.open_exclusion = None
        self.log = log
        self._signal_provider = signal_provider or (lambda: None)
        self._export_meta_provider = export_meta_provider
        # Liefert (2D-Dicke, Label) passend zu den Karten oder None.
        self._thickness_provider = thickness_provider or (lambda: None)
        # Name des Modells, dessen Karten gezeigt werden (fuers Overlay).
        self._model_provider = model_provider or (lambda: None)
        # Zusatzkarten (z. B. Dicke) ``{Name: 2D-Array}`` - mit eigener Skala,
        # ohne Renorm/Dicken-Normierung, per Haken zuschaltbar.
        self._extra_provider = extra_maps_provider
        self._extra_label = extra_label
        self._extra_names: list = []
        # Karten mit eigener Farbskala/-balken {Name: Beschriftung} (set_maps).
        self._own_scale: dict = {}
        self._maps: dict = {}
        self._kind = "at%"
        self._tn_info = None
        self.elem_checks: dict = {}
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.canvas = MultiMapCanvas()
        v.addWidget(self.canvas, 1)

        # Reihe 1: Farbskala, gemeinsame Skala, Spalten
        disp = QHBoxLayout()
        disp.addWidget(QLabel("Farbskala:"))
        self.cmap_combo = QComboBox()
        self.cmap_combo.addItems(_CMAPS)
        self.cmap_combo.currentTextChanged.connect(self._replot)
        disp.addWidget(self.cmap_combo)
        self.chk_shared = QCheckBox("Gemeinsame Farbskala (alle Elemente)")
        self.chk_shared.setToolTip("Ein gemeinsames Minimum/Maximum ueber alle "
                                   "Elementkarten -> direkt vergleichbar.")
        self.chk_shared.stateChanged.connect(self._replot)
        disp.addWidget(self.chk_shared)
        disp.addWidget(QLabel("Spalten:"))
        self.spin_cols = QSpinBox()
        self.spin_cols.setRange(0, 8)
        self.spin_cols.setValue(0)
        self.spin_cols.setSpecialValueText("auto")
        self.spin_cols.setToolTip("0 = automatisch. Weniger Spalten -> groessere "
                                  "Karten (scrollbar).")
        self.spin_cols.valueChanged.connect(self._replot)
        disp.addWidget(self.spin_cols)
        self.chk_fixed = QCheckBox("Feste Skala:")
        self.chk_fixed.setToolTip(
            "Farbskala fest von Min bis Max (hat Vorrang vor Perzentil/"
            "Nullpunkt/gemeinsamer Skala). Fuer den direkten Vergleich zweier "
            "Proben dieselben Grenzen eintragen. Wird in den Figuren-Editor "
            "und ins Uebersichtsbild-Overlay uebernommen.")
        self.chk_fixed.stateChanged.connect(self._replot)
        disp.addWidget(self.chk_fixed)
        self.spin_lo = QDoubleSpinBox()
        self.spin_hi = QDoubleSpinBox()
        for sp, val in ((self.spin_lo, 0.0), (self.spin_hi, 1.0)):
            sp.setRange(-1e9, 1e9)
            sp.setDecimals(4)
            sp.setSingleStep(0.05)
            sp.setValue(val)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(self._on_fixed_changed)
            disp.addWidget(sp)
        disp.addStretch(1)
        v.addLayout(disp)

        # Reihe 2: Element-Auswahl + optionale at%-Renormierung
        elemrow = QHBoxLayout()
        elemrow.addWidget(QLabel("Elemente:"))
        self._elem_check_host = QHBoxLayout()
        elemrow.addLayout(self._elem_check_host)
        self.chk_renorm = QCheckBox("at% auf Auswahl normieren")
        self.chk_renorm.setChecked(True)
        self.chk_renorm.setToolTip(
            "Bei at% die sichtbaren Elemente pixelweise neu auf 100 % normieren "
            "(z. B. Mo:S ohne N). Reine Anzeige - identisch zu einer "
            "Neuberechnung nur ueber diese Elemente, KEIN Neu-Fit noetig.")
        self.chk_renorm.stateChanged.connect(self._replot)
        elemrow.addWidget(self.chk_renorm)
        elemrow.addStretch(1)
        v.addLayout(elemrow)
        self._elemrow = elemrow

        # Reihe 3: Kontrast, Maske, Massstab, Nullpunkt
        disp2 = QHBoxLayout()
        self.chk_percentile = QCheckBox("Kontrast 2-98%")
        self.chk_percentile.setToolTip("Farbskala auf das 2.-98. Perzentil "
                                       "clippen (robust gegen Ausreisser).")
        self.chk_percentile.stateChanged.connect(self._replot)
        disp2.addWidget(self.chk_percentile)
        self.chk_mask = QCheckBox("Vakuum maskieren")
        self.chk_mask.setToolTip("Pixel mit geringem Gesamtsignal ausblenden.")
        self.chk_mask.stateChanged.connect(self._replot)
        disp2.addWidget(self.chk_mask)
        disp2.addWidget(QLabel("Schwelle %:"))
        self.spin_mask = QSpinBox()
        self.spin_mask.setRange(0, 95)
        self.spin_mask.setValue(10)
        self.spin_mask.valueChanged.connect(self._replot)
        disp2.addWidget(self.spin_mask)
        self.chk_scalebar = QCheckBox("Massstab")
        self.chk_scalebar.setToolTip("Massstabsbalken aus den Bildkalibrierungs-"
                                     "daten (nm/um).")
        self.chk_scalebar.stateChanged.connect(self._replot)
        disp2.addWidget(self.chk_scalebar)
        self.chk_zero = QCheckBox("Nullpunkt (0) fixieren")
        self.chk_zero.setToolTip("Farbskala bei 0 beginnen; negative Pixel = "
                                 "dunkelster Wert. Aendert nur die Anzeige, "
                                 "nicht die Daten/Mittelwerte.")
        self.chk_zero.stateChanged.connect(self._replot)
        disp2.addWidget(self.chk_zero)
        self.chk_smooth = QCheckBox("Glätten")
        self.chk_smooth.setToolTip(
            "Reine ANZEIGE-Glättung (NaN-sichere Box, volle Aufloesung). "
            "Mittelwerte/CSV bleiben ROH. Hilft bei verrauschten Karten (z. B. "
            "N) und bei der Dicken-Normierung.")
        self.chk_smooth.stateChanged.connect(self._replot)
        disp2.addWidget(self.chk_smooth)
        self.spin_smooth = QSpinBox()
        self.spin_smooth.setRange(2, 15)
        self.spin_smooth.setValue(3)
        self.spin_smooth.setPrefix("n=")
        self.spin_smooth.setToolTip("Fenstergroesse n×n der Box-Glättung.")
        self.spin_smooth.valueChanged.connect(self._replot)
        disp2.addWidget(self.spin_smooth)
        self.chk_extra = QCheckBox(self._extra_label)
        self.chk_extra.setToolTip(
            "Zusätzlich die Dickenkarte desselben Ausschnitts zeigen (eigene "
            "Farbskala; nicht renormiert/normiert). Wird mit „Daten exportieren "
            "(CSV)“ und im Figuren-Editor mitexportiert.")
        self.chk_extra.stateChanged.connect(self._replot)
        self.chk_extra.setVisible(self._extra_provider is not None)
        disp2.addWidget(self.chk_extra)
        disp2.addStretch(1)
        v.addLayout(disp2)

        # Reihe 3b: Dicken-Normierung (nur Intensitaetskarten)
        trow, self.thick_combo, self.spin_tmin = build_thickness_norm_row(
            self._replot)
        v.addLayout(trow)
        self._trow = trow

        # Reihe 4: RGB-Komposit
        rgbrow = QHBoxLayout()
        rgbrow.addWidget(QLabel("RGB:"))
        self.rgb_r = QComboBox()
        self.rgb_g = QComboBox()
        self.rgb_b = QComboBox()
        for lbl, combo in (("R", self.rgb_r), ("G", self.rgb_g), ("B", self.rgb_b)):
            combo.addItem("-")
            rgbrow.addWidget(QLabel(lbl))
            rgbrow.addWidget(combo)
        btn_rgb = QPushButton("RGB anzeigen")
        btn_rgb.clicked.connect(self._show_rgb)
        rgbrow.addWidget(btn_rgb)
        btn_single = QPushButton("Einzelkarten")
        btn_single.clicked.connect(self._replot)
        rgbrow.addWidget(btn_single)
        rgbrow.addStretch(1)
        v.addLayout(rgbrow)
        self._rgbrow = rgbrow

        # Reihe 5: Export
        row = QHBoxLayout()
        btn_edit = QPushButton("Bearbeiten & Export ...")
        btn_edit.setToolTip("Öffnet die Abbildung im Editor: Größe, Schrift, "
                            "Titel/Achsen, Farbskala, Colorbar-Breite, Limits, "
                            "Spalten, Seitenrahmen - mit Live-Vorschau. Export "
                            "gesamt oder Subfiguren einzeln (+ Colorbar).")
        btn_edit.clicked.connect(self._open_editor)
        row.addWidget(btn_edit)
        btn_csv = QPushButton("Daten exportieren (CSV) ...")
        btn_csv.setToolTip("Schreibt je angezeigter Karte eine CSV mit den Spalten "
                           "x, y, Wert (x/y in nm, falls kalibriert, sonst Pixel; "
                           "Zeile 0 oben) plus eine summary.csv mit Statistik "
                           "je Element.")
        btn_csv.clicked.connect(self._export_csv)
        row.addWidget(btn_csv)
        btn_excl = QPushButton("Pixel ausschließen …")
        btn_excl.setToolTip(EXCLUSION_TOOLTIP)
        btn_excl.clicked.connect(self._open_exclusion)
        row.addWidget(btn_excl)
        row.addStretch(1)
        v.addLayout(row)

        self.lbl = QLabel("-")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        if self._compact:
            for lay in (self._elemrow, self._trow, self._rgbrow):
                _set_layout_visible(lay, False)
            self.chk_smooth.setChecked(False)
            self.chk_smooth.hide()
            self.spin_smooth.hide()

    # ------------------------------------------------------------------
    # Oeffentliche API
    # ------------------------------------------------------------------
    def set_maps(self, maps: dict, kind: str, own_scale: dict = None) -> None:
        """Neue Karten uebernehmen (Auswahl + RGB angleichen, neu zeichnen).
        ``own_scale`` = ``{Name: Farbbalken-Beschriftung}`` fuer Karten mit
        eigener Skala (verschiedene Groessen in einem Panel)."""
        self._maps = dict(maps or {})
        self._kind = kind
        self._own_scale = dict(own_scale or {})
        self._refresh_elem_checks()
        self._refresh_rgb_combos()
        self._replot()

    def clear(self) -> None:
        self._maps = {}
        self._own_scale = {}
        self._refresh_elem_checks()
        self._refresh_rgb_combos()
        self.canvas.clear()
        self.lbl.setText("-")

    # ------------------------------------------------------------------
    # Intern
    # ------------------------------------------------------------------
    def _refresh_elem_checks(self) -> None:
        for cb in list(self.elem_checks.values()):
            self._elem_check_host.removeWidget(cb)
            cb.setParent(None)
            cb.deleteLater()
        self.elem_checks = {}
        for el in self._maps.keys():
            cb = QCheckBox(el)
            cb.setChecked(True)              # zuerst setzen, DANN verbinden
            cb.stateChanged.connect(self._replot)
            self._elem_check_host.addWidget(cb)
            if self._compact:
                cb.hide()
            self.elem_checks[el] = cb

    def _refresh_rgb_combos(self) -> None:
        elements = list(self._maps.keys())
        for i, combo in enumerate((self.rgb_r, self.rgb_g, self.rgb_b)):
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(["-"] + elements)
            if current in elements:
                combo.setCurrentText(current)
            elif i < len(elements):
                combo.setCurrentText(elements[i])
            combo.blockSignals(False)

    def _display_maps(self):
        """(Karten-Dict, Label) fuer die Anzeige - Auswahl + optionale Renormierung."""
        all_maps = self._maps
        selected = [el for el, cb in self.elem_checks.items() if cb.isChecked()]
        if not selected:
            selected = list(all_maps.keys())
        maps = {el: all_maps[el] for el in selected if el in all_maps}
        label = self._kind
        if (self._kind == "at%" and self.chk_renorm.isChecked()
                and 0 < len(maps) < len(all_maps)):
            total = None
            for m in maps.values():
                total = m if total is None else total + m
            renorm = {}
            with np.errstate(divide="ignore", invalid="ignore"):
                for el, m in maps.items():
                    r = (m / total) * 100.0
                    r.metadata.General.title = f"{el} (at%)"
                    renorm[el] = r
            maps = renorm
            label = "at% (norm.: " + ", ".join(maps.keys()) + ")"
        maps, label, self._tn_info = self._thickness_norm(maps, label)
        maps = self._with_extras(maps)
        return maps, label

    def _with_extras(self, maps: dict) -> dict:
        """Zusatzkarten anhaengen (Haken an, gleiche Form wie die Karten).
        Sie uebernehmen die Achsen-Kalibrierung der ersten Karte."""
        self._extra_names = []
        if (self._extra_provider is None or not self.chk_extra.isChecked()
                or not maps):
            return maps
        try:
            extra = self._extra_provider() or {}
        except Exception:  # noqa: BLE001
            extra = {}
        first = next(iter(maps.values()))
        shape = np.asarray(getattr(first, "data", first)).shape
        out = dict(maps)
        for name, arr in extra.items():
            arr = np.asarray(getattr(arr, "data", arr), dtype=float)
            if arr.shape != shape or name in out:
                continue
            if hasattr(first, "deepcopy"):
                sig = first.deepcopy()
                sig.data = arr.copy()
                sig.metadata.General.title = name
            else:
                sig = arr.copy()
            out[name] = sig
            self._extra_names.append(name)
        return out

    def _own_labels(self) -> dict:
        """Karten mit eigener Skala: per set_maps + mitgezeigte Zusatzkarten."""
        out = dict(self._own_scale)
        out.update({n: n for n in self._extra_names})
        return out

    def _thickness_norm(self, maps: dict, label: str):
        """Optionale Dicken-Normierung (nur Intensitaetskarten)."""
        try:
            thick = self._thickness_provider()
        except Exception:  # noqa: BLE001
            thick = None
        return apply_thickness_norm_display(
            maps, self._kind, label, self.thick_combo.currentData(),
            self.spin_tmin.value(), thick, mask=self._compute_mask())

    def _tn_active(self) -> bool:
        return bool(self._tn_info) and "error" not in self._tn_info

    def _spec_extra(self):
        if not self._tn_active():
            return None
        info = dict(self._tn_info)
        info["model"] = self._model_provider()
        return {"thickness_norm": info}

    def _replot(self, *_) -> None:
        if not self._maps:
            self.canvas.clear()
            self.lbl.setText("-")
            return
        maps, label = self._display_maps()
        if not maps:
            return
        w = self._smoothing_window()
        plot_label = f"{label} · geglättet {w}×{w}" if w else label
        self.canvas.plot_maps(
            smooth_display(maps, w),
            cmap=self.cmap_combo.currentText(),
            colorbar_label=plot_label,
            ncols=(self.spin_cols.value() or None),
            shared_scale=self.chk_shared.isChecked(),
            clip_percentile=self._clip(),
            mask=self._compute_mask(),
            scalebar=self._scalebar_info(),
            zero_floor=self.chk_zero.isChecked(),
            spec_extra=self._spec_extra(),
            fixed_limits=self.fixed_limits(),
            own_scale=self._own_labels())
        if self._tn_active():
            base = label
        else:
            base = "at% (Auswahl)" if label.startswith("at% (norm") else self._kind
        # Mittelwerte aus den ROHEN (ungeglaetteten) Anzeige-Karten.
        mask = self._compute_mask()

        def _mean(m):
            d = np.asarray(m.data, dtype=float)
            if mask is not None and getattr(mask, "shape", None) == d.shape:
                d = d[mask]
            return np.nanmean(d) if d.size else float("nan")

        fmt = "{:.3g}" if self._tn_active() else "{:.2f}"
        txt = "   ".join(f"{el}: " + ("{:.3g}" if el in self._extra_names else fmt)
                         .format(_mean(m)) for el, m in maps.items())
        suffix = " · maskiert" if mask is not None else ""
        head = (f"Mittelwerte ({base}{suffix})" if base
                else f"Mittelwerte{' (maskiert)' if mask is not None else ''}")
        self.lbl.setText(f"{head}:  {txt}"
                         + exclusion_note(self._exclusion_keep())
                         + thickness_norm_note(self._tn_info))

    def _show_rgb(self) -> None:
        if not self._maps:
            QMessageBox.information(self, "Hinweis", "Keine Karten vorhanden.")
            return
        src, _, _ = self._thickness_norm(dict(self._maps), self._kind)
        src = smooth_display(src, self._smoothing_window())
        channels = {}
        for key, combo in (("R", self.rgb_r), ("G", self.rgb_g), ("B", self.rgb_b)):
            el = combo.currentText()
            if el and el != "-" and el in src:
                m = src[el]
                channels[key] = (el, np.asarray(getattr(m, "data", m)))
        if not channels:
            QMessageBox.information(self, "Hinweis",
                                    "Bitte mindestens einem Kanal (R/G/B) ein "
                                    "Element zuweisen.")
            return
        self.canvas.plot_rgb(
            channels, clip_percentile=self._clip(),
            mask=self._compute_mask(), scalebar=self._scalebar_info(),
            zero_floor=self.chk_zero.isChecked())
        self.log("RGB-Komposit angezeigt.")

    def _open_editor(self) -> None:
        from .figure_editor import open_figure_editor
        open_figure_editor(self.canvas, self)

    def _export_csv(self) -> None:
        if not self._maps:
            QMessageBox.information(self, "Hinweis", "Keine Karten vorhanden.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Zielordner fuer CSV-Export", settings.last_dir("export"))
        if not folder:
            return
        settings.remember_path(folder, "export")
        maps, label = self._display_maps()
        mask = self._compute_mask()
        meta = {"anzeige": label, "elemente": ", ".join(maps.keys())}
        if self._tn_active():
            meta["dicken_normierung"] = _tn_meta(self._tn_info)
        if self._export_meta_provider:
            try:
                meta.update(self._export_meta_provider() or {})
            except Exception:  # noqa: BLE001
                pass
        from ..core import export as ex
        try:
            written = ex.write_results_csv(
                folder, maps, kind=(label if self._tn_active() else self._kind),
                mask=mask, meta=meta,
                value_labels=self._own_labels())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Hinweis",
                                f"CSV-Export fehlgeschlagen: {exc}")
            return
        self.log(f"CSV-Export: {len(written)} Dateien in {folder}")
        QMessageBox.information(self, "Export",
                                f"{len(written)} Dateien geschrieben:\n{folder}")

    # -- Darstellungs-Helfer -----------------------------------------
    def fixed_limits(self):
        """``(vmin, vmax)`` der festen Skala oder None."""
        if not self.chk_fixed.isChecked():
            return None
        lo, hi = float(self.spin_lo.value()), float(self.spin_hi.value())
        return (lo, hi) if hi > lo else None

    def set_fixed_limits(self, lo: float, hi: float, enabled: bool = True) -> None:
        for sp, val in ((self.spin_lo, lo), (self.spin_hi, hi)):
            sp.blockSignals(True)
            sp.setValue(float(val))
            sp.blockSignals(False)
        if self.chk_fixed.isChecked() != bool(enabled):
            self.chk_fixed.setChecked(bool(enabled))   # zeichnet neu
        else:
            self._replot()

    def _on_fixed_changed(self, *_):
        if self.chk_fixed.isChecked():
            self._replot()

    def _clip(self):
        return (2, 98) if self.chk_percentile.isChecked() else None

    def _smoothing_window(self):
        if self.chk_smooth.isChecked() and self.spin_smooth.value() > 1:
            return self.spin_smooth.value()
        return None

    def _open_exclusion(self) -> None:
        if self.open_exclusion is not None:
            self.open_exclusion()

    def _map_shape(self):
        if not self._maps:
            return None
        first = next(iter(self._maps.values()))
        shape = np.asarray(getattr(first, "data", first)).shape
        return shape if len(shape) == 2 else None

    def _exclusion_keep(self):
        """Behalten-Maske aus dem Pixel-Ausschluss (oder None)."""
        shape = self._map_shape()
        if shape is None:
            return None
        try:
            return self._exclusion_provider(shape)
        except Exception:  # noqa: BLE001
            return None

    def _compute_mask(self):
        """Behalten-Maske = Vakuum-Maske (falls an) ∩ Pixel-Ausschluss."""
        from ..core import exclusion as exc
        return exc.intersect(self._vacuum_mask(), self._exclusion_keep())

    def _vacuum_mask(self):
        """Bool-Maske (True=behalten) aus dem integrierten HL-Gesamtsignal."""
        if not self.chk_mask.isChecked():
            return None
        sig = self._signal_provider()
        if sig is None:
            return None
        total = np.asarray(
            sig.sum(sig.axes_manager.signal_axes).data, dtype=float)
        finite = total[np.isfinite(total)]
        if finite.size == 0:
            return None
        thr = np.percentile(finite, self.spin_mask.value())
        return total >= thr

    def _scalebar_info(self):
        if not self.chk_scalebar.isChecked():
            return None
        sig = self._signal_provider()
        if sig is None:
            return None
        nav = sig.axes_manager.navigation_axes
        if not nav:
            return None
        return {"scale": float(nav[0].scale), "units": nav[0].units or "px"}
