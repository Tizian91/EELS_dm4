"""Dialog: ELNES-Rezept zusammenstellen (je Element Methode und Fenster)."""

from __future__ import annotations

from typing import Dict, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..core import elnes_recipe as erm

_HEAD = ["Element", "Methode", "Vorkante von", "bis", "Norm von", "bis"]


def _spin(val: float, lo: float, hi: float) -> QDoubleSpinBox:
    sb = QDoubleSpinBox()
    sb.setRange(lo, hi)
    sb.setDecimals(1)
    sb.setSingleStep(1.0)
    sb.setSuffix(" eV")
    sb.setValue(float(val))
    return sb


class ElnesRecipeDialog(QDialog):
    """``rows``: ``[{"element", "method", "preedge", "norm"}]`` (vorbelegt).
    ``model``: ``{"name", "fingerprint"}`` des aktuellen Modells oder None."""

    def __init__(self, rows: List[Dict], name: str = "",
                 note: str = "", model: Optional[Dict] = None,
                 bind_model: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ELNES-Rezept speichern")
        self._model = model
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.ed_name = QLineEdit(name)
        form.addRow("Name:", self.ed_name)
        self.ed_note = QLineEdit(note)
        form.addRow("Notiz:", self.ed_note)
        v.addLayout(form)
        v.addWidget(QLabel(
            "Je Element: Methode, Untergrund-Fenster (nur Vorkante) und "
            "Normierfenster, jeweils relativ zum Onset."))
        self.table = QTableWidget(len(rows), len(_HEAD))
        self.table.setHorizontalHeaderLabels(_HEAD)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self._rows = []
        for i, r in enumerate(rows):
            it = QTableWidgetItem(r["element"])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if r.get("include", True)
                             else Qt.Unchecked)
            it.setToolTip("Haken = Element gehört zum Rezept.")
            self.table.setItem(i, 0, it)
            cb = QComboBox()
            cb.addItem("Modell (voll − Element)", "model")
            cb.addItem("Vorkanten-Power-Law", "preedge")
            cb.setCurrentIndex(1 if r.get("method") == "preedge" else 0)
            self.table.setCellWidget(i, 1, cb)
            pre = r.get("preedge") or erm.DEFAULT_PREEDGE
            p_lo, p_hi = _spin(pre[0], -200, 0), _spin(pre[1], -200, 0)
            nrm = r.get("norm") or [30.0, 50.0]
            n_lo, n_hi = _spin(nrm[0], -50, 300), _spin(nrm[1], -50, 300)
            for j, w in enumerate((p_lo, p_hi, n_lo, n_hi), start=2):
                self.table.setCellWidget(i, j, w)

            def sync(_=None, cb=cb, a=p_lo, b=p_hi):
                on = cb.currentData() == "preedge"
                a.setEnabled(on)
                b.setEnabled(on)
            cb.currentIndexChanged.connect(sync)
            sync()
            self._rows.append((r["element"], it, cb, p_lo, p_hi, n_lo, n_hi))
        v.addWidget(self.table)
        self.chk_model = QCheckBox(
            f"An Modell-Einstellungen binden („{model['name']}“, Fingerabdruck "
            f"{model['fingerprint']})" if model else
            "An Modell-Einstellungen binden (kein Modell gewählt)")
        self.chk_model.setToolTip(
            "Bei Methode Modell legen die Fit-Bereiche des Modells den "
            "Untergrund fest. Gebunden warnt das Rezept, wenn ein Modell mit "
            "anderen Einstellungen verwendet wird (Fingerabdruck wie bei den "
            "Modell-Vorlagen).")
        self.chk_model.setChecked(bool(model) and bind_model)
        self.chk_model.setEnabled(bool(model))
        v.addWidget(self.chk_model)
        self.lbl_err = QLabel("")
        self.lbl_err.setStyleSheet("color:#b00020")
        v.addWidget(self.lbl_err)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.resize(640, 160 + 34 * max(len(rows), 2))
        self.recipe: Optional[Dict] = None

    def elements(self) -> Dict[str, Dict]:
        out = {}
        for el, it, cb, p_lo, p_hi, n_lo, n_hi in self._rows:
            if it.checkState() != Qt.Checked:
                continue
            spec = {"method": cb.currentData(),
                    "norm": [n_lo.value(), n_hi.value()]}
            if spec["method"] == "preedge":
                spec["preedge"] = [p_lo.value(), p_hi.value()]
            if self._model and self.chk_model.isChecked():
                spec["model"] = dict(self._model)
            out[el] = spec
        return out

    def _accept(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.lbl_err.setText("Bitte einen Namen angeben.")
            return
        els = self.elements()
        for el, s in els.items():
            if s["method"] == "preedge" and s["preedge"][0] >= s["preedge"][1]:
                self.lbl_err.setText(f"{el}: Vorkanten-Fenster – Anfang muss "
                                     "vor dem Ende liegen.")
                return
            if s["norm"][0] >= s["norm"][1]:
                self.lbl_err.setText(f"{el}: Normierfenster – Anfang muss vor "
                                     "dem Ende liegen.")
                return
        try:
            self.recipe = erm.make(name, els, self.ed_note.text().strip())
        except ValueError as exc:
            self.lbl_err.setText(str(exc))
            return
        self.accept()
