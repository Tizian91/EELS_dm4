"""Reiter „ROI".

Arbeitsablauf: **ROI anlegen/auswaehlen → Modell waehlen → Analyse.**

- ROIs sind benannte Rechtecke (``session.rois``, s. :mod:`..core.rois`), die
  dauerhaft im Navigator eingeblendet und mit der Session gespeichert werden.
- **Mittelspektrum fitten**: mittelt die ROI zu einem Spektrum (Rohdaten) und
  fittet es mit den Einstellungen des gewaehlten Modells -> at% ± σ. Das
  Ergebnis gehoert zum Paar ROI × Modell; so laesst sich eine ROI mit mehreren
  Modellen auswerten und mehrere ROIs vergleichen (Ergebnistabelle, CSV).
- **ROI-Karte fitten**: fittet nur den Ausschnitt pixelweise (eigenes Modell,
  z. B. mit Feinstruktur) und zeigt die Karten mit denselben Werkzeugen wie die
  Vollkarten. (Derzeit eine ROI-Karte je Session.)

Das Einblenden der ROI-Karte ins Uebersichtsbild sitzt im Reiter
„Uebersichtsbilder" (Overlay-Quelle „ROI-Karte"). Einstellungen (Elemente,
Bereiche, GOS, Feinstruktur, Kalibrierung) kommen aus dem Quantifizierungs-Reiter.
"""

from __future__ import annotations

import os
from typing import Callable, Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QBrush, QColor, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import elnes_recipe as erm
from ..core import inspect as insp
from ..core import quantification as qmod
from ..core import rois as roimod
from ..core.session import EELSSession
from . import settings
from .layout_helpers import make_split_layout
from .elnes_panel import ElnesPanel
from .map_display import MapDisplayPanel
from .ratio_panel import RatioPanel
from .mpl_canvas import ImageCanvas, SpectrumCanvas


def _swatch(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class RoiTab(QWidget):
    def __init__(self, session: EELSSession, run_async: Callable,
                 log: Callable[[str], None], parent: QWidget = None) -> None:
        super().__init__(parent)
        self.session = session
        self.run_async = run_async
        self.log = log
        self.is_busy = lambda: False
        self.get_quant_config = None   # vom Hauptfenster gesetzt
        # enqueue_roi_map(roi, modell) -> bool: Pixelkarte in die Fit-
        # Warteschlange des Quant-Reiters stellen (vom Hauptfenster gesetzt).
        self.enqueue_roi_map = None
        self._rect = None              # gezogenes, (noch) nicht gespeichertes Rechteck
        self._current: Optional[str] = None   # Name der ausgewaehlten ROI
        self._filling = False          # verhindert Rueckkopplung Liste/Tabelle
        self._elnes: list = []         # berechnete Netto-Kanten (transient)
        self._map_sel = None           # (roi, modell) der angezeigten Pixelkarte

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_view(), init_left=310))

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)

        # 1. ROI
        g_roi = QGroupBox("1. ROI")
        vr = QVBoxLayout(g_roi)
        hint = QLabel("Rechteck im Navigator ziehen, dann als ROI speichern. "
                      "Gespeicherte ROIs bleiben eingeblendet; Klick in der "
                      "Liste wählt sie aus.")
        hint.setWordWrap(True)
        vr.addWidget(hint)
        self.roi_list = QListWidget()
        self.roi_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.roi_list.currentItemChanged.connect(self._on_roi_selected)
        vr.addWidget(self.roi_list, 1)
        row = QHBoxLayout()
        self.btn_add = QPushButton("+ Auswahl als ROI")
        self.btn_add.setToolTip("Das gerade gezogene Rechteck als benannte ROI "
                                "speichern.")
        self.btn_add.setEnabled(False)
        self.btn_add.clicked.connect(self._add_roi)
        row.addWidget(self.btn_add)
        btn_ren = QPushButton("Umbenennen")
        btn_ren.clicked.connect(self._rename_roi)
        row.addWidget(btn_ren)
        btn_del = QPushButton("Löschen")
        btn_del.clicked.connect(self._delete_roi)
        row.addWidget(btn_del)
        vr.addLayout(row)
        btn_whole = QPushButton("+ Gesamte Karte als ROI")
        btn_whole.setToolTip(
            "ROI über das ganze Spektrenbild (ausgeschlossene Pixel werden "
            "nicht mitgemittelt) - z. B. als Bezug für ELNES-Vergleiche.")
        btn_whole.clicked.connect(self._add_whole)
        vr.addWidget(btn_whole)
        btn_thick = QPushButton("Dickenkarte der ROI …")
        btn_thick.setToolTip(
            "Dickenkarte (t/λ, ggf. t in nm) nur für das Rechteck der gewählten "
            "ROI zeigen und exportieren (CSV x, y, Wert / Figuren-Editor) - "
            "ohne Fit, auch für ROIs ohne Pixelkarte.")
        btn_thick.clicked.connect(self._show_roi_thickness)
        vr.addWidget(btn_thick)
        vr.addLayout(self._build_tl_window())
        v.addWidget(g_roi, 1)

        # 2. Modell
        g_mod = QGroupBox("2. Modell")
        vm = QVBoxLayout(g_mod)
        self.cfg_model_combo = QComboBox()
        self.cfg_model_combo.setToolTip(
            "Welches Quantifizierungsmodell liefert die Fit-Einstellungen\n"
            "(Elemente, GOS, Bereiche, Feinstruktur, Kalibrierung)?")
        self.cfg_model_combo.currentIndexChanged.connect(
            lambda *_: (self._sync_elnes_elements(), self._show_mean_preview()))
        vm.addWidget(self.cfg_model_combo)
        self.chk_all_models = QCheckBox("Mittelspektrum mit allen Modellen fitten")
        self.chk_all_models.setToolTip(
            "Die ROI nacheinander mit jedem Modell der Session auswerten, das "
            "Elemente hat - Ergebnisse stehen danach nebeneinander in der Tabelle.")
        vm.addWidget(self.chk_all_models)
        v.addWidget(g_mod)

        # 3. Analyse
        g_an = QGroupBox("3. Analyse")
        va = QVBoxLayout(g_an)
        self.btn_fit_spec = QPushButton("Mittelspektrum fitten (at% ± σ)")
        self.btn_fit_spec.setToolTip(
            "Mittelt die ROI zu EINEM Spektrum (Rohdaten, hohes S/N) und fittet "
            "es mit den Einstellungen des Modells. Schnell. Ist das Modell als "
            "Karte gefittet, wird die Karte im selben ROI gegengeprüft.")
        self.btn_fit_spec.setEnabled(False)
        self.btn_fit_spec.clicked.connect(self._fit_spectrum)
        va.addWidget(self.btn_fit_spec)
        self.btn_fit = QPushButton("ROI-Karte fitten (pixelweise)")
        self.btn_fit.setToolTip("Fittet NUR die ROI pixelweise mit den "
                                "Einstellungen des Modells (inkl. Feinstruktur). "
                                "Langsamer; Fortschritt unten. Je ROI x Modell "
                                "wird eine Karte gespeichert (ein neuer Fit "
                                "desselben Paares ersetzt nur diese).")
        self.btn_fit.setEnabled(False)
        self.btn_fit.clicked.connect(self._fit)
        fit_row = QHBoxLayout()
        fit_row.addWidget(self.btn_fit, 1)
        self.btn_fit_queue = QPushButton("+ Warteschlange")
        self.btn_fit_queue.setToolTip(
            "Die Pixelkarte NICHT jetzt fitten, sondern in die Fit-Warteschlange\n"
            "(Reiter Quantifizierung) stellen - z. B. teure Feinstruktur-Fits\n"
            "über Nacht. Einstellungen werden jetzt eingefroren. Mit „allen\n"
            "Modellen“: ein Eintrag je Modell.")
        self.btn_fit_queue.setEnabled(False)
        self.btn_fit_queue.clicked.connect(self._queue_fit)
        fit_row.addWidget(self.btn_fit_queue)
        va.addLayout(fit_row)
        self.lbl = QLabel("-")
        self.lbl.setWordWrap(True)
        self.lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        va.addWidget(self.lbl)
        v.addWidget(g_an)

        # 4. Netto-Kante (ELNES)
        g_el = QGroupBox("4. Netto-Kante (ELNES)")
        ve = QVBoxLayout(g_el)
        rr = QHBoxLayout()
        btn_rl = QPushButton("Rezept laden …")
        btn_rl.setToolTip(
            "ELNES-Rezept laden: legt je Element Methode, Untergrund-Fenster "
            "und Normierfenster fest, damit Netto-Kanten verschiedener Proben "
            "mit denselben Einstellungen entstehen. Abweichungen werden "
            "gewarnt, nicht gesperrt. Das Rezept wird mit der Session "
            "gespeichert.")
        btn_rl.clicked.connect(self._load_recipe)
        rr.addWidget(btn_rl)
        btn_rs = QPushButton("Rezept speichern …")
        btn_rs.setToolTip("Aktuelle Einstellungen je Element (vorbelegt aus "
                          "Rezept bzw. Eingaben) als ELNES-Rezept speichern.")
        btn_rs.clicked.connect(self._save_recipe)
        rr.addWidget(btn_rs)
        self.btn_recipe_off = QPushButton("Lösen")
        self.btn_recipe_off.setToolTip("Aktives Rezept von der Session lösen.")
        self.btn_recipe_off.clicked.connect(self._release_recipe)
        self.btn_recipe_off.setEnabled(False)
        rr.addWidget(self.btn_recipe_off)
        rr.addStretch(1)
        ve.addLayout(rr)
        self.lbl_recipe = QLabel("Rezept: keins")
        self.lbl_recipe.setWordWrap(True)
        ve.addWidget(self.lbl_recipe)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Element:"))
        self.elnes_el = QComboBox()
        self.elnes_el.setToolTip("Element, dessen Kante isoliert wird "
                                 "(Daten − Untergrund − Nachbarkanten).")
        self.elnes_el.currentIndexChanged.connect(
            lambda *_: self._apply_recipe_element())
        r1.addWidget(self.elnes_el, 1)
        ve.addLayout(r1)
        self.elnes_method = QComboBox()
        self.elnes_method.addItem("Modell (voll − Element)", "model")
        self.elnes_method.addItem("Vorkanten-Power-Law", "preedge")
        self.elnes_method.setToolTip(
            "Wie Untergrund (und Nachbarkanten) abgezogen werden:\n"
            "• Modell: voller Fit mit ALLEN Elementen, dann Daten − (Modell ohne "
            "die Kanten des Elements). Nötig bei überlappenden Kanten "
            "(N-K auf Mo-M2,3).\n"
            "• Vorkanten-Power-Law: Power-Law-Fit 30–3 eV vor der Kante, "
            "extrapoliert. Sauberste ELNES für frei stehende Kanten (S-L2,3 in "
            "MoS2) - gültig nur bis zur nächsten Kante.")
        ve.addWidget(self.elnes_method)
        rw = QHBoxLayout()
        self.lbl_pre = QLabel("Vorkanten-Fenster: Onset")
        rw.addWidget(self.lbl_pre)
        self.pre_lo = QDoubleSpinBox()
        self.pre_hi = QDoubleSpinBox()
        for sb, val in ((self.pre_lo, -30.0), (self.pre_hi, -3.0)):
            sb.setRange(-200.0, 0.0)
            sb.setDecimals(1)
            sb.setSingleStep(1.0)
            sb.setValue(val)
            sb.setSuffix(" eV")
            sb.valueChanged.connect(lambda *_: self._update_recipe_status())
            sb.setToolTip("Fenster für den Power-Law-Fit relativ zum Onset der "
                          "Kante (negativ = davor). Standard −30 … −3 eV. "
                          "Darf keine andere Kante enthalten.")
            rw.addWidget(sb)
        rw.addStretch(1)
        ve.addLayout(rw)
        self.elnes_method.currentIndexChanged.connect(
            lambda *_: (self._sync_preedge_enabled(),
                        self._update_recipe_status()))
        self._sync_preedge_enabled()
        r2 = QHBoxLayout()
        self.btn_elnes = QPushButton("Gewählte ROI")
        self.btn_elnes.setToolTip(
            "Netto-Kante im Mittelspektrum der ausgewählten ROI berechnen "
            "(Vorschau im Reiter „ELNES“; immer über ALLE Pixel der ROI "
            "gemittelt, Fit-Signal des Modells). Modell = Auswahl unter 2.")
        self.btn_elnes.setEnabled(False)
        self.btn_elnes.clicked.connect(lambda: self._compute_elnes(False))
        r2.addWidget(self.btn_elnes)
        btn_all = QPushButton("Alle ROIs")
        btn_all.setToolTip("Netto-Kante für jede ROI berechnen und überlagern "
                           "(z. B. Pore vs. Matrix vs. Gesamte Karte).")
        btn_all.clicked.connect(lambda: self._compute_elnes(True))
        r2.addWidget(btn_all)
        ve.addLayout(r2)
        r3 = QHBoxLayout()
        self.btn_elnes_hold = QPushButton("Festhalten")
        self.btn_elnes_hold.setToolTip(
            "Die aktuelle Vorschau (gestrichelt im Reiter „ELNES“) mit ihren "
            "Einstellungen in die Liste übernehmen - wird mit der Session "
            "gespeichert.")
        self.btn_elnes_hold.setEnabled(False)
        self.btn_elnes_hold.clicked.connect(self._hold_elnes)
        r3.addWidget(self.btn_elnes_hold)
        btn_clr = QPushButton("Vorschau verwerfen")
        btn_clr.clicked.connect(self._clear_elnes)
        r3.addWidget(btn_clr)
        ve.addLayout(r3)
        self.lbl_elnes = QLabel("")
        self.lbl_elnes.setWordWrap(True)
        ve.addWidget(self.lbl_elnes)
        v.addWidget(g_el)

        # ROI-Karten-Anzeige
        g_map = QGroupBox("ROI-Karte: Anzeige")
        vk = QVBoxLayout(g_map)
        rk = QHBoxLayout()
        rk.addWidget(QLabel("Karte:"))
        self.map_combo = QComboBox()
        self.map_combo.setToolTip(
            "Gespeicherte Pixelkarten (ROI · Modell). Auch per Klick auf eine "
            "Tabellenzeile mit Karte wählbar.")
        self.map_combo.currentIndexChanged.connect(self._on_map_combo)
        rk.addWidget(self.map_combo, 1)
        self.btn_map_del = QPushButton("Löschen")
        self.btn_map_del.setToolTip("Die angezeigte Pixelkarte verwerfen.")
        self.btn_map_del.setEnabled(False)
        self.btn_map_del.clicked.connect(self._delete_map)
        rk.addWidget(self.btn_map_del)
        vk.addLayout(rk)
        self.rb_at = QRadioButton("Atomprozent (at%)")
        self.rb_int = QRadioButton("Roh-Intensitaet")
        self.rb_unc = QRadioButton("Unsicherheit σ(at%)")
        self.rb_at.setChecked(True)
        for rb in (self.rb_at, self.rb_int, self.rb_unc):
            rb.toggled.connect(self._replot)
            vk.addWidget(rb)
        tip = QLabel("Einblenden ins Übersichtsbild: Reiter „Übersichtsbilder\" "
                     "(Overlay-Quelle „ROI-Karte\", dort ROI · Modell wählen).")
        tip.setWordWrap(True)
        vk.addWidget(tip)
        v.addWidget(g_map)
        return panel

    def _build_tl_window(self) -> QVBoxLayout:
        """t/λ-Fenster der gewaehlten ROI (Pixel stark abweichender Dicke raus)."""
        box = QVBoxLayout()
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("t/λ-Fenster:"))
        self.tl_mode = QComboBox()
        self.tl_mode.addItem("aus", None)
        self.tl_mode.addItem("Median ± %", "rel")
        self.tl_mode.addItem("absolut", "abs")
        self.tl_mode.setToolTip(
            "Nur Pixel mit passender Dicke mitteln (braucht die Dickenkarte):\n"
            "• Median ± %: um den Median der ROI - wirft stark abweichende "
            "Pixel (dicke Säulen, Löcher) heraus.\n"
            "• absolut: t/λ von–bis - z. B. gleiche Dicke in mehreren Proben.\n"
            "Ausgeschlossene Pixel (Pixel-Ausschluss) fehlen immer.")
        self.tl_mode.currentIndexChanged.connect(self._on_tl_mode)
        r1.addWidget(self.tl_mode, 1)
        self.btn_tl = QPushButton("Anwenden")
        self.btn_tl.clicked.connect(self._apply_tl)
        r1.addWidget(self.btn_tl)
        box.addLayout(r1)
        r2 = QHBoxLayout()
        self.tl_frac = QDoubleSpinBox()
        self.tl_frac.setRange(1.0, 100.0)
        self.tl_frac.setValue(15.0)
        self.tl_frac.setSuffix(" %")
        self.tl_frac.setDecimals(0)
        r2.addWidget(self.tl_frac)
        self.tl_lo = QDoubleSpinBox()
        self.tl_hi = QDoubleSpinBox()
        for sp in (self.tl_lo, self.tl_hi):
            sp.setRange(0.0, 10.0)
            sp.setDecimals(2)
            sp.setSingleStep(0.05)
        self.tl_lo.setPrefix("von ")
        self.tl_hi.setPrefix("bis ")
        r2.addWidget(self.tl_lo)
        r2.addWidget(self.tl_hi)
        box.addLayout(r2)
        self.lbl_sel = QLabel("")
        self.lbl_sel.setWordWrap(True)
        self.lbl_sel.setStyleSheet("color: #666;")
        box.addWidget(self.lbl_sel)
        self._on_tl_mode()
        return box

    def _on_tl_mode(self, *_) -> None:
        mode = self.tl_mode.currentData()
        self.tl_frac.setVisible(mode == "rel")
        self.tl_lo.setVisible(mode == "abs")
        self.tl_hi.setVisible(mode == "abs")

    def _load_tl_widgets(self) -> None:
        """Fenster der gewaehlten ROI in die Bedienelemente laden."""
        r = roimod.get(self.session, self._current) if self._current else None
        w = (r or {}).get("tl_window") or {}
        for wd in (self.tl_mode, self.tl_frac, self.tl_lo, self.tl_hi):
            wd.blockSignals(True)
        self.tl_mode.setCurrentIndex(max(0, self.tl_mode.findData(w.get("mode"))))
        if w.get("mode") == "rel":
            self.tl_frac.setValue(100.0 * float(w.get("frac", 0.15)))
        if w.get("mode") == "abs":
            self.tl_lo.setValue(float(w["lo"]))
            self.tl_hi.setValue(float(w["hi"]))
        elif r is not None:
            # Vorschlag fuer „absolut": Median der ROI ± 15 %
            try:
                lo, hi = roimod.tl_range(
                    self.session, dict(r, tl_window={"mode": "rel",
                                                      "frac": 0.15}))
                self.tl_lo.setValue(lo)
                self.tl_hi.setValue(hi)
            except Exception:  # noqa: BLE001 - keine Dickenkarte
                pass
        for wd in (self.tl_mode, self.tl_frac, self.tl_lo, self.tl_hi):
            wd.blockSignals(False)
        self._on_tl_mode()
        self.lbl_sel.setText(roimod.selection_text(self.session, r) if r else "")

    def _apply_tl(self) -> None:
        if self._current is None:
            QMessageBox.information(self, "Hinweis", "Bitte zuerst eine ROI "
                                    "auswählen (oder anlegen).")
            return
        mode = self.tl_mode.currentData()
        if mode == "rel":
            window = {"mode": "rel", "frac": self.tl_frac.value() / 100.0}
        elif mode == "abs":
            window = {"mode": "abs", "lo": self.tl_lo.value(),
                      "hi": self.tl_hi.value()}
        else:
            window = None
        try:
            info = roimod.set_tl_window(self.session, self._current, window)
        except ValueError as exc:
            msg = str(exc)
            if mode == "rel" and "Keine Pixel" in msg:
                msg += ("\n\nDer Median liegt zwischen zwei Dickenstufen (die "
                        "ROI besteht etwa zur Hälfte aus dicken und dünnen "
                        "Pixeln). Ein „absolutes“ Fenster oder ein größerer "
                        "Prozentwert hilft.")
            QMessageBox.warning(self, "t/λ-Fenster", msg)
            return
        self.log(f"ROI „{self._current}“: " + (info.get("text") or
                 "kein t/λ-Fenster") + ".")
        self._refresh_list(select=self._current)
        self.lbl.setText(self._roi_summary(roimod.get(self.session, self._current)))
        self._load_tl_widgets()
        self._show_mean_preview()
        self._replot()

    def _build_view(self) -> QWidget:
        # Links: Navigator (ROIs) oben, Mittel-Spektrum unten. Rechts: Reiter
        # Ergebnistabelle (ROI x Modell) und ROI-Karte.
        split = QSplitter(Qt.Horizontal)
        left = QSplitter(Qt.Vertical)
        self.canvas_nav = ImageCanvas()
        self.canvas_nav.enable_rect_selection(self._on_rect)
        self.canvas_nav.set_rect_active(True)
        self.canvas_mean = SpectrumCanvas()
        left.addWidget(self.canvas_nav)
        left.addWidget(self.canvas_mean)
        left.setChildrenCollapsible(False)
        left.setSizes([420, 320])

        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(self._build_table(), "Ergebnisse (ROI × Modell)")
        self.panel = MapDisplayPanel(
            self.log,
            signal_provider=self._roi_signal,
            export_meta_provider=self._export_meta,
            thickness_provider=self._roi_thickness,
            model_provider=self._roi_model_name,
            exclusion_provider=self._roi_exclusion,
            extra_maps_provider=self._roi_thickness_maps)
        # Scrollbar: das Panel ist breit; ohne Huelle wuerde seine Mindest-
        # breite (auch unsichtbar) den Navigator zusammendruecken.
        self._panel_scroll = QScrollArea()
        self._panel_scroll.setWidgetResizable(True)
        self._panel_scroll.setWidget(self.panel)
        self.right_tabs.addTab(self._panel_scroll, "ROI-Karte")
        self.ratio_panel = RatioPanel(
            lambda: self.session, lambda *a, **k: self.run_async(*a, **k),
            self.log, roi_mode=True, is_busy=lambda: self.is_busy())
        self.right_tabs.addTab(self.ratio_panel, "Verhältnisse")
        self.elnes_panel = ElnesPanel(lambda: self.session, self.log,
                                      elements_provider=self._model_elements)
        self.elnes_panel.on_hold = self._after_elnes_hold
        self.elnes_panel.on_norm_changed = self._update_recipe_status
        self.right_tabs.addTab(self.elnes_panel, "ELNES")
        split.addWidget(left)
        split.addWidget(self.right_tabs)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([560, 560])
        return split

    def _build_table(self) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_table_selected)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setMinimumWidth(240)
        v.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.lbl_table = QLabel("Noch keine Ergebnisse. ROI wählen → Modell → "
                                "„Mittelspektrum fitten\".")
        self.lbl_table.setWordWrap(True)
        row.addWidget(self.lbl_table, 1)
        btn_csv = QPushButton("Tabelle als CSV …")
        btn_csv.clicked.connect(self._export_csv)
        row.addWidget(btn_csv)
        v.addLayout(row)
        return wrap

    # ------------------------------------------------------------------
    # Provider fuer das Karten-Panel (ROI-Karte)
    # ------------------------------------------------------------------
    def _sel_map(self):
        """``(kartensession, loc)`` der angezeigten Pixelkarte oder (None, None)."""
        if not self._map_sel:
            return None, None
        return roimod.get_map(self.session, *self._map_sel)

    def _roi_signal(self):
        """HL-Signal der ROI-Karte (fuer Maske/Massstab im Anzeige-Panel)."""
        roi, _ = self._sel_map()
        if roi is not None and roi.has_hl:
            return roi.signal_hl
        return None

    def _roi_thickness(self):
        """Dickenkarte der Vollkarte, auf die ROI-Karte zugeschnitten (oder None)."""
        _, loc = self._sel_map()
        if not loc or len(loc) != 4:
            return None
        return qmod.thickness_reference(self.session, loc=loc)

    def _roi_thickness_maps(self) -> dict:
        """Dickenkarten (t/λ, t [nm]) auf den Ausschnitt der ROI-Karte."""
        _, loc = self._sel_map()
        if not loc or len(loc) != 4:
            return {}
        return {k: s.data for k, s in
                roimod.thickness_maps(self.session, loc=loc).items()}

    def _roi_exclusion(self, shape):
        """Ausschluss + t/λ-Fenster der ROI, auf die ROI-Karte zugeschnitten."""
        _, loc = self._sel_map()
        if not loc or len(loc) != 4:
            return None
        return roimod.map_keep_mask(self.session, self._map_sel[0], shape, loc)

    def _roi_model_name(self):
        """Modellname fuer Kennzeichnung/Dicken-Normierung der ROI-Karte."""
        return self._map_sel[1] if self._map_sel else None

    def _export_meta(self) -> dict:
        _, loc = self._sel_map()
        roi, model = self._map_sel or ("", "")
        return {"quelle": "ROI-Karte", "roi_position": str(loc), "roi": roi,
                "modell": model}

    # ------------------------------------------------------------------
    # ROI-Verwaltung
    # ------------------------------------------------------------------
    def refresh_navigator(self) -> None:
        if not self.session.has_hl:
            return
        self.canvas_nav.plot_map(insp.navigator_image(self.session.signal_hl),
                                 cmap="gray", title="Navigator - ROI ziehen")
        self.canvas_nav.set_rect_active(True)
        self._update_boxes()

    def _update_boxes(self) -> None:
        boxes = []
        for r in roimod.rois(self.session):
            x0, y0, x1, y1 = roimod.rect(r)
            sel = r["name"] == self._current
            boxes.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1,
                          "color": r.get("color"), "label": r["name"],
                          "selected": sel,
                          "drop": roimod.dropped_pixels(self.session, r)
                          if sel else None})
        self.canvas_nav.set_boxes(boxes)

    def _refresh_list(self, select: Optional[str] = None) -> None:
        target = select if select is not None else self._current
        self._filling = True
        try:
            self.roi_list.clear()
            for r in roimod.rois(self.session):
                n_res = len(r.get("results") or {})
                txt = (f"{r['name']}   ({roimod.label(r)}, "
                       f"{roimod.n_pixels(r, self.session)} px"
                       + (f", {n_res} Ergebnis{'se' if n_res != 1 else ''}"
                          if n_res else "")
                       + (f", {len(r['maps'])} Karte{'n' if len(r['maps']) != 1 else ''}"
                          if r.get("maps") else "") + ")")
                it = QListWidgetItem(_swatch(r.get("color") or "#888888"), txt)
                it.setData(Qt.UserRole, r["name"])
                self.roi_list.addItem(it)
                if r["name"] == target:
                    self.roi_list.setCurrentItem(it)
        finally:
            self._filling = False
        if target not in roimod.names(self.session):
            self._current = None
        self._update_buttons()
        self._update_boxes()
        # Verhaeltnisse: ROI-Auswahl (Pixelkarten) und Status angleichen.
        self.ratio_panel.mark_dirty()

    def _update_buttons(self) -> None:
        has_target = self._current is not None or self._rect is not None
        self.btn_fit_spec.setEnabled(has_target)
        self.btn_fit.setEnabled(has_target)
        self.btn_fit_queue.setEnabled(has_target and bool(self.enqueue_roi_map))
        self.btn_elnes.setEnabled(has_target)
        self.btn_add.setEnabled(self._rect is not None)
        for wd in (self.tl_mode, self.tl_frac, self.tl_lo, self.tl_hi,
                   self.btn_tl):
            wd.setEnabled(self._current is not None)

    def _on_rect(self, x0, y0, x1, y1) -> None:
        """Neues Rechteck gezogen -> noch unbenannte Auswahl."""
        self._rect = (x0, y0, x1, y1)
        self._current = None
        self._filling = True
        self.roi_list.clearSelection()
        self.roi_list.setCurrentItem(None)
        self._filling = False
        a, c, b, d = roimod.clamp_rect(self.session, x0, y0, x1, y1)
        self.lbl.setText(f"Neue Auswahl: x {a}–{b}, y {c}–{d}. "
                         "→ „+ Auswahl als ROI\" (oder direkt fitten: wird dann "
                         "automatisch als ROI gespeichert).")
        self._update_buttons()
        self._update_boxes()
        self._show_mean_preview()

    def _on_roi_selected(self, cur, _prev=None) -> None:
        if self._filling:
            return
        name = cur.data(Qt.UserRole) if cur is not None else None
        self._current = name
        if name is not None:
            self._rect = None
            r = roimod.get(self.session, name)
            self.lbl.setText(self._roi_summary(r))
            self.ratio_panel.set_roi(name)
        self._load_tl_widgets()
        self._update_buttons()
        self._update_boxes()
        self._show_mean_preview()

    def _roi_summary(self, r: dict) -> str:
        res = r.get("results") or {}
        lines = [f"ROI „{r['name']}“: {roimod.label(r)}, "
                 f"{roimod.n_pixels(r, self.session)} px"]
        sel = roimod.selection_text(self.session, r)
        if sel:
            lines.append(f"Auswahl: {sel}")
        for mname, rr in res.items():
            lines.append(f"• {mname}: " + ", ".join(
                f"{el} {v:.1f} ± {rr.get('sigma', {}).get(el, 0.0):.1f}"
                for el, v in rr.get("at", {}).items()))
        maps = list((r.get("maps") or {}))
        if maps:
            lines.append("Pixelkarten: " + ", ".join(maps))
        if not res and not maps:
            lines.append("Noch nicht ausgewertet.")
        return "\n".join(lines)

    def _add_roi(self, *_args, name: Optional[str] = None) -> Optional[str]:
        """Gezogenes Rechteck als ROI speichern; gibt den Namen zurueck."""
        if self._rect is None:
            return None
        if name is None:
            name, ok = QInputDialog.getText(
                self, "ROI speichern", "Name der ROI:",
                text=roimod.suggest_name(self.session))
            if not ok:
                return None
        r = roimod.add(self.session, name, *self._rect)
        self._rect = None
        self._current = r["name"]
        self._refresh_list(select=r["name"])
        self.lbl.setText(self._roi_summary(r))
        self.log(f"ROI „{r['name']}“ gespeichert ({roimod.label(r)}).")
        return r["name"]

    def _show_roi_thickness(self) -> None:
        if self._current is None:
            QMessageBox.information(self, "Hinweis", "Bitte zuerst eine ROI wählen.")
            return
        if self.is_busy():
            QMessageBox.information(self, "Hinweis", "Bitte warten, bis die "
                                    "laufende Berechnung fertig ist.")
            return
        from .roi_thickness_dialog import RoiThicknessDialog
        try:
            dlg = RoiThicknessDialog(self.session, self._current, self.log, self)
        except ValueError as exc:
            QMessageBox.information(self, "Hinweis", str(exc))
            return
        if getattr(self, "_thick_dlg", None) is not None:
            self._thick_dlg.close()
        self._thick_dlg = dlg
        dlg.show()

    def _rename_roi(self) -> None:
        if self._current is None:
            return
        new, ok = QInputDialog.getText(self, "ROI umbenennen", "Neuer Name:",
                                       text=self._current)
        if not ok or not new.strip() or new.strip() == self._current:
            return
        try:
            roimod.rename(self.session, self._current, new)
        except ValueError as exc:
            QMessageBox.warning(self, "Hinweis", str(exc))
            return
        old = self._current
        self._current = new.strip()
        for e in self._elnes:
            if e["roi"] == old:
                e["roi"] = self._current
        self.elnes_panel.refresh()
        if self._map_sel and self._map_sel[0] == old:
            self._map_sel = (self._current, self._map_sel[1])
        self._refresh_list(select=self._current)
        self._refresh_table()
        self._sync_map_combo()
        self._plot_elnes()

    def _delete_roi(self) -> None:
        if self._current is None:
            return
        r = roimod.get(self.session, self._current)
        n = len(r.get("results") or {})
        nm = len(r.get("maps") or {})
        msg = f"ROI „{r['name']}“ löschen?"
        if n or nm:
            msg += (f"\n\nDabei gehen {n} Ergebnis(se) und {nm} Pixelkarte(n) "
                    "dieser ROI verloren.")
        if QMessageBox.question(self, "ROI löschen", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        roimod.remove(self.session, r["name"])
        self._elnes = [e for e in self._elnes if e["roi"] != r["name"]]
        self._plot_elnes()
        self.log(f"ROI „{r['name']}“ gelöscht.")
        self._current = None
        self._refresh_list()
        self._refresh_table()
        self._sync_map_combo()
        self._replot()
        self.lbl.setText("-")

    def _target_rect(self):
        """Rechteck der ausgewaehlten ROI bzw. der ungespeicherten Auswahl."""
        if self._current is not None:
            return roimod.rect(roimod.get(self.session, self._current))
        return self._rect

    def _ensure_roi(self) -> Optional[str]:
        """Analyse braucht ein ROI-Objekt: Auswahl ggf. automatisch speichern."""
        if self._current is not None:
            return self._current
        if self._rect is not None:
            return self._add_roi(name=roimod.suggest_name(self.session))
        return None

    # ------------------------------------------------------------------
    # Vorschau
    # ------------------------------------------------------------------
    def _show_mean_preview(self) -> None:
        """Mittleres Spektrum + mittlere Modellkurve ueber die ROI (kein Fit).

        Signal-Mittel folgt der globalen HL-Anzeigequelle (roh/PCA). Die
        Modellkurve stammt aus dem BEREITS gefitteten Vollkarten-Modell, sonst
        (falls vorhanden) aus der Pixelkarte dieser ROI x Modell.
        """
        r = self._target_rect()
        if self.is_busy() or r is None or not self.session.has_hl:
            return
        x0, y0, x1, y1 = r
        mask = None
        if self._current is not None:
            try:
                m = roimod.mask_for(self.session,
                                    roimod.get(self.session, self._current))
                mask = None if isinstance(m, str) else m
            except ValueError:
                mask = None
        model_name = self.cfg_model_combo.currentText() or None
        src_pca = (self.session.hl_display_source == "pca"
                   and self.session.has_hl_pca())
        title = self._current or "Auswahl"
        roi_name = self._current

        diag = {}

        def fn():
            sig = self.session.hl_for_display()
            if mask is not None:
                mean_sig = qmod.masked_mean_spectrum(sig, mask)
            else:
                mean_sig = qmod.roi_mean_spectrum(sig, x0, y0, x1, y1)
            model_curve = insp.roi_mean_model(
                self.session, x0, y0, x1, y1, model_name=model_name, mask=mask,
                info=diag)
            source = "Karten-Modell (Mittel)"
            if model_curve is None and roi_name:
                # Vollkarte hier nicht gefittet -> Pixelkarte der ROI nutzen.
                alt = insp.roi_map_mean_model(self.session, roi_name,
                                              model_name, mask=mask)
                if alt is not None:
                    model_curve = alt
                    source = "ROI-Pixelkarte (Mittel)"
            return mean_sig, model_curve, source

        def on_done(res):
            mean_sig, model_curve, source = res
            tag = " (PCA)" if src_pca else ""
            pairs = [(mean_sig, f"{title}: HL{tag} (Mittel)")]
            if model_curve is not None:
                pairs.append((model_curve, source))
            elif diag.get("reason") in ("not_fitted", "error"):
                # Nur melden, wenn ein Karten-Modell da ist (sonst Normalfall).
                self.log(f"ROI „{title}“: " + insp.missing_curve_text(diag))
            self.canvas_mean.plot_compare(pairs)

        self.run_async(fn, on_done, "ROI-Mittel (Signal + Modell) ...")

    def refresh_hl_display(self) -> None:
        """Mittel-Vorschau mit aktueller HL-Anzeigequelle neu zeichnen."""
        if self._target_rect() is not None:
            self._show_mean_preview()

    # ------------------------------------------------------------------
    # Analyse
    # ------------------------------------------------------------------
    def _models_to_fit(self) -> list:
        if self.chk_all_models.isChecked():
            return list(self.session.model_names())
        name = self.cfg_model_combo.currentText()
        return [name] if name else []

    def _fit_spectrum(self) -> None:
        if self.is_busy() or not self.session.has_hl or not self.get_quant_config:
            return
        # Konfigurationen im GUI-Thread lesen (Widgets!), Fit im Hintergrund.
        jobs = []
        for name in self._models_to_fit():
            try:
                cfg = self.get_quant_config(name)
            except Exception:  # noqa: BLE001
                cfg = None
            if cfg and cfg.get("elements"):
                jobs.append((name, cfg))
        if not jobs:
            self.log("Kein Modell mit Elementen - bitte im Quantifizierungs-"
                     "Reiter Elemente eintragen.")
            return
        roi_name = self._ensure_roi()
        if roi_name is None:
            return

        def fn():
            out, errors = [], []
            for name, cfg in jobs:
                try:
                    out.append((name,) + roimod.fit_spectrum(
                        self.session, roi_name, name, cfg))
                except Exception as exc:  # noqa: BLE001
                    errors.append((name, str(exc)))
            return out, errors

        def on_done(res):
            out, errors = res
            for name, msg in errors:
                self.log(f"ROI „{roi_name}“ mit Modell '{name}' fehlgeschlagen: "
                         f"{msg}")
            if out:
                show = next((o for o in out
                             if o[0] == self.cfg_model_combo.currentText()), out[-1])
                name, result, hl, mdl, bg = show
                series = [(hl, f"{roi_name}: HL (Mittel, roh)"),
                          (mdl, f"Fit '{name}'")]
                styles = ["-", "-"]
                if bg is not None:
                    series.append((bg, "Untergrund"))
                    styles.append("--")
                self.canvas_mean.plot_compare(series, linestyles=styles)
                for name, result, *_ in out:
                    self.log(f"ROI „{roi_name}“ × '{name}': " + ", ".join(
                        f"{el} {v:.1f} ± {result['sigma'].get(el, 0):.1f}"
                        for el, v in result["at"].items()) + self._check_text(result))
            self._refresh_list(select=roi_name)
            self._refresh_table(select=(roi_name, out[-1][0]) if out else None)
            self.right_tabs.setCurrentIndex(0)
            self.lbl.setText(self._roi_summary(roimod.get(self.session, roi_name)))

        self.run_async(fn, on_done, f"Fitte ROI „{roi_name}“ ...")

    @staticmethod
    def _check_text(result: dict) -> str:
        chk = result.get("map_check")
        if not chk:
            return ""
        diff = chk.get("settings_diff") or []
        extra = (f" - Karte mit anderen Einstellungen gefittet "
                 f"({', '.join(diff)})" if diff else "")
        what = "Pixelkarte" if chk.get("kind") == "pixel" else "Karte"
        if chk.get("flagged"):
            return (f"  ⚠ {what} ({chk['source']}) weicht ab bei "
                    f"{', '.join(chk['flagged'])}{extra}")
        return f"  ({what} {chk['source']} stimmt überein{extra})"

    def _fit(self) -> None:
        """ROI pixelweise fitten (eine ROI-Karte je Session)."""
        if self.is_busy() or not self.session.has_hl:
            return
        model_name = self.cfg_model_combo.currentText() or None
        cfg = self.get_quant_config(model_name) if self.get_quant_config else None
        if not cfg or not cfg.get("elements"):
            self.log("Keine Elemente im Quantifizierungs-Reiter eingetragen.")
            return
        roi_name = self._ensure_roi()
        if roi_name is None:
            return
        if roimod.get(self.session, roi_name).get("whole") and \
                model_name in roimod.whole_fitted_models(self.session):
            if QMessageBox.question(
                    self, "Gesamte Karte",
                    f"Modell '{model_name}' ist bereits über die ganze Karte "
                    "gefittet - die ROI „Gesamte Karte“ zeigt diesen Fit schon "
                    "an.\n\nTrotzdem eine eigene Pixelkarte rechnen (doppelte "
                    "Rechenzeit und Speicher)?",
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return

        def fn(progress_cb=None):
            return roimod.fit_pixel_map(self.session, roi_name, model_name, cfg,
                                        progress_cb=progress_cb)

        def on_done(_entry):
            self.log(f"ROI-Karte gefittet: ROI „{roi_name}“, Modell "
                     f"'{model_name}'.")
            self.show_new_map(roi_name, model_name)

        self.run_async(fn, on_done, f"Fitte ROI-Karte „{roi_name}“ ...",
                       with_progress=True)

    def show_new_map(self, roi_name: str, model_name: str) -> None:
        """Nach einem Pixelkarten-Fit (auch aus der Warteschlange) anzeigen."""
        self._map_sel = (roi_name, model_name)
        self._refresh_list(select=roi_name)
        self._refresh_table(select=self._map_sel)
        self._sync_map_combo()
        self._replot()
        self.right_tabs.setCurrentWidget(self._panel_scroll)
        # Mittel-Vorschau: Modellkurve jetzt aus der neuen Pixelkarte
        # (nach Ende des Workers, sonst blockiert is_busy).
        QTimer.singleShot(0, self._show_mean_preview)

    def _queue_fit(self) -> None:
        """Pixelkarte(n) der gewaehlten ROI in die Fit-Warteschlange stellen
        (ein Eintrag je Modell; mit „allen Modellen“ fuer jedes Modell)."""
        if not self.enqueue_roi_map:
            return
        roi_name = self._ensure_roi()
        if roi_name is None:
            return
        names = (self._models_to_fit() if self.chk_all_models.isChecked()
                 else [self.cfg_model_combo.currentText()])
        added = 0
        for name in [n for n in names if n]:
            if self.enqueue_roi_map(roi_name, name):
                added += 1
        if added:
            self.log(f"{added} Pixelkarte(n) der ROI „{roi_name}“ in die "
                     "Warteschlange gestellt (Quantifizierung → „▶ Warteschlange "
                     "fitten“).")

    def _add_whole(self) -> None:
        if not self.session.has_hl:
            QMessageBox.information(self, "Hinweis", "Kein High-Loss geladen.")
            return
        r = roimod.add_whole(self.session)
        self._rect = None
        self._current = r["name"]
        self._refresh_list(select=r["name"])
        self.lbl.setText(self._roi_summary(r))
        self.log(f"ROI „{r['name']}“ ({roimod.n_pixels(r, self.session)} px).")

    # ------------------------------------------------------------------
    # Netto-Kante (ELNES)
    # ------------------------------------------------------------------
    def _sync_elnes_elements(self) -> None:
        name = self.cfg_model_combo.currentText()
        els = []
        if name and self.get_quant_config:
            try:
                els = list((self.get_quant_config(name) or {}).get("elements")
                           or [])
            except Exception:  # noqa: BLE001
                els = []
        cur = self.elnes_el.currentText()
        self.elnes_el.blockSignals(True)
        self.elnes_el.clear()
        self.elnes_el.addItems(els)
        if cur in els:
            self.elnes_el.setCurrentText(cur)
        self.elnes_el.blockSignals(False)
        if self.elnes_el.currentText() != cur:
            self._apply_recipe_element()
        else:
            self._update_recipe_status()

    # ------------------------------------------------------------------
    # ELNES-Rezept
    # ------------------------------------------------------------------
    def _model_fp(self, model_name=None):
        name = model_name or self.cfg_model_combo.currentText()
        if not name:
            return None
        return roimod._settings_fingerprint(self.session, name)[0]

    def _sync_recipe_norms(self) -> None:
        r = erm.active(self.session)
        for el, spec in ((r or {}).get("elements") or {}).items():
            norm = erm.canonical_element(spec).get("norm")
            if norm and self.elnes_panel.window_of(el) != norm:
                self.elnes_panel.set_norm_window(el, norm)

    def _apply_recipe_element(self) -> None:
        """Einstellungen des gewaehlten Elements aus dem aktiven Rezept setzen."""
        if not hasattr(self, "elnes_panel"):
            return
        r = erm.active(self.session)
        el = self.elnes_el.currentText()
        spec = erm.spec_for(r, el)
        if spec is not None:
            for w in (self.elnes_method, self.pre_lo, self.pre_hi):
                w.blockSignals(True)
            try:
                self.elnes_method.setCurrentIndex(
                    1 if spec["method"] == "preedge" else 0)
                if spec["method"] == "preedge":
                    self.pre_lo.setValue(spec["preedge"][0])
                    self.pre_hi.setValue(spec["preedge"][1])
            finally:
                for w in (self.elnes_method, self.pre_lo, self.pre_hi):
                    w.blockSignals(False)
            self._sync_preedge_enabled()
            if spec.get("norm") and (self.elnes_panel.window_of(el)
                                     != spec["norm"]):
                self.elnes_panel.set_norm_window(el, spec["norm"])
        self._update_recipe_status()

    def recipe_deviations(self):
        """Abweichungen der aktuellen Eingaben vom aktiven Rezept (Element
        unter 4.) oder None ohne Rezept/Element."""
        r = erm.active(self.session)
        el = self.elnes_el.currentText()
        if not r or not el:
            return None
        method = self.elnes_method.currentData() or "model"
        pre = self._preedge_offsets() if method == "preedge" else None
        return erm.differences(r, el, method, pre, self._model_fp(),
                               norm=self.elnes_panel.window_of(el))

    def _update_recipe_status(self) -> None:
        if not hasattr(self, "elnes_panel"):
            return
        r = erm.active(self.session)
        self.btn_recipe_off.setEnabled(bool(r))
        if not r:
            self.lbl_recipe.setText("Rezept: keins")
            self.lbl_recipe.setStyleSheet("")
            self.lbl_recipe.setToolTip("")
            return
        head = f"Rezept „{r.get('name', '')}“ (Fingerabdruck {r.get('fingerprint', '')})"
        if r.get("edited"):
            head += " – Datei von Hand geändert"
        self.lbl_recipe.setToolTip(erm.summary(r))
        diffs = self.recipe_deviations()
        if diffs is None:
            self.lbl_recipe.setText(head)
            self.lbl_recipe.setStyleSheet("")
        elif diffs:
            self.lbl_recipe.setText(f"⚠ Abweichend von {head}: " + "; ".join(diffs))
            self.lbl_recipe.setStyleSheet("color:#b35c00")
        else:
            self.lbl_recipe.setText(f"✓ {head} – {self.elnes_el.currentText()} "
                                    "entspricht dem Rezept")
            self.lbl_recipe.setStyleSheet("color:#2e7d32")

    def _load_recipe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "ELNES-Rezept laden", settings.last_dir("elnes_recipe"),
            "ELNES-Rezept (*.json)")
        if not path:
            return
        settings.remember_path(path, "elnes_recipe")
        try:
            r = erm.load_file(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Rezept laden", str(exc))
            return
        self.activate_recipe(r, path)

    def activate_recipe(self, r, source: str = "") -> None:
        erm.set_active(self.session, r, source)
        self._sync_recipe_norms()
        self._apply_recipe_element()
        msg = f"ELNES-Rezept „{r.get('name')}“ aktiv ({erm.summary(r)})."
        if r.get("edited"):
            msg += " ⚠ Fingerabdruck der Datei stimmt nicht - von Hand geändert."
        self.log(msg)
        self.elnes_panel.refresh()

    def _release_recipe(self) -> None:
        if not erm.active(self.session):
            return
        erm.set_active(self.session, None)
        self.log("ELNES-Rezept gelöst.")
        self._update_recipe_status()

    def _save_recipe(self) -> None:
        from .elnes_recipe_dialog import ElnesRecipeDialog

        r = erm.active(self.session)
        els = [self.elnes_el.itemText(i) for i in range(self.elnes_el.count())]
        for el in (r or {}).get("elements", {}):
            if el not in els:
                els.append(el)
        if not els:
            QMessageBox.information(self, "Hinweis",
                                    "Kein Modell mit Elementen gewählt.")
            return
        cur = self.elnes_el.currentText()
        rows = []
        for el in els:
            spec = erm.spec_for(r, el) or {}
            row = {"element": el, "method": spec.get("method", "model"),
                   "preedge": spec.get("preedge"),
                   "norm": self.elnes_panel.window_of(el),
                   "include": bool(spec) or not r}
            if el == cur:
                row["method"] = self.elnes_method.currentData() or "model"
                row["preedge"] = [self.pre_lo.value(), self.pre_hi.value()]
                row["include"] = True
            rows.append(row)
        name = self.cfg_model_combo.currentText()
        fp = self._model_fp()
        if fp:
            tpl = roimod._settings_fingerprint(self.session, name)[1]
            model = {"name": tpl or name, "fingerprint": fp}
        else:
            model = None
        bind = True
        if r:
            bind = any((s or {}).get("model") for s in r["elements"].values())
        dlg = ElnesRecipeDialog(rows, name=(r or {}).get("name", ""),
                                note=(r or {}).get("note", ""), model=model,
                                bind_model=bind, parent=self)
        if dlg.exec_() != dlg.Accepted or dlg.recipe is None:
            return
        safe = "".join(c if c.isalnum() or c in "-_ " else "_"
                       for c in dlg.recipe["name"]).strip() or "elnes"
        path, _ = QFileDialog.getSaveFileName(
            self, "ELNES-Rezept speichern",
            os.path.join(settings.last_dir("elnes_recipe"),
                         f"{safe}.elnes_rezept.json"),
            "ELNES-Rezept (*.json)")
        if not path:
            return
        settings.remember_path(path, "elnes_recipe")
        try:
            erm.save_file(path, dlg.recipe)
        except OSError as exc:
            QMessageBox.warning(self, "Rezept speichern", str(exc))
            return
        self.log(f"ELNES-Rezept gespeichert: {path}")
        self.activate_recipe(dlg.recipe, path)

    def _compute_elnes(self, all_rois: bool) -> None:
        if self.is_busy() or not self.session.has_hl or not self.get_quant_config:
            return
        model_name = self.cfg_model_combo.currentText()
        cfg = self.get_quant_config(model_name) if model_name else None
        isolate = self.elnes_el.currentText()
        if not cfg or not cfg.get("elements"):
            self.log(f"Modell '{model_name}' hat keine Elemente.")
            return
        if not isolate or isolate not in cfg["elements"]:
            self.log("Bitte unter 4. ein Element für die Netto-Kante wählen.")
            return
        if all_rois:
            targets = roimod.names(self.session)
        else:
            one = self._ensure_roi()
            targets = [one] if one else []
        if not targets:
            self.log("Keine ROI vorhanden - erst eine ROI anlegen.")
            return
        method = self.elnes_method.currentData() or "model"
        offsets = self._preedge_offsets() if method == "preedge" else None
        if method == "preedge" and offsets is None:
            self.log("Vorkanten-Fenster: Anfang muss vor dem Ende liegen.")
            return
        recipe = erm.active(self.session)
        model_fp = self._model_fp(model_name)
        small = [t for t in targets if roimod.n_pixels(
            roimod.get(self.session, t), self.session) < roimod.MIN_PIXELS_ELNES]

        def fn():
            out, errors = [], []
            for t in targets:
                try:
                    out.append(roimod.net_edge(self.session, t, model_name, cfg,
                                               isolate, method,
                                               preedge_offsets=offsets))
                except Exception as exc:  # noqa: BLE001
                    errors.append((t, str(exc)))
            return out, errors

        def on_done(res):
            out, errors = res
            for r in out:
                r.update(erm.stamp(recipe, isolate, method, offsets, model_fp))
            if out and recipe and out[0].get("recipe_diff"):
                self.log(f"⚠ Netto-Kante {isolate} weicht vom Rezept "
                         f"„{recipe.get('name')}“ ab: "
                         + "; ".join(out[0]["recipe_diff"]))
            for t, msg in errors:
                self.log(f"Netto-Kante {isolate} für ROI „{t}“ fehlgeschlagen: {msg}")
            from ..core import elnes as elmod
            # Vorschau zeigt EIN Element (andere Elemente verwerfen).
            self._elnes = [e for e in self._elnes if e["element"] == isolate]
            for r in out:
                self._elnes = [e for e in self._elnes
                               if elmod.key(e) != elmod.key(r)]
                self._elnes.append(r)
                snr = (f", S/N ≈ {r['snr']:.0f}" if r.get("snr") is not None
                       else "")
                self.log(f"Netto-Kante {isolate} · ROI „{r['roi']}“ "
                         f"({r['n_pixels']} px{snr}) · Modell '{model_name}'.")
            warn = ""
            if small:
                warn = ("⚠ Sehr kleine ROI (" + ", ".join(
                    f"„{t}“" for t in small) + f": unter {roimod.MIN_PIXELS_ELNES} "
                    "Pixel) - die Feinstruktur ist dort kaum vom Rauschen zu "
                    "trennen. ")
            self.lbl_elnes.setText(
                warn + "Jede Kurve ist das Mittel ALLER Pixel ihrer ROI "
                "(Pixelzahl und S/N in der Legende). S/N aus Zählstatistik im "
                "Fenster 0–30 eV nach dem Onset; Unterschiede zwischen Kurven "
                "deutlich unterhalb 1/S/N sind nicht signifikant.")
            self._plot_elnes()
            self.right_tabs.setCurrentWidget(self.elnes_panel)

        self.run_async(fn, on_done, f"Netto-Kante {isolate} "
                       f"({len(targets)} ROI) ...")

    def _clear_elnes(self) -> None:
        """Vorschau verwerfen (festgehaltene Kurven bleiben)."""
        self._elnes = []
        self.lbl_elnes.setText("")
        self._plot_elnes()

    def _plot_elnes(self) -> None:
        """Vorschau (berechnete, noch nicht festgehaltene Kurven) im Reiter
        „ELNES“ zeigen."""
        self.elnes_panel.set_preview(self._elnes, self.lbl_elnes.text())
        self.btn_elnes_hold.setEnabled(bool(self._elnes))

    def _hold_elnes(self) -> None:
        if not self._elnes:
            return
        self.elnes_panel.set_preview(self._elnes)
        self.elnes_panel.hold_preview()
        self.right_tabs.setCurrentWidget(self.elnes_panel)

    def _after_elnes_hold(self) -> None:
        self._elnes = []
        self.lbl_elnes.setText("")
        self.btn_elnes_hold.setEnabled(False)

    def _sync_preedge_enabled(self) -> None:
        on = (self.elnes_method.currentData() or "model") == "preedge"
        for w in (self.lbl_pre, self.pre_lo, self.pre_hi):
            w.setEnabled(on)

    def _preedge_offsets(self):
        lo, hi = float(self.pre_lo.value()), float(self.pre_hi.value())
        if lo >= hi:
            return None
        return [lo, hi]

    def _model_elements(self, model_name):
        if not model_name or not self.get_quant_config:
            return None
        if model_name not in self.session.model_names():
            return None
        return (self.get_quant_config(model_name) or {}).get("elements")

    # ------------------------------------------------------------------
    # Ergebnistabelle
    # ------------------------------------------------------------------
    def _refresh_table(self, select=None) -> None:
        elements, rows = roimod.result_rows(self.session, include_maps=True)
        headers = (["ROI", "Modell"] + [f"{el} (at%)" for el in elements]
                   + ["Karte-Gegenprobe", "Pixelkarte", "Fingerabdruck", "Zeit",
                      "Pixel / Auswahl"])
        self._filling = True
        try:
            self.table.clear()
            self.table.setColumnCount(len(headers))
            self.table.setHorizontalHeaderLabels(headers)
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                res = row["result"]
                it = QTableWidgetItem(row["roi"])
                it.setIcon(_swatch(row.get("color") or "#888888"))
                it.setData(Qt.UserRole, (row["roi"], row["model"]))
                self.table.setItem(i, 0, it)
                legacy = row["model"] == roimod.LEGACY_MAP_MODEL
                m = QTableWidgetItem(row["model"] + (
                    " · PCA" if res.get("data") == "pca" else "") + (
                    "" if row["model_exists"] or legacy else " (gelöscht)"))
                if res.get("at"):
                    m.setToolTip("Mittelspektrum gefittet auf "
                                 + ("PCA-entrauschten Daten (Fit-Signal des "
                                    "Modells)." if res.get("data") == "pca"
                                    else "Rohdaten."))
                if legacy:
                    m.setToolTip("Aus einer älteren Session übernommene "
                                 "ROI-Karte; mit welchem Modell sie gefittet "
                                 "wurde, ist nicht gespeichert.")
                if not row["model_exists"]:
                    m.setForeground(QBrush(QColor("#888888")))
                self.table.setItem(i, 1, m)
                for j, el in enumerate(elements):
                    if el in res.get("at", {}):
                        txt = (f"{res['at'][el]:.1f} ± "
                               f"{res.get('sigma', {}).get(el, 0.0):.1f}")
                    else:
                        txt = "–"
                    cell = QTableWidgetItem(txt)
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(i, 2 + j, cell)
                chk = res.get("map_check")
                tip = ""
                if chk:
                    src = "PCA" if chk.get("source") == "pca" else "Roh"
                    if chk.get("kind") == "pixel":
                        src = f"Pixelkarte {src}"
                    diff = chk.get("settings_diff") or []
                    if diff:
                        ctext = f"≠ Einstellungen ({src})"
                        tip = ("Die Karte wurde mit anderen Einstellungen "
                               "gefittet als dieser Mittelspektrum-Fit: "
                               + ", ".join(diff) + ". Der Vergleich ist "
                               "daher nicht aussagekräftig - Karte neu "
                               "fitten oder Einstellungen angleichen.")
                    elif chk.get("flagged"):
                        ctext = f"⚠ {src}: " + ", ".join(
                            f"{el} {chk['delta'][el]:+.1f}" for el in chk["flagged"])
                    else:
                        ctext = f"✓ {src}"
                    if chk.get("flagged"):
                        tip = (tip + "\n\n" if tip else "") + "Karte − " \
                            "Mittelspektrum: " + ", ".join(
                                f"{el} {v:+.1f} at%" for el, v in
                                (chk.get("delta") or {}).items())
                    if not chk.get("settings_known", True) and not diff:
                        tip = (tip + "\n\n" if tip else "") + (
                            "Einstellungen des Karten-Fits unbekannt (Karte "
                            "vor dieser Programmversion gefittet).")
                else:
                    ctext = "–"
                c = QTableWidgetItem(ctext)
                if tip:
                    c.setToolTip(tip)
                if chk and (chk.get("flagged") or chk.get("settings_diff")):
                    c.setForeground(QBrush(QColor("#9a6700")))
                self.table.setItem(i, 2 + len(elements), c)
                mp = row.get("map")
                pk = QTableWidgetItem(
                    ("✓ Ganzkarten-Fit" if mp.get("virtual") else "✓ anzeigen")
                    if mp else "–")
                if mp and mp.get("virtual"):
                    pk.setToolTip("Zeile wählen → Fit der ganzen Karte (Quant-"
                                  "Reiter) im Reiter „ROI-Karte“ - Verweis, "
                                  "keine Kopie.")
                elif mp:
                    pk.setToolTip("Zeile wählen → Pixelkarte im Reiter "
                                  "„ROI-Karte“ (" + (mp.get("time") or "")
                                  .replace("T", " ") + ")")
                self.table.setItem(i, 3 + len(elements), pk)
                src = res if res else (mp or {})
                fp = src.get("fingerprint") or "–"
                if src.get("template"):
                    fp += f" ({src['template']})"
                self.table.setItem(i, 4 + len(elements), QTableWidgetItem(fp))
                self.table.setItem(i, 5 + len(elements), QTableWidgetItem(
                    (src.get("time") or "").replace("T", " ")))
                npx = res.get("n_pixels")
                seltxt = res.get("selection") or ""
                self.table.setItem(i, 6 + len(elements), QTableWidgetItem(
                    (f"{npx} px" if npx is not None else "–")
                    + (f" ({seltxt})" if seltxt else "")))
                if select and (row["roi"], row["model"]) == tuple(select):
                    self.table.selectRow(i)
            # Einmalig anpassen (ResizeToContents als Modus wuerde die Tabelle
            # zur Mindestbreite machen und den Navigator zusammendruecken).
            self.table.resizeColumnsToContents()
        finally:
            self._filling = False
        self.lbl_table.setText(
            f"{len(rows)} Zeile(n). Werte: Fit des Mittelspektrums "
            "(Fit-Signal des Modells), at% ± σ. Gegenprobe: Karte des Modells "
            "im selben ROI, sonst die Pixelkarte. Pixelkarte: pixelweiser "
            "ROI-Fit (Zeile wählen → anzeigen)."
            if rows else
            "Noch keine Ergebnisse. ROI wählen → Modell → „Mittelspektrum fitten\".")

    def _on_table_selected(self) -> None:
        if self._filling:
            return
        items = self.table.selectedItems()
        if not items:
            return
        first = self.table.item(items[0].row(), 0)
        roi_name, model_name = first.data(Qt.UserRole)
        if model_name in self.session.model_names():
            self.cfg_model_combo.blockSignals(True)
            self.cfg_model_combo.setCurrentText(model_name)
            self.cfg_model_combo.blockSignals(False)
        if roi_name != self._current:
            self._current = roi_name
            self._rect = None
            self._refresh_list(select=roi_name)
        self.lbl.setText(self._roi_summary(roimod.get(self.session, roi_name)))
        self._show_mean_preview()
        self._show_map(roi_name, model_name)

    def _export_csv(self) -> None:
        if not roimod.result_rows(self.session)[1]:
            QMessageBox.information(self, "Hinweis", "Noch keine ROI-Ergebnisse.")
            return
        base = (getattr(self.session, "name", "") or "roi").strip() or "roi"
        path, _ = QFileDialog.getSaveFileName(
            self, "ROI-Ergebnisse als CSV",
            os.path.join(settings.last_dir("export"), f"{base}_roi_ergebnisse.csv"),
            "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        n = roimod.write_csv(self.session, path)
        self.log(f"{n} ROI-Ergebnis(se) exportiert: {path}")

    # ------------------------------------------------------------------
    # ROI-Karte (Anzeige)
    # ------------------------------------------------------------------
    def _roi_maps(self):
        roi, _ = self._sel_map()
        if roi is None or roi.model is None:
            return None, "at%"
        model_name = self._map_model_name()
        cfg = {}
        if self.get_quant_config and model_name in self.session.model_names():
            try:
                cfg = self.get_quant_config(model_name) or {}
            except Exception:  # noqa: BLE001
                cfg = {}
        exclude, k = cfg.get("exclude"), cfg.get("k_factors")
        as_at = self.rb_at.isChecked()
        unc = self.rb_unc.isChecked()
        use = as_at or unc
        maps = qmod.compute_maps(
            roi, as_atomic_percent=as_at, uncertainty=unc,
            exclude=(exclude if use else None), k_factors=(k if use else None))
        kind = "σ(at%)" if unc else ("at%" if as_at else "Intensitaet")
        return maps, kind

    def _map_model_name(self) -> Optional[str]:
        """Modell, mit dem die angezeigte ROI-Karte gefittet wurde."""
        return self._map_sel[1] if self._map_sel else None

    def _sync_map_combo(self) -> None:
        """Kartenauswahl an die gespeicherten Pixelkarten angleichen."""
        entries = roimod.map_entries(self.session)
        keys = [(e["roi"], e["model"]) for e in entries]
        if self._map_sel not in keys:
            self._map_sel = keys[-1] if keys else None
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        for e, key in zip(entries, keys):
            txt = f"{e['roi']} · {e['model']}"
            if e.get("virtual"):
                txt += " (Ganzkarten-Fit)"
            self.map_combo.addItem(_swatch(e.get("color") or "#888888"), txt, key)
            if e.get("virtual"):
                self.map_combo.setItemData(
                    self.map_combo.count() - 1,
                    "Verweis auf den Fit der ganzen Karte im Quantifizierungs-"
                    "Reiter (keine Kopie).", Qt.ToolTipRole)
        if self._map_sel:
            self.map_combo.setCurrentIndex(keys.index(self._map_sel))
        self.map_combo.blockSignals(False)
        self._update_map_del()

    def _update_map_del(self) -> None:
        """Loeschen nur fuer eigene Pixelkarten (Ganzkarten-Fit: Quant-Reiter)."""
        virt = bool(self._map_sel) and roimod.is_virtual(self.session, *self._map_sel)
        self.btn_map_del.setEnabled(bool(self._map_sel) and not virt)
        self.btn_map_del.setToolTip(
            "Der Ganzkarten-Fit wird im Quantifizierungs-Reiter verwaltet."
            if virt else "Die angezeigte Pixelkarte verwerfen.")

    def _on_map_combo(self, idx: int) -> None:
        key = self.map_combo.itemData(idx)
        if key and tuple(key) != self._map_sel:
            self._map_sel = tuple(key)
            self._update_map_del()
            self._replot()

    def _show_map(self, roi_name: str, model_name: str) -> None:
        """Pixelkarte des Paares anzeigen (falls vorhanden)."""
        if roimod.get_map(self.session, roi_name, model_name)[0] is None:
            return
        if self._map_sel != (roi_name, model_name):
            self._map_sel = (roi_name, model_name)
            self._sync_map_combo()
            self._replot()

    def _delete_map(self) -> None:
        if not self._map_sel:
            return
        roi_name, model_name = self._map_sel
        if roimod.is_virtual(self.session, roi_name, model_name):
            return
        if QMessageBox.question(
                self, "Pixelkarte löschen",
                f"Pixelkarte „{roi_name} · {model_name}“ verwerfen?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        roimod.remove_map(self.session, roi_name, model_name)
        self.log(f"Pixelkarte „{roi_name} · {model_name}“ gelöscht.")
        self._map_sel = None
        self._sync_map_combo()
        self._refresh_list()
        self._refresh_table()
        self._replot()

    def _replot(self, *_) -> None:
        maps, kind = self._roi_maps()
        if not maps:
            self.panel.clear()
            return
        self.panel.set_maps(maps, kind)

    # ------------------------------------------------------------------
    def refresh_models(self) -> None:
        """Nach Aenderungen an den Modellen (neu/umbenannt/geloescht)."""
        self._refresh_model_combo()
        self._ensure_whole()
        self.refresh_checks()
        self._refresh_table()
        before = self._map_sel
        self._sync_map_combo()
        if self._map_sel != before:
            self._replot()
        self.elnes_panel.refresh()      # Status „≠ Einstellungen“
        self._update_recipe_status()    # Modell-Bindung des ELNES-Rezepts
        self.ratio_panel.mark_dirty()

    def _ensure_whole(self) -> None:
        """ROI „Gesamte Karte“ automatisch anlegen, sobald es Ganzkarten-Fits
        gibt - deren Karten erscheinen dann wie Pixelkarten."""
        try:
            r = roimod.ensure_whole(self.session)
        except Exception:  # noqa: BLE001
            r = None
        if r is not None:
            self._refresh_list()
            self._update_boxes()
            self.log(f"ROI „{r['name']}“ angelegt - zeigt die Ganzkarten-Fits "
                     "der Modelle (Reiter „ROI-Karte“).")

    def refresh_checks(self) -> None:
        """Karten-Gegenproben aller Ergebnisse neu bestimmen - z. B. nachdem
        im Quantifizierungs-Reiter die ganze Karte gefittet wurde."""
        if not self.get_quant_config:
            return
        names = set(self.session.model_names())
        for r in roimod.rois(self.session):
            for model_name in list((r.get("results") or {})):
                if model_name not in names:
                    continue
                try:
                    cfg = self.get_quant_config(model_name)
                    if cfg:
                        roimod.refresh_map_check(self.session, r["name"],
                                                 model_name, cfg)
                except Exception:  # noqa: BLE001 - Anzeige darf nicht scheitern
                    pass

    def _refresh_model_combo(self) -> None:
        """Modell-Combo mit aktuellen Session-Modellen befuellen."""
        names = self.session.model_names()
        if not names:
            self.cfg_model_combo.blockSignals(True)
            self.cfg_model_combo.clear()
            self.cfg_model_combo.blockSignals(False)
            self._sync_elnes_elements()
            return
        cur = self.cfg_model_combo.currentText()
        self.cfg_model_combo.blockSignals(True)
        self.cfg_model_combo.clear()
        self.cfg_model_combo.addItems(names)
        if cur in names:
            self.cfg_model_combo.setCurrentText(cur)
        else:
            self.cfg_model_combo.setCurrentText(self.session.active_model_name())
        self.cfg_model_combo.blockSignals(False)
        self._sync_elnes_elements()

    def reset(self) -> None:
        self._rect = None
        self._current = None
        self._elnes = []
        self.lbl_elnes.setText("")
        self.btn_elnes_hold.setEnabled(False)
        self.session.elnes = []
        self.elnes_panel.clear_preview()
        self.elnes_panel.refresh()
        self._update_recipe_status()
        self._map_sel = None
        self.session.roi_maps = {}
        self.session.roi_session = None
        self.session.roi_location = None
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        self.map_combo.blockSignals(False)
        self.btn_map_del.setEnabled(False)
        self.canvas_nav.set_boxes([])
        self.canvas_nav.clear()
        self.canvas_mean.clear()
        self.panel.clear()
        self.lbl.setText("-")
        self._refresh_list()
        self._refresh_table()
        self.cfg_model_combo.blockSignals(True)
        self.cfg_model_combo.clear()
        self.cfg_model_combo.blockSignals(False)
        self.ratio_panel.reset()

    def refresh_after_load(self) -> None:
        self._current = None
        self._rect = None
        self.refresh_navigator()
        self._refresh_model_combo()
        self._ensure_whole()
        self._refresh_list()
        self._refresh_table()
        self._map_sel = None
        self._sync_map_combo()
        self._replot()   # gespeicherte ROI-Karte wieder anzeigen
        self._elnes = []
        self.lbl_elnes.setText("")
        self.btn_elnes_hold.setEnabled(False)
        self.elnes_panel.clear_preview()
        if erm.active(self.session):
            self._sync_recipe_norms()
            self._apply_recipe_element()
        else:
            self._update_recipe_status()
        self.elnes_panel.refresh()
        self.ratio_panel.reset()
