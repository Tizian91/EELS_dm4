"""Reiter fuer die Plasmon-Analyse (Lorentz-Fit am dekonvolvierten Low-Loss)."""

from __future__ import annotations

from typing import Callable

from PyQt5.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import plasmon as pl
from ..core.session import EELSSession
from . import settings
from .layout_helpers import make_split_layout
from .mpl_canvas import MultiMapCanvas, SpectrumCanvas

_CMAPS = ["viridis", "plasma", "inferno", "magma", "cividis",
          "gray", "hot", "afmhot", "turbo", "jet", "coolwarm"]


class PlasmonTab(QWidget):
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

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_plots(), init_left=340))

    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)

        g1 = QGroupBox("1. Eingangssignal")
        f1 = QVBoxLayout(g1)
        info = QLabel("Nutzt das dekonvolvierte Low-Loss (Vorverarbeitung → "
                      "Fourier-Log-Dekonvolution).")
        info.setWordWrap(True)
        f1.addWidget(info)
        btn_show = QPushButton("Dekonvolviertes Spektrum anzeigen")
        btn_show.clicked.connect(self._show_spectrum)
        f1.addWidget(btn_show)
        layout.addWidget(g1)

        g2 = QGroupBox("2. Plasmon-Fit (Lorentzian)")
        f2 = QFormLayout(g2)
        self.fit_start = self._spin(15.0, 0, 200, 1)
        self.fit_stop = self._spin(35.0, 0, 500, 1)
        self.start_pos = self._spin(23.5, 0, 200, 2)
        self.fit_start.valueChanged.connect(self._sync_span_from_fields)
        self.fit_stop.valueChanged.connect(self._sync_span_from_fields)
        f2.addRow("Fit-Start (eV)", self.fit_start)
        f2.addRow("Fit-Stop (eV)", self.fit_stop)
        f2.addRow("Startposition (eV)", self.start_pos)
        self.rb_map = QRadioButton("Ganze Karte")
        self.rb_pixel = QRadioButton("Nur aktuelles Pixel")
        self.rb_map.setChecked(True)
        f2.addRow(self.rb_map)
        f2.addRow(self.rb_pixel)
        btn_fit = QPushButton("Plasmon fitten")
        btn_fit.clicked.connect(self._fit)
        f2.addRow(btn_fit)
        self.lbl_res = QLabel("-")
        self.lbl_res.setWordWrap(True)
        f2.addRow(self.lbl_res)
        layout.addWidget(g2)

        g3 = QGroupBox("3. Elektronendichte")
        f3 = QFormLayout(g3)
        self.ed_const = self._spin(0.2885, 0, 1000, 4)
        self.ed_const.setToolTip("Elektronendichte = E_p^2 * Konstante. "
                                 "Konstante je nach Einheiten/Material anpassen.")
        f3.addRow("Konstante", self.ed_const)
        btn_ed = QPushButton("Elektronendichte neu berechnen")
        btn_ed.clicked.connect(self._recompute_density)
        f3.addRow(btn_ed)
        layout.addWidget(g3)

        g4 = QGroupBox("4. Darstellung")
        f4 = QVBoxLayout(g4)
        row = QHBoxLayout()
        row.addWidget(QLabel("Farbskala:"))
        self.cmap = QComboBox()
        self.cmap.addItems(_CMAPS)
        self.cmap.currentTextChanged.connect(self._plot_maps)
        row.addWidget(self.cmap)
        row.addStretch(1)
        f4.addLayout(row)
        layout.addWidget(g4)

        layout.addStretch(1)
        return panel

    def _build_plots(self) -> QWidget:
        self.tabs = QTabWidget()
        self.canvas_spec = SpectrumCanvas()
        self.canvas_spec.enable_span(self._on_span)
        self.canvas_maps = MultiMapCanvas()

        self.tabs.addTab(self._with_export(self.canvas_spec), "Spektrum / Fit")
        self.tabs.addTab(self._with_export(self.canvas_maps), "Karten")
        return self.tabs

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
    def _show_spectrum(self) -> None:
        if self.session.deconvolved is None:
            self._warn("Kein dekonvolviertes Signal. Bitte im Vorverarbeitungs-"
                       "Tab die Fourier-Log-Dekonvolution ausfuehren.")
            return
        self.canvas_spec.plot_signal(pl.deconvolved_summed(self.session))
        self.canvas_spec.set_span(self.fit_start.value(), self.fit_stop.value())
        self.tabs.setCurrentWidget(self.tabs.widget(0))

    def _fit(self) -> None:
        if self.session.deconvolved is None:
            self._warn("Kein dekonvolviertes Signal - bitte zuerst die "
                       "Dekonvolution im Vorverarbeitungs-Tab ausfuehren.")
            return
        lo, hi = self.fit_start.value(), self.fit_stop.value()
        start = self.start_pos.value()
        const = self.ed_const.value()
        whole = self.rb_map.isChecked()

        def fn(progress_cb=None):
            pl.fit_plasmon(self.session, fit_range=[lo, hi], start_pos=start,
                           ed_constant=const, whole_map=whole,
                           progress_cb=progress_cb)
            return None

        def on_done(_):
            self._update_result_label()
            self._plot_maps()
            self.tabs.setCurrentWidget(self.tabs.widget(1))
            self.log("Plasmon-Fit abgeschlossen.")

        if whole:
            self.run_async(fn, on_done, "Fitte Plasmon ueber die Karte ...",
                           with_progress=True)
        else:
            self.run_async(fn, on_done, "Fitte Plasmon (aktuelles Pixel) ...")

    def _recompute_density(self) -> None:
        if self.session.plasmon_energy is None:
            self._warn("Bitte zuerst den Plasmon fitten.")
            return
        pl.recompute_electron_density(self.session, self.ed_const.value())
        self._update_result_label()
        self._plot_maps()
        self.log(f"Elektronendichte neu berechnet (Konstante {self.ed_const.value()}).")

    def _plot_maps(self) -> None:
        maps = pl.plasmon_maps(self.session)
        if maps:
            self.canvas_maps.plot_maps(maps, ncols=1, cmap=self.cmap.currentText())

    def _export(self, canvas) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Bild exportieren", settings.last_dir("export"),
            "PNG (*.png);;PDF (*.pdf);;SVG (*.svg);;TIFF (*.tif)")
        if not path:
            return
        settings.remember_path(path, "export")
        canvas.save_figure(path)
        self.log(f"Bild exportiert: {path}")

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------
    def _update_result_label(self) -> None:
        res = self.session.results
        parts = []
        if "avg_plasmon_energy" in res:
            parts.append(f"E_p (Mittel): {res['avg_plasmon_energy']:.3f} eV")
        if "electron_density_mean" in res:
            parts.append(f"n_e (Mittel): {res['electron_density_mean']:.4g}")
        self.lbl_res.setText("   |   ".join(parts) if parts else "-")

    def _on_span(self, vmin: float, vmax: float) -> None:
        self.fit_start.blockSignals(True)
        self.fit_stop.blockSignals(True)
        self.fit_start.setValue(vmin)
        self.fit_stop.setValue(vmax)
        self.fit_start.blockSignals(False)
        self.fit_stop.blockSignals(False)

    def _sync_span_from_fields(self) -> None:
        if self.session.deconvolved is not None:
            self.canvas_spec.set_span(self.fit_start.value(), self.fit_stop.value())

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
        self.canvas_spec.clear()
        self.canvas_maps.clear()
        self.lbl_res.setText("-")

    def refresh_after_load(self) -> None:
        p = self.session.plasmon_params or {}
        if p.get("fit_range"):
            self.fit_start.setValue(p["fit_range"][0])
            self.fit_stop.setValue(p["fit_range"][1])
        if p.get("start_pos"):
            self.start_pos.setValue(p["start_pos"])
        if p.get("ed_constant"):
            self.ed_const.setValue(p["ed_constant"])
        self._update_result_label()
        self._plot_maps()
