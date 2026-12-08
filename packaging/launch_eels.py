"""Starter fuer die gepackte EELS-GUI (PyInstaller-exe).

Bereitet vor dem Import von HyperSpy/numba die Laufzeit der exe vor und startet
dann ``eels_app.main``. Im normalen Python-Betrieb wird diese Datei nicht
benutzt (dort: ``python -m eels_app.main``).
"""
from __future__ import annotations

import os
import shutil
import sys


def _frozen_setup() -> None:
    if not getattr(sys, "frozen", False):
        return
    base = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "EELS-Auswertung")
    os.makedirs(base, exist_ok=True)

    # Fenster-exe ohne Konsole: sys.stdout/stderr sind None -> print, tqdm-
    # Fortschrittsbalken und Tracebacks wuerden abstuerzen. In eine Logdatei
    # umleiten (je Start neu).
    if sys.stdout is None or sys.stderr is None:
        log = open(os.path.join(base, "eels.log"), "w", encoding="utf-8",
                   buffering=1)
        if sys.stdout is None:
            sys.stdout = log
        if sys.stderr is None:
            sys.stderr = log

    # numba-Funktionen mit cache=True brauchen einen beschreibbaren Ordner
    # (das Programmverzeichnis ist es ggf. nicht). Muss VOR 'import numba' stehen.
    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(base, "numba_cache"))

    # Mitgelieferte GOS-Datenbank (exspy "dft") in den pooch-Cache legen, damit
    # der erste Fit kein Internet braucht. Dateiname = pooch-Cache-Name.
    src_dir = os.path.join(sys._MEIPASS, "gos")  # type: ignore[attr-defined]
    if os.path.isdir(src_dir):
        try:
            import pooch

            cache = str(pooch.os_cache("pooch"))
            os.makedirs(cache, exist_ok=True)
            for fn in os.listdir(src_dir):
                dst = os.path.join(cache, fn)
                if not os.path.exists(dst):
                    shutil.copyfile(os.path.join(src_dir, fn), dst)
        except Exception as exc:  # noqa: BLE001 - Fallback: Download beim Fit
            sys.stderr.write(f"GOS-Cache konnte nicht vorbereitet werden: {exc}\n")


_frozen_setup()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        import eels_app  # noqa: F401 - dask/distributed-Fix
        import selftest

        sys.exit(selftest.run(sys.argv[2:]))

    from eels_app.main import main

    sys.exit(main())
