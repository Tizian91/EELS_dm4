"""Benannte ROIs: Verwaltung, Ergebnisse je ROI x Modell, Persistenz, GUI."""

import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base

from eels_app.core import quantification as q
from eels_app.core import rois
from eels_app.core.session import EELSSession


def _session():
    import hyperspy.api as hs

    s = hs.signals.Signal1D(np.random.default_rng(0).poisson(
        50, size=(20, 30, 64)).astype(float))
    s.set_signal_type("EELS")
    ax = s.axes_manager[-1]
    ax.offset, ax.scale, ax.units = 100.0, 1.0, "eV"
    sess = EELSSession("roi-test")
    sess.signal_hl = s
    sess.add_model("Mo+S")
    sess.add_model("Mo+N")
    return sess


def _fake_fit_roi(at):
    """Ersatz fuer q.fit_roi: feste at%, Kurven = Mittelspektrum."""
    def fake(session, x0, y0, x1, y1, **kw):
        hl = q.roi_mean_spectrum(session.signal_hl, x0, y0, x1, y1)
        sig = {k: 0.5 for k in at}
        return dict(at), sig, hl, hl.deepcopy(), None
    return fake


class TestRoiManagement(unittest.TestCase):
    def test_add_clamp_rename_remove(self):
        s = _session()
        r = rois.add(s, "Pore", 25.6, 18.2, 40, -3)   # vertauscht + ausserhalb
        self.assertEqual(rois.rect(r), (26, 0, 29, 18))
        self.assertEqual(rois.n_pixels(r), 4 * 19)
        r2 = rois.add(s, "Pore", 0, 0, 2, 2)
        self.assertEqual(r2["name"], "Pore (2)")
        self.assertNotEqual(r["color"], r2["color"])
        rois.rename(s, "Pore (2)", "Matrix")
        with self.assertRaises(ValueError):
            rois.rename(s, "Matrix", "Pore")
        rois.remove(s, "Pore")
        self.assertEqual(rois.names(s), ["Matrix"])
        self.assertEqual(rois.suggest_name(s), "ROI 2")

    def test_results_per_model_and_csv(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        rois.add(s, "Matrix", 10, 10, 19, 15)
        cfg = {"elements": ["Mo", "S"], "gos": "dft"}
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            res, hl, mdl, bg = rois.fit_spectrum(s, "Pore", "Mo+S", cfg)
            rois.fit_spectrum(s, "Matrix", "Mo+S", cfg)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 45.0, "N": 55.0})):
            rois.fit_spectrum(s, "Pore", "Mo+N", dict(cfg, elements=["Mo", "N"]))
        self.assertEqual(res["at"]["Mo"], 33.0)
        self.assertEqual(res["n_pixels"], 16)
        pore = rois.get(s, "Pore")
        self.assertEqual(sorted(pore["results"]), ["Mo+N", "Mo+S"])
        els, rows = rois.result_rows(s)
        self.assertEqual(els, ["Mo", "S", "N"])
        self.assertEqual([(r["roi"], r["model"]) for r in rows],
                         [("Pore", "Mo+S"), ("Pore", "Mo+N"), ("Matrix", "Mo+S")])
        # erneuter Fit desselben Paares ersetzt nur dieses Ergebnis
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 30.0, "S": 70.0})):
            rois.fit_spectrum(s, "Pore", "Mo+S", cfg)
        self.assertEqual(pore["results"]["Mo+S"]["at"]["Mo"], 30.0)
        self.assertEqual(pore["results"]["Mo+N"]["at"]["Mo"], 45.0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.csv")
            self.assertEqual(rois.write_csv(s, p), 3)
            with open(p, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
            self.assertTrue(lines[0].startswith("ROI;Region;Pixel;Modell"))
            self.assertIn("Pore;x 2-5, y 2-5;16;Mo+S", lines[1])
            self.assertIn("30,000", lines[1])

    def test_save_load_roundtrip_and_legacy(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            rois.fit_spectrum(s, "Pore", "Mo+S", {"elements": ["Mo", "S"],
                                                  "gos": "dft"})
        with tempfile.TemporaryDirectory() as d:
            s.save(d)
            back = EELSSession.load(d)
        self.assertEqual(rois.names(back), ["Pore"])
        self.assertEqual(rois.get(back, "Pore")["results"]["Mo+S"]["at"]["S"], 67.0)
        # Alte Session: einzelne ROI-Karte -> "ROI 1"
        old = _session()
        old.roi_session = EELSSession("ROI")
        old.roi_location = (3, 4, 8, 10)            # b/d exklusiv
        r = rois.migrate_legacy(old)
        self.assertEqual(rois.rect(r), (3, 4, 7, 9))
        self.assertIsNone(rois.migrate_legacy(old))  # nur einmal


class TestRoiTab(unittest.TestCase):
    def test_workflow(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui import roi_tab as rt

        s = _session()
        logs = []

        def run_async(fn, done, _msg, *a, **kw):
            done(fn(*a))

        tab = rt.RoiTab(s, run_async, logs.append)
        cfgs = {"Mo+S": {"elements": ["Mo", "S"], "gos": "dft"},
                "Mo+N": {"elements": ["Mo", "N"], "gos": "dft"}}
        tab.get_quant_config = lambda name=None: cfgs.get(name, {})
        tab.refresh_after_load()
        self.assertFalse(tab.btn_fit_spec.isEnabled())

        # 1. Rechteck ziehen -> als ROI speichern
        tab._on_rect(2, 2, 5, 5)
        self.assertTrue(tab.btn_add.isEnabled())
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Pore", True)):
            tab._add_roi()
        self.assertEqual(rois.names(s), ["Pore"])
        self.assertEqual(tab.roi_list.count(), 1)
        self.assertEqual(len(tab.canvas_nav._boxes), 1)
        self.assertTrue(tab.canvas_nav._boxes[0]["selected"])

        # 2.+3. Modell waehlen -> Mittelspektrum fitten (alle Modelle)
        tab.chk_all_models.setChecked(True)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            tab._fit_spectrum()
        self.assertEqual(tab.table.rowCount(), 2)   # Pore x {Mo+S, Mo+N}

        # Ungespeicherte Auswahl wird beim Fitten automatisch zur ROI
        tab.chk_all_models.setChecked(False)
        tab.cfg_model_combo.setCurrentText("Mo+S")
        tab._on_rect(10, 10, 19, 15)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 35.0, "S": 65.0})):
            tab._fit_spectrum()
        self.assertEqual(rois.names(s), ["Pore", "ROI 2"])
        self.assertEqual(tab.table.rowCount(), 3)
        self.assertEqual(len(tab.canvas_nav._boxes), 2)

        # Tabellenzeile waehlen -> ROI + Modell werden ausgewaehlt
        tab.table.selectRow(0)
        self.assertEqual(tab._current, "Pore")

        # Umbenennen / Loeschen
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Matrix", True)):
            tab._current = "ROI 2"
            tab._rename_roi()
        self.assertIn("Matrix", rois.names(s))
        with mock.patch.object(rt.QMessageBox, "question",
                               return_value=rt.QMessageBox.Yes):
            tab._delete_roi()
        self.assertEqual(rois.names(s), ["Pore"])
        self.assertEqual(tab.table.rowCount(), 2)


if __name__ == "__main__":
    unittest.main()
