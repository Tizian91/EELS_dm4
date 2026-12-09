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
        # Vom Hauptfenster gesetzt: liefert die Fit-Einstellungen (quant_config)
        # fuer den ROI-Fit.
        self.get_quant_config = None
        self._roi = None
        self._elnes_prev = None    # vorige Netto-Kante fuer den Vergleich

        root = QVBoxLayout(self)
        root.addLayout(self._build_controls())
        root.addLayout(self._build_edge_controls())
        root.addLayout(self._build_roi_controls())

        panels = QHBoxLayout()
        self.canvas_nav = ImageCanvas()
        self.canvas_nav.set_click_callback(self._on_pixel)
        self.canvas_nav.enable_rect_selection(self._on_roi_select)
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
        row = QHBoxLayout()
        self.chk_roi = QCheckBox("ROI (Bereich ziehen)")
        self.chk_roi.setToolTip(
            "Auf der Navigator-Karte ein Rechteck ziehen -> rechts erscheinen "
            "SOFORT das ueber das ROI gemittelte Signal UND die mittlere "
            "Modellkurve aus dem vorhandenen Fit (KEIN neuer Fit). Fuer eine "
            "Zusammensetzung (at%±σ) den Knopf 'ROI-Spektrum fitten' nutzen.")
        self.chk_roi.stateChanged.connect(self._toggle_roi)
        row.addWidget(self.chk_roi)
        self.btn_roi_fit = QPushButton("ROI-Spektrum fitten")
        self.btn_roi_fit.setToolTip("Mittelt das ROI zu EINEM Spektrum und fittet "
                                    "es (hohes S/N) → EINE Zusammensetzung (at%±σ). "
                                    "Für eine Orts-KARTE des Bereichs: Reiter "
                                    "„ROI-Karten“.")
        self.btn_roi_fit.setEnabled(False)
        self.btn_roi_fit.clicked.connect(self._fit_roi)
        row.addWidget(self.btn_roi_fit)
        self.lbl_roi = QLabel("ROI: -")
        self.lbl_roi.setWordWrap(True)
        row.addWidget(self.lbl_roi, 1)

        # ELNES / Bindung: isolierte Netto-Kante (überlappende Nachbarkante raus)
        row.addWidget(QLabel("  |  Netto-Kante:"))
        self.elnes_combo = QComboBox()
        self.elnes_combo.setToolTip("Element, dessen Kante isoliert gezeigt wird "
                                    "(Daten − Untergrund − Nachbarkanten).")
        row.addWidget(self.elnes_combo)
        self.elnes_method = QComboBox()
        self.elnes_method.addItem("Modell (voll − Element)", "model")
        self.elnes_method.addItem("Vorkanten-Power-Law", "preedge")
        self.elnes_method.setToolTip(
            "Wie Untergrund (und Nachbarkanten) abgezogen werden:\n"
            "• Modell: voller Fit mit ALLEN Elementen, dann Daten − (Modell ohne "
            "die Kanten des Elements). Nötig bei überlappenden Kanten "
            "(N-K auf Mo-M2,3).\n"
            "• Vorkanten-Power-Law: klassischer Power-Law-Fit 30–3 eV vor der "
            "Kante, extrapoliert. Sauberste ELNES für frei stehende Kanten "
            "(z. B. S-L2,3 in MoS2) - gültig nur bis zur nächsten Kante.")
        row.addWidget(self.elnes_method)
        self.btn_elnes = QPushButton("zeigen (ELNES)")
        self.btn_elnes.setToolTip("Zeigt die isolierte, untergrund-/nachbar-"
                                  "bereinigte Kante (Bindungs-Fingerabdruck: "
                                  "scharfer π* auf 401 → N₂; breit/verschoben → "
                                  "Nitrid). Feinstruktur ist hier BEWUSST aus, sonst "
                                  "würde die Mo-M2,3-Feinstruktur den N-Peak "
                                  "mitschlucken.")
        self.btn_elnes.clicked.connect(self._show_elnes)
        row.addWidget(self.btn_elnes)
        self.chk_elnes_cmp = QCheckBox("vergleichen")
        self.chk_elnes_cmp.setToolTip(
            "Bei aktiv bleibt die vorige (zuletzt gezeigte) Netto-Kante stehen und "
            "die neue wird darübergelegt — z. B. Pore vs. Matrix. Aus: jeder Klick "
            "ersetzt die vorige.\n"
            "Einzelpixel-Vergleich: Ort A anklicken → „zeigen (ELNES)“; Haken "
            "setzen; Ort B anklicken (die Referenzkurve bleibt stehen) → „zeigen "
            "(ELNES)“. Das Klicken auf B verwirft die Referenz NICHT mehr.")
        row.addWidget(self.chk_elnes_cmp)
        self.btn_elnes_clear = QPushButton("Vergleich zurücksetzen")
        self.btn_elnes_clear.setToolTip("Löscht die gespeicherte vorige Netto-"
                                        "Kante, sodass der nächste „zeigen\"-Klick "
                                        "wieder allein (ohne alte Kurve) startet.")
        self.btn_elnes_clear.clicked.connect(self._clear_elnes_prev)
        row.addWidget(self.btn_elnes_clear)
        return row

    def _toggle_roi(self) -> None:
        on = self.chk_roi.isChecked()
        self.canvas_nav.set_rect_active(on)
        # Modus verlassen -> zurueck zur Einzelpixel-Ansicht; betreten mit
        # bereits gezogenem ROI -> Mittel-Vorschau zeigen.
        self._refresh_curves()

    def _refresh_curves(self, *_) -> None:
        """Kurven auffrischen - ROI-Mittel (im ROI-Modus) oder Einzelpixel."""
        if self.chk_roi.isChecked() and self._roi is not None:
            self._show_roi_mean_preview()
        else:
            self._update_curves()

    def _on_roi_select(self, x0, y0, x1, y1) -> None:
        self._roi = (x0, y0, x1, y1)
        self.btn_roi_fit.setEnabled(True)
        self.lbl_roi.setText(
            f"ROI: x {int(min(x0, x1))}–{int(max(x0, x1))}, "
            f"y {int(min(y0, y1))}–{int(max(y0, y1))}  (Mittel gezeigt)")
        # Sofortige Mittel-Vorschau (Signal + gefittetes Modell gemittelt) OHNE
        # neuen Fit - nutzt den vorhandenen Vollkarten-Fit.
        self._show_roi_mean_preview()

    def _show_roi_mean_preview(self) -> None:
        """Mittleres Spektrum + mittlere Modellkurve ueber das ROI (kein Fit).

        HL-Mittel folgt der globalen Anzeigequelle (roh/PCA); die Modellkurve
        stammt aus dem BEREITS gefitteten Vollkarten-Modell (per-Pixel-Auswertung,
        gemittelt). Respektiert die HL/LL/Modell-Haken. Der Knopf „ROI-Spektrum
        fitten" bleibt fuer einen echten Neu-Fit mit at%±σ.
        """
        if self.is_busy() or self._roi is None:
            return
        if not (self.session.has_hl or self.session.has_ll):
            return
        x0, y0, x1, y1 = self._roi
        model_name = self._selected_model_name()
        want_hl = self.chk_hl.isChecked()
        want_ll = self.chk_ll.isChecked()
        want_model = self.chk_model.isChecked()
        want_bg = self.chk_bg.isChecked()
        src_pca = (self.session.hl_display_source == "pca"
                   and self.session.has_hl_pca())

        def fn():
            from ..core import quantification as q
            out = []
            if want_hl and self.session.has_hl:
                out.append(("hl", q.roi_mean_spectrum(
                    self.session.hl_for_display(), x0, y0, x1, y1)))
            if want_ll and self.session.has_ll:
                out.append(("ll", q.roi_mean_spectrum(
                    self.session.signal_ll, x0, y0, x1, y1)))
            if want_model:
                mc = insp.roi_mean_model(
                    self.session, x0, y0, x1, y1, model_name=model_name)
                if mc is not None:
                    out.append(("model", mc))
            if want_bg:
                bc = insp.roi_mean_background(
                    self.session, x0, y0, x1, y1, model_name=model_name)
                if bc is not None:
                    out.append(("bg", bc))
            return out

        def on_done(out):
            tag = " (PCA)" if src_pca else ""
            if want_model and not any(kind == "model" for kind, _ in out):
                self.log("Keine Modellkurve: Das Modell ist im ROI noch nicht "
                         "gefittet (Quantifizierung → 'Fit starten', ganze Karte) - "
                         "oder 'ROI-Spektrum fitten' für einen eigenen ROI-Fit.")
            if want_bg and not any(kind == "bg" for kind, _ in out):
                self.log("Kein Untergrund: Modell im ROI nicht gefittet oder "
                         "ohne aktiven Untergrund (PowerLaw).")
            series, styles = [], []
            for kind, sig in out:
                if kind == "hl":
                    series.append((sig, f"HL{tag} (ROI-Mittel)"))
                elif kind == "ll":
                    series.append((sig, "LL (ROI-Mittel)"))
                elif kind == "bg":
                    series.append((sig, "Untergrund (ROI-Mittel)"))
                else:
                    series.append((sig, "Modell (ROI-Mittel)"))
                styles.append("--" if kind == "bg" else "-")
            if series:
                self.canvas_curves.plot_compare(series, linestyles=styles)
                self._apply_edges()
                self.canvas_curves.set_span_active(self.chk_inspector.isChecked())

        self.run_async(fn, on_done, "ROI-Mittel (Signal + Modell) ...")

    def _fit_roi(self) -> None:
        if self.is_busy() or self._roi is None:
            return
        if not self.session.has_hl:
            self.log("Kein High-Loss geladen.")
            return
        cfg, cfg_name = self._quant_cfg()
        if not cfg or not cfg.get("elements"):
            self.log(f"Modell '{cfg_name}' hat keine Elemente.")
            return
        x0, y0, x1, y1 = self._roi
        want_bg = self.chk_bg.isChecked()

        def fn():
            from ..core import quantification as q
            res = q.fit_roi(
                self.session, x0, y0, x1, y1,
                elements=cfg["elements"], gos=cfg["gos"],
                fit_ranges=cfg["fit_ranges"] or None,
                fine_structure=cfg["fine_structure"],
                use_low_loss=cfg["use_low_loss"],
                exclude=cfg["exclude"], k_factors=cfg["k_factors"],
                method=cfg["method"],
                beam_energy=cfg.get("beam_energy"),
                convergence_angle=cfg.get("convergence_angle"),
                collection_angle=cfg.get("collection_angle"),
                free_edge_onsets=cfg.get("free_edge_onsets"),
                reference=cfg.get("reference"),
                with_background=True)
            # Gegenprobe: was liefert die KARTE dieses Modells im selben ROI?
            try:
                cmp = q.compare_roi_fit_with_map(
                    res[0], res[1],
                    q.roi_map_composition(
                        self.session, cfg_name, x0, y0, x1, y1,
                        exclude=cfg["exclude"], k_factors=cfg["k_factors"]))
            except Exception:  # noqa: BLE001 - Gegenprobe ist optional
                cmp = None
            if cmp:
                self.session.record(
                    "roi_map_check", "ROI fit (raw sum) vs. map mean",
                    model=cfg_name, map_source=cmp["map"]["source"],
                    region=q._region_label(x0, y0, x1, y1),
                    at_percent_roi_fit=res[0],
                    at_percent_map=cmp["map"]["at"],
                    difference=cmp["delta"], flagged=cmp["flagged"])
            return res, cmp

        def on_done(out):
            res, cmp = out
            comp, comp_std, hl, mdl, bg = res
            series = [(hl, "HL (ROI-Mittel)"), (mdl, "Modell")]
            styles = ["-", "-"]
            if want_bg:
                if bg is not None:
                    series.append((bg, "Untergrund (ROI-Fit)"))
                    styles.append("--")
                else:
                    self.log("ROI-Fit ohne aktiven Untergrund - keine "
                             "Untergrundkurve.")
            self.canvas_curves.plot_compare(series, linestyles=styles)
            self._apply_edges()
            self.canvas_curves.set_span_active(self.chk_inspector.isChecked())
            txt = "   ".join(f"{el}: {v:.1f} ± {comp_std.get(el, 0.0):.1f}"
                             for el, v in comp.items())
            label = f"ROI at% ({cfg_name}, Fit der Rohdaten-Summe):  {txt}"
            if cmp:
                src = "PCA" if cmp["map"]["source"] == "pca" else "Roh"
                mtxt = "   ".join(
                    f"{el}: {cmp['map']['at'][el]:.1f} ({d:+.1f})"
                    for el, d in cmp["delta"].items())
                verdict = (
                    "ACHTUNG, Abweichung bei " + ", ".join(cmp["flagged"])
                    + " - die Karte verfaelscht hier die Zahlen."
                    if cmp["flagged"] else "Karte stimmt mit dem ROI-Fit ueberein.")
                label += (f"\nKarte ({src}-Daten) im selben ROI:  {mtxt}   "
                          f"→ {verdict}")
                self.log(f"ROI-Gegenprobe Karte ({src}) vs. ROI-Fit: {mtxt}. "
                         f"{verdict}")
            self.lbl_roi.setText(label)
            self.log(f"ROI-Fit fertig (Modell '{cfg_name}'): {txt}")

        self.run_async(fn, on_done, "Fitte ROI-Spektrum ...")

    # -- ELNES / Bindung (isolierte Netto-Kante) ---------------------
    def _clear_elnes_prev(self) -> None:
        self._elnes_prev = None
        self.log("Netto-Kanten-Vergleich zurückgesetzt (vorige Kurve gelöscht).")

    def _sync_elnes_combo(self) -> None:
        els = self._current_elements()
        cur = self.elnes_combo.currentText()
        self.elnes_combo.blockSignals(True)
        self.elnes_combo.clear()
        self.elnes_combo.addItems(els)
        if cur in els:
            self.elnes_combo.setCurrentText(cur)
        self.elnes_combo.blockSignals(False)

    def _show_elnes(self) -> None:
        if self.is_busy() or not self.session.has_hl:
            return
        cfg, cfg_name = self._quant_cfg()
        if not cfg or not cfg.get("elements"):
            self.log(f"Modell '{cfg_name}' hat keine Elemente.")
            return
        isolate = self.elnes_combo.currentText()
        if not isolate or isolate not in cfg["elements"]:
            self.log("Bitte ein zu isolierendes Element wählen.")
            return
        if self._roi is not None:          # ROI falls gezogen, sonst aktuelles Pixel
            x0, y0, x1, y1 = self._roi
            region = (f"ROI[{int(min(x0, x1))}-{int(max(x0, x1))},"
                      f"{int(min(y0, y1))}-{int(max(y0, y1))}]")
        else:
            x0, y0 = self._cur_col, self._cur_row
            x1, y1 = x0, y0
            region = f"Px({x0},{y0})"
        compare = self.chk_elnes_cmp.isChecked()
        net_method = self.elnes_method.currentData() or "model"
        method_tag = "Vorkante" if net_method == "preedge" else "Modell"
        want_bg = self.chk_bg.isChecked()

        def fn():
            from ..core import quantification as q
            # Feinstruktur BEWUSST aus: freie Mo-M2,3-Koeffizienten wuerden den
            # gesuchten N-Peak (im selben Fenster) mitschlucken -> N verstecken.
            return q.roi_net_edge(
                self.session, x0, y0, x1, y1, cfg["elements"], isolate,
                net_method=net_method, gos=cfg["gos"], fit_ranges=cfg["fit_ranges"] or None,
                fine_structure=False,
                use_low_loss=cfg["use_low_loss"], exclude=cfg["exclude"],
                k_factors=cfg["k_factors"], method=cfg["method"],
                beam_energy=cfg.get("beam_energy"),
                convergence_angle=cfg.get("convergence_angle"),
                collection_angle=cfg.get("collection_angle"),
                free_edge_onsets=cfg.get("free_edge_onsets"),
                reference=cfg.get("reference"),
                with_background=want_bg)

        def on_done(res):
            from ..core.edges import edge_positions
            from .edge_tools import element_edge_markers
            net, comp, comp_std = res[:3]
            extras = res[3] if len(res) > 3 else {}
            series, styles = [], []
            prev = getattr(self, "_elnes_prev", None)
            if compare and prev is not None:
                for sig, plbl, pls in prev:
                    series.append((sig, plbl))
                    styles.append(pls)
            from ..core import mlls
            ref_els = (mlls.reference_elements(cfg.get("reference"))
                       if cfg.get("reference") is not None else [])
            shown = isolate
            if net_method != "preedge" and isolate in ref_els and len(ref_els) > 1:
                # Die MLLS-Referenz vertritt mehrere Elemente gemeinsam -> beim
                # Herausnehmen bleiben ALLE ihre Elemente im Netto-Spektrum.
                shown = "+".join(ref_els)
                self.log(f"Hinweis: {isolate} steckt mit {', '.join(e for e in ref_els if e != isolate)} "
                         "in EINER MLLS-Referenz - die Netto-Kurve enthält alle "
                         f"({shown}). Einzel-ELNES: S-L per 'Vorkanten-Power-Law', "
                         "Mo-M per GOS-Modell (s. Manual §11).")
            lbl = f"Netto {shown} · {region} · {method_tag}"
            # Mit „Untergrund“: Daten + abgezogene Kurve(n) mitzeichnen (und
            # exportieren), damit sichtbar ist, WAS von der Kante abgezogen wurde.
            current = []
            if want_bg:
                if extras.get("data") is not None:
                    current.append((extras["data"], f"Daten · {region}", "-"))
                if extras.get("subtracted") is not None:
                    sub_lbl = ("Untergrund (Power-Law)" if net_method == "preedge"
                               else f"Untergrund + Nachbarkanten (ohne {shown})")
                    current.append((extras["subtracted"],
                                    f"{sub_lbl} · {region}", "--"))
                if extras.get("background") is not None:
                    current.append((extras["background"],
                                    f"Untergrund (PowerLaw) · {region}", ":"))
            current.append((net, lbl, "-"))
            for sig, clbl, cls in current:
                series.append((sig, clbl))
                styles.append(cls)
            self.canvas_curves.plot_compare(series, linestyles=styles)
            onsets = edge_positions([isolate], only_major=True)
            if onsets:
                e0 = onsets[0][0]
                self.canvas_curves.ax.set_xlim(e0 - 20, e0 + 35)
                self._autoscale_y_visible()
            self.canvas_curves.set_edge_markers(
                element_edge_markers(self._current_elements(), all_subshells=True),
                True)
            self.canvas_curves.set_span_active(self.chk_inspector.isChecked())
            # Deepcopy als Referenz ablegen: nie an ein spaeteres Ergebnis
            # gekoppelt (kein gemeinsamer Datenpuffer -> kein „aktuell vs. aktuell“).
            self._elnes_prev = [(sig.deepcopy(), clbl, cls)
                                for sig, clbl, cls in current]
            txt = "   ".join(f"{el}: {v:.1f}±{comp_std.get(el, 0.0):.1f}"
                             for el, v in comp.items())
            self.lbl_roi.setText(
                f"Netto-Kante {isolate} ({cfg_name}) | ROI at%:  {txt}")
            self.log(f"Netto-Kante {isolate} gezeigt (Modell '{cfg_name}'"
                     + (", MLLS-Referenz" if cfg.get("reference") is not None else "")
                     + ").")

        self.run_async(fn, on_done, f"Berechne Netto-Kante ({isolate}) ...")

    def _autoscale_y_visible(self) -> None:
        """y-Achse auf die Kurven im sichtbaren x-Fenster skalieren.

        Die Daten-/Untergrundkurven (ELNES mit „Untergrund“) reichen ueber die
        ganze Energieachse; ohne das bestimmte der Bereich bei ~70 eV die
        y-Skala und die Netto-Kante waere flach gedrueckt.
        """
        import numpy as np
        ax = self.canvas_curves.ax
        lo, hi = sorted(ax.get_xlim())
        ys = []
        for line in ax.get_lines():
            if line.get_transform() is not ax.transData:
                continue            # Kanten-Marker (axvline, Achsen-Koordinaten)
            x = np.asarray(line.get_xdata(), dtype=float)
            y = np.asarray(line.get_ydata(), dtype=float)
            if x.shape != y.shape:
                continue
            m = (x >= lo) & (x <= hi) & np.isfinite(y)
            if m.any():
                ys.append(y[m])
        if not ys:
            return
        y = np.concatenate(ys)
        ymin, ymax = float(y.min()), float(y.max())
        pad = 0.05 * (ymax - ymin or abs(ymax) or 1.0)
        ax.set_ylim(ymin - pad, ymax + pad)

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
        self._sync_elnes_combo()
        self._show_navigator(self.nav_combo.currentText())

    def _show_navigator(self, name: str) -> None:
        if not name or name not in self._navs:
            return
        self.canvas_nav.plot_map(self._navs[name], title=name)
        self.canvas_nav.mark_pixel(self._cur_col, self._cur_row)
        self._update_curves()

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
        # Im ELNES-Vergleichsmodus (Haken + vorhandene Referenz) das aktuelle
        # Netto-Kanten-Bild NICHT durch das Live-Spektrum ersetzen - nur das
        # Pixel merken. Sonst verschwaende die Referenzkurve beim Klick auf den
        # zweiten Ort. „zeigen (ELNES)“ zeichnet dann Referenz + neuer Ort.
        # ('Vergleich zuruecksetzen' loescht die Referenz -> wieder normal.)
        if (self.chk_elnes_cmp.isChecked()
                and getattr(self, "_elnes_prev", None) is not None):
            self.log(f"Pixel x={col}, y={row} gewaehlt - „zeigen (ELNES)“ "
                     f"druecken, um es mit der vorigen Netto-Kante zu vergleichen.")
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
        self.canvas_nav.clear()
        self.canvas_curves.clear()
        self.lbl.setText("Pixel: -")

    def refresh_after_load(self) -> None:
        self.refresh_navigators()
