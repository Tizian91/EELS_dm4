"""Modell-Vorlagen: Speichern/Laden, Fingerabdruck, Uebernahme in die GUI."""

import json
import os
import tempfile
import unittest
from unittest import mock

from . import _base

from eels_app.core import model_template as mt

PARAMS = {
    "elements": ["Mo", "S"], "fit_only_elements": ["C"], "gos": "dft",
    "fine_structure": False, "use_low_loss": True, "free_edge_onsets": None,
    "explicit": True, "fit_ranges_text": "", "bg_range_text": "130-155",
    "edge_ranges_text": "190-225, 245-360", "method": "smart (robust)",
    "beam_energy": 200.0, "convergence_angle": None, "collection_angle": 0.0,
    "source_signal": "pca", "mlls": False,
    "calibration": {"enabled": True, "k_factors": {"Mo": 1.1, "S": 1.0},
                    "reference_text": "Mo=33, S=67", "use_mask": True,
                    "something_else": 5},
    "display": {"cmap": "viridis"},   # gehoert NICHT zur Vorlage
}


class TestFingerprint(unittest.TestCase):
    def test_extract_drops_display(self):
        s = mt.extract_settings(PARAMS)
        self.assertNotIn("display", s)
        self.assertNotIn("something_else", s["calibration"])

    def test_cosmetic_changes_keep_fingerprint(self):
        a = mt.extract_settings(PARAMS)
        b = dict(a, edge_ranges_text="190-225 ,  245-360",
                 elements=["S", "Mo"], method="smart",
                 fit_ranges_text="egal im expliziten Modus",
                 collection_angle=None)
        self.assertEqual(mt.fingerprint(a), mt.fingerprint(b))

    def test_real_changes_detected(self):
        a = mt.extract_settings(PARAMS)
        for key, val, label in (
                ("edge_ranges_text", "190-230, 245-360", "Kanten-Bereiche"),
                ("gos", "hydrogenic", "GOS"),
                ("source_signal", "raw", "Fit-Signal"),
                ("use_low_loss", False, "Low-Loss einbinden"),
                ("calibration", {"enabled": False}, "Kalibrierung (k-Faktoren)")):
            b = dict(a, **{key: val})
            self.assertNotEqual(mt.fingerprint(a), mt.fingerprint(b), key)
            self.assertEqual(mt.differences(a, b), [label])

    def test_roundtrip_and_validation(self):
        tpl = mt.make_template(PARAMS, "MoS2 Standard")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.eelsmodel.json")
            mt.save_template(p, tpl)
            back = mt.load_template(p)
            self.assertEqual(back["fingerprint"], tpl["fingerprint"])
            self.assertFalse(back["edited"])
            # von Hand veraendert -> erkannt
            with open(p, encoding="utf-8") as f:
                raw = json.load(f)
            raw["settings"]["gos"] = "hydrogenic"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(raw, f)
            self.assertTrue(mt.load_template(p)["edited"])
            # fremde Datei
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"foo": 1}, f)
            with self.assertRaises(ValueError):
                mt.load_template(p)

    def test_status(self):
        tpl = mt.make_template(PARAMS, "X")
        info = {"name": "X", "fingerprint": tpl["fingerprint"],
                "settings": tpl["settings"]}
        self.assertIsNone(mt.template_status(tpl["settings"], None))
        self.assertTrue(mt.template_status(tpl["settings"], info)["unchanged"])
        st = mt.template_status(dict(tpl["settings"], gos="dirac"), info)
        self.assertFalse(st["unchanged"])
        self.assertEqual(st["differences"], ["GOS"])


class TestTemplateGui(unittest.TestCase):
    def test_save_then_load_into_new_session(self):
        app = _base.qapp()  # Referenz halten, sonst wird die App sofort freigegeben
        from eels_app.core.session import EELSSession
        from eels_app.ui import quant_tab as qtab

        def run_async(fn, done, _msg, *a):
            done(fn(*a))

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "mos2.eelsmodel.json")
            # Probe 1: Modell einstellen und als Vorlage speichern
            t1 = qtab.QuantTab(EELSSession("p1"), run_async, lambda m: None)
            t1._refresh_model_combo()
            t1.elements_edit.setText("Mo, S")
            t1.fit_only_edit.setText("C")
            t1.mode.setCurrentIndex(1)
            t1.bg_range.setText("130-155")
            t1.edge_ranges.setText("190-225, 245-360")
            t1.gos.setCurrentText("hydrogenic")
            with mock.patch.object(qtab.QFileDialog, "getSaveFileName",
                                   return_value=(path, "")), \
                 mock.patch("PyQt5.QtWidgets.QInputDialog.getText",
                            return_value=("MoS2 Standard", True)):
                t1._save_template()
            self.assertTrue(os.path.exists(path))
            self.assertIn("unverändert", t1.lbl_template.text())
            fp = mt.load_template(path)["fingerprint"]

            # Probe 2: frische Session, Vorlage laden -> identische Felder
            s2 = EELSSession("p2")
            t2 = qtab.QuantTab(s2, run_async, lambda m: None)
            t2._refresh_model_combo()
            with mock.patch.object(qtab.QFileDialog, "getOpenFileName",
                                   return_value=(path, "")), \
                 mock.patch.object(qtab.QMessageBox, "information"):
                t2._load_template()
            self.assertEqual(s2.active_model_name(), "MoS2 Standard")
            self.assertEqual(t2.elements_edit.text(), "Mo, S")
            self.assertEqual(t2.fit_only_edit.text(), "C")
            self.assertEqual(t2.edge_ranges.text(), "190-225, 245-360")
            self.assertEqual(t2.gos.currentText(), "hydrogenic")
            self.assertTrue(t2._is_explicit())
            self.assertIn(fp, t2.lbl_template.text())
            self.assertIn("unverändert", t2.lbl_template.text())

            # Aenderung -> Warnung mit Namen der Einstellung
            t2.edge_ranges.setText("190-230, 245-360")
            self.assertIn("Kanten-Bereiche", t2.lbl_template.text())
            # Vorlagen-Zuordnung ueberlebt Modellwechsel (UI -> Modell sichern)
            t2.edge_ranges.setText("190-225, 245-360")
            t2._save_ui_to_model()
            self.assertEqual(s2.quant_params["template"]["fingerprint"], fp)


if __name__ == "__main__":
    unittest.main()
