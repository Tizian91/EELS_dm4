"""Pipeline-Tests mit echten Sample-Daten (langsam; FAST=1 überspringt sie)."""

import json
import os
import shutil
import tempfile
import unittest

import numpy as np

from . import _base
from ._base import FAST, have_sample, prepared_session

from eels_app.core import quantification as q
from eels_app.core import plasmon as pl
from eels_app.core import inspect as insp
from eels_app.core.session import EELSSession


@unittest.skipIf(FAST, "langsam (FAST=1)")
@unittest.skipUnless(have_sample(), "Sample-Daten fehlen")
class TestPreprocessing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sess = prepared_session()

    def test_zlp_aligned(self):
        self.assertTrue(self.sess.zlp_aligned)
        self.assertIsNotNone(self.sess.signal_zlp)

    def test_thickness(self):
        from eels_app.core import preprocessing as pp
        pp.estimate_thickness(self.sess, mean_free_path=120.0, density=5.06)
        self.assertIn("t_lambda_mean", self.sess.results)
        self.assertIn("t_mean_nm", self.sess.results)
        self.assertGreater(self.sess.results["t_mean_nm"], 0)


@unittest.skipIf(FAST, "langsam (FAST=1)")
@unittest.skipUnless(have_sample(), "Sample-Daten fehlen")
class TestQuantification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sess = prepared_session()
        q.build_model(cls.sess, ["N", "Mo", "S"], gos="dft",
                      fit_ranges=[[150.0, 520.0]], fine_structure=False)
        # ganze Mini-Karte fitten
        for _ in cls.sess.model.axes_manager:
            cls.sess.model.smart_fit()

    def test_multiple_ranges_union(self):
        s = prepared_session()
        s.signal_hl.add_elements(("N",))  # sicherstellen, dass Achse steht
        m = s.signal_hl.create_model(low_loss=s.signal_ll, GOS="dft")
        axis = s.signal_hl.axes_manager.signal_axes[0].axis
        m.set_signal_range(400.0, 500.0)
        m.add_signal_range(600.0, 680.0)
        exp = int(np.sum((axis >= 400) & (axis <= 500))) + \
            int(np.sum((axis >= 600) & (axis <= 680)))
        self.assertLessEqual(abs(int(m._channel_switches.sum()) - exp), 3)

    def test_at_percent_sums_100(self):
        maps = q.compute_maps(self.sess, as_atomic_percent=True)
        total = sum(np.nanmean(m.data) for m in maps.values())
        self.assertAlmostEqual(total, 100.0, delta=0.5)

    def test_intensity_maps_exist(self):
        maps = q.compute_maps(self.sess, as_atomic_percent=False)
        self.assertTrue(set(maps.keys()) >= {"N", "Mo", "S"})

    def test_model_curve_at_single_pixel(self):
        # Einzelpixel-Auswertung (Inspektor): volle Achsenlaenge, im Fit-Bereich
        # endliche Werte, keine Ganzkarten-Auswertung noetig.
        curve = insp.model_curve_at(self.sess, 0, 0)
        self.assertIsNotNone(curve)
        axis = self.sess.signal_hl.axes_manager.signal_axes[0].axis
        self.assertEqual(curve.data.shape[-1], axis.shape[0])
        in_range = (axis >= 150.0) & (axis <= 520.0)
        self.assertTrue(np.isfinite(curve.data[in_range]).any())

    def test_pixel_spectra_includes_model(self):
        labels = [lbl for _, lbl in insp.pixel_spectra(self.sess, 0, 0)]
        self.assertTrue(any(l.startswith("Modell") for l in labels))
        self.assertTrue(any(l.startswith("HL") for l in labels))

    def test_background_curve(self):
        # Untergrund (PowerLaw) am Pixel: Spanne des Fitbereichs, darunter NaN,
        # positiv und unterhalb des vollen Modells (Kanten kommen obendrauf).
        bg = insp.background_curve_at(self.sess, 0, 0)
        mdl = insp.model_curve_at(self.sess, 0, 0)
        self.assertIsNotNone(bg)
        axis = self.sess.signal_hl.axes_manager.signal_axes[0].axis
        self.assertEqual(bg.data.shape[-1], axis.shape[0])
        self.assertTrue(np.all(np.isnan(bg.data[axis < 149.0])))
        ok = np.isfinite(bg.data) & np.isfinite(mdl.data)
        self.assertTrue(ok.any())
        self.assertTrue(np.all(bg.data[ok] > 0))
        self.assertTrue(np.all(bg.data[ok] <= mdl.data[ok] * 1.001 + 1e-9))
        labels = [l for _, l in insp.pixel_spectra(self.sess, 0, 0,
                                                    include_background=True)]
        self.assertIn("Untergrund [0,0]", labels)
        rb = insp.roi_mean_background(self.sess, 0, 0, 5, 1)
        self.assertIsNotNone(rb)
        self.assertTrue(np.isfinite(rb.data).any())

    def test_roi_fit_and_elnes_with_background(self):
        res = q.fit_roi(self.sess, 0, 0, 5, 1, ["Mo", "S"], gos="dft",
                        fit_ranges=[[150.0, 420.0]], with_background=True)
        self.assertEqual(len(res), 5)
        hl, mdl, bg = res[2], res[3], res[4]
        self.assertIsNotNone(bg)
        self.assertEqual(bg.data.shape, mdl.data.shape)
        for method in q.ELNES_METHODS:
            net, _, _, ex = q.roi_net_edge(
                self.sess, 0, 0, 5, 1, ["N", "Mo", "S"], "N", net_method=method,
                gos="dft", fit_ranges=[[150.0, 420.0]], with_background=True)
            ok = np.isfinite(net.data)
            # Netto = Daten - Abgezogenes (exakt die gezeigten Kurven)
            np.testing.assert_allclose(
                net.data[ok], (ex["data"].data - ex["subtracted"].data)[ok])
            if method == "model":
                self.assertIsNotNone(ex["background"])
            else:
                self.assertIsNone(ex["background"])

    def test_roi_fit(self):
        # ROI = ganze Mini-Karte: gemitteltes Spektrum fitten -> at% ~ wie Karte.
        comp, comp_std, hl, mdl = q.fit_roi(self.sess, 0, 0, 5, 1, ["Mo", "S"],
                                            gos="dft", fit_ranges=[[150.0, 420.0]])
        self.assertEqual(set(comp), {"Mo", "S"})
        self.assertAlmostEqual(sum(comp.values()), 100.0, delta=0.5)
        self.assertEqual(hl.data.ndim, 1)              # ein Spektrum
        self.assertEqual(mdl.data.shape, hl.data.shape)
        self.assertGreater(comp["S"], comp["Mo"])       # S:Mo > 1
        # Unsicherheit vorhanden, endlich und nicht-negativ
        self.assertEqual(set(comp_std), {"Mo", "S"})
        for v in comp_std.values():
            self.assertTrue(np.isfinite(v) and v >= 0)

    def test_roi_maps_fit(self):
        roi, loc = q.fit_roi_maps(self.sess, 1, 0, 4, 1, ["Mo", "S"], gos="dft",
                                  fit_ranges=[[150.0, 420.0]], fine_structure=False)
        self.assertIsNotNone(roi.model)
        self.assertEqual(len(loc), 4)
        maps = q.compute_maps(roi, as_atomic_percent=True)
        self.assertEqual(set(maps), {"Mo", "S"})
        # ROI-Karte hat Ausschnitts-Groesse (ny, nx) des 4x2-Crops
        self.assertEqual(list(maps.values())[0].data.shape, (2, 4))

    def test_roi_model_includes_background(self):
        # HyperSpy-2.4-Fehler: as_signal ueberschrieb den PowerLaw-Untergrund mit
        # den Kanten -> Modell vor der S-Kante ~0 statt ~Daten.
        _, _, hl, mdl = q.fit_roi(self.sess, 0, 0, 5, 1, ["Mo", "S"],
                                  gos="dft", fit_ranges=[[150.0, 420.0]])
        axis = hl.axes_manager.signal_axes[0].axis
        pre = (axis >= 150.0) & (axis <= 160.0)
        ratio = np.nanmean(mdl.data[pre]) / np.nanmean(hl.data[pre])
        self.assertAlmostEqual(ratio, 1.0, delta=0.2)

    def test_roi_net_edge(self):
        net, comp, comp_std = q.roi_net_edge(
            self.sess, 0, 0, 5, 1, ["N", "Mo", "S"], "N",
            gos="dft", fit_ranges=[[150.0, 420.0]])
        self.assertEqual(net.data.ndim, 1)               # ein Spektrum
        self.assertEqual(set(comp), {"N", "Mo", "S"})
        # Netto-S: vor der Kante (150-160 eV) ~0 statt Rohdaten-Niveau
        hl = q.roi_mean_spectrum(self.sess.signal_hl, 0, 0, 5, 1)
        axis = hl.axes_manager.signal_axes[0].axis
        pre = (axis >= 150.0) & (axis <= 160.0)
        level = np.nanmean(hl.data[pre])
        for method in q.ELNES_METHODS:
            net, _, _ = q.roi_net_edge(
                self.sess, 0, 0, 5, 1, ["Mo", "S"], "S", net_method=method,
                gos="dft", fit_ranges=[[150.0, 420.0]])
            self.assertLess(abs(np.nanmean(net.data[pre])), 0.15 * level,
                            msg=method)
        # Element nicht im Modell / unbekannte Methode -> Fehler
        with self.assertRaises(ValueError):
            q.roi_net_edge(self.sess, 0, 0, 5, 1, ["Mo"], "N", gos="dft")
        with self.assertRaises(ValueError):
            q.roi_net_edge(self.sess, 0, 0, 5, 1, ["Mo", "S"], "S",
                           net_method="xyz", gos="dft")

    def test_report_and_summary_files(self):
        # Zusammenfassung aus Zustand + Protokoll; beim Speichern summary.md +
        # processing.json; Protokoll/manuelle Angaben ueberstehen das Laden.
        from eels_app.core import report
        rep = report.build_report(self.sess)
        self.assertTrue(rep["models"])
        m = rep["models"][0]
        self.assertTrue(m["low_loss_convolution"])
        self.assertIn("PowerLaw", m["background"])
        self.assertIn("build_model", [r["step"] for r in rep["processing_log"]])
        txt = report.methods_text(rep)
        self.assertIn("convolved with the low-loss spectrum", txt)
        self.sess.manual_metadata = {"beam_current": "150 pA"}
        tmp = tempfile.mkdtemp()
        try:
            out = self.sess.save(os.path.join(tmp, "s"))
            self.assertTrue(os.path.exists(os.path.join(out, "summary.md")))
            self.assertTrue(os.path.exists(os.path.join(out, "processing.json")))
            s2 = EELSSession.load(out)
            self.assertEqual(s2.manual_metadata, {"beam_current": "150 pA"})
            self.assertEqual(len(s2.processing), len(self.sess.processing))
            # Nach dem Laden sind Metadaten/Parameter teils numpy -> Bericht
            # muss trotzdem gehen (Regression: „truth value of an empty array“).
            rep2 = report.build_report(s2)
            self.assertTrue(rep2["models"])
            json.dumps(rep2, default=report._json_default)
        finally:
            self.sess.manual_metadata = {}
            shutil.rmtree(tmp, ignore_errors=True)

    def test_roi_persist(self):
        """Alte Session (eine ROI-Karte in roi_session, Ordner roi/) wird beim
        Laden als benannte ROI „ROI 1" in roi_maps uebernommen und uebersteht
        danach Speichern/Laden im neuen Format (roi_maps/<id>/)."""
        from eels_app.core import rois

        roi, loc = q.fit_roi_maps(self.sess, 1, 0, 4, 1, ["Mo", "S"], gos="dft",
                                  fit_ranges=[[150.0, 420.0]])
        holder = EELSSession()
        holder.roi_session = roi        # altes Format
        holder.roi_location = loc
        tmp = tempfile.mkdtemp()
        try:
            folder = holder.save(os.path.join(tmp, "sess"))
            self.assertTrue(os.path.isdir(os.path.join(folder, "roi")))

            def check(s):
                self.assertIsNone(s.roi_session)          # migriert
                self.assertEqual(rois.names(s), ["ROI 1"])
                self.assertEqual(rois.rect(rois.get(s, "ROI 1")), (1, 0, 4, 1))
                msess, mloc = rois.get_map(s, "ROI 1", rois.LEGACY_MAP_MODEL)
                self.assertIsNotNone(msess)
                self.assertIsNotNone(msess.model)         # eingebettetes Modell
                self.assertEqual(list(mloc), [1, 0, 5, 2])
                maps = q.compute_maps(msess, as_atomic_percent=True)
                self.assertEqual(set(maps), {"Mo", "S"})

            s2 = EELSSession.load(folder)
            check(s2)

            # Erneut speichern: neues Format, alter Ordner roi/ verschwindet
            folder2 = s2.save(os.path.join(tmp, "sess"))
            self.assertFalse(os.path.isdir(os.path.join(folder2, "roi")))
            self.assertTrue(os.path.isdir(os.path.join(folder2, "roi_maps")))
            check(EELSSession.load(folder2))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_uncertainty_maps(self):
        maps = q.compute_maps(self.sess, uncertainty=True)
        self.assertTrue(set(maps.keys()) >= {"N", "Mo", "S"})
        for m in maps.values():
            d = np.asarray(m.data)
            self.assertTrue(np.all(d[np.isfinite(d)] >= 0))   # σ >= 0

    def test_calibration_end_to_end(self):
        # k an dieser Karte bestimmen -> auf die mittleren Intensitaeten
        # angewandt reproduziert es die Referenz-Zusammensetzung.
        ref = {"Mo": 38.0, "S": 62.0}
        I = q.mean_element_intensities(self.sess)
        self.assertIn("Mo", I)
        self.assertIn("S", I)
        k = q.calibration_factors(I, ref)
        w = {el: k[el] * I[el] for el in ("Mo", "S")}
        tot = sum(w.values())
        self.assertAlmostEqual(100 * w["Mo"] / tot, 38.0, delta=0.5)
        self.assertAlmostEqual(100 * w["S"] / tot, 62.0, delta=0.5)
        # at%-Karten lassen sich mit k berechnen; N ohne Referenz bleibt drin
        # (implizit k=1) - so verhaelt sich der Transfer N0->N50.
        maps = q.atomic_percent_maps(self.sess, k_factors=k)
        self.assertTrue({"Mo", "S", "N"} <= set(maps))


@unittest.skipIf(FAST, "langsam (FAST=1)")
@unittest.skipUnless(have_sample(), "Sample-Daten fehlen")
class TestPlasmon(unittest.TestCase):
    def test_plasmon_fit(self):
        s = prepared_session(deconv=True)
        pl.fit_plasmon(s, fit_range=[15.0, 35.0], start_pos=23.5,
                       ed_constant=0.2885, whole_map=True)
        self.assertIsNotNone(s.plasmon_energy)
        ep = s.results["avg_plasmon_energy"]
        self.assertTrue(10 < ep < 40, f"E_p unplausibel: {ep}")
        # Elektronendichte skaliert mit Konstante
        old = s.results["electron_density_mean"]
        pl.recompute_electron_density(s, 0.3)
        self.assertNotAlmostEqual(old, s.results["electron_density_mean"])


@unittest.skipIf(FAST, "langsam (FAST=1)")
@unittest.skipUnless(have_sample(), "Sample-Daten fehlen")
class TestSessionRoundtrip(unittest.TestCase):
    def test_save_load_with_model(self):
        s = prepared_session()
        q.build_model(s, ["N", "Mo", "S"], gos="dft",
                      fit_ranges=[[150.0, 520.0]], fine_structure=False)
        for _ in s.model.axes_manager:
            s.model.smart_fit()
        q.compute_maps(s, as_atomic_percent=True)
        s.mean_free_path = 120.0
        s.quant_params = {"gos": "dft", "explicit": False}

        tmp = tempfile.mkdtemp()
        try:
            folder = os.path.join(tmp, "sess")
            s.save(folder)
            s2 = EELSSession.load(folder)
            self.assertIsNotNone(s2.signal_hl)
            self.assertEqual(s2.mean_free_path, 120.0)
            self.assertEqual(s2.quant_params.get("gos"), "dft")
            self.assertTrue(set(s2.maps.keys()) >= {"N", "Mo", "S"})
            # Modell wiederhergestellt -> Karten ohne Neu-Fit
            self.assertIsNotNone(s2.model)
            maps = q.compute_maps(s2, as_atomic_percent=True)
            self.assertTrue(len(maps) >= 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
