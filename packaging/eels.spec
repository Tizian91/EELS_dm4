# -*- mode: python ; coding: utf-8 -*-
# PyInstaller-Konfiguration fuer die EELS-GUI. Aufruf ueber build_exe.ps1.
#
# Besonderheiten:
# - HyperSpy findet exspy und RosettaSciIO (Dateiformate) ueber Paket-
#   Metadaten (entry points) und YAML-Dateien -> komplett mitpacken
#   (collect_all + copy_metadata), sonst fehlen EELS-Signale/.dm4-Leser.
# - 'distributed' ausgeschlossen (in der Entwicklungs-Env defekt, s. core/runtime.py).
# - GOS "dft" (~41 MB) liegt unter gos/ und wird beim Start in den pooch-Cache
#   kopiert (packaging/launch_eels.py).
import glob
import os

from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
CONSOLE = os.environ.get("EELS_CONSOLE") == "1"

datas = [
    (os.path.join(ROOT, "Manual.md"), "."),
    (os.path.join(ROOT, "README.md"), "."),
    (os.path.join(ROOT, "LICENSE"), "."),
    (os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), "."),
]
binaries = []
hiddenimports = []

def _no_tests(name):
    return ".tests" not in name

for pkg in ("hyperspy", "exspy", "rsciio"):
    d, b, h = collect_all(pkg, filter_submodules=_no_tests)
    datas += d
    binaries += b
    hiddenimports += h

for dist in ("hyperspy", "exspy", "rosettasciio", "pint", "numba", "dask",
             "scipy", "numpy", "matplotlib", "scikit-image", "h5py", "pooch",
             "traits", "markdown-it-py"):
    try:
        datas += copy_metadata(dist)
    except Exception:
        pass

# GOS-Datenbank aus dem lokalen pooch-Cache (vom Build-Skript gesetzt)
gos = os.environ.get("EELS_GOS_FILE")
if gos and os.path.isfile(gos):
    datas.append((gos, "gos"))
else:
    print("WARNUNG: keine GOS-Datei mitgepackt - erster Fit laedt sie aus dem Internet.")

a = Analysis(
    [os.path.join(SPECPATH, "launch_eels.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["eels_app", "eels_app.main"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["distributed", "tkinter", "PyQt6", "PySide2", "PySide6", "shiboken6",
              "IPython", "ipykernel", "jupyter_client", "notebook"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EELS-Auswertung",
    debug=False,
    strip=False,
    upx=False,
    console=CONSOLE,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="EELS-Auswertung",
)
