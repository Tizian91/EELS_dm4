"""Gemeinsame Test-Basis: Offscreen-Qt, dask-Fix, Sample-Daten, Fixtures.

Kein pytest in der Umgebung -> Tests laufen mit ``unittest``. Dieses Modul
wird als erstes importiert und richtet die Umgebung ein (Offscreen-Qt,
matplotlib-Backend, dask-Workaround via ``import eels_app``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Offscreen-Qt VOR jedem Qt-Import.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import matplotlib

matplotlib.use("QtAgg")
import matplotlib.pyplot as _plt

_plt.ion()

# Projektwurzel auf den Pfad + eels_app importieren (löst configure_runtime aus).
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eels_app  # noqa: E402,F401 - Nebeneffekt: dask/distributed-Fix

# GUI-Einstellungen (QSettings) der Tests in eine temporaere INI-Datei lenken -
# sonst lesen/schreiben Tests die echten Einstellungen des Benutzers
# (z. B. gemerkte ELNES-Normierfenster, zuletzt genutzte Ordner).
import tempfile as _tempfile  # noqa: E402

from PyQt5.QtCore import QSettings as _QSettings  # noqa: E402

from eels_app.ui import settings as _gui_settings  # noqa: E402

_SETTINGS_INI = os.path.join(_tempfile.mkdtemp(prefix="eels_test_"), "gui.ini")
_gui_settings._settings = lambda: _QSettings(_SETTINGS_INI, _QSettings.IniFormat)

SAMPLE = ROOT / "Sample" / "0sccm_prestine"

# Langsame (datenabhängige) Tests bei FAST=1 überspringen.
FAST = bool(os.environ.get("FAST"))


def qapp():
    """Einzelne QApplication für GUI-Tests."""
    from PyQt5.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def have_sample() -> bool:
    return (SAMPLE / "LL.dm4").exists() and (SAMPLE / "HL.dm4").exists()


def load_small(name: str, x: int = 6, y: int = 2):
    """Kleiner Navigations-Ausschnitt eines Sample-Signals (schnell)."""
    from eels_app.core import preprocessing as pp

    sig = pp.load_signal(str(SAMPLE / f"{name}.dm4"))
    return sig.inav[0:x, 0:y]


def prepared_session(deconv: bool = False):
    """Session mit LL+HL (kleiner Ausschnitt), ZLP ausgerichtet."""
    from eels_app.core import preprocessing as pp
    from eels_app.core.session import EELSSession

    s = EELSSession("test")
    s.signal_ll = load_small("LL")
    s.signal_hl = load_small("HL")
    pp.align_zlp(s, -5.0, 5.0, calibrate=True, also_align_hl=True, n_iter=1)
    if deconv:
        pp.deconvolve(s, e_start=-5.0, e_stop=120.0, add_zlp=True)
    return s
