"""Kombinieren: Datenquelle ganze Karte / ROI-Pixelkarten und festgehaltene
Kombinationen (Rezept, Herkunft, Status, Persistenz)."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base
from ._base import qapp

import hyperspy.api as hs

from eels_app.core import combos
from eels_app.core import quantification as q
from eels_app.core import rois
from eels_app.core.session import EELSSession


class _FakeModel:
    """Stellvertreter eines gefitteten Modells: feste Intensitaetskarten."""

    def __init__(self, **maps):
        self.im = {el: np.asarray(v, dtype=float) for el, v in maps.items()}


def _fake_intensities(model):
    out = {}
    for el, a in model.im.items():
        s = hs.signals.Signal2D(a.copy())
        s.metadata.General.title = f"{el} Intensitaet"
        out[el] = s
    return out


def _session():
    s = hs.signals.Signal1D(np.ones((4, 5, 16)))      # ny=4, nx=5
    s.set_signal_type("EELS")
    sess = EELSSession("comb")
    sess.signal_hl = s
    full = np.ones((4, 5))
    sess.add_model("A").model = _FakeModel(Mo=2 * full, S=4 * full)
    sess.add_model("B").model = _FakeModel(Mo=2 * full, N=1 * full)
    return sess


def _map_session(**maps):
    ms = EELSSession("roi")
    ms.add_model("roi").model = _FakeModel(**maps)
    return ms


def _with_roi(sess, loc_b=(1, 0, 4, 2)):
    rois.add(sess, "R", 1, 0, 3, 1)
    sub = np.ones((2, 3))
    rois.store_map(sess, "R", "A", _map_session(Mo=3 * sub, S=6 * sub),
                   (1, 0, 4, 2), record=False)
    rois.store_map(sess, "R", "B", _map_session(Mo=3 * sub, N=3 * sub),
                   loc_b, record=False)
    return sess


RECIPE = {"element_sources": {"Mo": "A", "S": "A", "N": "B"},
          "operation": None, "model_a": None, "model_b": None,
          "as_atomic_percent": True, "renorm": True,
          "anchor_element": None, "anchor_ref_model": None,
          "k_model": None, "k_factors": None}


class _Patched(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(q, "_intensity_maps_from_model", _fake_intensities)
        p.start()
        self.addCleanup(p.stop)


class TestSource(_Patched):
    def test_whole_map(self):
        s = _session()
        res = combos.compute(s, dict(RECIPE, roi=None))
        self.assertIsNone(res["loc"])
        self.assertEqual(res["maps"]["Mo"].data.shape, (4, 5))
        self.assertAlmostEqual(float(res["maps"]["Mo"].data.mean()), 100 * 2 / 7)
        self.assertEqual(set(res["stamps"]), {"A", "B"})

    def test_roi_uses_pixel_maps_only(self):
        s = _with_roi(_session())
        self.assertEqual(combos.available_models(s, "R"), ["A", "B"])
        self.assertEqual(combos.rois_with_maps(s), ["R"])
        res = combos.compute(s, dict(RECIPE, roi="R"))
        self.assertEqual(tuple(res["loc"]), (1, 0, 4, 2))
        self.assertEqual(res["maps"]["Mo"].data.shape, (2, 3))
        # Werte aus den Pixelkarten (3/6/3), nicht aus der ganzen Karte
        self.assertAlmostEqual(float(res["maps"]["Mo"].data.mean()), 25.0)
        self.assertAlmostEqual(float(res["maps"]["S"].data.mean()), 50.0)

    def test_roi_without_map_of_model(self):
        s = _session()
        rois.add(s, "R", 1, 0, 3, 1)
        sub = np.ones((2, 3))
        rois.store_map(s, "R", "A", _map_session(Mo=sub, S=sub), (1, 0, 4, 2),
                       record=False)
        self.assertEqual(combos.available_models(s, "R"), ["A"])
        with self.assertRaises(ValueError):
            combos.compute(s, dict(RECIPE, roi="R"))

    def test_different_locations_refused(self):
        s = _with_roi(_session(), loc_b=(0, 0, 3, 2))
        with self.assertRaises(ValueError) as cm:
            combos.compute(s, dict(RECIPE, roi="R"))
        self.assertIn("verschiedenen Stellen", str(cm.exception))

    def test_anchor_factor_in_details(self):
        s = _session()
        s.get_model_instance("B").model = _FakeModel(Mo=np.full((4, 5), 4.0),
                                                     N=np.ones((4, 5)))
        r = dict(RECIPE, roi=None, anchor_element="Mo", anchor_ref_model="A",
                 element_sources={"Mo": "A", "S": "A", "N": "B"})
        res = combos.compute(s, r)
        self.assertAlmostEqual(res["details"]["anchor_factors"]["B"], 0.5)


class TestHeld(_Patched):
    def test_hold_status_and_replace(self):
        s = _with_roi(_session())
        r = dict(RECIPE, roi="R")
        e = combos.hold(s, r, combos.compute(s, r))
        self.assertEqual(e["id"], "c1")
        self.assertIn("ROI R", e["label"])
        self.assertAlmostEqual(e["stats"]["Mo"]["mean"], 25.0)
        self.assertEqual(e["stats"]["Mo"]["n"], 6)
        self.assertEqual(combos.status(s, e)[0], "ok")
        self.assertTrue(any(p["step"] == "combine_hold" for p in s.processing))
        # eigener Name bleibt beim erneuten Festhalten desselben Rezepts
        e["label"] = "Mein Ergebnis"
        e2 = combos.hold(s, r, combos.compute(s, r))
        self.assertEqual(len(combos.entries(s)), 1)
        self.assertEqual(e2["label"], "Mein Ergebnis")
        # anderes Rezept -> neuer Eintrag
        combos.hold(s, dict(r, roi=None), combos.compute(s, dict(r, roi=None)))
        self.assertEqual(len(combos.entries(s)), 2)

    def test_stale_after_refit_and_missing(self):
        s = _with_roi(_session())
        r = dict(RECIPE, roi="R")
        e = combos.hold(s, r, combos.compute(s, r))
        ms, _ = rois.get_map(s, "R", "B")
        ms.model.im["N"] = ms.model.im["N"] * 2        # "neu gefittet"
        code, why = combos.status(s, e)
        self.assertEqual(code, "stale")
        self.assertIn("B", why[0])
        rois.remove_map(s, "R", "B")
        self.assertEqual(combos.status(s, e)[0], "missing")
        rois.remove(s, "R")
        self.assertEqual(combos.status(s, e)[0], "missing")
        # gespeicherte Karten bleiben lesbar
        self.assertIn("Mo", combos.maps_of(e))

    def test_renames_follow(self):
        s = _with_roi(_session())
        r = dict(RECIPE, roi="R")
        e = combos.hold(s, r, combos.compute(s, r))
        rois.rename(s, "R", "Pore")
        s.rename_model("B", "MoN")
        self.assertEqual(e["recipe"]["roi"], "Pore")
        self.assertEqual(e["recipe"]["element_sources"]["N"], "MoN")
        self.assertIn("MoN", e["stamps"])
        self.assertIn("ROI Pore", e["label"])
        self.assertIn("MoN", rois.get(s, "Pore")["maps"])
        self.assertEqual(combos.status(s, e)[0], "ok")

    def test_save_load_and_csv(self):
        s = _with_roi(_session())
        r = dict(RECIPE, roi="R", k_model="A", k_factors={"S": 1.1})
        combos.hold(s, r, combos.compute(s, r))
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        combos.save(s, d)
        s2 = EELSSession("x")
        combos.load(s2, d)
        e = combos.entries(s2)[0]
        self.assertEqual(e["recipe"]["roi"], "R")
        self.assertEqual(e["recipe"]["k_factors"], {"S": 1.1})
        np.testing.assert_allclose(combos.maps_of(e)["Mo"].data,
                                   combos.maps_of(combos.entries(s)[0])["Mo"].data)
        path = os.path.join(d, "k.csv")
        n = combos.write_csv(s, combos.entries(s), path)
        self.assertEqual(n, 3)
        with open(path, encoding="utf-8-sig") as f:
            txt = f.read()
        self.assertIn("ROI R", txt)
        self.assertIn("k (A): S=1.100", txt)
        # leere Liste raeumt auf
        s.combos = []
        combos.save(s, d)
        self.assertFalse(os.path.exists(os.path.join(d, combos.COMBOS_FILE)))
        self.assertFalse(os.path.isdir(os.path.join(d, combos.COMBOS_DIR)))

    def test_session_roundtrip(self):
        s = EELSSession("rt")
        s.signal_hl = hs.signals.Signal1D(np.ones((2, 2, 8)))
        s.combos = [{"id": "c1", "label": "x", "recipe": {"roi": None},
                     "stats": {}, "_maps": {"Mo": hs.signals.Signal2D(np.ones((2, 2)))}}]
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        s.save(d)
        s2 = EELSSession.load(d)
        self.assertEqual(s2.combos[0]["label"], "x")
        self.assertIn("Mo", s2.combos[0]["_maps"])


class TestCombineTabGui(_Patched):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_roi_mode_preview_hold_apply(self):
        from eels_app.ui.combine_tab import CombineTab
        s = _with_roi(_session())
        rois.store_map(s, "R", "C", _map_session(Mo=np.ones((2, 3))),
                       (1, 0, 4, 2), record=False)
        s.add_model("D").model = _FakeModel(Mo=np.ones((4, 5)))

        def run_async(fn, done, _msg, *a, **kw):
            done(fn())

        tab = CombineTab(s, run_async, lambda m: None)
        tab._refresh_model_combos()
        self.assertEqual(tab._names(), ["A", "B", "D"])
        tab.rb_roi.setChecked(True)
        self.assertEqual(tab.roi_combo.currentText(), "R")
        self.assertEqual(tab._names(), ["A", "B", "C"])
        tab._add_element_row("Mo", "A")
        tab._add_element_row("S", "A")
        tab._add_element_row("N", "B")
        tab._build_combined()
        self.assertTrue(tab.btn_hold.isEnabled())
        self.assertEqual(tab._shown["roi"], "R")
        self.assertEqual(tab._signal_provider(), None)   # Fake-Karten ohne Signal
        tab._hold()
        self.assertEqual(tab.table.rowCount(), 1)
        self.assertIn("aktuell", tab.table.item(0, 5).text())
        # Rezept zurueck auf ganze Karte umstellen und wieder uebernehmen
        tab.rb_whole.setChecked(True)
        tab._clear_element_rows()
        tab.table.selectRow(0)
        tab._apply_selected()
        self.assertTrue(tab.rb_roi.isChecked())
        self.assertEqual([(cb.currentText(), ed.text()) for cb, ed in tab._element_rows],
                         [("A", "Mo"), ("A", "S"), ("B", "N")])
        # Name editieren
        tab.table.item(0, 0).setText("Pore at%")
        self.assertEqual(combos.entries(s)[0]["label"], "Pore at%")
        tab._recompute_selected()
        self.assertEqual(combos.entries(s)[0]["label"], "Pore at%")


if __name__ == "__main__":
    unittest.main()
