"""Ganzkarten-Fits im ROI-Reiter (ROI „Gesamte Karte“ als Verweis) und
Fit-Warteschlange mit Ziel „ROI-Pixelkarte“."""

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

from .test_combos import RECIPE, _FakeModel, _fake_intensities, _map_session


def _session(fit=("A", "B")):
    s = hs.signals.Signal1D(np.ones((4, 5, 16)))      # ny=4, nx=5
    s.set_signal_type("EELS")
    sess = EELSSession("whole")
    sess.signal_hl = s
    full = np.ones((4, 5))
    for name, maps in (("A", dict(Mo=2 * full, S=4 * full)),
                       ("B", dict(Mo=2 * full, N=1 * full))):
        mi = sess.add_model(name)
        mi.model = _FakeModel(**maps)
        mi.elements = list(maps)
        mi.quant_params = {"gos": "dft", "fit_ranges_text": "150-300",
                           "method": "smart (robust)", "use_low_loss": False}
        if name in fit:
            sess.record("fit_map", "fit", per_model=True, whole_map=True)
    return sess


class _Patched(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(q, "_intensity_maps_from_model", _fake_intensities)
        p.start()
        self.addCleanup(p.stop)


class TestWholeRoi(_Patched):
    def test_virtual_entries_reference_whole_fit(self):
        s = _session(fit=("A",))
        self.assertEqual(rois.whole_fitted_models(s), ["A"])
        self.assertIsNotNone(rois.ensure_whole(s))
        self.assertIsNone(rois.ensure_whole(s))            # nur einmal
        name = rois.WHOLE_NAME
        ents = rois.map_entries(s)
        self.assertEqual([(e["roi"], e["model"], e["virtual"]) for e in ents],
                         [(name, "A", True)])
        self.assertEqual(rois.map_entries(s, include_virtual=False), [])
        view, loc = rois.get_map(s, name, "A")
        self.assertEqual(loc, (0, 0, 5, 4))
        self.assertIs(view.model, s.get_model_instance("A").model)   # keine Kopie
        self.assertIs(view.signal_hl, s.signal_hl)
        self.assertEqual(rois.map_sessions(s), {})                 # nichts gespeichert
        self.assertEqual(rois.get_map(s, name, "B"), (None, None))  # nicht gefittet
        self.assertTrue(rois.is_virtual(s, name, "A"))
        _, rows = rois.result_rows(s, include_maps=True)
        self.assertTrue(rows[0]["map"]["virtual"])
        # Anzeige-Karten aus dem Verweis berechnen schreibt NICHT ins Modell
        maps = q.compute_maps(view, as_atomic_percent=True)
        self.assertAlmostEqual(float(np.nanmean(maps["Mo"].data)), 100 / 3)
        self.assertEqual(s.get_model_instance("A").maps, {})

    def test_own_pixel_map_wins(self):
        s = _session()
        rois.ensure_whole(s)
        rois.store_map(s, rois.WHOLE_NAME, "A",
                       _map_session(Mo=np.ones((4, 5)), S=np.ones((4, 5))),
                       (0, 0, 5, 4), record=False)
        ents = {e["model"]: e for e in rois.map_entries(s)}
        self.assertFalse(ents["A"].get("virtual"))
        self.assertTrue(ents["B"]["virtual"])

    def test_combine_on_whole_roi(self):
        s = _session()
        rois.ensure_whole(s)
        self.assertEqual(combos.available_models(s, rois.WHOLE_NAME), ["A", "B"])
        res = combos.compute(s, dict(RECIPE, roi=rois.WHOLE_NAME))
        self.assertAlmostEqual(float(res["maps"]["Mo"].data.mean()), 100 * 2 / 7)
        self.assertEqual(res["stamps"]["A"]["map_id"], None)


class TestFitPixelMap(unittest.TestCase):
    def test_stores_and_checks(self):
        s = _session()
        rois.add(s, "R", 1, 0, 3, 1)
        cfg = q.config_from_model_instance(s.get_model_instance("A"))
        seen = {}

        def fake_fit(session, x0, y0, x1, y1, **kw):
            seen.update(kw, rect=(x0, y0, x1, y1))
            return _map_session(Mo=np.ones((2, 3))), (1, 0, 4, 2)

        with mock.patch.object(q, "fit_roi_maps", fake_fit), \
                mock.patch.object(rois, "refresh_map_check") as chk:
            e = rois.fit_pixel_map(s, "R", "A", cfg)
        self.assertEqual(seen["rect"], (1, 0, 3, 1))
        self.assertEqual(seen["elements"], ["Mo", "S"])
        self.assertEqual(e["loc"], [1, 0, 4, 2])
        self.assertIsNotNone(rois.get_map(s, "R", "A")[0])
        chk.assert_called_once()
        with self.assertRaises(ValueError):
            rois.fit_pixel_map(s, "R", "A", {"elements": []})


class TestQueueRoiTarget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def _tab(self, s):
        from eels_app.ui import quant_tab as qtab

        def run_async(fn, done, _msg, *a, **kw):
            done(fn())

        return qtab.QuantTab(s, run_async, lambda m: None)

    def test_enqueue_run_and_pca_twin(self):
        s = _session(fit=())
        s.add_model("aktiv")                  # A/B nicht aktiv -> gespeicherte Params
        s.signal_hl_pca = s.signal_hl.deepcopy()
        rois.add(s, "Pore", 1, 0, 3, 1)
        tab = self._tab(s)
        tab.chk_queue_pca.setChecked(True)
        with mock.patch.object(tab, "_warn"):
            self.assertTrue(tab.enqueue_roi_map("Pore", "A"))
            self.assertFalse(tab.enqueue_roi_map("Pore", "A"))   # doppelt
        self.assertIn("Pixelkarte ROI „Pore“", tab.queue_list.item(0).text())
        self.assertIn("PCA-Zwilling", tab.queue_list.item(0).text())
        calls = []

        def fake_fit(session, roi_name, model_name, cfg, progress_cb=None):
            calls.append((roi_name, model_name, cfg["source"], cfg["elements"]))
            return {}

        done = mock.Mock()
        tab.on_queue_done = done
        with mock.patch.object(rois, "fit_pixel_map", fake_fit):
            tab._run_queue()
        self.assertEqual(calls, [("Pore", "A", "raw", ["Mo", "S"]),
                                 ("Pore", "A (PCA)", "pca", ["Mo", "S"])])
        twin = s.get_model_instance("A (PCA)")       # Definition angelegt
        self.assertEqual(twin.source_signal, "pca")
        self.assertIsNone(twin.model)                # kein Ganzkarten-Fit
        self.assertEqual(tab._fit_queue, [])
        done.assert_called_once()
        self.assertTrue(all(r[1] for r in tab._queue_results))

    def test_failure_does_not_stop_queue(self):
        s = _session(fit=())
        s.add_model("aktiv")
        rois.add(s, "R1", 0, 0, 1, 1)
        rois.add(s, "R2", 2, 0, 3, 1)
        tab = self._tab(s)
        tab.enqueue_roi_map("R1", "A")
        tab.enqueue_roi_map("R2", "B")

        def fake_fit(session, roi_name, model_name, cfg, progress_cb=None):
            if roi_name == "R1":
                raise RuntimeError("kaputt")
            return {}

        with mock.patch.object(rois, "fit_pixel_map", fake_fit):
            tab._run_queue()
        self.assertEqual([r[1] for r in tab._queue_results], [False, True])
        self.assertIn("A", s.model_names())          # Modell bleibt erhalten


class TestRoiTabWhole(_Patched):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_whole_roi_shown_and_queued(self):
        from eels_app.ui import roi_tab as rt
        s = _session(fit=("A",))

        def run_async(fn, done, _msg, *a, **kw):
            done(fn())

        tab = rt.RoiTab(s, run_async, lambda m: None)
        tab.get_quant_config = lambda name=None: q.config_from_model_instance(
            s.get_model_instance(name or "A"))
        queued = []
        tab.enqueue_roi_map = lambda r, m: queued.append((r, m)) or True
        tab.refresh_models()
        self.assertIn(rois.WHOLE_NAME, rois.names(s))
        texts = [tab.map_combo.itemText(i) for i in range(tab.map_combo.count())]
        self.assertEqual(texts, [f"{rois.WHOLE_NAME} · A (Ganzkarten-Fit)"])
        self.assertEqual(tab._map_sel, (rois.WHOLE_NAME, "A"))
        self.assertFalse(tab.btn_map_del.isEnabled())
        maps, kind = tab._roi_maps()
        self.assertEqual(set(maps), {"Mo", "S"})
        # Pixelkarte einer ROI einreihen
        rois.add(s, "Pore", 1, 0, 3, 1)
        tab._refresh_list(select="Pore")
        tab._current = "Pore"
        tab.cfg_model_combo.setCurrentText("B")
        tab._queue_fit()
        self.assertEqual(queued, [("Pore", "B")])


if __name__ == "__main__":
    unittest.main()
