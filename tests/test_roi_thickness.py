"""Dickenkarte einer ROI: Zuschnitt (core/rois.thickness_maps), Haken
„Dickenkarte mitzeigen“ im Karten-Panel (eigene Skala, CSV) und der Dialog
„Dickenkarte der ROI …“ im ROI-Reiter."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base  # noqa: F401
from ._base import qapp

import hyperspy.api as hs

from eels_app.core import export as ex
from eels_app.core import rois
from eels_app.core.session import EELSSession


def _tl_signal(arr, scale=0.002, units="µm"):
    """Wie preprocessing: BaseSignal mit 2D-NAVIGATION (keine Signalachse)."""
    s = hs.signals.BaseSignal(np.asarray(arr, dtype=float)).T
    for ax in s.axes_manager.navigation_axes:
        ax.scale, ax.units = scale, units
    return s


def _session():
    sess = EELSSession("T")
    hl = hs.signals.Signal1D(np.ones((4, 5, 16)))     # ny=4, nx=5
    hl.set_signal_type("EELS")
    sess.signal_hl = hl
    sess.thickness_tlambda = _tl_signal(np.arange(20.0).reshape(4, 5) / 20 + 0.5)
    return sess


class TestCore(unittest.TestCase):
    def test_crop_and_calibration(self):
        s = _session()
        rois.add(s, "R", 1, 1, 3, 2)                  # Spalten 1-3, Zeilen 1-2
        self.assertEqual(rois.roi_loc(s, "R"), (1, 1, 4, 3))
        m = rois.thickness_maps(s, "R")
        self.assertEqual(list(m), ["t/λ"])
        full = np.arange(20.0).reshape(4, 5) / 20 + 0.5
        np.testing.assert_allclose(m["t/λ"].data, full[1:3, 1:4])
        ax_x, ax_y = m["t/λ"].axes_manager.signal_axes
        self.assertAlmostEqual(ax_x.offset, 0.002)     # Position in der Vollkarte
        self.assertAlmostEqual(ax_y.offset, 0.002)
        self.assertEqual(str(ax_x.units), "µm")
        # CSV: x/y in nm ab der ROI-Position
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = ex.write_map_xy_csv(os.path.join(d, "t.csv"), m["t/λ"], "t/λ")
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "x (nm),y (nm),t/λ")
        self.assertEqual(lines[1], "2,2,0.8")

    def test_whole_roi_and_t_nm(self):
        s = _session()
        s.thickness_t = _tl_signal(np.full((4, 5), 30.0))
        rois.add_whole(s)
        name = rois.names(s)[0]
        m = rois.thickness_maps(s, name)
        self.assertEqual(list(m), ["t/λ", "t [nm]"])
        self.assertEqual(m["t [nm]"].data.shape, (4, 5))

    def test_no_thickness(self):
        s = _session()
        s.thickness_tlambda = None
        rois.add(s, "R", 0, 0, 1, 1)
        self.assertEqual(rois.thickness_maps(s, "R"), {})


class TestPanelAndDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_extra_thickness_own_scale_and_csv(self):
        from eels_app.ui.map_display import MapDisplayPanel
        maps = {}
        for el, v in (("Mo", 40.0), ("S", 60.0)):
            sig = hs.signals.Signal2D(np.full((2, 3), v))
            maps[el] = sig
        t = np.linspace(0.5, 0.8, 6).reshape(2, 3)
        p = MapDisplayPanel(lambda m: None, extra_maps_provider=lambda: {"t/λ": t})
        p.set_maps(maps, "at%")
        self.assertNotIn("t/λ", p.canvas.current_spec()["maps"])
        p.chk_shared.setChecked(True)
        p.chk_fixed.setChecked(True)                   # feste at%-Skala 0..1
        p.chk_extra.setChecked(True)
        spec = p.canvas.current_spec()
        self.assertIn("t/λ", spec["maps"])
        self.assertEqual(spec["own_scale"], {"t/λ": "t/λ"})
        # eigene Skala: die Dicke bekommt ihre eigenen Grenzen
        ims = [ax.images[0] for ax in p.canvas.figure.axes if ax.images]
        clim = {im.axes.get_title(): im.get_clim() for im in ims}
        self.assertAlmostEqual(clim["t/λ"][0], 0.5, places=3)
        self.assertEqual(clim["Mo"], (0.0, 1.0))
        # Figuren-Editor rendert dieselbe Spec
        from matplotlib.figure import Figure
        from eels_app.ui import figure_render as fr
        fig = Figure()
        fr.render_figure(fig, spec, fr.default_style(), for_export=True)
        clim_r = {ax.get_title(): ax.images[0].get_clim()
                  for ax in fig.axes if ax.images}
        self.assertAlmostEqual(clim_r["t/λ"][0], 0.5, places=3)
        self.assertEqual(tuple(clim_r["Mo"]), (0.0, 1.0))
        # Renorm/Element-Auswahl ignoriert die Dicke
        p.elem_checks["S"].setChecked(False)
        self.assertIn("t/λ", p.canvas.current_spec()["maps"])
        # CSV: eigene Spalte ohne „(at%)“
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch("eels_app.ui.map_display.QFileDialog.getExistingDirectory",
                        return_value=d), \
                mock.patch("eels_app.ui.map_display.QMessageBox.information"):
            p._export_csv()
        with open(os.path.join(d, "map_t_λ.csv"), encoding="utf-8") as f:
            self.assertEqual(f.readline().strip(), "x (px),y (px),t/λ")
        with open(os.path.join(d, "map_Mo.csv"), encoding="utf-8") as f:
            self.assertIn("(at%", f.readline())

    def test_extra_hidden_without_provider(self):
        from eels_app.ui.map_display import MapDisplayPanel
        p = MapDisplayPanel(lambda m: None)
        self.assertTrue(p.chk_extra.isHidden())

    def test_roi_tab_button_opens_dialog(self):
        from eels_app.ui import roi_tab as rt
        from eels_app.ui.roi_thickness_dialog import RoiThicknessDialog
        s = _session()
        rois.add(s, "R", 1, 1, 3, 2)
        tab = rt.RoiTab(s, lambda fn, done, *a, **k: done(fn()), lambda m: None)
        tab._current = "R"
        tab._show_roi_thickness()
        dlg = tab._thick_dlg
        self.assertIsInstance(dlg, RoiThicknessDialog)
        spec = dlg.panel.canvas.current_spec()
        self.assertEqual(list(spec["maps"]), ["t/λ"])
        self.assertEqual(spec["maps"]["t/λ"].shape, (2, 3))
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch("eels_app.ui.map_display.QFileDialog.getExistingDirectory",
                        return_value=d), \
                mock.patch("eels_app.ui.map_display.QMessageBox.information"):
            dlg.panel._export_csv()
        with open(os.path.join(d, "map_t_λ.csv"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "x (nm),y (nm),t/λ")
        self.assertEqual(len(lines), 7)
        dlg.close()
        # ohne Dicke: Hinweis statt Dialog
        s.thickness_tlambda = None
        tab._thick_dlg = None
        with mock.patch.object(rt.QMessageBox, "information") as info:
            tab._show_roi_thickness()
        self.assertTrue(info.called)
        self.assertIsNone(tab._thick_dlg)


if __name__ == "__main__":
    unittest.main()
