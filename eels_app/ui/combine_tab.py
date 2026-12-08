"""Reiter „Kombinieren".

Stellt Ergebnisse mehrerer Quantifizierungsmodelle kombiniert dar:
- Elementweise Zuweisung: jedes Element bezieht seine Daten aus einem
  benannten Quell-Modell (z. B. Mo aus „Mo+N", S aus „Mo+S").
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
Referenzskala des gemeinsamen Elements. Referenzmodell = Quelle des Anker-Elements
(automatisch aus der Element-Zuordnung).

Nutzt das :class:`MapDisplayPanel` fuer die Anzeige — identische Werkzeuge
wie Quant- und ROI-Karten.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core import exclusion as exc
from ..core import quantification as qmod
from ..core.session import EELSSession
from .layout_helpers import make_split_layout
from .map_display import MapDisplayPanel


class CombineTab(QWidget):
    """Kombinierte Darstellung mehrerer Modell-Karten."""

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
        self._element_rows: list = []  # (src_combo, op_combo)

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(
            self._build_controls(), self._build_view(), init_left=350))

    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)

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
            "Zwei Modelle elementweise verrechnen (z. B. Differenz).")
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
            "dem N-Modell). Elemente ohne Eintrag behalten k = 1.")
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
        btn_build.clicked.connect(self._build_combined)
        v.addWidget(btn_build)
        self.lbl_info = QLabel("-")
        self.lbl_info.setWordWrap(True)
        v.addWidget(self.lbl_info)
        v.addStretch(1)
        return panel

    def _build_view(self) -> QWidget:
        self.panel = MapDisplayPanel(
            self.log, signal_provider=self._signal_provider,
            export_meta_provider=self._export_meta,
            thickness_provider=lambda: qmod.thickness_reference(self.session),
            exclusion_provider=lambda shape: exc.keep_mask(self.session, shape))
        return self.panel

    def _exclusion_mask(self):
        """Pixel-Ausschluss auf dem vollen SI-Gitter (fuer Anker/Konsistenz)."""
        shape = exc.nav_shape(self.session)
        return exc.keep_mask(self.session, shape) if shape else None

    # ------------------------------------------------------------------
    def _signal_provider(self):
        return self.session.signal_hl

    def _export_meta(self) -> dict:
        return {"quelle": "Kombinierte-Karte",
                "modelle": ", ".join(self.session.model_names())}

    def _refresh_model_combos(self) -> None:
        """Alle Modell-ComboBoxen mit den aktuellen Session-Modellen befuellen."""
        names = self.session.model_names()
        if not names:
            return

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
        # k-Faktoren: nur Modelle mit Kalibrierung anbieten
        cur = self.k_model_combo.currentText()
        with_k = [n for n in names if self._model_k(n)]
        self.k_model_combo.blockSignals(True)
        self.k_model_combo.clear()
        self.k_model_combo.addItems(with_k)
        if cur in with_k:
            self.k_model_combo.setCurrentText(cur)
        self.k_model_combo.blockSignals(False)
        self._update_k_label()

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
        names = self.session.model_names()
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

    def _refresh_anchor_candidates(self) -> None:
        """Anker-Combo mit Elementen fuellen, die in >=2 beteiligten Modellen sind."""
        involved = self._involved_models()
        counts: dict = {}
        for mn in involved:
            mi = self.session.get_model_instance(mn)
            for el in (mi.maps or {}).keys():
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
            mi = self.session.get_model_instance(mn)
            if anchor_el in (mi.maps or {}):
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

        mask = self._exclusion_mask()

        def fn():
            out = {}
            for other in others:
                sig = qmod.model_consistency_map(
                    self.session, anchor_el, ref, other, mask=mask)
                if sig is not None:
                    out[f"{ref}/{other}"] = sig
            return out

        def on_done(cmaps):
            if not cmaps:
                self._warn("Keine Konsistenzkarte — Anker-Element fehlt in einem "
                           "Modell oder Kartenformen passen nicht.")
                return
            self.panel.set_maps(
                cmaps, f"Konsistenz I_{anchor_el} (Ref/Anderes; ≈1 = konsistent)")
            self.lbl_info.setText(
                f"Konsistenzkarte(n) fuer Anker {anchor_el} (Ref {ref}): "
                + ", ".join(cmaps.keys())
                + "  —  ≈1 = konsistent, Abweichung = Modell-Diskrepanz.")
            self.log(f"Konsistenzkarte(n) berechnet (Anker {anchor_el}, Ref {ref}).")

        self.run_async(fn, on_done, "Berechne Konsistenzkarte ...")

    # ------------------------------------------------------------------
    # Element-Zeilen
    # ------------------------------------------------------------------

    def _add_element_row(self, element: str = "", model: str = "") -> None:
        names = self.session.model_names()
        if not names:
            self._warn("Keine Modelle in der Session vorhanden.")
            return
        row = QHBoxLayout()
        row.addWidget(QLabel("Element:"))
        from PyQt5.QtWidgets import QLineEdit
        el_edit = QLineEdit(element)
        el_edit.setMaximumWidth(60)
        el_edit.setToolTip("Elementsymbol, z. B. Mo, S, N")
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
            cb, _ = self._element_rows.pop()
        # Alle Widgets aus dem Layout entfernen
        for i in reversed(range(self._el_layout.count())):
            item = self._el_layout.itemAt(i)
            if item and item.widget():
                w = item.widget()
                self._el_layout.removeWidget(w)
                w.setParent(None)
        self._on_rows_changed()

    # ------------------------------------------------------------------
    # Kombination bauen
    # ------------------------------------------------------------------

    def _build_combined(self) -> None:
        if self.is_busy():
            return
        if len(self.session.model_names()) < 2 and not self.chk_use_op.isChecked():
            self._warn("Mindestens zwei Modelle noetig fuer die Kombination.")
            return

        # Element-Quellen aus den UI-Zeilen lesen
        element_sources: dict = {}
        for src_combo, el_edit in self._element_rows:
            el = el_edit.text().strip()
            if el:
                element_sources[el] = src_combo.currentText()

        if not element_sources and not self.chk_use_op.isChecked():
            self._warn("Bitte mindestens eine Element-Quelle angeben "
                       "oder Arithmetik aktivieren.")
            return

        use_op = self.chk_use_op.isChecked()
        op_map = {"+ (A+B)": "add", "− (A−B)": "sub",
                  "Mittel (A+B)/2": "mean"}
        operation = op_map.get(self.op_combo.currentText()) if use_op else None
        model_a = self.op_model_a.currentText() if use_op else None
        model_b = self.op_model_b.currentText() if use_op else None

        # Wenn Arithmetik, aber keine element_sources: alle gemeinsamen nehmen
        if use_op and model_a and model_b and not element_sources:
            mia = self.session.get_model_instance(model_a)
            mib = self.session.get_model_instance(model_b)
            if mia.maps and mib.maps:
                for el in set(mia.maps.keys()) & set(mib.maps.keys()):
                    element_sources[el] = model_a  # Platzhalter

        as_at = self.rb_atpct.isChecked()
        renorm = self.chk_renorm.isChecked()

        # Ankern (Option B): nur sinnvoll, wenn ueber Intensitaeten gerechnet wird.
        anchor_element = None
        anchor_ref_model = None
        if self.chk_anchor.isChecked():
            want_intensity = (not as_at) or renorm
            if not want_intensity:
                self._warn("Ankern wirkt nur bei 'Roh-Intensitaet' oder "
                           "'at% + normieren' — bei 'at% ohne normieren' gibt es "
                           "keinen gemeinsamen Massstab.")
                return
            anchor_element = self.anchor_combo.currentText().strip() or None
            anchor_ref_model = self._current_ref_model(anchor_element or "")
            if not anchor_element or not anchor_ref_model:
                self._warn("Ankern: kein gueltiges Anker-Element/Referenzmodell. "
                           "Es braucht ein Element in mindestens zwei Modellen.")
                return

        # Pixel-Ausschluss (z. B. Pt-Schicht) aus dem Anker-Faktor heraushalten.
        mask = self._exclusion_mask()
        k_factors = self._selected_k()
        if k_factors and not (as_at and renorm):
            self._warn("k-Faktoren wirken nur bei 'at%' + 'auf Auswahl normieren'.")
            return

        def fn():
            return qmod.combine_model_maps(
                self.session,
                element_sources=element_sources,
                operation=operation,
                model_a=model_a,
                model_b=model_b,
                as_atomic_percent=as_at,
                renorm=renorm,
                anchor_element=anchor_element,
                anchor_ref_model=anchor_ref_model,
                mask=mask,
                k_factors=k_factors)

        def on_done(maps):
            if not maps:
                self._warn("Keine Karten erzeugt — pruefe die Element-Quellen "
                           "und dass die Modelle Karten enthalten.")
                return
            self._combined_maps = maps
            kind = "at%" if as_at else "Intensitaet"
            if use_op:
                op_label = {"add": "A+B", "sub": "A−B",
                            "mean": "(A+B)/2"}.get(operation, operation)
                kind += f" ({op_label})"
            if anchor_element:
                kind += f" · geankert auf {anchor_element}"
            if k_factors:
                kind += " · k-kalibriert"
            self.panel.set_maps(maps, kind)
            info = (f"Kombinierte Karten ({len(maps)} Elemente): "
                    + ", ".join(maps.keys()))
            if anchor_element:
                info += (f"  —  geankert auf {anchor_element} "
                         f"(Ref {anchor_ref_model}).")
            self.lbl_info.setText(info)
            self.log(f"Kombinierte Karten berechnet ({kind}).")

        self.run_async(fn, on_done, "Berechne kombinierte Karten ...")

    # ------------------------------------------------------------------
    def _warn(self, msg: str) -> None:
        QMessageBox.warning(self, "Hinweis", msg)

    def reset(self) -> None:
        self._clear_element_rows()
        self._combined_maps = {}
        self.panel.clear()
        self.lbl_info.setText("-")

    def refresh_after_load(self) -> None:
        self._refresh_model_combos()
        if self._combined_maps:
            self.panel.set_maps(self._combined_maps, "at%")
