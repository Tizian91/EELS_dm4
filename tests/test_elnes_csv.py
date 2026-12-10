"""ELNES-CSV: optionale Spalten Daten / abgezogen / Untergrund."""

import os
import tempfile
import unittest

import numpy as np

from eels_app.core import elnes as elmod


def _entry(label, with_bg=True):
    x = np.linspace(390.0, 460.0, 71)
    sub = 0.5 + 0.0 * x
    net = np.where(x >= 400.0, 1.0, 0.0)
    return {"label": label, "roi": "R", "model": "M", "element": "N",
            "method": "model", "onset": 400.0, "energy": x, "net": net,
            "data": net + sub, "subtracted": sub,
            "background": (0.3 + 0.0 * x) if with_bg else None}


def _read(path):
    with open(path, encoding="utf-8-sig") as f:
        return [ln.split(";") for ln in f.read().splitlines()]


class TestElnesCsv(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".csv")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def test_default_only_net(self):
        elmod.write_csv([_entry("a")], self.path)
        rows = _read(self.path)
        head = next(r for r in rows if r[0] == "Energie (eV)")
        self.assertEqual(head, ["Energie (eV)", "Netto · a"])

    def test_with_sub_columns_aligned_and_normalized(self):
        items = [_entry("a"), _entry("b", with_bg=False)]
        elmod.write_csv(items, self.path, {"N": [30.0, 50.0]}, with_sub=True)
        rows = _read(self.path)
        head = next(r for r in rows if r[0] == "Energie (eV)")
        self.assertEqual(head, ["Energie (eV)", "Netto · a", "Daten · a",
                                "abgezogen · a", "Untergrund · a",
                                "Energie (eV)", "Netto · b", "Daten · b",
                                "abgezogen · b"])
        # Kopfzeilen auf Spaltenblock ausgerichtet
        name = next(r for r in rows if r[0] == "Name")
        self.assertEqual(name[:2], ["Name", "a"])
        self.assertEqual(name[5:7], ["Name", "b"])
        kurven = next(r for r in rows if r[0] == "Kurven")
        self.assertEqual(kurven[1], "Netto, Daten, abgezogen, Untergrund")
        # Netto = Daten - abgezogen, gleicher Normierfaktor
        i = rows.index(head)
        num = lambda s: float(s.replace(",", "."))
        for r in rows[i + 1:]:
            self.assertEqual(len(r), len(head))
            self.assertAlmostEqual(num(r[1]), num(r[2]) - num(r[3]), places=5)
        # Netto im Fenster normiert: Flaeche 20 eV * 1 -> 1/20
        last = rows[-1]
        self.assertAlmostEqual(num(last[1]), 1 / 20, places=3)


if __name__ == "__main__":
    unittest.main()
