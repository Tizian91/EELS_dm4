"""Reiter „Kombinieren".

Stellt Ergebnisse mehrerer Quantifizierungsmodelle kombiniert dar:
- Datenquelle: entweder NUR die Modelle der ganzen Karte oder NUR die
  Pixelkarten EINER ROI (:mod:`core.combos`) - nie gemischt.
- Elementweise Zuweisung: jedes Element bezieht seine Daten aus einem
  benannten Quell-Modell (z. B. Mo aus „Mo+N", S aus „Mo+S").
- Arithmetik zwischen zwei Modellen: A+B, A−B, (A+B)/2.
- Kombination: erst Arithmetik, dann elementweise Zuweisung.

SKALENGETREU (Option A): Bei „Roh-Intensitaet" oder „at% + normieren" mischt
:func:`quantification.combine_model_maps` die *Intensitaeten* der Quellmodelle
(gleiche absolute Skala, da gleiches Pixel/I0/GOS) und normiert EINMAL gemeinsam
- keine Doppelnormierung schon je Modell normierter at%-Werte.

ANKERN/KONSISTENZ (Option B): „Konsistenzkarte zeigen" ->
:func:`quantification.model_consistency_map` (pixelweise I_Anker(Ref)/I_Anker(Anderes),
Diagnose). „Ankern aktivieren" skaliert die anderen Modelle per
:func:`quantification.model_anchor_factor` (skalar, Mittelwert-Verhaeltnis) auf die
Referenzskala des gemeinsamen Elements.

FESTHALTEN: Eine berechnete Kombination ist eine Vorschau; „Festhalten"
uebernimmt sie mit Rezept, Herkunft und Karten in die Liste unter der Karte
(mit der Session gespeichert, Status aktuell/veraltet/Quelle fehlt).
"""

from __future__ import annotations

import os
from typing import Callable, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import combos
from ..core import quantification as qmod
from ..core.session import EELSSession
from . import settings
from .layout_helpers import make_split_layout
from .map_display import MapDisplayPanel

STATUS_ICON = {"ok": "✓", "stale": "⚠", "missing": "✕", None: "–"}


class CombineTab(QWidget):
    """Kombinierte Darstellung mehrerer Modell-Karten."""

    COLS = ("Name", "Quelle", "Elemente ← Modelle", "Typ", "Mittelwerte", "Status")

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
        self._combined_maps: dict = {}
        self._element_rows: list = []  # (src_combo, el_edit)
        self._view_cache = None        # (roi, view)
        self._preview = None           # (recipe, result) der letzten Berechnung
        # Was das Panel gerade zeigt: {"roi", "loc", "models"} (fuer Provider).
        self._shown: dict = {"roi": None, "loc": None, "models": []}
        self._filling = False

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(
            self._build_controls(), self._build_view(), init_left=350))

    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)

        # -- Datenquelle --
        g_src = QGroupBox("Datenquelle")
        src_v = QVBoxLayout(g_src)
        self.rb_whole = QRadioButton("Ganze Karten")
        self.rb_whole.setToolTip("Kombiniert die Karten der Modelle (ganze Karte gefittet).")
        self.rb_whole.setChecked(True)
        src_v.addWidget(self.rb_whole)
        roi_row = QHBoxLayout()
        self.rb_roi = QRadioButton("ROI:")
        self.rb_roi.setToolTip(
            "Kombiniert NUR die Pixelkarten dieser ROI (ROI-Reiter →\n"
            "„Pixelkarte fitten“). Angeboten werden nur Modelle mit\n"
            "Pixelkarte dieser ROI; alle muessen denselben Ausschnitt haben.")
        roi_row.addWidget(self.rb_roi)
        self.roi_combo = QComboBox()
        self.roi_combo.setEnabled(False)
        roi_row.addWidget(self.roi_combo, 1)
        src_v.addLayout(roi_row)
        self.lbl_src = QLabel("")
        self.lbl_src.setWordWrap(True)
        src_v.addWidget(self.lbl_src)
        self.rb_whole.toggled.connect(self._on_source_changed)
        self.roi_combo.currentTextChanged.connect(self._on_source_changed)
        v.addWidget(g_src)

        # -- Elementweise Modellzuweisung --
        g_el = QGroupBox("Element-Quellen")
        self._el_form = QFormLayout(g_el)
        self._el_container = QWidget()
        self._el_layout = QVBoxLayout(self._el_container)
        self._el_layout.setContentsMargins(0, 0, 0, 0)
        self._el_form.addRow(self._el_container)
        btn_add = QPushButton("+ Element hinzufuegen")
        # Lambda, damit der clicked(checked:bool)-Wert NICHT als `element` in
        # _add_element_row landet (sonst QLineEdit(False) -> TypeError).
        btn_add.clicked.connect(lambda: self._add_element_row())
        self._el_form.addRow(btn_add)
        btn_clear = QPushButton("Alle entfernen")
        btn_clear.clicked.connect(self._clear_element_rows)
        self._el_form.addRow(btn_clear)
        v.addWidget(g_el)

        # -- Arithmetik --
        g_op = QGroupBox("Arithmetik zwischen Modellen")
        op_v = QVBoxLayout(g_op)
        self.chk_use_op = QCheckBox("Arithmetik aktivieren")
        self.chk_use_op.setToolTip(
            "Zwei Modelle elementweise verrechnen (z. B. Differenz).")
        self.chk_use_op.stateChanged.connect(self._update_op_state)
        op_v.addWidget(self.chk_use_op)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Modell A:"))
        self.op_model_a = QComboBox()
        self.op_model_a.setEnabled(False)
        op_row.addWidget(self.op_model_a, 1)
        self.op_combo = QComboBox()
        self.op_combo.addItems(["+ (A+B)", "− (A−B)", "Mittel (A+B)/2"])
        self.op_combo.setEnabled(False)
        op_row.addWidget(self.op_combo)
        op_row.addWidget(QLabel("Modell B:"))
        self.op_model_b = QComboBox()
        self.op_model_b.setEnabled(False)
        op_row.addWidget(self.op_model_b, 1)
        op_v.addLayout(op_row)
        v.addWidget(g_op)

        # -- Ergebnis-Typ --
        g_res = QGroupBox("Ergebnis-Typ")
        res_v = QVBoxLayout(g_res)
        self.rb_intensity = QRadioButton("Roh-Intensitaet")
        self.rb_intensity.setToolTip(
            "Zeigt je Element die gefittete Intensitaet (Flaechendichte) aus\n"
            "seinem Quellmodell — alle auf gleicher absoluter Skala.")
        self.rb_atpct = QRadioButton("Atomprozent (at%)")
        self.rb_atpct.setChecked(True)
        res_v.addWidget(self.rb_intensity)
        res_v.addWidget(self.rb_atpct)
        self.chk_renorm = QCheckBox("at% auf Auswahl normieren")
        self.chk_renorm.setChecked(True)
        self.chk_renorm.setToolTip(
            "AN (empfohlen): kombiniert die Intensitaeten der Quellmodelle\n"
            "(gleiche Skala) und normiert EINMAL gemeinsam auf 100% —\n"
            "physikalisch korrekt, keine Doppelnormierung.\n"
            "AUS: zeigt je Element den urspruenglichen at%-Wert seines\n"
            "Modells (verschiedene Nenner, nur zum Vergleich).")
        res_v.addWidget(self.chk_renorm)
        k_row = QHBoxLayout()
        self.chk_k = QCheckBox("k-Faktoren aus Modell:")
        self.chk_k.setToolTip(
            "Kalibrier-k-Faktoren (Quant-Reiter, Gruppe 6 - z. B. aus der MLLS-\n"
            "Referenz mit bekannter Zusammensetzung N0 = MoS2) bei der\n"
            "gemeinsamen at%-Normierung anwenden. Noetig, wenn S/Mo aus\n"
            "verschiedenen Modellen kombiniert wird (S aus dem S-Modell, Mo aus\n"
            "dem N-Modell). Elemente ohne Eintrag behalten k = 1.\n"
            "Auch im ROI-Modus kommen die k-Faktoren aus den Modellen der Session.")
        self.k_model_combo = QComboBox()
        self.k_model_combo.setToolTip("Modell, dessen Kalibrierung genommen wird.")
        self.chk_k.stateChanged.connect(self._update_k_label)
        self.k_model_combo.currentTextChanged.connect(self._update_k_label)
        k_row.addWidget(self.chk_k)
        k_row.addWidget(self.k_model_combo, 1)
        res_v.addLayout(k_row)
        self.lbl_k = QLabel("")
        self.lbl_k.setWordWrap(True)
        res_v.addWidget(self.lbl_k)
        v.addWidget(g_res)

        # -- Ankern / Konsistenz (Option B) --
        g_anc = QGroupBox("Ankern auf gemeinsames Element (Konsistenz)")
        anc_v = QVBoxLayout(g_anc)
        self.chk_anchor = QCheckBox("Ankern aktivieren")
        self.chk_anchor.setToolTip(
            "Skaliert jedes andere Quellmodell so, dass seine mittlere\n"
            "Anker-Intensitaet die des Referenzmodells trifft (gemeinsame\n"
            "Skala ueber das gemeinsame Element).\n"
            "ACHTUNG: setzt einen proportionalen Skalenfehler voraus — bei\n"
            "ueberlappenden Kanten (N-K/Mo-M₂,₃) kann das ueberkorrigieren.\n"
            "Erst 'Konsistenzkarte zeigen' pruefen! Wirkt nur bei\n"
            "Intensitaet oder at%+normieren.")
        self.chk_anchor.stateChanged.connect(self._update_ref_label)
        anc_v.addWidget(self.chk_anchor)

        anc_row = QHBoxLayout()
        anc_row.addWidget(QLabel("Anker-Element:"))
        self.anchor_combo = QComboBox()
        self.anchor_combo.setToolTip(
            "Element, das in mehreren Quellmodellen vorkommt (z. B. Mo).")
        self.anchor_combo.currentTextChanged.connect(self._update_ref_label)
        anc_row.addWidget(self.anchor_combo, 1)
        anc_v.addLayout(anc_row)

        self.lbl_ref = QLabel("Referenzskala: —")
        self.lbl_ref.setWordWrap(True)
        self.lbl_ref.setToolTip(
            "Modell, aus dem du das Anker-Element beziehst — es definiert\n"
            "die Skala; alle anderen Modelle werden darauf geankert.")
        anc_v.addWidget(self.lbl_ref)

        self.btn_consistency = QPushButton("Konsistenzkarte zeigen")
        self.btn_consistency.setToolTip(
            "Pixelweise I_Anker(Ref)/I_Anker(Anderes) — Diagnose, veraendert\n"
            "nichts. ≈1 = konsistent; Abweichungen zeigen, wo die Zwei-\n"
            "Modell-Kombination featuregenau (un)zuverlaessig ist.")
        self.btn_consistency.clicked.connect(self._show_consistency)
        anc_v.addWidget(self.btn_consistency)
        v.addWidget(g_anc)

        # -- Aktionen --
        btn_build = QPushButton("Kombinierte Karten berechnen")
        btn_build.setToolTip("Berechnet eine VORSCHAU; erst „Festhalten“ "
                             "uebernimmt sie in die Liste.")
        btn_build.clicked.connect(self._build_combined)
        v.addWidget(btn_build)
        hold_row = QHBoxLayout()
        self.btn_hold = QPushButton("Festhalten")
        self.btn_hold.setToolTip(
            "Die angezeigte Vorschau mit Rezept, Herkunft und Karten in die\n"
            "Liste uebernehmen (wird mit der Session gespeichert). Gleiches\n"
            "Rezept ersetzt den alten Eintrag.")
        self.btn_hold.setEnabled(False)
        self.btn_hold.clicked.connect(self._hold)
        hold_row.addWidget(self.btn_hold)
        v.addLayout(hold_row)
        self.lbl_info = QLabel("-")
        self.lbl_info.setWordWrap(True)
        v.addWidget(self.lbl_info)
        v.addStretch(1)
        return panel

    def _build_view(self) -> QWidget:
        split = QSplitter(Qt.Vertical)
        self.panel = MapDisplayPanel(
            self.log, signal_provider=self._signal_provider,
            export_meta_provider=self._export_meta,
            thickness_provider=self._thickness,
            exclusion_provider=self._exclusion)
        split.addWidget(self.panel)

        g = QGroupBox("Festgehaltene Kombinationen")
        gv = QVBoxLayout(g)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed)
        hh = self.table.horizontalHeader()
        for i in range(len(self.COLS)):
            hh.setSectionResizeMode(i, QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.itemChanged.connect(self._on_item_changed)
        gv.addWidget(self.table)
        row = QHBoxLayout()
        self.btn_apply = QPushButton("Rezept übernehmen")
        self.btn_apply.setToolTip("Einstellungen links auf das Rezept des "
                                  "gewaehlten Eintrags setzen.")
        self.btn_apply.clicked.connect(self._apply_selected)
        self.btn_recompute = QPushButton("Neu berechnen")
        self.btn_recompute.setToolTip(
            "Eintrag mit seinem Rezept aus den aktuellen Fits neu berechnen\n"
            "(Name bleibt) - z. B. wenn er als veraltet markiert ist.")
        self.btn_recompute.clicked.connect(self._recompute_selected)
        self.btn_remove = QPushButton("Entfernen")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_csv = QPushButton("CSV …")
        self.btn_csv.setToolTip("Alle festgehaltenen Kombinationen (Mittelwerte "
                                "je Element, Rezept, Herkunft) als CSV.")
        self.btn_csv.clicked.connect(self._export_csv)
        for b in (self.btn_apply, self.btn_recompute, self.btn_remove, self.btn_csv):
            row.addWidget(b)
        row.addStretch(1)
        gv.addLayout(row)
        split.addWidget(g)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        self._update_list_buttons()
        return split

    # ------------------------------------------------------------------
    # Datenquelle
    # ------------------------------------------------------------------
    def _source_roi(self) -> Optional[str]:
        if self.rb_roi.isChecked():
            return self.roi_combo.currentText() or None
        return None

    def _view(self):
        roi = self._source_roi()
        if self._view_cache is None or self._view_cache[0] != roi:
            try:
                v = combos.view(self.session, roi)
            except KeyError:          # ROI inzwischen geloescht
                v = combos.RoiView.empty(self.session, roi)
            self._view_cache = (roi, v)
        return self._view_cache[1]

    def _names(self) -> list:
        """Modelle der aktuellen Datenquelle."""
        return self._view().model_names()

    def _on_source_changed(self, *_args) -> None:
        self.roi_combo.setEnabled(self.rb_roi.isChecked())
        self._view_cache = None
        self._refresh_model_combos()

    def _refresh_roi_combo(self) -> None:
        cur = self.roi_combo.currentText()
        names = combos.rois_with_maps(self.session)
        self.roi_combo.blockSignals(True)
        self.roi_combo.clear()
        self.roi_combo.addItems(names)
        if cur in names:
            self.roi_combo.setCurrentText(cur)
        self.roi_combo.blockSignals(False)
        self.rb_roi.setEnabled(bool(names))
        if not names and self.rb_roi.isChecked():
            self.rb_whole.setChecked(True)

    def _update_source_label(self) -> None:
        roi = self._source_roi()
        names = self._names()
        if roi:
            v = self._view()
            try:
                loc = combos.common_loc(v, names)
                txt = (f"{combos.source_text(roi, loc)} — Pixelkarten: "
                       + (", ".join(names) if names else "keine"))
            except ValueError as exc:
                txt = f"⚠ {exc}"
        elif self.rb_roi.isChecked():
            txt = "Keine ROI mit Pixelkarte vorhanden."
        else:
            txt = "Modelle: " + (", ".join(names) if names else "keine")
        self.lbl_src.setText(txt)

    # ------------------------------------------------------------------
    # Provider fuer das Karten-Panel (folgen dem angezeigten Ergebnis)
    # ------------------------------------------------------------------
    def _signal_provider(self):
        roi = self._shown.get("roi")
        if not roi:
            return self.session.signal_hl
        try:
            v = combos.view(self.session, roi)
        except KeyError:
            return None
        for m in self._shown.get("models") or v.model_names():
            try:
                sig = v.get_model_instance(m).signal_hl
            except KeyError:
                continue
            if sig is not None:
                return sig
        return None

    def _thickness(self):
        loc = self._shown.get("loc")
        if self._shown.get("roi"):
            if not loc:
                return None
            return qmod.thickness_reference(self.session, loc=loc)
        return qmod.thickness_reference(self.session)

    def _exclusion(self, shape):
        return combos.keep_mask(self.session, self._shown.get("roi"), shape,
                                self._shown.get("loc"))

    def _exclusion_mask(self):
        """Behalten-Maske fuer die aktuelle Quelle (Anker/Konsistenz)."""
        from ..core import exclusion as exc
        roi = self._source_roi()
        if not roi:
            shape = exc.nav_shape(self.session)
            return exc.keep_mask(self.session, shape) if shape else None
        v = self._view()
        names = self._involved_models() or v.model_names()
        try:
            loc = combos.common_loc(v, names)
        except ValueError:
            return None
        shape = combos._map_shape(v, names)
        return combos.keep_mask(self.session, roi, shape, loc) if shape else None

    def _export_meta(self) -> dict:
        roi, loc = self._shown.get("roi"), self._shown.get("loc")
        meta = {"quelle": "Kombinierte-Karte",
                "datenquelle": combos.source_text(roi, loc),
                "modelle": ", ".join(self._shown.get("models") or [])}
        if self._shown.get("label"):
            meta["kombination"] = self._shown["label"]
        if self._shown.get("recipe"):
            meta["rezept"] = combos.recipe_text(
                {"recipe": self._shown["recipe"], "kind": self._shown.get("kind"),
                 "details": self._shown.get("details")})
        return meta

    # ------------------------------------------------------------------
    def _refresh_model_combos(self) -> None:
        """Alle Modell-ComboBoxen mit den Modellen der Datenquelle befuellen."""
        self._refresh_roi_combo()
        self._view_cache = None
        names = self._names()

        def _sync(combo):
            cur = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            if cur in names:
                combo.setCurrentText(cur)
            combo.blockSignals(False)

        for cb in (self.op_model_a, self.op_model_b):
            _sync(cb)
        # Auch vorhandene Element-Zeilen aktualisieren
        for src_combo, _ in self._element_rows:
            _sync(src_combo)
        self._refresh_anchor_candidates()
        # k-Faktoren: Kalibrierungen der Session-Modelle (auch im ROI-Modus)
        cur = self.k_model_combo.currentText()
        with_k = [n for n in self.session.model_names() if self._model_k(n)]
        self.k_model_combo.blockSignals(True)
        self.k_model_combo.clear()
        self.k_model_combo.addItems(with_k)
        if cur in with_k:
            self.k_model_combo.setCurrentText(cur)
        self.k_model_combo.blockSignals(False)
        self._update_k_label()
        self._update_source_label()

    def _model_k(self, name: str) -> dict:
        """k-Faktoren eines Modells (Kalibrierung, egal ob dort aktiviert)."""
        try:
            mi = self.session.get_model_instance(name)
        except KeyError:
            return {}
        cal = (mi.quant_params or {}).get("calibration") or {}
        return dict(cal.get("k_factors") or {})

    def _selected_k(self):
        if not self.chk_k.isChecked():
            return None
        return self._model_k(self.k_model_combo.currentText()) or None

    def _update_k_label(self, *_args) -> None:
        k = self._model_k(self.k_model_combo.currentText())
        if not self.k_model_combo.count():
            self.lbl_k.setText("(kein Modell mit k-Faktoren)")
        elif k:
            self.lbl_k.setText(("angewandt: " if self.chk_k.isChecked() else "verfuegbar: ")
                               + ", ".join(f"{e}={v:.3f}" for e, v in k.items()))
        else:
            self.lbl_k.setText("")

    def _update_op_state(self) -> None:
        enabled = self.chk_use_op.isChecked()
        self.op_model_a.setEnabled(enabled)
        self.op_combo.setEnabled(enabled)
        self.op_model_b.setEnabled(enabled)
        self._on_rows_changed()

    # ------------------------------------------------------------------
    # Ankern / Konsistenz (Option B)
    # ------------------------------------------------------------------

    def _involved_models(self) -> list:
        """Modelle, die in der Kombination als Quelle vorkommen (+ Arithmetik)."""
        names = self._names()
        involved = []
        for src_combo, el_edit in self._element_rows:
            if el_edit.text().strip():
                mn = src_combo.currentText()
                if mn in names and mn not in involved:
                    involved.append(mn)
        if self.chk_use_op.isChecked():
            for mn in (self.op_model_a.currentText(),
                       self.op_model_b.currentText()):
                if mn in names and mn not in involved:
                    involved.append(mn)
        return involved

    def _model_elements(self, mn: str) -> list:
        try:
            mi = self._view().get_model_instance(mn)
        except KeyError:
            return []
        return list((mi.maps or {}).keys())

    def _refresh_anchor_candidates(self) -> None:
        """Anker-Combo mit Elementen fuellen, die in >=2 beteiligten Modellen sind."""
        involved = self._involved_models()
        counts: dict = {}
        for mn in involved:
            for el in self._model_elements(mn):
                counts[el] = counts.get(el, 0) + 1
        cands = [el for el, c in counts.items() if c >= 2]
        cur = self.anchor_combo.currentText()
        self.anchor_combo.blockSignals(True)
        self.anchor_combo.clear()
        self.anchor_combo.addItems(sorted(cands))
        if cur in cands:
            self.anchor_combo.setCurrentText(cur)
        self.anchor_combo.blockSignals(False)
        self._update_ref_label()

    def _current_ref_model(self, anchor_el: str) -> str:
        """Referenzmodell = Quelle des Anker-Elements in den Zeilen, sonst erstes
        beteiligtes Modell, das den Anker enthaelt."""
        if not anchor_el:
            return ""
        for src_combo, el_edit in self._element_rows:
            if el_edit.text().strip() == anchor_el:
                return src_combo.currentText()
        for mn in self._involved_models():
            if anchor_el in self._model_elements(mn):
                return mn
        return ""

    def _on_rows_changed(self) -> None:
        self._refresh_anchor_candidates()

    def _update_ref_label(self, *_) -> None:
        anchor_el = self.anchor_combo.currentText()
        ref = self._current_ref_model(anchor_el)
        if self.chk_anchor.isChecked() and anchor_el and ref:
            others = [m for m in self._involved_models() if m != ref]
            self.lbl_ref.setText(
                f"Referenzskala: {ref} (Anker {anchor_el}) → skaliert: "
                + (", ".join(others) if others else "—"))
        elif anchor_el and ref:
            self.lbl_ref.setText(f"Referenzskala: {ref} (Anker {anchor_el})")
        else:
            self.lbl_ref.setText("Referenzskala: —")

    def _show_consistency(self) -> None:
        if self.is_busy():
            return
        anchor_el = self.anchor_combo.currentText().strip()
        if not anchor_el:
            self._warn("Kein Anker-Element — es braucht ein Element, das in "
                       "mindestens zwei beteiligten Modellen vorkommt.")
            return
        ref = self._current_ref_model(anchor_el)
        others = [m for m in self._involved_models() if m != ref]
        if not ref or not others:
            self._warn("Fuer die Konsistenzkarte braucht es ein Referenzmodell "
                       "und mindestens ein weiteres Modell mit dem Anker-Element.")
            return
        roi = self._source_roi()
        v = self._view()
        try:
            loc = combos.common_loc(v, [ref] + others)
        except ValueError as exc:
            self._warn(str(exc))
            return
        mask = self._exclusion_mask()

        def fn():
            out = {}
            for other in others:
                sig = qmod.model_consistency_map(v, anchor_el, ref, other, mask=mask)
                if sig is not None:
                    out[f"{ref}/{other}"] = sig
            return out

        def on_done(cmaps):
            if not cmaps:
                self._warn("Keine Konsistenzkarte — Anker-Element fehlt in einem "
                           "Modell oder Kartenformen passen nicht.")
                return
            self._shown = {"roi": roi, "loc": loc, "models": [ref] + others}
            self._preview = None
            self.btn_hold.setEnabled(False)
            self.panel.set_maps(
                cmaps, f"Konsistenz I_{anchor_el} (Ref/Anderes; ≈1 = konsistent)")
            self.lbl_info.setText(
                f"Konsistenzkarte(n) fuer Anker {anchor_el} (Ref {ref}, "
                f"{combos.source_text(roi, loc)}): " + ", ".join(cmaps.keys())
                + "  —  ≈1 = konsistent, Abweichung = Modell-Diskrepanz.")
            self.log(f"Konsistenzkarte(n) berechnet (Anker {anchor_el}, Ref {ref}).")

        self.run_async(fn, on_done, "Berechne Konsistenzkarte ...")

    # ------------------------------------------------------------------
    # Element-Zeilen
    # ------------------------------------------------------------------

    def _add_element_row(self, element: str = "", model: str = "") -> None:
        names = self._names()
        if not names:
            self._warn("Keine Modelle mit Karten in der gewaehlten Datenquelle.")
            return
        row = QHBoxLayout()
        row.addWidget(QLabel("Element:"))
        el_edit = QLineEdit(element)
        el_edit.setMaximumWidth(60)
        el_edit.setToolTip("Elementsymbol, z. B. Mo, S, N")
        row.addWidget(el_edit)
        row.addWidget(QLabel("aus Modell:"))
        src_combo = QComboBox()
        src_combo.addItems(names)
        if model and model in names:
            src_combo.setCurrentText(model)
        row.addWidget(src_combo, 1)
        # Loesch-Knopf fuer diese Zeile
        btn_del = QPushButton("✕")
        btn_del.setMaximumWidth(30)
        btn_del.setToolTip("Diese Element-Zeile entfernen.")
        row_widget = QWidget()
        row_widget.setLayout(row)
        btn_del.clicked.connect(
            lambda: self._remove_element_row(row_widget, src_combo))
        row.addWidget(btn_del)
        self._el_layout.addWidget(row_widget)
        self._element_rows.append((src_combo, el_edit))
        # Anker-Kandidaten/Referenz folgen der Element-Zuweisung.
        el_edit.textChanged.connect(self._on_rows_changed)
        src_combo.currentTextChanged.connect(self._on_rows_changed)
        self._on_rows_changed()

    def _remove_element_row(self, row_widget: QWidget,
                            src_combo: QComboBox) -> None:
        for i, (cb, _) in enumerate(self._element_rows):
            if cb is src_combo:
                self._element_rows.pop(i)
                break
        self._el_layout.removeWidget(row_widget)
        row_widget.setParent(None)
        self._on_rows_changed()

    def _clear_element_rows(self) -> None:
        while self._element_rows:
            self._element_rows.pop()
        # Alle Widgets aus dem Layout entfernen
        for i in reversed(range(self._el_layout.count())):
            item = self._el_layout.itemAt(i)
            if item and item.widget():
                w = item.widget()
                self._el_layout.removeWidget(w)
                w.setParent(None)
        self._on_rows_changed()

    # ------------------------------------------------------------------
    # Rezept <-> UI
    # ------------------------------------------------------------------
    def _ui_recipe(self) -> Optional[dict]:
        """Rezept aus den Einstellungen links (None + Hinweis bei Fehlern)."""
        roi = self._source_roi()
        if self.rb_roi.isChecked() and not roi:
            self._warn("Keine ROI mit Pixelkarte gewaehlt.")
            return None
        names = self._names()
        use_op = self.chk_use_op.isChecked()
        if len(names) < 2 and not use_op:
            self._warn("Mindestens zwei Modelle mit Karten noetig fuer die "
                       "Kombination" + (f" (ROI '{roi}')." if roi else "."))
            return None

        element_sources: dict = {}
        for src_combo, el_edit in self._element_rows:
            el = el_edit.text().strip()
            if el:
                element_sources[el] = src_combo.currentText()
        if not element_sources and not use_op:
            self._warn("Bitte mindestens eine Element-Quelle angeben "
                       "oder Arithmetik aktivieren.")
            return None

        op_map = {"+ (A+B)": "add", "− (A−B)": "sub", "Mittel (A+B)/2": "mean"}
        operation = op_map.get(self.op_combo.currentText()) if use_op else None
        model_a = self.op_model_a.currentText() if use_op else None
        model_b = self.op_model_b.currentText() if use_op else None
        # Arithmetik ohne Element-Zeilen: alle gemeinsamen Elemente.
        if use_op and model_a and model_b and not element_sources:
            for el in (set(self._model_elements(model_a))
                       & set(self._model_elements(model_b))):
                element_sources[el] = model_a  # Platzhalter

        as_at = self.rb_atpct.isChecked()
        renorm = self.chk_renorm.isChecked()
        anchor_element = anchor_ref_model = None
        if self.chk_anchor.isChecked():
            if as_at and not renorm:
                self._warn("Ankern wirkt nur bei 'Roh-Intensitaet' oder "
                           "'at% + normieren' — bei 'at% ohne normieren' gibt es "
                           "keinen gemeinsamen Massstab.")
                return None
            anchor_element = self.anchor_combo.currentText().strip() or None
            anchor_ref_model = self._current_ref_model(anchor_element or "")
            if not anchor_element or not anchor_ref_model:
                self._warn("Ankern: kein gueltiges Anker-Element/Referenzmodell. "
                           "Es braucht ein Element in mindestens zwei Modellen.")
                return None
        k_factors = self._selected_k()
        if k_factors and not (as_at and renorm):
            self._warn("k-Faktoren wirken nur bei 'at%' + 'auf Auswahl normieren'.")
            return None
        return {"roi": roi, "element_sources": element_sources,
                "operation": operation, "model_a": model_a, "model_b": model_b,
                "as_atomic_percent": as_at, "renorm": renorm,
                "anchor_element": anchor_element,
                "anchor_ref_model": anchor_ref_model,
                "k_model": self.k_model_combo.currentText() if k_factors else None,
                "k_factors": dict(k_factors) if k_factors else None}

    def apply_recipe(self, r: dict) -> None:
        """Einstellungen links auf das Rezept ``r`` setzen."""
        roi = r.get("roi")
        self._refresh_roi_combo()
        if roi:
            if self.roi_combo.findText(roi) < 0:
                self._warn(f"ROI '{roi}' hat keine Pixelkarten mehr.")
                return
            self.roi_combo.setCurrentText(roi)
            self.rb_roi.setChecked(True)
        else:
            self.rb_whole.setChecked(True)
        self._on_source_changed()
        self._clear_element_rows()
        op = r.get("operation")
        if not op:
            for el, m in (r.get("element_sources") or {}).items():
                self._add_element_row(el, m)
        self.chk_use_op.setChecked(bool(op))
        if op:
            inv = {"add": "+ (A+B)", "sub": "− (A−B)", "mean": "Mittel (A+B)/2"}
            self.op_combo.setCurrentText(inv.get(op, "+ (A+B)"))
            self.op_model_a.setCurrentText(r.get("model_a") or "")
            self.op_model_b.setCurrentText(r.get("model_b") or "")
        (self.rb_atpct if r.get("as_atomic_percent", True)
         else self.rb_intensity).setChecked(True)
        self.chk_renorm.setChecked(bool(r.get("renorm", True)))
        self.chk_k.setChecked(bool(r.get("k_factors")))
        if r.get("k_model"):
            self.k_model_combo.setCurrentText(r["k_model"])
        self._refresh_anchor_candidates()
        self.chk_anchor.setChecked(bool(r.get("anchor_element")))
        if r.get("anchor_element"):
            self.anchor_combo.setCurrentText(r["anchor_element"])
        self._update_ref_label()

    # ------------------------------------------------------------------
    # Kombination bauen (Vorschau) / festhalten
    # ------------------------------------------------------------------
    def _build_combined(self) -> None:
        if self.is_busy():
            return
        recipe = self._ui_recipe()
        if recipe is None:
            return
        self._run_compute(recipe, lambda res: self._show_preview(recipe, res))

    def _run_compute(self, recipe: dict, done: Callable) -> None:
        def fn():
            try:
                return combos.compute(self.session, recipe)
            except ValueError as exc:
                return {"error": str(exc)}

        def on_done(res):
            if res.get("error"):
                self._warn(res["error"])
                return
            if not res.get("maps"):
                self._warn("Keine Karten erzeugt — pruefe die Element-Quellen "
                           "und dass die Modelle Karten enthalten.")
                return
            done(res)

        self.run_async(fn, on_done, "Berechne kombinierte Karten ...")

    def _show_preview(self, recipe: dict, res: dict) -> None:
        self._preview = (recipe, res)
        self._combined_maps = res["maps"]
        self._shown = {"roi": recipe.get("roi"), "loc": res.get("loc"),
                       "models": combos.involved_models(recipe),
                       "recipe": recipe, "kind": res["kind"],
                       "details": res.get("details")}
        self.table.clearSelection()
        self.panel.set_maps(res["maps"], "Vorschau · " + res["kind"])
        src = combos.source_text(recipe.get("roi"), res.get("loc"))
        info = (f"Vorschau ({src}): {len(res['maps'])} Elemente — "
                + ", ".join(res["maps"].keys()))
        af = (res.get("details") or {}).get("anchor_factors") or {}
        scaled = {m: f for m, f in af.items() if m != recipe.get("anchor_ref_model")}
        if scaled:
            info += " — Anker: " + ", ".join(f"{m} ×{f:.3f}" for m, f in scaled.items())
        self.lbl_info.setText(info + "  →  „Festhalten“ übernimmt sie in die Liste.")
        self.btn_hold.setEnabled(True)
        self.log(f"Kombinierte Karten berechnet ({src}, {res['kind']}).")

    def _hold(self) -> None:
        if not self._preview:
            return
        recipe, res = self._preview
        e = combos.hold(self.session, recipe, res)
        self._preview = None
        self.btn_hold.setEnabled(False)
        self.refresh_list(select=e["id"])
        self.lbl_info.setText(f"Festgehalten: {e['label']}")
        self.log(f"Kombination festgehalten: {e['label']}")

    # ------------------------------------------------------------------
    # Liste der festgehaltenen Kombinationen
    # ------------------------------------------------------------------
    def refresh_list(self, select: Optional[str] = None) -> None:
        if select is None:
            select = self._selected_id()
        self._filling = True
        try:
            items = combos.entries(self.session)
            self.table.setRowCount(len(items))
            for i, e in enumerate(items):
                r = e.get("recipe") or {}
                code, reasons = combos.status(self.session, e)
                stats = e.get("stats") or {}
                unit = "" if not r.get("as_atomic_percent", True) else " %"
                means = ", ".join(
                    f"{el} {s['mean']:.1f}{unit}" if unit else f"{el} {s['mean']:.3g}"
                    for el, s in stats.items()
                    if s.get("mean") is not None)
                cells = [e.get("label", ""), combos.source_text(r.get("roi"), e.get("loc")),
                         combos.assignment_text(r), e.get("kind", ""), means,
                         f"{STATUS_ICON.get(code, '–')} {combos.STATUS_TEXT.get(code, '')}"]
                for j, txt in enumerate(cells):
                    it = QTableWidgetItem(str(txt))
                    if j == 0:
                        it.setData(Qt.UserRole, e.get("id"))
                        it.setFlags(it.flags() | Qt.ItemIsEditable)
                    else:
                        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    tip = [f"Festgehalten: {e.get('held', '')}",
                           f"Rezept: {combos.recipe_text(e)}",
                           f"Herkunft: {combos.stamps_text(e)}"]
                    if reasons:
                        tip.append("Status: " + " ".join(reasons))
                    it.setToolTip("\n".join(tip))
                    self.table.setItem(i, j, it)
                if select and e.get("id") == select:
                    self.table.selectRow(i)
            self.table.resizeColumnsToContents()
        finally:
            self._filling = False
        self._update_list_buttons()

    def _selected_id(self) -> Optional[str]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        it = self.table.item(rows[0].row(), 0)
        return it.data(Qt.UserRole) if it else None

    def _selected(self) -> Optional[dict]:
        eid = self._selected_id()
        return combos.get(self.session, eid) if eid else None

    def _update_list_buttons(self) -> None:
        has = self._selected() is not None
        for b in (self.btn_apply, self.btn_recompute, self.btn_remove):
            b.setEnabled(has)
        self.btn_csv.setEnabled(bool(combos.entries(self.session)))

    def _on_select(self) -> None:
        self._update_list_buttons()
        if self._filling:
            return
        e = self._selected()
        if e is None:
            return
        self.show_entry(e)

    def show_entry(self, e: dict) -> None:
        maps = combos.maps_of(e)
        r = e.get("recipe") or {}
        self._shown = {"roi": r.get("roi"),
                       "loc": tuple(e["loc"]) if e.get("loc") else None,
                       "models": combos.involved_models(r), "recipe": r,
                       "kind": e.get("kind"), "details": e.get("details"),
                       "label": e.get("label")}
        self._combined_maps = maps
        if maps:
            self.panel.set_maps(maps, e.get("kind") or "at%")
        else:
            self.panel.clear()
        code, reasons = combos.status(self.session, e)
        txt = f"{e.get('label')} — {combos.STATUS_TEXT.get(code, '')}"
        if reasons:
            txt += ": " + " ".join(reasons)
        self.lbl_info.setText(txt)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 0:
            return
        e = combos.get(self.session, item.data(Qt.UserRole))
        if e is None:
            return
        name = item.text().strip()
        if name:
            e["label"] = name
        else:
            self.refresh_list()

    def _apply_selected(self) -> None:
        e = self._selected()
        if e is not None:
            self.apply_recipe(e.get("recipe") or {})

    def _recompute_selected(self) -> None:
        e = self._selected()
        if e is None or self.is_busy():
            return
        recipe = dict(e.get("recipe") or {})
        eid = e["id"]

        def done(res):
            new = combos.hold(self.session, recipe, res, eid=eid)
            self.refresh_list(select=new["id"])
            self.show_entry(new)
            self.log(f"Kombination neu berechnet: {new['label']}")

        self._run_compute(recipe, done)

    def _remove_selected(self) -> None:
        e = self._selected()
        if e is None:
            return
        if QMessageBox.question(
                self, "Entfernen",
                f"Festgehaltene Kombination „{e.get('label')}“ entfernen?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        combos.remove(self.session, e["id"])
        self.refresh_list()

    def _export_csv(self) -> None:
        items = combos.entries(self.session)
        if not items:
            return
        base = (getattr(self.session, "name", "") or "kombination").strip() or "kombination"
        path, _ = QFileDialog.getSaveFileName(
            self, "Kombinationen als CSV",
            os.path.join(settings.last_dir("export"), f"{base}_kombinationen.csv"),
            "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        try:
            n = combos.write_csv(self.session, items, path)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"CSV nicht geschrieben: {exc}")
            return
        self.log(f"{n} Zeilen nach {path} exportiert.")

    # ------------------------------------------------------------------
    def _warn(self, msg: str) -> None:
        QMessageBox.warning(self, "Hinweis", msg)

    def reset(self) -> None:
        self._clear_element_rows()
        self._combined_maps = {}
        self._preview = None
        self.btn_hold.setEnabled(False)
        self._shown = {"roi": None, "loc": None, "models": []}
        self.panel.clear()
        self.lbl_info.setText("-")
        self.refresh_list()

    def refresh_after_load(self) -> None:
        self._view_cache = None
        self._preview = None
        self.btn_hold.setEnabled(False)
        self._refresh_model_combos()
        self.refresh_list()
        if self._combined_maps:
            self.panel.set_maps(self._combined_maps, "at%")
