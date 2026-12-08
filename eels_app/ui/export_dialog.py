"""Dialog fuer Publikations-Export-Einstellungen der Karten."""

from __future__ import annotations

from typing import Dict, Optional

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QSpinBox,
    QWidget,
)

DEFAULTS: Dict[str, object] = {
    "width_cm": 8.0,
    "height_cm": 6.5,
    "dpi": 300,
    "format": "png",
    "title_pt": 11.0,
    "label_pt": 10.0,
    "tick_pt": 9.0,
}


class ExportSettingsDialog(QDialog):
    """Abbildungsgroesse (cm), DPI, Format und Schriftgroessen (pt)."""

    def __init__(self, current: Dict[str, object], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Export-Einstellungen (Einzelkarten)")
        form = QFormLayout(self)

        self.width = self._dspin(current["width_cm"], 1, 50, " cm")
        self.height = self._dspin(current["height_cm"], 1, 50, " cm")
        self.dpi = QSpinBox()
        self.dpi.setRange(72, 1200)
        self.dpi.setValue(int(current["dpi"]))
        self.fmt = QComboBox()
        self.fmt.addItems(["png", "pdf", "svg", "tif"])
        self.fmt.setCurrentText(str(current["format"]))
        self.title_pt = self._dspin(current["title_pt"], 4, 40, " pt")
        self.label_pt = self._dspin(current["label_pt"], 4, 40, " pt")
        self.tick_pt = self._dspin(current["tick_pt"], 4, 40, " pt")

        form.addRow("Breite", self.width)
        form.addRow("Hoehe", self.height)
        form.addRow("DPI", self.dpi)
        form.addRow("Format", self.fmt)
        form.addRow("Titel-Schrift", self.title_pt)
        form.addRow("Achsen-/Colorbar-Beschriftung", self.label_pt)
        form.addRow("Zahlen (Ticks)", self.tick_pt)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @staticmethod
    def _dspin(value, lo, hi, suffix="") -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setValue(float(value))
        if suffix:
            s.setSuffix(suffix)
        return s

    def values(self) -> Dict[str, object]:
        return {
            "width_cm": self.width.value(),
            "height_cm": self.height.value(),
            "dpi": self.dpi.value(),
            "format": self.fmt.currentText(),
            "title_pt": self.title_pt.value(),
            "label_pt": self.label_pt.value(),
            "tick_pt": self.tick_pt.value(),
        }
