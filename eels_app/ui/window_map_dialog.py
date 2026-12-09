"""Dialog „Fensterkarte": Zwei-Fenster-Methode ohne Modell-Fit.

Links das Mittelspektrum mit Vorkanten-/Integrations-Fenster und dem
extrapolierten Power-Law, rechts die Karten (Netto-Flaeche, S/N,
Untergrund-Flaeche) im gemeinsamen Karten-Panel (Farbskala, Maske, Export).
Liegen weitere Kanten in den Fenstern, warnt der Dialog deutlich: die Karte
enthaelt dann deren Signal (z. B. Mo-M2,3 unter N-K).
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import window_map as wm
from .map_display import MapDisplayPanel
from .mpl_canvas import SpectrumCanvas


def _spin(value: float) -> QDoubleSpinBox:
    sp = QDoubleSpinBox()
    sp.setRange(0.0, 100000.0)
    sp.setDecimals(1)
    sp.setSingleStep(1.0)
    sp.setSuffix(" eV")
    sp.setValue(value)
    return sp


class WindowMapDialog(QDialog):
    def __init__(self, session, elements: list, log: Callable[[str], None],
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self.session = session
        self.log = log
        self._res: Optional[dict] = None
        self.setWindowTitle("Fensterkarte (Zwei-Fenster-Methode, ohne Modell)")
        self.resize(1400, 760)

        root = QVBoxLayout(self)
        info = QLabel(
            "Je Pixel: Power-Law im <b>Vorkanten-Fenster</b> fitten, unter das "
            "<b>Integrations-Fenster</b> extrapolieren und abziehen → Netto-"
            "Fläche. Schnell und modellfrei, aber nur für <b>frei stehende</b> "
            "Kanten sauber – Kanten anderer Elemente in den Fenstern landen mit "
            "in der Karte (Warnung unten). Für überlappende Kanten die "
            "Modell-Karten (Quantifizierung) verwenden.")
        info.setWordWrap(True)
        root.addWidget(info)

        row = QHBoxLayout()
        row.addWidget(QLabel("Element:"))
        self.el_combo = QComboBox()
        self.el_combo.setEditable(True)
        self.el_combo.addItems(list(dict.fromkeys(elements or [])))
        self.el_combo.setToolTip("Element der gesuchten Kante (für den "
                                 "Fenster-Vorschlag und die Überlappungs-"
                                 "prüfung; frei eintragbar).")
        row.addWidget(self.el_combo)
        btn_sug = QPushButton("Fenster vorschlagen")
        btn_sug.setToolTip("Vorkante: Onset −40 … −5 eV, Integration: Onset … "
                           "+30 eV (erste Hauptkante im Spektrum).")
        btn_sug.clicked.connect(self._suggest)
        row.addWidget(btn_sug)
        row.addSpacing(12)
        row.addWidget(QLabel("Vorkante:"))
        self.pre0, self.pre1 = _spin(360.0), _spin(388.0)
        row.addWidget(self.pre0)
        row.addWidget(QLabel("–"))
        row.addWidget(self.pre1)
        row.addSpacing(12)
        row.addWidget(QLabel("Integration:"))
        self.int0, self.int1 = _spin(390.0), _spin(430.0)
        row.addWidget(self.int0)
        row.addWidget(QLabel("–"))
        row.addWidget(self.int1)
        row.addSpacing(12)
        row.addWidget(QLabel("Daten:"))
        self.src_combo = QComboBox()
        self.src_combo.addItem("Roh", "raw")
        if session.has_hl_pca():
            self.src_combo.addItem("PCA", "pca")
        row.addWidget(self.src_combo)
        self.btn_run = QPushButton("Berechnen")
        self.btn_run.clicked.connect(self.compute)
        row.addWidget(self.btn_run)
        row.addStretch(1)
        root.addLayout(row)

        self.lbl_warn = QLabel("")
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setTextFormat(Qt.RichText)
        root.addWidget(self.lbl_warn)
        self.lbl_res = QLabel("")
        self.lbl_res.setWordWrap(True)
        root.addWidget(self.lbl_res)

        split = QSplitter(Qt.Horizontal)
        self.canvas = SpectrumCanvas()
        split.addWidget(self.canvas)
        self.panel = MapDisplayPanel(
            log, signal_provider=lambda: session.signal_hl,
            export_meta_provider=self._export_meta,
            exclusion_provider=self._exclusion)
        split.addWidget(self.panel)
        split.setSizes([560, 840])
        root.addWidget(split, 1)

        for sp in (self.pre0, self.pre1, self.int0, self.int1):
            sp.valueChanged.connect(self._update_warning)
        self.el_combo.currentTextChanged.connect(self._update_warning)
        if self.el_combo.count():
            self.el_combo.setCurrentIndex(
                max(0, self.el_combo.findText("N")))
            self._suggest()
        self._update_warning()

    # ------------------------------------------------------------------
    def windows(self):
        return ((self.pre0.value(), self.pre1.value()),
                (self.int0.value(), self.int1.value()))

    def _elements(self) -> list:
        els = [self.el_combo.itemText(i) for i in range(self.el_combo.count())]
        cur = self.el_combo.currentText().strip()
        if cur and cur not in els:
            els.append(cur)
        return els

    def _suggest(self) -> None:
        from ..core.edges import edge_positions
        el = self.el_combo.currentText().strip()
        sig = self.session.signal_hl
        if not el or sig is None:
            return
        ax = sig.axes_manager.signal_axes[0]
        rng = (float(ax.axis[0]) + 10.0, float(ax.axis[-1]) - 10.0)
        edges = edge_positions([el], only_major=True, e_range=rng)
        if not edges:
            self.lbl_res.setText(f"Keine Hauptkante von {el} im Spektrum.")
            return
        pre, integ = wm.suggest_windows(edges[0][0])
        for sp, v in zip((self.pre0, self.pre1, self.int0, self.int1),
                         (*pre, *integ)):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)
        self._update_warning()

    def _update_warning(self, *_) -> None:
        pre, integ = self.windows()
        target = self.el_combo.currentText().strip() or None
        try:
            hits = wm.overlapping_edges(self._elements(), target, pre, integ)
        except Exception:  # noqa: BLE001 - Kanten-DB fehlt
            hits = []
        if not hits:
            self.lbl_warn.setText("")
            return
        pre_h = [h for h in hits if h["window"] == "pre"]
        int_h = [h for h in hits if h["window"] == "int"]
        parts = []
        if int_h:
            parts.append("im <b>Integrations-Fenster</b>: " + ", ".join(
                f"{h['label']} ({h['energy']:.0f} eV)" for h in int_h)
                + " – deren Signal steckt in der Karte")
        if pre_h:
            parts.append("im <b>Vorkanten-Fenster</b>: " + ", ".join(
                f"{h['label']} ({h['energy']:.0f} eV)" for h in pre_h)
                + " – der Untergrund-Fit ist verfälscht")
        self.lbl_warn.setText(
            "<span style='color:#9a6700'>⚠ Weitere Kanten " + "; ".join(parts)
            + ". Die Karte zeigt dann nicht nur "
            + (target or "das Element") + ".</span>")

    def _exclusion(self, shape):
        from ..core import exclusion as exc
        return exc.keep_mask(self.session, shape)

    def _export_meta(self) -> dict:
        pre, integ = self.windows()
        return {"quelle": "Fensterkarte", "vorkante_eV": f"{pre[0]}-{pre[1]}",
                "integration_eV": f"{integ[0]}-{integ[1]}",
                "daten": self.src_combo.currentData()}

    # ------------------------------------------------------------------
    def compute(self) -> None:
        pre, integ = self.windows()
        src = self.src_combo.currentData()
        try:
            out = wm.compute_maps(self.session, pre, integ, source=src)
        except ValueError as exc:
            self.lbl_res.setText(f"<span style='color:#b00020'>{exc}</span>")
            return
        self._res = out
        self.panel.set_maps(out["maps"], "Fensterkarte")
        self._plot_mean(out, pre, integ)
        mean = out["mean"]
        inv = out["result"]["invalid"]
        txt = (f"Mittelspektrum: Netto-Fläche {float(mean['net']):.4g}, "
               f"S/N ≈ {float(mean['snr']):.0f}, Exponent r = "
               f"{float(mean['exponent']):.2f}.")
        if inv:
            txt += (f" {inv} Pixel ohne gültigen Untergrund-Fit (Werte ≤ 0 im "
                    "Vorkanten-Fenster) – in der Karte leer.")
        self.lbl_res.setText(txt)
        target = self.el_combo.currentText().strip()
        warn = [h["label"] for h in wm.overlapping_edges(
            self._elements(), target or None, pre, integ)]
        self.session.record(
            "window_map", f"Two-window map ({target or '?'})",
            element=target, pre_window_eV=list(pre),
            integration_window_eV=list(integ), source=src,
            invalid_pixels=inv, overlapping_edges=warn or None)
        self.log(f"Fensterkarte {target}: Vorkante {pre[0]:g}–{pre[1]:g} eV, "
                 f"Integration {integ[0]:g}–{integ[1]:g} eV ({src}).")

    def _plot_mean(self, out: dict, pre, integ) -> None:
        e = out["energy"]
        mean = out["mean"]
        lo = min(pre) - 20.0
        hi = max(integ) + 20.0
        m = (e >= lo) & (e <= hi)
        be, bi = wm.background_curve(e, float(mean["ln_a"]),
                                     float(mean["exponent"]),
                                     min(pre), max(integ))
        self.canvas.plot_xy_multi(
            [(e[m], out["mean_data"][m], "Mittelspektrum"),
             (be, bi, "Power-Law (Vorkante, extrapoliert)")],
            xlabel="Energy loss (eV)", ylabel="Intensität (a.u.)",
            markers=False)
        ax = self.canvas.ax
        ax.axvspan(min(pre), max(pre), color="tab:orange", alpha=0.15,
                   label="Vorkanten-Fenster")
        ax.axvspan(min(integ), max(integ), color="tab:green", alpha=0.15,
                   label="Integrations-Fenster")
        ax.lines[1].set_linestyle("--")
        target = self.el_combo.currentText().strip()
        try:
            from ..core.edges import edge_positions
            for en, lbl in edge_positions(self._elements(), only_major=False,
                                          e_range=(lo, hi)):
                col = "tab:green" if lbl.startswith(f"{target}-") else "0.4"
                ax.axvline(en, color=col, lw=0.7, ls=":")
                ax.text(en, 0.98, lbl, rotation=90, va="top", ha="right",
                        fontsize=7, color=col, transform=ax.get_xaxis_transform())
        except Exception:  # noqa: BLE001
            pass
        ax.legend(fontsize=7)
        ax.set_xlim(lo, hi)
        self.canvas.autoscale_y_visible()
        self.canvas.canvas.draw_idle()
