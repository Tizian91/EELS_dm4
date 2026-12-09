"""PCA-Bewertung (Komponentenzahl) mit synthetischem Spektrenbild.

Das Testbild hat genau drei unabhaengige Komponenten (Dickengradient mit
Untergrund + Kante, Partikel mit zweiter Kante, kleiner Fleck mit Peak) plus
Poisson-Rauschen -> alle Kriterien muessen n = 3 (Knick: 3-4) ergeben.
Schnell, braucht keine Sample-Daten.
"""

import unittest

import numpy as np

from . import _base  # noqa: F401 - Umgebung einrichten

from eels_app.core import preprocessing as pp
from eels_app.core.session import EELSSession


def _synthetic_session(seed: int = 0) -> EELSSession:
    import hyperspy.api as hs

    rng = np.random.default_rng(seed)
    ny, nx, ne = 30, 40, 300
    energy = np.linspace(100, 500, ne)
    yy, xx = np.mgrid[0:ny, 0:nx]
    thick = 0.5 + xx / nx
    disk = ((xx - 25) ** 2 + (yy - 15) ** 2 < 49).astype(float)
    spot = ((xx - 8) ** 2 + (yy - 22) ** 2 < 9).astype(float)
    bg = 2000 * (energy / 100) ** -3
    edge1 = np.where(energy > 284, 300 * (energy / 284) ** -2, 0)
    edge2 = np.where(energy > 400, 450 * (energy / 400) ** -2, 0)
    peak = 240 * np.exp(-(energy - 355) ** 2 / 20)
    lam = (thick[..., None] * (bg + edge1) + disk[..., None] * edge2
           + spot[..., None] * peak)
    s = hs.signals.Signal1D(rng.poisson(lam).astype(float))
    s.set_signal_type("EELS")
    ax = s.axes_manager[-1]
    ax.offset, ax.scale, ax.units = energy[0], energy[1] - energy[0], "eV"
    sess = EELSSession("pca-test")
    sess.signal_hl = s
    pp.pca_decompose(sess)
    return sess


class TestNeighbourCorrelation(unittest.TestCase):
    def test_noise_vs_structure(self):
        rng = np.random.default_rng(1)
        r_noise, n = pp.neighbour_correlation(rng.normal(size=(50, 50)))
        self.assertLess(abs(r_noise), 3 / np.sqrt(n))
        yy, xx = np.mgrid[0:50, 0:50]
        r_struct, _ = pp.neighbour_correlation(xx + 0.1 * rng.normal(size=xx.shape))
        self.assertGreater(r_struct, 0.9)

    def test_degenerate(self):
        self.assertEqual(pp.neighbour_correlation(np.ones((5, 5)))[0], 0.0)
        r, _ = pp.neighbour_correlation(np.arange(20.0))  # 1D (Linienscan)
        self.assertGreater(r, 0.8)


class TestPCAAssessment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sess = _synthetic_session()

    def test_structure_suggestion(self):
        m = pp.pca_component_metrics(self.sess)
        self.assertEqual(m["suggested_n"], 3)
        self.assertTrue(np.all(m["structured"][:3]))
        self.assertFalse(np.any(m["structured"][3:10]))
        self.assertGreater(m["spectral"][0], m["thr_spectral"])

    def test_scree_hints(self):
        sc = pp.pca_scree_analysis(self.sess)
        self.assertEqual(sc["floor_n"], 3)
        self.assertIn(sc["elbow_n"], (3, 4))
        self.assertGreater(sc["floor_level"], 0)

    def test_component_data_shapes(self):
        comps = pp.pca_component_data(self.sess, [1, 2, 10_000])
        self.assertEqual([c["index"] for c in comps], [1, 2])
        self.assertEqual(comps[0]["loading"].shape, (30, 40))
        self.assertEqual(comps[0]["factor"].shape, comps[0]["energy"].shape)

    def test_residual_detects_too_few_components(self):
        pp.pca_reconstruct(self.sess, 2)
        low = pp.pca_residual_analysis(self.sess)
        pp.pca_reconstruct(self.sess, 3)
        ok = pp.pca_residual_analysis(self.sess)
        # n=2: der Fleck (Peak bei 355 eV) bleibt im Residuum -> Struktur.
        self.assertGreater(low["map_r"], 0.3)
        self.assertGreater(low["frac_outside"], 0.03)
        self.assertLess(abs(ok["map_r"]), 0.1)
        self.assertLess(ok["frac_outside"], 0.02)
        self.assertAlmostEqual(ok["chi_mean"], 1.0, delta=0.1)

    def test_residual_energy_window(self):
        pp.pca_reconstruct(self.sess, 3)
        r = pp.pca_residual_analysis(self.sess, (300, 420))
        self.assertGreaterEqual(r["e_range"][0], 300)
        self.assertLessEqual(r["e_range"][1], 420)

    def test_assessment_in_report(self):
        from eels_app.core.report import _pca_hint_de

        txt = _pca_hint_de({"assessment": {"suggested_n": 3, "elbow_n": 4}})
        self.assertIn("Struktur-Kriterium n = 3", txt)
        self.assertEqual(_pca_hint_de({}), "")


class TestPCAGui(unittest.TestCase):
    def test_tab_flow(self):
        app = _base.qapp()
        from eels_app.ui.preprocess_tab import PreprocessTab

        sess = _synthetic_session()
        sess._pca_signal = None
        logs = []

        def run_async(fn, done, _msg, *a):
            done(fn(*a))

        tab = PreprocessTab(sess, run_async, logs.append)
        tab._pca_decompose()
        self.assertIn("Struktur: n = 3", tab.lbl_pca_hint.text())
        tab._apply_pca_suggestion()
        self.assertEqual(tab.pca_n.value(), 3)
        tab.pca_page_start.setValue(4)  # Galerie blaettern
        tab._pca_reconstruct()
        app.processEvents()
        self.assertIn("strukturlos", tab.lbl_resid.text())
        self.assertEqual(sess.pca_params["assessment"]["suggested_n"], 3)
        tab.reset()
        self.assertFalse(tab.btn_pca_suggest.isEnabled())


if __name__ == "__main__":
    unittest.main()
