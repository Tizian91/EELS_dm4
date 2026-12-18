"""Tab fuer die EELS-Quantifizierung.

Links die Steuerung (Elemente, Mikroskop-Parameter, Modell, Fit, Ergebnis),
rechts die Karten und eine Fit-Vorschau. Der Karten-Fit laeuft im Hintergrund
mit Fortschrittsanzeige.
"""

from __future__ import annotations

import os
from typing import Callable, Optional

import numpy as np
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import exclusion as excl
from ..core import inspect as insp
from ..core import quantification as qt
from ..core.session import EELSSession
from . import hs_plot, settings
from .layout_helpers import make_split_layout
from .map_display import (
    EXCLUSION_TOOLTIP,
    _tn_meta,
    apply_thickness_norm_display,
    build_thickness_norm_row,
    exclusion_note,
    thickness_norm_note,
)
from .mpl_canvas import ImageCanvas, MultiMapCanvas, SpectrumCanvas
from .ratio_panel import RatioPanel


class QuantTab(QWidget):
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
        self.is_busy = lambda: False  # vom Hauptfenster gesetzt
        self._switching_model = False  # verhindert rekursive Modell-Signale
        self._last_map_kind = "at%"
        self._fit_queue = []  # Fit-Warteschlange: Liste von Konfig-Dicts
        # Vom Hauptfenster gesetzt: nach Ende der Warteschlange (ROI-Reiter
        # und Kombinieren auffrischen).
        self.on_queue_done = None

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_plots(), init_left=370))
        # Pristine-Zustand der Karten-Anzeige-Widgets (Farbskala, Maske,
        # Glättung, …) - Fallback fuer Modelle ohne eigene Anzeige-Einstellungen,
        # damit beim Wechsel NICHT die Einstellung des vorherigen Modells haengen
        # bleibt (die Anzeige ist pro Modell gebunden, s. _capture/_apply_display).
        self._default_display = self._capture_display()
        self._connect_template_watch()

    # ------------------------------------------------------------------
    # Steuerung
    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # 0. Modell-Management
        g_mod = QGroupBox("Modelle")
        mod_v = QVBoxLayout(g_mod)
        mod_row = QHBoxLayout()
        mod_row.addWidget(QLabel("Aktives Modell:"))
        self.model_combo = QComboBox()
        self.model_combo.setToolTip(
            "Wechselt zwischen den Quantifizierungsmodellen. Jedes Modell hat\n"
            "eigene Elemente, Fit-Parameter, Kalibrierung und Ergebnis-Karten.\n"
            "Beispiel: 'Mo+S' und 'Mo+N' als separate Modelle.")
        self.model_combo.currentIndexChanged.connect(self._on_model_selected)
        mod_row.addWidget(self.model_combo, 1)
        btn_model_new = QPushButton("+ Neu")
        btn_model_new.setToolTip("Neues Modell anlegen (leere Parametersaetze).")
        btn_model_new.clicked.connect(self._new_model)
        mod_row.addWidget(btn_model_new)
        btn_model_rename = QPushButton("Umbenennen")
        btn_model_rename.setToolTip("Aktuelles Modell umbenennen.")
        btn_model_rename.clicked.connect(self._rename_model)
        mod_row.addWidget(btn_model_rename)
        btn_model_del = QPushButton("Löschen")
        btn_model_del.setToolTip("Aktuelles Modell loeschen (nicht rueckgaengig).")
        btn_model_del.clicked.connect(self._delete_model)
        mod_row.addWidget(btn_model_del)
        mod_v.addLayout(mod_row)
        tpl_row = QHBoxLayout()
        btn_tpl_save = QPushButton("Vorlage speichern …")
        btn_tpl_save.setToolTip(
            "Fit-Einstellungen dieses Modells (Elemente, GOS, Bereiche, Low-Loss,\n"
            "Feinstruktur, Kalibrierung, Fit-Signal, Mikroskop-Werte) als Datei\n"
            "speichern - um sie fuer andere Proben identisch wiederzuverwenden.\n"
            "Daten, Karten und Anzeige-Einstellungen gehoeren nicht dazu.")
        btn_tpl_save.clicked.connect(self._save_template)
        tpl_row.addWidget(btn_tpl_save)
        btn_tpl_load = QPushButton("Vorlage laden …")
        btn_tpl_load.setToolTip(
            "Modell-Vorlage laden. Hat das aktive Modell schon Ergebnisse, wird\n"
            "ein neues Modell mit dem Namen der Vorlage angelegt. Danach 'Modell\n"
            "erstellen' und fitten.")
        btn_tpl_load.clicked.connect(self._load_template)
        tpl_row.addWidget(btn_tpl_load)
        tpl_row.addStretch(1)
        mod_v.addLayout(tpl_row)
        self.lbl_template = QLabel("Vorlage: keine")
        self.lbl_template.setWordWrap(True)
        self.lbl_template.setToolTip(
            "Fingerabdruck = Kennung der Modell-Einstellungen. Gleicher\n"
            "Fingerabdruck = nachweislich dasselbe Modell. Wird beim\n"
            "'Modell erstellen' ins Protokoll geschrieben.")
        mod_v.addWidget(self.lbl_template)
        layout.addWidget(g_mod)

        # 1. Elemente
        g_el = QGroupBox("1. Elemente")
        f1 = QFormLayout(g_el)
        self.elements_edit = QLineEdit("N, Mo, S")
        self.elements_edit.setToolTip("Elementsymbole, durch Komma getrennt.")
        self.elements_edit.editingFinished.connect(self._apply_edges)
        f1.addRow("Elemente", self.elements_edit)
        self.fit_only_edit = QLineEdit("")
        self.fit_only_edit.setPlaceholderText("z. B. C")
        self.fit_only_edit.setToolTip(
            "Elemente, die nur zur Verbesserung des Fits mitmodelliert werden "
            "(z. B. C-Kontamination bei ~284 eV), aber NICHT in die "
            "Atomprozent eingehen. In den Roh-Intensitaets-Karten erscheinen "
            "sie weiterhin.")
        self.fit_only_edit.editingFinished.connect(self._apply_edges)
        f1.addRow("Nur zum Fit (nicht in at%)", self.fit_only_edit)
        self.chk_edges = QCheckBox("Kantenpositionen in Spektren zeigen")
        self.chk_edges.setToolTip("Blendet die Onset-Energien der Elemente als "
                                  "gestrichelte Linien ein - zum Abgleich der "
                                  "Elemente und zur Beurteilung der Modellguete.")
        self.chk_edges.stateChanged.connect(self._apply_edges)
        f1.addRow(self.chk_edges)
        self.chk_all_sub = QCheckBox("… auch alle Unterkanten (z. B. Mo-M3/M2)")
        self.chk_all_sub.setToolTip(
            "Zeigt zusaetzlich die minoren Unterschalen jedes Elements. Hilft, "
            "ueberlappende Kanten zu erkennen - z. B. dass ein Buckel bei ~395 eV "
            "die Mo-M3-Kante ist und nicht N-K (401 eV).")
        self.chk_all_sub.stateChanged.connect(self._apply_edges)
        f1.addRow(self.chk_all_sub)
        layout.addWidget(g_el)

        # 2. Mikroskop-Parameter
        g_mp = QGroupBox("2. Mikroskop-Parameter")
        f2 = QFormLayout(g_mp)
        self.beam = self._spin(0.0, 0, 1000, 1)
        self.conv = self._spin(0.0, 0, 200, 1)
        self.coll = self._spin(0.0, 0, 200, 1)
        for s in (self.beam, self.conv, self.coll):
            s.setSpecialValueText("(aus Metadaten)")
        f2.addRow("Strahlenergie (keV)", self.beam)
        f2.addRow("Konvergenzwinkel (mrad)", self.conv)
        f2.addRow("Kollektionswinkel (mrad)", self.coll)
        btn_read = QPushButton("Werte aus Metadaten lesen")
        btn_read.clicked.connect(self._read_microscope_params)
        f2.addRow(btn_read)
        layout.addWidget(g_mp)

        # 3. Modell
        g_md = QGroupBox("3. Modell")
        f3 = QFormLayout(g_md)
        self.gos = QComboBox()
        self.gos.addItems(["dft", "hydrogenic", "dirac", "Hartree-Slater"])
        self.gos.setToolTip("dft: genau (lokal vorhanden). hydrogenic: schnell, "
                            "ohne Download. dirac: relativistisch.")
        self.chk_lowloss = QCheckBox("Low-Loss einbinden (Mehrfachstreuung)")
        self.chk_lowloss.setChecked(True)
        self.chk_fine = QCheckBox("Feinstruktur (langsam!)")
        self.chk_fine.setChecked(False)
        self.chk_fine.setToolTip("Stark verlangsamt (ca. 17x). Fuer at%-Karten "
                                 "nicht noetig - nur fuer ELNES-Form/Einzelpixel.")
        self.chk_pre_bg = QCheckBox("Kanten vor dem Bereich → Untergrund")
        self.chk_pre_bg.setChecked(True)
        self.chk_pre_bg.setToolTip(
            "Kanten, deren Onset VOR dem Beginn des Fit-Bereichs (Automatik) "
            "bzw. vor dem Ende des Background-Bereichs (explizit) liegt - z. B. "
            "Mo-M4,5 (227 eV) bei einem Fit ab 360 eV -, bleiben aus: ihr "
            "Ausläufer steckt im Power-Law. Die gemeinsame Intensität des "
            "Elements trägt dann seine nächste Kante (Mo-M3).\n"
            "Ohne diese Option sind Ausläufer und Power-Law kaum trennbar "
            "(maxfev, keine Kovarianz) bzw. doppelt gezählt.\n"
            "Gilt auch für ROI-Fit, ELNES und ROI-Pixelkarte.")
        self.chk_free_onsets = QCheckBox("Kantenenergien kalibrieren")
        self.chk_free_onsets.setChecked(False)
        self.chk_free_onsets.setToolTip(
            "Bestimmt den Onset je Element per Grid-Scan (Onset auf ein Raster "
            "±δ legen, Rest fitten, bestes Residuum) auf dem gemittelten "
            "Spektrum und fixiert ihn dann. Nuetzlich bei ungenauer Energie-"
            "kalibrierung (z. B. S-Kante erscheint trotz ZLP-Korrektur zu frueh). "
            "Zuverlaessiger als ein freier Gradienten-Fit, der den Onset nicht "
            "bewegt.")
        onset_row = QHBoxLayout()
        onset_row.addWidget(self.chk_free_onsets)
        self.spin_onset_delta = QDoubleSpinBox()
        # 0 = aus (Tabellenwerte). Haken und Wert sind gekoppelt: Haken weg ->
        # 0 ("aus"), Wert auf 0 -> Haken weg; Haken an -> letzter Wert (>0).
        self.spin_onset_delta.setRange(0.0, 20.0)
        self.spin_onset_delta.setDecimals(1)
        self.spin_onset_delta.setSingleStep(0.5)
        self.spin_onset_delta.setSpecialValueText("aus")
        self.spin_onset_delta.setSuffix(" eV")
        self.spin_onset_delta.setValue(0.0)
        self.spin_onset_delta.setEnabled(False)
        self.spin_onset_delta.setToolTip(
            "Maximale Verschiebung ±δ eV von der Datenbank-Energie. "
            "0 = aus (Tabellenwerte).")
        self._last_onset_delta = 3.0
        self.chk_free_onsets.stateChanged.connect(self._on_onset_check)
        self.spin_onset_delta.valueChanged.connect(self._on_onset_delta)
        onset_row.addWidget(self.spin_onset_delta)
        onset_row.addStretch(1)
        # MLLS-Referenzspektrum (core/mlls.py)
        self._mlls_ref = None
        self.chk_mlls = QCheckBox("Referenzspektrum (MLLS) statt GOS")
        self.chk_mlls.setToolTip(
            "Ersetzt die GOS-Kanten der Referenz-Elemente (z. B. Mo, S) durch das "
            "gemessene Spektrum einer Referenzprobe OHNE das gesuchte Element "
            "(z. B. N0). Die Referenz bringt die Mo-M-Weisslinien mit, die das GOS "
            "nicht kennt - sonst landet ihr Rest in der N-K-Kante (Schein-N).\n"
            "Elemente der Referenz bleiben im Elementfeld stehen; ihre at% "
            "ergeben sich aus Skalierung x GOS-Intensitaet der Referenz.\n"
            "Nur im Automatik-Modus. Fit: einfacher Fit statt smart_fit.")
        self.chk_mlls.setEnabled(False)
        btn_mlls_make = QPushButton("Aus Session erzeugen …")
        btn_mlls_make.setToolTip(
            "Referenz aus einer gespeicherten Session (z. B. N0) erzeugen: "
            "ganzes Bild gemittelt, mit den GOS-/Fit-Einstellungen dieses Reiters.")
        btn_mlls_make.clicked.connect(lambda: self._mlls_make())
        btn_mlls_load = QPushButton("Laden …")
        btn_mlls_load.setToolTip(
            "Fertige Referenzdatei (.hspy) laden, die vorher mit 'Exportieren …' "
            "gespeichert wurde. Fuer einen Session-ORDNER (z. B. N0) stattdessen "
            "'Aus Session erzeugen …' verwenden.")
        btn_mlls_load.clicked.connect(self._mlls_load)
        btn_mlls_export = QPushButton("Exportieren …")
        btn_mlls_export.clicked.connect(self._mlls_export)
        self.btn_mlls_scan = QPushButton("δ-Scan …")
        self.btn_mlls_scan.setToolTip(
            "Wie stark haengt das Ergebnis vom Energie-Versatz δ der Referenz ab? "
            "Fittet das Mittelspektrum fuer eine Reihe fester δ (χ² + at%) und "
            "bestimmt unabhaengige δ-Anker aus Kantenflanken (z. B. Mo-M3 "
            "389-396 eV). Danach δ fest vorgeben statt frei fitten.")
        self.btn_mlls_scan.clicked.connect(self._mlls_scan)
        self.btn_mlls_scan.setEnabled(False)
        mlls_row = QHBoxLayout()
        mlls_row.addWidget(self.chk_mlls)
        mlls_row.addWidget(btn_mlls_make)
        mlls_row.addWidget(btn_mlls_load)
        mlls_row.addWidget(btn_mlls_export)
        mlls_row.addWidget(self.btn_mlls_scan)
        mlls_row.addStretch(1)
        self.lbl_mlls = QLabel("Referenz: keine")
        self.lbl_mlls.setWordWrap(True)
        # Bereichs-Modus
        self.mode = QComboBox()
        self.mode.addItems([
            "Automatisch (smart_fit)",
            "Explizit (Background + Kanten getrennt)",
        ])
        self.mode.currentIndexChanged.connect(self._update_mode_visibility)

        # Auto-Modus: ein Feld
        self.fit_ranges = QLineEdit("")
        self.fit_ranges.setPlaceholderText("ganzer Bereich")
        self.fit_ranges.setToolTip(
            "Fit-Bereiche in eV, mehrere durch Komma getrennt, z. B.\n"
            "  300-360, 1550-1750\n"
            "Leer = ganzer Bereich. smart_fit nimmt den Teil vor der ersten "
            "Kante automatisch als Untergrund.")
        # Explizit-Modus: zwei Felder
        self.bg_range = QLineEdit("")
        self.bg_range.setPlaceholderText("z. B. 120-150 (Vorkanten-Fenster)")
        self.bg_range.setToolTip("Ein Bereich, aus dem der PowerLaw-Untergrund "
                                 "berechnet wird (vor der ersten Kante).")
        self.edge_ranges = QLineEdit("")
        self.edge_ranges.setPlaceholderText("z. B. 150-280, 380-520")
        self.edge_ranges.setToolTip("Bereiche fuer die Kanten/Quantifizierung.")

        f3.addRow("GOS", self.gos)
        f3.addRow(self.chk_lowloss)
        f3.addRow(self.chk_fine)
        f3.addRow(self.chk_pre_bg)
        f3.addRow(onset_row)
        f3.addRow(mlls_row)
        f3.addRow(self.lbl_mlls)
        f3.addRow("Bereichs-Modus", self.mode)
        self.row_auto = (QLabel("Fit-Bereiche (eV)"), self.fit_ranges)
        self.row_bg = (QLabel("Background-Bereich (eV)"), self.bg_range)
        self.row_edges = (QLabel("Kanten-Bereiche (eV)"), self.edge_ranges)
        f3.addRow(self.row_auto[0], self.row_auto[1])
        f3.addRow(self.row_bg[0], self.row_bg[1])
        f3.addRow(self.row_edges[0], self.row_edges[1])
        self.fit_source = QComboBox()
        self.fit_source.addItems(["Roh", "PCA-entrauscht"])
        self.fit_source.setToolTip(
            "Auf welchem Signal das Modell FITTET:\n"
            "  Roh - das rohe High-Loss (Standard, empfohlen fuer at%).\n"
            "  PCA-entrauscht - das PCA-Signal (umstritten fuer Quant: kann "
            "schwache Kanten wegdruecken; Fehlerbalken werden dann zu klein).\n"
            "Nur aktiv, wenn ein PCA-Signal vorliegt.")
        f3.addRow("Fit-Signal", self.fit_source)
        btn_model = QPushButton("Modell erstellen")
        btn_model.clicked.connect(self._build_model)
        f3.addRow(btn_model)
        layout.addWidget(g_md)

        # 4. Fit
        g_fit = QGroupBox("4. Fit")
        f4 = QVBoxLayout(g_fit)
        self.method = QComboBox()
        self.method.addItems(["smart (robust)", "fast (schnell)"])
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("Methode:"))
        mrow.addWidget(self.method)
        f4.addLayout(mrow)
        self.rb_map = QRadioButton("Ganze Karte (multifit)")
        self.rb_pixel = QRadioButton("Nur aktuelles Pixel (Vorschau)")
        self.rb_map.setChecked(True)
        f4.addWidget(self.rb_map)
        f4.addWidget(self.rb_pixel)
        self.lbl_estimate = QLabel("")
        self.lbl_estimate.setWordWrap(True)
        f4.addWidget(self.lbl_estimate)
        btn_bg = QPushButton("Untergrund prüfen (aktuelles Pixel)")
        btn_bg.setToolTip(
            "Power-Law-Untergrund am aktuellen Pixel prüfen - OHNE das Modell "
            "zu verändern (auch vor 'Modell erstellen' möglich).\n"
            "Fenster: expliziter Modus = eingetragener Background-Bereich; "
            "sonst Anfang des Fit-Bereichs bis 2 eV vor die erste Kante.\n"
            "Zeigt Daten, Fenster, extrapolierten Untergrund (gestrichelt) und "
            "Daten − Untergrund; vor der Kante sollte die Differenz um 0 "
            "liegen. Exponent r typisch ≈ 2–5.\n"
            "Aktuelles Pixel = zuletzt im Pixel-Inspektor angeklickt bzw. das "
            "der Einzelpixel-Vorschau.")
        btn_bg.clicked.connect(self._fit_background)
        f4.addWidget(btn_bg)
        fitrow = QHBoxLayout()
        btn_fit = QPushButton("Fit starten (jetzt)")
        btn_fit.setToolTip("Fittet SOFORT: die ganze Karte oder - im Vorschau-"
                           "Modus - nur das aktuelle Pixel (je nach Auswahl oben).")
        btn_fit.clicked.connect(self._fit)
        fitrow.addWidget(btn_fit)
        self.btn_q_add = QPushButton("+ Zur Warteschlange")
        self.btn_q_add.setToolTip(
            "Friert die AKTUELLEN Einstellungen als eigenes Modell ein und stellt "
            "sie in die Fit-Warteschlange. Der Fit-Modus (ganze Karte / nur Pixel) "
            "wird mit übernommen. Gefittet wird erst mit '▶ Warteschlange fitten' - "
            "ideal für Übernacht-Batches.")
        self.btn_q_add.clicked.connect(self._add_to_queue)
        fitrow.addWidget(self.btn_q_add)
        f4.addLayout(fitrow)
        self.btn_q_roi = QPushButton("+ ROI-Pixelkarten zur Warteschlange …")
        self.btn_q_roi.setToolTip(
            "Statt der ganzen Karte nur gewählte ROIs pixelweise fitten - mit den\n"
            "aktuellen Einstellungen des aktiven Modells (eingefroren). Ergebnis\n"
            "erscheint im ROI-Reiter als Pixelkarte ROI × Modell. Ideal für\n"
            "teure Fits (z. B. Feinstruktur) nur an einer Pore - über Nacht.\n"
            "Auch direkt im ROI-Reiter: „+ Warteschlange“ neben „ROI-Karte fitten“.")
        self.btn_q_roi.clicked.connect(self._add_roi_maps_to_queue)
        f4.addWidget(self.btn_q_roi)
        self.chk_queue_pca = QCheckBox("Warteschlange: auch PCA-Zwilling einreihen")
        self.chk_queue_pca.setToolTip(
            "Beim '+ Zur Warteschlange' zusätzlich einen PCA-Zwilling "
            "'<Name> (PCA)' mit einreihen - er wird direkt nach dem Roh-Modell "
            "auf dem PCA-Signal gefittet. Nur mit vorhandenem PCA-Signal und "
            "Fit-Signal 'Roh' wirksam.")
        f4.addWidget(self.chk_queue_pca)
        self.btn_pca_twin = QPushButton("→ auf PCA wiederholen (Zwilling fitten)")
        self.btn_pca_twin.setToolTip(
            "Legt ein zweites Modell '<Name> (PCA)' mit denselben Einstellungen "
            "an, fittet es auf dem PCA-entrauschten Signal und rechnet die Karten. "
            "So vergleichst du Roh- und PCA-Ergebnis. Kostet einen zweiten "
            "Karten-Fit. Nur aktiv, wenn ein PCA-Signal vorliegt.")
        self.btn_pca_twin.clicked.connect(lambda: self._run_pca_twin())
        f4.addWidget(self.btn_pca_twin)
        btn_plot = QPushButton("Fit interaktiv anzeigen (HyperSpy)")
        btn_plot.setToolTip("Oeffnet HyperSpys interaktiven Navigator: 2D-Karte "
                            "+ Daten, Modell und (optional) Komponenten/Residuum "
                            "pro Pixel.")
        btn_plot.clicked.connect(self._open_interactive_plot)
        f4.addWidget(btn_plot)
        btn_edges = QPushButton("Kanten zeigen (Untergrund abgezogen)")
        btn_edges.setToolTip(
            "SUMME über ALLE Pixel: ein Power-Law auf das Summenspektrum, "
            "abgezogen von Summen-Daten und summiertem Modell → Netto-"
            "Kantensignal + Kanten-Modell.\nSinnvoll nach dem Fit der GANZEN "
            "Karte - ungefittete Pixel tragen nur Startwerte bei.\nFür ein "
            "einzelnes Pixel: 'Untergrund prüfen' bzw. 'Fit interaktiv "
            "anzeigen'.")
        btn_edges.clicked.connect(self._show_edges)
        f4.addWidget(btn_edges)
        prow = QHBoxLayout()
        self.chk_components = QCheckBox("Komponenten")
        self.chk_components.setToolTip("Jede Kante als eigene Linie (kann bei "
                                       "vielen Kanten unuebersichtlich werden).")
        self.chk_residual = QCheckBox("Residuum")
        self.chk_residual.setChecked(True)
        self.chk_residual.setToolTip("Daten - Modell. Sollte fuer einen guten "
                                     "Fit flach um Null liegen.")
        prow.addWidget(QLabel("Anzeige:"))
        prow.addWidget(self.chk_components)
        prow.addWidget(self.chk_residual)
        prow.addStretch(1)
        f4.addLayout(prow)

        # Fit-Warteschlange (Übernacht): mehrere Modelle nacheinander fitten.
        f4.addWidget(QLabel("Warteschlange (Übernacht):"))
        self.queue_list = QListWidget()
        self.queue_list.setToolTip(
            "Ueber '+ Zur Warteschlange' eingereihte Modelle. Werden nacheinander "
            "automatisch gefittet (ganze Karte + Karten). Seriell - fuer "
            "Uebernacht-Laeufe.")
        self.queue_list.setMaximumHeight(100)
        f4.addWidget(self.queue_list)
        qrow = QHBoxLayout()
        btn_q_del = QPushButton("Entfernen")
        btn_q_del.setToolTip("Markierten Eintrag aus der Warteschlange entfernen.")
        btn_q_del.clicked.connect(self._remove_from_queue)
        qrow.addWidget(btn_q_del)
        btn_q_clear = QPushButton("Leeren")
        btn_q_clear.clicked.connect(self._clear_queue)
        qrow.addWidget(btn_q_clear)
        qrow.addStretch(1)
        f4.addLayout(qrow)
        self.btn_q_run = QPushButton("▶ Warteschlange fitten (alle)")
        self.btn_q_run.setToolTip(
            "Fittet alle Modelle der Warteschlange nacheinander. Fehler bei einem "
            "Modell stoppen die anderen NICHT. Mit 'Abbrechen' stoppbar - bereits "
            "fertige Modelle bleiben erhalten.")
        self.btn_q_run.clicked.connect(self._run_queue)
        f4.addWidget(self.btn_q_run)
        layout.addWidget(g_fit)

        # 5. Ergebnis
        g_res = QGroupBox("5. Ergebnis-Karten")
        f5 = QVBoxLayout(g_res)
        self.rb_atpct = QRadioButton("Atomprozent (at%)")
        self.rb_inten = QRadioButton("Roh-Intensitaet")
        self.rb_unc = QRadioButton("Unsicherheit σ(at%)")
        self.rb_unc.setToolTip("Fehlerkarte der at% aus der Fit-Standardabweichung "
                               "der Kanten-Intensitaeten (Fehlerfortpflanzung).")
        self.rb_atpct.setChecked(True)
        f5.addWidget(self.rb_atpct)
        f5.addWidget(self.rb_inten)
        f5.addWidget(self.rb_unc)
        btn_maps = QPushButton("Karten berechnen")
        btn_maps.clicked.connect(self._compute_maps)
        f5.addWidget(btn_maps)
        self.lbl_res = QLabel("-")
        self.lbl_res.setWordWrap(True)
        f5.addWidget(self.lbl_res)
        layout.addWidget(g_res)

        # 6. Kalibrierung (optional) - Standard/EDX-Referenz -> k-Faktoren
        g_cal = QGroupBox("6. Kalibrierung (optional)")
        fc = QVBoxLayout(g_cal)
        frow = QFormLayout()
        self.ref_edit = QLineEdit("")
        self.ref_edit.setPlaceholderText("z. B. Mo=33.3, S=66.7  oder EDX-at%")
        self.ref_edit.setToolTip(
            "Referenz-Zusammensetzung (at%) der KALIBRIER-Probe: das ideale "
            "Verhaeltnis (nur wenn die Probe wirklich stoechiometrisch ist) "
            "ODER EDX-Werte. Daraus werden relative Sensitivitaets-(k-)Faktoren "
            "bestimmt, die den Mo-M-Kanten-Bias herausrechnen.\n"
            "Nur das VERHAELTNIS der Elemente zaehlt - keine Normierung auf 100 "
            "noetig (EDX-Werte mit C/Si etc. koennen unnormiert bleiben). "
            "Elemente, die nicht im EELS-Modell stehen, werden ignoriert.")
        frow.addRow("Referenz-at%", self.ref_edit)
        fc.addLayout(frow)
        self.chk_cal_mask = QCheckBox("Vakuum-Maske bei Mittelung nutzen")
        self.chk_cal_mask.setChecked(True)
        self.chk_cal_mask.setToolTip("Schwache Pixel bei der Mittelwert-Bildung "
                                     "der Intensitaeten ausblenden (wie in der "
                                     "Kartendarstellung).")
        fc.addWidget(self.chk_cal_mask)
        btn_k = QPushButton("k-Faktoren aus aktueller Karte bestimmen")
        btn_k.clicked.connect(self._compute_calibration)
        fc.addWidget(btn_k)
        self.lbl_k = QLabel("k-Faktoren: -")
        self.lbl_k.setWordWrap(True)
        fc.addWidget(self.lbl_k)
        self.chk_cal_apply = QCheckBox("Kalibrierung auf at%-Karten anwenden")
        self.chk_cal_apply.setToolTip("Wendet die k-Faktoren bei 'Karten "
                                      "berechnen' (at%) an. Kein Neu-Fit noetig.")
        self.chk_cal_apply.stateChanged.connect(self._on_cal_apply_changed)
        fc.addWidget(self.chk_cal_apply)
        krow = QHBoxLayout()
        btn_ksave = QPushButton("k speichern …")
        btn_ksave.setToolTip("k-Faktoren als JSON sichern - z. B. an N0 bestimmt, "
                             "um sie auf N50 zu uebertragen (Transfer).")
        btn_ksave.clicked.connect(self._save_k)
        btn_kload = QPushButton("k laden …")
        btn_kload.setToolTip("Zuvor gesicherte k-Faktoren laden (Transfer auf "
                             "eine andere Probe/Session).")
        btn_kload.clicked.connect(self._load_k)
        krow.addWidget(btn_ksave)
        krow.addWidget(btn_kload)
        fc.addLayout(krow)
        layout.addWidget(g_cal)

        layout.addStretch(1)
        self._update_mode_visibility()  # jetzt existieren alle Widgets
        return panel

    def _build_plots(self) -> QWidget:
        self.plot_tabs = QTabWidget()
        self.canvas_maps = MultiMapCanvas()
        self.canvas_preview = SpectrumCanvas()
        self.canvas_ranges = SpectrumCanvas()
        self.canvas_ranges.enable_multispan(self._on_spans_changed)

        # Karten-Tab mit Darstellungs- und Exportknoepfen
        maps_wrap = QWidget()
        v = QVBoxLayout(maps_wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.canvas_maps, 1)

        disp = QHBoxLayout()
        disp.addWidget(QLabel("Farbskala:"))
        self.cmap_combo = QComboBox()
        self.cmap_combo.addItems([
            "viridis", "plasma", "inferno", "magma", "cividis",
            "gray", "hot", "afmhot", "turbo", "jet", "coolwarm"])
        self.cmap_combo.currentTextChanged.connect(self._replot_maps)
        disp.addWidget(self.cmap_combo)
        self.chk_shared = QCheckBox("Gemeinsame Farbskala (alle Elemente)")
        self.chk_shared.setToolTip("Ein gemeinsames Minimum/Maximum ueber alle "
                                   "Elementkarten -> direkt vergleichbar.")
        self.chk_shared.stateChanged.connect(self._replot_maps)
        disp.addWidget(self.chk_shared)
        disp.addWidget(QLabel("Spalten:"))
        self.spin_cols = QSpinBox()
        self.spin_cols.setRange(0, 8)
        self.spin_cols.setValue(0)
        self.spin_cols.setSpecialValueText("auto")
        self.spin_cols.setToolTip("0 = automatisch. Weniger Spalten -> groessere "
                                  "Karten (scrollbar).")
        self.spin_cols.valueChanged.connect(self._replot_maps)
        disp.addWidget(self.spin_cols)
        disp.addStretch(1)
        v.addLayout(disp)

        # Element-Auswahl: welche Karten anzeigen / (bei at%) einbeziehen.
        elemrow = QHBoxLayout()
        elemrow.addWidget(QLabel("Elemente:"))
        self._elem_check_host = QHBoxLayout()
        elemrow.addLayout(self._elem_check_host)
        self.elem_checks = {}
        self.chk_renorm = QCheckBox("at% auf Auswahl normieren")
        self.chk_renorm.setChecked(True)
        self.chk_renorm.setToolTip(
            "Bei at% die sichtbaren Elemente pixelweise neu auf 100 % normieren "
            "(z. B. Mo:S ohne N). Reine Anzeige - identisch zu einer "
            "Neuberechnung nur ueber diese Elemente, KEIN Neu-Fit noetig.")
        self.chk_renorm.stateChanged.connect(self._replot_maps)
        elemrow.addWidget(self.chk_renorm)
        elemrow.addStretch(1)
        v.addLayout(elemrow)

        # Zweite Reihe: Kontrast, Maske, Massstab
        disp2 = QHBoxLayout()
        self.chk_percentile = QCheckBox("Kontrast 2-98%")
        self.chk_percentile.setToolTip("Farbskala auf das 2.-98. Perzentil "
                                       "clippen (robust gegen Ausreisser).")
        self.chk_percentile.stateChanged.connect(self._replot_maps)
        disp2.addWidget(self.chk_percentile)
        self.chk_mask = QCheckBox("Vakuum maskieren")
        self.chk_mask.setToolTip("Pixel mit geringem Gesamtsignal ausblenden.")
        self.chk_mask.stateChanged.connect(self._replot_maps)
        disp2.addWidget(self.chk_mask)
        disp2.addWidget(QLabel("Schwelle %:"))
        self.spin_mask = QSpinBox()
        self.spin_mask.setRange(0, 95)
        self.spin_mask.setValue(10)
        self.spin_mask.valueChanged.connect(self._replot_maps)
        disp2.addWidget(self.spin_mask)
        self.chk_scalebar = QCheckBox("Massstab")
        self.chk_scalebar.setToolTip("Massstabsbalken aus den Bildkalibrierungs-"
                                     "daten (nm/um).")
        self.chk_scalebar.stateChanged.connect(self._replot_maps)
        disp2.addWidget(self.chk_scalebar)
        self.chk_zero = QCheckBox("Nullpunkt (0) fixieren")
        self.chk_zero.setToolTip("Farbskala bei 0 beginnen; negative Pixel = "
                                 "dunkelster Wert. Aendert nur die Anzeige, "
                                 "nicht die Daten/Mittelwerte.")
        self.chk_zero.stateChanged.connect(self._replot_maps)
        disp2.addWidget(self.chk_zero)
        self.chk_smooth = QCheckBox("Glätten")
        self.chk_smooth.setToolTip(
            "Reine ANZEIGE-Glättung (NaN-sichere Box, volle Aufloesung) - der "
            "PCA-Rauschreduktion nachempfunden. Mittelwerte/CSV/gespeicherte "
            "Daten bleiben ROH. Nutzen: eine Roh-Karte gleich stark glaetten wie "
            "PCA entrauscht und beide via 'Dicke-Korrelation' vergleichen "
            "(gleiches r = echte Physik, staerkeres r bei PCA = Artefakt).")
        self.chk_smooth.stateChanged.connect(self._replot_maps)
        disp2.addWidget(self.chk_smooth)
        self.spin_smooth = QSpinBox()
        self.spin_smooth.setRange(2, 15)
        self.spin_smooth.setValue(3)
        self.spin_smooth.setPrefix("n=")
        self.spin_smooth.setToolTip("Fenstergroesse n×n der Box-Glättung.")
        self.spin_smooth.valueChanged.connect(self._replot_maps)
        disp2.addWidget(self.spin_smooth)
        disp2.addStretch(1)
        v.addLayout(disp2)

        # Dicken-Normierung (nur Intensitaetskarten, reine Anzeige)
        self._tn_info = None
        trow, self.thick_combo, self.spin_tmin = build_thickness_norm_row(
            self._replot_maps)
        v.addLayout(trow)

        # Dritte Reihe: RGB-Komposit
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
        btn_single.clicked.connect(self._replot_maps)
        rgbrow.addWidget(btn_single)
        rgbrow.addStretch(1)
        v.addLayout(rgbrow)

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
                           "Zeile 0 oben) plus eine summary.csv mit Statistik je Element "
                           "(Mittel/Median, bei aktiver Maske auch maskiert).")
        btn_csv.clicked.connect(self._export_csv)
        row.addWidget(btn_csv)
        btn_corr = QPushButton("Dicke-Korrelation ...")
        btn_corr.setToolTip(
            "Diagnose: Streudiagramm + Pearson-r jeder ANGEZEIGTEN Karte gegen "
            "die Dickenkarte (t/lambda). Zeigt, ob eine at%-Karte - besonders "
            "eine auf PCA-Daten gefittete - ein dickenkorreliertes Muster traegt "
            "(|r| gross = systematischer Dickeneinfluss, nicht zwingend Chemie). "
            "Nutzt die aktive Vakuum-Maske.")
        btn_corr.clicked.connect(self._open_correlation)
        row.addWidget(btn_corr)
        btn_win = QPushButton("Fensterkarte …")
        btn_win.setToolTip(
            "Klassische Zwei-Fenster-Karte OHNE Modell-Fit: Power-Law im "
            "Vorkanten-Fenster abziehen, Integrations-Fenster aufsummieren. "
            "Schnelle Gegenprobe - warnt, wenn weitere Kanten in den Fenstern "
            "liegen (z. B. Mo-M2,3 unter N-K).")
        btn_win.clicked.connect(self._open_window_map)
        row.addWidget(btn_win)
        btn_excl = QPushButton("Pixel ausschließen …")
        btn_excl.setToolTip(EXCLUSION_TOOLTIP)
        btn_excl.clicked.connect(
            lambda: self.open_exclusion() if getattr(
                self, "open_exclusion", None) else None)
        row.addWidget(btn_excl)
        row.addStretch(1)
        v.addLayout(row)

        # Reiter "Bereiche waehlen": HL-Spektrum mit Maus-Span-Auswahl
        ranges_wrap = QWidget()
        rv = QVBoxLayout(ranges_wrap)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.canvas_ranges, 1)
        rrow = QHBoxLayout()
        btn_show = QPushButton("HL-Spektrum anzeigen/aktualisieren")
        btn_show.clicked.connect(self._show_range_spectrum)
        rrow.addWidget(QLabel("Aufgezogener Bereich →"))
        self.span_target = QComboBox()
        rrow.addWidget(self.span_target)
        btn_clear = QPushButton("Bereiche loeschen")
        btn_clear.clicked.connect(self._clear_ranges)
        rrow.addWidget(btn_show)
        rrow.addWidget(btn_clear)
        rv.addLayout(rrow)
        hint = QLabel("Tipp: Mit der Maus Bereiche aufziehen - sie landen im "
                      "gewaehlten Zielfeld. Im expliziten Modus Background (ein "
                      "Vorkanten-Fenster) und Kanten getrennt aufziehen. Ziel "
                      "'Kanten-Inspektor': ueber eine unerklaerte Stufe ziehen "
                      "-> Vorschlag, welches Element dort liegt (z. B. C-K bei "
                      "~284 eV).")
        hint.setWordWrap(True)
        rv.addWidget(hint)
        self._refresh_span_targets()

        # Reiter "Linienprofil": Linie auf einer Karte ziehen -> Profile
        prof_wrap = QWidget()
        pv = QVBoxLayout(prof_wrap)
        pv.setContentsMargins(0, 0, 0, 0)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Karte:"))
        self.prof_map_combo = QComboBox()
        self.prof_map_combo.currentTextChanged.connect(self._show_profile_map)
        prow.addWidget(self.prof_map_combo)
        prow.addWidget(QLabel("→ zwei Punkte auf der Karte klicken"))
        prow.addStretch(1)
        pv.addLayout(prow)
        split = QHBoxLayout()
        self.canvas_profile_map = ImageCanvas()
        self.canvas_profile_map.enable_line_selection(self._on_line)
        self.canvas_profile = SpectrumCanvas()
        split.addWidget(self.canvas_profile_map, 1)
        split.addWidget(self.canvas_profile, 1)
        pv.addLayout(split, 1)

        self.plot_tabs.addTab(maps_wrap, "Karten")
        self.ratio_panel = RatioPanel(
            lambda: self.session, lambda *a, **k: self.run_async(*a, **k),
            self.log, roi_mode=False, is_busy=lambda: self.is_busy())
        self.plot_tabs.addTab(self.ratio_panel, "Verhältnisse")
        self.plot_tabs.addTab(self.canvas_preview, "Fit-Vorschau")
        self.plot_tabs.addTab(ranges_wrap, "Bereiche waehlen")
        self.plot_tabs.addTab(prof_wrap, "Linienprofil")
        return self.plot_tabs

    # ------------------------------------------------------------------
    # Aktionen
    # ------------------------------------------------------------------
    def _read_microscope_params(self) -> None:
        if not (self.session.has_hl or self.session.has_ll):
            self._warn("Bitte zuerst Daten laden (Vorverarbeitung).")
            return
        p = qt.get_microscope_parameters(self.session)
        if p["beam_energy"]:
            self.beam.setValue(p["beam_energy"])
        if p["convergence_angle"]:
            self.conv.setValue(p["convergence_angle"])
        if p["collection_angle"]:
            self.coll.setValue(p["collection_angle"])
        self.log(f"Mikroskop-Parameter aus Metadaten: {p}")

    def _build_model(self) -> None:
        if not self.session.has_hl:
            self._warn("Bitte zuerst ein High-/Core-Loss-Signal laden.")
            return
        elements = qt.parse_elements(self.elements_edit.text())
        if not elements:
            self._warn("Bitte mindestens ein Element angeben.")
            return
        # Nur-Fit-Elemente (z. B. Kontamination): mitmodellieren, aber nicht in at%.
        fit_only = [e for e in qt.parse_elements(self.fit_only_edit.text())
                    if e not in elements]
        all_elements = elements + fit_only

        # Mikroskop-Parameter setzen, falls eingegeben
        beam = self.beam.value() or None
        conv = self.conv.value() or None
        coll = self.coll.value() or None
        gos = self.gos.currentText()
        fine = self.chk_fine.isChecked()
        use_ll = self.chk_lowloss.isChecked()
        free_onsets = self._onset_delta()
        source = "pca" if self.fit_source.currentIndex() == 1 else "raw"
        if source == "pca" and not self.session.has_hl_pca():
            self._warn("Kein PCA-Signal vorhanden - erst in der Vorverarbeitung "
                       "'PCA-Zerlegung' + 'Rekonstruieren' ausfuehren.")
            return

        # Bereiche je nach Modus zusammenstellen
        if self._is_explicit():
            bg = qt.parse_ranges(self.bg_range.text())
            edges = qt.parse_ranges(self.edge_ranges.text())
            if not bg or not edges:
                self._warn("Im expliziten Modus bitte Background-Bereich UND "
                           "Kanten-Bereiche angeben.")
                return
            fr = [bg[0]] + edges  # Modell ueber die Vereinigung aufbauen
        else:
            fr = qt.parse_ranges(self.fit_ranges.text())
        reference = self._mlls_reference()
        if self.chk_mlls.isChecked():
            if reference is None:
                self._warn("MLLS ist aktiviert, aber keine Referenz geladen.")
                return
            if self._is_explicit():
                self._warn("Das MLLS-Referenzspektrum geht nur im Automatik-Modus.")
                return

        # Parameter fuer Reproduzierbarkeit festhalten (Anzeige-Bindung erhalten)
        prev = self.session._ensure_active_model().quant_params or {}
        prev_display = prev.get("display")
        tpl_status = self._update_template_status()
        self.session.quant_params = {
            # Kalibrierung + Vorlagen-Zuordnung gehoeren zum Modell und duerfen
            # beim Neuaufbau nicht verloren gehen.
            **({"calibration": prev["calibration"]}
               if prev.get("calibration") else {}),
            **({"template": prev["template"]} if prev.get("template") else {}),
            "elements": elements,
            "fit_only_elements": fit_only,
            "display": prev_display,
            "gos": gos,
            "fine_structure": fine,
            "use_low_loss": use_ll,
            "free_edge_onsets": free_onsets,
            "explicit": self._is_explicit(),
            "fit_ranges_text": self.fit_ranges.text(),
            "bg_range_text": self.bg_range.text(),
            "edge_ranges_text": self.edge_ranges.text(),
            "method": self.method.currentText(),
            "beam_energy": beam,
            "convergence_angle": conv,
            "collection_angle": coll,
            "source_signal": source,
            "mlls": reference is not None,
            "pre_edges_bg": self.chk_pre_bg.isChecked(),
        }
        # Nur-Fit-Elemente auch als Attribut am Modell fuehren (konsistent mit
        # quant_params) - sonst liest quant_config() fuer nicht-aktive Modelle
        # (ROI/Inspektor) eine leere Nur-Fit-Liste.
        self.session._ensure_active_model().fit_only_elements = list(fit_only)

        def fn():
            if beam or conv or coll:
                qt.set_microscope_parameters(self.session, beam, conv, coll)
            qt.build_model(self.session, all_elements, gos=gos, fit_ranges=fr,
                           fine_structure=fine, use_low_loss=use_ll,
                           free_edge_onsets=free_onsets, source=source,
                           reference=reference)
            return (qt.summed_data(self.session),
                    qt.edge_onset_offsets(self.session.model))

        def on_done(result):
            data_sum, offsets = result
            if tpl_status:
                self.session.record(
                    "model_template", "Model built from saved template"
                    if tpl_status["unchanged"] else
                    "Model built from MODIFIED template",
                    model=self.session.active_model_name(),
                    template=tpl_status["name"],
                    template_fingerprint=tpl_status["fingerprint"],
                    settings_fingerprint=tpl_status["current"],
                    unchanged=tpl_status["unchanged"],
                    differences=tpl_status["differences"] or None)
                self.log(self._template_status_text(tpl_status))
            self.canvas_preview.plot_compare([(data_sum, "Daten (Summe)")])
            self._apply_edges()
            self.plot_tabs.setCurrentWidget(self.canvas_preview)
            self._update_estimate()
            extra = f" + Nur-Fit {fit_only}" if fit_only else ""
            src_txt = " auf PCA" if source == "pca" else ""
            self.log(f"Modell erstellt{src_txt} ({elements}{extra}, GOS={gos}).")
            self.log(self._onset_summary(offsets, free_onsets))

        self.run_async(fn, on_done, "Erstelle Modell ...")

    def _fit(self) -> None:
        if self.session.model is None:
            self._warn("Bitte zuerst ein Modell erstellen.")
            return
        whole = self.rb_map.isChecked()

        if self._is_explicit():
            bg = qt.parse_ranges(self.bg_range.text())
            edges = qt.parse_ranges(self.edge_ranges.text())
            if not bg or not edges:
                self._warn("Background- und Kanten-Bereiche angeben.")
                return
            if len(bg) > 1:
                self._warn(
                    "Der explizite Modus nutzt genau EIN Background-Fenster "
                    f"(den ersten Bereich {qt.format_ranges(bg[:1])}). Die "
                    "weiteren Background-Bereiche werden ignoriert.")

            pre_bg = self.chk_pre_bg.isChecked()

            def fn(progress_cb=None):
                qt.fit_explicit(self.session, bg_range=bg[0], edge_ranges=edges,
                                whole_map=whole, progress_cb=progress_cb,
                                pre_edges_bg=pre_bg)
                return self._fit_preview(whole)
        else:
            method = "smart" if self.method.currentIndex() == 0 else "fast"
            pre_bg = self.chk_pre_bg.isChecked()

            def fn(progress_cb=None):
                qt.fit_model(self.session, whole_map=whole, method=method,
                             progress_cb=progress_cb, pre_edges_bg=pre_bg)
                return self._fit_preview(whole)

        def on_done(result):
            kind, payload = result
            if kind == "map":
                data_sum, model_sum = payload
                self.canvas_preview.plot_compare(
                    [(data_sum, "Daten (Summe)"),
                     (model_sum, "Modell-Fit (Summe)")])
                self.log("Fit über die ganze Karte abgeschlossen.")
            else:
                col, row, curves = payload
                self.canvas_preview.plot_compare(curves)
                self.log(f"Einzelpixel-Fit an Pixel ({col}, {row}) - "
                         "Daten + Modell an DIESEM Pixel gezeigt (Vorschau).")
            self._apply_edges()
            self.plot_tabs.setCurrentWidget(self.canvas_preview)

        if whole:
            self.run_async(fn, on_done, "Fit ueber die ganze Karte ...",
                           with_progress=True)
        else:
            self.run_async(fn, on_done, "Fit am aktuellen Pixel ...")

    def _fit_preview(self, whole: bool):
        """Vorschau-Daten nach dem Fit. Ganze Karte: summierte Daten vs. Modell.
        Einzelpixel: Daten + Modellkurve am GEFITTETEN Pixel (nicht die Summe über
        alle Pixel - die ist bei einem Einzelpixel-Fit irreführend, weil der Rest
        ungefittet bleibt)."""
        if whole:
            return ("map", qt.model_vs_data_summed(self.session))
        idx = self.session.model.axes_manager.indices
        col = int(idx[0])
        row = int(idx[1]) if len(idx) > 1 else 0
        curves = insp.pixel_spectra(self.session, col, row, include_model=True)
        wanted = [(sig, lbl) for sig, lbl in curves
                  if lbl.startswith("HL") or lbl.startswith("Modell")]
        return ("pixel", (col, row, wanted))

    def _current_pixel(self):
        """(Spalte, Zeile) des aktuellen Pixels (Modell bzw. High-Loss)."""
        src = self.session.model if self.session.model is not None \
            else self.session.signal_hl
        idx = tuple(int(i) for i in src.axes_manager.indices) or (0,)
        return idx[0], (idx[1] if len(idx) > 1 else 0)

    def _fit_background(self) -> None:
        """Untergrund am aktuellen Pixel pruefen (Modell bleibt unveraendert)."""
        if not self.session.has_hl:
            self._warn("Kein High-Loss-Signal geladen.")
            return
        bg_range = None
        fit_start = None
        if self._is_explicit():
            bg = qt.parse_ranges(self.bg_range.text())
            if not bg:
                self._warn("Bitte einen Background-Bereich angeben.")
                return
            bg_range = bg[0]
        else:
            fr = qt.parse_ranges(self.fit_ranges.text())
            fit_start = min(a for a, _ in fr) if fr else None
        col, row = self._current_pixel()
        elements = self.current_elements()

        def fn():
            return qt.background_check(self.session, col, row,
                                       bg_range=bg_range, fit_start=fit_start,
                                       elements=elements)

        def on_done(res):
            self._show_background_check(res)

        self.run_async(fn, on_done, "Prüfe Untergrund (aktuelles Pixel) ...")

    def _show_background_check(self, res: dict) -> None:
        e, lo_hi = res["energy"], res["window"]
        lo, hi = lo_hi
        bg = res["background"]
        tag = (" (PCA)" if getattr(self.session.model, "signal", None) is not None
               and self.session.model.signal is self.session.signal_hl_pca
               else "")
        c = self.canvas_preview
        c.plot_xy_multi(
            [(e, res["data"], f"Daten{tag} Px({res['col']},{res['row']})"),
             (e, bg, f"Untergrund (Power-Law, r = {res['r']:.2f})"),
             (e, res["net"], "Daten − Untergrund")],
            xlabel="Energy loss (eV)", ylabel="Intensität (a.u.)", markers=False)
        lines = c.ax.get_lines()
        if len(lines) >= 3:
            lines[1].set_linestyle("--")
            lines[2].set_color("tab:green")
        spec = c.current_spec()
        if spec is not None:
            spec["linestyles"] = ["-", "--", "-"]
        c.ax.axvspan(lo, hi, color="tab:orange", alpha=0.15,
                     label="Untergrund-Fenster")
        c.ax.axhline(0, color="0.6", lw=0.6)
        c.ax.legend(fontsize=7)
        right = (res["first_onset"] or hi) + 120.0
        c.ax.set_xlim(lo - 15.0, min(float(e.max()), right))
        self._apply_edges()
        c.autoscale_y_visible()
        c.canvas.draw_idle()
        self.plot_tabs.setCurrentWidget(c)
        msg = (f"Untergrund geprüft an Px({res['col']},{res['row']}): Fenster "
               f"{lo:g}–{hi:g} eV ({res['n_window']} Kanäle), r = {res['r']:.2f}.")
        if not 1.5 <= res["r"] <= 6.0:
            msg += (" ⚠ Ungewöhnlicher Exponent - Fenster prüfen (zu nah an "
                    "einer Kante, zu kurz, oder Kante im Fenster?).")
        self.log(msg + " Modell unverändert.")

    def _show_edges(self) -> None:
        if self.session.model is None:
            self._warn("Bitte zuerst ein Modell erstellen und fitten.")
            return

        def fn():
            return (qt.background_subtracted_summed(self.session),
                    qt.fitted_pixel_fraction(self.session.model))

        def on_done(out):
            result, frac = out
            if frac is not None and frac < 0.999:
                self.log(f"⚠ 'Kanten zeigen' summiert über alle Pixel, aber nur "
                         f"{100 * frac:.0f} % sind gefittet - die Kanten-"
                         "Modellkurve ist dadurch verfälscht. Erst die ganze "
                         "Karte fitten.")
            net_data, edges_model = result
            self.canvas_preview.plot_compare(
                [(net_data, "Daten - Untergrund"), (edges_model, "Kanten-Modell")])
            self._apply_edges()
            self.plot_tabs.setCurrentWidget(self.canvas_preview)
            self.log("Untergrund-bereinigte Kanten angezeigt.")

        self.run_async(fn, on_done, "Ziehe Untergrund ab ...")

    def _open_interactive_plot(self) -> None:
        if self.is_busy():
            self._warn("Bitte warten, bis die laufende Berechnung fertig ist.")
            return
        if self.session.model is None:
            self._warn("Bitte zuerst ein Modell erstellen und fitten.")
            return
        try:
            # Laeuft im Haupt-Thread; oeffnet HyperSpys interaktive Fenster
            # (mit Legende; Daten grau, Modell blau, Residuum gruen).
            hs_plot.open_model_plot(
                self.session.model,
                plot_components=self.chk_components.isChecked(),
                plot_residual=self.chk_residual.isChecked())
            self.log("Interaktiver HyperSpy-Plot geoeffnet.")
        except Exception as exc:  # noqa: BLE001
            self._warn(f"Interaktiver Plot fehlgeschlagen: {exc}")

    # -- Kantenenergie-Kalibrierung (Haken + ±δ gekoppelt) -------------
    def _on_onset_check(self, checked) -> None:
        self.spin_onset_delta.blockSignals(True)
        if checked:
            if self.spin_onset_delta.value() <= 0:
                self.spin_onset_delta.setValue(self._last_onset_delta or 3.0)
        else:
            if self.spin_onset_delta.value() > 0:
                self._last_onset_delta = self.spin_onset_delta.value()
            self.spin_onset_delta.setValue(0.0)      # zeigt "aus"
        self.spin_onset_delta.blockSignals(False)
        self.spin_onset_delta.setEnabled(bool(checked))

    def _on_onset_delta(self, value: float) -> None:
        if value <= 0 and self.chk_free_onsets.isChecked():
            self.chk_free_onsets.setChecked(False)  # 0 = aus
        elif value > 0:
            self._last_onset_delta = float(value)

    @staticmethod
    def _onset_summary(offsets: dict, delta: Optional[float]) -> str:
        """Log-Zeile: welche Kantenenergien das neue Modell WIRKLICH nutzt."""
        if not delta:
            moved = {el: d for el, d in offsets.items() if abs(d) > 0.01}
            if moved:   # sollte nie passieren - dann sichtbar machen
                return ("WARNUNG: Kalibrierung aus, aber Kanten verschoben: "
                        + ", ".join(f"{el} {d:+.2f} eV" for el, d in moved.items()))
            return "Kantenenergien: Tabellenwerte (keine Kalibrierung)."
        parts = []
        at_limit = []
        for el, d in offsets.items():
            parts.append(f"{el} {d:+.2f} eV")
            if abs(d) >= float(delta) - 0.05:
                at_limit.append(el)
        txt = f"Kantenenergien kalibriert (±{delta:g} eV): " + ", ".join(parts) + "."
        if at_limit:
            txt += (f" ACHTUNG: {', '.join(at_limit)} am Anschlag ±{delta:g} eV - "
                    "Kalibrierung vermutlich unzuverlaessig (kompensiert Modell-"
                    "Schwaechen statt einer Achsen-Verschiebung).")
        signs = {1 if d > 0 else -1 for d in offsets.values() if abs(d) > 0.5}
        if len(signs) > 1:
            txt += (" Hinweis: Verschiebungen gegenlaeufig - eine echte "
                    "Achsen-Verschiebung waere fuer alle Elemente gleich.")
        return txt

    def _onset_delta(self) -> Optional[float]:
        """Wirksames ±δ fuer build_model: None = keine Kalibrierung."""
        v = float(self.spin_onset_delta.value())
        return v if (self.chk_free_onsets.isChecked() and v > 0) else None

    def _set_onset_delta(self, delta: Optional[float]) -> None:
        """UI auf einen gespeicherten Wert setzen (None/0 = aus)."""
        on = bool(delta) and float(delta) > 0
        if on:
            self._last_onset_delta = float(delta)
            self.spin_onset_delta.blockSignals(True)
            self.spin_onset_delta.setValue(float(delta))
            self.spin_onset_delta.blockSignals(False)
        self.chk_free_onsets.setChecked(on)
        self._on_onset_check(on)   # auch ohne Zustandswechsel synchronisieren

    # -- Modus / Bereiche --------------------------------------------
    def _is_explicit(self) -> bool:
        return self.mode.currentIndex() == 1

    def _update_mode_visibility(self) -> None:
        explicit = self._is_explicit()
        self.row_auto[0].setVisible(not explicit)
        self.row_auto[1].setVisible(not explicit)
        for row in (self.row_bg, self.row_edges):
            row[0].setVisible(explicit)
            row[1].setVisible(explicit)
        # Methoden-Auswahl ist im expliziten Modus ohne Wirkung
        self.method.setEnabled(not explicit)
        if hasattr(self, "span_target"):
            self._refresh_span_targets()

    def _refresh_span_targets(self) -> None:
        self.span_target.blockSignals(True)
        self.span_target.clear()
        if self._is_explicit():
            self.span_target.addItems(["Kanten", "Background"])
        else:
            self.span_target.addItems(["Fit-Bereiche"])
        self.span_target.addItem("Kanten-Inspektor")
        self.span_target.blockSignals(False)

    def _all_current_ranges(self) -> list:
        """Aktuell im jeweiligen Modus eingestellte Bereiche (fuer die Anzeige)."""
        if self._is_explicit():
            return (qt.parse_ranges(self.bg_range.text())
                    + qt.parse_ranges(self.edge_ranges.text()))
        return qt.parse_ranges(self.fit_ranges.text())

    def _show_range_spectrum(self) -> None:
        if not self.session.has_hl:
            self._warn("Bitte zuerst ein High-/Core-Loss-Signal laden.")
            return
        self.canvas_ranges.plot_signal(qt.summed_data(self.session))
        self.canvas_ranges.set_ranges(self._all_current_ranges())
        self._apply_edges()
        self.plot_tabs.setCurrentWidget(self.plot_tabs.widget(2))

    def _clear_ranges(self) -> None:
        self.canvas_ranges.clear_ranges()
        # auch das aktuell gewaehlte Zielfeld leeren
        target = self.span_target.currentText()
        if target == "Background":
            self.bg_range.clear()
        elif target == "Kanten":
            self.edge_ranges.clear()
        elif target == "Kanten-Inspektor":
            pass  # kein Zielfeld - nur die aufgezogenen Bereiche entfernen
        else:
            self.fit_ranges.clear()

    def _on_spans_changed(self, ranges: list) -> None:
        # Nur den zuletzt aufgezogenen Bereich ins Zielfeld routen.
        if not ranges:
            return
        last = ranges[-1]
        target = self.span_target.currentText()
        if target == "Kanten-Inspektor":
            a, b = float(last[0]), float(last[1])
            self._open_edge_inspector((a + b) / 2.0, max(b - a, 6.0))
            return
        if target == "Background":
            self.bg_range.setText(qt.format_ranges([last]))  # Background = ein Bereich
        elif target == "Kanten":
            existing = qt.parse_ranges(self.edge_ranges.text())
            existing.append(last)
            self.edge_ranges.setText(qt.format_ranges(existing))
        else:
            existing = qt.parse_ranges(self.fit_ranges.text())
            existing.append(last)
            self.fit_ranges.setText(qt.format_ranges(existing))

    # -- Kanten-Inspektor --------------------------------------------
    def _open_edge_inspector(self, center: float, width: float) -> None:
        """Kanten-Inspektor am summierten HL (Kandidaten + Ein-Klick-Uebernahme)."""
        from .edge_tools import open_edge_inspector
        open_edge_inspector(self, self.canvas_ranges, center, width,
                            on_add=self._add_element, warn=self._warn)

    def _add_element(self, el: str, fit_only: bool = False) -> None:
        """Fuegt ein Element zu 'Elemente' oder 'Nur zum Fit' hinzu (dedupliziert).

        Ein Element steht immer nur in einem der beiden Felder - beim Wechsel
        wird es aus dem anderen entfernt.
        """
        field = self.fit_only_edit if fit_only else self.elements_edit
        other = self.elements_edit if fit_only else self.fit_only_edit
        cur = qt.parse_elements(field.text())
        if el not in cur:
            cur.append(el)
            field.setText(", ".join(cur))
        other_list = qt.parse_elements(other.text())
        if el in other_list:
            other_list.remove(el)
            other.setText(", ".join(other_list))
        self._apply_edges()
        where = "Nur-Fit" if fit_only else "Elemente"
        self.log(f"'{el}' zu '{where}' hinzugefuegt.")

    # -- Kalibrierung (optional) -------------------------------------
    def _calibration(self) -> dict:
        return (self.session.quant_params or {}).get("calibration", {}) or {}

    def _set_calibration(self, cal: dict) -> None:
        self.session.quant_params = {**(self.session.quant_params or {}),
                                     "calibration": cal}

    def _show_k(self, k: dict) -> None:
        self.lbl_k.setText(
            "k-Faktoren: " + "   ".join(f"{el}={v:.3f}" for el, v in k.items()))

    def _compute_calibration(self) -> None:
        if self.session.model is None:
            self._warn("Bitte zuerst Modell erstellen und fitten.")
            return
        ref = qt.parse_reference(self.ref_edit.text())
        if not ref:
            self._warn("Bitte Referenz-at% angeben, z. B. 'Mo=33.3, S=66.7'.")
            return
        use_mask = self.chk_cal_mask.isChecked()
        # Ausgeschlossene Pixel (z. B. Pt-Schicht) IMMER raus, Vakuum optional.
        mask = self._compute_mask() if use_mask else self._exclusion_keep()

        def fn():
            intensities = qt.mean_element_intensities(self.session, mask=mask)
            return intensities, qt.calibration_factors(intensities, ref)

        def on_done(res):
            intensities, k = res
            if not k:
                self._warn("Keine k-Faktoren berechenbar - Referenz-Elemente "
                           "fehlen in der Karte oder Intensitaet ist 0.")
                return
            cal = dict(self._calibration())
            cal.update({"reference_text": self.ref_edit.text(),
                        "reference_at": ref, "k_factors": k,
                        "use_mask": use_mask, "enabled": True})
            self._set_calibration(cal)
            self.chk_cal_apply.blockSignals(True)
            self.chk_cal_apply.setChecked(True)
            self.chk_cal_apply.blockSignals(False)
            self._show_k(k)
            self.log(f"k-Faktoren bestimmt (Referenz {ref}): "
                     + ", ".join(f"{el}={v:.3f}" for el, v in k.items()))

        self.run_async(fn, on_done, "Bestimme k-Faktoren ...")

    def _on_cal_apply_changed(self) -> None:
        cal = dict(self._calibration())
        cal["enabled"] = self.chk_cal_apply.isChecked()
        self._set_calibration(cal)

    def _save_k(self) -> None:
        import json
        cal = self._calibration()
        if not cal.get("k_factors"):
            self._warn("Noch keine k-Faktoren bestimmt.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "k-Faktoren speichern",
            os.path.join(settings.last_dir("export"), "k_faktoren.json"),
            "JSON (*.json)")
        if not path:
            return
        settings.remember_path(path, "export")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"reference_at": cal.get("reference_at"),
                       "k_factors": cal.get("k_factors")}, f, indent=2)
        self.log(f"k-Faktoren gespeichert: {path}")

    def _load_k(self) -> None:
        import json
        path, _ = QFileDialog.getOpenFileName(
            self, "k-Faktoren laden", settings.last_dir("export"), "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            k = {str(el): float(v) for el, v in (d.get("k_factors") or {}).items()}
        except Exception as exc:  # noqa: BLE001
            self._warn(f"Konnte k-Faktoren nicht laden: {exc}")
            return
        if not k:
            self._warn("Datei enthaelt keine k-Faktoren.")
            return
        settings.remember_path(path, "export")
        ref = {str(e): float(v) for e, v in (d.get("reference_at") or {}).items()}
        cal = dict(self._calibration())
        cal.update({"k_factors": k, "reference_at": ref or cal.get("reference_at"),
                    "enabled": True})
        self._set_calibration(cal)
        if ref:
            self.ref_edit.setText(qt.format_reference(ref))
        self.chk_cal_apply.blockSignals(True)
        self.chk_cal_apply.setChecked(True)
        self.chk_cal_apply.blockSignals(False)
        self._show_k(k)
        self.log(f"k-Faktoren geladen (Transfer): "
                 + ", ".join(f"{el}={v:.3f}" for el, v in k.items()))

    def _compute_maps(self) -> None:
        if self.session.model is None:
            self._warn("Bitte zuerst Modell erstellen und fitten.")
            return
        as_at = self.rb_atpct.isChecked()
        uncertainty = self.rb_unc.isChecked()
        use_at_logic = as_at or uncertainty  # exclude/k gelten fuer at% + σ
        # Nur-Fit-Elemente aus den at% ausschliessen (bei Roh-Intensitaet zeigen).
        exclude = (self.session.quant_params or {}).get("fit_only_elements", [])
        # Kalibrier-k-Faktoren (nur wenn aktiviert und vorhanden).
        cal = self._calibration()
        k = cal.get("k_factors") if cal.get("enabled") else None

        def fn():
            return qt.compute_maps(
                self.session, as_atomic_percent=as_at, uncertainty=uncertainty,
                exclude=(exclude if use_at_logic else None),
                k_factors=(k if use_at_logic else None))

        def on_done(maps):
            if not maps:
                self._warn("Keine Kanten im Modell gefunden.")
                return
            kind = "σ(at%)" if uncertainty else ("at%" if as_at else "Intensitaet")
            self._last_map_kind = kind
            self._refresh_elem_checks()
            self._replot_maps()  # setzt auch die Mittelwert-Anzeige
            self.plot_tabs.setCurrentWidget(self.plot_tabs.widget(0))
            self.log(f"Karten berechnet ({kind}).")

        self.run_async(fn, on_done, "Berechne Karten ...")

    def _refresh_elem_checks(self) -> None:
        """Element-Checkboxen an die aktuellen Karten angleichen.

        Die Sichtbarkeits-Auswahl ist PRO MODELL gebunden: zuvor ausgeblendete
        Elemente (aus der Anzeige-Bindung des aktiven Modells) bleiben aus.
        """
        for cb in list(self.elem_checks.values()):
            self._elem_check_host.removeWidget(cb)
            cb.setParent(None)
            cb.deleteLater()
        self.elem_checks = {}
        hidden = self._active_hidden_elements()
        for el in self.session.maps.keys():
            cb = QCheckBox(el)
            cb.setChecked(el not in hidden)  # zuerst setzen, DANN verbinden,
            cb.stateChanged.connect(self._replot_maps)  # kein Replot beim Aufbau
            self._elem_check_host.addWidget(cb)
            self.elem_checks[el] = cb

    def _display_maps(self):
        """(Karten-Dict, Label) fuer die Anzeige - Auswahl + optionale Renormierung.

        Bei at% und Teilauswahl werden die sichtbaren Elemente pixelweise neu auf
        100 % normiert (mathematisch identisch zu einer Neuberechnung nur ueber
        diese Elemente - kein Neu-Fit). Reine Anzeige; ``session.maps`` bleibt
        unveraendert.
        """
        all_maps = self.session.maps
        selected = [el for el, cb in self.elem_checks.items() if cb.isChecked()]
        if not selected:
            selected = list(all_maps.keys())
        maps = {el: all_maps[el] for el in selected if el in all_maps}
        label = getattr(self, "_last_map_kind", "at%")
        if (label == "at%" and self.chk_renorm.isChecked()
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
        return maps, label

    def _thickness_norm(self, maps: dict, label: str):
        """Optionale Dicken-Normierung der (Intensitaets-)Karten - reine Anzeige."""
        if not hasattr(self, "thick_combo"):
            return maps, label, None
        return apply_thickness_norm_display(
            maps, getattr(self, "_last_map_kind", "at%"), label,
            self.thick_combo.currentData(), self.spin_tmin.value(),
            qt.thickness_reference(self.session), mask=self._compute_mask())

    def _tn_active(self) -> bool:
        info = getattr(self, "_tn_info", None)
        return bool(info) and "error" not in info

    def _smoothing_window(self):
        """Aktive Glättungs-Fenstergroesse (>1) oder None, falls Glätten aus."""
        if hasattr(self, "chk_smooth") and self.chk_smooth.isChecked():
            w = self.spin_smooth.value()
            return w if w > 1 else None
        return None

    def _smooth_maps(self, maps: dict) -> dict:
        """ANZEIGE-Kopie der Karten mit optionaler Box-Glättung (NaN-sicher).

        Nur fuers Zeichnen/Diagnose - die gespeicherten Karten + Mittelwerte
        bleiben unangetastet.
        """
        w = self._smoothing_window()
        if not w:
            return maps
        out = {}
        for el, m in maps.items():
            sm = m.deepcopy()
            sm.data = qt.smooth_map(m.data, w)
            out[el] = sm
        return out

    def _replot_maps(self) -> None:
        """Karten mit aktueller Farbskala/Normierung/Maske/Auswahl neu zeichnen."""
        if not self.session.maps:
            return
        # Aktuelle Anzeige-Einstellungen live ans AKTIVE Modell binden - so
        # bleiben sie pro Modell erhalten (Wechsel + Session-Speichern), auch ohne
        # vorherigen Modellwechsel.
        try:
            mi = self.session.get_model_instance()
            if mi.quant_params is None:
                mi.quant_params = {}
            mi.quant_params["display"] = self._capture_display()
        except Exception:  # noqa: BLE001
            pass
        self._refresh_rgb_combos()
        maps, label = self._display_maps()
        if not maps:
            return
        w = self._smoothing_window()
        plot_maps = self._smooth_maps(maps)     # nur fuer die Anzeige geglättet
        if w:
            label = f"{label} · geglättet {w}×{w}"
        self.canvas_maps.plot_maps(
            plot_maps,
            cmap=self.cmap_combo.currentText(),
            colorbar_label=label,
            ncols=(self.spin_cols.value() or None),
            shared_scale=self.chk_shared.isChecked(),
            clip_percentile=self._clip(),
            mask=self._compute_mask(),
            scalebar=self._scalebar_info(),
            zero_floor=self.chk_zero.isChecked(),
            spec_extra=self._spec_extra())
        # Mittelwerte der ANGEZEIGTEN (ggf. renormierten) Karten - aus den ROHEN
        # (ungeglaetteten) Daten, damit die Glättung die Zahlen nicht veraendert.
        if self._tn_active():
            base = label.split(" · geglättet")[0]
        else:
            base = "at% (Auswahl)" if label.startswith("at% (norm") \
                else getattr(self, "_last_map_kind", "at%")
        mask = self._compute_mask()  # bei aktiver Vakuum-Maske robusterer Mittelwert

        def _mean(m):
            d = np.asarray(m.data, dtype=float)
            if mask is not None and getattr(mask, "shape", None) == d.shape:
                d = d[mask]
            return np.nanmean(d) if d.size else float("nan")

        fmt = "{:.3g}" if self._tn_active() else "{:.2f}"
        txt = "   ".join(f"{el}: {fmt.format(_mean(m))}" for el, m in maps.items())
        suffix = " · maskiert" if mask is not None else ""
        self.lbl_res.setText(f"Mittelwerte ({base}{suffix}):  {txt}"
                             + exclusion_note(self._exclusion_keep())
                             + thickness_norm_note(self._tn_info))

    def _spec_extra(self):
        """Dicken-Normierung in die Canvas-Spec (fuers Uebersichtsbild-Overlay)."""
        if not self._tn_active():
            return None
        info = dict(self._tn_info)
        info["model"] = self.session.active_model_name()
        return {"thickness_norm": info}

    def _norm_source_maps(self):
        """(Karten, Label): alle Karten des aktiven Modells, ggf. dicken-
        normiert (fuer RGB/Linienprofil, die nicht der Element-Auswahl folgen)."""
        maps = dict(self.session.maps or {})
        out, label, _ = self._thickness_norm(
            maps, getattr(self, "_last_map_kind", "at%"))
        return out, label

    def _show_rgb(self) -> None:
        if not self.session.maps:
            self._warn("Bitte zuerst Karten berechnen.")
            return
        w = self._smoothing_window()
        src, _ = self._norm_source_maps()
        channels = {}
        for key, combo in (("R", self.rgb_r), ("G", self.rgb_g), ("B", self.rgb_b)):
            el = combo.currentText()
            if el and el != "-" and el in src:
                data = np.asarray(getattr(src[el], "data", src[el]))
                if w:
                    data = qt.smooth_map(data, w)
                channels[key] = (el, data)
        if not channels:
            self._warn("Bitte mindestens einem Kanal (R/G/B) ein Element zuweisen.")
            return
        self.canvas_maps.plot_rgb(
            channels, clip_percentile=self._clip(),
            mask=self._compute_mask(), scalebar=self._scalebar_info(),
            zero_floor=self.chk_zero.isChecked())
        self.plot_tabs.setCurrentWidget(self.plot_tabs.widget(0))
        self.log("RGB-Komposit angezeigt.")

    def _open_editor(self) -> None:
        from .figure_editor import open_figure_editor
        open_figure_editor(self.canvas_maps, self)

    def _export_csv(self) -> None:
        if not self.session.maps:
            self._warn("Bitte zuerst Karten berechnen.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Zielordner fuer CSV-Export", settings.last_dir("export"))
        if not folder:
            return
        settings.remember_path(folder, "export")
        maps, label = self._display_maps()   # die ANGEZEIGTEN (ggf. renormierten)
        mask = self._compute_mask()
        kind = getattr(self, "_last_map_kind", "at%")
        cal = self._calibration()
        meta = {"anzeige": label,
                "elemente": ", ".join(maps.keys()),
                "kalibrierung": ("an: " + qt.format_reference(cal["reference_at"])
                                 if cal.get("enabled") and cal.get("reference_at")
                                 else "aus")}
        if self._tn_active():
            meta["dicken_normierung"] = _tn_meta(self._tn_info)
            kind = label
        from ..core import export as ex
        try:
            written = ex.write_results_csv(folder, maps, kind=kind, mask=mask,
                                           meta=meta)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"CSV-Export fehlgeschlagen: {exc}")
            return
        self.log(f"CSV-Export: {len(written)} Dateien in {folder}")
        QMessageBox.information(self, "Export",
                                f"{len(written)} Dateien geschrieben:\n{folder}")

    def current_elements(self) -> list:
        """Aktuell eingetragene Elemente (at% + Nur-Fit) - fuer Kantenmarker."""
        return (qt.parse_elements(self.elements_edit.text())
                + qt.parse_elements(self.fit_only_edit.text()))

    def quant_config(self, model_name: str = None) -> dict:
        """Aktuelle Fit-Einstellungen (fuer ROI-Fit / Inspektor).

        ``model_name`` = None -> aktive UI-Felder.
        ``model_name`` = Name -> gespeicherte Parameter dieses Modells lesen,
        ohne die UI zu aendern (fuer RoiTab/InspectTab-Konfiguration).
        """
        if model_name is not None and model_name != self.session.active_model_name():
            # Gespeicherte Parameter aus der ModelInstance lesen
            try:
                return qt.config_from_model_instance(
                    self.session.get_model_instance(model_name))
            except KeyError:
                pass  # Fallthrough: aktive UI-Felder nutzen

        # Aktive UI-Felder
        elements = qt.parse_elements(self.elements_edit.text())
        fit_only = [e for e in qt.parse_elements(self.fit_only_edit.text())
                    if e not in elements]
        explicit = None
        if self._is_explicit():
            bgr = qt.parse_ranges(self.bg_range.text())
            edr = qt.parse_ranges(self.edge_ranges.text())
            fr = bgr + edr
            if bgr and edr:
                explicit = (bgr[0], edr)
        else:
            fr = qt.parse_ranges(self.fit_ranges.text())
        cal = self._calibration()
        return {
            "elements": elements + fit_only,
            "gos": self.gos.currentText(),
            "fit_ranges": fr,
            "fine_structure": self.chk_fine.isChecked(),
            "use_low_loss": self.chk_lowloss.isChecked(),
            "method": "smart" if self.method.currentIndex() == 0 else "fast",
            "explicit": explicit,
            "exclude": fit_only,
            "k_factors": (cal.get("k_factors") if cal.get("enabled") else None),
            "beam_energy": self.beam.value() or None,
            "convergence_angle": self.conv.value() or None,
            "collection_angle": self.coll.value() or None,
            "free_edge_onsets": self._onset_delta(),
            "reference": self._mlls_reference(),
            "source": ("pca" if self.fit_source.currentIndex() == 1
                       and self.session.has_hl_pca() else "raw"),
            "pre_edges_bg": self.chk_pre_bg.isChecked(),
        }

    # ------------------------------------------------------------------
    # MLLS-Referenzspektrum
    # ------------------------------------------------------------------
    def _mlls_reference(self):
        """Aktive Referenz (nur wenn der Schalter an ist), sonst None."""
        if self.chk_mlls.isChecked() and self._mlls_ref is not None:
            return self._mlls_ref
        return None

    def _set_mlls_ref(self, ref, checked=None) -> None:
        from ..core import mlls
        self._mlls_ref = ref
        self.chk_mlls.setEnabled(ref is not None)
        self.btn_mlls_scan.setEnabled(ref is not None)
        if checked is not None:
            self.chk_mlls.setChecked(bool(checked) and ref is not None)
        self.lbl_mlls.setText("Referenz: " + (mlls.describe(ref) if ref is not None
                                              else "keine"))

    def _mlls_make(self, folder: str = None) -> None:
        from PyQt5.QtWidgets import QDialog, QDialogButtonBox
        from ..core import mlls
        if self.is_busy():
            return
        if not folder:
            folder = QFileDialog.getExistingDirectory(
                self, "Referenz-Session waehlen (Probe OHNE das gesuchte Element, z. B. N0)",
                settings.last_dir("session"))
        if not folder:
            return
        if not os.path.exists(os.path.join(folder, "session.json")):
            self._warn("Der gewaehlte Ordner ist keine gespeicherte Session "
                       "(keine session.json gefunden).")
            return
        els_now = qt.parse_elements(self.elements_edit.text())
        mos2 = {"Mo", "S"} <= set(els_now)
        dlg = QDialog(self)
        dlg.setWindowTitle("MLLS-Referenz erzeugen")
        form = QFormLayout(dlg)
        ed_el = QLineEdit("Mo" if mos2 or not els_now else "")
        ed_el.setToolTip(
            "Elemente, die die Referenz vertritt (bekommen keine GOS-Kante).\n"
            "Empfehlung MoS2: NUR Mo. Mit 'Mo, S' waere das S/Mo jeder Probe "
            "fest gleich dem der Referenz - eine S-Abreicherung (N50) waere "
            "dann nicht messbar.")
        fo_default = "S, C" if mos2 else (self.fit_only_edit.text() or "C")
        ed_fo = QLineEdit(fo_default)
        ed_fo.setToolTip(
            "Werden in der Referenz mitgefittet und ABGEZOGEN (z. B. S, C-"
            "Kontamination, ggf. O). Das gesuchte Element (N) NICHT hier eintragen "
            "- es soll in der Referenz gar nicht vorkommen.")
        cb_mode = QComboBox()
        cb_mode.addItem("Kreuzfaltung (empfohlen)", "crossconv")
        cb_mode.addItem("Fourier-Ratio entfalten (alt)", "deconvolve")
        cb_mode.addItem("keine Angleichung", "none")
        cb_mode.setToolTip(
            "Angleichung von Energieaufloesung + Mehrfachstreuung Referenz/Probe.\n"
            "Kreuzfaltung: Referenz ⊗ LL(Probe), Probe ⊗ LL(Referenz) -> beide "
            "exakt gleich verbreitert, auch wenn die Referenz die schlechtere "
            "Aufloesung hat. ACHTUNG: faltet HL+LL DIESER Session einmalig "
            "(Dicke/Dekonvolution danach gesperrt - vorher erledigen!).\n"
            "Entfalten (alt): exspy faltet mit einer Gauss-Kurve der ZLP-Breite der "
            "REFERENZ zurueck -> Referenz breiter als die Daten.")
        # t/λ-Fenster: Standard = mittleres t/λ dieser Probe ± 0.05
        tl_mean = (self.session.results or {}).get("t_lambda_mean")
        chk_tl = QCheckBox("nur Referenz-Pixel mit t/λ von")
        chk_tl.setToolTip(
            "Mittelt nur Referenz-Pixel mit aehnlicher Dicke wie die Probe "
            "(aehnliche Mehrfachstreuung; dicke Saeulen/Loecher raus). Braucht "
            "eine Dickenkarte in der Referenz-Session.")
        sp_tl0, sp_tl1 = QDoubleSpinBox(), QDoubleSpinBox()
        for sp in (sp_tl0, sp_tl1):
            sp.setRange(0.0, 5.0)
            sp.setDecimals(2)
            sp.setSingleStep(0.01)
        if isinstance(tl_mean, (int, float)) and np.isfinite(tl_mean):
            sp_tl0.setValue(max(0.0, tl_mean - 0.05))
            sp_tl1.setValue(tl_mean + 0.05)
            chk_tl.setChecked(True)
        else:
            sp_tl0.setValue(0.0)
            sp_tl1.setValue(1.0)
        tl_row = QHBoxLayout()
        tl_row.addWidget(chk_tl)
        tl_row.addWidget(sp_tl0)
        tl_row.addWidget(QLabel("bis"))
        tl_row.addWidget(sp_tl1)
        sp_kmax = QDoubleSpinBox()
        sp_kmax.setRange(5.0, 400.0)
        sp_kmax.setValue(mlls.KERNEL_RANGE_EV[1])
        sp_kmax.setSuffix(" eV")
        sp_kmax.setToolTip("Faltungskern -8 eV … dieser Wert: ZLP + Plasmonen "
                           "(Mehrfachstreuung). Nur fuer die Kreuzfaltung.")
        ed_comp = QLineEdit("Mo=33.33, S=66.67" if mos2 else "")
        ed_comp.setToolTip(
            "Bekannte Zusammensetzung der REFERENZ (leer = keine Kalibrierung). "
            "Daraus k-Faktoren -> S/Mo der Probe relativ zur Referenz.\n"
            "Nur eintragen, wenn die Referenz nachweislich so zusammengesetzt ist "
            "(EDX); sonst EDX-Werte der Referenz verwenden.")
        ed_cal = QLineEdit("130-215" if mos2 else "")
        ed_cal.setToolTip(
            "Fitbereich fuer die Kalibrier-Elemente, die NICHT von der Referenz "
            "vertreten werden (z. B. S): reine GOS-Kanten + Power-Law. Im S-Modell "
            "der Probe GENAU diesen Bereich verwenden, sonst gelten die k nicht.\n"
            "Leer = Intensitaeten aus dem Referenz-Fit oben.")
        chk_k = QCheckBox("k-Faktoren ins aktuelle Modell uebernehmen (Gruppe 6)")
        chk_k.setChecked(True)
        tab_fr = qt.parse_ranges(self.fit_ranges.text())
        fr_default = (qt.format_ranges(tab_fr) if tab_fr and tab_fr[0][0] < 200
                      else ("130-330" if mos2 else qt.format_ranges(tab_fr)))
        ed_rfr = QLineEdit(fr_default)
        ed_rfr.setToolTip(
            "Fitbereich fuer den GOS-Fit der Referenz (liefert die Referenz-"
            "Intensitaeten und die abzuziehenden Nur-Fit-Kanten). Muss die "
            "Kanten der Referenz-Elemente enthalten und ~35 eV Vorkante vor der "
            "ersten Kante (MoS2: 130-330). Unabhaengig vom Fitbereich des Modells "
            "(z. B. N-Modell 360-525).")
        form.addRow("Fitbereich Referenz-Fit (eV)", ed_rfr)
        form.addRow("Referenz-Elemente", ed_el)
        form.addRow("Abziehen (Nur-Fit)", ed_fo)
        form.addRow("Angleichung", cb_mode)
        form.addRow(tl_row)
        form.addRow("Faltungskern bis", sp_kmax)
        form.addRow("Zusammensetzung Referenz (at%)", ed_comp)
        form.addRow("S-Kalibrierbereich (eV)", ed_cal)
        form.addRow(chk_k)
        form.addRow(QLabel(
            "GOS, Low-Loss, Winkel und Onset-Kalibrierung fuer den Referenz-Fit kommen "
            "aus diesem Reiter; der Bereich aus dem Feld oben."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec_() != QDialog.Accepted:
            return
        els = qt.parse_elements(ed_el.text())
        fo = qt.parse_elements(ed_fo.text())
        mode = cb_mode.currentData()
        tl_range = ((sp_tl0.value(), sp_tl1.value()) if chk_tl.isChecked() else None)
        comp = qt.parse_reference(ed_comp.text()) if ed_comp.text().strip() else None
        cal_ranges = qt.parse_ranges(ed_cal.text()) if ed_cal.text().strip() else None
        take_k = chk_k.isChecked()
        kmax = float(sp_kmax.value())
        cfg = self.quant_config()
        kw = {k: cfg.get(k) for k in ("gos", "use_low_loss", "beam_energy",
                                      "convergence_angle", "collection_angle",
                                      "free_edge_onsets")}
        kw["fit_ranges"] = qt.parse_ranges(ed_rfr.text()) or None
        if not kw["fit_ranges"]:
            self._warn("Bitte einen Fitbereich fuer den Referenz-Fit eintragen (z. B. 130-330). "
                       "Ohne Bereich wuerde der Referenz-Fit ueber die ganze "
                       "Energieachse laufen - die Referenz-Intensitaeten (und damit "
                       "die at% aller Proben, die sie nutzen) waeren falsch.")
            return
        if mode == "crossconv":
            if not (self.session.has_hl and self.session.has_ll):
                self._warn("Kreuzfaltung braucht High- UND Low-Loss dieser Probe.")
                return
            if not self.session.crossconv:
                ans = QMessageBox.question(
                    self, "Probe kreuzfalten?",
                    "High- und Low-Loss DIESER Session werden jetzt einmalig mit dem "
                    "Low-Loss der Referenz gefaltet (gleiche Aufloesung/Mehrfach-"
                    "streuung wie die Referenz). Bestehende Fits dieser Session "
                    "muessen danach neu gerechnet werden; Dicke und Dekonvolution "
                    "sind dann gesperrt.\n\nDicke bereits bestimmt: "
                    + ("ja" if self.session.thickness_tlambda is not None else "NEIN")
                    + "\n\nFortfahren?")
                if ans != QMessageBox.Yes:
                    return
        settings.remember_path(folder, "session")
        sample = self.session

        def fn():
            from ..core.session import EELSSession as _S
            ref_sess = _S.load(folder)
            ref = mlls.make_reference(
                ref_sess, els, fit_only=fo, mode=mode, tl_range=tl_range,
                sample_session=sample,
                kernel_range=(mlls.KERNEL_RANGE_EV[0], kmax),
                composition=comp, calib_fit_ranges=cal_ranges, **kw)
            applied = mlls.prepare_session(sample, ref)
            return ref, applied

        def on_done(res):
            ref, applied = res
            self._set_mlls_ref(ref, checked=True)
            info = mlls.reference_info(ref)
            self.log(f"MLLS-Referenz erzeugt: {mlls.describe(ref)}")
            if applied:
                self.log("Probe kreuzgefaltet (s. Protokoll) - bestehende Modelle "
                         "neu erstellen/fitten.")
            cal = info.get("calibration") or {}
            if cal.get("k_factors"):
                self.log("k-Faktoren aus der Referenz ("
                         + qt.format_reference(cal.get("reference_at") or {})
                         + f", Intensitaeten: {cal.get('intensity_source')}): "
                         + ", ".join(f"{e}={v:.3f}" for e, v in cal["k_factors"].items()))
                if take_k:
                    self._adopt_reference_k(cal)
            self.log("Naechster Schritt: 'δ-Scan …' (Versatz der Referenz pruefen und "
                     "fixieren), dann Modell erstellen. Fuer MoS2: S-Modell im "
                     "S-Kalibrierbereich, N-Modell (Mo+N, MLLS) z. B. 345-525 eV, "
                     "dann 'Kombinieren' mit k-Faktoren (Manual §8).")

        self.run_async(fn, on_done, "Erzeuge MLLS-Referenz (Referenz-Fit) ...")

    def _adopt_reference_k(self, cal: dict) -> None:
        """k-Faktoren der Referenz als Kalibrierung des aktuellen Modells setzen."""
        k = {str(e): float(v) for e, v in (cal.get("k_factors") or {}).items()}
        if not k:
            return
        ref_at = {str(e): float(v) for e, v in (cal.get("reference_at") or {}).items()}
        c = dict(self._calibration())
        c.update({"k_factors": k, "reference_at": ref_at,
                  "reference_text": qt.format_reference(ref_at),
                  "source": "MLLS reference composition", "enabled": True})
        self._set_calibration(c)
        if ref_at:
            self.ref_edit.setText(qt.format_reference(ref_at))
        self.chk_cal_apply.blockSignals(True)
        self.chk_cal_apply.setChecked(True)
        self.chk_cal_apply.blockSignals(False)
        self._show_k(k)

    def _mlls_scan(self) -> None:
        """δ-Scan: Abhaengigkeit der Zusammensetzung vom Referenz-Versatz."""
        if self.is_busy():
            return
        if self._mlls_ref is None:
            self._warn("Erst eine MLLS-Referenz erzeugen oder laden.")
            return
        if not self.session.has_hl:
            self._warn("Kein High-Loss geladen.")
            return
        from .mlls_scan_dialog import MllsShiftScanDialog
        self._scan_dialog = MllsShiftScanDialog(self, parent=self)
        self._scan_dialog.show()

    def _apply_fixed_shift(self, value) -> None:
        """Vom δ-Scan-Dialog: Versatz fest vorgeben (None = wieder frei)."""
        from ..core import mlls
        if self._mlls_ref is None:
            return
        self._set_mlls_ref(mlls.with_fixed_shift(self._mlls_ref, value), checked=True)
        self.log("MLLS-Referenz: Versatz " + (f"fest {value:+.2f} eV" if value is not None
                                              else "wieder frei (gefittet)")
                 + " - Modell neu erstellen, damit es wirkt.")

    def _mlls_load(self) -> None:
        from ..core import mlls
        path, _ = QFileDialog.getOpenFileName(
            self, "MLLS-Referenz laden", settings.last_dir("export"),
            "HyperSpy (*.hspy)")
        if not path:
            return
        import hyperspy.api as hs
        try:
            ref = hs.load(path)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"Laden fehlgeschlagen: {exc}")
            return
        if not mlls.reference_info(ref):
            folder = os.path.dirname(path)
            if os.path.exists(os.path.join(folder, "session.json")):
                ans = QMessageBox.question(
                    self, "Keine Referenzdatei",
                    "Diese Datei gehoert zu einer gespeicherten Session, ist aber "
                    "selbst keine MLLS-Referenz.\n\n"
                    f"Soll aus der Session\n{folder}\njetzt eine Referenz "
                    "erzeugt werden (wie 'Aus Session erzeugen …')?")
                if ans == QMessageBox.Yes:
                    self._mlls_make(folder)
                return
            self._warn("Die Datei ist kein MLLS-Referenzspektrum (metadata.MLLS "
                       "fehlt). Referenzdateien entstehen ueber 'Aus Session "
                       "erzeugen …' + 'Exportieren …'.")
            return
        info = mlls.reference_info(ref)
        if mlls.reference_mode(info) == "crossconv":
            cc = self.session.crossconv or {}
            if cc and not mlls._same_kernel(cc, info):
                self._warn("Diese Session ist bereits mit dem Low-Loss einer ANDEREN "
                           "Referenz kreuzgefaltet - die geladene Referenz passt "
                           "nicht. Rohdaten neu laden oder passende Referenz waehlen.")
                return
            src = info.get("kernel_sample_source")
            if src and src != getattr(self.session, "name", None):
                self.log(f"Hinweis: Referenz wurde fuer die Probe '{src}' "
                         "kreuzgefaltet (deren Low-Loss steckt im Muster). Fuer eine "
                         "andere Probe besser neu 'Aus Session erzeugen …'.")
            if not cc:
                self.log("Kreuzgefaltete Referenz: Die Probe (HL+LL) wird beim "
                         "naechsten 'Modell erstellen'/ROI-Fit einmalig mit dem "
                         "Low-Loss der Referenz gefaltet.")
        settings.remember_path(path, "export")
        self._set_mlls_ref(ref, checked=True)
        self.log(f"MLLS-Referenz geladen: {mlls.describe(ref)}")

    def _mlls_export(self) -> None:
        if self._mlls_ref is None:
            self._warn("Keine Referenz vorhanden.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "MLLS-Referenz exportieren",
            os.path.join(settings.last_dir("export"), "mlls_referenz.hspy"),
            "HyperSpy (*.hspy)")
        if not path:
            return
        settings.remember_path(path, "export")
        self._mlls_ref.save(path, overwrite=True)
        self.log(f"MLLS-Referenz gespeichert: {path}")

    @staticmethod
    def _is_explicit_from_params(p: dict) -> bool:
        return bool(p.get("explicit", False))

    def _fit_by_params(self, p: dict, whole: bool, method: str,
                       progress_cb=None) -> str:
        """Fittet das aktive Modell GENAU wie der Haupt-Fit-Knopf es mit diesen
        Parametern taete: expliziter Modus -> ``fit_explicit`` mit den
        gespeicherten Untergrund-/Kanten-Fenstern, sonst ``fit_model``.

        Wichtig fuer Warteschlange + PCA-Zwilling: sonst liefe ein explizit
        eingereihtes Modell als smart_fit ueber die VEREINIGUNG der Fenster
        (Untergrund + Kanten gemeinsam frei) - bei schmalen Fenstern wie
        Mo-N 360-430 eV entartet das (maxfev, keine Kovarianz). Rueckgabe:
        kurze Beschreibung fuers Log."""
        if self._is_explicit_from_params(p):
            bg = qt.parse_ranges(p.get("bg_range_text", ""))
            edges = qt.parse_ranges(p.get("edge_ranges_text", ""))
            if not bg or not edges:
                raise ValueError("Expliziter Modus, aber Background- oder "
                                 "Kanten-Bereich fehlt.")
            qt.fit_explicit(self.session, bg_range=bg[0], edge_ranges=edges,
                            whole_map=whole,
                            progress_cb=progress_cb if whole else None,
                            pre_edges_bg=bool(p.get("pre_edges_bg", False)))
            return (f"explizit (Untergrund {qt.format_ranges(bg[:1])}, "
                    f"Kanten {qt.format_ranges(edges)} eV)")
        qt.fit_model(self.session, whole_map=whole, method=method,
                     progress_cb=progress_cb if whole else None,
                     pre_edges_bg=bool(p.get("pre_edges_bg", False)))
        return f"automatisch ({method})"

    def _apply_edges(self) -> None:
        """Kantenpositionen der Elemente in die Spektren-Canvases einblenden."""
        from .edge_tools import element_edge_markers
        edges = element_edge_markers(self.current_elements(),
                                     all_subshells=self.chk_all_sub.isChecked())
        show = self.chk_edges.isChecked()
        for c in (self.canvas_preview, self.canvas_ranges):
            c.set_edge_markers(edges, show)

    # -- Darstellungs-Helfer -----------------------------------------
    def _clip(self):
        return (2, 98) if self.chk_percentile.isChecked() else None

    # ------------------------------------------------------------------
    # Karten-Anzeige-Einstellungen PRO MODELL (Farbskala, Maske, Glättung …)
    # ------------------------------------------------------------------
    def _capture_display(self) -> dict:
        """Aktuellen Zustand der Karten-Anzeige-Widgets als Dict."""
        hidden = [el for el, cb in self.elem_checks.items() if not cb.isChecked()]
        return {
            "cmap": self.cmap_combo.currentText(),
            "shared": self.chk_shared.isChecked(),
            "cols": self.spin_cols.value(),
            "percentile": self.chk_percentile.isChecked(),
            "mask": self.chk_mask.isChecked(),
            "mask_threshold": self.spin_mask.value(),
            "scalebar": self.chk_scalebar.isChecked(),
            "zero": self.chk_zero.isChecked(),
            "smooth": self.chk_smooth.isChecked(),
            "smooth_window": self.spin_smooth.value(),
            "renorm": self.chk_renorm.isChecked(),
            "thick_norm": self.thick_combo.currentData(),
            "thick_min_pct": self.spin_tmin.value(),
            "elements_hidden": hidden,
        }

    def _apply_display(self, d: dict) -> None:
        """Anzeige-Widgets aus einem gespeicherten Dict setzen (ohne Replot).

        Fehlende Keys kommen aus dem Pristine-Default - so bekommt ein Modell OHNE
        eigene Anzeige-Einstellungen die Standard-Anzeige statt der des vorher
        aktiven Modells. Die Element-Auswahl (welche Karten sichtbar) wird beim
        Neuaufbau der Element-Checkboxen (_refresh_elem_checks) angewandt.
        """
        merged = {**(self._default_display or {}), **(d or {})}
        pairs = [
            (self.cmap_combo, "cmap", "combo"),
            (self.chk_shared, "shared", "check"),
            (self.spin_cols, "cols", "spin"),
            (self.chk_percentile, "percentile", "check"),
            (self.chk_mask, "mask", "check"),
            (self.spin_mask, "mask_threshold", "spin"),
            (self.chk_scalebar, "scalebar", "check"),
            (self.chk_zero, "zero", "check"),
            (self.chk_smooth, "smooth", "check"),
            (self.spin_smooth, "smooth_window", "spin"),
            (self.chk_renorm, "renorm", "check"),
            (self.thick_combo, "thick_norm", "combo_data"),
            (self.spin_tmin, "thick_min_pct", "spin"),
        ]
        for w, key, kind in pairs:
            if key not in merged:
                continue
            w.blockSignals(True)
            try:
                if kind == "combo":
                    w.setCurrentText(str(merged[key]))
                elif kind == "combo_data":
                    idx = w.findData(merged[key])
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif kind == "check":
                    w.setChecked(bool(merged[key]))
                else:
                    w.setValue(int(merged[key]))
            finally:
                w.blockSignals(False)

    def _active_hidden_elements(self) -> set:
        """Ausgeblendete Elemente des aktiven Modells (aus der Anzeige-Bindung)."""
        try:
            disp = (self.session.get_model_instance().quant_params or {}).get(
                "display", {})
            return set(disp.get("elements_hidden", []))
        except Exception:  # noqa: BLE001
            return set()

    def _open_correlation(self) -> None:
        """Diagnose-Dialog: at%-Karten gegen die Dickenkarte korrelieren."""
        if not self.session.maps:
            self._warn("Bitte zuerst 'Karten berechnen'.")
            return
        if (self.session.thickness_tlambda is None
                and self.session.thickness_t is None):
            self._warn("Keine Dickenkarte vorhanden - bitte im Reiter "
                       "'Vorverarbeitung' zuerst die Dicke bestimmen.")
            return
        from .correlation_dialog import MapCorrelationDialog
        kind = getattr(self, "_last_map_kind", "at%")
        # Angezeigte (ggf. renormierte) Karten + gleiche Glättung wie in der
        # Anzeige -> fairer Vergleich (geglättete Roh-Karte vs. PCA-Karte).
        maps, label = self._display_maps()
        if self._tn_active():
            # Normierte Karten: nach der Normierung sollte r ≈ 0 sein.
            kind = label
        w = self._smoothing_window()
        maps = self._smooth_maps(maps)
        if w:
            kind = f"{kind} (geglättet {w}×{w})"
        # Referenz halten (nicht-modal), sonst GC.
        self._corr_dialog = MapCorrelationDialog(
            self.session, maps, kind,
            mask=self._compute_mask(), parent=self)
        self._corr_dialog.show()

    def _open_window_map(self) -> None:
        if not self.session.has_hl:
            self._warn("Kein High-Loss-Signal geladen.")
            return
        if self.is_busy():
            return
        from .window_map_dialog import WindowMapDialog
        # Referenz halten (nicht-modal), sonst GC.
        self._win_dialog = WindowMapDialog(
            self.session, self.current_elements(), self.log, parent=self)
        if getattr(self, "open_exclusion", None):
            self._win_dialog.panel.open_exclusion = self.open_exclusion
        self._win_dialog.show()

    def _exclusion_keep(self):
        """Behalten-Maske aus dem Pixel-Ausschluss (volles SI) oder None."""
        shape = None
        if self.session.maps:
            first = next(iter(self.session.maps.values()))
            shape = np.asarray(first.data).shape
        if shape is None or len(shape) != 2:
            shape = excl.nav_shape(self.session)
        return excl.keep_mask(self.session, shape) if shape else None

    def _compute_mask(self):
        """Behalten-Maske = Vakuum-Maske (falls an) ∩ Pixel-Ausschluss."""
        return excl.intersect(self._vacuum_mask(), self._exclusion_keep())

    def _vacuum_mask(self):
        """Bool-Maske (True=behalten) aus dem integrierten HL-Gesamtsignal."""
        if not self.chk_mask.isChecked() or not self.session.has_hl:
            return None
        sig = self.session.signal_hl
        total = np.asarray(
            sig.sum(sig.axes_manager.signal_axes).data, dtype=float)
        finite = total[np.isfinite(total)]
        if finite.size == 0:
            return None
        thr = np.percentile(finite, self.spin_mask.value())
        return total >= thr

    def _scalebar_info(self):
        if not self.chk_scalebar.isChecked() or not self.session.has_hl:
            return None
        nav = self.session.signal_hl.axes_manager.navigation_axes
        if not nav:
            return None
        return {"scale": float(nav[0].scale), "units": nav[0].units or "px"}

    def _refresh_rgb_combos(self):
        elements = list(self.session.maps.keys())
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
        # Profil-Karten-Auswahl
        cur = self.prof_map_combo.currentText()
        self.prof_map_combo.blockSignals(True)
        self.prof_map_combo.clear()
        self.prof_map_combo.addItems(elements)
        if cur in elements:
            self.prof_map_combo.setCurrentText(cur)
        self.prof_map_combo.blockSignals(False)
        self._show_profile_map()

    # -- Linienprofil ------------------------------------------------
    def _show_profile_map(self, name: str = None) -> None:
        if not self.session.maps:
            return
        name = name or self.prof_map_combo.currentText()
        if name not in self.session.maps:
            name = next(iter(self.session.maps))
        self.canvas_profile_map.plot_map(
            self.session.maps[name], cmap=self.cmap_combo.currentText(),
            title=f"{name} - Linie ziehen (2 Klicks)")

    def _on_line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        if not self.session.maps:
            return
        scale, units = 1.0, "px"
        if self.session.has_hl:
            nav = self.session.signal_hl.axes_manager.navigation_axes
            if nav:
                scale = float(nav[0].scale)
                units = nav[0].units or "px"
        series = []
        src, label = self._norm_source_maps()
        keep = self._exclusion_keep()
        for element, m in src.items():
            arr = np.asarray(getattr(m, "data", m), dtype=float)
            if keep is not None and keep.shape == arr.shape:
                arr = np.where(keep, arr, np.nan)   # ausgeschlossene Pixel
            dist, vals = insp.line_profile(arr, x0, y0, x1, y1)
            series.append((dist * scale, vals, element))
        self.canvas_profile.plot_xy_multi(
            series, xlabel=f"Distanz ({units})", ylabel=label)
        self.log(f"Linienprofil: ({x0:.0f},{y0:.0f}) -> ({x1:.0f},{y1:.0f}).")

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------
    def _update_estimate(self) -> None:
        if self.session.model is None:
            return
        try:
            n = int(self.session.model.axes_manager.navigation_size)
        except Exception:
            return
        per_px = 50.0 if self.chk_fine.isChecked() else (
            3.0 if self.method.currentIndex() == 0 else 1.3)
        total_s = n * per_px
        self.lbl_estimate.setText(
            f"~{n} Pixel. Geschaetzte Fit-Dauer der ganzen Karte: "
            f"ca. {total_s/60:.0f} min "
            f"({'mit' if self.chk_fine.isChecked() else 'ohne'} Feinstruktur).")

    @staticmethod
    def _spin(value, lo, hi, decimals=2) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setDecimals(decimals)
        s.setRange(lo, hi)
        s.setValue(value)
        return s

    def _warn(self, msg: str) -> None:
        QMessageBox.warning(self, "Hinweis", msg)

    def reset(self) -> None:
        """Anzeige und Felder freimachen (neue Session)."""
        for c in (self.canvas_maps, self.canvas_preview, self.canvas_ranges,
                  self.canvas_profile, self.canvas_profile_map):
            c.clear()
        self.lbl_res.setText("-")
        self.lbl_estimate.setText("")
        self._last_map_kind = "at%"
        for combo in (self.rgb_r, self.rgb_g, self.rgb_b, self.prof_map_combo):
            combo.blockSignals(True)
            combo.clear()
            combo.blockSignals(False)
        self.rgb_r.addItem("-")
        self.rgb_g.addItem("-")
        self.rgb_b.addItem("-")
        self._refresh_elem_checks()  # leert die Element-Checkboxen
        self._fit_queue = []
        self.queue_list.clear()
        # Modell-Combo leeren (wird bei refresh_after_load neu befuellt)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.blockSignals(False)
        self.ratio_panel.reset()

    def refresh_after_load(self) -> None:
        """Alle UI-Felder nach dem Laden einer Session wiederherstellen."""
        # Modell-Combo aufbauen
        self.ratio_panel.reset()
        self._refresh_model_combo()
        # UI aus dem aktiven Modell befuellen
        self._load_ui_from_model()
        # PCA-Bedienelemente an Verfuegbarkeit angleichen
        self._update_pca_controls()
        # Karten anzeigen, falls vorhanden
        if self.session.maps:
            self._refresh_elem_checks()
            self._replot_maps()

    def _update_pca_controls(self) -> None:
        """Fit-auf-PCA-Bedienelemente je nach Verfuegbarkeit aktivieren."""
        if not hasattr(self, "btn_pca_twin"):
            return
        has = self.session.has_hl_pca()
        self.btn_pca_twin.setEnabled(has)
        self.fit_source.setEnabled(has)
        if hasattr(self, "chk_queue_pca"):
            self.chk_queue_pca.setEnabled(has)
            if not has:
                self.chk_queue_pca.setChecked(False)
        if not has:
            self.fit_source.setCurrentIndex(0)  # Roh erzwingen

    def _get_or_add_model(self, name: str):
        """Modell ``name`` zum (Neu-)Fitten bereitstellen: ein bereits
        vorhandenes gleichnamiges Modell WIEDERVERWENDEN (überschreiben) statt ein
        Duplikat ``<name> (2)`` anzulegen. So überschreibt ein erneuter
        Warteschlangen-/Zwilling-Lauf desselben Namens das Modell wie erwartet
        (im Gegensatz zu „+ Neu", das bewusst ein eigenständiges Modell anlegt)."""
        if name in self.session.model_names():
            return self.session.set_active_model(name)
        return self.session.add_model(name)

    def _run_pca_twin(self, base_name: str = None) -> None:
        """Legt einen PCA-Zwilling des Basismodells an, fittet ihn + Karten.

        Reproduziert die Einstellungen des Basismodells, baut ein neues Modell
        '<Name> (PCA)' auf dem PCA-Signal, fittet die ganze Karte und rechnet die
        at%-Karten. Fuer den Roh<->PCA-Vergleich (kostet einen zweiten Fit).
        """
        if self.is_busy():
            return
        if not self.session.has_hl_pca():
            self._warn("Kein PCA-Signal vorhanden - erst in der Vorverarbeitung "
                       "'PCA-Zerlegung' + 'Rekonstruieren' ausfuehren.")
            return
        base = base_name or self.session.active_model_name()
        try:
            base_mi = self.session.get_model_instance(base)
        except KeyError:
            return
        cfg = self.quant_config(base)
        if not cfg or not cfg.get("elements"):
            self._warn(f"Modell '{base}' hat keine Elemente - erst ein Roh-Modell "
                       "erstellen und fitten.")
            return
        method = "fast" if "fast" in (cfg.get("method") or "") else "smart"
        twin_name = f"{base} (PCA)"
        base_params = dict(base_mi.quant_params or {})
        base_fit_only = list(base_mi.fit_only_elements or [])

        def fn(progress_cb=None):
            mi = self._get_or_add_model(twin_name)  # vorhandenen ueberschreiben
            beam = cfg.get("beam_energy")
            conv = cfg.get("convergence_angle")
            coll = cfg.get("collection_angle")
            if beam or conv or coll:
                qt.set_microscope_parameters(self.session, beam, conv, coll)
            qt.build_model(self.session, cfg["elements"], gos=cfg["gos"],
                           fit_ranges=cfg["fit_ranges"] or None,
                           fine_structure=cfg["fine_structure"],
                           use_low_loss=cfg["use_low_loss"],
                           free_edge_onsets=cfg.get("free_edge_onsets"),
                           source="pca", reference=cfg.get("reference"))
            # Parameter/Kalibrierung des Basismodells uebernehmen (Reproduktion).
            mi.fit_only_elements = base_fit_only
            p = dict(base_params)
            p["source_signal"] = "pca"
            # Anzeige vom Basismodell erben (gleiche Farbskala -> vergleichbar),
            # aber Glättung AUS: das PCA-Signal ist bereits entrauscht.
            disp = dict(p.get("display") or {})
            disp["smooth"] = False
            p["display"] = disp
            mi.quant_params = p
            # wie das Basismodell fitten (expliziter Modus bleibt explizit)
            self._fit_by_params(p, True, method, progress_cb)
            qt.compute_maps(self.session, as_atomic_percent=True,
                            exclude=cfg.get("exclude"),
                            k_factors=cfg.get("k_factors"))
            return mi.name

        def on_done(name):
            self._refresh_model_combo(select=name)
            self._load_ui_from_model()
            if self.session.maps:
                self._refresh_elem_checks()
                self._replot_maps()
            self.log(f"PCA-Zwilling '{name}' gefittet und Karten berechnet.")

        self.run_async(fn, on_done, f"Fitte PCA-Zwilling '{twin_name}' ...",
                       with_progress=True)

    # ------------------------------------------------------------------
    # Fit-Warteschlange (mehrere Modelle nacheinander - Uebernacht)
    # ------------------------------------------------------------------
    def _queue_config(self, name: str) -> dict:
        """Aktuelle UI-Einstellungen als eigenstaendige Warteschlangen-Konfig
        einfrieren (unabhaengig von spaeteren UI-Aenderungen)."""
        elements = qt.parse_elements(self.elements_edit.text())
        fit_only = [e for e in qt.parse_elements(self.fit_only_edit.text())
                    if e not in elements]
        all_elements = elements + fit_only
        if self._is_explicit():
            bg = qt.parse_ranges(self.bg_range.text())
            edges = qt.parse_ranges(self.edge_ranges.text())
            fr = ([bg[0]] + edges) if (bg and edges) else []
        else:
            fr = qt.parse_ranges(self.fit_ranges.text())
        cal = self._calibration()
        beam = self.beam.value() or None
        conv = self.conv.value() or None
        coll = self.coll.value() or None
        source = "pca" if self.fit_source.currentIndex() == 1 else "raw"
        method = "smart" if self.method.currentIndex() == 0 else "fast"
        free_onsets = self._onset_delta()
        quant_params = {
            "elements": elements, "fit_only_elements": fit_only,
            "gos": self.gos.currentText(),
            "fine_structure": self.chk_fine.isChecked(),
            "use_low_loss": self.chk_lowloss.isChecked(),
            "free_edge_onsets": free_onsets, "explicit": self._is_explicit(),
            "fit_ranges_text": self.fit_ranges.text(),
            "bg_range_text": self.bg_range.text(),
            "edge_ranges_text": self.edge_ranges.text(),
            "method": self.method.currentText(), "beam_energy": beam,
            "convergence_angle": conv, "collection_angle": coll,
            "calibration": cal, "source_signal": source,
            "mlls": self._mlls_reference() is not None,
            "pre_edges_bg": self.chk_pre_bg.isChecked(),
        }
        return {
            "reference": self._mlls_reference(),
            "name": name, "all_elements": all_elements, "fit_only": fit_only,
            "gos": self.gos.currentText(), "fit_ranges": fr,
            "fine_structure": self.chk_fine.isChecked(),
            "use_low_loss": self.chk_lowloss.isChecked(),
            "free_edge_onsets": free_onsets, "source": source, "method": method,
            "whole": self.rb_map.isChecked(),   # ganze Karte vs. Einzelpixel-Vorschau
            # Zusaetzlich einen PCA-Zwilling einreihen (nur sinnvoll bei Roh-Quelle
            # + vorhandenem PCA-Signal).
            "also_pca": (self.chk_queue_pca.isChecked() and source == "raw"
                         and self.session.has_hl_pca()),
            "beam": beam, "conv": conv, "coll": coll, "exclude": fit_only,
            "k_factors": (cal.get("k_factors") if cal.get("enabled") else None),
            "quant_params": quant_params,
        }

    def _add_to_queue(self) -> None:
        if not self.session.has_hl:
            self._warn("Bitte zuerst ein High-Loss-Signal laden.")
            return
        if not qt.parse_elements(self.elements_edit.text()):
            self._warn("Bitte mindestens ein Element angeben.")
            return
        if self.fit_source.currentIndex() == 1 and not self.session.has_hl_pca():
            self._warn("Fit-Signal 'PCA' gewaehlt, aber kein PCA-Signal vorhanden.")
            return
        existing = {it["name"] for it in self._fit_queue if it.get("kind") != "roi"}
        base = self.model_combo.currentText() or f"Modell {len(self._fit_queue) + 1}"
        default, i = base, 2
        while default in existing:
            default, i = f"{base} ({i})", i + 1
        name, ok = QInputDialog.getText(
            self, "Zur Warteschlange", "Modell-Name:", text=default)
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in existing:
            self._warn(f"'{name}' ist bereits in der Warteschlange.")
            return
        cfg = self._queue_config(name)
        self._fit_queue.append(cfg)
        self._refresh_queue_list()
        rng = qt.format_ranges(cfg["fit_ranges"]) if cfg["fit_ranges"] else "ganz"
        twin = " + PCA-Zwilling" if cfg.get("also_pca") else ""
        self.log(f"Warteschlange: '{name}' hinzugefuegt "
                 f"({','.join(cfg['all_elements'])}, "
                 f"{'PCA' if cfg['source'] == 'pca' else 'Roh'}, {rng} eV{twin}).")

    def enqueue_roi_map(self, roi_name: str, model_name: str) -> bool:
        """Pixelkarte ROI × Modell als Warteschlangen-Eintrag (Ziel „ROI“).

        Die Fit-Einstellungen des Modells werden JETZT eingefroren (wie bei
        „+ Zur Warteschlange“); gefittet wird mit „▶ Warteschlange fitten“.
        Mit „auch PCA-Zwilling“ folgt eine Pixelkarte „<Modell> (PCA)“."""
        if not self.session.has_hl:
            self._warn("Bitte zuerst ein High-Loss-Signal laden.")
            return False
        cfg = self.quant_config(model_name)
        if not cfg or not cfg.get("elements"):
            self._warn(f"Modell '{model_name}' hat keine Elemente.")
            return False
        if any(it.get("kind") == "roi" and it["roi"] == roi_name
               and it["name"] == model_name for it in self._fit_queue):
            self.log(f"Warteschlange: Pixelkarte „{roi_name}“ × '{model_name}' "
                     "ist bereits eingereiht.")
            return False
        try:
            qp = dict(self.session.get_model_instance(model_name).quant_params or {})
        except KeyError:
            qp = {}
        source = cfg.get("source", "raw")
        item = {
            "kind": "roi", "name": model_name, "roi": roi_name, "cfg": dict(cfg),
            "source": source, "all_elements": list(cfg["elements"]),
            "fit_ranges": list(cfg.get("fit_ranges") or []),
            "quant_params": qp, "free_edge_onsets": cfg.get("free_edge_onsets"),
            "also_pca": (self.chk_queue_pca.isChecked() and source == "raw"
                         and self.session.has_hl_pca()),
        }
        self._fit_queue.append(item)
        self._refresh_queue_list()
        twin = " + PCA-Zwilling" if item["also_pca"] else ""
        self.log(f"Warteschlange: Pixelkarte ROI „{roi_name}“ × '{model_name}' "
                 f"hinzugefuegt ({','.join(item['all_elements'])}, "
                 f"{'PCA' if source == 'pca' else 'Roh'}{twin}).")
        return True

    def _add_roi_maps_to_queue(self) -> None:
        """Dialog: Pixelkarten des aktiven Modells fuer gewaehlte ROIs einreihen."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QDialogButtonBox, QListWidgetItem
        from ..core import rois as roimod
        names = [r["name"] for r in roimod.rois(self.session)]
        if not names:
            self._warn("Noch keine ROI vorhanden - ROIs im Reiter „ROI“ anlegen.")
            return
        model_name = self.session.active_model_name()
        dlg = QDialog(self)
        dlg.setWindowTitle("ROI-Pixelkarten einreihen")
        v = QVBoxLayout(dlg)
        lab = QLabel(f"Pixelkarten mit den aktuellen Einstellungen von "
                     f"'{model_name}' für diese ROIs einreihen:")
        lab.setWordWrap(True)
        v.addWidget(lab)
        lst = QListWidget()
        for n in names:
            it = QListWidgetItem(n)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            lst.addItem(it)
        v.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec_() != QDialog.Accepted:
            return
        chosen = [lst.item(i).text() for i in range(lst.count())
                  if lst.item(i).checkState() == Qt.Checked]
        for roi_name in chosen:
            self.enqueue_roi_map(roi_name, model_name)

    def _remove_from_queue(self) -> None:
        row = self.queue_list.currentRow()
        if 0 <= row < len(self._fit_queue):
            it = self._fit_queue.pop(row)
            self._refresh_queue_list()
            self.log(f"Warteschlange: '{it['name']}' entfernt.")

    def _clear_queue(self) -> None:
        self._fit_queue = []
        self._refresh_queue_list()

    def _refresh_queue_list(self) -> None:
        self.queue_list.clear()
        for it in self._fit_queue:
            src = "PCA" if it["source"] == "pca" else "Roh"
            if it.get("kind") == "roi":
                twin = "  (+ PCA-Zwilling)" if it.get("also_pca") else ""
                self.queue_list.addItem(
                    f"{it['name']}  ·  {','.join(it['all_elements'])}  ·  {src}  ·  "
                    f"Pixelkarte ROI „{it['roi']}“{twin}")
                continue
            rng = qt.format_ranges(it["fit_ranges"]) if it["fit_ranges"] else "ganz"
            mode = "ganze Karte" if it.get("whole", True) else "Pixel-Vorschau"
            twin = "  (+ PCA-Zwilling)" if it.get("also_pca") else ""
            # Eingefrorene Einstellung sichtbar machen: spaetere Aenderungen am
            # Haken wirken NICHT auf bereits eingereihte Eintraege.
            d = it.get("free_edge_onsets")
            onset = f"  ·  Onset-Kal. ±{d:g} eV" if d else ""
            qp = it.get("quant_params") or {}
            if self._is_explicit_from_params(qp):
                bg = qt.parse_ranges(qp.get("bg_range_text", ""))
                ed = qt.parse_ranges(qp.get("edge_ranges_text", ""))
                rng_txt = (f"explizit: UG {qt.format_ranges(bg[:1])} | "
                           f"Kanten {qt.format_ranges(ed)} eV")
            else:
                rng_txt = f"{rng} eV"
            self.queue_list.addItem(
                f"{it['name']}  ·  {','.join(it['all_elements'])}  ·  {src}  ·  "
                f"{rng_txt}  ·  {mode}{onset}{twin}")

    def _expand_queue(self, queue: list) -> list:
        """Eintraege mit ``also_pca`` um einen PCA-Zwilling ergaenzen.

        Der Zwilling ist ein regulaerer Queue-Eintrag (Quelle 'pca', Name
        '<Name> (PCA)', sonst identisch) und wird DIREKT nach dem Roh-Eintrag
        gefittet - so nutzt er die vorhandene Queue-/Ueberschreib-Mechanik.
        """
        out = []
        for item in queue:
            out.append(item)
            if (item.get("also_pca") and item["source"] == "raw"
                    and self.session.has_hl_pca()):
                twin = dict(item)
                twin["name"] = f"{item['name']} (PCA)"
                twin["source"] = "pca"
                twin["also_pca"] = False
                qp = dict(item.get("quant_params") or {})
                qp["source_signal"] = "pca"
                twin["quant_params"] = qp
                if item.get("kind") == "roi":
                    twin["cfg"] = dict(item["cfg"], source="pca")
                out.append(twin)
        return out

    def _run_queue(self) -> None:
        if self.is_busy():
            return
        if not self._fit_queue:
            self._warn("Die Warteschlange ist leer.")
            return
        if not self.session.has_hl:
            self._warn("Kein High-Loss-Signal geladen.")
            return
        # Snapshot + PCA-Zwillinge einfuegen (Eintraege mit 'also_pca').
        queue = self._expand_queue(list(self._fit_queue))
        self._queue_results = []
        # Ziel-Pixel fuer Einzelpixel-Vorschau-Eintraege = aktuelles Pixel
        # (zuletzt im Pixel-Inspektor angeklickt). ALLE Vorschau-Eintraege werden
        # an DEMSELBEN Pixel gefittet -> direkt vergleichbar.
        try:
            self._queue_pixel = tuple(
                int(i) for i in self.session.signal_hl.axes_manager.indices)
        except Exception:  # noqa: BLE001
            self._queue_pixel = (0, 0)
        self.log(f"Fit-Warteschlange gestartet: {len(queue)} Modell(e).")
        if any(not it.get("whole", True) for it in queue):
            self.log(f"  Pixel-Vorschau-Eintraege werden an Pixel "
                     f"{self._queue_pixel} gefittet.")
        self._run_queue_step(queue, 0)

    def _set_model_pixel(self, model, idx) -> None:
        """Setzt den aktuellen Pixel-Index eines Modells (auf die Nav-Groesse
        begrenzt) - fuer Einzelpixel-Vorschau-Fits der Warteschlange."""
        try:
            am = model.axes_manager
            nav = am.navigation_shape
            if not nav:
                return
            am.indices = tuple(
                max(0, min(int(idx[k]) if k < len(idx) else 0, int(nav[k]) - 1))
                for k in range(len(nav)))
        except Exception:  # noqa: BLE001
            pass

    def _run_queue_step(self, queue: list, idx: int) -> None:
        """Fittet die Modelle der Warteschlange nacheinander (verkettet ueber
        on_done). Ein Fehler bei einem Modell stoppt die anderen NICHT; Abbruch
        stoppt die Kette (bereits fertige Modelle bleiben erhalten)."""
        if idx >= len(queue):
            self._fit_queue = []
            self._refresh_queue_list()
            self._refresh_model_combo()
            self._load_ui_from_model()
            if self.session.maps:
                self._refresh_elem_checks()
                self._replot_maps()
            ok = [r for r in self._queue_results if r[1]]
            fail = [r for r in self._queue_results if not r[1]]
            msg = (f"Fit-Warteschlange fertig: {len(ok)}/"
                   f"{len(self._queue_results)} Modelle gefittet.")
            if fail:
                msg += " Fehlgeschlagen: " + "; ".join(
                    f"{n} ({e})" for n, _, e in fail)
            self.log(msg)
            if self.on_queue_done:
                try:
                    self.on_queue_done()
                except Exception:  # noqa: BLE001 - Anzeige darf nicht scheitern
                    pass
            return

        item = queue[idx]
        name = item["name"]
        from ..core.worker import FitCancelled
        if item.get("kind") == "roi":
            self._run_queue_roi_step(queue, idx)
            return
        self.log(f"Warteschlange {idx + 1}/{len(queue)}: fitte '{name}' ...")

        # Wurde das Modell NEU angelegt oder ein vorhandenes ueberschrieben?
        # (bestimmt, ob es bei Fehler/Abbruch entfernt werden darf).
        existed = name in self.session.model_names()

        def fn(progress_cb=None):
            try:
                mi = self._get_or_add_model(name)  # vorhandenen ueberschreiben
                if item["beam"] or item["conv"] or item["coll"]:
                    qt.set_microscope_parameters(
                        self.session, item["beam"], item["conv"], item["coll"])
                qt.build_model(self.session, item["all_elements"], gos=item["gos"],
                               fit_ranges=item["fit_ranges"] or None,
                               fine_structure=item["fine_structure"],
                               use_low_loss=item["use_low_loss"],
                               free_edge_onsets=item["free_edge_onsets"],
                               source=item["source"],
                               reference=item.get("reference"))
                mi.fit_only_elements = list(item["fit_only"])
                mi.quant_params = dict(item["quant_params"])
                if item.get("whole", True):
                    how = self._fit_by_params(mi.quant_params, True,
                                              item["method"], progress_cb)
                    qt.compute_maps(self.session, as_atomic_percent=True,
                                    exclude=item["exclude"],
                                    k_factors=item["k_factors"])
                else:
                    # Einzelpixel-Vorschau: am gemeinsamen Ziel-Pixel fitten,
                    # KEINE Karten (dient dem Modell-Vergleich im Pixel-Inspektor).
                    self._set_model_pixel(self.session.model, self._queue_pixel)
                    how = self._fit_by_params(mi.quant_params, False,
                                              item["method"])
                return (name, True, how)
            except FitCancelled:
                # Abbruch -> Kette stoppen. NUR ein NEU angelegtes (unvollstaendig
                # abgebrochenes) Modell entfernen - ein ueberschriebenes vorhandenes
                # NICHT (sonst Datenverlust). Fertige frueherer Schritte bleiben.
                if not existed:
                    try:
                        self.session.remove_model(name)
                    except Exception:  # noqa: BLE001
                        pass
                raise
            except Exception as exc:  # noqa: BLE001 - Modell-Fehler isolieren
                # NEU angelegtes fehlgeschlagenes Modell entfernen (vorhandenes
                # ueberschriebenes NICHT loeschen).
                if not existed:
                    try:
                        self.session.remove_model(name)
                    except Exception:  # noqa: BLE001
                        pass
                return (name, False, str(exc))

        def on_done(result):
            self._queue_results.append(result)
            if not result[1]:
                self.log(f"  '{result[0]}' FEHLGESCHLAGEN: {result[2]} "
                         "(Warteschlange laeuft weiter).")
            elif result[2]:
                self.log(f"  '{result[0]}' gefittet: {result[2]}.")
            self._run_queue_step(queue, idx + 1)

        self.run_async(fn, on_done,
                       f"Warteschlange {idx + 1}/{len(queue)}: '{name}' ...",
                       with_progress=True)

    def _run_queue_roi_step(self, queue: list, idx: int) -> None:
        """Warteschlangen-Eintrag mit Ziel „Pixelkarte ROI“: nur die ROI
        pixelweise fitten (Modell der ganzen Karte bleibt unberuehrt)."""
        from ..core import rois as roimod
        from ..core.worker import FitCancelled
        item = queue[idx]
        name, roi_name = item["name"], item["roi"]
        label = f"{name} · ROI {roi_name}"
        self.log(f"Warteschlange {idx + 1}/{len(queue)}: Pixelkarte ROI "
                 f"„{roi_name}“ × '{name}' ...")

        def fn(progress_cb=None):
            try:
                # Modell-Definition fuer den Zwilling anlegen, falls es ihn
                # noch nicht gibt (nur Einstellungen, kein Ganzkarten-Fit).
                if name not in self.session.model_names() and item.get("quant_params"):
                    from ..core.session import ModelInstance
                    mi = ModelInstance(name)
                    mi.quant_params = dict(item["quant_params"])
                    mi.elements = [e for e in item["all_elements"]
                                   if e not in (item["cfg"].get("exclude") or [])]
                    mi.fit_only_elements = list(item["cfg"].get("exclude") or [])
                    mi.source_signal = item["source"]
                    self.session._models[name] = mi
                roimod.fit_pixel_map(self.session, roi_name, name, item["cfg"],
                                     progress_cb=progress_cb)
                return (label, True, "Pixelkarte")
            except FitCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - Eintrag isolieren
                return (label, False, str(exc))

        def on_done(result):
            self._queue_results.append(result)
            if not result[1]:
                self.log(f"  '{result[0]}' FEHLGESCHLAGEN: {result[2]} "
                         "(Warteschlange laeuft weiter).")
            else:
                self.log(f"  '{result[0]}': Pixelkarte gespeichert.")
            self._run_queue_step(queue, idx + 1)

        self.run_async(fn, on_done,
                       f"Warteschlange {idx + 1}/{len(queue)}: ROI „{roi_name}“ "
                       f"× '{name}' ...", with_progress=True)

    # ------------------------------------------------------------------
    # Modell-Management (Selector, Neu, Umbenennen, Loeschen)
    # ------------------------------------------------------------------

    def _refresh_model_combo(self, select: str = None) -> None:
        """Modell-ComboBox an die aktuellen Session-Modelle angleichen."""
        names = self.session.model_names()
        if not names:
            self.session.add_model("_default")
            names = self.session.model_names()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(names)
        target = select or self.session.active_model_name()
        if target in names:
            self.model_combo.setCurrentText(target)
        self.model_combo.blockSignals(False)
        self.ratio_panel.mark_dirty()

    def _on_model_selected(self, index: int) -> None:
        """Wird aufgerufen, wenn der Benutzer ein anderes Modell waehlt."""
        if self._switching_model:
            return
        name = self.model_combo.currentText()
        if not name or name == self.session.active_model_name():
            return
        self._switching_model = True
        try:
            # 1) Aktuellen UI-Zustand ins jetzt-noch-aktive Modell sichern
            self._save_ui_to_model()
            # 2) Neues Modell aktivieren
            self.session.set_active_model(name)
            # 3) UI aus neuem Modell befuellen
            self._load_ui_from_model()
            # 4) Karten aktualisieren
            if self.session.maps:
                self._refresh_elem_checks()
                self._replot_maps()
            else:
                self.canvas_maps.clear()
                for cb in list(self.elem_checks.values()):
                    self._elem_check_host.removeWidget(cb)
                    cb.setParent(None)
                self.elem_checks = {}
                self._refresh_rgb_combos()
                self.lbl_res.setText("-")
            self.log(f"Modell gewechselt: '{name}'.")
        finally:
            self._switching_model = False

    def _save_ui_to_model(self) -> None:
        """Speichert die aktuellen UI-Felder in die aktive ModelInstance."""
        mi = self.session.get_model_instance()
        elements = qt.parse_elements(self.elements_edit.text())
        fit_only = [e for e in qt.parse_elements(self.fit_only_edit.text())
                    if e not in elements]
        mi.elements = elements
        mi.fit_only_elements = fit_only
        beam = self.beam.value() or None
        conv = self.conv.value() or None
        coll = self.coll.value() or None
        cal = self._calibration()
        mi.quant_params = {
            "elements": elements,
            "fit_only_elements": fit_only,
            "gos": self.gos.currentText(),
            "fine_structure": self.chk_fine.isChecked(),
            "use_low_loss": self.chk_lowloss.isChecked(),
            # pro Modell merken - sonst nimmt der Modellwechsel den Haken des
            # vorherigen Modells mit (und der PCA-Zwilling verliert ihn).
            "free_edge_onsets": self._onset_delta(),
            "explicit": self._is_explicit(),
            "fit_ranges_text": self.fit_ranges.text(),
            "bg_range_text": self.bg_range.text(),
            "edge_ranges_text": self.edge_ranges.text(),
            "method": self.method.currentText(),
            "beam_energy": beam,
            "convergence_angle": conv,
            "collection_angle": coll,
            "calibration": cal,
            "display": self._capture_display(),
            "mlls": self._mlls_reference() is not None,
            "source_signal": ("pca" if self.fit_source.currentIndex() == 1
                              else "raw"),
            "pre_edges_bg": self.chk_pre_bg.isChecked(),
            **({"template": (mi.quant_params or {})["template"]}
               if (mi.quant_params or {}).get("template") else {}),
        }
        mi.mlls_reference = self._mlls_ref

    def _load_ui_from_model(self) -> None:
        """Befuellt die UI-Felder aus der aktiven ModelInstance."""
        mi = self.session.get_model_instance()
        p = mi.quant_params or {}
        # Elemente: Nur-Fit-Elemente NICHT in die Quant-Auswahl mischen.
        # ``quant_params["elements"]`` ist die massgebliche Quant-Liste;
        # ``mi.elements`` enthaelt nach ``build_model`` ALLE Elemente (Quant +
        # Nur-Fit) - direkt uebernommen wuerden die Nur-Fit-Elemente sonst
        # faelschlich in die Quantifizierung rutschen (beim Laden/PCA-Zwilling).
        fit_only = list(mi.fit_only_elements or p.get("fit_only_elements", []))
        at_elems = p.get("elements")
        if at_elems is None:
            at_elems = [e for e in (mi.elements or []) if e not in fit_only]
        self.elements_edit.setText(", ".join(at_elems))
        self.fit_only_edit.setText(", ".join(fit_only))
        # Modell / GOS / Feinstruktur
        self.gos.setCurrentText(p.get("gos", "dft"))
        self.chk_fine.setChecked(bool(p.get("fine_structure", False)))
        # Fehlt der Schluessel (Modell/Vorlage aus aelterer Version): altes
        # Verhalten (aus), damit gespeicherte Ergebnisse reproduzierbar bleiben.
        self.chk_pre_bg.setChecked(bool(p.get("pre_edges_bg", False)))
        self.chk_lowloss.setChecked(bool(p.get("use_low_loss", True)))
        self._set_onset_delta(p.get("free_edge_onsets"))
        self.mode.setCurrentIndex(1 if p.get("explicit") else 0)
        self.fit_ranges.setText(p.get("fit_ranges_text", ""))
        self.bg_range.setText(p.get("bg_range_text", ""))
        self.edge_ranges.setText(p.get("edge_ranges_text", ""))
        if p.get("method"):
            self.method.setCurrentText(p["method"])
        self._set_mlls_ref(getattr(mi, "mlls_reference", None),
                           checked=bool(p.get("mlls")))
        # Fit-Quelle des Modells anzeigen (roh/PCA).
        src = getattr(mi, "source_signal", None) or p.get("source_signal", "raw")
        self.fit_source.setCurrentIndex(1 if src == "pca" else 0)
        for key, spin in (("beam_energy", self.beam),
                          ("convergence_angle", self.conv),
                          ("collection_angle", self.coll)):
            spin.setValue(p.get(key) or 0.0)
        # Kalibrierung
        cal = p.get("calibration") or {}
        self.ref_edit.setText(cal.get("reference_text", ""))
        self.chk_cal_mask.setChecked(bool(cal.get("use_mask", True)))
        self.chk_cal_apply.blockSignals(True)
        self.chk_cal_apply.setChecked(bool(cal.get("enabled", False)))
        self.chk_cal_apply.blockSignals(False)
        if cal.get("k_factors"):
            self._show_k(cal["k_factors"])
        else:
            self.lbl_k.setText("k-Faktoren: -")
        # Karten-Anzeige-Einstellungen dieses Modells wiederherstellen (Farbskala,
        # Maske, Glättung, …). Element-Auswahl folgt beim _refresh_elem_checks.
        self._apply_display(p.get("display"))
        self._update_mode_visibility()
        self._apply_edges()
        self._update_template_status()

    # ------------------------------------------------------------------
    # Modell-Vorlagen
    # ------------------------------------------------------------------
    def _ui_settings(self) -> dict:
        """Modellrelevante Einstellungen, wie sie gerade in der UI stehen."""
        elements = qt.parse_elements(self.elements_edit.text())
        fit_only = [e for e in qt.parse_elements(self.fit_only_edit.text())
                    if e not in elements]
        return {
            "elements": elements,
            "fit_only_elements": fit_only,
            "gos": self.gos.currentText(),
            "fine_structure": self.chk_fine.isChecked(),
            "use_low_loss": self.chk_lowloss.isChecked(),
            "free_edge_onsets": self._onset_delta(),
            "explicit": self._is_explicit(),
            "fit_ranges_text": self.fit_ranges.text(),
            "bg_range_text": self.bg_range.text(),
            "edge_ranges_text": self.edge_ranges.text(),
            "method": self.method.currentText(),
            "beam_energy": self.beam.value() or None,
            "convergence_angle": self.conv.value() or None,
            "collection_angle": self.coll.value() or None,
            "source_signal": ("pca" if self.fit_source.currentIndex() == 1
                              else "raw"),
            "mlls": self.chk_mlls.isChecked(),
            "calibration": self._calibration(),
            "pre_edges_bg": self.chk_pre_bg.isChecked(),
        }

    def _template_info(self):
        return (self.session.quant_params or {}).get("template")

    def _connect_template_watch(self) -> None:
        """Statuszeile live nachfuehren, wenn eine Einstellung geaendert wird."""
        upd = lambda *_: self._update_template_status()  # noqa: E731
        for w in (self.elements_edit, self.fit_only_edit, self.fit_ranges,
                  self.bg_range, self.edge_ranges):
            w.textChanged.connect(upd)
        for w in (self.gos, self.method, self.mode, self.fit_source):
            w.currentIndexChanged.connect(upd)
        for w in (self.chk_fine, self.chk_lowloss, self.chk_mlls,
                  self.chk_free_onsets, self.chk_cal_apply, self.chk_pre_bg):
            w.toggled.connect(upd)
        for w in (self.beam, self.conv, self.coll, self.spin_onset_delta):
            w.valueChanged.connect(upd)

    @staticmethod
    def _template_status_text(st) -> str:
        if not st:
            return "Vorlage: keine"
        if st["unchanged"]:
            return (f"Vorlage „{st['name']}“ (Fingerabdruck {st['fingerprint']}) "
                    "- Einstellungen unverändert ✓")
        return (f"⚠ Abweichend von Vorlage „{st['name']}“: "
                f"{', '.join(st['differences']) or 'Einstellungen'} "
                f"(jetzt {st['current']}, Vorlage {st['fingerprint']})")

    def _update_template_status(self):
        """Statuszeile aktualisieren; liefert den Status (oder None)."""
        if not hasattr(self, "lbl_template"):
            return None
        from ..core import model_template as mt
        info = self._template_info()
        st = mt.template_status(self._ui_settings(), info)
        self.lbl_template.setText(self._template_status_text(st))
        color = ("" if not st else "color: #1a7f37;" if st["unchanged"]
                 else "color: #9a6700; font-weight: bold;")
        self.lbl_template.setStyleSheet(color)
        return st

    def _save_template(self) -> None:
        from PyQt5.QtWidgets import QInputDialog
        from ..core import model_template as mt

        settings_now = self._ui_settings()
        if not settings_now["elements"]:
            self._warn("Das Modell hat keine Elemente - nichts zu speichern.")
            return
        info = self._template_info() or {}
        default = info.get("name") or self.session.active_model_name()
        if default == "_default":
            default = "+".join(settings_now["elements"])
        name, ok = QInputDialog.getText(
            self, "Modell-Vorlage speichern", "Name der Vorlage:", text=default)
        if not ok or not name.strip():
            return
        name = name.strip()
        safe = "".join(c if c.isalnum() or c in "-_+" else "_" for c in name)
        path, _ = QFileDialog.getSaveFileName(
            self, "Modell-Vorlage speichern",
            os.path.join(settings.last_dir("template"), f"{safe}.eelsmodel.json"),
            "EELS-Modell-Vorlage (*.eelsmodel.json);;JSON (*.json)")
        if not path:
            return
        settings.remember_path(path, "template")
        tpl = mt.make_template(settings_now, name)
        try:
            mt.save_template(path, tpl)
        except OSError as exc:
            self._warn(f"Vorlage konnte nicht gespeichert werden:\n{exc}")
            return
        self._attach_template(tpl)
        self.session.record("model_template_saved", "Model template saved",
                            model=self.session.active_model_name(),
                            template=name, file=path,
                            template_fingerprint=tpl["fingerprint"])
        self.log(f"Modell-Vorlage „{name}“ gespeichert "
                 f"(Fingerabdruck {tpl['fingerprint']}): {path}")

    def _attach_template(self, tpl: dict) -> None:
        """Vorlage dem aktiven Modell zuordnen (fuer den Status-Vergleich)."""
        self.session.quant_params = {
            **(self.session.quant_params or {}),
            "template": {"name": tpl["name"], "fingerprint": tpl["fingerprint"],
                         "settings": tpl["settings"]},
        }
        self._update_template_status()

    def _load_template(self) -> None:
        from ..core import model_template as mt

        path, _ = QFileDialog.getOpenFileName(
            self, "Modell-Vorlage laden", settings.last_dir("template"),
            "EELS-Modell-Vorlage (*.eelsmodel.json *.json);;Alle Dateien (*.*)")
        if not path:
            return
        settings.remember_path(path, "template")
        try:
            tpl = mt.load_template(path)
        except (OSError, ValueError) as exc:
            self._warn(f"Vorlage nicht lesbar:\n{exc}")
            return
        s_tpl = tpl["settings"]

        # Ziel: aktives Modell, solange es noch keine Ergebnisse hat; sonst ein
        # neues Modell - bestehende Fits/Karten werden nie ueberschrieben.
        self._save_ui_to_model()
        mi = self.session.get_model_instance()
        if mi.model is not None or self.session.maps:
            mi = self.session.add_model(tpl["name"])
            self._refresh_model_combo(select=mi.name)
        elif self.session.active_model_name() == "_default":
            try:
                self.session.rename_model("_default", tpl["name"])
                self._refresh_model_combo(select=tpl["name"])
                mi = self.session.get_model_instance()
            except ValueError:
                pass
        keep = {k: v for k, v in (mi.quant_params or {}).items()
                if k == "display"}
        mi.quant_params = {**keep, **s_tpl,
                           "template": {"name": tpl["name"],
                                        "fingerprint": tpl["fingerprint"],
                                        "settings": s_tpl}}
        mi.elements = list(s_tpl.get("elements") or [])
        mi.fit_only_elements = list(s_tpl.get("fit_only_elements") or [])
        mi.source_signal = s_tpl.get("source_signal", "raw")
        self._switching_model = True
        try:
            self._load_ui_from_model()
        finally:
            self._switching_model = False
        self._update_pca_controls()

        hints = []
        if tpl.get("edited"):
            hints.append("Die Datei wurde nach dem Speichern von Hand "
                         "verändert (Fingerabdruck passt nicht).")
        if s_tpl.get("source_signal") == "pca" and not self.session.has_hl_pca():
            hints.append("Die Vorlage fittet auf PCA-entrauschten Daten - "
                         "zuerst in der Vorverarbeitung die PCA rekonstruieren.")
        if s_tpl.get("mlls") and self._mlls_ref is None:
            hints.append("Die Vorlage nutzt ein MLLS-Referenzspektrum - bitte "
                         "die Referenz separat laden.")
        st = self._update_template_status()
        self.session.record("model_template_loaded", "Model template loaded",
                            model=self.session.active_model_name(),
                            template=tpl["name"], file=path,
                            template_fingerprint=tpl["fingerprint"],
                            edited_file=bool(tpl.get("edited")))
        self.log(f"Modell-Vorlage „{tpl['name']}“ geladen "
                 f"(Fingerabdruck {tpl['fingerprint']}) -> Modell "
                 f"'{self.session.active_model_name()}'. Jetzt 'Modell erstellen'.")
        if hints or (st and not st["unchanged"]):
            msg = list(hints)
            if st and not st["unchanged"]:
                msg.append("Nicht alles ließ sich übernehmen: "
                           + ", ".join(st["differences"]))
            QMessageBox.information(self, "Vorlage geladen", "\n\n".join(msg))

    def _new_model(self) -> None:
        """Neues, leeres Modell anlegen."""
        from PyQt5.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(
            self, "Neues Modell", "Name des neuen Modells:",
            text=f"Modell {len(self.session.model_names()) + 1}")
        if not ok or not name.strip():
            return
        name = name.strip()
        # Aktuellen Zustand zuerst sichern
        self._save_ui_to_model()
        mi = self.session.add_model(name)
        self._refresh_model_combo(select=mi.name)
        # UI leeren fuer das neue Modell
        self.elements_edit.setText("")
        self.fit_only_edit.setText("")
        self.fit_ranges.setText("")
        self.bg_range.setText("")
        self.edge_ranges.setText("")
        self.ref_edit.setText("")
        self.chk_fine.setChecked(False)
        self.chk_pre_bg.setChecked(True)
        self.chk_lowloss.setChecked(True)
        self._set_onset_delta(None)
        self.lbl_k.setText("k-Faktoren: -")
        self.lbl_res.setText("-")
        self.lbl_estimate.setText("")
        self.canvas_maps.clear()
        for cb in list(self.elem_checks.values()):
            self._elem_check_host.removeWidget(cb)
            cb.setParent(None)
        self.elem_checks = {}
        self._refresh_rgb_combos()
        self.log(f"Neues Modell angelegt: '{mi.name}'.")

    def _rename_model(self) -> None:
        """Aktuelles Modell umbenennen."""
        from PyQt5.QtWidgets import QInputDialog
        old_name = self.session.active_model_name()
        new_name, ok = QInputDialog.getText(
            self, "Modell umbenennen", "Neuer Name:", text=old_name)
        if not ok or not new_name.strip() or new_name.strip() == old_name:
            return
        new_name = new_name.strip()
        try:
            self.session.rename_model(old_name, new_name)
        except ValueError as e:
            self._warn(str(e))
            return
        self._refresh_model_combo(select=new_name)
        self.log(f"Modell umbenannt: '{old_name}' -> '{new_name}'.")

    def _delete_model(self) -> None:
        """Aktuelles Modell loeschen (nach Bestaetigung)."""
        name = self.session.active_model_name()
        if len(self.session.model_names()) <= 1:
            self._warn("Mindestens ein Modell muss erhalten bleiben.")
            return
        if QMessageBox.question(
                self, "Modell loeschen",
                f"Modell '{name}' und alle zugehoerigen Karten loeschen?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.session.remove_model(name)
        except (ValueError, KeyError) as e:
            self._warn(str(e))
            return
        self._refresh_model_combo()
        self._load_ui_from_model()
        if self.session.maps:
            self._refresh_elem_checks()
            self._replot_maps()
        else:
            self.canvas_maps.clear()
            for cb in list(self.elem_checks.values()):
                self._elem_check_host.removeWidget(cb)
                cb.setParent(None)
            self.elem_checks = {}
        self.log(f"Modell geloescht: '{name}'.")
