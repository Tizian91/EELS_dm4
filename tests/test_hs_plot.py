"""Interaktiver HyperSpy-Modellplot (ui/hs_plot.py) + Zustands-Schutz in
quantification._model_as_signal - synthetisch, ohne Messdaten."""

import unittest
from unittest import mock

import numpy as np

from . import _base  # noqa: F401 - Umgebungs-Setup (offscreen Qt, dask-Fix)

from eels_app.core import quantification as q
from eels_app.core.session import EELSSession
from eels_app.ui import hs_plot


def _make_session():
    import exspy.signals as es
    ax = np.arange(130.0, 330.0, 0.5)
    bg = 5e6 * ax ** -2.5
    edge = 50.0 / (1.0 + np.exp(-(ax - 165.0) / 1.5)) * (165.0 / ax) ** 2
    data = np.array([[bg + edge * (1 + 0.1 * i + 0.05 * j) for j in range(3)]
                     for i in range(2)])
    s = es.EELSSpectrum(data)
    a = s.axes_manager.signal_axes[0]
    a.offset, a.scale, a.units = ax[0], 0.5, "eV"
    s.set_microscope_parameters(beam_energy=300, convergence_angle=30,
                                collection_angle=40)
    sess = EELSSession()
    sess.signal_hl = s
    q.build_model(sess, ["S"], gos="dft", fine_structure=False,
                  use_low_loss=False)
    return sess


class TestHsPlot(unittest.TestCase):
    def setUp(self):
        self.sess = _make_session()
        self.model = self.sess.model

    def tearDown(self):
        hs_plot.close_model_plots(self.sess)
        import matplotlib.pyplot as plt
        plt.close("all")

    def test_open_plot_has_legend_and_fit_range_residual(self):
        m = self.model
        m.set_signal_range(140.0, 300.0)
        hs_plot.open_model_plot(m, plot_components=True, plot_residual=True)
        ax = m._plot.signal_plot.ax
        leg = ax.get_legend()
        self.assertIsNotNone(leg)
        labels = [t.get_text() for t in leg.get_texts()]
        self.assertIn("Daten", labels)
        self.assertIn("Modell (Summe)", labels)
        self.assertIn("Residuum (Daten − Modell)", labels)
        self.assertTrue(any(lbl.startswith("PowerLaw") for lbl in labels))
        self.assertTrue(any(lbl.startswith("S_") for lbl in labels))
        # Residuum ausserhalb des Fit-Bereichs = NaN
        res = m._residual_line.line.get_ydata()
        xs = m.axis.axis
        self.assertTrue(np.all(np.isnan(np.asarray(res)[xs < 140.0])))
        self.assertTrue(np.all(np.isfinite(np.asarray(res)[(xs > 150) & (xs < 290)])))

    def test_close_before_worker_then_as_signal_ok(self):
        m = self.model
        hs_plot.open_model_plot(m, plot_components=True, plot_residual=True)
        # zweimal oeffnen (wie im Log) - darf keine verwaisten Linien lassen
        hs_plot.open_model_plot(m, plot_components=True, plot_residual=True)
        self.assertTrue(hs_plot.close_model_plots(self.sess))
        for comp in m:
            for p in comp.parameters:
                names = [getattr(f, "__name__", "") for f in p.events.value_changed.connected]
                self.assertNotIn("_auto_update_line", names)
        sig = q._model_as_signal(m)   # darf nicht mehr ins geschlossene Fenster zeichnen
        self.assertEqual(sig.data.shape, m.signal.data.shape)

    def test_as_signal_failure_restores_active_state(self):
        m = self.model
        m.axes_manager.indices = (1, 1)
        orig = type(m).as_signal
        calls = {"n": 0}

        def boom(self_, component_list=None, **kw):
            calls["n"] += 1
            # wie HyperSpy: nicht gelistete Komponenten deaktivieren, dann Abbruch
            names = {c.name if hasattr(c, "name") else c for c in component_list}
            for c in self_:
                c.active = c.name in names
            self_.axes_manager.indices = (0, 0)
            raise AttributeError("'NoneType' object has no attribute 'canvas'")

        with mock.patch.object(type(m), "as_signal", boom):
            with self.assertRaises(AttributeError):
                q._model_as_signal(m)
        self.assertGreater(calls["n"], 0)
        self.assertTrue(all(c.active for c in m))
        self.assertEqual(tuple(m.axes_manager.indices), (1, 1))
        self.assertTrue(m._active_background_components)
        self.assertIs(type(m).as_signal, orig)

    def test_fit_explicit_reactivates_background(self):
        m = self.model
        for c in m._background_components:
            c.active = False
        q.fit_explicit(self.sess, bg_range=[135.0, 160.0],
                       edge_ranges=[[160.0, 320.0]], whole_map=False)
        self.assertTrue(m._active_background_components)


class TestFitBackgroundWindow(unittest.TestCase):
    """Vorschau-Untergrund im expliziten Modus = Schritt 1 des expliziten Fits."""

    def test_bg_range_matches_explicit_step1(self):
        sess = _make_session()
        m = sess.model
        m.set_signal_range(135.0, 320.0)
        sw_before = m._channel_switches.copy()
        active_before = [e.active for e in m.edges]
        pl = m._background_components[0]

        q.fit_background(sess, whole_map=False, bg_range=[140.0, 152.0])
        a_prev, r_prev = pl.A.value, pl.r.value
        # Zustand wiederhergestellt
        np.testing.assert_array_equal(m._channel_switches, sw_before)
        self.assertEqual([e.active for e in m.edges], active_before)

        # Referenz: dasselbe Fenster, wie fit_explicit es fuer den Untergrund nutzt
        m.disable_edges()
        m.set_signal_range(140.0, 152.0)
        m.fit()
        m._channel_switches = sw_before
        m.enable_edges()
        self.assertAlmostEqual(pl.r.value, r_prev, places=6)
        self.assertAlmostEqual(pl.A.value / a_prev, 1.0, places=6)
        # synthetischer Untergrund ist 5e6 * E^-2.5 (+ Kanten-Ausläufer ~0 davor)
        self.assertAlmostEqual(pl.r.value, 2.5, delta=0.1)

    def test_default_still_uses_exspy_window(self):
        sess = _make_session()
        m = sess.model
        sw_before = m._channel_switches.copy()
        q.fit_background(sess, whole_map=False)
        np.testing.assert_array_equal(m._channel_switches, sw_before)
        self.assertTrue(all(e.active for e in m.edges))


if __name__ == "__main__":
    unittest.main()


class TestOnsetCalibrationUi(unittest.TestCase):
    """Haken + ±δ gekoppelt, 0 = aus, pro Modell gemerkt, Offsets ablesbar."""

    @classmethod
    def setUpClass(cls):
        from ._base import qapp
        cls.app = qapp()
        from eels_app.ui.main_window import MainWindow
        cls.win = MainWindow()
        cls.qt = cls.win.quant_tab

    def test_uncheck_sets_zero_and_disables(self):
        t = self.qt
        t._set_onset_delta(4.0)
        self.assertTrue(t.chk_free_onsets.isChecked())
        self.assertEqual(t._onset_delta(), 4.0)
        t.chk_free_onsets.setChecked(False)
        self.assertEqual(t.spin_onset_delta.value(), 0.0)
        self.assertEqual(t.spin_onset_delta.text(), "aus")
        self.assertIsNone(t._onset_delta())
        t.chk_free_onsets.setChecked(True)          # letzter Wert kommt zurueck
        self.assertEqual(t.spin_onset_delta.value(), 4.0)

    def test_spin_to_zero_unchecks(self):
        t = self.qt
        t._set_onset_delta(1.5)
        self.assertEqual(t.spin_onset_delta.minimum(), 0.0)
        t.spin_onset_delta.setValue(0.0)
        self.assertFalse(t.chk_free_onsets.isChecked())
        self.assertIsNone(t._onset_delta())

    def test_setting_is_per_model(self):
        t = self.qt
        t._set_onset_delta(4.0)
        t._save_ui_to_model()
        self.assertEqual(t.session.quant_params.get("free_edge_onsets"), 4.0)
        t._set_onset_delta(None)
        t._save_ui_to_model()
        self.assertIsNone(t.session.quant_params.get("free_edge_onsets"))
        t.session.quant_params["free_edge_onsets"] = 2.5
        t._load_ui_from_model()
        self.assertEqual(t._onset_delta(), 2.5)

    def test_onset_summary(self):
        s = self.qt._onset_summary
        self.assertIn("Tabellenwerte", s({"Mo": 0.0, "N": 0.0}, None))
        self.assertIn("WARNUNG", s({"Mo": 3.8}, None))
        msg = s({"N": -4.0, "Mo": 3.8}, 4.0)
        self.assertIn("Anschlag", msg)
        self.assertIn("gegenlaeufig", msg)


class TestEdgeOnsetOffsets(unittest.TestCase):
    def test_offsets_follow_rebuild(self):
        sess = _make_session()
        self.assertEqual(q.edge_onset_offsets(sess.model), {"S": 0.0})
        q.build_model(sess, ["S"], gos="dft", fine_structure=False,
                      use_low_loss=False, free_edge_onsets=3.0)
        cal = q.edge_onset_offsets(sess.model)["S"]
        self.assertNotEqual(cal, 0.0)
        q.build_model(sess, ["S"], gos="dft", fine_structure=False,
                      use_low_loss=False, free_edge_onsets=None)
        self.assertEqual(q.edge_onset_offsets(sess.model), {"S": 0.0})


class TestExplicitFitKeepsBackgroundParams(unittest.TestCase):
    """Regression: fit_explicit gab nach jedem Pixel ALLE PowerLaw-Parameter
    frei (auch origin/left_cutoff) -> ab Pixel 2 entarteter Untergrund-Fit."""

    def test_origin_cutoff_stay_fixed_over_map(self):
        sess = _make_session()
        m = sess.model
        pl = m._background_components[0]
        before = {p.name: p.free for p in pl.parameters}
        self.assertFalse(before["origin"])
        self.assertFalse(before["left_cutoff"])
        seen = []
        orig = type(m)._calculate_parameter_std

        def spy(self_, pcov, cost, ysize):
            seen.append(sorted(p.name for p in pl.parameters if p.free))
            return orig(self_, pcov, cost, ysize)

        with mock.patch.object(type(m), "_calculate_parameter_std", spy):
            q.fit_explicit(sess, bg_range=[135.0, 160.0],
                           edge_ranges=[[160.0, 320.0]], whole_map=True)
        self.assertEqual({p.name: p.free for p in pl.parameters}, before)
        # in KEINEM Fit (2 je Pixel) duerfen origin/left_cutoff frei sein
        for free in seen:
            self.assertNotIn("origin", free)
            self.assertNotIn("left_cutoff", free)

    def test_stale_model_gets_repaired(self):
        sess = _make_session()
        pl = sess.model._background_components[0]
        pl.origin.free = True
        pl.left_cutoff.free = True
        q.fit_model(sess, whole_map=False, method="fast")
        self.assertFalse(pl.origin.free)
        self.assertFalse(pl.left_cutoff.free)


class TestQueueUsesExplicitFit(unittest.TestCase):
    """Regression: die Warteschlange/PCA-Zwilling fitteten explizit eingereihte
    Modelle mit smart_fit ueber die Vereinigung der Fenster."""

    @classmethod
    def setUpClass(cls):
        from ._base import qapp
        cls.app = qapp()
        from eels_app.ui.main_window import MainWindow
        cls.win = MainWindow()
        cls.qt = cls.win.quant_tab

    def test_explicit_params_dispatch_to_fit_explicit(self):
        from eels_app.ui import quant_tab as qtmod
        p = {"explicit": True, "bg_range_text": "360-379",
             "edge_ranges_text": "380-430"}
        with mock.patch.object(qtmod.qt, "fit_explicit") as fe, \
                mock.patch.object(qtmod.qt, "fit_model") as fm:
            how = self.qt._fit_by_params(p, True, "smart", progress_cb=None)
        fm.assert_not_called()
        fe.assert_called_once()
        kw = fe.call_args.kwargs
        self.assertEqual(kw["bg_range"], [360.0, 379.0])
        self.assertEqual(kw["edge_ranges"], [[380.0, 430.0]])
        self.assertTrue(kw["whole_map"])
        self.assertIn("explizit", how)

    def test_auto_params_dispatch_to_fit_model(self):
        from eels_app.ui import quant_tab as qtmod
        with mock.patch.object(qtmod.qt, "fit_explicit") as fe, \
                mock.patch.object(qtmod.qt, "fit_model") as fm:
            self.qt._fit_by_params({"explicit": False}, True, "smart")
        fe.assert_not_called()
        fm.assert_called_once()

    def test_explicit_without_ranges_fails_loudly(self):
        with self.assertRaises(ValueError):
            self.qt._fit_by_params({"explicit": True, "bg_range_text": ""},
                                   True, "smart")


class TestMllsReferenceNeedsFitRange(unittest.TestCase):
    """Regression: Referenz ohne Fitbereich -> GOS-Fit ueber die ganze Achse ->
    falsches S/Mo (0.27 statt 1.43) in JEDER Probe mit dieser Referenz."""

    def test_missing_fit_range_is_refused(self):
        from eels_app.core import mlls
        sess = _make_session()
        for fr in (None, []):
            with self.assertRaises(ValueError) as cm:
                mlls.make_reference(sess, ["S"], gos="dft", use_low_loss=False,
                                    fit_ranges=fr)
            self.assertIn("Fitbereich", str(cm.exception))

    def test_fit_range_and_ratio_in_description(self):
        from eels_app.core import mlls
        sess = _make_session()
        ref = mlls.make_reference(sess, ["S"], gos="dft", use_low_loss=False,
                                  deconvolve=False, fit_ranges=[[130.0, 320.0]])
        self.assertEqual(ref.metadata.MLLS.fit_ranges_eV, [[130.0, 320.0]])
        self.assertIn("Fit 130-320 eV", mlls.describe(ref))


class TestInspectorUsesSelectedModel(unittest.TestCase):
    """Regression: ROI-Fit/ELNES nahmen die Konfiguration des AKTIVEN Quant-
    Modells, die Elementliste aber vom Inspektor-Modell."""

    @classmethod
    def setUpClass(cls):
        from ._base import qapp
        cls.app = qapp()
        from eels_app.ui.main_window import MainWindow
        cls.win = MainWindow()

    def test_cfg_follows_inspector_model(self):
        win = self.win
        sess = win.session
        before = sess.active_model_name()
        sess.add_model("Zweitmodell")
        sess.set_active_model(before)        # Inspektor-Modell != aktives Modell
        mi = sess.get_model_instance("Zweitmodell")
        mi.elements = ["Mo", "N"]
        mi.quant_params = {"fit_ranges_text": "350-470", "gos": "dft"}
        it = win.inspect_tab
        it._refresh_model_combo()
        it.model_combo.setCurrentText("Zweitmodell")
        calls = []
        orig = win.quant_tab.quant_config

        def spy(name=None):
            calls.append(name)
            return orig(name)

        it.get_quant_config = spy
        try:
            cfg, name = it._quant_cfg()
        finally:
            it.get_quant_config = orig
        self.assertEqual(name, "Zweitmodell")
        self.assertEqual(calls, ["Zweitmodell"])
        self.assertEqual(cfg["elements"], ["Mo", "N"])
        self.assertEqual(cfg["fit_ranges"], [[350.0, 470.0]])
        self.assertEqual(it._current_elements(), ["Mo", "N"])
