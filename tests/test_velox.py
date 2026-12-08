"""Tests fuer den Velox-EMD-Parser (core.velox).

Datenabhaengig: benoetigt die Beispiel-EMD in ``example_data/``. Fehlt sie,
werden die Tests uebersprungen (wie die Sample-abhaengigen Pipeline-Tests).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from . import _base  # noqa: F401 - Offscreen-Qt/dask-Setup

EMD = (_base.ROOT / "example_data"
       / "20260219_1549_SI_HAADF_598_nm_165_kx.emd")


@unittest.skipUnless(EMD.exists(), "Beispiel-EMD nicht vorhanden")
class TestVeloxParser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from eels_app.core import velox
        cls.velox = velox
        cls.res = velox.load_velox_emd(str(EMD))

    def test_is_velox_emd(self):
        self.assertTrue(self.velox.is_velox_emd(str(EMD)))

    def test_dual_eels_signals(self):
        from eels_app.core import velox
        ll, cl = self.res["low_loss"], self.res["core_loss"]
        self.assertIsNotNone(ll)
        self.assertIsNotNone(cl)
        self.assertIn("EELS", ll.metadata.Signal.signal_type)
        # Beispiel-EMD: ein weites Fenster (−34…312 eV, ZLP + S-L/Mo-M) wird als
        # Low-Loss UND High-Loss geladen ("combined"); das Mo-L-Fenster (2466 eV)
        # kommt nach 'extra'.
        self.assertTrue(self.res["combined"])
        self.assertIsNot(ll, cl)                       # getrennte Kopien
        self.assertTrue(velox._has_zlp(ll))            # LL enthaelt den ZLP
        self.assertTrue(velox._has_zlp(cl))            # HL = selbes Fenster
        # HL-Fenster deckt S-L (165) und Mo-M (227) ab
        self.assertGreater(cl.axes_manager.signal_axes[0].axis.max(), 227.0)
        # zusaetzliches HL-Fenster (Mo-L, ~2466..2812 eV)
        extra = self.res["extra"]
        self.assertTrue(extra)
        lbl, sig = extra[0]
        self.assertGreater(sig.axes_manager.signal_axes[0].offset, 2000.0)

    def test_energy_axis_calibration(self):
        e = self.res["low_loss"].axes_manager.signal_axes[0]
        self.assertAlmostEqual(e.scale, 0.1692, places=3)
        self.assertEqual(e.units, "eV")

    def test_microscope_parameters(self):
        tem = self.res["low_loss"].metadata.Acquisition_instrument.TEM
        self.assertAlmostEqual(float(tem.beam_energy), 300.0, places=1)
        self.assertAlmostEqual(float(tem.convergence_angle), 29.96, places=1)
        self.assertAlmostEqual(
            float(tem.Detector.EELS.collection_angle), 42.86, places=1)

    def test_survey_and_si_region(self):
        from eels_app.core import annotations as ann
        surv = self.res["survey"]
        self.assertIsNotNone(surv)
        # Pixelgroesse in nm gesetzt
        self.assertEqual(surv.axes_manager.signal_axes[0].units, "nm")
        # SI-Region als DM-kompatible Annotation lesbar (gruene Box)
        box = ann.si_region(surv)
        self.assertIsNotNone(box)
        self.assertEqual(box["label"], "Spectrum Image")
        self.assertGreater(box["right"], box["left"])
        self.assertGreater(box["bottom"], box["top"])

    def test_si_region_norm(self):
        reg = self.res["si_region"]
        self.assertIsNotNone(reg)
        for k in ("x", "y", "w", "h"):
            self.assertIn(k, reg)
            self.assertGreaterEqual(reg[k], 0.0)


if __name__ == "__main__":
    unittest.main()
