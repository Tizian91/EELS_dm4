"""Schnelle Unit-Tests (reine Logik, keine HyperSpy-Daten)."""

import unittest

import numpy as np

from . import _base  # noqa: F401 - Umgebungs-Setup

from eels_app.core import quantification as q
from eels_app.core import inspect as insp
from eels_app.core import power
from eels_app.core import edges as ed
from eels_app.ui import mpl_canvas as mc


class TestParsing(unittest.TestCase):
    def test_parse_elements(self):
        self.assertEqual(q.parse_elements("N, Mo, S"), ["N", "Mo", "S"])
        self.assertEqual(q.parse_elements(" Fe;O  Ti "), ["Fe", "O", "Ti"])
        self.assertEqual(q.parse_elements(""), [])

    def test_parse_ranges_basic(self):
        self.assertEqual(q.parse_ranges("300-360, 1550-1750"),
                         [[300.0, 360.0], [1550.0, 1750.0]])

    def test_parse_ranges_negative_start(self):
        # Bindestrich nur zwischen Ziffern -> negativer Start bleibt erhalten
        self.assertEqual(q.parse_ranges("-5-120"), [[-5.0, 120.0]])

    def test_parse_ranges_separators_and_empty(self):
        self.assertEqual(q.parse_ranges("380 520; 150:200"),
                         [[380.0, 520.0], [150.0, 200.0]])
        self.assertEqual(q.parse_ranges("   "), [])

    def test_format_ranges_roundtrip(self):
        text = q.format_ranges([[300.0, 360.0], [600.2, 680.0]])
        self.assertEqual(q.parse_ranges(text), [[300.0, 360.0], [600.2, 680.0]])


class TestCalibration(unittest.TestCase):
    def test_parse_reference(self):
        self.assertEqual(q.parse_reference("Mo=33.3, S=66.7"),
                         {"Mo": 33.3, "S": 66.7})
        self.assertEqual(q.parse_reference("Mo:38; S:62"),
                         {"Mo": 38.0, "S": 62.0})
        self.assertEqual(q.parse_reference("unsinn"), {})

    def test_calibration_factors_anchor_and_ratio(self):
        # Gleiche Intensitaeten, aber Referenz S:Mo = 2:1 -> k_Mo halbiert Mo.
        k = q.calibration_factors({"S": 1.0, "Mo": 1.0},
                                  {"S": 66.7, "Mo": 33.3})
        self.assertAlmostEqual(k["S"], 1.0)          # Anker (groesster Ref-Anteil)
        self.assertAlmostEqual(k["Mo"], 33.3 / 66.7, places=4)

    def test_calibration_reproduces_reference(self):
        # k auf die Kalibrier-Intensitaeten angewandt -> Referenz-at%.
        I = {"S": 3.0, "Mo": 4.0}
        ref = {"S": 62.0, "Mo": 38.0}
        k = q.calibration_factors(I, ref)
        w = {el: k[el] * I[el] for el in I}
        tot = sum(w.values())
        self.assertAlmostEqual(100 * w["S"] / tot, 62.0, places=3)
        self.assertAlmostEqual(100 * w["Mo"] / tot, 38.0, places=3)

    def test_calibration_ignores_unreferenced_element(self):
        # N nicht in der Referenz -> kein k-Eintrag (spaeter implizit k=1).
        k = q.calibration_factors({"S": 2.0, "Mo": 1.0, "N": 1.0},
                                  {"S": 66.7, "Mo": 33.3})
        self.assertNotIn("N", k)


class TestExport(unittest.TestCase):
    def test_map_statistics_mean_median_masked(self):
        from eels_app.core import export as ex
        m = np.array([[10.0, 20.0], [30.0, 40.0]])
        mask = np.array([[True, True], [False, False]])  # nur obere Zeile
        rows = ex.map_statistics({"A": m}, mask=mask)
        r = rows[0]
        self.assertEqual(r["element"], "A")
        self.assertAlmostEqual(r["mean"], 25.0)
        self.assertAlmostEqual(r["median"], 25.0)
        self.assertAlmostEqual(r["mean_masked"], 15.0)   # (10+20)/2
        self.assertAlmostEqual(r["median_masked"], 15.0)

    def test_write_results_csv(self):
        import os
        import tempfile
        from eels_app.core import export as ex
        maps = {"Mo": np.array([[1.0, 2.0], [3.0, 4.0]]),
                "S": np.array([[5.0, 6.0], [7.0, 8.0]])}
        tmp = tempfile.mkdtemp()
        try:
            written = ex.write_results_csv(tmp, maps, kind="at%")
            self.assertTrue(os.path.exists(os.path.join(tmp, "summary.csv")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "map_Mo.csv")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "map_S.csv")))
            self.assertEqual(len(written), 3)
            with open(os.path.join(tmp, "summary.csv"), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("Mo", text)
            self.assertIn("median", text)
            # Karten-Datei: x, y, Wert - eine Zeile je Pixel, Zeile 0 oben
            with open(os.path.join(tmp, "map_Mo.csv"), encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines[0], "x (px),y (px),Mo (at%)")
            self.assertEqual(lines[1:], ["0,0,1", "1,0,2", "0,1,3", "1,1,4"])
            # altes Gitter weiter moeglich
            ex.write_results_csv(tmp, maps, layout="grid")
            with open(os.path.join(tmp, "map_S.csv"), encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines()[0], "5,6")
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_map_xy_csv_calibrated_with_mask(self):
        import os
        import shutil
        import tempfile
        import hyperspy.api as hs
        from eels_app.core import export as ex
        sig = hs.signals.Signal2D(np.array([[1.0, np.nan, 3.0], [4.0, 5.0, 6.0]]))
        for ax in sig.axes_manager.signal_axes:
            ax.scale, ax.units = 4.5, "nm"
        mask = np.array([[True, True, False], [True, True, True]])
        tmp = tempfile.mkdtemp()
        try:
            p = ex.write_map_xy_csv(os.path.join(tmp, "m.csv"), sig, "N/Mo", mask=mask)
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines[0], "x (nm),y (nm),N/Mo,Maske (1=behalten)")
            self.assertEqual(len(lines), 7)
            self.assertEqual(lines[2], "4.5,0,,1")       # NaN -> leer
            self.assertEqual(lines[3], "9,0,3,0")        # ausgeschlossen
            self.assertEqual(lines[4], "0,4.5,4,1")
            # µm-kalibrierte Karte -> Koordinaten in nm
            for ax in sig.axes_manager.signal_axes:
                ax.scale, ax.units = 0.002, "µm"
            p = ex.write_map_xy_csv(os.path.join(tmp, "u.csv"), sig, "v")
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines[0], "x (nm),y (nm),v")
            self.assertEqual(lines[2], "2,0,")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestThicknessNorm(unittest.TestCase):
    """Dicken-Normierung von Intensitaetskarten (I/t und Trend-Abweichung)."""

    def _setup(self):
        rng = np.random.default_rng(0)
        t = np.linspace(20.0, 80.0, 30)[None, :].repeat(20, axis=0)  # Keil
        t[8:12, 3:6] = 2.0              # „Pore": fast kein Material
        n = np.full(t.shape, 5.0)       # konstante Volumendichte ...
        n[2:5, 20:25] = 6.0             # ... ausser einem angereicherten Fleck
        intensity = n * t * (1 + 0.001 * rng.standard_normal(t.shape))
        return t, n, intensity

    def test_ratio_removes_thickness_and_keeps_chemistry(self):
        t, n, intensity = self._setup()
        p = q.thickness_norm_params(intensity, t, "ratio", t_min_frac=0.2)
        self.assertLess(abs(p["r"]), 0.3)          # I ∝ t -> Rest-r klein
        out = q.apply_thickness_norm(intensity, t, p)
        # Mit Achsenabschnitt (I = n*(t - t0)) bleibt I/t dickenkorreliert
        p_off = q.thickness_norm_params(n * (t - 10.0), t, "ratio",
                                        t_min_frac=0.2)
        self.assertGreater(p_off["r"], 0.5)
        # Pore (t << Schwelle) verworfen
        self.assertTrue(np.all(np.isnan(out[8:12, 3:6])))
        # Matrix ~5, Fleck ~6 - unabhaengig von der Dicke
        self.assertAlmostEqual(float(np.nanmedian(out)), 5.0, places=2)
        self.assertAlmostEqual(float(np.mean(out[2:5, 20:25])), 6.0, places=2)
        # Dickenkorrelation weg
        m = np.isfinite(out)
        m[2:5, 20:25] = False
        self.assertLess(abs(np.corrcoef(out[m], t[m])[0, 1]), 0.2)

    def test_trend_robust_against_feature_and_offset(self):
        t, n, intensity = self._setup()
        intensity = intensity + 30.0    # konstanter Offset (z. B. Deckschicht)
        p = q.thickness_norm_params(intensity, t, "trend", t_min_frac=0.2)
        self.assertAlmostEqual(p["slope"], 5.0, places=1)
        self.assertAlmostEqual(p["intercept"], 30.0, delta=2.0)
        out = q.apply_thickness_norm(intensity, t, p)
        self.assertAlmostEqual(float(np.nanmedian(out)), 0.0, delta=0.5)
        # Fleck liegt deutlich UEBER dem Trend (n 6 statt 5)
        self.assertGreater(float(np.mean(out[2:5, 20:25])), 10.0)
        self.assertTrue(np.all(np.isnan(out[8:12, 3:6])))

    def test_normalize_maps_and_reference_crop(self):
        import hyperspy.api as hs
        t, n, intensity = self._setup()
        maps = {"Mo": hs.signals.Signal2D(intensity),
                "S": hs.signals.Signal2D(2 * intensity)}
        out, params = q.thickness_normalize_maps(maps, t, "ratio")
        self.assertEqual(set(out), {"Mo", "S"})
        # Original unveraendert, Kopie normiert
        self.assertGreater(float(np.nanmax(maps["Mo"].data)), 100)
        ratio = out["S"].data / out["Mo"].data
        self.assertAlmostEqual(float(np.nanmedian(ratio)), 2.0, places=6)
        self.assertEqual(params["Mo"]["t_min"], params["S"]["t_min"])
        # "off" -> unveraendert
        same, p0 = q.thickness_normalize_maps(maps, t, "off")
        self.assertIs(same["Mo"], maps["Mo"])
        self.assertEqual(p0, {})

        class _S:
            thickness_t = None
            thickness_tlambda = hs.signals.Signal2D(t)
        ref = q.thickness_reference(_S(), loc=(2, 1, 6, 4))  # x2..6, y1..4
        self.assertEqual(ref[1], "t/λ")
        self.assertEqual(ref[0].shape, (3, 4))
        np.testing.assert_allclose(ref[0], t[1:4, 2:6])
        self.assertIsNone(q.thickness_reference(type("E", (), {})()))

    def test_shape_mismatch_returns_none(self):
        self.assertIsNone(q.thickness_norm_params(np.ones((3, 3)),
                                                  np.ones((3, 4)), "ratio"))


class TestExclusion(unittest.TestCase):
    """Pixel-Ausschluss (Rechteck/Polygon, ROI-Versatz, aktiv/inaktiv)."""

    def test_rect_inclusive_and_clipped(self):
        from eels_app.core import exclusion as exc
        r = exc.make_rect(3.4, 1.2, 0.0, 1.6)   # unsortiert, gerundet
        self.assertEqual(r, {"type": "rect", "x0": 1, "x1": 3, "y0": 0, "y1": 2})
        m = exc.region_mask(r, (5, 6))
        self.assertEqual(int(m.sum()), 9)
        self.assertTrue(m[0:3, 1:4].all())
        # ragt aus dem Gitter -> geklemmt
        big = exc.region_mask(exc.make_rect(-5, 100, 4, 100), (5, 6))
        self.assertEqual(int(big.sum()), 6)

    def test_polygon_pixel_centers(self):
        from eels_app.core import exclusion as exc
        tri = exc.make_polygon([[-0.5, -0.5], [4.5, -0.5], [-0.5, 4.5]])
        m = exc.region_mask(tri, (5, 5))
        self.assertTrue(m[0, 0] and m[0, 3] and m[3, 0])
        self.assertFalse(m[4, 4])
        self.assertIsNone(exc.make_polygon([[0, 0], [1, 1]]))

    def test_keep_mask_offset_and_enabled(self):
        from eels_app.core import exclusion as exc

        class _S:
            excluded_regions = [exc.make_rect(0, 4, 0, 2)]   # Ecke oben links
            exclusion_enabled = True
        keep = exc.keep_mask(_S(), (10, 12))
        self.assertEqual(int((~keep).sum()), 15)
        # ROI ab Spalte 3, Zeile 1 (loc=a,c,b,d): Ecke ragt mit 2x2 hinein
        keep_roi = exc.keep_mask(_S(), (4, 5), loc=(3, 1, 8, 5))
        self.assertEqual(int((~keep_roi).sum()), 4)
        self.assertFalse(keep_roi[0:2, 0:2].any())
        # ROI ausserhalb -> nichts ausgeschlossen -> None
        self.assertIsNone(exc.keep_mask(_S(), (3, 3), loc=(8, 6, 11, 9)))
        s = _S()
        s.exclusion_enabled = False
        self.assertIsNone(exc.keep_mask(s, (10, 12)))
        # Schnitt mit Vakuum-Maske
        vac = np.ones((10, 12), bool)
        vac[9, 11] = False
        both = exc.intersect(vac, keep, None)
        self.assertEqual(int((~both).sum()), 16)
        self.assertIsNone(exc.intersect(None, None))

    def test_trend_fit_respects_exclusion(self):
        """Pt-Ecke (Material ohne Element) darf den Trend nicht verbiegen."""
        from eels_app.core import exclusion as exc
        t = np.linspace(0.28, 0.36, 24)[None, :].repeat(20, axis=0)
        y = 5.0 * t
        y[0:6, 0:8] = 0.5 * t[0:6, 0:8]     # grosse „Pt"-Region
        keep = exc.keep_mask(type("S", (), {
            "excluded_regions": [exc.make_rect(0, 7, 0, 5)],
            "exclusion_enabled": True})(), t.shape)
        p = q.thickness_norm_params(y, t, "trend", mask=keep)
        self.assertAlmostEqual(p["slope"], 5.0, places=6)
        self.assertAlmostEqual(p["intercept"], 0.0, places=6)


class TestRoiExtent(unittest.TestCase):
    def test_roi_survey_extent(self):
        from eels_app.core import annotations as ann
        box = {"left": 100, "top": 50, "right": 300, "bottom": 150}  # w=200,h=100
        # volle SI 10x4, ROI a=2,c=1,b=6,d=3
        ext = ann.roi_survey_extent((2, 1, 6, 3), (10, 4), box)
        # left=140, right=220, top=75, bottom=125 -> (l,r,b,t)
        self.assertAlmostEqual(ext[0], 140.0)
        self.assertAlmostEqual(ext[1], 220.0)
        self.assertAlmostEqual(ext[2], 125.0)
        self.assertAlmostEqual(ext[3], 75.0)


class TestUncertainty(unittest.TestCase):
    def test_percent_and_std_scalar(self):
        comp = q._percent({"Mo": 1.0, "S": 1.0})
        self.assertAlmostEqual(comp["Mo"], 50.0)
        std = q._at_percent_std({"Mo": 1.0, "S": 1.0}, {"Mo": 0.1, "S": 0.0})
        self.assertAlmostEqual(std["Mo"], 2.5, places=6)
        self.assertAlmostEqual(std["S"], 2.5, places=6)

    def test_std_array(self):
        va = {"Mo": np.array([1.0, 2.0]), "S": np.array([1.0, 2.0])}
        sa = {"Mo": np.array([0.1, 0.2]), "S": np.array([0.0, 0.0])}
        std = q._at_percent_std(va, sa)
        self.assertEqual(np.asarray(std["Mo"]).shape, (2,))
        self.assertAlmostEqual(std["Mo"][0], 2.5, places=6)
        self.assertAlmostEqual(std["Mo"][1], 2.5, places=6)


class TestEdgeInspector(unittest.TestCase):
    def test_suggest_edges_finds_carbon(self):
        # Die Stufe bei ~284 eV in MoS2+N-Spektren ist typischerweise C-K.
        cands = ed.suggest_edges(285, width=20, only_major=True)
        if not cands:  # exspy-Datenbank nicht verfuegbar -> nichts zu pruefen
            self.skipTest("exspy get_edges_near_energy nicht verfuegbar")
        top = cands[0]
        self.assertEqual(top["element"], "C")
        self.assertEqual(top["name"], "C-K")
        self.assertIsNotNone(top["onset"])
        self.assertTrue(280 <= top["onset"] <= 295)
        self.assertTrue(top["major"])

    def test_suggest_edges_enriched_fields(self):
        cands = ed.suggest_edges(285, width=30, only_major=False)
        if not cands:
            self.skipTest("exspy get_edges_near_energy nicht verfuegbar")
        for c in cands:
            self.assertEqual(set(c), {"name", "element", "subshell",
                                      "onset", "major"})


class TestScaleAndProfile(unittest.TestCase):
    def test_scale_limits_plain(self):
        a = np.array([[-5.0, 0.0], [10.0, 20.0]])
        lo, hi = mc._scale_limits(a, None)
        self.assertEqual((lo, hi), (-5.0, 20.0))

    def test_scale_limits_percentile(self):
        a = np.arange(0, 100, dtype=float)
        lo, hi = mc._scale_limits(a, (2, 98))
        self.assertGreater(lo, a.min())
        self.assertLess(hi, a.max())

    def test_nice_length(self):
        self.assertEqual(mc._nice_length(1.2), 1.0)
        self.assertEqual(mc._nice_length(3.0), 2.0)
        self.assertEqual(mc._nice_length(6.0), 5.0)

    def test_line_profile_ramp(self):
        ramp = np.tile(np.linspace(0, 100, 21), (5, 1))  # Werte 0..100 in x
        dist, vals = insp.line_profile(ramp, 0, 2, 20, 2)
        self.assertAlmostEqual(vals[0], 0.0, places=6)
        self.assertAlmostEqual(vals[-1], 100.0, places=6)
        self.assertTrue(np.all(np.diff(vals) >= -1e-6))  # monoton


class TestPower(unittest.TestCase):
    def test_prevent_allow_idempotent(self):
        power.allow_sleep()
        power.prevent_sleep()
        power.prevent_sleep()  # idempotent
        power.allow_sleep()
        power.allow_sleep()  # idempotent
        # Kein Crash = bestanden (auf Nicht-Windows No-Op).


class TestCombineModelMaps(unittest.TestCase):
    """Skalengetreue Multi-Modell-Kombination (Option A).

    Zwei Modelle mit unterschiedlicher Gesamt-Intensitaetsskala (MoS: 4+6=10,
    MoN: 6+14=20). Die gespeicherten at%-Karten normieren je Modell auf 100 % -
    ein naives Mischen+Renormieren dieser at%-Werte (Doppelnormierung) laege
    daneben. Korrekt: die Intensitaeten (gleiche absolute Skala) gemeinsam EINMAL
    normieren.
    """

    def _session(self):
        import hyperspy.api as hs
        from eels_app.core.session import EELSSession

        def s2d(v):
            return hs.signals.Signal2D(np.full((2, 2), float(v)))

        class FakeParam:
            def __init__(self, sig):
                self._sig = sig
                self.twin = None

            def as_signal(self):
                return self._sig.deepcopy()

        class FakeEdge:
            def __init__(self, element, sig):
                self.element = element
                self.subshell = "K"
                self.isbackground = False
                self.active = True
                self.intensity = FakeParam(sig)

        sess = EELSSession("t")
        mi = sess.add_model("MoS")
        mi.model = [FakeEdge("Mo", s2d(4)), FakeEdge("S", s2d(6))]
        mi.maps = {"Mo": s2d(40), "S": s2d(60)}
        mi2 = sess.add_model("MoN")
        mi2.model = [FakeEdge("Mo", s2d(6)), FakeEdge("N", s2d(14))]
        mi2.maps = {"Mo": s2d(30), "N": s2d(70)}
        return sess, mi2, s2d

    def _pix(self, maps):
        return {k: float(v.data[0, 0]) for k, v in maps.items()}

    def test_atpct_renorm_uses_intensities(self):
        sess, _, _ = self._session()
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=True, renorm=True))
        self.assertAlmostEqual(got["Mo"], 100 * 4 / 24, places=6)
        self.assertAlmostEqual(got["S"], 100 * 6 / 24, places=6)
        self.assertAlmostEqual(got["N"], 100 * 14 / 24, places=6)

    def test_raw_intensity_output(self):
        sess, _, _ = self._session()
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=False, renorm=False))
        self.assertEqual(got, {"Mo": 4.0, "S": 6.0, "N": 14.0})

    def test_k_factors_applied_once_with_renorm(self):
        # k gehen EINMAL in die gemeinsame Normierung ein (frueher zusaetzlich
        # nachmultipliziert -> Summe != 100 %).
        sess, _, _ = self._session()
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        k = {"Mo": 0.5, "S": 1.0}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=True, renorm=True, k_factors=k))
        tot = 0.5 * 4 + 6 + 14
        self.assertAlmostEqual(got["Mo"], 100 * 2 / tot, places=6)
        self.assertAlmostEqual(got["S"], 100 * 6 / tot, places=6)
        self.assertAlmostEqual(sum(got.values()), 100.0, places=6)

    def test_atpct_without_renorm_uses_stored(self):
        sess, _, _ = self._session()
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=True, renorm=False))
        self.assertEqual(got, {"Mo": 40.0, "S": 60.0, "N": 70.0})

    def test_fallback_to_stored_when_no_live_model(self):
        sess, mi2, _ = self._session()
        mi2.model = None  # MoN nicht als Live-Modell geladen
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=True, renorm=True))
        # Mo=4, S=6 (Intensitaet), N=70 (gespeicherte at% als Fallback) -> /80
        self.assertAlmostEqual(got["N"], 100 * 70 / 80, places=6)
        self.assertIn("MoN", sess.log[-1])
        self.assertIn("Rueckfall", sess.log[-1])

    # -- Option B: Ankern / Konsistenz --------------------------------
    def test_consistency_map_ratio(self):
        sess, _, _ = self._session()
        cm = q.model_consistency_map(sess, "Mo", "MoS", "MoN")
        self.assertIsNotNone(cm)
        self.assertAlmostEqual(float(cm.data[0, 0]), 4.0 / 6.0, places=6)

    def test_consistency_map_missing_anchor(self):
        sess, _, _ = self._session()
        self.assertIsNone(q.model_consistency_map(sess, "N", "MoS", "MoN"))

    def test_anchor_factor_mean_ratio(self):
        sess, _, _ = self._session()
        f = q.model_anchor_factor(sess, "Mo", "MoS", "MoN")
        self.assertAlmostEqual(f, 4.0 / 6.0, places=6)

    def test_combine_with_anchor(self):
        sess, _, _ = self._session()
        srcs = {"Mo": "MoS", "S": "MoS", "N": "MoN"}
        got = self._pix(q.combine_model_maps(
            sess, srcs, as_atomic_percent=True, renorm=True,
            anchor_element="Mo", anchor_ref_model="MoS"))
        # MoN auf MoS geankert: Faktor 4/6 -> N=14*4/6=9.333; Summe 4+6+9.333
        s = 4.0 + 6.0 + 14.0 * 4.0 / 6.0
        self.assertAlmostEqual(got["N"], 100 * (14.0 * 4.0 / 6.0) / s, places=5)
        self.assertAlmostEqual(got["Mo"], 100 * 4.0 / s, places=5)
        self.assertIn("Ankern auf Mo", sess.log[-1])

    def test_combine_anchor_skips_model_without_anchor(self):
        import hyperspy.api as hs
        from eels_app.core.session import EELSSession

        def s2d(v):
            return hs.signals.Signal2D(np.full((2, 2), float(v)))

        class FakeParam:
            def __init__(self, sig):
                self._sig = sig
                self.twin = None

            def as_signal(self):
                return self._sig.deepcopy()

        class FakeEdge:
            def __init__(self, el, sig):
                self.element = el
                self.subshell = "K"
                self.isbackground = False
                self.active = True
                self.intensity = FakeParam(sig)

        sess = EELSSession("t2")
        a = sess.add_model("A")
        a.model = [FakeEdge("Mo", s2d(4)), FakeEdge("S", s2d(6))]
        a.maps = {"Mo": s2d(40), "S": s2d(60)}
        b = sess.add_model("B")
        b.model = [FakeEdge("N", s2d(14))]  # kein Mo -> nicht ankerbar
        b.maps = {"N": s2d(100)}
        q.combine_model_maps(sess, {"Mo": "A", "S": "A", "N": "B"},
                             as_atomic_percent=True, renorm=True,
                             anchor_element="Mo", anchor_ref_model="A")
        self.assertIn("ohne Anker", sess.log[-1])
        self.assertIn("B", sess.log[-1])


class TestMetadata(unittest.TestCase):
    """Metadaten-Uebersicht: ZLP-FWHM + DM-Tag-Normalisierung (synthetisch)."""

    @staticmethod
    def _ll(fwhm=1.0, shifts=(0.0, 3.0, -12.0), noise_pixel=True):
        import hyperspy.api as hs
        x = np.arange(-40.0, 60.0, 0.1)
        sigma = fwhm / (2 * np.sqrt(2 * np.log(2)))
        rows = [1e4 * np.exp(-0.5 * ((x - s) / sigma) ** 2) + 50.0 for s in shifts]
        if noise_pixel:                      # Pixel ohne ZLP (nur Rauschen)
            rows.append(100.0 + np.random.default_rng(0).normal(0, 5, x.size))
        s = hs.signals.Signal1D(np.array(rows))
        ax = s.axes_manager.signal_axes[0]
        ax.offset, ax.scale, ax.units = float(x[0]), 0.1, "eV"
        return s

    def test_zlp_fwhm_shifted_and_noise_rejected(self):
        from eels_app.core import metadata as md
        r = md.zlp_fwhm(self._ll(fwhm=1.0))
        self.assertIsNotNone(r)
        self.assertEqual(r["n"], 3)              # Rausch-Pixel verworfen
        self.assertEqual(r["n_total"], 4)
        self.assertAlmostEqual(r["mean"], 1.0, delta=0.03)  # auch bei -12 eV

    def test_zlp_fwhm_none_without_zlp(self):
        from eels_app.core import metadata as md
        s = self._ll(shifts=())
        self.assertIsNone(md.zlp_fwhm(s))

    def test_dm_tag_lookup_normalized(self):
        from eels_app.core import metadata as md
        om = {"ImageList": {"TagGroup0": {"ImageTags": {
            "EELS": {"Experimental Conditions": {
                "Collection semi-angle (mrad)": 40.0}},
            "EELS Spectrometer": {"Dispersion (eV/Ch)": 0.18}}}}}
        tags = md._dm_tags(om)
        self.assertEqual(md._tget(
            tags, "EELS.Experimental_Conditions.Collection_semiangle_mrad"), 40.0)
        self.assertEqual(md._tget(tags, "EELS_Spectrometer.Dispersion_eVCh"), 0.18)

    def test_overview_marks_missing_essentials(self):
        from eels_app.core import metadata as md
        rows = md.overview(self._ll(noise_pixel=False), None)
        missing = md.missing_essentials(rows)
        self.assertIn("Mikroskop", missing)          # nackte Daten: kein Mikroskop
        self.assertNotIn("Dispersion", missing)      # aus der Energieachse
        self.assertNotIn("Energieauflösung (ZLP-FWHM)", missing)
        self.assertIn("| Dispersion |", md.overview_markdown(rows))

    def test_manual_values_take_precedence(self):
        from eels_app.core import metadata as md
        ll = self._ll(noise_pixel=False)
        ll.metadata.set_item("Acquisition_instrument.TEM.beam_energy", 300.0)
        ll.axes_manager.navigation_axes[0].scale = 2.0
        ll.axes_manager.navigation_axes[0].units = "nm"
        ll.metadata.set_item("Acquisition_instrument.TEM.Detector.EELS."
                             "dwell_time", 0.1)
        rows = md.overview(ll, None, manual={"microscope": "Themis Z",
                                             "beam_current": "160 pA",
                                             "energy_resolution": "0.8 eV"})
        by = {r.key: r for r in rows}
        self.assertEqual(by["microscope"].final, "Themis Z")
        self.assertNotIn("Mikroskop", md.missing_essentials(rows))
        self.assertEqual(by["energy_resolution"].final, "0.8 eV")
        # Dosis aus manuellem Strom: 0.16 nA * 0.1 s / e / (20 Å)^2
        expected = 0.16e-9 * 0.1 / 1.602176634e-19 / 400.0
        self.assertAlmostEqual(by["dose"].ll.num / expected, 1.0, places=6)

    def test_parse_quantity_units(self):
        from eels_app.core.metadata import parse_quantity
        self.assertAlmostEqual(parse_quantity("380 pA", "nA"), 0.38)
        self.assertAlmostEqual(parse_quantity("0,5 nA", "nA"), 0.5)
        self.assertAlmostEqual(parse_quantity("50 ms", "s"), 0.05)
        self.assertAlmostEqual(parse_quantity("2 Å", "nm"), 0.2)
        self.assertEqual(parse_quantity("1.5", "nm"), 1.5)
        self.assertIsNone(parse_quantity("", "nA"))


class TestVeloxCalibration(unittest.TestCase):
    def test_intensity_calibration_from_metadata(self):
        from eels_app.core import velox
        meta = {"CustomProperties": {
            "AnalyticalDetector[EELS].IntensityScale": {"type": "double",
                                                        "value": "0.0833333"},
            "AnalyticalDetector[EELS].IntensityOffset": {"type": "double",
                                                         "value": "-8.33333"}}}
        scale, offset = velox._intensity_calibration(meta)
        self.assertAlmostEqual(100 * scale + offset, 0.0, places=3)  # Dunkelniveau
        self.assertEqual(velox._intensity_calibration({}), (1.0, 0.0))

    def test_uncalibrated_detection(self):
        import hyperspy.api as hs
        from eels_app.core import velox
        from eels_app.core.session import EELSSession
        s = EELSSession("v")
        s.signal_hl = hs.signals.Signal1D(np.zeros((2, 10)))
        s.signal_hl.metadata.General.title = "High-Loss (Velox, -34–312 eV)"
        self.assertIsNotNone(velox.uncalibrated_warning(s))      # alt: ohne Marker
        s.signal_hl.original_metadata.set_item(velox.VELOX_CALIBRATION_KEY, "x")
        self.assertIsNone(velox.uncalibrated_warning(s))         # neu: kalibriert
        s.signal_hl = hs.signals.Signal1D(np.zeros((2, 10)))     # DM nie betroffen
        s.signal_hl.metadata.General.title = "EELS HL SI"
        s.path_hl = "HL.dm4"
        self.assertIsNone(velox.uncalibrated_warning(s))


class TestReport(unittest.TestCase):
    def test_record_appends_structured_steps(self):
        from eels_app.core.session import EELSSession
        s = EELSSession("r")
        s.add_model("A")
        s.record("align_zlp", "ZLP", window_eV=[-5, 5], skip=None)
        s.record("build_model", "model", per_model=True, gos="dft")
        self.assertEqual([r["step"] for r in s.processing],
                         ["align_zlp", "build_model"])
        self.assertNotIn("skip", s.processing[0]["params"])       # None weg
        self.assertNotIn("model", s.processing[0])
        self.assertEqual(s.processing[1]["model"], "A")

    def test_methods_text_from_report(self):
        from eels_app.core import report
        rep = {
            "software": {"hyperspy": "2.4.0", "exspy": "0.3.2"},
            "acquisition": {
                "microscope": {"value": "Themis Z", "manual": None},
                "spectrometer": {"value": "GIF Continuum K3 HR"},
                "_numbers": {"beam_energy_keV": 300.0, "convergence_mrad": 30.0,
                             "collection_mrad": 40.0, "dispersion_eV": 0.18}},
            "preprocessing": {"thickness": {"t_lambda_mean": 0.62,
                                            "t_lambda_std": 0.07}},
            "models": [{"name": "MoS", "elements_quantified": ["Mo", "S"],
                        "elements_fit_only": ["C"], "gos": "dft",
                        "fit_ranges_eV": [[150.0, 520.0]],
                        "low_loss_convolution": True, "fine_structure": False,
                        "composition_at_percent": {"S": [66.5, 1.2],
                                                   "Mo": [33.5, 1.2]}}],
        }
        txt = report.methods_text(rep)
        self.assertIn("300 kV", txt)
        self.assertIn("convergence semi-angle of 30 mrad", txt)
        self.assertIn("log-ratio", txt)
        self.assertIn("convolved with the low-loss spectrum", txt)
        self.assertIn("C was fitted but excluded", txt)
        self.assertIn("[ΔE]", txt)                  # Aufloesung fehlt -> Platzhalter
        md = report.report_markdown(rep)
        self.assertIn("Methods-Textbaustein", md)


if __name__ == "__main__":
    unittest.main()
