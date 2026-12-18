"""Verhaeltniskarten (core/ratios.py): Rechnung, Maske, Glaetten, Normierung,
Homogenitaets-Kennzahl, Festhalten, Status, Persistenz, Referenz aus einer
anderen Session."""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base  # noqa: F401
from ._base import qapp

import hyperspy.api as hs

from eels_app.core import quantification as q
from eels_app.core import ratios
from eels_app.core import rois
from eels_app.core.session import EELSSession


class _FakeModel:
    """Gefittetes Modell: feste Intensitaets- und std-Karten."""

    def __init__(self, std=None, **maps):
        self.im = {el: np.asarray(v, dtype=float) for el, v in maps.items()}
        self.std = {el: np.asarray(v, dtype=float) for el, v in (std or {}).items()}


def _fake_intensities(model):
    out = {}
    for el, a in model.im.items():
        s = hs.signals.Signal2D(a.copy())
        s.metadata.General.title = f"{el} Intensitaet"
        out[el] = s
    return out


def _fake_stds(model):
    return dict(model.std)


def _session(N=None, Mo=None, std=None):
    s = hs.signals.Signal1D(np.ones((4, 5, 16)))      # ny=4, nx=5
    s.set_signal_type("EELS")
    sess = EELSSession("N50")
    sess.signal_hl = s
    full = np.ones((4, 5))
    sess.add_model("MoN").model = _FakeModel(
        std=std, Mo=full * 10 if Mo is None else Mo, N=full * 4 if N is None else N)
    sess.add_model("MoS").model = _FakeModel(Mo=full * 8, S=full * 12)
    return sess


def _recipe(**kw):
    r = dict(model="MoN", numerator="N", denominator="Mo")
    r.update(kw)
    return ratios.default_recipe(**r)


class _Patched(unittest.TestCase):
    def setUp(self):
        for name, fn in (("_intensity_maps_from_model", _fake_intensities),
                         ("_intensity_std_maps_from_model", _fake_stds)):
            p = mock.patch.object(q, name, fn)
            p.start()
            self.addCleanup(p.stop)


class TestArrays(unittest.TestCase):
    def test_sum_ratio_not_mean_of_ratios(self):
        Z = np.array([[1.0, 9.0]])
        N = np.array([[1.0, 3.0]])
        a = ratios.ratio_arrays(Z, N, min_den_frac=0)
        np.testing.assert_allclose(a["ratio"], [[1.0, 3.0]])
        self.assertAlmostEqual(a["sum_ratio"], 10 / 4)

    def test_threshold_and_keep(self):
        Z = np.ones((2, 3))
        N = np.array([[10.0, 10.0, 0.5], [10.0, 10.0, 10.0]])
        keep = np.ones((2, 3), bool)
        keep[1, 0] = False
        a = ratios.ratio_arrays(Z, N, keep=keep, min_den_frac=0.1)
        self.assertEqual(a["n_kept"], 5)
        self.assertEqual(a["n_below"], 1)
        self.assertTrue(np.isnan(a["ratio"][0, 2]))
        self.assertTrue(np.isnan(a["ratio"][1, 0]))
        self.assertEqual(int(a["valid"].sum()), 4)

    def test_noise_homogeneous_and_smoothing(self):
        rng = np.random.default_rng(0)
        Z = 4 + rng.normal(0, 0.4, (40, 40))
        N = np.full((40, 40), 10.0)
        sZ = np.full((40, 40), 0.4)
        sN = np.zeros((40, 40))
        a1 = ratios.ratio_arrays(Z, N, sZ, sN, min_den_frac=0)
        a3 = ratios.ratio_arrays(Z, N, sZ, sN, min_den_frac=0, smooth=3)
        s1 = ratios.ratio_stats(a1["ratio"], a1["ratio_raw"], a1["rel_sigma"])
        s3 = ratios.ratio_stats(a3["ratio"], a3["ratio_raw"], a3["rel_sigma"])
        # Pixelrauschen aus Nachbarn ≈ wahres Rauschen 0.1; Fit-σ ebenso
        self.assertAlmostEqual(s1["noise_cv"], 0.1, delta=0.01)
        self.assertAlmostEqual(s1["expected_cv"], 0.1, delta=0.005)
        self.assertLess(s1["homogeneity"], ratios.HOMOGENEOUS_MAX)
        self.assertIn("homogen", ratios.homogeneity_text(s1))
        # Glaetten beruhigt die Karte, aendert die Homogenitaets-Aussage nicht
        self.assertLess(s3["robust_cv"], s1["robust_cv"] / 2)
        self.assertAlmostEqual(s3["homogeneity"], s1["homogeneity"])

    def test_gradient_not_homogeneous(self):
        rng = np.random.default_rng(1)
        Z = np.tile(np.linspace(2, 6, 40), (40, 1)) + rng.normal(0, 0.1, (40, 40))
        N = np.full((40, 40), 10.0)
        a = ratios.ratio_arrays(Z, N, min_den_frac=0)
        st = ratios.ratio_stats(a["ratio"], a["ratio_raw"])
        self.assertGreater(st["homogeneity"], 3)
        self.assertIn("Variation", ratios.homogeneity_text(st))
        self.assertTrue(np.isnan(st["expected_cv"]))

    def test_noise_one_direction_gradient(self):
        # Gradient nur in x: Rauschen darf dadurch nicht ueberschaetzt werden
        rng = np.random.default_rng(2)
        Z = np.tile(np.linspace(2, 8, 60), (60, 1)) + rng.normal(0, 0.05, (60, 60))
        r = Z / 10.0
        true = 0.05 / 10 / np.median(r)
        self.assertAlmostEqual(ratios.neighbor_noise_cv(r), true, delta=0.15 * true)

    def test_scales_white_noise_stays_homogeneous(self):
        rng = np.random.default_rng(3)
        Z = 4 + rng.normal(0, 0.4, (96, 96))
        N = 10 + rng.normal(0, 0.5, (96, 96))
        rows = ratios.scale_analysis(Z, N, np.ones((96, 96), bool))
        self.assertEqual([r["bin"] for r in rows], [1, 2, 4, 8])
        for r in rows:
            self.assertLess(r["homogeneity"], ratios.HOMOGENEOUS_MAX, r)
        # Block-Rauschen folgt der Erwartung fuer weisses Rauschen (1/b)
        r8 = rows[-1]
        self.assertAlmostEqual(r8["noise_cv"], r8["white_noise_cv"],
                               delta=0.35 * r8["white_noise_cv"])
        self.assertIn("allen geprüften Skalen", ratios.scale_verdict(rows))

    def test_scales_reveal_structure(self):
        # Domänen (Periode 32 px, ±3 %) unter starkem Pixelrauschen (10 %):
        # bei 1x1 kaum sichtbar, mit Binning deutlich
        rng = np.random.default_rng(4)
        y, x = np.mgrid[0:96, 0:96]
        Z = 4 * (1 + 0.03 * np.sign(np.sin(2 * np.pi * x / 32) * np.sin(2 * np.pi * y / 32)))
        Z = Z + rng.normal(0, 0.4, Z.shape)
        N = np.full(Z.shape, 10.0)
        rows = ratios.scale_analysis(Z, N, np.ones(Z.shape, bool))
        h = {r["bin"]: r["homogeneity"] for r in rows}
        self.assertLess(h[1], ratios.HOMOGENEOUS_MAX)
        self.assertGreater(h[8], 2.0)
        v = ratios.scale_verdict(rows)
        self.assertIn("Variation ab", v)
        self.assertIn("steigt mit dem Binning", v)

    def test_scales_blocks_need_all_pixels_and_enough_blocks(self):
        Z = np.full((16, 16), 4.0) + np.random.default_rng(5).normal(0, 0.1, (16, 16))
        N = np.full((16, 16), 10.0)
        valid = np.ones((16, 16), bool)
        valid[0, 0] = False
        rows = {r["bin"]: r for r in ratios.scale_analysis(
            Z, N, valid, pixel=(2.0, "nm"))}
        self.assertEqual(rows[2]["blocks"], 63)          # 64 - der angebrochene
        self.assertEqual(rows[2]["size"], 4.0)
        self.assertTrue(rows[8]["too_few"])               # 3 volle Bloecke
        self.assertIn("4×4 (8 nm)", ratios.scales_text(list(rows.values())))
        self.assertEqual(ratios._scale_name({"bin": 2, "size": 0.00874, "units": "µm"}),
                         "2×2 (8.74 nm)")

    def test_k_ratio(self):
        a = ratios.ratio_arrays(np.ones((2, 2)), np.full((2, 2), 2.0),
                                min_den_frac=0, k_ratio=1.5)
        self.assertAlmostEqual(a["sum_ratio"], 0.75)
        np.testing.assert_allclose(a["ratio"], 0.75)


class TestCompute(_Patched):
    def test_whole_map_and_norms(self):
        s = _session()
        res = ratios.compute(s, _recipe())
        self.assertAlmostEqual(res["sum_ratio"], 0.4)
        self.assertIsNone(res["normalized"])
        self.assertEqual(list(res["maps"]), ["N/Mo"])
        self.assertEqual(res["basis"], "intensity")
        self.assertEqual([r["bin"] for r in res["stats"]["scales"]], [1, 2, 4])
        self.assertTrue(all(r.get("too_few") for r in res["stats"]["scales"][1:]))
        res = ratios.compute(s, _recipe(norm="self"))
        np.testing.assert_allclose(res["normalized"].data, 1.0)
        res = ratios.compute(s, _recipe(norm="factor", factor=0.8))
        np.testing.assert_allclose(res["normalized"].data, 0.5)
        self.assertEqual(list(res["maps"]), ["N/Mo normiert"])
        with self.assertRaises(ValueError):
            ratios.compute(s, _recipe(norm="factor", factor=None))
        with self.assertRaises(ValueError):
            ratios.compute(s, _recipe(denominator="N"))
        with self.assertRaises(ValueError):    # S nicht im MoN-Modell
            ratios.compute(s, _recipe(numerator="S"))

    def test_exclusion_mask_applies(self):
        s = _session()
        s.excluded_regions = [{"type": "rect", "x0": 0, "y0": 0, "x1": 1, "y1": 3}]
        s.exclusion_enabled = True
        res = ratios.compute(s, _recipe())
        self.assertEqual(res["n_kept"], 4 * 5 - 2 * 4)
        self.assertTrue(np.isnan(res["ratio"].data[:, :2]).all())

    def test_k_factors_and_elements(self):
        s = _session()
        s.get_model_instance("MoN").quant_params["calibration"] = {
            "enabled": True, "k_factors": {"N": 2.0, "Mo": 1.0}}
        self.assertEqual(sorted(ratios.model_elements(s, None, "MoN")), ["Mo", "N"])
        self.assertAlmostEqual(ratios.compute(s, _recipe(use_k=True))["sum_ratio"], 0.8)
        self.assertAlmostEqual(ratios.compute(s, _recipe())["sum_ratio"], 0.4)

    def test_fallback_stored_at_percent(self):
        s = _session()
        mi = s.get_model_instance("MoN")
        mi.model = None
        mi.maps = {"N": hs.signals.Signal2D(np.full((4, 5), 20.0)),
                   "Mo": hs.signals.Signal2D(np.full((4, 5), 80.0))}
        res = ratios.compute(s, _recipe())
        self.assertEqual(res["basis"], "at%")
        self.assertAlmostEqual(res["sum_ratio"], 0.25)
        self.assertTrue(res["warnings"])

    def test_roi_pixel_map(self):
        s = _session()
        rois.add(s, "R", 1, 0, 3, 1)
        ms = EELSSession("roi")
        sub = np.ones((2, 3))
        ms.add_model("roi").model = _FakeModel(Mo=5 * sub, N=sub)
        rois.store_map(s, "R", "MoN", ms, (1, 0, 4, 2), record=False)
        self.assertEqual(ratios.available_models(s, "R"), ["MoN"])
        res = ratios.compute(s, _recipe(roi="R"))
        self.assertEqual(res["ratio"].data.shape, (2, 3))
        self.assertAlmostEqual(res["sum_ratio"], 0.2)
        self.assertEqual(tuple(res["loc"]), (1, 0, 4, 2))


class TestHeld(_Patched):
    def test_hold_replace_status_rename(self):
        s = _session()
        r = _recipe(norm="factor", factor=0.5,
                    factor_source={"session": "N50", "value": 0.5})
        e = ratios.hold(s, r, ratios.compute(s, r))
        self.assertEqual(e["id"], "r1")
        self.assertIn("MoN: N/Mo", e["label"])
        self.assertEqual(ratios.status(s, e)[0], "ok")
        self.assertTrue(any(p["step"] == "ratio_hold" for p in s.processing))
        rec = [p for p in s.processing if p["step"] == "ratio_hold"][-1]["params"]
        self.assertEqual(rec["normalization_value"], 0.5)
        self.assertEqual(rec["normalization_source"], "N50")
        # neuer Referenzwert ersetzt denselben Eintrag
        e["label"] = "Mein N/Mo"
        r2 = dict(r, factor=0.4)
        e2 = ratios.hold(s, r2, ratios.compute(s, r2))
        self.assertEqual(len(ratios.entries(s)), 1)
        self.assertEqual(e2["label"], "Mein N/Mo")
        np.testing.assert_allclose(ratios.maps_of(e2)["N/Mo normiert"].data, 1.0)
        # andere Normierungsart -> eigener Eintrag
        ratios.hold(s, _recipe(), ratios.compute(s, _recipe()))
        self.assertEqual(len(ratios.entries(s)), 2)
        self.assertEqual(len(ratios.entries_for(s, None)), 2)
        # Neu-Fit -> veraltet; Umbenennen zieht mit
        s.get_model_instance("MoN").model.im["N"] *= 2
        self.assertEqual(ratios.status(s, e2)[0], "stale")
        s.rename_model("MoN", "Nitrid")
        self.assertEqual(e2["recipe"]["model"], "Nitrid")
        self.assertIn("Nitrid", e2["stamps"])
        s.remove_model("Nitrid")
        self.assertEqual(ratios.status(s, e2)[0], "missing")

    def test_save_load_csv_and_reference(self):
        s = _session()
        r = _recipe(norm="self")
        ratios.hold(s, r, ratios.compute(s, r))
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        s.save(d)
        self.assertTrue(os.path.exists(os.path.join(d, ratios.RATIOS_FILE)))
        s2 = EELSSession.load(d)
        e = ratios.entries(s2)[0]
        self.assertEqual(e["recipe"]["norm"], "self")
        self.assertIn("normalized", e["_maps"])
        np.testing.assert_allclose(e["_maps"]["ratio"].data, 0.4)
        path = os.path.join(d, "r.csv")
        self.assertEqual(ratios.write_csv(s, ratios.entries(s), path), 1)
        with open(path, encoding="utf-8-sig") as f:
            txt = f.read()
        self.assertIn("N/Mo", txt)
        self.assertIn("0,4", txt)
        # Referenz aus dem Ordner lesen (ohne Signale)
        refs = ratios.read_references(d)
        self.assertEqual(len(refs), 1)
        self.assertAlmostEqual(refs[0]["value"], 0.4)
        self.assertEqual(refs[0]["session"], "N50")
        self.assertEqual(refs[0]["numerator"], "N")
        self.assertFalse(ratios.reference_warnings(refs[0], _recipe()))
        self.assertTrue(ratios.reference_warnings(
            refs[0], ratios.default_recipe(numerator="S", denominator="Mo")))
        # leere Liste raeumt auf
        s.ratios = []
        ratios.save(s, d)
        self.assertFalse(os.path.exists(os.path.join(d, ratios.RATIOS_FILE)))
        self.assertFalse(os.path.isdir(os.path.join(d, ratios.RATIOS_DIR)))

    def test_roi_rename_follows(self):
        s = _session()
        rois.add(s, "R", 1, 0, 3, 1)
        ms = EELSSession("roi")
        ms.add_model("roi").model = _FakeModel(Mo=np.ones((2, 3)), N=np.ones((2, 3)))
        rois.store_map(s, "R", "MoN", ms, (1, 0, 4, 2), record=False)
        r = _recipe(roi="R")
        e = ratios.hold(s, r, ratios.compute(s, r))
        rois.rename(s, "R", "Pore")
        self.assertEqual(e["recipe"]["roi"], "Pore")
        self.assertIn("ROI Pore", e["label"])
        self.assertEqual(ratios.status(s, e)[0], "ok")


def _run_sync(fn, done, *_a, **_kw):
    done(fn())


class TestRatioPanelGui(_Patched):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_whole_map_preview_hold_apply(self):
        from eels_app.ui.ratio_panel import RatioPanel
        s = _session(N=np.tile(np.linspace(2, 6, 5), (4, 1)))
        p = RatioPanel(lambda: s, _run_sync, lambda m: None)
        p.refresh()
        self.assertEqual([p.model_combo.itemText(i) for i in range(p.model_combo.count())],
                         ["MoN", "MoS"])
        p.model_combo.setCurrentText("MoN")
        self.assertEqual(p.den_combo.currentText(), "Mo")
        self.assertEqual(p.num_combo.currentText(), "N")
        p.rb_factor.setChecked(True)
        p._update_norm_widgets()
        p.spin_factor.setValue(0.4)
        p.ed_origin.setText("N50 ganze Karte")
        p.compute()
        self.assertTrue(p.btn_hold.isEnabled())
        self.assertIn("ΣN/ΣMo = 0.4", p.lbl_info.text())
        self.assertEqual(list(p.panel._maps), ["N/Mo normiert"])
        p._hold()
        self.assertEqual(p.table.rowCount(), 1)
        self.assertIn("aktuell", p.table.item(0, 7).text())
        e = ratios.entries(s)[0]
        self.assertEqual(e["recipe"]["factor_source"], {"text": "N50 ganze Karte"})
        # Name editieren, Rezept zuruecksetzen und wieder uebernehmen
        p.table.item(0, 0).setText("N/Mo vs N50")
        self.assertEqual(e["label"], "N/Mo vs N50")
        p.rb_none.setChecked(True)
        p.model_combo.setCurrentText("MoS")
        p.table.selectRow(0)
        p._apply_selected()
        self.assertEqual(p.model_combo.currentText(), "MoN")
        self.assertTrue(p.rb_factor.isChecked())
        self.assertAlmostEqual(p.spin_factor.value(), 0.4)
        self.assertEqual(p.ed_origin.text(), "N50 ganze Karte")
        # Neu-Fit -> veraltet; neu berechnen behaelt den Namen
        s.get_model_instance("MoN").model.im["N"] *= 2
        p.refresh_list()
        self.assertIn("veraltet", p.table.item(0, 7).text())
        p.table.selectRow(0)
        p._recompute_selected()
        self.assertEqual(ratios.entries(s)[0]["label"], "N/Mo vs N50")
        self.assertIn("aktuell", p.table.item(0, 7).text())
        # feste Skala landet in der Spec (Figuren-Editor/Overlay)
        p.panel.set_fixed_limits(0.5, 1.5)
        self.assertEqual(p.panel.canvas.current_spec()["fixed_limits"], (0.5, 1.5))

    def test_roi_mode_and_tabs(self):
        from eels_app.ui.ratio_panel import RatioPanel
        from eels_app.ui.roi_tab import RoiTab
        from eels_app.ui.quant_tab import QuantTab
        s = _session()
        rois.add(s, "R", 1, 0, 3, 1)
        ms = EELSSession("roi")
        ms.add_model("roi").model = _FakeModel(Mo=5 * np.ones((2, 3)), N=np.ones((2, 3)))
        rois.store_map(s, "R", "MoN", ms, (1, 0, 4, 2), record=False)
        p = RatioPanel(lambda: s, _run_sync, lambda m: None, roi_mode=True)
        p.refresh()
        p.set_roi("R")
        self.assertEqual(p.roi_combo.currentText(), "R")
        self.assertEqual(p.model_combo.currentText(), "MoN")
        p.compute()
        p._hold()
        self.assertEqual(ratios.entries(s)[0]["recipe"]["roi"], "R")
        self.assertIn("ROI R", p.table.item(0, 1).text())
        # Ganze-Karte-Panel zeigt den ROI-Eintrag nicht
        q_panel = RatioPanel(lambda: s, _run_sync, lambda m: None)
        q_panel.refresh()
        self.assertEqual(q_panel.table.rowCount(), 0)
        # Reiter bauen sich mit dem Unterreiter auf
        rt = RoiTab(s, _run_sync, lambda m: None)
        qt_ = QuantTab(s, _run_sync, lambda m: None)
        self.assertIn("Verhältnisse", [rt.right_tabs.tabText(i)
                                       for i in range(rt.right_tabs.count())])
        self.assertIn("Verhältnisse", [qt_.plot_tabs.tabText(i)
                                       for i in range(qt_.plot_tabs.count())])


class TestReferenceAndReport(_Patched):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_reference_from_other_session_folder(self):
        from eels_app.ui import ratio_panel as rp
        # Referenz-Session N50 mit festgehaltenem N/Mo = 0.4 speichern
        ref = _session()
        ratios.hold(ref, _recipe(), ratios.compute(ref, _recipe()))
        ratios.hold(ref, _recipe(numerator="Mo", denominator="N"),
                    ratios.compute(ref, _recipe(numerator="Mo", denominator="N")))
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ref.save(d)
        # Probe N0: N/Mo = 0.1
        s = _session(N=np.ones((4, 5)))
        s.name = "N0"
        p = rp.RatioPanel(lambda: s, _run_sync, lambda m: None)
        p.refresh()
        p.model_combo.setCurrentText("MoN")
        p.num_combo.setCurrentText("N")
        p.den_combo.setCurrentText("Mo")
        picked = []

        def get_item(_parent, _title, _label, items, *a, **k):
            picked.extend(items)
            return items[0], True       # erste = passende (N/Mo)

        with mock.patch.object(rp.QFileDialog, "getExistingDirectory", return_value=d), \
                mock.patch.object(rp.QInputDialog, "getItem", side_effect=get_item):
            p._load_reference()
        self.assertEqual(len(picked), 2)
        self.assertTrue(picked[0].startswith("N/Mo"))
        self.assertTrue(p.rb_factor.isChecked())
        self.assertAlmostEqual(p.spin_factor.value(), 0.4)
        self.assertIn("N50", p.ed_origin.text())
        p.compute()
        p._hold()
        e = ratios.entries(s)[0]
        np.testing.assert_allclose(ratios.maps_of(e)["N/Mo normiert"].data, 0.25)
        self.assertEqual(e["recipe"]["factor_source"]["session"], "N50")
        rec = [x for x in s.processing if x["step"] == "ratio_hold"][-1]["params"]
        self.assertIn("N50", rec["normalization_source"])
        # Zusammenfassung: Tabelle + Methods-Satz
        from eels_app.core import report
        rep = report.build_report(s)
        self.assertEqual(rep["ratios"][0]["ratio"], "N/Mo")
        md = report.report_markdown(rep)
        self.assertIn("## Verhältniskarten", md)
        self.assertIn("N/Mo", md)
        self.assertIn("normalised to the N/Mo of N50", report.methods_text(rep))
        # Hand-Aenderung des Faktors loest die Herkunft
        p.spin_factor.setValue(0.5)
        self.assertNotIn("session", p.ui_recipe()["factor_source"] or {})

    def test_use_held_entry_as_reference(self):
        s = _session()
        from eels_app.ui.ratio_panel import RatioPanel
        p = RatioPanel(lambda: s, _run_sync, lambda m: None)
        p.refresh()
        p.model_combo.setCurrentText("MoN")
        p.compute()
        p._hold()
        p.table.selectRow(0)
        p._use_as_reference()
        self.assertTrue(p.rb_factor.isChecked())
        self.assertAlmostEqual(p.spin_factor.value(), 0.4)
        self.assertEqual(p.ui_recipe()["factor_source"]["session"], "N50")


class TestThickness(_Patched):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def _arrays(self, dependent: bool):
        rng = np.random.default_rng(7)
        y, x = np.mgrid[0:64, 0:64]
        t = 0.6 + 0.4 * np.sin(2 * np.pi * x / 40) * np.cos(2 * np.pi * y / 50)
        N = np.full((64, 64), 10.0)
        if dependent:
            Z = 4.0 * (1 - 0.3 * (t - 0.6)) + rng.normal(0, 0.05, t.shape)
        else:   # Domänen unabhängig von t
            Z = 4.0 * (1 + 0.05 * np.sign(np.sin(2 * np.pi * (x + y) / 24))) \
                + rng.normal(0, 0.05, t.shape)
        return Z, N, np.ones(t.shape, bool), t

    def test_dependent_ratio_explained_by_thickness(self):
        Z, N, valid, t = self._arrays(True)
        rows = ratios.thickness_scale_analysis(Z, N, valid, t, pixel=(1.0, "nm"))
        self.assertEqual([r["bin"] for r in rows], [1, 2, 4, 8])
        r4 = rows[2]
        self.assertLess(r4["r"], -0.9)
        self.assertGreater(r4["homogeneity"], 3)
        self.assertLess(r4["homogeneity_detrended"], ratios.HOMOGENEOUS_MAX)
        self.assertLess(r4["delta_rel"], 0)
        self.assertGreater(r4["t_homogeneity"], 3)       # Dicke variiert selbst
        v = ratios.thickness_verdict({"label": "t/λ", "scales": rows})
        self.assertIn("dickenabhängig", v)
        self.assertIn("überwiegend", v)
        self.assertIn("homogen", v)

    def test_independent_structure_not_explained(self):
        Z, N, valid, t = self._arrays(False)
        rows = ratios.thickness_scale_analysis(Z, N, valid, t)
        r4 = rows[2]
        self.assertLess(abs(r4["r"]), 0.3)
        self.assertGreater(r4["homogeneity_detrended"], 3)
        self.assertIn("kommt nicht von der Dicke",
                      ratios.thickness_verdict({"scales": rows}))

    def test_blocks_need_valid_thickness(self):
        Z, N, valid, t = self._arrays(True)
        t = t.copy()
        t[0, 0] = np.nan
        r2, t2 = ratios.binned_pair(Z, N, valid, t, 1.0, 2)
        self.assertTrue(np.isnan(r2[0, 0]) and np.isnan(t2[0, 0]))
        self.assertEqual(int(np.isfinite(r2).sum()), 32 * 32 - 1)

    def test_compute_hold_status_csv_report(self):
        s = _session(N=np.tile(np.linspace(2, 6, 5), (4, 1)))
        s.thickness_tlambda = hs.signals.Signal2D(np.tile(np.linspace(0.5, 0.9, 5), (4, 1)))
        res = ratios.compute(s, _recipe())
        th = res["stats"]["thickness"]
        self.assertEqual(th["label"], "t/λ")
        self.assertGreater(th["scales"][0]["r"], 0.99)
        self.assertIsNotNone(res["_arrays"]["t"])
        e = ratios.hold(s, _recipe(), res)
        self.assertNotIn("_arrays", e)
        self.assertEqual(ratios.status(s, e)[0], "ok")
        rec = [p for p in s.processing if p["step"] == "ratio_hold"][-1]["params"]
        self.assertIn("1x1", rec["thickness_r_by_binning"])
        # Dicke neu bestimmt -> veraltet
        s.thickness_tlambda = hs.signals.Signal2D(np.full((4, 5), 0.7))
        code, why = ratios.status(s, e)
        self.assertEqual(code, "stale")
        self.assertIn("Dickenkarte geändert", why)
        # Block-CSV
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "b.csv")
        self.assertEqual(ratios.write_blocks_csv(res["_arrays"], 1, path, "N/Mo"), 20)
        # Zusammenfassung
        from eels_app.core import report
        rep = report.build_report(s)
        self.assertIn("1x1", rep["ratios"][0]["thickness_r_by_binning"])
        md = report.report_markdown(rep)
        self.assertIn("r mit Dicke", md)
        self.assertIn("Dicken-Korrelation", md)
        self.assertIn("thickness map (t/λ)", report.methods_text(rep))

    def test_reference_value_is_base(self):
        """Mit Normierung beziehen sich Trend und Abweichung auf den Referenz-
        wert statt auf den Median; r und Streuung/Rauschen bleiben gleich."""
        Z, N, valid, t = self._arrays(True)
        a0 = {"Z": Z, "N": N, "valid": valid, "t": t, "t_label": "t/λ"}
        d0 = ratios.thickness_blocks(a0, 4)
        ref = 0.2                      # Median des Verhaeltnisses ~0.4
        a1 = dict(a0, norm=ref, norm_mode="factor")
        d1 = ratios.thickness_blocks(a1, 4)
        med = d0["trend"]["median"]
        np.testing.assert_allclose(d1["ratio"], d0["ratio"] / ref)
        self.assertAlmostEqual(d1["trend"]["r"], d0["trend"]["r"])
        self.assertAlmostEqual(d1["trend"]["delta_rel"],
                               d0["trend"]["delta_rel"] * med / ref, places=6)
        np.testing.assert_allclose(d1["deviation"], d0["deviation"] * med / ref,
                                   rtol=1e-6, atol=1e-9)
        rows0 = ratios.thickness_scale_analysis(Z, N, valid, t)
        rows1 = ratios.thickness_scale_analysis(Z, N, valid, t, norm=ref)
        self.assertAlmostEqual(rows1[2]["homogeneity_detrended"],
                               rows0[2]["homogeneity_detrended"])
        self.assertAlmostEqual(rows1[2]["r"], rows0[2]["r"])
        # Bezug Referenz (0.2) statt Median (~0.4) -> Trend etwa doppelt so gross
        self.assertGreater(abs(rows1[2]["delta_rel"]), 1.8 * abs(rows0[2]["delta_rel"]))
        th = {"label": "t/λ", "norm_mode": "factor", "scales": rows1}
        self.assertIn("des Referenzwerts", ratios.thickness_text(th))
        self.assertIn("des Referenzwerts", ratios.thickness_verdict(th))
        self.assertIn("des Medians", ratios.thickness_text({"scales": rows0}))

    def test_compute_passes_reference(self):
        s = _session(N=np.tile(np.linspace(2, 6, 5), (4, 1)))
        s.thickness_tlambda = hs.signals.Signal2D(np.tile(np.linspace(0.5, 0.9, 5), (4, 1)))
        r0 = ratios.compute(s, _recipe())
        r1 = ratios.compute(s, dict(_recipe(), norm="factor", factor=0.5))
        self.assertEqual(r1["_arrays"]["norm"], 0.5)
        self.assertEqual(r1["stats"]["thickness"]["norm_mode"], "factor")
        s0 = r0["stats"]["thickness"]["scales"][0]
        s1 = r1["stats"]["thickness"]["scales"][0]
        b0 = ratios.thickness_blocks(r0["_arrays"], 1)["trend"]["median"]
        self.assertAlmostEqual(s1["delta_rel"], s0["delta_rel"] * b0 / 0.5, places=6)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "b.csv")
        ratios.write_blocks_csv(r1["_arrays"], 1, path, "N/Mo")
        with open(path, encoding="utf-8-sig") as f:
            head = f.read(400)
        self.assertIn("normiert auf 0.5", head)
        self.assertIn("des Referenzwerts", head)

    def test_roi_crops_thickness(self):
        s = _session()
        s.thickness_tlambda = hs.signals.Signal2D(np.arange(20, dtype=float).reshape(4, 5) + 1)
        rois.add(s, "R", 1, 0, 3, 1)
        ms = EELSSession("roi")
        ms.add_model("roi").model = _FakeModel(Mo=5 * np.ones((2, 3)), N=np.ones((2, 3)))
        rois.store_map(s, "R", "MoN", ms, (1, 0, 4, 2), record=False)
        res = ratios.compute(s, _recipe(roi="R"))
        np.testing.assert_allclose(res["_arrays"]["t"], [[2, 3, 4], [7, 8, 9]])

    def test_panel_button_and_dialog(self):
        from eels_app.ui.ratio_panel import RatioPanel
        from eels_app.ui.ratio_thickness_dialog import RatioThicknessDialog
        s = _session(N=np.tile(np.linspace(2, 6, 5), (4, 1)))
        p = RatioPanel(lambda: s, _run_sync, lambda m: None)
        p.refresh()
        p.model_combo.setCurrentText("MoN")
        p.compute()
        self.assertFalse(p.btn_thick.isEnabled())        # noch keine Dicke
        self.assertIn("nicht vorhanden", p.lbl_info.text())
        s.thickness_tlambda = hs.signals.Signal2D(np.tile(np.linspace(0.5, 0.9, 5), (4, 1)))
        p.compute()
        self.assertTrue(p.btn_thick.isEnabled())
        self.assertIn("Korrelation mit der Dicke", p.lbl_info.text())
        p._open_thickness()
        self.assertIsInstance(p._thick_dialog, RatioThicknessDialog)
        self.assertEqual(p._thick_dialog.combo.count(), 1)   # nur 1×1 auswertbar
        # festgehaltener Eintrag: Dialog rechnet das Rezept neu
        p._hold()
        p.table.selectRow(0)
        self.assertIsNone(p._arrays)
        p._open_thickness()
        self.assertIsNotNone(p._thick_dialog.arrays["t"])
        p._thick_dialog.close()


if __name__ == "__main__":
    unittest.main()
