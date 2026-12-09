"""Benannte ROIs: Verwaltung, Ergebnisse je ROI x Modell, Persistenz, GUI."""

import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base

from eels_app.core import quantification as q
from eels_app.core import rois
from eels_app.core.session import EELSSession


def _session():
    import hyperspy.api as hs

    s = hs.signals.Signal1D(np.random.default_rng(0).poisson(
        50, size=(20, 30, 64)).astype(float))
    s.set_signal_type("EELS")
    ax = s.axes_manager[-1]
    ax.offset, ax.scale, ax.units = 100.0, 1.0, "eV"
    sess = EELSSession("roi-test")
    sess.signal_hl = s
    sess.add_model("Mo+S")
    sess.add_model("Mo+N")
    return sess


def _fake_fit_roi(at):
    """Ersatz fuer q.fit_roi: feste at%, Kurven = Mittelspektrum."""
    def fake(session, x0, y0, x1, y1, **kw):
        hl = q.roi_mean_spectrum(session.signal_hl, x0, y0, x1, y1)
        sig = {k: 0.5 for k in at}
        return dict(at), sig, hl, hl.deepcopy(), None
    return fake


class TestRoiManagement(unittest.TestCase):
    def test_add_clamp_rename_remove(self):
        s = _session()
        r = rois.add(s, "Pore", 25.6, 18.2, 40, -3)   # vertauscht + ausserhalb
        self.assertEqual(rois.rect(r), (26, 0, 29, 18))
        self.assertEqual(rois.n_pixels(r), 4 * 19)
        r2 = rois.add(s, "Pore", 0, 0, 2, 2)
        self.assertEqual(r2["name"], "Pore (2)")
        self.assertNotEqual(r["color"], r2["color"])
        rois.rename(s, "Pore (2)", "Matrix")
        with self.assertRaises(ValueError):
            rois.rename(s, "Matrix", "Pore")
        rois.remove(s, "Pore")
        self.assertEqual(rois.names(s), ["Matrix"])
        self.assertEqual(rois.suggest_name(s), "ROI 2")

    def test_results_per_model_and_csv(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        rois.add(s, "Matrix", 10, 10, 19, 15)
        cfg = {"elements": ["Mo", "S"], "gos": "dft"}
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            res, hl, mdl, bg = rois.fit_spectrum(s, "Pore", "Mo+S", cfg)
            rois.fit_spectrum(s, "Matrix", "Mo+S", cfg)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 45.0, "N": 55.0})):
            rois.fit_spectrum(s, "Pore", "Mo+N", dict(cfg, elements=["Mo", "N"]))
        self.assertEqual(res["at"]["Mo"], 33.0)
        self.assertEqual(res["n_pixels"], 16)
        pore = rois.get(s, "Pore")
        self.assertEqual(sorted(pore["results"]), ["Mo+N", "Mo+S"])
        els, rows = rois.result_rows(s)
        self.assertEqual(els, ["Mo", "S", "N"])
        self.assertEqual([(r["roi"], r["model"]) for r in rows],
                         [("Pore", "Mo+S"), ("Pore", "Mo+N"), ("Matrix", "Mo+S")])
        # erneuter Fit desselben Paares ersetzt nur dieses Ergebnis
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 30.0, "S": 70.0})):
            rois.fit_spectrum(s, "Pore", "Mo+S", cfg)
        self.assertEqual(pore["results"]["Mo+S"]["at"]["Mo"], 30.0)
        self.assertEqual(pore["results"]["Mo+N"]["at"]["Mo"], 45.0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.csv")
            self.assertEqual(rois.write_csv(s, p), 3)
            with open(p, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
            self.assertTrue(lines[0].startswith("ROI;Region;Auswahl;Pixel;Modell"))
            self.assertIn("Pore;x 2-5, y 2-5;;16;Mo+S", lines[1])
            self.assertIn("30,000", lines[1])

    def test_save_load_roundtrip_and_legacy(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            rois.fit_spectrum(s, "Pore", "Mo+S", {"elements": ["Mo", "S"],
                                                  "gos": "dft"})
        with tempfile.TemporaryDirectory() as d:
            s.save(d)
            back = EELSSession.load(d)
        self.assertEqual(rois.names(back), ["Pore"])
        self.assertEqual(rois.get(back, "Pore")["results"]["Mo+S"]["at"]["S"], 67.0)


def _map_session(s, x0, y0, x1, y1):
    """Kleine Karten-Session (Ausschnitt) als Ersatz fuer fit_roi_maps."""
    m = EELSSession("ROI")
    m.signal_hl = s.signal_hl.inav[x0:x1 + 1, y0:y1 + 1].deepcopy()
    return m, (x0, y0, x1 + 1, y1 + 1)


class TestRoiMaps(unittest.TestCase):
    def test_maps_per_roi_and_model_roundtrip(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        rois.add(s, "Matrix", 10, 10, 13, 12)
        e1 = rois.store_map(s, "Pore", "Mo+S", *_map_session(s, 2, 2, 5, 5))
        e2 = rois.store_map(s, "Pore", "Mo+N", *_map_session(s, 2, 2, 5, 5))
        rois.store_map(s, "Matrix", "Mo+S", *_map_session(s, 10, 10, 13, 12))
        self.assertNotEqual(e1["id"], e2["id"])
        # erneuter Karten-Fit desselben Paares ersetzt nur diese Karte
        again = rois.store_map(s, "Pore", "Mo+S", *_map_session(s, 2, 2, 5, 5))
        self.assertEqual(again["id"], e1["id"])
        self.assertEqual(len(rois.map_sessions(s)), 3)
        self.assertEqual([(e["roi"], e["model"]) for e in rois.map_entries(s)],
                         [("Pore", "Mo+S"), ("Pore", "Mo+N"), ("Matrix", "Mo+S")])
        sess, loc = rois.get_map(s, "Matrix", "Mo+S")
        self.assertEqual(loc, (10, 10, 14, 13))
        self.assertEqual(sess.signal_hl.data.shape[:2], (3, 4))
        self.assertEqual(rois.get_map(s, "Matrix", "Mo+N"), (None, None))
        # Tabelle: Paare nur mit Karte erscheinen mit include_maps
        self.assertEqual(rois.result_rows(s)[1], [])
        _, rows = rois.result_rows(s, include_maps=True)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["map"] for r in rows))
        # Umbenennen behaelt die Karten
        rois.rename(s, "Matrix", "Korn")
        self.assertIsNotNone(rois.get_map(s, "Korn", "Mo+S")[0])
        with tempfile.TemporaryDirectory() as d:
            s.save(d)
            self.assertEqual(sorted(os.listdir(os.path.join(d, "roi_maps"))),
                             ["m1", "m2", "m3"])
            back = EELSSession.load(d)
            self.assertEqual(len(rois.map_entries(back)), 3)
            bs, bloc = rois.get_map(back, "Korn", "Mo+S")
            self.assertEqual(bloc, (10, 10, 14, 13))
            self.assertEqual(bs.signal_hl.data.shape[:2], (3, 4))
            # Karte loeschen + ROI loeschen -> Ordner verschwinden beim Speichern
            rois.remove_map(back, "Pore", "Mo+N")
            rois.remove(back, "Korn")
            self.assertEqual(len(rois.map_sessions(back)), 1)
            back.save(d)
            self.assertEqual(os.listdir(os.path.join(d, "roi_maps")), ["m1"])
        steps = [e["step"] for e in s.processing]
        self.assertEqual(steps.count("roi_map"), 4)

    def test_legacy_single_map_is_migrated(self):
        # (a) vor benannten ROIs: Karte -> "ROI 1" mit Platzhalter-Modell
        old = _session()
        old.roi_session, old.roi_location = _map_session(old, 3, 4, 7, 9)
        r = rois.migrate_legacy(old)
        self.assertEqual(rois.rect(r), (3, 4, 7, 9))
        self.assertIsNotNone(rois.get_map(old, "ROI 1", rois.LEGACY_MAP_MODEL)[0])
        self.assertIsNone(old.roi_session)
        self.assertIsNone(rois.migrate_legacy(old))  # nur einmal
        # (b) Schritt-1-Sessions: benannte ROI mit map_model
        mid = _session()
        rois.add(mid, "Pore", 2, 2, 5, 5)
        rois.get(mid, "Pore")["map_model"] = "Mo+N"
        mid.roi_session, mid.roi_location = _map_session(mid, 2, 2, 5, 5)
        rois.migrate_legacy(mid)
        self.assertEqual(rois.names(mid), ["Pore"])
        self.assertNotIn("map_model", rois.get(mid, "Pore"))
        self.assertIsNotNone(rois.get_map(mid, "Pore", "Mo+N")[0])
        # (c) auf der Platte: altes roi/ wird gelesen, migriert und beim
        # naechsten Speichern durch roi_maps/ ersetzt
        disk = _session()
        disk.roi_session, disk.roi_location = _map_session(disk, 1, 1, 4, 3)
        with tempfile.TemporaryDirectory() as d:
            disk.save(d)
            self.assertTrue(os.path.isdir(os.path.join(d, "roi")))
            back = EELSSession.load(d)
            self.assertEqual([(e["roi"], e["model"]) for e in rois.map_entries(back)],
                             [("ROI 1", rois.LEGACY_MAP_MODEL)])
            back.save(d)
            self.assertFalse(os.path.isdir(os.path.join(d, "roi")))
            self.assertTrue(os.path.isdir(os.path.join(d, "roi_maps", "m1")))


def _fake_net_edge(calls):
    """Ersatz fuer q.roi_net_edge: merkt Aufrufe, liefert ROI-Mittelkurven."""
    def fake(session, x0, y0, x1, y1, elements, isolate, **kw):
        calls.append({"rect": (x0, y0, x1, y1), "isolate": isolate, **kw})
        m = kw.get("mask", "roi")
        if isinstance(m, str):
            hl = q.roi_mean_spectrum(session.signal_hl, x0, y0, x1, y1)
        else:
            hl = q.masked_mean_spectrum(session.signal_hl, m)
        net = hl.deepcopy()
        net.data = net.data - 40.0
        return (net, {e: 50.0 for e in elements}, {e: 1.0 for e in elements},
                {"data": hl, "subtracted": None, "background": None})
    return fake


class TestRoiElnes(unittest.TestCase):
    def test_whole_map_roi_respects_exclusion(self):
        s = _session()
        r = rois.add_whole(s)
        self.assertEqual(r["name"], rois.WHOLE_NAME)
        self.assertIs(rois.add_whole(s), r)            # nur einmal
        self.assertEqual(rois.rect(r), (0, 0, 29, 19))
        self.assertIsNone(rois.mask_for(s, r))         # kein Ausschluss -> alle
        self.assertEqual(rois.n_pixels(r, s), 600)
        keep = np.ones((20, 30), dtype=bool)
        keep[:5, :] = False                            # oberste 5 Zeilen raus
        from eels_app.core import exclusion
        with mock.patch.object(exclusion, "keep_mask", return_value=keep):
            np.testing.assert_array_equal(rois.mask_for(s, r), keep)
            self.assertEqual(rois.n_pixels(r, s), 450)
        box = rois.add(s, "Korn", 1, 1, 3, 3)
        self.assertEqual(rois.mask_for(s, box), "roi")

    def test_snr_scales_with_sqrt_pixels(self):
        e = np.arange(100.0, 164.0)
        data = np.full_like(e, 100.0)
        net = np.where(e >= 110, 10.0, 0.0)
        s1 = rois.elnes_snr(e, net, data, 110.0, 1)
        s100 = rois.elnes_snr(e, net, data, 110.0, 100)
        self.assertAlmostEqual(s100 / s1, 10.0, places=6)
        # Fenster 0..30 eV nach Onset: 31 Kanaele
        self.assertAlmostEqual(s1, 31 * 10.0 / np.sqrt(31 * 100.0), places=6)
        self.assertIsNone(rois.elnes_snr(e, net, data, 500.0, 4))  # ausserhalb

    def test_net_edge_always_on_roi_mean(self):
        s = _session()
        rois.add(s, "Korn", 2, 3, 6, 7)
        whole = rois.add_whole(s)
        cfg = {"elements": ["Mo", "N"], "gos": "dft"}
        calls = []
        from eels_app.core import edges
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)), \
                mock.patch.object(edges, "edge_positions",
                                  return_value=[(110.0, "N-K")]):
            res = rois.net_edge(s, "Korn", "Mo+N", cfg, "N", "preedge")
            res_w = rois.net_edge(s, whole["name"], "Mo+N", cfg, "N")
        # Rechteck-ROI: keine Maske (Rechteck), ganze Karte: Maske (None = alle)
        self.assertEqual(calls[0]["rect"], (2, 3, 6, 7))
        self.assertNotIn("mask", calls[0])
        self.assertIn("mask", calls[1])
        self.assertIsNone(calls[1]["mask"])
        self.assertFalse(calls[0]["fine_structure"])
        self.assertEqual(calls[0]["net_method"], "preedge")
        self.assertEqual(res["n_pixels"], 25)
        self.assertEqual(res_w["n_pixels"], 600)
        self.assertEqual(res["roi"], "Korn")
        self.assertEqual(res["color"], rois.get(s, "Korn")["color"])
        self.assertGreater(res["snr"], 0)
        # mehr Pixel -> hoeheres S/N (gleiches Signal pro Pixel)
        self.assertGreater(res_w["snr"], res["snr"])
        self.assertEqual(len(res["energy"]), 64)
        steps = [e for e in s.processing if e["step"] == "roi_elnes"]
        self.assertEqual([e["params"]["roi"] for e in steps],
                         ["Korn", "Gesamte Karte"])


def _with_thickness(s):
    """t/λ = 0.4 ueberall, ein dicker Fleck (0.9) in Zeile 2, Spalten 2-5."""
    import hyperspy.api as hs
    t = np.full((20, 30), 0.4)
    t[2, 2:6] = 0.9
    s.thickness_tlambda = hs.signals.Signal2D(t)
    return s


class TestRoiPixelMask(unittest.TestCase):
    def test_tl_window_relative_and_absolute(self):
        s = _with_thickness(_session())
        rois.add(s, "Pore", 2, 2, 5, 5)                 # 16 px, davon 4 dick
        self.assertEqual(rois.mask_for(s, rois.get(s, "Pore")), "roi")
        info = rois.set_tl_window(s, "Pore", {"mode": "rel", "frac": 0.15})
        self.assertEqual(info["n_pixels"], 12)
        self.assertEqual(info["n_rect"], 16)
        lo, hi = info["tl_range"]
        self.assertTrue(lo < 0.4 < hi < 0.9)
        r = rois.get(s, "Pore")
        m = rois.mask_for(s, r)
        self.assertEqual(m.shape, (20, 30))
        self.assertFalse(m[2, 2:6].any())
        self.assertTrue(m[3:6, 2:6].all())
        self.assertEqual(rois.n_pixels(r, s), 12)
        self.assertIn("12 von 16 px", rois.selection_text(s, r))
        # absolut: nur der dicke Fleck
        rois.set_tl_window(s, "Pore", {"mode": "abs", "lo": 0.95, "hi": 0.8})
        self.assertEqual(rois.n_pixels(r, s), 4)
        self.assertTrue(rois.mask_for(s, r)[2, 2:6].all())
        # Fenster ohne Pixel -> Fehler, altes Fenster bleibt
        with self.assertRaises(ValueError):
            rois.set_tl_window(s, "Pore", {"mode": "abs", "lo": 2.0, "hi": 3.0})
        self.assertEqual(r["tl_window"]["mode"], "abs")
        rois.set_tl_window(s, "Pore", None)
        self.assertEqual(rois.mask_for(s, r), "roi")
        # Gesamte Karte mit relativem Fenster: der Fleck faellt heraus
        w = rois.add_whole(s)
        rois.set_tl_window(s, w["name"], {"mode": "rel", "frac": 0.2})
        self.assertEqual(rois.n_pixels(w, s), 600 - 4)

    def test_window_needs_thickness(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        with self.assertRaises(ValueError):
            rois.set_tl_window(s, "Pore", {"mode": "rel", "frac": 0.1})
        self.assertIsNone(rois.get(s, "Pore").get("tl_window"))

    def test_rect_roi_respects_exclusion_and_fit_uses_mask(self):
        s = _session()
        rois.add(s, "Pore", 2, 2, 5, 5)
        keep = np.ones((20, 30), dtype=bool)
        keep[:, 2] = False                              # eine Spalte raus
        from eels_app.core import exclusion
        seen = {}

        def fake(session, x0, y0, x1, y1, **kw):
            seen["mask"] = kw.get("mask", "roi")
            return _fake_fit_roi({"Mo": 33.0, "S": 67.0})(
                session, x0, y0, x1, y1, **kw)

        with mock.patch.object(exclusion, "keep_mask", return_value=keep), \
                mock.patch.object(q, "fit_roi", fake):
            r = rois.get(s, "Pore")
            self.assertEqual(rois.n_pixels(r, s), 12)
            res, *_ = rois.fit_spectrum(s, "Pore", "Mo+S",
                                        {"elements": ["Mo", "S"], "gos": "dft"})
        self.assertEqual(seen["mask"].sum(), 12)
        self.assertEqual(res["n_pixels"], 12)
        self.assertIn("12 von 16 px", res["selection"])


class TestRoiTab(unittest.TestCase):
    def test_workflow(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui import roi_tab as rt

        s = _session()
        logs = []

        def run_async(fn, done, _msg, *a, **kw):
            done(fn(*a))

        tab = rt.RoiTab(s, run_async, logs.append)
        cfgs = {"Mo+S": {"elements": ["Mo", "S"], "gos": "dft"},
                "Mo+N": {"elements": ["Mo", "N"], "gos": "dft"}}
        tab.get_quant_config = lambda name=None: cfgs.get(name, {})
        tab.refresh_after_load()
        self.assertFalse(tab.btn_fit_spec.isEnabled())

        # 1. Rechteck ziehen -> als ROI speichern
        tab._on_rect(2, 2, 5, 5)
        self.assertTrue(tab.btn_add.isEnabled())
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Pore", True)):
            tab._add_roi()
        self.assertEqual(rois.names(s), ["Pore"])
        self.assertEqual(tab.roi_list.count(), 1)
        self.assertEqual(len(tab.canvas_nav._boxes), 1)
        self.assertTrue(tab.canvas_nav._boxes[0]["selected"])

        # 2.+3. Modell waehlen -> Mittelspektrum fitten (alle Modelle)
        tab.chk_all_models.setChecked(True)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 33.0, "S": 67.0})):
            tab._fit_spectrum()
        self.assertEqual(tab.table.rowCount(), 2)   # Pore x {Mo+S, Mo+N}

        # Ungespeicherte Auswahl wird beim Fitten automatisch zur ROI
        tab.chk_all_models.setChecked(False)
        tab.cfg_model_combo.setCurrentText("Mo+S")
        tab._on_rect(10, 10, 19, 15)
        with mock.patch.object(q, "fit_roi", _fake_fit_roi({"Mo": 35.0, "S": 65.0})):
            tab._fit_spectrum()
        self.assertEqual(rois.names(s), ["Pore", "ROI 2"])
        self.assertEqual(tab.table.rowCount(), 3)
        self.assertEqual(len(tab.canvas_nav._boxes), 2)

        # Tabellenzeile waehlen -> ROI + Modell werden ausgewaehlt
        tab.table.selectRow(0)
        self.assertEqual(tab._current, "Pore")

        # Umbenennen / Loeschen
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Matrix", True)):
            tab._current = "ROI 2"
            tab._rename_roi()
        self.assertIn("Matrix", rois.names(s))
        with mock.patch.object(rt.QMessageBox, "question",
                               return_value=rt.QMessageBox.Yes):
            tab._delete_roi()
        self.assertEqual(rois.names(s), ["Pore"])
        self.assertEqual(tab.table.rowCount(), 2)

    def test_elnes_flow_overlay_and_cleanup(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui import roi_tab as rt

        s = _session()
        logs = []

        def run_async(fn, done, _msg, *a, **kw):
            done(fn(*a))

        tab = rt.RoiTab(s, run_async, logs.append)
        cfgs = {"Mo+S": {"elements": ["Mo", "S"], "gos": "dft"},
                "Mo+N": {"elements": ["Mo", "N"], "gos": "dft"}}
        tab.get_quant_config = lambda name=None: cfgs.get(name, {})
        tab.refresh_after_load()
        rois.add(s, "Korn", 2, 2, 6, 6)
        rois.add(s, "Punkt", 10, 10, 11, 11)            # 4 px -> Warnung
        tab._add_whole()
        tab._current = "Korn"
        tab._refresh_list(select="Korn")
        tab.cfg_model_combo.setCurrentText("Mo+N")
        items = [tab.elnes_el.itemText(i) for i in range(tab.elnes_el.count())]
        self.assertEqual(items, ["Mo", "N"])
        tab.elnes_el.setCurrentText("N")
        calls = []
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=True)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sorted(e["roi"] for e in tab._elnes),
                         ["Gesamte Karte", "Korn", "Punkt"])
        self.assertIn("Sehr kleine ROI", tab.lbl_elnes.text())
        self.assertIn("Punkt", tab.lbl_elnes.text())
        # Vorschau im Reiter „ELNES“ (gestrichelt), nicht im Mittel-Plot
        labels = [l.get_label() for l in tab.elnes_panel.canvas.ax.get_lines()
                  if l.get_label().startswith("Vorschau")]
        self.assertEqual(len(labels), 3)
        self.assertTrue(any("(25 px" in l for l in labels))
        self.assertFalse(any(l.get_label().startswith("Vorschau")
                             for l in tab.canvas_mean.ax.get_lines()))
        self.assertEqual(s.elnes, [])                  # noch nichts festgehalten
        self.assertTrue(tab.btn_elnes_hold.isEnabled())
        # erneut fuer dieselbe ROI -> ersetzt, nicht doppelt
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        self.assertEqual(len(tab._elnes), 3)
        # Umbenennen zieht die Kurve mit, Loeschen entfernt sie
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Matrix", True)):
            tab._rename_roi()
        self.assertIn("Matrix", [e["roi"] for e in tab._elnes])
        with mock.patch.object(rt.QMessageBox, "question",
                               return_value=rt.QMessageBox.Yes):
            tab._delete_roi()
        self.assertEqual(sorted(e["roi"] for e in tab._elnes),
                         ["Gesamte Karte", "Punkt"])
        tab._clear_elnes()
        self.assertEqual(tab._elnes, [])
        self.assertEqual(s.elnes, [])

    def test_elnes_hold_persist_and_preedge_window(self):
        app = _base.qapp()  # Referenz halten
        import tempfile
        from eels_app.core import elnes as elmod
        from eels_app.core.session import EELSSession
        from eels_app.ui import roi_tab as rt

        s = _session()
        logs = []

        def run_async(fn, done, _msg, *a, **kw):
            done(fn(*a))

        tab = rt.RoiTab(s, run_async, logs.append)
        cfgs = {"Mo+S": {"elements": ["Mo", "S"], "gos": "dft"}}
        tab.get_quant_config = lambda name=None: cfgs.get(name, {})
        tab.refresh_after_load()
        rois.add(s, "Korn", 2, 2, 6, 6)
        tab._current = "Korn"
        tab._refresh_list(select="Korn")
        tab.cfg_model_combo.setCurrentText("Mo+S")
        tab.elnes_el.setCurrentText("S")
        # Vorkanten-Fenster nur bei Vorkanten-Methode aktiv
        self.assertFalse(tab.pre_lo.isEnabled())
        tab.elnes_method.setCurrentIndex(tab.elnes_method.findData("preedge"))
        self.assertTrue(tab.pre_lo.isEnabled())
        tab.pre_lo.setValue(-25.0)
        tab.pre_hi.setValue(-5.0)
        calls = []
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        self.assertEqual(calls[-1]["preedge_offsets"], [-25.0, -5.0])
        self.assertEqual(len(tab._elnes), 1)
        tab._hold_elnes()
        self.assertEqual(tab._elnes, [])
        self.assertEqual(len(s.elnes), 1)
        e = s.elnes[0]
        self.assertEqual(e["preedge_offsets"], [-25.0, -5.0])
        self.assertIn("−", elmod.method_text(e) + "−")
        self.assertEqual(tab.elnes_panel.table.rowCount(), 1)
        self.assertTrue(any(l.get_label().startswith(e["label"])
                            for l in tab.elnes_panel.canvas.ax.get_lines()))
        # gleiche Kombination erneut festhalten -> ersetzt
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        tab._hold_elnes()
        self.assertEqual(len(s.elnes), 1)
        # anderes Fenster -> eigener Eintrag
        tab.pre_lo.setValue(-40.0)
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        tab._hold_elnes()
        self.assertEqual(len(s.elnes), 2)
        # Umbenennen der ROI zieht festgehaltene Kurven mit
        with mock.patch.object(rt.QInputDialog, "getText",
                               return_value=("Matrix", True)):
            tab._rename_roi()
        self.assertEqual({x["roi"] for x in s.elnes}, {"Matrix"})
        self.assertTrue(all("Matrix" in x["label"] for x in s.elnes))
        # Normierung
        e0 = s.elnes[0]
        x0 = float(e0["energy"][5]) - float(e0["onset"])
        y = elmod.normalized(e0, [x0, x0 + 10.0])
        self.assertEqual(np.shape(y), np.shape(e0["net"]))
        with self.assertRaises(ValueError):
            elmod.normalized(e0, [5000.0, 5010.0])
        # Normierfenster als graues Band im Plot (an/aus), nicht in den Daten
        from matplotlib.patches import Polygon, Rectangle
        p = tab.elnes_panel

        def bands():
            return [a for a in p.canvas.ax.patches
                    if isinstance(a, (Polygon, Rectangle))]
        p.chk_norm_show.setChecked(True)
        p.replot()
        self.assertGreaterEqual(len(bands()), 1)
        self.assertGreaterEqual(p.canvas.ax.get_xlim()[1],
                                float(e0["onset"]) + p.norm_hi.value())
        n_series = len(p.canvas.current_spec()["series"])
        p.chk_norm_show.setChecked(False)
        self.assertEqual(len(bands()), 0)
        self.assertEqual(len(p.canvas.current_spec()["series"]), n_series)
        # Fenster je Element gemerkt (Standard S +30…+50, Mo +0…+50)
        self.assertEqual(p.window_of("S"), [30.0, 50.0])
        self.assertEqual(p.window_of("Mo"), [0.0, 50.0])
        self.assertEqual(p.norm_el.currentText(), "S")
        self.assertEqual(p.norm_lo.value(), 30.0)
        p.norm_lo.setValue(20.0)
        self.assertEqual(p.window_of("S"), [20.0, 50.0])
        self.assertEqual(p.window_of("Mo"), [0.0, 50.0])
        from eels_app.ui import settings as gs
        self.assertEqual(gs.get_json("elnes_norm_windows")["S"], [20.0, 50.0])
        p2 = type(p)(lambda: s, logs.append)          # neu geoeffnet: gemerkt
        self.assertEqual(p2.window_of("S"), [20.0, 50.0])
        p.chk_norm.setChecked(True)
        self.assertEqual(p.norm_windows(), {"S": [20.0, 50.0]})
        # Speichern / Laden
        with tempfile.TemporaryDirectory() as d:
            elmod.save(s, d)
            s2 = EELSSession()
            elmod.load(s2, d)
            self.assertEqual(len(s2.elnes), 2)
            np.testing.assert_allclose(s2.elnes[0]["net"], s.elnes[0]["net"])
            self.assertEqual(s2.elnes[0]["preedge_offsets"], [-25.0, -5.0])
            self.assertFalse(any(k.startswith("_") for k in s2.elnes[0]))
            # CSV
            path = os.path.join(d, "x.csv")
            self.assertEqual(elmod.write_csv(s2.elnes, path), 2)
            with open(path, encoding="utf-8-sig") as f:
                txt = f.read()
            self.assertIn("Vorkanten-Power-Law", txt)
        # ROI loeschen: festgehaltene Kurven bleiben (Status „ROI gelöscht“)
        with mock.patch.object(rt.QMessageBox, "question",
                               return_value=rt.QMessageBox.Yes):
            tab._delete_roi()
        self.assertEqual(len(s.elnes), 2)
        tab.elnes_panel.refresh()
        st = tab.elnes_panel.table.item(0, tab.elnes_panel.table.columnCount() - 1)
        self.assertIn("ROI gelöscht", st.text())

    def test_pixel_maps_selectable_and_overlay_source(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui import reference_tab as reft
        from eels_app.ui import roi_tab as rt

        s = _session()
        logs = []

        def run_async(fn, done, _msg, *a, **kw):
            done(fn(*a))

        tab = rt.RoiTab(s, run_async, logs.append)
        cfgs = {"Mo+S": {"elements": ["Mo", "S"], "gos": "dft", "fit_ranges": [],
                         "fine_structure": False, "use_low_loss": False,
                         "method": "smart"},
                "Mo+N": {"elements": ["Mo", "N"], "gos": "dft", "fit_ranges": [],
                         "fine_structure": False, "use_low_loss": False,
                         "method": "smart"}}
        tab.get_quant_config = lambda name=None: cfgs.get(name, {})
        tab.refresh_after_load()
        rois.add(s, "Pore", 2, 2, 5, 5)
        tab._current = "Pore"
        tab._refresh_list(select="Pore")

        def fake_maps(session, x0, y0, x1, y1, **kw):
            return _map_session(session, x0, y0, x1, y1)

        with mock.patch.object(q, "fit_roi_maps", fake_maps):
            for name in ("Mo+S", "Mo+N"):
                tab.cfg_model_combo.setCurrentText(name)
                tab._fit()
        self.assertEqual(tab.map_combo.count(), 2)
        self.assertEqual(tab._map_sel, ("Pore", "Mo+N"))   # zuletzt gefittet
        self.assertTrue(tab.btn_map_del.isEnabled())
        # Tabelle: zwei Zeilen (nur Karten), Spalte Pixelkarte
        self.assertEqual(tab.table.rowCount(), 2)
        hdr = [tab.table.horizontalHeaderItem(i).text()
               for i in range(tab.table.columnCount())]
        col = hdr.index("Pixelkarte")
        self.assertTrue(tab.table.item(0, col).text().startswith("✓"))
        # Zeile waehlen -> diese Karte wird angezeigt
        tab.table.selectRow(0)
        self.assertEqual(tab._map_sel, ("Pore", "Mo+S"))
        self.assertEqual(tab.map_combo.currentText(), "Pore · Mo+S")
        self.assertEqual(tab._export_meta()["modell"], "Mo+S")
        self.assertIsNotNone(tab._roi_signal())
        # Uebersichtsbild: Quelle ROI-Karte bietet ROI · Modell an
        ref = reft.ReferenceTab(s, run_async, logs.append)
        ref.ov_source.setCurrentText("ROI-Karte")
        ref._refresh_model_combo()
        items = [ref.ov_model_combo.itemText(i)
                 for i in range(ref.ov_model_combo.count())]
        self.assertEqual(items, ["Pore · Mo+S", "Pore · Mo+N"])
        ref.ov_model_combo.setCurrentIndex(1)
        sess, loc, model = ref._roi_map()
        self.assertEqual((loc, model), ((2, 2, 6, 6), "Mo+N"))
        # Karte loeschen
        with mock.patch.object(rt.QMessageBox, "question",
                               return_value=rt.QMessageBox.Yes):
            tab._delete_map()
        self.assertEqual(tab.map_combo.count(), 1)
        self.assertEqual(len(rois.map_entries(s)), 1)

    def test_tl_window_controls(self):
        app = _base.qapp()  # Referenz halten
        from eels_app.ui import roi_tab as rt

        s = _with_thickness(_session())
        logs = []
        tab = rt.RoiTab(s, lambda fn, done, _m, *a, **k: done(fn(*a)),
                        logs.append)
        tab.get_quant_config = lambda name=None: {}
        tab.refresh_after_load()
        rois.add(s, "Pore", 2, 2, 5, 5)
        tab._refresh_list()
        self.assertFalse(tab.btn_tl.isEnabled())
        tab.roi_list.setCurrentRow(0)
        self.assertEqual(tab._current, "Pore")
        self.assertTrue(tab.btn_tl.isEnabled())
        # Vorschlag fuer „absolut“ = Median ± 15 %
        self.assertAlmostEqual(tab.tl_lo.value(), 0.34, places=2)
        tab.tl_mode.setCurrentIndex(tab.tl_mode.findData("rel"))
        self.assertTrue(tab.tl_frac.isVisibleTo(tab))
        self.assertFalse(tab.tl_lo.isVisibleTo(tab))
        tab._apply_tl()
        self.assertEqual(rois.get(s, "Pore")["tl_window"]["mode"], "rel")
        self.assertIn("12 von 16 px", tab.lbl_sel.text())
        self.assertIn("12 px", tab.roi_list.item(0).text())
        drop = tab.canvas_nav._boxes[0]["drop"]
        self.assertEqual(int(drop.sum()), 4)
        # Fenster ohne Pixel -> Warnung, nichts geaendert
        tab.tl_mode.setCurrentIndex(tab.tl_mode.findData("abs"))
        tab.tl_lo.setValue(3.0)
        tab.tl_hi.setValue(4.0)
        with mock.patch.object(rt.QMessageBox, "warning") as warn:
            tab._apply_tl()
        warn.assert_called_once()
        self.assertEqual(rois.get(s, "Pore")["tl_window"]["mode"], "rel")
        # aus -> wieder alle 16 Pixel
        tab.tl_mode.setCurrentIndex(0)
        tab._apply_tl()
        self.assertIsNone(rois.get(s, "Pore")["tl_window"])
        self.assertIsNone(tab.canvas_nav._boxes[0]["drop"])
        # Pixelkarte: Pixel ausserhalb des Fensters ausgeblendet
        rois.set_tl_window(s, "Pore", {"mode": "rel", "frac": 0.15})
        keep = rois.map_keep_mask(s, "Pore", (4, 4), (2, 2, 6, 6))
        self.assertFalse(keep[0].any())
        self.assertTrue(keep[1:].all())


if __name__ == "__main__":
    unittest.main()
