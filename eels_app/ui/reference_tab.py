"""Reiter „Uebersichtsbilder".

Laedt Uebersichts-/Referenzbilder (z. B. ADF-SI-Survey), die den **Ort** einer
EELS-Messung dokumentieren - nicht zur Auswertung. Anzeige in Graustufen mit
Massstab, Bearbeitung/Export ueber den Figuren-Editor, Speicherung mit der
Session. Ueber laengere Auswertungen hinweg bleibt so nachvollziehbar, wo
gemessen wurde.
"""

from __future__ import annotations

import os
from typing import Callable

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
    QVBoxLayout,
    QWidget,
)

from ..core import annotations as ann
from ..core import preprocessing as pp
from ..core import quantification as qmod
from ..core.session import EELSSession
from . import settings
from .mpl_canvas import MultiMapCanvas

_CMAPS = ["gray", "viridis", "inferno", "magma", "cividis", "hot", "afmhot"]

# Erster Eintrag der Karten-Auswahl = ausdruecklich KEIN Overlay.
_NO_OVERLAY = "(kein Overlay)"


class ReferenceTab(QWidget):
    def __init__(
        self,
        session: EELSSession,
        run_async: Callable,
        log: Callable[[str], None],
        parent: QWidget = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.run_async = run_async
        self.log = log
        self.is_busy = lambda: False
        # Vom Hauptfenster gesetzt: liefern die aktuelle Karten-Spec (current_spec)
        # des Quant- bzw. ROI-Karten-Canvas -> dieselbe Farbskala fuers Overlay.
        self._quant_spec = lambda: None
        self._roi_spec = lambda: None

        root = QVBoxLayout(self)
        row = QHBoxLayout()
        btn_load = QPushButton("Bild(er) laden …")
        btn_load.clicked.connect(self._load)
        row.addWidget(btn_load)
        row.addWidget(QLabel("Bild:"))
        self.combo = QComboBox()
        self.combo.currentTextChanged.connect(self._show)
        row.addWidget(self.combo, 1)
        btn_del = QPushButton("Entfernen")
        btn_del.clicked.connect(self._remove)
        row.addWidget(btn_del)
        row.addWidget(QLabel("Farbskala:"))
        self.cmap = QComboBox()
        self.cmap.addItems(_CMAPS)
        self.cmap.currentTextChanged.connect(self._show)
        row.addWidget(self.cmap)
        self.chk_scale = QCheckBox("Massstab")
        self.chk_scale.setChecked(True)
        self.chk_scale.setToolTip("Massstabsbalken aus der Bildkalibrierung (nm/um).")
        self.chk_scale.stateChanged.connect(self._show)
        row.addWidget(self.chk_scale)
        self.chk_si = QCheckBox("EELS-Bereich")
        self.chk_si.setChecked(True)
        self.chk_si.setToolTip("Blendet den EELS-SI-Messbereich ein (gruene Box "
                               "'Spectrum Image' aus den DigitalMicrograph-Tags).")
        self.chk_si.stateChanged.connect(self._show)
        row.addWidget(self.chk_si)
        btn_edit = QPushButton("Bearbeiten & Export …")
        btn_edit.setToolTip("Oeffnet den Figuren-Editor (Groesse, Schrift, Titel, "
                            "Farbskala, Massstab, Limits) fuer das gezeigte Bild.")
        btn_edit.clicked.connect(self._edit)
        row.addWidget(btn_edit)
        root.addLayout(row)

        # Zweite Reihe: Kompositionskarte in die SI-Box einblenden
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Karte einblenden:"))
        self.ov_source = QComboBox()
        self.ov_source.addItems(["Quant-Karte", "ROI-Karte"])
        self.ov_source.setToolTip(
            "Quelle der eingeblendeten Karte:\n"
            "  Quant-Karte - die volle Quantifizierungs-Karte, in die "
            "'Spectrum Image'-SI-Box gelegt.\n"
            "  ROI-Karte  - eine im Reiter 'ROI' gefittete Pixelkarte (ROI · "
            "Modell), an ihrer ECHTEN Position innerhalb der SI-Box "
            "(z. B. um eine Pore).")
        self.ov_source.currentTextChanged.connect(self._on_source_changed)
        row2.addWidget(self.ov_source)
        row2.addWidget(QLabel("Modell:"))
        self.ov_model_combo = QComboBox()
        self.ov_model_combo.setToolTip(
            "Quant-Karte: welches Modell liefert die Karten (z. B. 'Mo+S').\n"
            "ROI-Karte: welche Pixelkarte (ROI · Modell).")
        self.ov_model_combo.currentTextChanged.connect(self._show)
        row2.addWidget(self.ov_model_combo)
        self.map_combo = QComboBox()
        self.map_combo.setToolTip("Element-Karte, die in die SI-Box gelegt wird - "
                                  "zeigt, welche Zusammensetzung wo gemessen wurde.\n"
                                  f"'{_NO_OVERLAY}' blendet das Overlay wieder aus.")
        self.map_combo.currentTextChanged.connect(self._show)
        row2.addWidget(self.map_combo)
        self.chk_match = QCheckBox("Farbbalken aus Karten-Reiter")
        self.chk_match.setChecked(True)
        self.chk_match.setToolTip(
            "Nutzt fuer die eingeblendete Karte dieselbe Farbskala (cmap, "
            "Kontrast, Nullpunkt, gemeinsame Skala) wie der Karten-Reiter der "
            "Quantifizierung bzw. der ROI-Karten - inkl. passendem Farbbalken.\n"
            "So sind Overlay und Einzelkarte direkt vergleichbar. Aus: eigene "
            "Farbskala (unten) mit Kontrast 2-98%.")
        self.chk_match.stateChanged.connect(self._on_match_toggled)
        row2.addWidget(self.chk_match)
        row2.addWidget(QLabel("Farbskala:"))
        self.ov_cmap = QComboBox()
        self.ov_cmap.addItems(["viridis", "plasma", "inferno", "magma", "cividis",
                               "turbo", "jet"])
        self.ov_cmap.currentTextChanged.connect(self._show)
        self.ov_cmap.setEnabled(False)  # nur relevant, wenn Match aus
        row2.addWidget(self.ov_cmap)
        row2.addWidget(QLabel("Deckkraft:"))
        self.spin_alpha = QDoubleSpinBox()
        self.spin_alpha.setRange(0.1, 1.0)
        self.spin_alpha.setSingleStep(0.05)
        self.spin_alpha.setValue(0.7)
        self.spin_alpha.valueChanged.connect(self._show)
        row2.addWidget(self.spin_alpha)
        row2.addStretch(1)
        root.addLayout(row2)

        self.canvas = MultiMapCanvas()
        root.addWidget(self.canvas, 1)

        hint = QLabel(
            "Uebersichts-/Referenzbilder (z. B. ADF-SI-Survey) dokumentieren den "
            "Ort der EELS-Messung. Sie werden mit der Session gespeichert; "
            "'Bearbeiten & Export' oeffnet den Figuren-Editor.")
        hint.setWordWrap(True)
        root.addWidget(hint)

    # ------------------------------------------------------------------
    def _load(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Uebersichtsbild(er) laden", settings.last_dir("image"),
            "Bilder (*.dm3 *.dm4 *.emd *.tif *.tiff *.png *.jpg *.hspy);;"
            "Alle Dateien (*)")
        if not paths:
            return
        settings.remember_path(paths[0], "image")

        def fn():
            return [(os.path.splitext(os.path.basename(p))[0], pp.load_image(p))
                    for p in paths]

        def on_done(items):
            last = None
            for name, sig in items:
                key, i = name, 2
                while key in self.session.reference_images:
                    key, i = f"{name} ({i})", i + 1
                self.session.reference_images[key] = sig
                last = key
            self._refresh_combo(select=last)
            self.log(f"{len(items)} Uebersichtsbild(er) geladen.")

        self.run_async(fn, on_done, "Lade Uebersichtsbild(er) ...")

    def _remove(self) -> None:
        name = self.combo.currentText()
        if not name or name not in self.session.reference_images:
            return
        if QMessageBox.question(
                self, "Entfernen", f"Bild '{name}' aus der Session entfernen?"
        ) != QMessageBox.Yes:
            return
        self.session.reference_images.pop(name, None)
        self._refresh_combo()
        self.log(f"Uebersichtsbild entfernt: {name}")

    def _refresh_combo(self, select: str = None) -> None:
        names = list(self.session.reference_images.keys())
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItems(names)
        if select and select in names:
            self.combo.setCurrentText(select)
        self.combo.blockSignals(False)
        self._show()

    def _scalebar(self, sig):
        if not self.chk_scale.isChecked():
            return None
        axes = sig.axes_manager.signal_axes
        if not axes:
            return None
        ax = axes[0]
        return {"scale": float(ax.scale), "units": ax.units or "px"}

    def _on_source_changed(self, *_) -> None:
        self._refresh_model_combo()
        self._sync_map_combo()
        self._show()

    def _source_maps(self) -> dict:
        """Karten-Dict der aktuellen Overlay-Quelle (Quant-Karte oder ROI-Karte)."""
        model_name = self.ov_model_combo.currentText() if hasattr(self, "ov_model_combo") else None
        if self.ov_source.currentText() == "ROI-Karte":
            roi, _loc, model = self._roi_map()
            if roi is None or roi.model is None:
                return {}
            # Normierung (nur at%-Elemente, Kalibrierung) aus dem Modell der
            # Hauptsession, mit dem die Pixelkarte gefittet wurde.
            p = {}
            if model in self.session.model_names():
                p = self.session.get_model_instance(model).quant_params or {}
            exclude = p.get("fit_only_elements") or None
            cal = p.get("calibration") or {}
            k = cal.get("k_factors") if cal.get("enabled") else None
            return dict(qmod.compute_maps(roi, as_atomic_percent=True,
                                          exclude=exclude, k_factors=k) or {})
        # Quant-Karte: gewaehltes Modell aus self.session._models
        if model_name and model_name in self.session.model_names():
            mi = self.session.get_model_instance(model_name)
            return dict(mi.maps or {})
        return dict(self.session.maps or {})

    def _sync_map_combo(self) -> None:
        """Karten-Auswahl an die Karten der aktuellen Quelle angleichen.

        Erster Eintrag ist immer ``_NO_OVERLAY`` -> so laesst sich ein
        eingeblendetes Overlay jederzeit wieder abschalten.
        """
        names = [_NO_OVERLAY] + list(self._source_maps().keys())
        cur = self.map_combo.currentText()
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        self.map_combo.addItems(names)
        self.map_combo.setCurrentText(cur if cur in names else _NO_OVERLAY)
        self.map_combo.blockSignals(False)

    def _on_match_toggled(self, *_) -> None:
        self.ov_cmap.setEnabled(not self.chk_match.isChecked())
        self._show()

    def _source_spec(self):
        return (self._roi_spec() if self.ov_source.currentText() == "ROI-Karte"
                else self._quant_spec())

    def _roi_map(self):
        """``(kartensession, loc, modell)`` der gewaehlten ROI-Pixelkarte."""
        from ..core import rois as roimod
        key = self.ov_model_combo.currentData()
        if not key:
            return None, None, None
        sess, loc = roimod.get_map(self.session, *key)
        return sess, loc, (key[1] if sess is not None else None)

    def _used_model(self):
        """Name des Modells, aus dem ``_source_maps`` tatsaechlich liest."""
        name = self.ov_model_combo.currentText()
        if self.ov_source.currentText() == "ROI-Karte":
            return self._roi_map()[2]
        sess = self.session
        try:
            if name and name in sess.model_names():
                return name
            return sess.active_model_name()
        except Exception:  # noqa: BLE001
            return None

    def _thickness_normed(self, maps: dict):
        """Dicken-Normierung des Karten-Reiters aufs Overlay uebertragen.

        Nur bei „Farbbalken aus Karten-Reiter", wenn die Spec eine Normierung
        traegt UND das Overlay dasselbe Modell zeigt. Wendet exakt dieselben
        Parameter (Schwelle, Trend a/b) an. Rueckgabe ``(maps, status)`` mit
        status None (keine Normierung aktiv) / True (angewandt) / False (aktiv,
        aber hier nicht anwendbar -> Farbbalken-Label nicht uebernehmen).
        """
        if not self.chk_match.isChecked():
            return maps, None
        spec = self._source_spec() or {}
        tn = spec.get("thickness_norm") if spec.get("kind") == "maps" else None
        if not tn:
            return maps, None
        if tn.get("model") != self._used_model():
            return maps, False
        loc = None
        if self.ov_source.currentText() == "ROI-Karte":
            loc = self._roi_map()[1]
            if not loc or len(loc) != 4:
                return maps, False
        thick = qmod.thickness_reference(self.session, loc=loc)
        if thick is None:
            return maps, False
        t_arr = thick[0]
        out = {}
        for el, m in maps.items():
            p = tn.get("params", {}).get(el)
            if p is None or np.asarray(m.data).shape != t_arr.shape:
                continue
            sig = m.deepcopy()
            sig.data = qmod.apply_thickness_norm(m, t_arr, p)
            out[el] = sig
        return (out, True) if out else (maps, False)

    def _overlay_style(self, element: str, maps: dict, tn_status=None) -> dict:
        """Farbskala fuers Overlay: aus dem Karten-Reiter (Match) oder eigen.

        Bei aktivem „Farbbalken aus Karten-Reiter" werden dieselben Regeln
        (cmap, Perzentil-Kontrast, Nullpunkt, gemeinsame Skala) wie im Quant-/
        ROI-Karten-Reiter auf die eingeblendeten Daten angewandt und die
        vmin/vmax genauso berechnet -> identischer Farbbalken. Sonst eigene
        cmap mit festem 2-98-Perzentil.
        """
        if not self.chk_match.isChecked():
            return {"cmap": self.ov_cmap.currentText(),
                    "clip_percentile": (2, 98), "colorbar_label": element}
        spec = (self._roi_spec() if self.ov_source.currentText() == "ROI-Karte"
                else self._quant_spec())
        if not spec or spec.get("kind") != "maps":
            return {"cmap": self.ov_cmap.currentText(),
                    "clip_percentile": (2, 98), "colorbar_label": element}
        from .mpl_canvas import _scale_limits
        cmap = spec.get("cmap", "viridis")
        clip = spec.get("clip_percentile")
        zero = spec.get("zero_floor")
        if spec.get("fixed_limits"):
            vmin, vmax = spec["fixed_limits"]
        elif spec.get("shared_scale"):
            # „der eine uebrige" gemeinsame Farbbalken: vmin/vmax ueber ALLE
            # eingeblendbaren Karten der aktuellen Quelle.
            allv = np.concatenate([np.asarray(m.data, dtype=float).ravel()
                                   for m in maps.values()])
            vmin, vmax = _scale_limits(allv, clip)
        else:
            vmin, vmax = _scale_limits(
                np.asarray(maps[element].data, dtype=float), clip)
        if zero and vmin is not None and not spec.get("fixed_limits"):
            vmin = 0.0
        # Das Overlay zeigt ungeglaettete Daten -> Glättungs-Zusatz weglassen.
        label = (spec.get("colorbar_label") or element).split(" · geglättet")[0]
        if tn_status is False:
            # Karten-Reiter zeigt normierte Werte, das Overlay aber nicht ->
            # dessen Beschriftung waere falsch.
            label = element
        return {"cmap": cmap, "vmin": vmin, "vmax": vmax,
                "colorbar_label": label}

    def _overlay_for(self, sig):
        """Overlay-Dict (Karte in die SI-Box), falls Karte gewaehlt + Box vorhanden."""
        name = self.map_combo.currentText()
        maps = self._source_maps()
        if not name or name == _NO_OVERLAY or name not in maps:
            return None
        r = ann.si_region(sig)
        if r is None:
            return None
        maps, tn_status = self._thickness_normed(maps)
        if name not in maps:
            return None
        # Ausgeschlossene Pixel (z. B. Pt-Schicht) im Overlay transparent und
        # nicht in den Farbskalen-Grenzen (wie im Karten-Reiter).
        from ..core import exclusion as excl
        shape = np.asarray(maps[name].data).shape
        if self.ov_source.currentText() == "ROI-Karte":
            from ..core import rois as roimod
            key = self.ov_model_combo.currentData()
            loc = self._roi_map()[1]
            keep = (roimod.map_keep_mask(self.session, key[0], shape, loc)
                    if key and loc else None)
        else:
            keep = excl.keep_mask(self.session, shape)
        if keep is not None:
            masked = {}
            for el, m in maps.items():
                arr = np.asarray(m.data, dtype=float)
                if arr.shape != keep.shape:
                    masked[el] = m
                    continue
                cp = m.deepcopy()
                cp.data = np.where(keep, arr, np.nan)
                masked[el] = cp
            maps = masked
        data = np.asarray(maps[name].data, dtype=float)
        if self.ov_source.currentText() == "ROI-Karte":
            # ROI liegt an einer Sub-Position innerhalb der SI-Box.
            loc = self._roi_map()[1]
            if loc is None or not self.session.has_hl:
                return None
            full_nav = self.session.signal_hl.axes_manager.navigation_shape
            extent = ann.roi_survey_extent(loc, full_nav, r)
        else:
            extent = (r["left"], r["right"], r["bottom"], r["top"])
        overlay = {"data": data,
                   "extent": extent,
                   "alpha": float(self.spin_alpha.value()),
                   "colorbar": True}
        overlay.update(self._overlay_style(name, maps, tn_status))
        return overlay

    def _show(self, *_) -> None:
        self._sync_map_combo()
        name = self.combo.currentText()
        if not name or name not in self.session.reference_images:
            self.canvas.clear()
            return
        sig = self.session.reference_images[name]
        boxes = ann.overlay_boxes_for(sig) if self.chk_si.isChecked() else None
        # origin='upper' -> Orientierung wie in DigitalMicrograph (Zeile 0 oben),
        # damit die SI-Box (Pixelkoordinaten) sitzt und das Bild vergleichbar ist.
        self.canvas.plot_maps(
            {name: sig}, cmap=self.cmap.currentText(), colorbar_label="",
            ncols=1, scalebar=self._scalebar(sig), origin="upper",
            overlay_boxes=boxes, overlay_image=self._overlay_for(sig))

    def _edit(self) -> None:
        if not self.session.reference_images:
            QMessageBox.information(self, "Hinweis", "Bitte zuerst ein Bild laden.")
            return
        from .figure_editor import open_figure_editor
        open_figure_editor(self.canvas, self)

    # ------------------------------------------------------------------
    def _refresh_model_combo(self) -> None:
        """Overlay-Auswahl fuellen: Modelle (Quant-Karte) bzw. ROI · Modell."""
        if not hasattr(self, "ov_model_combo"):
            return
        cur = self.ov_model_combo.currentText()
        self.ov_model_combo.blockSignals(True)
        self.ov_model_combo.clear()
        if self.ov_source.currentText() == "ROI-Karte":
            from ..core import rois as roimod
            for e in roimod.map_entries(self.session):
                self.ov_model_combo.addItem(f"{e['roi']} · {e['model']}",
                                            (e["roi"], e["model"]))
        else:
            for n in self.session.model_names():
                self.ov_model_combo.addItem(n, None)
        idx = self.ov_model_combo.findText(cur)
        if idx >= 0:
            self.ov_model_combo.setCurrentIndex(idx)
        self.ov_model_combo.blockSignals(False)

    def reset(self) -> None:
        for cb in (self.combo, self.map_combo):
            cb.blockSignals(True)
            cb.clear()
            cb.blockSignals(False)
        if hasattr(self, "ov_model_combo"):
            self.ov_model_combo.blockSignals(True)
            self.ov_model_combo.clear()
            self.ov_model_combo.blockSignals(False)
        self.canvas.clear()

    def refresh_after_load(self) -> None:
        names = list(self.session.reference_images.keys())
        self._refresh_combo(select=names[0] if names else None)
        self._refresh_model_combo()
