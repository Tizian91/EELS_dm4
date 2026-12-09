"""Reiter „Pixel-Inspektor".

Links eine anklickbare 2D-Navigator-Karte, rechts die Kurven (High-Loss,
Low-Loss, Modell) am gewaehlten Pixel - analog zum interaktiven Navigator von
HyperSpy, aber eingebettet.
"""

from __future__ import annotations

from typing import Callable, Dict

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import inspect as insp
from ..core import rois as roimod
from ..core.session import EELSSession
from .mpl_canvas import ImageCanvas, SpectrumCanvas


class InspectTab(QWidget):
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
        self._navs: Dict[str, object] = {}
        self._cur_col = 0
        self._cur_row = 0
        # Wird vom Hauptfenster gesetzt; True solange ein Worker laeuft.
        self.is_busy = lambda: False
        # Vom Hauptfenster gesetzt: Callback (element, fit_only) fuer den
        # Kanten-Inspektor (Uebernahme in die Quantifizierungs-Elemente).
        self.add_element_cb = None
        # Vom Hauptfenster gesetzt: liefert die aktuell im Quant-Reiter
        # eingetragenen Elemente (session.elements ist erst nach 'Modell
        # erstellen' gefuellt). Fallback: session.elements.
        self.get_elements = None

        root = QVBoxLayout(self)
        root.addLayout(self._build_controls())
        root.addLayout(self._build_edge_controls())
        root.addLayout(self._build_roi_controls())

        panels = QHBoxLayout()
        self.canvas_nav = ImageCanvas()
        self.canvas_nav.set_click_callback(self._on_pixel)
        self.canvas_curves = SpectrumCanvas()
        panels.addWidget(self.canvas_nav, 1)
        panels.addWidget(self.canvas_curves, 1)
        root.addLayout(panels, 1)

        # Kanten-Inspektor per Ziehen im Spektrum (anfangs aus).
        self.canvas_curves.enable_span(self._on_curve_span)
        self.canvas_curves.set_span_active(False)

    # ------------------------------------------------------------------
    def _build_controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("Navigator:"))
        self.nav_combo = QComboBox()
        self.nav_combo.currentTextChanged.connect(self._show_navigator)
        row.addWidget(self.nav_combo, 1)

        row.addWidget(QLabel("Modell:"))
        self.model_combo = QComboBox()
        self.model_combo.setToolTip(
            "Welches Modell fuer Modellkurve, Karten-Navigatoren, Kanten-Marker "
            "UND fuer ROI-Fit / Netto-Kante (ELNES) herangezogen wird (dessen "
            "Elemente, Bereiche, GOS, MLLS-Referenz). Ist es das aktive Modell, "
            "gelten die aktuellen Felder im Quantifizierungs-Reiter. Aendert NICHT "
            "das aktive Modell im Quantifizierungs-Reiter.")
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        row.addWidget(self.model_combo)

        btn_refresh = QPushButton("Aktualisieren")
        btn_refresh.clicked.connect(self.refresh_navigators)
        row.addWidget(btn_refresh)

        self.chk_hl = QCheckBox("HL"); self.chk_hl.setChecked(True)
        self.chk_ll = QCheckBox("LL"); self.chk_ll.setChecked(False)
        self.chk_model = QCheckBox("Modell"); self.chk_model.setChecked(True)
        self.chk_model.setToolTip(
            "Zeigt die gefittete Modellkurve am gewaehlten Pixel. Wird bei "
            "jedem Klick nur fuer dieses Pixel ausgewertet (schnell).")
        self.chk_bg = QCheckBox("Untergrund"); self.chk_bg.setChecked(False)
        self.chk_bg.setToolTip(
            "Zeigt zusaetzlich den gefitteten Untergrund (PowerLaw des Modells, "
            "mit den Parametern des Pixels bzw. gemittelt ueber das ROI; ueber "
            "die Spanne des Fitbereichs) als eigene, gestrichelte Kurve. Er "
            "wird beim Export (Figuren-Editor, „Daten (CSV) …“) als eigene "
            "Spalte mitgeschrieben.\n"
            "Bei „ROI-Spektrum fitten“: Untergrund dieses ROI-Fits.\n"
            "Bei „zeigen (ELNES)“: zusaetzlich die Daten und die abgezogene "
            "Kurve (Modell: Untergrund + Nachbarkanten, z. B. Mo-M2,3 unter "
            "N-K, plus der reine PowerLaw; Vorkante: Power-Law).")
        for c in (self.chk_hl, self.chk_ll, self.chk_model, self.chk_bg):
            c.stateChanged.connect(self._refresh_curves)
            row.addWidget(c)

        btn_export = QPushButton("Bearbeiten & Export …")
        btn_export.setToolTip("Oeffnet die aktuelle Spektren-Ansicht (HL/LL/Modell "
                              "bzw. ROI-Fit) im Figuren-Editor (Groesse, Schrift, "
                              "Titel/Achsen, Export als PNG/PDF/SVG).")
        btn_export.clicked.connect(self._export_curves)
        row.addWidget(btn_export)

        self.lbl = QLabel("Pixel: -")
        row.addWidget(self.lbl)
        row.addStretch(1)
        return row

    def _export_curves(self) -> None:
        from .figure_editor import open_figure_editor
        open_figure_editor(self.canvas_curves, self)

    def _build_edge_controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("Kanten:"))
        self.chk_edges = QCheckBox("zeigen")
        self.chk_edges.setToolTip("Onset-Marker der aktiven Elemente im Spektrum.")
        self.chk_edges.stateChanged.connect(self._apply_edges)
        row.addWidget(self.chk_edges)
        self.chk_all_sub = QCheckBox("alle Unterkanten")
        self.chk_all_sub.setToolTip("Auch minore Unterschalen (z. B. Mo-M3/M2) - "
                                    "hilft, ueberlappende Kanten zu erkennen.")
        self.chk_all_sub.stateChanged.connect(self._apply_edges)
        row.addWidget(self.chk_all_sub)
        self.chk_inspector = QCheckBox("Kanten-Inspektor (Bereich ziehen)")
        self.chk_inspector.setToolTip("Wenn aktiv: im Spektrum einen Bereich "
                                      "aufziehen -> Kandidaten-Kanten dort "
                                      "(rote Linien + Liste).")
        self.chk_inspector.stateChanged.connect(self._toggle_inspector)
        row.addWidget(self.chk_inspector)
        row.addStretch(1)
        return row

    # -- Kanten-Marker / -Inspektor ----------------------------------
    def _current_elements(self) -> list:
        # Ist im Inspektor ein bestimmtes (nicht das aktive) Modell gewaehlt,
        # dessen Elemente fuer die Kanten-Marker nehmen. Sonst die live im
        # Quant-Reiter eingetragenen Elemente (get_elements) des aktiven Modells.
        name = self._selected_model_name()
        if name and name != self.session.active_model_name():
            try:
                return list(self.session.get_model_instance(name).elements or [])
            except Exception:  # noqa: BLE001
                pass
        if self.get_elements is not None:
            try:
                return self.get_elements() or []
            except Exception:  # noqa: BLE001
                pass
        return self.session.elements or []

    def _quant_cfg(self):
        """Fit-Einstellungen des IM INSPEKTOR gewaehlten Modells.

        Frueher kamen ROI-Fit/ELNES immer aus dem aktiven Quant-Modell,
        waehrend Element-Liste und Anzeige dem Inspektor-Modell folgten -> man
        sah z. B. die Elemente des MLLS-Modells, gefittet wurde aber mit dem
        Mo-S-Modell. Jetzt bestimmt der „Modell:“-Auswahler beides.
        Rueckgabe ``(cfg, modellname)``."""
        if not self.get_quant_config:
            return None, None
        name = self._selected_model_name() or self.session.active_model_name()
        try:
            return self.get_quant_config(name), name
        except TypeError:   # aeltere Signatur ohne Modellnamen
            return self.get_quant_config(), self.session.active_model_name()

    def _apply_edges(self) -> None:
        from .edge_tools import element_edge_markers
        edges = element_edge_markers(self._current_elements(),
                                     all_subshells=self.chk_all_sub.isChecked())
        self.canvas_curves.set_edge_markers(edges, self.chk_edges.isChecked())

    def _toggle_inspector(self) -> None:
        self.canvas_curves.set_span_active(self.chk_inspector.isChecked())

    def _on_curve_span(self, a: float, b: float) -> None:
        if not self.chk_inspector.isChecked():
            return
        from .edge_tools import open_edge_inspector
        center, width = (a + b) / 2.0, max(b - a, 6.0)
        open_edge_inspector(self, self.canvas_curves, center, width,
                            on_add=self.add_element_cb)

    # -- ROI-gemittelter Fit -----------------------------------------
    def _build_roi_controls(self) -> QHBoxLayout:
        """Ansicht Einzelpixel oder Mittel einer benannten ROI (nur Anzeige).

        ROIs werden im Reiter „ROI“ angelegt, gefittet und fuer ELNES genutzt;
        hier werden sie nur als Kaesten auf dem Navigator gezeigt und koennen
        als Mittel-Vorschau betrachtet werden.
        """
        row = QHBoxLayout()
        row.addWidget(QLabel("Ansicht:"))
        self.view_combo = QComboBox()
        self.view_combo.setToolTip(
            "Einzelpixel: Kurven am angeklickten Pixel.\n"
            "ROI: Mittelspektrum der benannten ROI + gemitteltes Karten-Modell "
            "(nur Anzeige, kein Fit).\nEin Klick in die Karte schaltet zurück "
            "auf Einzelpixel.")
        self.view_combo.setMinimumWidth(180)
        self.view_combo.addItem("Einzelpixel", None)
        self.view_combo.currentIndexChanged.connect(self._on_view_changed)
        row.addWidget(self.view_combo)
        self.lbl_roi = QLabel(
            "ROIs anlegen, fitten und Netto-Kanten (ELNES): Reiter „ROI“.")
        self.lbl_roi.setStyleSheet("color: gray;")
        self.lbl_roi.setWordWrap(True)
        row.addWidget(self.lbl_roi, 1)
        return row

    def _view_roi(self):
        """Gewaehlte ROI der Ansicht (None -> Einzelpixel)."""
        name = self.view_combo.currentData()
        return roimod.get(self.session, name) if name else None

    def _sync_view_combo(self) -> None:
        """Ansichtsliste an die ROIs der Sitzung angleichen (Auswahl halten)."""
        cur = self.view_combo.currentData()
        self.view_combo.blockSignals(True)
        self.view_combo.clear()
        self.view_combo.addItem("Einzelpixel", None)
        for r in roimod.rois(self.session):
            self.view_combo.addItem(f"ROI: {r['name']}", r["name"])
        idx = self.view_combo.findData(cur) if cur else 0
        self.view_combo.setCurrentIndex(max(idx, 0))
        self.view_combo.blockSignals(False)
        self._update_boxes()

    def _update_boxes(self) -> None:
        """Benannte ROIs als Kaesten auf dem Navigator (gewaehlte hervorgehoben)."""
        sel = self.view_combo.currentData()
        boxes = []
        for r in roimod.rois(self.session):
            if r.get("whole"):
                continue        # Kasten um die ganze Karte ist nur Rauschen
            x0, y0, x1, y1 = roimod.rect(r)
            boxes.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1,
                          "color": r.get("color"), "label": r["name"],
                          "selected": r["name"] == sel})
        self.canvas_nav.set_boxes(boxes)

    def _on_view_changed(self, *_) -> None:
        self._update_boxes()
        r = self._view_roi()
        if r is not None:
            self.lbl_roi.setText(
                f"{r['name']}: {roimod.label(r)}, "
                f"{roimod.n_pixels(r, self.session)} px gemittelt "
                "(Anzeige; Fit/ELNES im Reiter „ROI“).")
        else:
            self.lbl_roi.setText(
                "ROIs anlegen, fitten und Netto-Kanten (ELNES): Reiter „ROI“.")
        self._refresh_curves()

    def _refresh_curves(self, *_) -> None:
        """Kurven auffrischen - ROI-Mittel (Ansicht ROI) oder Einzelpixel."""
        if self._view_roi() is not None:
            self._show_roi_mean_preview()
        else:
            self._update_curves()

    def _show_roi_mean_preview(self) -> None:
        """Mittleres Spektrum + mittlere Modellkurve ueber die ROI (kein Fit).

        HL-Mittel folgt der globalen Anzeigequelle (roh/PCA); die Modellkurve
        stammt aus dem BEREITS gefitteten Vollkarten-Modell (per-Pixel-Auswertung,
        gemittelt). Respektiert die HL/LL/Modell-Haken. Bei „Gesamte Karte“
        werden ausgeschlossene Pixel nicht mitgemittelt.
        """
        roi = self._view_roi()
        if self.is_busy() or roi is None:
            return
        if not (self.session.has_hl or self.session.has_ll):
            return
        x0, y0, x1, y1 = roimod.rect(roi)
        try:
            mask = roimod.mask_for(self.session, roi)
        except ValueError as exc:
            self.log(f"ROI „{roi['name']}“: {exc}")
            return
        if isinstance(mask, str):
            mask = None
        name = roi["name"]
        model_name = self._selected_model_name()
        want_hl = self.chk_hl.isChecked()
        want_ll = self.chk_ll.isChecked()
        want_model = self.chk_model.isChecked()
        want_bg = self.chk_bg.isChecked()
        src_pca = (self.session.hl_display_source == "pca"
                   and self.session.has_hl_pca())

        def mean_of(sig):
            from ..core import quantification as q
            if mask is not None:
                return q.masked_mean_spectrum(sig, mask)
            return q.roi_mean_spectrum(sig, x0, y0, x1, y1)

        def fn():
            out = []
            if want_hl and self.session.has_hl:
                out.append(("hl", mean_of(self.session.hl_for_display())))
            if want_ll and self.session.has_ll:
                out.append(("ll", mean_of(self.session.signal_ll)))
            if want_model:
                mc = insp.roi_mean_model(
                    self.session, x0, y0, x1, y1, model_name=model_name,
                    mask=mask)
                if mc is not None:
                    out.append(("model", mc))
            if want_bg:
                bc = insp.roi_mean_background(
                    self.session, x0, y0, x1, y1, model_name=model_name,
                    mask=mask)
                if bc is not None:
                    out.append(("bg", bc))
            return out

        def on_done(out):
            tag = " (PCA)" if src_pca else ""
            if want_model and not any(kind == "model" for kind, _ in out):
                self.log("Keine Modellkurve: Das Modell ist in der ROI noch nicht "
                         "gefittet (Quantifizierung → 'Fit starten', ganze Karte) - "
                         "oder im Reiter „ROI“ das ROI-Spektrum fitten.")
            series, styles = [], []
            for kind, sig in out:
                if kind == "hl":
                    series.append((sig, f"HL{tag} ({name}, Mittel)"))
                elif kind == "ll":
                    series.append((sig, f"LL ({name}, Mittel)"))
                elif kind == "bg":
                    series.append((sig, "Untergrund (Mittel)"))
                else:
                    series.append((sig, "Modell (Mittel)"))
                styles.append("--" if kind == "bg" else "-")
            if series:
                self.canvas_curves.plot_compare(series, linestyles=styles)
                self._apply_edges()
                self.canvas_curves.set_span_active(self.chk_inspector.isChecked())

        self.run_async(fn, on_done, f"ROI-Mittel „{name}“ ...")

    # ------------------------------------------------------------------
    def _selected_model_name(self):
        """Im Inspektor gewaehltes Modell (None -> aktives Modell)."""
        name = self.model_combo.currentText()
        if name and name in self.session.model_names():
            return name
        return None

    def _refresh_model_combo(self) -> None:
        """Modell-Auswahl an die vorhandenen Modelle angleichen (Auswahl halten)."""
        names = self.session.model_names()
        current = self.model_combo.currentText()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(names)
        if current in names:
            self.model_combo.setCurrentText(current)
        elif names:
            self.model_combo.setCurrentText(self.session.active_model_name())
        self.model_combo.blockSignals(False)

    def _on_model_changed(self, _name: str) -> None:
        """Modellwechsel im Inspektor -> Navigatoren/Kurven/ELNES neu."""
        if self.is_busy():
            return
        self.refresh_navigators()

    def refresh_navigators(self) -> None:
        """Liste der Navigator-Bilder neu aufbauen (nach Laden/Fit)."""
        if self.is_busy():
            self.log("Inspektor pausiert, solange eine Berechnung laeuft.")
            return
        if not (self.session.has_hl or self.session.has_ll):
            return
        self._refresh_model_combo()
        self._navs = insp.available_navigators(
            self.session, model_name=self._selected_model_name())
        current = self.nav_combo.currentText()
        self.nav_combo.blockSignals(True)
        self.nav_combo.clear()
        self.nav_combo.addItems(list(self._navs.keys()))
        if current in self._navs:
            self.nav_combo.setCurrentText(current)
        self.nav_combo.blockSignals(False)
        self._sync_view_combo()
        self._show_navigator(self.nav_combo.currentText())

    def _show_navigator(self, name: str) -> None:
        if not name or name not in self._navs:
            return
        self.canvas_nav.plot_map(self._navs[name], title=name)
        self.canvas_nav.mark_pixel(self._cur_col, self._cur_row)
        self._update_boxes()
        self._refresh_curves()

    def _on_pixel(self, col: int, row: int) -> None:
        if self.is_busy():
            return
        # auf gueltigen Bereich des High-Loss begrenzen
        ref = self.session.signal_hl or self.session.signal_ll
        if ref is not None:
            nx, ny = insp.navigation_shape(ref)
            col = max(0, min(col, nx - 1))
            row = max(0, min(row, ny - 1))
        self._cur_col, self._cur_row = col, row
        self.lbl.setText(f"Pixel: x={col}, y={row}")
        self.canvas_nav.mark_pixel(col, row)
        # Klick in die Karte = Einzelpixel-Ansicht (ROI-Ansicht verlassen).
        if self.view_combo.currentIndex() != 0:
            self.view_combo.setCurrentIndex(0)   # -> _on_view_changed zeichnet
            return
        self._update_curves()

    def _update_curves(self) -> None:
        if self.is_busy():
            return
        if not (self.session.has_hl or self.session.has_ll):
            return
        curves = insp.pixel_spectra(
            self.session, self._cur_col, self._cur_row, include_model=True,
            model_name=self._selected_model_name(),
            include_background=self.chk_bg.isChecked())
        # nach Auswahl filtern
        wanted, styles = [], []
        for sig, label in curves:
            if label.startswith("HL") and self.chk_hl.isChecked():
                wanted.append((sig, label)); styles.append("-")
            elif label.startswith("LL") and self.chk_ll.isChecked():
                wanted.append((sig, label)); styles.append("-")
            elif label.startswith("Modell") and self.chk_model.isChecked():
                wanted.append((sig, label)); styles.append("-")
            elif label.startswith("Untergrund") and self.chk_bg.isChecked():
                wanted.append((sig, label)); styles.append("--")
        if wanted:
            self.canvas_curves.plot_compare(wanted, linestyles=styles)
            self._apply_edges()  # Kantenmarker an die aktuellen Elemente angleichen
            # Span wird beim Neuzeichnen frisch (aktiv) gebunden -> Zustand aus
            # der Checkbox wiederherstellen.
            self.canvas_curves.set_span_active(self.chk_inspector.isChecked())

    def refresh_hl_display(self) -> None:
        """HL-Kurve mit der aktuellen globalen Anzeige-Quelle (roh/PCA) neu zeichnen.

        Wird vom Hauptfenster aufgerufen, wenn der 'Ansicht'-Schalter umgelegt
        wird. Routet auf ROI-Mittel oder Einzelpixel (beide gegen busy/fehlende
        Signale abgesichert).
        """
        self._refresh_curves()

    def reset(self) -> None:
        self._navs = {}
        self.nav_combo.blockSignals(True)
        self.nav_combo.clear()
        self.nav_combo.blockSignals(False)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.blockSignals(False)
        self.view_combo.blockSignals(True)
        self.view_combo.clear()
        self.view_combo.addItem("Einzelpixel", None)
        self.view_combo.blockSignals(False)
        self.canvas_nav.clear()
        self.canvas_curves.clear()
        self.lbl.setText("Pixel: -")

    def refresh_after_load(self) -> None:
        self.refresh_navigators()
