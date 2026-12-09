"""Gegenprobe Karte <-> Mittelspektrum: gleiche Fit-Einstellungen + Methode."""

import unittest
from unittest import mock

import numpy as np

from . import _base

from eels_app.core import inspect as insp
from eels_app.core import quantification as q
from eels_app.core import rois
from eels_app.core.session import EELSSession


def _session():
    import hyperspy.api as hs

    s = hs.signals.Signal1D(np.random.default_rng(0).poisson(
        50, size=(10, 12, 64)).astype(float))
    s.set_signal_type("EELS")
    ax = s.axes_manager[-1]
    ax.offset, ax.scale, ax.units = 100.0, 1.0, "eV"
    sess = EELSSession("chk")
    sess.signal_hl = s
    mi = sess.add_model("MoS")
    mi.elements = ["Mo", "S"]
    mi.quant_params = {"gos": "dft", "fit_ranges_text": "150-300",
                       "method": "smart (robust)", "use_low_loss": False}
    return sess


class TestFitSettings(unittest.TestCase):
    def test_method_text_is_normalized(self):
        self.assertEqual(q.normalize_method("smart (robust)"), "smart")
        self.assertEqual(q.normalize_method("fast (schnell)"), "fast")
        self.assertEqual(q.normalize_method(None), "smart")
        cfg = q.config_from_model_instance(_session().get_model_instance("MoS"))
        self.assertEqual(cfg["method"], "smart")
        self.assertIsNone(cfg["explicit"])
        self.assertEqual(cfg["fit_ranges"], [[150.0, 300.0]])

    def test_explicit_params_give_windows(self):
        s = _session()
        mi = s.get_model_instance("MoS")
        mi.quant_params.update(explicit=True, bg_range_text="120-140",
                               edge_ranges_text="150-200, 220-300")
        cfg = q.config_from_model_instance(mi)
        self.assertEqual(cfg["explicit"],
                         ([120.0, 140.0], [[150.0, 200.0], [220.0, 300.0]]))

    def test_roi_fit_uses_explicit_two_step(self):
        s = _session()
        calls = []

        def fake_fitter(model, bg, edges):
            calls.append((list(bg), [list(e) for e in edges]))
            return lambda: None

        with mock.patch.object(q, "_explicit_fitter", fake_fitter), \
                mock.patch("exspy.models.EELSModel.smart_fit") as smart:
            q._fit_roi_model(s, 0, 0, 3, 3, ["S"], gos="hydrogenic",
                             fit_ranges=[[120, 140], [150, 160]],
                             use_low_loss=False,
                             explicit=([120, 140], [[150, 160]]))
            self.assertEqual(calls, [([120.0, 140.0], [[150.0, 160.0]])])
            smart.assert_not_called()
            # ohne explicit: smart_fit (auch bei Text "smart (robust)")
            q._fit_roi_model(s, 0, 0, 3, 3, ["S"], gos="hydrogenic",
                             fit_ranges=[[120, 160]], use_low_loss=False,
                             method="smart (robust)")
            smart.assert_called_once()

    def test_settings_check_against_map_fit(self):
        s = _session()
        mi = s.get_model_instance("MoS")
        cfg = q.config_from_model_instance(mi)
        self.assertEqual(rois.settings_check(s, "MoS", cfg),
                         {"known": False, "differences": []})
        s._active_model = "MoS"
        s.record("fit_map", "map", per_model=True, n_pixels=120,
                 **q._map_fit_settings(s, "smart", explicit=None))
        self.assertEqual(rois.settings_check(s, "MoS", cfg),
                         {"known": True, "differences": []})
        changed = dict(cfg, fit_ranges=[[150.0, 320.0]], fine_structure=True)
        self.assertEqual(rois.settings_check(s, "MoS", changed)["differences"],
                         ["Fit-Bereiche", "Feinstruktur"])
        # Methode zaehlt nur ohne expliziten Modus
        self.assertEqual(rois.settings_check(
            s, "MoS", dict(cfg, method="fast"))["differences"], ["Fit-Methode"])

    def test_fit_spectrum_reports_settings_difference(self):
        s = _session()
        s._active_model = "MoS"
        s.record("fit_map", "map", per_model=True,
                 **q._map_fit_settings(s, "smart", explicit=None))
        rois.add(s, "Pore", 2, 2, 5, 5)
        cfg = dict(q.config_from_model_instance(s.get_model_instance("MoS")),
                   fit_ranges=[[160.0, 300.0]])

        def fake_fit(session, x0, y0, x1, y1, **kw):
            hl = q.roi_mean_spectrum(session.signal_hl, x0, y0, x1, y1)
            return {"Mo": 33.0, "S": 67.0}, {"Mo": 0.5, "S": 0.5}, hl, hl, None

        mapc = {"at": {"Mo": 40.0, "S": 60.0}, "source": "raw", "n_pixels": 16,
                "model": "MoS"}
        with mock.patch.object(q, "fit_roi", fake_fit), \
                mock.patch.object(q, "roi_map_composition", return_value=mapc):
            res, *_ = rois.fit_spectrum(s, "Pore", "MoS", cfg)
        chk = res["map_check"]
        self.assertTrue(chk["settings_known"])
        self.assertEqual(chk["settings_diff"], ["Fit-Bereiche"])
        self.assertEqual(sorted(chk["flagged"]), ["Mo", "S"])


class TestMeanCurveDiagnosis(unittest.TestCase):
    def _fitted(self, fit=True):
        import hyperspy.api as hs
        e = np.arange(100.0, 200.0, 1.0)
        data = np.tile(1e6 * e ** -2.5, (3, 4, 1))
        s = hs.signals.Signal1D(data)
        s.axes_manager[-1].offset = 100.0
        m = s.create_model()
        pl = hs.model.components1D.PowerLaw()
        m.append(pl)
        pl.A.value, pl.r.value = 1e6, 2.5
        if fit:
            m.multifit(show_progressbar=False)
        sess = EELSSession("d")
        sess.signal_hl = s
        sess.add_model("M").model = m
        return sess

    def test_reasons(self):
        info = {}
        self.assertIsNone(insp.roi_mean_model(_session(), 0, 0, 1, 1,
                                              model_name="MoS", info=info))
        self.assertEqual(info["reason"], "no_model")
        self.assertIn("kein gefittetes", insp.missing_curve_text(info))
        sess = self._fitted(fit=False)
        info = {}
        self.assertIsNone(insp.roi_mean_model(sess, 0, 0, 1, 1,
                                              model_name="M", info=info))
        self.assertEqual((info["reason"], info["n_pixels"]), ("not_fitted", 4))
        sess = self._fitted()
        info = {}
        with mock.patch.object(type(sess.get_model_instance("M").model),
                               "_model2plot", side_effect=RuntimeError("kaputt")):
            insp.roi_mean_model(sess, 0, 0, 1, 1, model_name="M", info=info)
        self.assertEqual(info["reason"], "error")
        self.assertIn("kaputt", insp.missing_curve_text(info))
        info = {}
        mask = np.zeros((3, 4), dtype=bool)
        mask[0, 0] = True
        c = insp.roi_mean_model(sess, 0, 0, 1, 1, model_name="M", mask=mask,
                                info=info)
        self.assertIsNotNone(c)
        self.assertEqual((info["reason"], info["n_pixels"], info["n_used"]),
                         ("ok", 1, 1))


if __name__ == "__main__":
    unittest.main()
