"""Tab fuer die EELS-Vorverarbeitung.

Links die Steuerung (Laden, ZLP, Dicke, Dekonvolution), rechts die
eingebetteten Plots als Unter-Reiter. Langlaufende Operationen werden ueber
den vom Hauptfenster bereitgestellten ``run_async``-Helfer im Hintergrund
ausgefuehrt.
"""

from __future__ import annotations

import os
from typing import Callable

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import preprocessing as pp
from ..core.session import EELSSession
from . import settings
from .layout_helpers import make_split_layout
from .mpl_canvas import MultiMapCanvas, SpectrumCanvas


class PreprocessTab(QWidget):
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
        # Optionaler Callback (vom Hauptfenster gesetzt): wird ausgeloest, wenn
        # ein PCA-Signal entsteht/wegfaellt -> globalen HL-Anzeigeschalter neu
        # bewerten.
        self.on_pca_changed = None
        # Callback (vom Hauptfenster gesetzt): nach dem Laden eines Survey-Bilds
        # (z. B. aus einer Velox-EMD) den Uebersichts-Reiter auffrischen.
        self.on_survey_loaded = None
        # Callback (vom Hauptfenster gesetzt): Metadaten-Fenster oeffnen.
        self.open_metadata = None

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_plots(), init_left=340))

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # --- Laden ---
        g_load = QGroupBox("1. Daten laden")
        f = QVBoxLayout(g_load)
        self.lbl_ll = QLabel("Low-Loss: -")
        self.lbl_hl = QLabel("High-Loss: -")
        self.lbl_ll.setWordWrap(True)
        self.lbl_hl.setWordWrap(True)
        btn_ll = QPushButton("Low-Loss laden ...")
        btn_hl = QPushButton("High-Loss laden ...")
        btn_ll.clicked.connect(lambda: self._load("ll"))
        btn_hl.clicked.connect(lambda: self._load("hl"))
        f.addWidget(btn_ll)
        f.addWidget(self.lbl_ll)
        f.addWidget(btn_hl)
        f.addWidget(self.lbl_hl)
        btn_emd = QPushButton("Velox-EMD laden (EELS + Survey) ...")
        btn_emd.setToolTip(
            "Thermo Fisher / Velox .emd: laedt Low-Loss + Core-Loss (Dual-EELS), "
            "das HAADF-Uebersichtsbild und die SI-Bereichsmarkierung (gruenes "
            "Rechteck) in einem Schritt. (Die LL/HL-Knoepfe erkennen .emd ebenfalls.)")
        btn_emd.clicked.connect(lambda: self._load("emd"))
        f.addWidget(btn_emd)
        btn_meta = QPushButton("Metadaten / Messparameter …")
        btn_meta.setToolTip(
            "Mikroskop, Detektor, Spektrometer, Dispersion, Winkel, Belichtung, "
            "gemessene Energieauflösung (ZLP-FWHM) - mit Markierung fehlender "
            "Pflichtangaben für Publikationen. Dazu der komplette Metadatenbaum "
            "mit Suche. (Auch im Menü Datei.)")
        btn_meta.clicked.connect(
            lambda: self.open_metadata() if self.open_metadata else None)
        f.addWidget(btn_meta)
        # HL-Fenster-Auswahl (nur sichtbar bei DualEELS mit mehreren HL-Fenstern,
        # z. B. S/Mo-M-Fenster vs. separates Mo-L-Fenster aus einer Velox-EMD).
        self.hl_window_row = QWidget()
        hlw = QHBoxLayout(self.hl_window_row)
        hlw.setContentsMargins(0, 0, 0, 0)
        hlw.addWidget(QLabel("HL-Fenster:"))
        self.hl_window_combo = QComboBox()
        self.hl_window_combo.setToolTip(
            "DualEELS mit mehreren Kernverlust-Fenstern (z. B. S-L/Mo-M vs. Mo-L): "
            "waehlt, welches Fenster das aktive High-Loss ist. Nach dem Wechsel "
            "ggf. neu fitten.")
        self.hl_window_combo.currentIndexChanged.connect(self._on_hl_window_changed)
        hlw.addWidget(self.hl_window_combo, 1)
        f.addWidget(self.hl_window_row)
        self.hl_window_row.setVisible(False)
        layout.addWidget(g_load)

        # --- ZLP-Alignment ---
        g_zlp = QGroupBox("2. ZLP-Alignment")
        fz = QFormLayout(g_zlp)
        self.zlp_start = self._spin(-5.0, -200, 0)
        self.zlp_stop = self._spin(5.0, 0, 200)
        self.zlp_start.valueChanged.connect(self._sync_span_from_fields)
        self.zlp_stop.valueChanged.connect(self._sync_span_from_fields)
        self.chk_calibrate = QCheckBox("kalibrieren")
        self.chk_calibrate.setChecked(True)
        self.chk_also = QCheckBox("High-Loss mit ausrichten")
        self.chk_also.setChecked(True)
        self.spin_iter = QSpinBox()
        self.spin_iter.setRange(1, 5)
        self.spin_iter.setValue(2)
        fz.addRow("Start (eV)", self.zlp_start)
        fz.addRow("Stop (eV)", self.zlp_stop)
        fz.addRow(self.chk_calibrate)
        fz.addRow(self.chk_also)
        fz.addRow("Iterationen", self.spin_iter)
        btn_align = QPushButton("ZLP ausrichten")
        btn_align.clicked.connect(self._align_zlp)
        fz.addRow(btn_align)
        layout.addWidget(g_zlp)

        # --- Dicke ---
        g_t = QGroupBox("3. Dicke")
        ft = QFormLayout(g_t)
        self.mfp = self._spin(0.0, 0, 1000, decimals=1)
        self.mfp.setSpecialValueText("(nicht angeben)")
        self.density = self._spin(0.0, 0, 30, decimals=3)
        self.density.setSpecialValueText("(nicht angeben)")
        self.density.setToolTip(
            "Dichte des Materials in g/cm^3. Wenn angegeben, fuehrt exspy die "
            "Winkelkorrektur durch und schaetzt ggf. die MFP selbst.\n"
            "Voraussetzung: gesetzte Mikroskop-Parameter (bei deinen .dm4 "
            "bereits vorhanden).")
        ft.addRow("Mittlere freie Weglaenge (nm)", self.mfp)
        ft.addRow("Dichte (g/cm^3)", self.density)
        btn_t = QPushButton("Dicke bestimmen")
        btn_t.clicked.connect(self._estimate_thickness)
        self.lbl_t = QLabel("t/lambda: -")
        self.lbl_t.setWordWrap(True)
        ft.addRow(btn_t)
        ft.addRow(self.lbl_t)
        layout.addWidget(g_t)

        # --- Dekonvolution ---
        g_d = QGroupBox("4. Fourier-Log-Dekonvolution")
        fd = QFormLayout(g_d)
        self.dec_start = self._spin(-5.0, -200, 0)
        self.dec_stop = self._spin(120.0, 0, 2000)
        self.chk_add_zlp = QCheckBox("ZLP nach Dekonvolution hinzufuegen")
        self.chk_add_zlp.setChecked(True)
        self.chk_add_zlp.setToolTip(
            "Haken entfernen, um den Zero-Loss-Peak im dekonvolvierten "
            "Spektrum wegzulassen (add_zlp=False).")
        fd.addRow("Start (eV)", self.dec_start)
        fd.addRow("Stop (eV)", self.dec_stop)
        fd.addRow(self.chk_add_zlp)
        btn_d = QPushButton("Dekonvolution")
        btn_d.clicked.connect(self._deconvolve)
        fd.addRow(btn_d)
        layout.addWidget(g_d)

        # --- PCA-Rauschfilter (High-Loss) ---
        g_p = QGroupBox("5. PCA-Rauschfilter (High-Loss)")
        fp = QFormLayout(g_p)
        self.pca_normalize = QCheckBox("Poisson-Normierung (EELS-Zaehldaten)")
        self.pca_normalize.setChecked(True)
        self.pca_normalize.setToolTip(
            "EELS sind Poisson-Zaehldaten -> normalize_poissonian_noise=True ist "
            "die korrekte Gewichtung. Nur abschalten, wenn du weisst, was du tust.")
        fp.addRow(self.pca_normalize)
        self.btn_pca_decomp = QPushButton("PCA-Zerlegung berechnen")
        self.btn_pca_decomp.clicked.connect(self._pca_decompose)
        self.btn_pca_decomp.setToolTip(
            "Berechnet die Komponenten (fuer den Scree-Plot). Rekonstruiert noch "
            "nichts - danach n waehlen und rekonstruieren.")
        fp.addRow(self.btn_pca_decomp)
        self.pca_n = QSpinBox()
        self.pca_n.setRange(1, 512)
        self.pca_n.setValue(8)
        self.pca_n.setEnabled(False)
        self.pca_n.setToolTip(
            "Anzahl behaltener Komponenten. Am Knick des Scree-Plots abschneiden; "
            "fuer Quantifizierung eher grosszuegig (echte Kanten nicht opfern).")
        fp.addRow("Komponenten n", self.pca_n)
        self.btn_pca_recon = QPushButton("Entrauschtes HL rekonstruieren")
        self.btn_pca_recon.clicked.connect(self._pca_reconstruct)
        self.btn_pca_recon.setEnabled(False)
        fp.addRow(self.btn_pca_recon)
        self.lbl_pca = QLabel("PCA: -")
        self.lbl_pca.setWordWrap(True)
        fp.addRow(self.lbl_pca)
        layout.addWidget(g_p)

        layout.addStretch(1)
        return panel

    def _build_plots(self) -> QWidget:
        self.plot_tabs = QTabWidget()
        self.canvas_ll = SpectrumCanvas()
        self.canvas_thickness = MultiMapCanvas()
        self.canvas_deconv = SpectrumCanvas()
        self.canvas_scree = SpectrumCanvas()
        self.canvas_pca = SpectrumCanvas()

        # Bereichsauswahl auf dem LL-Spektrum mit den ZLP-Feldern koppeln
        self.canvas_ll.enable_span(self._on_span_selected)

        self.plot_tabs.addTab(self._with_export(self.canvas_ll), "Low-Loss / ZLP")
        self.plot_tabs.addTab(self._build_thickness_tab(), "Dicke-Map")
        self.plot_tabs.addTab(self._with_export(self.canvas_deconv), "Dekonvolviert")
        self.plot_tabs.addTab(self._with_export(self.canvas_scree), "PCA-Scree")
        self.plot_tabs.addTab(self._with_export(self.canvas_pca), "PCA vs. Roh")
        return self.plot_tabs

    def _build_thickness_tab(self) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.canvas_thickness, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Farbskala:"))
        self.thick_cmap = QComboBox()
        self.thick_cmap.addItems([
            "viridis", "plasma", "inferno", "magma", "cividis",
            "gray", "hot", "afmhot", "turbo", "jet", "coolwarm"])
        self.thick_cmap.currentTextChanged.connect(self._plot_thickness_maps)
        row.addWidget(self.thick_cmap)
        row.addStretch(1)
        btn = QPushButton("Bild exportieren ...")
        btn.clicked.connect(lambda: self._export(self.canvas_thickness))
        row.addWidget(btn)
        from .figure_editor import open_figure_editor
        btn_edit = QPushButton("Bearbeiten & Export ...")
        btn_edit.clicked.connect(lambda: open_figure_editor(self.canvas_thickness, self))
        row.addWidget(btn_edit)
        v.addLayout(row)
        return wrap

    def _with_export(self, canvas: QWidget) -> QWidget:
        from .figure_editor import open_figure_editor
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(canvas, 1)
        row = QHBoxLayout()
        btn = QPushButton("Bild exportieren ...")
        btn.clicked.connect(lambda: self._export(canvas))
        btn_edit = QPushButton("Bearbeiten & Export ...")
        btn_edit.clicked.connect(lambda: open_figure_editor(canvas, self))
        row.addWidget(btn)
        row.addWidget(btn_edit)
        v.addLayout(row)
        return wrap

    # ------------------------------------------------------------------
    # Aktionen
    # ------------------------------------------------------------------
    def _load(self, which: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, f"{which.upper()} laden", settings.last_dir("data"),
            "EELS-Daten (*.dm3 *.dm4 *.hspy *.emd *.msa);;Alle Dateien (*.*)",
        )
        if not path:
            return
        settings.remember_path(path, "data")

        # Velox-EMD (Thermo Fisher): eine Datei enthaelt Low-Loss + Core-Loss +
        # Survey + SI-Region -> in EINEM Schritt laden (egal welcher Knopf).
        from ..core import velox
        if velox.is_velox_emd(path):
            self._load_velox(path)
            return
        if which == "emd":
            self._warn("Das ist keine Velox-EMD mit EELS-Daten. Fuer DM/HSPY "
                       "bitte die Low-Loss-/High-Loss-Knoepfe nutzen.")
            return

        def on_done(signal):
            if which == "ll":
                self.session.signal_ll = signal
                self.session.path_ll = path
                self.lbl_ll.setText(f"Low-Loss: {os.path.basename(path)}\n{signal}")
                self.canvas_ll.plot_signal(signal)
                # Standard-ZLP-Bereich anzeigen
                self.canvas_ll.set_span(self.zlp_start.value(), self.zlp_stop.value())
            else:
                self.session.signal_hl = signal
                self.session.path_hl = path
                self.lbl_hl.setText(f"High-Loss: {os.path.basename(path)}\n{signal}")
            self.session.record(
                "load", f"{'Low-loss' if which == 'll' else 'Core-loss'} "
                f"data loaded", role="low_loss" if which == "ll" else "high_loss",
                file=path, format=os.path.splitext(path)[1].lstrip(".").lower())
            self.log(f"{which.upper()} geladen: {path}")

        self.run_async(pp.load_signal, on_done, f"Lade {which.upper()} ...", path)

    def _load_velox(self, path: str) -> None:
        """Laedt eine Velox-EMD (Dual-EELS + Survey + SI-Region) in einem Schritt."""
        from ..core import velox

        def fn():
            return velox.load_velox_emd(path)

        def on_done(res):
            base = os.path.basename(path)
            loaded = []
            ll, cl = res["low_loss"], res["core_loss"]
            surveys = res.get("surveys") or ([res["survey"]] if res.get("survey") else [])
            combined = res.get("combined")
            extra = res.get("extra") or []
            if ll is not None:
                self.session.signal_ll = ll
                self.session.path_ll = path
                self.lbl_ll.setText(f"Low-Loss: {base}\n{ll}")
                self.canvas_ll.plot_signal(ll)
                self.canvas_ll.set_span(self.zlp_start.value(),
                                        self.zlp_stop.value())
                loaded.append("Low-Loss")
            if cl is not None:
                self.session.signal_hl = cl
                self.session.path_hl = path
                self.lbl_hl.setText(f"High-Loss: {base}\n{cl}")
                loaded.append("High-Loss")
            # Umschaltbare HL-Fenster (primaeres HL + Extras) anbieten.
            self._populate_hl_windows(cl, extra)
            n_surv = 0
            for surv in surveys:
                if surv is None:
                    continue
                name = surv.metadata.General.title or "SI Survey"
                key, i = name, 2
                while key in self.session.reference_images:
                    key, i = f"{name} ({i})", i + 1
                self.session.reference_images[key] = surv
                n_surv += 1
            if n_surv:
                loaded.append(f"{n_surv} HAADF-Bild(er) + SI-Region")
                if callable(self.on_survey_loaded):
                    self.on_survey_loaded()
            if not loaded:
                self._warn("In der EMD-Datei wurden keine EELS-Daten gefunden.")
                return
            from ..core.velox import VELOX_CALIBRATION_KEY
            sig0 = cl if cl is not None else ll
            self.session.record(
                "load", "Velox EMD loaded (dual EELS)", file=path, format="emd",
                same_window_for_low_and_core_loss=bool(combined),
                intensity_calibration=sig0.original_metadata.get_item(
                    VELOX_CALIBRATION_KEY) if sig0 is not None else None)
            note = ""
            if combined:
                note = (" — dasselbe Fenster (ZLP + Kanten) wurde als Low-Loss "
                        "UND High-Loss geladen")
            if extra:
                note += (f"; {len(extra)} weiteres HL-Fenster über 'HL-Fenster:' "
                         "wählbar")
            self.log(f"Velox-EMD geladen ({', '.join(loaded)}){note}: {base}. "
                     "Weiter mit ZLP-Alignment.")

        self.run_async(fn, on_done, "Lade Velox-EMD (EELS + Survey) ...")

    def _populate_hl_windows(self, primary, extra) -> None:
        """HL-Fenster-Auswahl fuellen (primaeres HL + zusaetzliche Fenster).

        ``extra`` ist eine Liste ``(label, signal)``. Sichtbar nur, wenn es mehr
        als ein waehlbares HL-Fenster gibt (z. B. S/Mo-M vs. Mo-L).
        """
        windows = []
        if primary is not None:
            windows.append((primary.metadata.General.title or "High-Loss",
                            primary))
        windows.extend(extra or [])
        self._hl_windows = windows
        self.hl_window_combo.blockSignals(True)
        self.hl_window_combo.clear()
        self.hl_window_combo.addItems([lbl for lbl, _ in windows])
        self.hl_window_combo.blockSignals(False)
        self.hl_window_row.setVisible(len(windows) > 1)

    def _on_hl_window_changed(self, idx: int) -> None:
        wins = getattr(self, "_hl_windows", [])
        if idx < 0 or idx >= len(wins) or not self.session.has_hl:
            return
        label, sig = wins[idx]
        # Kopie -> die gespeicherten Original-Fenster bleiben unveraendert.
        self.session.signal_hl = sig.deepcopy()
        base = os.path.basename(self.session.path_hl or "")
        self.lbl_hl.setText(f"High-Loss: {base}\n{self.session.signal_hl}")
        self.session.record("select_core_loss_window",
                            f"Core-loss window selected: {label}", window=label)
        self.log(f"High-Loss-Fenster gewechselt: {label} "
                 "(ggf. Modell neu erstellen/fitten).")

    def _align_zlp(self) -> None:
        if not self.session.has_ll:
            self._warn("Bitte zuerst ein Low-Loss-Signal laden.")
            return
        start, stop = self.zlp_start.value(), self.zlp_stop.value()

        def fn():
            return pp.align_zlp(
                self.session,
                start=start,
                stop=stop,
                calibrate=self.chk_calibrate.isChecked(),
                also_align_hl=self.chk_also.isChecked(),
                n_iter=self.spin_iter.value(),
            )

        def on_done(_session):
            self.canvas_ll.plot_signal(self.session.signal_ll)
            self.canvas_ll.set_span(start, stop)
            self.log("ZLP-Alignment fertig.")

        self.run_async(fn, on_done, "Richte ZLP aus ...")

    def _estimate_thickness(self) -> None:
        if self.session.signal_zlp is None:
            self._warn("Bitte zuerst den ZLP ausrichten.")
            return
        mfp = self.mfp.value() or None
        density = self.density.value() or None

        def fn():
            return pp.estimate_thickness(
                self.session, mean_free_path=mfp, density=density)

        def on_done(_session):
            self._plot_thickness_maps()
            txt = f"t/lambda: {self.session.results.get('t_lambda_mean'):.4f}"
            if "t_mean_nm" in self.session.results:
                txt += f"   |   t: {self.session.results['t_mean_nm']:.2f} nm"
                if density is not None:
                    txt += "  (mit Winkelkorrektur)"
            self.lbl_t.setText(txt)
            self.plot_tabs.setCurrentWidget(self.plot_tabs.widget(1))
            self.log("Dicke bestimmt.")

        self.run_async(fn, on_done, "Bestimme Dicke ...")

    def _deconvolve(self) -> None:
        if self.session.signal_zlp is None:
            self._warn("Bitte zuerst den ZLP ausrichten.")
            return
        e0, e1 = self.dec_start.value(), self.dec_stop.value()
        add_zlp = self.chk_add_zlp.isChecked()

        def fn():
            return pp.deconvolve(
                self.session, e_start=e0, e_stop=e1, add_zlp=add_zlp)

        def on_done(_session):
            self.canvas_deconv.plot_signal(self.session.deconvolved)
            self.plot_tabs.setCurrentWidget(self.plot_tabs.widget(2))
            self.log("Dekonvolution fertig.")

        self.run_async(fn, on_done, "Fourier-Log-Dekonvolution ...")

    # ------------------------------------------------------------------
    # PCA-Rauschfilter
    # ------------------------------------------------------------------
    def _pca_decompose(self) -> None:
        if not self.session.has_hl:
            self._warn("Bitte zuerst ein High-Loss-Signal laden.")
            return
        normalize = self.pca_normalize.isChecked()

        def fn():
            return pp.pca_decompose(self.session, normalize_poisson=normalize)

        def on_done(_session):
            x, y = pp.pca_scree(self.session)
            # Komponentenzahl begrenzen und Scree zeichnen.
            self.pca_n.setMaximum(int(len(y)))
            if self.pca_n.value() > len(y):
                self.pca_n.setValue(int(len(y)))
            self.pca_n.setEnabled(True)
            self.btn_pca_recon.setEnabled(True)
            self._plot_scree(x, y)
            self.plot_tabs.setCurrentWidget(self.canvas_scree.parentWidget())
            self.lbl_pca.setText(
                f"PCA-Zerlegung fertig ({int(len(y))} Komponenten). "
                "n am Knick waehlen und rekonstruieren.")
            self.log("PCA-Zerlegung fertig - Scree-Plot verfuegbar.")

        self.run_async(fn, on_done, "PCA-Zerlegung ...")

    def _pca_reconstruct(self) -> None:
        if getattr(self.session, "_pca_signal", None) is None:
            self._warn("Bitte zuerst die PCA-Zerlegung berechnen.")
            return
        n = self.pca_n.value()

        def fn():
            return pp.pca_reconstruct(self.session, n)

        def on_done(_session):
            self._plot_pca_compare()
            self.plot_tabs.setCurrentWidget(self.canvas_pca.parentWidget())
            self.lbl_pca.setText(
                f"PCA-HL aktiv (n={n}). Residuum im Reiter 'PCA vs. Roh' "
                "pruefen - dort darf nur Rauschen liegen. Umschalten der Anzeige "
                "ueber Menue 'Ansicht'.")
            if callable(self.on_pca_changed):
                self.on_pca_changed()
            self.log(f"PCA-Rauschfilter: HL aus {n} Komponenten rekonstruiert.")

        self.run_async(fn, on_done, "PCA-Rekonstruktion ...")

    def _plot_scree(self, x, y) -> None:
        self.canvas_scree.plot_xy_multi(
            [(x, y, "erklaerte Varianz")],
            xlabel="Komponente", ylabel="erklaerte Varianz (Anteil)")
        # Log-Skala macht den Knick zwischen Signal und Rauschen sichtbar.
        try:
            self.canvas_scree.ax.set_yscale("log")
            self.canvas_scree.canvas.draw_idle()
        except Exception:
            pass

    def _plot_pca_compare(self) -> None:
        raw = self.session.signal_hl
        pca = self.session.signal_hl_pca
        if raw is None or pca is None:
            return
        # WICHTIG: der Entrausch-Effekt ist NUR pro Pixel sichtbar. Integriert
        # (ueber alle Pixel summiert) mittelt sich das Rauschen weg -> Roh und
        # PCA waeren deckungsgleich. Darum ein einzelnes Pixel (Bildmitte)
        # zeigen: dort ist die Rohkurve verrauscht, die PCA-Kurve glatt und das
        # Residuum = das entfernte Rauschen (muss strukturlos sein).
        idx = None
        raw_px, pca_px = raw, pca
        try:
            nav = raw.axes_manager.navigation_shape  # (x, [y], ...)
            if nav:
                idx = tuple(int(s) // 2 for s in nav)
                raw_px = raw.inav[idx]
                pca_px = pca.inav[idx]
        except Exception:
            idx = None
        tag = f" Pixel {idx}" if idx is not None else ""
        pairs = [(raw_px, f"Roh{tag}"), (pca_px, f"PCA{tag}")]
        try:
            pairs.append((raw_px - pca_px, "Residuum (entferntes Rauschen)"))
        except Exception:
            pass
        self.canvas_pca.plot_compare(pairs)

    def _export(self, canvas) -> None:
        # canvas ist hier der echte Canvas (SpectrumCanvas/ImageCanvas)
        path, _ = QFileDialog.getSaveFileName(
            self, "Bild exportieren", settings.last_dir("export"),
            "PNG (*.png);;PDF (*.pdf);;SVG (*.svg);;TIFF (*.tif)",
        )
        if not path:
            return
        settings.remember_path(path, "export")
        canvas.save_figure(path)
        self.log(f"Bild exportiert: {path}")

    # ------------------------------------------------------------------
    # Bereichs-Synchronisation
    # ------------------------------------------------------------------
    def _plot_thickness_maps(self) -> None:
        """t/lambda und (falls vorhanden) t in nm untereinander darstellen."""
        maps = {}
        if self.session.thickness_tlambda is not None:
            maps["t/lambda"] = self.session.thickness_tlambda
        if self.session.thickness_t is not None:
            maps["t (nm)"] = self.session.thickness_t
        if maps:
            # ncols=1 -> Karten untereinander
            cmap = self.thick_cmap.currentText() if hasattr(self, "thick_cmap") else "viridis"
            self.canvas_thickness.plot_maps(maps, ncols=1, cmap=cmap)

    def _on_span_selected(self, vmin: float, vmax: float) -> None:
        self.zlp_start.blockSignals(True)
        self.zlp_stop.blockSignals(True)
        self.zlp_start.setValue(vmin)
        self.zlp_stop.setValue(vmax)
        self.zlp_start.blockSignals(False)
        self.zlp_stop.blockSignals(False)

    def _sync_span_from_fields(self) -> None:
        if self.session.has_ll:
            self.canvas_ll.set_span(self.zlp_start.value(), self.zlp_stop.value())

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------
    @staticmethod
    def _spin(value, lo, hi, decimals: int = 2) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setDecimals(decimals)
        s.setRange(lo, hi)
        s.setValue(value)
        return s

    def _warn(self, msg: str) -> None:
        QMessageBox.warning(self, "Hinweis", msg)

    def reset(self) -> None:
        """Anzeige komplett freimachen (neue Session)."""
        self.canvas_ll.clear()
        self.canvas_thickness.clear()
        self.canvas_deconv.clear()
        self.canvas_scree.clear()
        self.canvas_pca.clear()
        self.lbl_ll.setText("Low-Loss: -")
        self.lbl_hl.setText("High-Loss: -")
        self.lbl_t.setText("t/lambda: -")
        self.lbl_pca.setText("PCA: -")
        self.pca_n.setEnabled(False)
        self.btn_pca_recon.setEnabled(False)
        self._hl_windows = []
        self.hl_window_combo.blockSignals(True)
        self.hl_window_combo.clear()
        self.hl_window_combo.blockSignals(False)
        self.hl_window_row.setVisible(False)

    def refresh_after_load(self) -> None:
        """Nach dem Laden einer Session die Anzeige aktualisieren."""
        if self.session.has_ll:
            self.lbl_ll.setText(f"Low-Loss: {os.path.basename(self.session.path_ll or '')}")
            self.canvas_ll.plot_signal(self.session.signal_ll)
        if self.session.has_hl:
            self.lbl_hl.setText(f"High-Loss: {os.path.basename(self.session.path_hl or '')}")
        self._plot_thickness_maps()
        if self.session.deconvolved is not None:
            self.canvas_deconv.plot_signal(self.session.deconvolved)
        if self.session.zlp_range:
            self.zlp_start.setValue(self.session.zlp_range[0])
            self.zlp_stop.setValue(self.session.zlp_range[1])
        if self.session.mean_free_path:
            self.mfp.setValue(self.session.mean_free_path)
        if self.session.density:
            self.density.setValue(self.session.density)
        if self.session.deconv_range:
            self.dec_start.setValue(self.session.deconv_range[0])
            self.dec_stop.setValue(self.session.deconv_range[1])
        # PCA-Rauschfilter: entrauschtes HL nach dem Laden wieder anzeigen.
        # Die Zerlegung selbst (_pca_signal) ist transient und nicht persistiert
        # -> zum Aendern von n muss neu zerlegt werden (Rekonstruieren bleibt
        # bis dahin deaktiviert).
        pca_p = self.session.pca_params or {}
        n = pca_p.get("n_components")
        if pca_p.get("normalize_poisson") is not None:
            self.pca_normalize.setChecked(bool(pca_p["normalize_poisson"]))
        if self.session.signal_hl_pca is not None:
            if n:
                self.pca_n.setValue(int(n))
            self._plot_pca_compare()
            self.lbl_pca.setText(
                f"PCA-HL geladen (n={n}). Zum Aendern von n erneut "
                "'PCA-Zerlegung berechnen'.")
        # Dicke-Ergebnis (t/lambda, t) wieder anzeigen
        res = self.session.results
        if "t_lambda_mean" in res:
            txt = f"t/lambda: {res['t_lambda_mean']:.4f}"
            if "t_mean_nm" in res:
                txt += f"   |   t: {res['t_mean_nm']:.2f} nm"
                if self.session.density:
                    txt += "  (mit Winkelkorrektur)"
            self.lbl_t.setText(txt)
