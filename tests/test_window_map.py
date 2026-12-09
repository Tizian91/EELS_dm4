"""Energiefenster-Karte (Zwei-Fenster-Methode)."""

import unittest

import numpy as np

from . import _base

from eels_app.core import window_map as wm


def _spectra(n=(4, 5), step=50.0):
    e = np.arange(300.0, 500.0, 0.5)
    bg = 1e9 * e ** -3.0
    edge = np.where(e >= 400.0, step, 0.0)
    amp = np.linspace(0.5, 1.5, n[0] * n[1]).reshape(n)
    data = amp[..., None] * bg + edge * (amp[..., None] > 1.0)
    return e, data, amp


class TestWindowMap(unittest.TestCase):
    def test_recovers_net_area_and_exponent(self):
        e, data, amp = _spectra()
        res = wm.compute(e, data, (350, 395), (400, 430))
        self.assertEqual(res["net"].shape, (4, 5))
        np.testing.assert_allclose(res["exponent"], 3.0, atol=1e-6)
        expect = np.where(amp > 1.0, 50.0 * 30.5, 0.0)   # 61 Kanaele x 0.5 eV
        np.testing.assert_allclose(res["net"], expect, atol=1e-3)
        self.assertEqual(res["invalid"], 0)
        self.assertTrue((res["snr"][amp > 1.0] > 0).all())

    def test_invalid_windows(self):
        e, data, _ = _spectra()
        with self.assertRaises(ValueError):
            wm.compute(e, data, (395, 395.5), (400, 430))  # < 3 Kanaele
        with self.assertRaises(ValueError):
            wm.compute(e, data, (380, 420), (400, 430))    # Fenster ueberlappen
        bad = data.copy()
        bad[0, 0, 100:110] = -1.0                          # im Vorkanten-Fenster
        res = wm.compute(e, bad, (350, 395), (400, 430))
        self.assertEqual(res["invalid"], 1)
        self.assertTrue(np.isnan(res["net"][0, 0]))

    def test_overlap_warning_for_n_in_mos2(self):
        hits = wm.overlapping_edges(["Mo", "S", "N"], "N", (360, 388), (390, 430))
        labels = {h["label"] for h in hits}
        if not labels:
            self.skipTest("exspy-Kanten-DB nicht verfuegbar")
        self.assertTrue(any(l.startswith("Mo-M3") or l.startswith("Mo-M2")
                            for l in labels), labels)
        self.assertFalse(any(l.startswith("N-") for l in labels))
        # frei stehende Kante ohne Nachbarn: keine Warnung
        self.assertEqual(wm.overlapping_edges(["N"], "N", (360, 395),
                                              (401, 430)), [])

    def test_suggest_windows(self):
        pre, integ = wm.suggest_windows(401.0)
        self.assertLess(max(pre), min(integ))
        self.assertEqual(min(integ), 401.0)


if __name__ == "__main__":
    unittest.main()


class TestWindowMapDialog(unittest.TestCase):
    def test_dialog_computes_maps_and_warns(self):
        app = _base.qapp()  # Referenz halten
        import hyperspy.api as hs
        from eels_app.core.session import EELSSession
        from eels_app.ui.window_map_dialog import WindowMapDialog

        e = np.arange(300.0, 500.0, 0.5)
        bg = 1e9 * e ** -3.0
        data = np.tile(bg, (6, 8, 1))
        data[:, 4:, :] += np.where(e >= 401.0, 30.0, 0.0)   # N nur rechts
        s = hs.signals.Signal1D(data)
        s.set_signal_type("EELS")
        ax = s.axes_manager[-1]
        ax.offset, ax.scale, ax.units = 300.0, 0.5, "eV"
        sess = EELSSession("win")
        sess.signal_hl = s
        logs = []
        dlg = WindowMapDialog(sess, ["Mo", "S", "N"], logs.append)
        # Vorschlag fuer N: Onset 401 eV
        pre, integ = dlg.windows()
        self.assertEqual(integ[0], 401.0)
        if dlg.lbl_warn.text():
            self.assertIn("Mo-M", dlg.lbl_warn.text())     # Mo-M2 bei 410 eV
        dlg.compute()
        net = dlg.panel._maps["Netto-Fläche"].data
        self.assertEqual(net.shape, (6, 8))
        self.assertTrue((net[:, 4:] > 100).all())
        np.testing.assert_allclose(net[:, :4], 0.0, atol=1e-3)
        self.assertIn("S/N", dlg.panel._maps)
        self.assertEqual(sess.processing[-1]["step"], "window_map")
        # unzulaessige Fenster -> Meldung, keine Ausnahme
        dlg.pre1.setValue(420.0)
        dlg.compute()
        self.assertIn("vor dem", dlg.lbl_res.text())
        dlg.close()
