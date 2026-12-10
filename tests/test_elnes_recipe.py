"""ELNES-Rezepte: Format, Fingerabdruck, Abweichungen, Session, GUI."""

import json
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from . import _base

from eels_app.core import elnes as elmod
from eels_app.core import elnes_recipe as erm
from eels_app.core import quantification as q
from eels_app.core import rois
from eels_app.core.session import EELSSession

from .test_rois import _fake_net_edge, _session

def _rd(p, enc="utf-8"):
    with open(p, encoding=enc) as f:
        return f.read()


def _wj(p, obj):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f)


ELS = {"N": {"method": "model", "norm": [30, 50],
             "model": {"name": "MoN", "fingerprint": "abc"}},
       "S": {"method": "preedge", "preedge": [-30, -3], "norm": [50, 30]}}


class TestRecipeCore(unittest.TestCase):
    def test_make_fingerprint_and_file_roundtrip(self):
        r = erm.make("Std", ELS)
        self.assertEqual(r["elements"]["S"]["norm"], [30.0, 50.0])   # sortiert
        self.assertNotIn("preedge", r["elements"]["N"])
        # Fingerabdruck unabhaengig von Schreibweise
        same = {"S": {"method": "preedge", "preedge": [-3.0, -30.0],
                      "norm": [30.0, 50.0]},
                "N": {"method": "model", "norm": [30.0, 50.0], "preedge": [-9, -1],
                      "model": {"fingerprint": "abc"}}}
        self.assertEqual(erm.fingerprint(same), r["fingerprint"])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.json")
            erm.save_file(p, r)
            back = erm.load_file(p)
            self.assertFalse(back["edited"])
            self.assertEqual(back["fingerprint"], r["fingerprint"])
            raw = json.loads(_rd(p))
            raw["elements"]["S"]["norm"] = [20, 50]
            _wj(p, raw)
            self.assertTrue(erm.load_file(p)["edited"])
            _wj(p, {"format": "x"})
            with self.assertRaises(ValueError):
                erm.load_file(p)

    def test_differences_and_entry_status(self):
        r = erm.make("Std", ELS)
        self.assertEqual(erm.differences(r, "S", "preedge", [-30, -3], None,
                                         norm=[30, 50]), [])
        d = erm.differences(r, "S", "preedge", [-25, -3], None, norm=[20, 50])
        self.assertEqual(len(d), 2)
        self.assertIn("Vorkanten-Fenster", d[0])
        self.assertIn("Normierfenster", d[1])
        self.assertEqual(erm.differences(r, "S", "model", None, None), ["Methode"])
        self.assertIn("Modell-Einstellungen", erm.differences(
            r, "N", "model", None, "zzz")[0])
        self.assertEqual(erm.differences(r, "Mo", "model"), ["Mo nicht im Rezept"])
        st = erm.stamp(r, "S", "preedge", [-30, -3], "zzz")
        self.assertEqual(st["recipe_diff"], [])
        self.assertEqual(st["recipe"]["norm"], [30.0, 50.0])
        e = dict(st)
        self.assertEqual(erm.entry_status(e, [30, 50]), (True, []))
        ok, diffs = erm.entry_status(e, None)
        self.assertFalse(ok)
        self.assertEqual(diffs, ["Normierung aus"])
        self.assertEqual(erm.entry_status({}, [30, 50]), (None, []))

    def test_session_persistence_and_csv(self):
        s = EELSSession("r")
        r = erm.make("Std", ELS)
        erm.set_active(s, r, "x.json")
        self.assertEqual(s.processing[-1]["step"], "elnes_recipe")
        with tempfile.TemporaryDirectory() as d:
            erm.save_session(s, d)
            s2 = EELSSession("r2")
            erm.load_session(s2, d)
            self.assertEqual(s2.elnes_recipe["fingerprint"], r["fingerprint"])
            erm.set_active(s, None)
            erm.save_session(s, d)
            self.assertFalse(os.path.exists(os.path.join(d, erm.RECIPE_FILE)))
            # CSV-Kopfzeilen
            x = np.linspace(380, 460, 81)
            e = {"label": "a", "element": "S", "onset": 400.0, "energy": x,
                 "net": np.where(x >= 400, 1.0, 0.0)}
            e.update(erm.stamp(r, "S", "preedge", [-30, -3], None))
            p = os.path.join(d, "x.csv")
            elmod.write_csv([e], p, {"S": [20.0, 50.0]})
            txt = _rd(p, "utf-8-sig")
            self.assertIn("Rezept;Std", txt)
            self.assertIn(f"Rezept-Fingerabdruck;{r['fingerprint']}", txt)
            self.assertIn("abweichend: Normierfenster", txt)
            elmod.write_csv([e], p, {"S": [30.0, 50.0]})
            self.assertIn("entspricht Rezept",
                          _rd(p, "utf-8-sig"))


class TestRecipeGui(unittest.TestCase):
    def setUp(self):
        from eels_app.ui import settings as gs
        self._gs = gs
        self._saved = gs.get_json("elnes_norm_windows", {})

    def tearDown(self):
        # gemerkte Normierfenster nicht in andere Tests tragen
        self._gs.set_json("elnes_norm_windows", self._saved or {})

    def test_load_apply_warn_and_stamp(self):
        app = _base.qapp()  # noqa: F841 - Referenz halten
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
        tab.elnes_el.setCurrentText("Mo")
        self.assertEqual(tab.lbl_recipe.text(), "Rezept: keins")
        r = erm.make("Std", {"S": {"method": "preedge", "preedge": [-25, -4],
                                   "norm": [35, 55]},
                             "Mo": {"method": "model", "norm": [0, 50]}})
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "std.json")
            erm.save_file(p, r)
            with mock.patch.object(rt.QFileDialog, "getOpenFileName",
                                   return_value=(p, "")):
                tab._load_recipe()
        self.assertEqual(s.elnes_recipe["name"], "Std")
        self.assertEqual(s.elnes_recipe["fingerprint"], r["fingerprint"])
        self.assertEqual(tab.elnes_panel.window_of("S"), [35.0, 55.0])
        self.assertTrue(tab.lbl_recipe.text().startswith("✓"))
        # Element S waehlen -> Methode und Fenster aus dem Rezept
        tab.elnes_el.setCurrentText("S")
        self.assertEqual(tab.elnes_method.currentData(), "preedge")
        self.assertEqual((tab.pre_lo.value(), tab.pre_hi.value()), (-25.0, -4.0))
        self.assertTrue(tab.lbl_recipe.text().startswith("✓"))
        # Abweichung -> Warnung, nicht gesperrt
        tab.pre_lo.setValue(-30.0)
        self.assertTrue(tab.lbl_recipe.text().startswith("⚠"))
        self.assertIn("Vorkanten-Fenster", tab.lbl_recipe.text())
        calls = []
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        self.assertEqual(calls[-1]["preedge_offsets"], [-30.0, -4.0])
        self.assertTrue(any("weicht vom Rezept" in m for m in logs))
        tab._hold_elnes()
        e = s.elnes[-1]
        self.assertEqual(e["recipe"]["name"], "Std")
        self.assertTrue(e["recipe_diff"])
        col = tab.elnes_panel.table.columnCount() - 2      # Spalte „Rezept“
        self.assertTrue(tab.elnes_panel.table.item(0, col).text().startswith("⚠"))
        # zurueck auf Rezept -> passt; neu festhalten ersetzt den Eintrag
        tab.pre_lo.setValue(-25.0)
        self.assertTrue(tab.lbl_recipe.text().startswith("✓"))
        with mock.patch.object(q, "roi_net_edge", _fake_net_edge(calls)):
            tab._compute_elnes(all_rois=False)
        tab._hold_elnes()
        self.assertEqual(len(s.elnes), 2)   # anderes Fenster = eigener Eintrag
        ok = [x for x in s.elnes if not x["recipe_diff"]]
        self.assertEqual(len(ok), 1)
        # Normierfenster im Panel verstellen -> Warnung
        tab.elnes_panel.norm_el.setCurrentText("S")
        tab.elnes_panel.norm_lo.setValue(20.0)
        self.assertIn("Normierfenster", tab.lbl_recipe.text())
        # Session speichern/laden behaelt das Rezept, Loesen entfernt es
        with tempfile.TemporaryDirectory() as d:
            s.save(d)
            s2 = EELSSession.load(d)
        self.assertEqual(s2.elnes_recipe["fingerprint"], r["fingerprint"])
        tab._release_recipe()
        self.assertIsNone(s.elnes_recipe)
        self.assertEqual(tab.lbl_recipe.text(), "Rezept: keins")

    def test_save_dialog_builds_recipe(self):
        app = _base.qapp()  # noqa: F841
        from eels_app.ui.elnes_recipe_dialog import ElnesRecipeDialog

        rows = [{"element": "S", "method": "preedge", "preedge": [-30, -3],
                 "norm": [30, 50]},
                {"element": "Mo", "method": "model", "norm": [0, 50],
                 "include": False}]
        dlg = ElnesRecipeDialog(rows, name="X",
                                model={"name": "M", "fingerprint": "f1"})
        dlg._accept()
        self.assertIsNotNone(dlg.recipe)
        self.assertEqual(list(dlg.recipe["elements"]), ["S"])
        self.assertEqual(dlg.recipe["elements"]["S"]["model"]["fingerprint"], "f1")
        dlg2 = ElnesRecipeDialog(rows, name="")
        dlg2._accept()
        self.assertIsNone(dlg2.recipe)
        self.assertIn("Namen", dlg2.lbl_err.text())


if __name__ == "__main__":
    unittest.main()
