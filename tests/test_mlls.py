"""MLLS-Referenzspektrum (core/mlls.py) - synthetisch, ohne Messdaten."""

import unittest

import numpy as np

from . import _base  # noqa: F401 - Umgebungs-Setup

from eels_app.core import mlls
from eels_app.core import quantification as q


def _shape(ax):
    """Kanten-artige Form: Stufe bei 200 eV + scharfer 'Weisslinien'-Peak."""
    step = 1.0 / (1.0 + np.exp(-(ax - 200.0) / 1.5)) * (200.0 / np.maximum(ax, 1)) ** 2
    peak = 3.0 * np.exp(-0.5 * ((ax - 204.0) / 1.5) ** 2)
    return 100.0 * (step + peak)


def _make(a_map, shift=0.0):
    import exspy.signals as es
    ax = np.arange(130.0, 330.0, 0.5)
    bg = 5e6 * ax ** -2.5
    data = np.array([[bg + a * _shape(ax - shift) for a in row] for row in a_map])
    s = es.EELSSpectrum(data)
    s.axes_manager.signal_axes[0].offset = ax[0]
    s.axes_manager.signal_axes[0].scale = 0.5
    s.axes_manager.signal_axes[0].units = "eV"
    s.set_microscope_parameters(beam_energy=300, convergence_angle=30,
                                collection_angle=40)
    ref = es.EELSSpectrum(_shape(ax))
    ref.axes_manager.signal_axes[0].offset = ax[0]
    ref.axes_manager.signal_axes[0].scale = 0.5
    ref.metadata.set_item("MLLS", {
        "source": "synth", "region": "all", "elements": ["Mo"],
        "intensities": {"Mo": 2.0}, "onsets_eV": {"Mo": 200.0},
        "first_onset_eV": 200.0, "bg_window_eV": [165.0, 195.0],
        "deconvolved": False})
    return s, ref


class TestMLLS(unittest.TestCase):
    def test_info_helpers(self):
        _, ref = _make([[1.0]])
        self.assertEqual(mlls.reference_elements(ref), ["Mo"])
        self.assertIn("synth", mlls.describe(ref))
        self.assertEqual(mlls.reference_info(None), {})

    def test_single_fit_recovers_scale_and_shift(self):
        s, ref = _make([[1.0]], shift=1.0)
        sp = s.inav[0, 0]
        m = sp.create_model(auto_add_edges=False)
        mlls.attach(m, ref, shift_free=True)
        _, shift = mlls.fit_single(m)
        self.assertAlmostEqual(float(m[mlls.COMP_NAME].yscale.value), 1.0, delta=0.05)
        self.assertAlmostEqual(shift, 1.0, delta=0.2)
        vals = mlls.reference_values(m)
        self.assertAlmostEqual(vals["Mo"][0], 2.0, delta=0.1)   # a * I_ref
        # Onset-Fallback fuer die Netto-Kante (Element ohne GOS-Kante)
        self.assertAlmostEqual(q._edge_onset_of(m, "Mo"), 201.0, delta=0.3)

    def test_fixed_shift_is_not_fitted(self):
        s, ref = _make([[1.0]], shift=1.0)
        sp = s.inav[0, 0]
        # fest vorgegeben -> genau dieser Wert, kein Fit
        m = sp.create_model(auto_add_edges=False)
        mlls.attach(m, mlls.with_fixed_shift(ref, 0.5), shift_free=True)
        _, shift = mlls.fit_single(m)
        self.assertAlmostEqual(shift, 0.5, places=6)
        self.assertFalse(m[mlls.COMP_NAME].shift.free)
        self.assertIn("fest +0.50", mlls.describe(mlls.with_fixed_shift(ref, 0.5)))
        # wieder frei -> Fit findet den echten Versatz
        free = mlls.with_fixed_shift(mlls.with_fixed_shift(ref, 0.5), None)
        self.assertIsNone(mlls.fixed_shift(free))
        m2 = sp.create_model(auto_add_edges=False)
        mlls.attach(m2, free, shift_free=True)
        _, shift2 = mlls.fit_single(m2)
        self.assertAlmostEqual(shift2, 1.0, delta=0.2)

    def test_ll_norm_scales_intensity(self):
        """I0-normierte Referenz: I = yscale * I_ref * ll_norm / Σ LL(Pixel)."""
        import exspy.signals as es
        s, ref = _make([[1.0]])
        info = mlls.reference_info(ref)
        info["ll_norm"] = 50.0
        ref.metadata.set_item("MLLS", info)
        sp = s.inav[0, 0]
        ll = es.EELSSpectrum(np.r_[np.zeros(10), 100.0, np.zeros(9)])
        ll.axes_manager.signal_axes[0].offset = -5.0
        ll.axes_manager.signal_axes[0].scale = 0.5
        m = sp.create_model(auto_add_edges=False)
        m.low_loss = ll                      # Σ LL = 100 -> Faktor 0.5
        comp = mlls.attach(m, ref, shift_free=False)
        comp.convolved = False
        comp.yscale.value = 1.0
        self.assertAlmostEqual(mlls.reference_values(m)["Mo"][0], 2.0 * 0.5)
        with self.assertRaises(ValueError):
            mlls.check_low_loss(ref, None)

    def test_map_intensities(self):
        a = [[0.5, 1.0], [1.5, 2.0]]
        s, ref = _make(a)
        m = s.create_model(auto_add_edges=False)
        mlls.attach(m, ref, shift_free=False)
        mlls.init_parameters(m, only_current=False)
        for _ in m.axes_manager:
            mlls.fit_once(m)
        maps = q._intensity_maps_from_model(m)
        np.testing.assert_allclose(maps["Mo"].data, 2.0 * np.array(a), rtol=0.03)


def _gauss(ax, mu, fwhm):
    sig = fwhm / 2.3548
    return np.exp(-0.5 * ((ax - mu) / sig) ** 2)


def _ll_signal(fwhm, plasmon=0.15, scale=0.2, n=400, offset=-10.0, total=1e5):
    import exspy.signals as es
    ax = offset + scale * np.arange(n)
    y = _gauss(ax, 0.0, fwhm) + plasmon * _gauss(ax, 22.0, 6.0)
    s = es.EELSSpectrum(total * y / y.sum())
    s.axes_manager.signal_axes[0].offset = offset
    s.axes_manager.signal_axes[0].scale = scale
    return s


class TestCrossConvolution(unittest.TestCase):
    """Kreuzfaltung (Skript-Auswertung N0/N50: xconv.py, hier ohne Achsenfehler)."""

    def test_convolve_identity_and_centre(self):
        rng = np.random.default_rng(0)
        d = rng.random((3, 200))
        np.testing.assert_allclose(mlls.convolve_energy(d, np.array([1.0]), 0), d)
        # symmetrischer Kern um 0 eV: Peak bleibt an seiner Stelle
        x = np.zeros(200)
        x[100] = 1.0
        k = np.array([0.25, 0.5, 0.25])
        out = mlls.convolve_energy(x, k, -1, pad="zero")
        self.assertEqual(int(np.argmax(out)), 100)
        self.assertAlmostEqual(out.sum(), 1.0, places=12)
        # reiner Verschiebe-Kern (+3 Kanaele) verschiebt nach OBEN
        out = mlls.convolve_energy(x, np.array([1.0]), 3, pad="zero")
        self.assertEqual(int(np.argmax(out)), 103)

    def test_ll_kernel_and_resample(self):
        ll = _ll_signal(1.8)
        kr = mlls.ll_kernel(ll, (-8.0, 150.0))
        self.assertAlmostEqual(kr["k"].sum(), 1.0, places=12)
        self.assertEqual(kr["off"], -40)               # -8 eV / 0.2 eV
        self.assertAlmostEqual(kr["zlp_fwhm"], 1.8, delta=0.1)
        self.assertAlmostEqual(kr["ll_sum"], 1e5, delta=1.0)
        k2, off2 = mlls._resample_kernel(kr["k"], kr["off"], 0.2, 0.1)
        self.assertAlmostEqual(k2.sum(), 1.0, places=9)
        e1 = (kr["off"] + np.arange(kr["k"].size)) * 0.2
        e2 = (off2 + np.arange(k2.size)) * 0.1
        self.assertAlmostEqual((e1 * kr["k"]).sum(), (e2 * k2).sum(), delta=0.05)

    def test_cross_convolution_matches_resolutions(self):
        """HL_a ⊗ k_b == HL_b ⊗ k_a, obwohl LL_a (2.8 eV) und LL_b (1.8 eV)
        verschieden breit sind - die Entfaltung auf 1.8 eV waere schlecht
        gestellt, die Kreuzfaltung nicht."""
        sc = 0.2
        ax = 100.0 + sc * np.arange(1500)
        ssd = 1.0 / (1 + np.exp(-(ax - 200) / 0.5)) * (200 / ax) ** 2 \
            + 2 * _gauss(ax, 203.0, 1.0)
        lla, llb = _ll_signal(2.8, scale=sc), _ll_signal(1.8, plasmon=0.3, scale=sc)
        ka = mlls.ll_kernel(lla, (-8.0, 60.0))
        kb = mlls.ll_kernel(llb, (-8.0, 60.0))
        hla = mlls.convolve_energy(ssd, ka["k"], ka["off"], pad="zero")
        hlb = mlls.convolve_energy(ssd, kb["k"], kb["off"], pad="zero")
        xa = mlls.convolve_energy(hla, kb["k"], kb["off"], pad="zero")
        xb = mlls.convolve_energy(hlb, ka["k"], ka["off"], pad="zero")
        w = (ax > 150) & (ax < 330)
        np.testing.assert_allclose(xa[w], xb[w], rtol=1e-6, atol=1e-9)
        # ohne Angleichung deutlich verschieden (Weisslinie verschieden breit)
        self.assertGreater(np.max(np.abs(hla[w] - hlb[w])) / np.max(hla[w]), 0.05)

    def test_xcorr_shift_finds_offset(self):
        s, ref = _make([[1.0]], shift=0.6)
        d, r = mlls.xcorr_shift(s.inav[0, 0], ref, (196.0, 210.0),
                                bg_window=(165.0, 195.0))
        self.assertAlmostEqual(d, 0.6, delta=0.06)
        self.assertGreater(r, 0.99)

    def _session_with(self):
        import exspy.signals as es
        from eels_app.core.session import EELSSession
        sess = EELSSession("probe")
        hl = es.EELSSpectrum(np.random.default_rng(1).random((2, 3, 300)) + 1.0)
        hl.axes_manager.signal_axes[0].offset = 150.0
        hl.axes_manager.signal_axes[0].scale = 0.2
        ll = es.EELSSpectrum(np.tile(_ll_signal(1.8).data, (2, 3, 1)))
        ll.axes_manager.signal_axes[0].offset = -10.0
        ll.axes_manager.signal_axes[0].scale = 0.2
        sess.signal_hl, sess.signal_ll = hl, ll
        return sess

    def _cc_reference(self, fwhm):
        _, ref = _make([[1.0]])
        kr = mlls.ll_kernel(_ll_signal(fwhm), (-8.0, 60.0))
        info = mlls.reference_info(ref)
        info.update({"mode": "crossconv", "kernel_ref": kr["k"],
                     "kernel_ref_off": kr["off"], "kernel_ref_scale": 0.2,
                     "kernel_range_eV": [-8.0, 60.0], "ll_norm": 1e5,
                     "zlp_fwhm_reference_eV": kr["zlp_fwhm"]})
        ref.metadata.set_item("MLLS", info)
        return ref

    def test_prepare_session_idempotent_and_guarded(self):
        from eels_app.core import preprocessing as pp
        sess = self._session_with()
        before = np.array(sess.signal_hl.data, copy=True)
        ref = self._cc_reference(2.8)
        self.assertTrue(mlls.prepare_session(sess, ref))
        after = np.array(sess.signal_hl.data, copy=True)
        self.assertFalse(np.allclose(before, after))
        self.assertTrue(sess.crossconv)
        self.assertEqual(len(sess.crossconv["kernel_sample"]),
                         len(mlls.ll_kernel(_ll_signal(1.8), (-8, 60))["k"]))
        # zweiter Aufruf mit derselben Referenz: nichts passiert
        self.assertFalse(mlls.prepare_session(sess, ref))
        np.testing.assert_array_equal(sess.signal_hl.data, after)
        # andere Referenz (anderer Kern) -> Fehler statt Doppel-Faltung
        with self.assertRaises(ValueError):
            mlls.prepare_session(sess, self._cc_reference(2.0))
        # Dicke / Dekonvolution danach gesperrt
        sess.signal_zlp = sess.signal_ll
        with self.assertRaises(ValueError):
            pp.estimate_thickness(sess)
        # Referenz ohne Kreuzfaltung: keine Aenderung
        sess2 = self._session_with()
        _, plain = _make([[1.0]])
        self.assertFalse(mlls.prepare_session(sess2, plain))
        self.assertEqual(sess2.crossconv, {})

    def test_crossconv_persists(self):
        import os
        import shutil
        import tempfile
        import hyperspy.api as hs
        from eels_app.core.session import EELSSession
        sess = self._session_with()
        ref = self._cc_reference(2.8)
        mlls.prepare_session(sess, ref)
        tmp = tempfile.mkdtemp()
        try:
            sess.save(os.path.join(tmp, "s"))
            ref.save(os.path.join(tmp, "ref.hspy"), overwrite=True)
            back = EELSSession.load(os.path.join(tmp, "s"))
            ref2 = hs.load(os.path.join(tmp, "ref.hspy"))
            self.assertTrue(back.crossconv)
            np.testing.assert_allclose(back.signal_hl.data, sess.signal_hl.data)
            info2 = mlls.reference_info(ref2)
            self.assertEqual(mlls.reference_mode(info2), "crossconv")
            self.assertTrue(mlls._same_kernel(back.crossconv, info2))
            # nach dem Laden: dieselbe Referenz faltet NICHT erneut
            self.assertFalse(mlls.prepare_session(back, ref2))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_masked_mean_and_reference_mask(self):
        sess = self._session_with()
        m = np.array([[True, False, False], [False, False, True]])
        mean = q.masked_mean_spectrum(sess.signal_hl, m)
        np.testing.assert_allclose(mean.data, sess.signal_hl.data[m].mean(0))
        self.assertEqual(mean.axes_manager.signal_axes[0].offset, 150.0)
        with self.assertRaises(ValueError):   # t/λ-Fenster ohne Dickenkarte
            mlls.reference_pixel_mask(sess, tl_range=(0.2, 0.3))
        import hyperspy.api as hs
        sess.thickness_tlambda = hs.signals.Signal2D(
            np.array([[0.1, 0.25, 0.3], [0.5, 0.28, 0.9]]))
        mask, st = mlls.reference_pixel_mask(sess, tl_range=(0.2, 0.3))
        np.testing.assert_array_equal(mask, [[False, True, True], [False, True, False]])
        self.assertEqual(st["n_pixels"], 3)
        self.assertAlmostEqual(st["t_lambda"], (0.25 + 0.3 + 0.28) / 3)


if __name__ == "__main__":
    unittest.main()
