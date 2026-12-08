"""Tabellen-Export der angezeigten Graphen (core/export.write_spec_csv)."""

import csv
import os
import tempfile
import unittest

import numpy as np

from . import _base  # noqa: F401 - Umgebungs-Setup

from eels_app.core.export import write_spec_csv


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


class TestSpecCsv(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_spectrum_shared_axis(self):
        x = np.array([100.0, 100.5, 101.0])
        spec = {"kind": "spectrum", "xlabel": "Energy loss (eV)",
                "series": [(x, np.array([1.0, 2.0, np.nan]), "Daten"),
                           (x, np.array([0.5, 1.5, 2.5]), "Modell")]}
        p = os.path.join(self.dir, "s.csv")
        write_spec_csv(spec, p)
        rows = _read(p)
        self.assertEqual(rows[0], ["Energy loss (eV)", "Daten", "Modell"])
        self.assertEqual(rows[1], ["100", "1", "0.5"])
        self.assertEqual(rows[3], ["101", "", "2.5"])     # NaN -> leer
        self.assertEqual(len(rows), 4)

    def test_spectrum_different_axes(self):
        spec = {"kind": "spectrum", "xlabel": "E",
                "series": [(np.array([0.0, 1.0, 2.0]), np.array([1.0, 2.0, 3.0]), "HL"),
                           (np.array([5.0, 6.0]), np.array([7.0, 8.0]), "LL")]}
        p = os.path.join(self.dir, "d.csv")
        write_spec_csv(spec, p)
        rows = _read(p)
        self.assertEqual(rows[0], ["E (HL)", "HL", "E (LL)", "LL"])
        self.assertEqual(rows[3], ["2", "3", "", ""])      # LL kuerzer -> leer

    def test_maps_long_format_with_mask(self):
        a = np.array([[1.0, 2.0], [3.0, 4.0]])
        mask = np.array([[True, False], [True, True]])
        spec = {"kind": "maps", "maps": {"N": a, "Mo": a * 10}, "mask": mask}
        p = os.path.join(self.dir, "m.csv")
        write_spec_csv(spec, p)
        rows = _read(p)
        self.assertEqual(rows[0], ["x (px)", "y (px)", "N", "Mo", "Maske (1=behalten)"])
        self.assertEqual(rows[2], ["1", "0", "2", "20", "0"])   # x=1, y=0
        self.assertEqual(len(rows), 5)

    def test_no_spec(self):
        with self.assertRaises(ValueError):
            write_spec_csv(None, os.path.join(self.dir, "x.csv"))


if __name__ == "__main__":
    unittest.main()
