"""δ-Scan-Dialog: Abhaengigkeit der Zusammensetzung vom Energie-Versatz der
MLLS-Referenz (:func:`core.mlls.shift_scan`).

Hintergrund (Skript-Auswertung N0/N50): Der Versatz δ der Referenz ist mit der
N-Menge entartet. Ein freier Fit von δ ist daher nicht vertrauenswuerdig;
stattdessen zeigt der Dialog χ² und at% (bzw. ein Verhaeltnis wie N/S) ueber δ
sowie unabhaengige δ-Anker aus Kantenflanken (Kreuzkorrelation der Ableitungen,
z. B. Mo-M3-Flanke 389-396 eV unterhalb des N-K-Onsets). Mit „δ fixieren" wird
der Wert in der Referenz hinterlegt und beim naechsten „Modell erstellen"
verwendet (nicht mehr gefittet).
"""
from __future__ import annotations

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core import mlls
from ..core import quantification as qt
from .mpl_canvas import SpectrumCanvas


class MllsShiftScanDialog(QDialog):
    def __init__(self, quant_tab, parent=None) -> None:
        super().__init__(parent)
        self.tab = quant_tab
        self.setWindowTitle("δ-Scan der MLLS-Referenz")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(820, 760)
        self._result = None

        ref = self.tab._mlls_ref
        cfg = self.tab.quant_config()
        self._elements = [e for e in cfg.get("elements") or []
                          if e not in (cfg.get("exclude") or [])]

        v = QVBoxLayout(self)
        self.lbl_cfg = QLabel(
            f"Referenz: {mlls.describe(ref)}\n"
            f"Modell: Elemente {', '.join(cfg.get('elements') or [])}, Fitbereich "
            f"{qt.format_ranges(cfg.get('fit_ranges') or []) or 'ganz'} eV "
            "(aktuelle Felder des Quant-Reiters; Mittelspektrum ohne "
            "ausgeschlossene Pixel)")
        self.lbl_cfg.setWordWrap(True)
        v.addWidget(self.lbl_cfg)

        form = QFormLayout()
        row = QHBoxLayout()
        self.sp_from, self.sp_to, self.sp_step = (QDoubleSpinBox(), QDoubleSpinBox(),
                                                  QDoubleSpinBox())
        for sp, val in ((self.sp_from, -1.5), (self.sp_to, 1.5), (self.sp_step, 0.2)):
            sp.setRange(-mlls.SHIFT_LIMIT_EV if sp is not self.sp_step else 0.02,
                        mlls.SHIFT_LIMIT_EV)
            sp.setDecimals(2)
            sp.setSingleStep(0.1)
            sp.setValue(val)
            sp.setSuffix(" eV")
        for w in (QLabel("von"), self.sp_from, QLabel("bis"), self.sp_to,
                  QLabel("Schritt"), self.sp_step):
            row.addWidget(w)
        form.addRow("δ-Bereich", row)
        has_mo = "Mo" in mlls.reference_elements(ref)
        self.ed_anchor = QLineEdit("389-396, 409-418" if has_mo else "")
        self.ed_anchor.setToolTip(
            "Fenster (eV) fuer unabhaengige δ-Anker per Kreuzkorrelation der "
            "Kantenflanken-Ableitungen Probe vs. Referenz. Am verlaesslichsten "
            "unterhalb anderer Kanten (Mo-M3-Flanke 389-396 eV liegt UNTER dem "
            "N-K-Onset). Leer = keine Anker.")
        form.addRow("Anker-Fenster (eV)", self.ed_anchor)
        rat = QHBoxLayout()
        self.cb_num, self.cb_den = QComboBox(), QComboBox()
        self.cb_num.addItem("— (at% zeigen)")
        self.cb_den.addItem("—")
        for e in self._elements:
            self.cb_num.addItem(e)
            self.cb_den.addItem(e)
        if "N" in self._elements and "S" in self._elements:
            self.cb_num.setCurrentText("N")
            self.cb_den.setCurrentText("S")
        for w in (self.cb_num, QLabel("/"), self.cb_den):
            rat.addWidget(w)
        rat.addStretch(1)
        self.cb_num.currentIndexChanged.connect(self._plot)
        self.cb_den.currentIndexChanged.connect(self._plot)
        form.addRow("Anzeige: Verhaeltnis", rat)
        v.addLayout(form)

        btn_run = QPushButton("Scan starten")
        btn_run.clicked.connect(self._run)
        v.addWidget(btn_run)

        self.canvas_at = SpectrumCanvas(self)
        self.canvas_chi = SpectrumCanvas(self)
        v.addWidget(self.canvas_at, 3)
        v.addWidget(self.canvas_chi, 2)

        self.lbl_res = QLabel("-")
        self.lbl_res.setWordWrap(True)
        v.addWidget(self.lbl_res)

        fix = QHBoxLayout()
        self.sp_fix = QDoubleSpinBox()
        self.sp_fix.setRange(-mlls.SHIFT_LIMIT_EV, mlls.SHIFT_LIMIT_EV)
        self.sp_fix.setDecimals(2)
        self.sp_fix.setSingleStep(0.05)
        self.sp_fix.setSuffix(" eV")
        fs = mlls.fixed_shift(ref)
        if fs is not None:
            self.sp_fix.setValue(fs)
        btn_fix = QPushButton("δ fixieren")
        btn_fix.setToolTip("Versatz fest in der Referenz hinterlegen (wirkt ab dem "
                           "naechsten 'Modell erstellen' / ROI-Fit).")
        btn_fix.clicked.connect(lambda: self.tab._apply_fixed_shift(
            float(self.sp_fix.value())))
        btn_free = QPushButton("wieder frei fitten")
        btn_free.clicked.connect(lambda: self.tab._apply_fixed_shift(None))
        for w in (QLabel("Versatz:"), self.sp_fix, btn_fix, btn_free):
            fix.addWidget(w)
        fix.addStretch(1)
        v.addLayout(fix)

    # ------------------------------------------------------------------
    def _run(self) -> None:
        if self.tab.is_busy():
            return
        ref = self.tab._mlls_ref
        if ref is None:
            return
        cfg = self.tab.quant_config()
        a, b, st = self.sp_from.value(), self.sp_to.value(), self.sp_step.value()
        if b <= a or st <= 0:
            self.tab._warn("δ-Bereich: 'bis' muss groesser als 'von' sein.")
            return
        shifts = list(np.round(np.arange(a, b + st / 2, st), 4))
        anchors = qt.parse_ranges(self.ed_anchor.text()) if self.ed_anchor.text().strip() else []
        session = self.tab.session
        kw = {k: cfg.get(k) for k in ("gos", "fit_ranges", "use_low_loss", "exclude",
                                      "k_factors", "beam_energy", "convergence_angle",
                                      "collection_angle")}

        def fn(progress_cb=None):
            return mlls.shift_scan(session, cfg["elements"], ref, shifts,
                                   anchor_windows=anchors, progress_cb=progress_cb,
                                   **kw)

        def on_done(res):
            self._result = res
            self._plot()
            best = res.get("best_shift")
            if best is not None and np.isfinite(best):
                self.sp_fix.setValue(float(best))
            self.tab.log("δ-Scan: χ²-Minimum bei %+.2f eV" % best
                         + "".join(f"; Anker {an['window'][0]:g}-{an['window'][1]:g} eV: "
                                   f"{an['shift']:+.2f} eV (r={an['r']:.3f})"
                                   for an in res.get("anchors") or []
                                   if np.isfinite(an.get("shift", np.nan))))

        self.tab.run_async(fn, on_done, f"δ-Scan ({len(shifts)} Fits) ...",
                           with_progress=True)

    def _ratio(self):
        n, d = self.cb_num.currentText(), self.cb_den.currentText()
        if n in self._elements and d in self._elements and n != d:
            return n, d
        return None

    def _plot(self, *_args) -> None:
        res = self._result
        if not res or not res.get("rows"):
            return
        rows = res["rows"]
        x = np.array([r["shift"] for r in rows], dtype=float)
        chi = np.array([r["chisq"] for r in rows], dtype=float)
        rr = self._ratio()
        series = []
        if rr:
            n, d = rr
            y = np.array([r["at"].get(n, np.nan) / r["at"].get(d, np.nan)
                          if r["at"].get(d) else np.nan for r in rows])
            series.append((x, y, f"{n}/{d}"))
            ylabel = f"{n}/{d} (atomar)"
        else:
            for el in self._elements:
                y = np.array([r["at"].get(el, np.nan) for r in rows], dtype=float)
                series.append((x, y, el))
            ylabel = "at%"
        lo = float(np.nanmin([np.nanmin(s[1]) for s in series]))
        hi = float(np.nanmax([np.nanmax(s[1]) for s in series]))
        best = res.get("best_shift")
        marks = []
        if best is not None and np.isfinite(best):
            marks.append((best, f"χ²-Min {best:+.2f}"))
        for an in res.get("anchors") or []:
            if np.isfinite(an.get("shift", np.nan)):
                marks.append((an["shift"], f"Anker {an['window'][0]:g}-"
                                           f"{an['window'][1]:g} eV {an['shift']:+.2f}"))
        for pos, lbl in marks:
            series.append((np.array([pos, pos]), np.array([lo, hi]), lbl))
        self.canvas_at.plot_xy_multi(series, xlabel="Energie-Versatz δ der Referenz (eV)",
                                     ylabel=ylabel)
        cmin = float(np.nanmin(chi)) if np.isfinite(chi).any() else 1.0
        cs = [(x, chi / cmin, "χ²/χ²_min")]
        for pos, lbl in marks:
            cs.append((np.array([pos, pos]),
                       np.array([1.0, float(np.nanmax(chi / cmin))]), lbl))
        self.canvas_chi.plot_xy_multi(cs, xlabel="Energie-Versatz δ der Referenz (eV)",
                                      ylabel="χ² / χ²_min")
        # Text: Spanne des Ergebnisses zwischen χ²-Minimum und Ankern
        txt = []
        if rr:
            n, d = rr
            vals = {}
            for pos, lbl in marks:
                vals[lbl] = float(np.interp(pos, x, series[0][1]))
            txt.append(f"{n}/{d} bei " + "; ".join(f"{k}: {v:.3f}" for k, v in vals.items()))
            ys = series[0][1]
            if np.isfinite(ys).sum() >= 2:
                slope = np.polyfit(x[np.isfinite(ys)], ys[np.isfinite(ys)], 1)[0]
                txt.append(f"Empfindlichkeit d({n}/{d})/dδ ≈ {slope:+.3f} pro eV")
        txt.append("Empfehlung: δ an einem unabhaengigen Anker (Kantenflanke unter dem "
                   "gesuchten Onset) fixieren; liegen χ²-Minimum und Anker weit "
                   "auseinander, die Spanne als systematische Unsicherheit angeben.")
        self.lbl_res.setText("\n".join(txt))
