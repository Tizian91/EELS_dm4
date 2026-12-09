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

        def fake_fitter(model, bg, edges, **_kw):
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


class TestBackgroundCheck(unittest.TestCase):
    def _sess(self):
        import hyperspy.api as hs
        e = np.arange(120.0, 260.0, 0.5)
        y = 1e8 * e ** -3.0 + np.where(e >= 165.0, 3.0, 0.0)
        data = np.tile(y, (3, 4, 1))
        data[1, 2] *= 2.0                              # anderes Pixel
        s = hs.signals.Signal1D(data)
        s.set_signal_type("EELS")
        ax = s.axes_manager[-1]
        ax.offset, ax.scale, ax.units = 120.0, 0.5, "eV"
        sess = EELSSession("bg")
        sess.signal_hl = s
        return sess

    def test_recovers_exponent_without_model(self):
        sess = self._sess()
        with mock.patch("eels_app.core.edges.edge_positions",
                        return_value=[(165.0, "S-L3")]):
            res = q.background_check(sess, 2, 1, fit_start=125.0,
                                     elements=["S"])
        self.assertAlmostEqual(res["r"], 3.0, places=4)
        self.assertEqual(res["window"], (125.0, 163.0))
        self.assertEqual((res["col"], res["row"]), (2, 1))
        e = res["energy"]
        pre = (e >= 125) & (e < 163)
        np.testing.assert_allclose(res["net"][pre], 0.0, atol=1e-6)
        self.assertAlmostEqual(float(res["net"][e >= 170][0]), 6.0, places=3)
        self.assertTrue(np.isnan(res["background"][e < 125]).all())

    def test_explicit_window_and_errors(self):
        sess = self._sess()
        res = q.background_check(sess, 0, 0, bg_range=[150.0, 130.0])
        self.assertEqual(res["window"], (130.0, 150.0))
        with self.assertRaises(ValueError):
            q.background_check(sess, 0, 0, bg_range=[130.0, 131.0])
        with mock.patch("eels_app.core.edges.edge_positions", return_value=[]):
            with self.assertRaises(ValueError):
                q.background_check(sess, 0, 0, elements=["S"])

    def test_quant_tab_shows_check(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui.main_window import MainWindow
        win = MainWindow()
        tab = win.quant_tab
        sess = self._sess()
        with mock.patch("eels_app.core.edges.edge_positions",
                        return_value=[(165.0, "S-L3")]):
            res = q.background_check(sess, 2, 1, elements=["S"])
        logs = []
        tab.log = logs.append
        tab._show_background_check(res)
        labels = [l.get_label() for l in tab.canvas_preview.ax.get_lines()]
        self.assertTrue(labels[0].startswith("Daten Px(2,1)"))
        self.assertIn("r = 3.00", labels[1])
        self.assertEqual(labels[2], "Daten − Untergrund")
        self.assertIn("Modell unverändert", logs[-1])
        self.assertNotIn("⚠", logs[-1])
        win.close()


class TestRoiMapMeanCurve(unittest.TestCase):
    """ROI-Mittel-Vorschau: Modellkurve aus der Pixelkarte, wenn die Vollkarte
    im ROI nicht gefittet ist (z. B. nur 'Pixelkarte fitten' gemacht)."""

    def _session(self):
        import hyperspy.api as hs
        e = np.arange(130.0, 330.0, 1.0)
        bg = 4e8 * e ** -3.0
        data = np.random.default_rng(1).poisson(
            np.broadcast_to(bg, (4, 5, e.size))).astype(float)
        s = hs.signals.Signal1D(data)
        s.set_signal_type("EELS")
        ax = s.axes_manager[-1]
        ax.offset, ax.scale, ax.units = 130.0, 1.0, "eV"
        s.set_microscope_parameters(beam_energy=200, convergence_angle=10,
                                    collection_angle=20)
        sess = EELSSession("map")
        sess.signal_hl = s
        sess.add_model("M1")
        return sess

    def test_curve_from_pixel_map_and_mask(self):
        s = self._session()
        rois.add(s, "duenn", 1, 0, 3, 1)
        roi, loc = q.fit_roi_maps(s, 1, 0, 3, 1, ["S"], gos="dft",
                                  fit_ranges=[[140.0, 320.0]],
                                  use_low_loss=False, method="fast")
        rois.store_map(s, "duenn", "M1", roi, loc, record=False)
        self.assertIsNone(insp.roi_mean_model(s, 1, 0, 3, 1, model_name="M1"))
        info = {}
        curve = insp.roi_map_mean_model(s, "duenn", "M1", info=info)
        self.assertIsNotNone(curve)
        self.assertEqual(info["n_used"], 6)
        axis = curve.axes_manager.signal_axes[0].axis
        pre = (axis >= 145.0) & (axis <= 160.0)
        mean = q.roi_mean_spectrum(s.signal_hl, 1, 0, 3, 1)
        ratio = np.nanmean(curve.data[pre]) / np.nanmean(mean.data[pre])
        self.assertAlmostEqual(ratio, 1.0, delta=0.2)
        m = np.zeros((4, 5), bool)          # volles Gitter (ny, nx)
        m[0, 1:3] = True
        info = {}
        self.assertIsNotNone(insp.roi_map_mean_model(s, "duenn", "M1", mask=m,
                                                     info=info))
        self.assertEqual(info["n_used"], 2)
        self.assertIsNone(insp.roi_map_mean_model(s, "duenn", "anderes"))


class TestRoiFitSource(unittest.TestCase):
    """ROI-Fits folgen dem Fit-Signal (Roh/PCA) des Modells."""

    def test_config_carries_source(self):
        s = _session()
        mi = s.get_model_instance("MoS")
        self.assertEqual(q.config_from_model_instance(mi)["source"], "raw")
        mi.source_signal = "pca"
        self.assertEqual(q.config_from_model_instance(mi)["source"], "pca")
        mi.source_signal = "raw"
        mi.quant_params["source_signal"] = "pca"   # nur in den Parametern
        self.assertEqual(q.model_source(mi), "raw")
        mi.source_signal = None
        self.assertEqual(q.model_source(mi), "pca")

    def test_source_is_a_compared_setting(self):
        a = q.fit_settings_canonical({"elements": ["S"], "source": "pca"})
        b = q.fit_settings_canonical({"elements": ["S"]})
        self.assertIn("Fit-Signal (Roh/PCA)", q.fit_settings_differences(a, b))

    def test_fit_signal_selects_pca(self):
        s = _session()
        self.assertIs(q.fit_signal(s, "raw"), s.signal_hl)
        with self.assertRaises(ValueError):
            q.fit_signal(s, "pca")
        s.signal_hl_pca = s.signal_hl.deepcopy()
        s.signal_hl_pca.data[:] = 7.0
        self.assertIs(q.fit_signal(s, "pca"), s.signal_hl_pca)

    def test_roi_fits_use_pca_signal(self):
        s = _session()
        s.signal_hl_pca = s.signal_hl.deepcopy()
        s.signal_hl_pca.data[:] = 7.0
        seen = []

        def fake_mean(sig, *a, **k):
            seen.append(float(np.asarray(sig.data).ravel()[0]))
            raise RuntimeError("stop")

        with mock.patch.object(q, "roi_mean_spectrum", fake_mean):
            for src in ("raw", "pca"):
                with self.assertRaises(RuntimeError):
                    q.fit_roi(s, 0, 0, 2, 2, ["S"], source=src)
        self.assertNotEqual(seen[0], 7.0)
        self.assertEqual(seen[1], 7.0)

        captured = []
        real = q._roi_slice

        def spy(sig, *a):
            captured.append(float(np.asarray(sig.data).ravel()[0]))
            raise RuntimeError("stop")

        with mock.patch.object(q, "_roi_slice", spy):
            with self.assertRaises(RuntimeError):
                q.fit_roi_maps(s, 0, 0, 2, 2, ["S"], source="pca")
        self.assertEqual(captured, [7.0])
        self.assertIs(q._roi_slice, real)

    def test_rois_fit_spectrum_passes_source(self):
        s = _session()
        rois.add(s, "A", 0, 0, 2, 2)
        got = {}

        def fake_fit_roi(*a, **k):
            got.update(k)
            raise RuntimeError("stop")

        with mock.patch.object(q, "fit_roi", fake_fit_roi):
            with self.assertRaises(RuntimeError):
                rois.fit_spectrum(s, "A", "MoS",
                                  dict(q.config_from_model_instance(
                                      s.get_model_instance("MoS")),
                                      source="pca"))
        self.assertEqual(got.get("source"), "pca")


class TestPixelMapCheck(TestRoiMapMeanCurve):
    """Gegenprobe gegen die Pixelkarte, wenn die ganze Karte nicht gefittet ist."""

    def test_check_uses_pixel_map_and_refreshes(self):
        s = self._session()
        rois.add(s, "duenn", 1, 0, 3, 1)
        cfg = {"elements": ["S"], "gos": "dft", "fit_ranges": [[140.0, 320.0]],
               "use_low_loss": False, "method": "fast", "source": "raw"}
        # Ergebnis ohne jede Karte -> keine Gegenprobe
        roi = rois.get(s, "duenn")
        roi.setdefault("results", {})["M1"] = {"at": {"S": 100.0},
                                               "sigma": {"S": 0.0}}
        self.assertIsNone(rois.map_check(s, "duenn", "M1", cfg, {"S": 100.0},
                                         {"S": 0.0}))
        self.assertFalse(rois.refresh_map_check(s, "duenn", "M1", cfg))
        mp, loc = q.fit_roi_maps(s, 1, 0, 3, 1, ["S"], gos="dft",
                                 fit_ranges=[[140.0, 320.0]],
                                 use_low_loss=False, method="fast")
        entry = rois.store_map(s, "duenn", "M1", mp, loc, record=False, cfg=cfg)
        self.assertEqual(entry["source"], "raw")
        self.assertTrue(rois.refresh_map_check(s, "duenn", "M1", cfg))
        chk = roi["results"]["M1"]["map_check"]
        self.assertEqual(chk["kind"], "pixel")
        self.assertAlmostEqual(chk["at"]["S"], 100.0)
        self.assertTrue(chk["settings_known"])
        self.assertEqual(chk["settings_diff"], [])
        # andere Einstellungen -> ≠ Einstellungen
        other = dict(cfg, source="pca")
        chk2 = rois.map_check(s, "duenn", "M1", other, {"S": 100.0}, {"S": 0.0})
        self.assertIn("Fit-Signal (Roh/PCA)", chk2["settings_diff"])

    def test_pixel_map_composition_mask(self):
        s = self._session()
        mp, loc = q.fit_roi_maps(s, 1, 0, 3, 1, ["S"], gos="dft",
                                 fit_ranges=[[140.0, 320.0]],
                                 use_low_loss=False, method="fast")
        m = np.zeros((4, 5), bool)
        m[0, 1] = m[0, 3] = True    # synthetisch ohne Kante: Summe > 0 waehlen
        comp = q.pixel_map_composition(mp, loc, mask=m, source="pca")
        self.assertEqual(comp["n_pixels"], 2)
        self.assertEqual(comp["source"], "pca")
        self.assertEqual(comp["kind"], "pixel")


class TestEdgeLabelStagger(unittest.TestCase):
    def test_close_edges_get_lower_labels(self):
        from eels_app.ui.mpl_canvas import _staggered_label_y
        ys = _staggered_label_y([227.0, 228.0, 229.0, 284.0], span=80.0)
        self.assertEqual(ys[0], 0.98)
        self.assertLess(ys[1], ys[0])
        self.assertLess(ys[2], ys[1])
        self.assertEqual(ys[3], 0.98)          # weit weg -> wieder oben
        self.assertEqual(_staggered_label_y([], 10.0), [])


class TestExplicitPreEdges(unittest.TestCase):
    """Expliziter Fit: Kanten mit Onset vor dem Ende des Background-Fensters
    (Mo-M4,5 vor 350-380 eV) bleiben im Kanten-Fit aus - kein Doppelzaehlen."""

    def _model(self):
        import hyperspy.api as hs
        e = np.arange(200.0, 600.0, 0.5)
        data = np.random.default_rng(2).poisson(
            np.broadcast_to(5e9 * e ** -2.8, (e.size,))).astype(float)
        s = hs.signals.Signal1D(data)
        s.set_signal_type("EELS")
        ax = s.axes_manager[-1]
        ax.offset, ax.scale, ax.units = 200.0, 0.5, "eV"
        s.set_microscope_parameters(beam_energy=300, convergence_angle=30,
                                    collection_angle=40)
        s.add_elements(("Mo", "N"))
        return s.create_model(GOS="dft")

    def test_pre_edges_off_and_retwinned(self):
        m = self._model()
        byname = {c.name: c for c in m}
        fit = q._explicit_fitter(m, [350.0, 380.0], [[395.0, 470.0]])
        self.assertEqual(sorted(fit.pre_edges), ["Mo_M4", "Mo_M5"])
        self.assertEqual(fit.whole_elements, [])
        self.assertIn("Mo_M5", q.explicit_fit_note(fit))
        fit()
        self.assertFalse(byname["Mo_M5"].active)
        self.assertFalse(byname["Mo_M4"].active)
        self.assertTrue(byname["Mo_M3"].active)
        m3 = byname["Mo_M3"].intensity
        self.assertIsNone(m3.twin)
        self.assertTrue(m3.free)
        self.assertIs(byname["Mo_M5"].intensity.twin, m3)
        self.assertIs(byname["Mo_M2"].intensity.twin, m3)
        # Karten: genau EINE Master-Intensitaet je Element (Mo, N)
        maps = q._intensity_maps_from_model(m)
        self.assertEqual(set(maps), {"Mo", "N"})
        val = float(m3.value)
        # Rueckbau (normaler Fit): alter Zustand, Wert bleibt erhalten
        q._undo_explicit_pre_edges(m)
        self.assertTrue(byname["Mo_M5"].active)
        self.assertIsNone(byname["Mo_M5"].intensity.twin)
        self.assertIs(byname["Mo_M3"].intensity.twin, byname["Mo_M5"].intensity)
        self.assertAlmostEqual(float(byname["Mo_M5"].intensity.value), val)
        self.assertAlmostEqual(float(byname["Mo_M3"].intensity.value), val)

    def test_undo_after_reload_without_marker(self):
        m = self._model()
        byname = {c.name: c for c in m}
        q._explicit_fitter(m, [350.0, 380.0], [[395.0, 470.0]])()
        val = float(byname["Mo_M3"].intensity.value)
        m._eels_explicit_undo = None             # wie nach dem Laden
        q._undo_explicit_pre_edges(m)
        self.assertTrue(all(c.active for c in m))
        self.assertIsNone(byname["Mo_M5"].intensity.twin)
        self.assertTrue(byname["Mo_M5"].intensity.free)
        self.assertIs(byname["Mo_M3"].intensity.twin, byname["Mo_M5"].intensity)
        self.assertAlmostEqual(float(byname["Mo_M5"].intensity.value), val)

    def test_element_entirely_before_window_is_reported(self):
        m = self._model()
        fit = q._explicit_fitter(m, [420.0, 440.0], [[450.0, 550.0]])
        # N-K (401) liegt komplett vor dem Fensterende -> Warnung, unveraendert
        self.assertIn("N", fit.whole_elements)
        self.assertIn("⚠ N", q.explicit_fit_note(fit))
        self.assertTrue(next(c for c in m if c.name == "N_K").active)


class TestPreEdgesSetting(unittest.TestCase):
    """Einstellung „Kanten vor dem Bereich → Untergrund“ (pre_edges_bg)."""

    def test_config_and_compare(self):
        s = _session()
        mi = s.get_model_instance("MoS")
        self.assertFalse(q.config_from_model_instance(mi)["pre_edges_bg"])
        mi.quant_params["pre_edges_bg"] = True
        cfg = q.config_from_model_instance(mi)
        self.assertTrue(cfg["pre_edges_bg"])
        diff = q.fit_settings_differences(
            q.fit_settings_canonical(cfg),
            q.fit_settings_canonical(dict(cfg, pre_edges_bg=False)))
        self.assertIn("Kanten vor Bereich → Untergrund", diff)

    def test_template_fingerprint_unchanged_when_off(self):
        from eels_app.core import model_template as mt
        base = {"elements": ["Mo", "N"], "gos": "dft", "explicit": False,
                "fit_ranges_text": "360-470"}
        self.assertEqual(mt.fingerprint(base),
                         mt.fingerprint(dict(base, pre_edges_bg=False)))
        self.assertNotEqual(mt.fingerprint(base),
                            mt.fingerprint(dict(base, pre_edges_bg=True)))

    def test_auto_mode_switches_off_edges_before_range(self):
        m = TestExplicitPreEdges()._model()
        m.set_signal_range(360.0, 470.0)
        note = q.apply_pre_edges_auto(m)
        self.assertIn("Mo_M5", note)
        self.assertIn("Beginn des Fit-Bereichs", note)
        byname = {c.name: c for c in m}
        self.assertFalse(byname["Mo_M5"].active)
        self.assertIsNone(byname["Mo_M3"].intensity.twin)

    def test_roi_fits_pass_setting(self):
        s = _session()
        rois.add(s, "A", 0, 0, 2, 2)
        cfg = dict(q.config_from_model_instance(s.get_model_instance("MoS")),
                   pre_edges_bg=True)
        got = {}

        def fake(*a, **k):
            got.update(k)
            raise RuntimeError("stop")

        with mock.patch.object(q, "fit_roi", fake):
            with self.assertRaises(RuntimeError):
                rois.fit_spectrum(s, "A", "MoS", cfg)
        self.assertTrue(got.get("pre_edges_bg"))
        got.clear()
        with mock.patch.object(q, "roi_net_edge", fake):
            with self.assertRaises(RuntimeError):
                rois.net_edge(s, "A", "MoS", cfg, "S", "model")
        self.assertTrue(got.get("pre_edges_bg"))

    def test_roi_model_fit_applies_setting(self):
        calls = []
        real = q.apply_pre_edges_auto

        def spy(model):
            calls.append(model)
            return real(model)

        s = _session()
        with mock.patch.object(q, "apply_pre_edges_auto", spy), \
                mock.patch.object(q, "model_composition",
                                  lambda *a, **k: ({}, {})):
            for flag in (False, True):
                try:
                    q._fit_roi_model(s, 0, 0, 2, 2, ["S"], gos="dft",
                                     fit_ranges=[[150.0, 160.0]],
                                     use_low_loss=False, method="fast",
                                     pre_edges_bg=flag)
                except Exception:  # noqa: BLE001 - Fit-Ergebnis egal
                    pass
        self.assertEqual(len(calls), 1)
