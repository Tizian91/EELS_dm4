"""Unterreiter „Verhältnisse“ (Quant-Reiter: ganze Karte, ROI-Reiter: ROI-
Pixelkarten): Verhaeltniskarte Z/N innerhalb EINES Modells berechnen,
normieren, festhalten - Rechnung in :mod:`core.ratios`.

Links Steuerung + Liste der festgehaltenen Verhaeltnisse, rechts die Karte im
:class:`MapDisplayPanel` (kompakt, mit fester Skala fuer Proben-Vergleiche).
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import combos
from ..core import ratios as rmod
from . import settings
from .layout_helpers import make_split_layout
from .map_display import MapDisplayPanel

STATUS_ICON = {"ok": "✓", "stale": "⚠", "missing": "✗", None: "–"}
COLUMNS = ["Name", "Quelle", "Modell", "Verhältnis", "Σ-Verh.", "Normierung",
           "Streuung/Rauschen", "Status"]


def _f(v, fmt="{:.4g}") -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "–"
    return fmt.format(v) if np.isfinite(v) else "–"


def stats_text(st: dict, recipe: dict, norm_value=None) -> str:
    """Mehrzeiliger Ergebnistext (Vorschau und festgehaltene Eintraege)."""
    lab = rmod.ratio_label(recipe)
    lines = [f"Σ{recipe.get('numerator')}/Σ{recipe.get('denominator')} = "
             f"{_f(st.get('sum_ratio'))}   ·   Median {_f(st.get('median'))}"
             f"   ·   {st.get('n', 0)} Pixel"]
    if norm_value is not None:
        lines.append(f"Normiert: {lab} / {_f(norm_value)} → Σ-Wert "
                     f"{_f(st.get('normalized_sum'), '{:.3f}')}")
    lines.append(
        f"Streuung der Pixel {_f(st.get('pixel_cv'), '{:.1%}')}, Pixelrauschen "
        f"(Nachbarn) {_f(st.get('noise_cv'), '{:.1%}')}, aus Fit-σ "
        f"{_f(st.get('expected_cv'), '{:.1%}')}")
    lines.append("→ " + rmod.homogeneity_text(st))
    sc = st.get("scales") or []
    if len(sc) > 1:
        lines.append("Homogenität je Binning (Intensitäten in Blöcken summiert):")
        lines += ["  " + ln for ln in rmod.scales_text(sc).splitlines()]
        verdict = rmod.scale_verdict(sc)
        if verdict:
            lines.append("→ " + verdict)
    th = st.get("thickness")
    if th and th.get("scales"):
        lines.append(f"Korrelation mit der Dicke ({th.get('label')}), gleiche Blöcke:")
        lines += ["  " + ln for ln in rmod.thickness_text(th).splitlines()]
        verdict = rmod.thickness_verdict(th)
        if verdict:
            lines.append("→ " + verdict)
    elif "thickness" not in st:
        lines.append("Dicken-Korrelation: nicht vorhanden (keine Dickenkarte - "
                     "Vorverarbeitung → Dicke - oder vor dieser Funktion festgehalten).")
    return "\n".join(lines)


class RatioPanel(QWidget):
    """Verhaeltnis-Steuerung + Karte + festgehaltene Liste.

    ``roi_mode=False``: Datenquelle ganze Karte (Quant-Reiter); ``True``:
    Pixelkarten einer ROI (ROI-Reiter, Auswahl ueber :meth:`set_roi`)."""

    def __init__(self, get_session: Callable, run_async: Callable,
                 log: Callable[[str], None], *, roi_mode: bool = False,
                 is_busy: Optional[Callable[[], bool]] = None,
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self._get_session = get_session
        self.run_async = run_async
        self.log = log
        self.roi_mode = bool(roi_mode)
        self.is_busy = is_busy or (lambda: False)
        self._preview = None          # (recipe, result)
        self._shown = None            # {"recipe", "loc", "entry_id"}
        self._arrays = None           # Rohdaten der Vorschau (Dicken-Dialog)
        self._thick_dialog = None
        self._filling = False
        self._dirty = True
        self.open_exclusion = None    # vom Hauptfenster (via Reiter) gesetzt

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.panel = MapDisplayPanel(
            log, signal_provider=self._signal, compact=True,
            export_meta_provider=self._export_meta,
            model_provider=lambda: (self._shown or {}).get("recipe", {}).get("model"))
        self.panel.open_exclusion = self._open_exclusion
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.panel)
        root.addWidget(make_split_layout(self._build_controls(), scroll,
                                         init_left=400, min_left=300))

    @property
    def session(self):
        return self._get_session()

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)

        g = QGroupBox("Verhältnis (Zähler und Nenner aus EINEM Modell)")
        form = QFormLayout(g)
        self.roi_combo = QComboBox()
        self.roi_combo.setToolTip("ROI mit Pixelkarte(n). Folgt der Auswahl in "
                                  "der ROI-Liste.")
        self.roi_combo.currentIndexChanged.connect(self._on_source_changed)
        if self.roi_mode:
            form.addRow("ROI:", self.roi_combo)
        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        form.addRow("Modell:", self.model_combo)
        er = QHBoxLayout()
        self.num_combo = QComboBox()
        self.den_combo = QComboBox()
        btn_swap = QPushButton("⇄")
        btn_swap.setFixedWidth(28)
        btn_swap.setToolTip("Zähler und Nenner tauschen")
        btn_swap.clicked.connect(self._swap)
        er.addWidget(self.num_combo, 1)
        er.addWidget(QLabel("/"))
        er.addWidget(self.den_combo, 1)
        er.addWidget(btn_swap)
        form.addRow("Zähler / Nenner:", er)
        self.chk_k = QCheckBox("k-Faktoren der Kalibrierung anwenden")
        self.chk_k.setToolTip(
            "Verhältnis × k_Zähler/k_Nenner aus der Kalibrierung des Modells "
            "(Reiter Quantifizierung, „Kalibrierung“). Nach der Normierung auf "
            "einen Referenzwert kürzt sich k heraus, WENN die Referenz mit "
            "derselben Einstellung gerechnet wurde.")
        form.addRow(self.chk_k)
        self.spin_thr = QSpinBox()
        self.spin_thr.setRange(0, 90)
        self.spin_thr.setValue(10)
        self.spin_thr.setSuffix(" % des Medians")
        self.spin_thr.setToolTip(
            "Pixel, deren NENNER unter diesem Anteil seines Medians liegt, "
            "werden verworfen (Vakuum, Poren, Pt) - dort explodiert das "
            "Verhältnis. Pixel-Ausschluss (und bei ROIs das t/λ-Fenster) "
            "gilt zusätzlich.")
        form.addRow("Nenner-Schwelle:", self.spin_thr)
        self.spin_smooth = QSpinBox()
        self.spin_smooth.setRange(1, 15)
        self.spin_smooth.setValue(1)
        self.spin_smooth.setSpecialValueText("aus")
        self.spin_smooth.setPrefix("n=")
        self.spin_smooth.setToolTip(
            "Glättet die INTENSITÄTEN (n×n-Box, nur gültige Pixel) VOR dem "
            "Teilen - nie das Verhältnis selbst. Die Homogenitäts-Kennzahl "
            "wird immer auf den ungeglätteten Pixeln bestimmt.")
        form.addRow("Glätten:", self.spin_smooth)
        v.addWidget(g)

        g2 = QGroupBox("Normierung")
        nv = QVBoxLayout(g2)
        self.rb_none = QRadioButton("keine (Verhältnis selbst)")
        self.rb_self = QRadioButton("auf eigenen Wert ΣZ/ΣN (Karte um 1)")
        self.rb_factor = QRadioButton("auf Referenzwert:")
        self.rb_none.setChecked(True)
        self._norm_group = QButtonGroup(self)
        for i, rb in enumerate((self.rb_none, self.rb_self, self.rb_factor)):
            self._norm_group.addButton(rb, i)
            nv.addWidget(rb)
        self.rb_self.setToolTip("Zeigt die relative Abweichung jedes Pixels vom "
                                "Mittelwert der eigenen Karte (Homogenität).")
        self.rb_factor.setToolTip(
            "Teilt durch einen Referenzwert, z. B. ⟨N/Mo⟩ der Zielprobe "
            "(N50). Beide Proben auf denselben Wert normieren -> gleiche "
            "Skala, 1 = Referenz.")
        fr = QHBoxLayout()
        self.spin_factor = QDoubleSpinBox()
        self.spin_factor.setRange(0.0, 1e6)
        self.spin_factor.setDecimals(5)
        self.spin_factor.setSingleStep(0.01)
        self.spin_factor.setValue(1.0)
        fr.addSpacing(18)
        fr.addWidget(self.spin_factor)
        self.ed_origin = QLineEdit()
        self.ed_origin.setPlaceholderText("Herkunft, z. B. N50 ganze Karte")
        self.ed_origin.setToolTip("Woher stammt der Referenzwert? Steht im "
                                  "Protokoll und in der Zusammenfassung.")
        fr.addWidget(self.ed_origin, 1)
        nv.addLayout(fr)
        rr = QHBoxLayout()
        rr.addSpacing(18)
        self.btn_ref_folder = QPushButton("Referenz aus Session-Ordner …")
        self.btn_ref_folder.setToolTip(
            "Liest die festgehaltenen Verhältnisse einer ANDEREN gespeicherten "
            "Session (z. B. N50) - nur deren ratios.json, keine Daten - und "
            "übernimmt ΣZ/ΣN samt Herkunft (Session, Eintrag, Datum) als "
            "Referenzwert.")
        self.btn_ref_folder.clicked.connect(self._load_reference)
        rr.addWidget(self.btn_ref_folder)
        rr.addStretch(1)
        nv.addLayout(rr)
        self._factor_source = None     # dict aus einer gelesenen Referenz
        self.spin_factor.valueChanged.connect(self._factor_edited)
        self.ed_origin.textEdited.connect(self._factor_edited)
        self._norm_group.buttonClicked.connect(self._update_norm_widgets)
        v.addWidget(g2)

        row = QHBoxLayout()
        self.btn_compute = QPushButton("Berechnen")
        self.btn_compute.clicked.connect(self.compute)
        self.btn_hold = QPushButton("Festhalten")
        self.btn_hold.setEnabled(False)
        self.btn_hold.setToolTip("Vorschau mit Rezept, Kennzahlen und Herkunft "
                                 "in die Liste übernehmen (wird mit der Session "
                                 "gespeichert).")
        self.btn_hold.clicked.connect(self._hold)
        row.addWidget(self.btn_compute)
        row.addWidget(self.btn_hold)
        v.addLayout(row)
        self.btn_thick = QPushButton("Gegen Dicke: Karten && Streudiagramm …")
        self.btn_thick.setToolTip(
            "Verhältnis, Dickenkarte, Abweichung vom Dickentrend und Streu-"
            "diagramm Verhältnis gegen Dicke - je Binning-Stufe (dieselben "
            "Blöcke wie die Homogenitäts-Kennzahl).")
        self.btn_thick.setEnabled(False)
        self.btn_thick.clicked.connect(self._open_thickness)
        v.addWidget(self.btn_thick)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.lbl_info)

        g3 = QGroupBox("Festgehalten")
        tv = QVBoxLayout(g3)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setMinimumHeight(140)
        self.table.itemSelectionChanged.connect(self._on_selected)
        self.table.itemChanged.connect(self._on_item_changed)
        tv.addWidget(self.table, 1)
        br = QHBoxLayout()
        self.btn_apply = QPushButton("Rezept übernehmen")
        self.btn_apply.setToolTip("Einstellungen des gewählten Eintrags in die "
                                  "Steuerung oben übernehmen.")
        self.btn_apply.clicked.connect(self._apply_selected)
        self.btn_recompute = QPushButton("Neu berechnen")
        self.btn_recompute.setToolTip("Gewählten Eintrag mit seinem Rezept auf "
                                      "dem aktuellen Fit neu rechnen (Name bleibt).")
        self.btn_recompute.clicked.connect(self._recompute_selected)
        self.btn_remove = QPushButton("Entfernen")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_csv = QPushButton("CSV …")
        self.btn_csv.setToolTip("Alle festgehaltenen Verhältnisse (Kennzahlen, "
                                "Normierung, Herkunft) als Tabelle.")
        self.btn_csv.clicked.connect(self._export_csv)
        br.addWidget(self.btn_apply)
        br.addWidget(self.btn_recompute)
        tv.addLayout(br)
        br2 = QHBoxLayout()
        self.btn_as_ref = QPushButton("Als Referenz verwenden")
        self.btn_as_ref.setToolTip("ΣZ/ΣN des gewählten Eintrags als Referenzwert "
                                   "für die Normierung übernehmen (z. B. eine "
                                   "ROI auf eine andere beziehen).")
        self.btn_as_ref.clicked.connect(self._use_as_reference)
        br2.addWidget(self.btn_as_ref)
        br2.addWidget(self.btn_remove)
        br2.addWidget(self.btn_csv)
        tv.addLayout(br2)
        self.lbl_entry = QLabel("")
        self.lbl_entry.setWordWrap(True)
        self.lbl_entry.setTextInteractionFlags(Qt.TextSelectableByMouse)
        tv.addWidget(self.lbl_entry)
        v.addWidget(g3, 1)
        self._update_norm_widgets()
        self._update_entry_buttons()
        return w

    # ------------------------------------------------------------------
    # Auffrischen
    # ------------------------------------------------------------------
    def showEvent(self, ev) -> None:  # noqa: N802 - Qt
        # Immer auffrischen: neue Fits/Modelle/ROIs und Status (veraltet?).
        super().showEvent(ev)
        self.refresh()

    def mark_dirty(self) -> None:
        """Modelle/ROIs/Fits haben sich geaendert: beim naechsten Zeigen auf-
        frischen (sofort, wenn sichtbar)."""
        self._dirty = True
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        """Auswahllisten + festgehaltene Liste neu aufbauen (nicht waehrend
        ein Worker laeuft - Status/Elemente lesen die Modelle)."""
        if self.is_busy():
            self._dirty = True
            return
        self._dirty = False
        self._filling = True
        try:
            if self.roi_mode:
                cur = self.roi_combo.currentText()
                names = combos.rois_with_maps(self.session)
                self.roi_combo.blockSignals(True)
                self.roi_combo.clear()
                self.roi_combo.addItems(names)
                if cur in names:
                    self.roi_combo.setCurrentText(cur)
                self.roi_combo.blockSignals(False)
            self._fill_models()
        finally:
            self._filling = False
        self.refresh_list()

    def reset(self) -> None:
        self._preview = None
        self._shown = None
        self._arrays = None
        self.btn_thick.setEnabled(False)
        self.btn_hold.setEnabled(False)
        self.lbl_info.setText("")
        self.panel.clear()
        self.mark_dirty()

    def set_roi(self, name: Optional[str]) -> None:
        """ROI-Reiter: Auswahl der ROI-Liste uebernehmen (falls mit Pixelkarte)."""
        if not self.roi_mode or not name:
            return
        if self.roi_combo.findText(name) < 0:
            if self.is_busy():
                return
            self.refresh()
        if self.roi_combo.findText(name) >= 0 and self.roi_combo.currentText() != name:
            self.roi_combo.setCurrentText(name)

    def _roi(self) -> Optional[str]:
        if not self.roi_mode:
            return None
        return self.roi_combo.currentText() or None

    def _fill_models(self) -> None:
        cur = self.model_combo.currentText()
        if self.roi_mode and not self._roi():
            names = []
        else:
            names = rmod.available_models(self.session, self._roi())
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(names)
        if cur in names:
            self.model_combo.setCurrentText(cur)
        elif not self.roi_mode:
            active = getattr(self.session, "_active_model", "")
            if active in names:
                self.model_combo.setCurrentText(active)
        self.model_combo.blockSignals(False)
        self._fill_elements()

    def _fill_elements(self) -> None:
        model = self.model_combo.currentText()
        els = (rmod.model_elements(self.session, self._roi(), model)
               if model else [])
        cur_n, cur_d = self.num_combo.currentText(), self.den_combo.currentText()
        for cb in (self.num_combo, self.den_combo):
            cb.blockSignals(True)
            cb.clear()
            cb.addItems(els)
        if cur_n in els:
            self.num_combo.setCurrentText(cur_n)
        if cur_d in els:
            self.den_combo.setCurrentText(cur_d)
        elif "Mo" in els:
            self.den_combo.setCurrentText("Mo")
        if self.num_combo.currentText() == self.den_combo.currentText() and len(els) > 1:
            other = [e for e in els if e != self.den_combo.currentText()]
            self.num_combo.setCurrentText(other[0])
        for cb in (self.num_combo, self.den_combo):
            cb.blockSignals(False)
        k = rmod.k_factors_of(self.session, self._roi(), model) if model else None
        self.chk_k.setEnabled(bool(k))
        if not k:
            self.chk_k.setChecked(False)
        self.chk_k.setToolTip(self.chk_k.toolTip().split("\n\nAktuell")[0] + (
            "\n\nAktuell: " + ", ".join(f"{el}={v:.3f}" for el, v in k.items())
            if k else "\n\nAktuell: keine aktive Kalibrierung in diesem Modell."))

    def _on_source_changed(self, *_):
        if self._filling or self.is_busy():
            return
        self._fill_models()

    def _on_model_changed(self, *_):
        if self._filling or self.is_busy():
            return
        self._fill_elements()

    def _swap(self) -> None:
        n, d = self.num_combo.currentText(), self.den_combo.currentText()
        self.num_combo.setCurrentText(d)
        self.den_combo.setCurrentText(n)

    def _update_norm_widgets(self, *_):
        on = self.rb_factor.isChecked()
        self.spin_factor.setEnabled(on)
        self.ed_origin.setEnabled(on)

    def _factor_edited(self, *_):
        # Hand-Aenderung: eine eingelesene Referenz gilt nicht mehr.
        if self._factor_source is not None and not self._filling:
            self._factor_source = None

    # ------------------------------------------------------------------
    # Rezept <-> Steuerung
    # ------------------------------------------------------------------
    def norm_mode(self) -> str:
        if self.rb_self.isChecked():
            return "self"
        if self.rb_factor.isChecked():
            return "factor"
        return "none"

    def ui_recipe(self) -> dict:
        mode = self.norm_mode()
        src = None
        if mode == "factor":
            if self._factor_source:
                src = dict(self._factor_source)
            elif self.ed_origin.text().strip():
                src = {"text": self.ed_origin.text().strip()}
        return rmod.default_recipe(
            roi=self._roi(), model=self.model_combo.currentText() or None,
            numerator=self.num_combo.currentText() or None,
            denominator=self.den_combo.currentText() or None,
            use_k=bool(self.chk_k.isEnabled() and self.chk_k.isChecked()),
            min_den_frac=self.spin_thr.value() / 100.0,
            smooth=int(self.spin_smooth.value()),
            norm=mode,
            factor=(float(self.spin_factor.value()) if mode == "factor" else None),
            factor_source=src)

    def apply_recipe(self, r: dict) -> None:
        """Rezept in die Steuerung schreiben (Quelle, Modell, Elemente ...)."""
        self._filling = True
        try:
            if self.roi_mode and r.get("roi"):
                if self.roi_combo.findText(r["roi"]) < 0:
                    self.roi_combo.addItem(r["roi"])
                self.roi_combo.setCurrentText(r["roi"])
            self._fill_models()
            if r.get("model"):
                if self.model_combo.findText(r["model"]) < 0:
                    self.model_combo.addItem(r["model"])
                self.model_combo.setCurrentText(r["model"])
            self._fill_elements()
            for cb, key in ((self.num_combo, "numerator"), (self.den_combo, "denominator")):
                if r.get(key):
                    if cb.findText(r[key]) < 0:
                        cb.addItem(r[key])
                    cb.setCurrentText(r[key])
            self.chk_k.setChecked(bool(r.get("use_k")))
            self.spin_thr.setValue(int(round(float(r.get("min_den_frac") or 0) * 100)))
            self.spin_smooth.setValue(int(r.get("smooth") or 1))
            mode = r.get("norm") or "none"
            {"none": self.rb_none, "self": self.rb_self,
             "factor": self.rb_factor}.get(mode, self.rb_none).setChecked(True)
            if mode == "factor" and r.get("factor") is not None:
                self.spin_factor.setValue(float(r["factor"]))
            src = r.get("factor_source") or None
            self._factor_source = (dict(src) if src and src.get("session") else None)
            self.ed_origin.setText(rmod.source_label(src) if src else "")
        finally:
            self._filling = False
        self._update_norm_widgets()

    def set_reference(self, ref: dict) -> None:
        """Referenzwert (aus :func:`ratios.reference_of`) als Faktor setzen."""
        self._filling = True
        try:
            self.rb_factor.setChecked(True)
            self.spin_factor.setValue(float(ref["value"]))
            self.ed_origin.setText(rmod.source_label(ref))
            self._factor_source = dict(ref)
        finally:
            self._filling = False
        self._update_norm_widgets()

    def _accept_reference(self, ref: dict) -> bool:
        """Referenz pruefen (passt Z/N, k?) und als Faktor setzen."""
        if ref.get("value") is None:
            self._warn("Der Eintrag hat keinen gültigen Σ-Wert.")
            return False
        warns = rmod.reference_warnings(ref, self.ui_recipe())
        if warns and QMessageBox.question(
                self, "Referenz übernehmen?",
                "\n".join(warns) + "\n\nTrotzdem als Referenzwert übernehmen?") \
                != QMessageBox.Yes:
            return False
        self.set_reference(ref)
        self.log(f"Referenzwert {ref.get('numerator')}/{ref.get('denominator')} = "
                 f"{float(ref['value']):.4g} übernommen ({rmod.source_label(ref)}).")
        return True

    def _load_reference(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Session-Ordner der Referenzprobe", settings.last_dir("session"))
        if not folder:
            return
        try:
            refs = rmod.read_references(folder)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"Konnte die Verhältnisse nicht lesen: {exc}")
            return
        if not refs:
            self._warn("In diesem Ordner gibt es keine festgehaltenen Verhältnisse "
                       f"({rmod.RATIOS_FILE}). Dort zuerst ein Verhältnis berechnen, "
                       "festhalten und die Session speichern.")
            return
        refs = rmod.matching_references(refs, self.ui_recipe())
        ref = refs[0]
        if len(refs) > 1:
            texts = [f"{r.get('numerator')}/{r.get('denominator')} = "
                     f"{float(r['value']):.4g}  ·  {r.get('entry')}  "
                     f"({r.get('held') or '?'})" for r in refs]
            txt, ok = QInputDialog.getItem(
                self, "Referenzwert wählen",
                f"Festgehaltene Verhältnisse in „{refs[0].get('session')}“:",
                texts, 0, False)
            if not ok:
                return
            ref = refs[texts.index(txt)]
        self._accept_reference(ref)

    def _use_as_reference(self) -> None:
        e = self._selected_entry()
        if e is None:
            return
        self._accept_reference(rmod.reference_of(e, getattr(self.session, "name", "")))

    # ------------------------------------------------------------------
    # Berechnen / Festhalten
    # ------------------------------------------------------------------
    def compute(self) -> None:
        if self.is_busy():
            return
        recipe = self.ui_recipe()
        self._run(recipe, lambda res: self._show_preview(recipe, res))

    def _run(self, recipe: dict, done: Callable) -> None:
        session = self.session

        def fn():
            try:
                return rmod.compute(session, recipe)
            except (ValueError, KeyError) as exc:
                return {"error": str(exc)}

        def on_done(res):
            if not res or res.get("error"):
                self._warn((res or {}).get("error") or "Keine Karte erzeugt.")
                return
            done(res)

        self.run_async(fn, on_done, f"Berechne Verhältniskarte {rmod.ratio_label(recipe)} ...")

    def _show_preview(self, recipe: dict, res: dict) -> None:
        self._preview = (recipe, res)
        self._arrays = res.get("_arrays")
        self._shown = {"recipe": recipe, "loc": res.get("loc"), "entry_id": None,
                       "stats": res["stats"], "norm_value": res.get("norm_value")}
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.blockSignals(False)
        self._update_entry_buttons()
        self.panel.set_maps(res["maps"], self._kind_label(recipe, res.get("norm_value")))
        src = combos.source_text(recipe.get("roi"), res.get("loc"))
        txt = f"Vorschau ({src}, Modell {recipe['model']}):\n" + stats_text(
            res["stats"], recipe, res.get("norm_value"))
        if res.get("n_below"):
            txt += f"\n{res['n_below']} Pixel unter der Nenner-Schwelle verworfen."
        for w in res.get("warnings") or []:
            txt += f"\nHinweis: {w}"
        self.lbl_info.setText(txt)
        self.btn_hold.setEnabled(True)
        self._update_thick_button()
        self.log(f"Verhältniskarte {rmod.ratio_label(recipe)} ({src}, "
                 f"{recipe['model']}): Σ = {_f(res['sum_ratio'])}, "
                 f"{rmod.homogeneity_text(res['stats'])}.")

    @staticmethod
    def _kind_label(recipe: dict, norm_value=None) -> str:
        lab = rmod.ratio_label(recipe)
        if norm_value is not None:
            return f"{lab} / {norm_value:.4g}"
        return lab

    def _hold(self) -> None:
        if not self._preview:
            return
        recipe, res = self._preview
        e = rmod.hold(self.session, recipe, res)
        self._preview = None
        self.btn_hold.setEnabled(False)
        self.refresh_list(select=e["id"])
        self.lbl_info.setText(f"Festgehalten: {e['label']}")
        self.log(f"Verhältniskarte festgehalten: {e['label']}")

    # ------------------------------------------------------------------
    # Liste
    # ------------------------------------------------------------------
    def _items(self):
        lst = rmod.entries(self.session)
        if self.roi_mode:
            return [e for e in lst if (e.get("recipe") or {}).get("roi")]
        return rmod.entries_for(self.session, None)

    def refresh_list(self, select: Optional[str] = None) -> None:
        if select is None:
            cur = self._selected_entry()
            select = cur.get("id") if cur else None
        items = self._items()
        busy = self.is_busy()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        sel_row = None
        for row, e in enumerate(items):
            r = e.get("recipe") or {}
            st = e.get("stats") or {}
            code, reasons = (None, []) if busy else rmod.status(self.session, e)
            self.table.insertRow(row)
            cells = [e.get("label", ""), combos.source_text(r.get("roi"), e.get("loc")),
                     r.get("model", ""), rmod.ratio_label(r), _f(st.get("sum_ratio")),
                     rmod.norm_text(r, e.get("norm_value")),
                     _f(st.get("homogeneity"), "{:.2f}"),
                     f"{STATUS_ICON.get(code, '–')} {rmod.STATUS_TEXT.get(code, '')}"]
            for col, txt in enumerate(cells):
                it = QTableWidgetItem(str(txt))
                if col == 0:
                    it.setData(Qt.UserRole, e.get("id"))
                    it.setFlags(it.flags() | Qt.ItemIsEditable)
                else:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if col == len(cells) - 1 and reasons:
                    it.setToolTip("\n".join(reasons))
                self.table.setItem(row, col, it)
            if e.get("id") == select:
                sel_row = row
        self.table.resizeColumnsToContents()
        if sel_row is not None:
            self.table.selectRow(sel_row)
        self.table.blockSignals(False)
        self.btn_csv.setEnabled(bool(items))
        if sel_row is not None:
            self._on_selected()
        else:
            self._update_entry_buttons()

    def _selected_entry(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        it = self.table.item(rows[0].row(), 0)
        eid = it.data(Qt.UserRole) if it else None
        return rmod.get(self.session, eid) if eid else None

    def _update_entry_buttons(self) -> None:
        on = self._selected_entry() is not None
        for b in (self.btn_apply, self.btn_recompute, self.btn_remove,
                  self.btn_as_ref):
            b.setEnabled(on)

    def _on_selected(self) -> None:
        self._update_entry_buttons()
        e = self._selected_entry()
        if e is None:
            self.lbl_entry.setText("")
            return
        r = e.get("recipe") or {}
        maps = rmod.maps_of(e)
        if maps:
            self._shown = {"recipe": r, "loc": e.get("loc"), "entry_id": e.get("id"),
                           "stats": e.get("stats"), "norm_value": e.get("norm_value")}
            self._arrays = None
            self.panel.set_maps(maps, self._kind_label(r, e.get("norm_value")))
        self._update_thick_button()
        code, reasons = ((None, []) if self.is_busy()
                         else rmod.status(self.session, e))
        txt = [f"{e.get('label')} — {rmod.STATUS_TEXT.get(code, '')}"
               f" (festgehalten {e.get('held', '?')})",
               stats_text(e.get("stats") or {}, r, e.get("norm_value")),
               f"Normierung: {rmod.norm_text(r, e.get('norm_value'))}",
               f"Herkunft: {combos.stamps_text(e)}"]
        txt += [f"Hinweis: {w}" for w in e.get("warnings") or []]
        txt += reasons
        self.lbl_entry.setText("\n".join(txt))

    def _on_item_changed(self, item) -> None:
        if item.column() != 0:
            return
        e = rmod.get(self.session, item.data(Qt.UserRole))
        if e is None:
            return
        new = item.text().strip()
        if new and new != e.get("label"):
            e["label"] = new
            self.log(f"Verhältnis umbenannt: {new}")

    def _apply_selected(self) -> None:
        e = self._selected_entry()
        if e is not None:
            self.apply_recipe(e.get("recipe") or {})

    def _recompute_selected(self) -> None:
        e = self._selected_entry()
        if e is None or self.is_busy():
            return
        recipe, eid = dict(e.get("recipe") or {}), e.get("id")

        def done(res):
            new = rmod.hold(self.session, recipe, res, eid=eid)
            self.refresh_list(select=new["id"])
            self.log(f"Verhältnis neu berechnet: {new['label']}")

        self._run(recipe, done)

    def _remove_selected(self) -> None:
        e = self._selected_entry()
        if e is None:
            return
        if QMessageBox.question(self, "Entfernen",
                                f"„{e.get('label')}“ aus der Liste entfernen?") \
                != QMessageBox.Yes:
            return
        rmod.remove(self.session, e["id"])
        if (self._shown or {}).get("entry_id") == e["id"]:
            self._shown = None
            self.panel.clear()
        self.refresh_list()

    def _export_csv(self) -> None:
        items = self._items()
        if not items:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Verhältnisse als CSV", settings.last_dir("export"),
            "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        try:
            n = rmod.write_csv(self.session, items, path)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"CSV-Export fehlgeschlagen: {exc}")
            return
        self.log(f"Verhältnisse als CSV: {n} Zeilen -> {path}")

    # ------------------------------------------------------------------
    # Provider fuer das Karten-Panel
    # ------------------------------------------------------------------
    def _signal(self):
        """HL-Signal passend zur gezeigten Karte (Massstab/Vakuum-Maske)."""
        if self.is_busy():
            return None
        sh = self._shown or {}
        r = sh.get("recipe") or {}
        if not r.get("roi"):
            s = self.session
            return s.signal_hl if getattr(s, "has_hl", False) else None
        from ..core import rois
        try:
            ms, _ = rois.get_map(self.session, r["roi"], r.get("model"))
        except Exception:  # noqa: BLE001
            return None
        return ms.signal_hl if ms is not None and getattr(ms, "has_hl", False) else None

    def _export_meta(self) -> dict:
        sh = self._shown or {}
        r = sh.get("recipe") or {}
        st = sh.get("stats") or {}
        return {"quelle": "Verhältniskarte",
                "datenquelle": combos.source_text(r.get("roi"), sh.get("loc")),
                "modell": r.get("model", ""),
                "verhaeltnis": rmod.ratio_label(r),
                "normierung": rmod.norm_text(r, sh.get("norm_value")),
                "summen_verhaeltnis": _f(st.get("sum_ratio"), "{:.6g}"),
                "streuung_zu_rauschen": _f(st.get("homogeneity"), "{:.3f}"),
                "nenner_schwelle": f"{float(r.get('min_den_frac') or 0):.0%} des Medians",
                "glaetten": str(r.get("smooth", 1)),
                "k_faktoren": "ja" if r.get("use_k") else "nein"}

    def _update_thick_button(self) -> None:
        st = (self._shown or {}).get("stats") or {}
        self.btn_thick.setEnabled(bool((st.get("thickness") or {}).get("scales")))

    def _open_thickness(self) -> None:
        """Dialog Verhaeltnis gegen Dicke; fuer festgehaltene Eintraege wird
        das Rezept dafuer neu gerechnet (Rohintensitaeten nicht gespeichert)."""
        sh = self._shown or {}
        recipe = sh.get("recipe") or {}
        if self._arrays is not None and self._arrays.get("t") is not None:
            self._show_thickness_dialog(self._arrays, recipe)
            return
        if not recipe or self.is_busy():
            return

        def done(res):
            arrays = res.get("_arrays")
            if arrays is None or arrays.get("t") is None:
                self._warn("Keine Dickenkarte für diese Datenquelle.")
                return
            self._show_thickness_dialog(arrays, recipe)

        self._run(dict(recipe), done)

    def _show_thickness_dialog(self, arrays: dict, recipe: dict) -> None:
        from .ratio_thickness_dialog import RatioThicknessDialog
        src = combos.source_text(recipe.get("roi"), (self._shown or {}).get("loc"))
        if self._thick_dialog is not None:
            self._thick_dialog.close()
        self._thick_dialog = RatioThicknessDialog(
            arrays, rmod.ratio_label(recipe), f"{src}, {recipe.get('model')}",
            log=self.log, parent=self)
        self._thick_dialog.show()

    def _open_exclusion(self) -> None:
        if self.open_exclusion is not None:
            self.open_exclusion()

    def _warn(self, msg: str) -> None:
        QMessageBox.warning(self, "Verhältnisse", msg)
