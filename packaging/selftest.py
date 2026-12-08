"""Selbsttest der gepackten exe (ohne Fenster).

Aufruf:  EELS-Auswertung.exe --selftest [Ordner mit LL.dm4 + HL.dm4]

Prueft, ob in der exe alles mitgepackt ist, was sonst erst bei der Benutzung
auffaellt: EELS-Signaltyp (exspy-Plugin), .dm4-Leser (RosettaSciIO), GOS "dft"
ohne Internet, Fit, Karten, Speichern/Laden, Hauptfenster und Manual.
Ausgabe auf stdout (Fenster-exe: %LOCALAPPDATA%/EELS-Auswertung/eels.log),
Exitcode 0 = alles bestanden.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback


def _step(name, fn, results):
    t0 = time.time()
    try:
        info = fn()
        results.append((name, True, f"{time.time() - t0:.1f}s {info or ''}"))
    except Exception:  # noqa: BLE001
        results.append((name, False, traceback.format_exc()))
    ok, msg = results[-1][1], results[-1][2]
    print(f"[{'OK ' if ok else 'FEHLER'}] {name}: {msg.strip()}", flush=True)
    return ok


def run(args) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import matplotlib

    matplotlib.use("QtAgg")
    import numpy as np

    results = []
    ctx = {}
    sample = args[0] if args else None

    def ext():
        import hyperspy.api as hs

        s = hs.signals.Signal1D(np.ones((2, 100)))
        s.set_signal_type("EELS")
        name = type(s).__name__
        assert name == "EELSSpectrum", name
        return name

    def gos():
        import pooch
        from exspy._misc.eels.gosh_gos import _DFT_GOSH
        from pooch.utils import unique_file_name

        path = os.path.join(str(pooch.os_cache("pooch")),
                            unique_file_name(_DFT_GOSH["URL"]))
        assert os.path.isfile(path), f"fehlt: {path}"
        return f"{os.path.getsize(path) / 1e6:.0f} MB im Cache"

    def gui():
        from PyQt5.QtWidgets import QApplication

        from eels_app.ui.main_window import MainWindow
        from eels_app.ui.markdown_view import project_doc_path

        app = QApplication.instance() or QApplication(["selftest"])
        w = MainWindow()
        w.show()
        app.processEvents()
        for doc in ("Manual.md", "README.md"):
            p = project_doc_path(doc)
            assert os.path.isfile(p), f"fehlt: {p}"
        ctx["win"] = w
        return "Hauptfenster + Doku"

    _step("exspy-Plugin (EELS-Signaltyp)", ext, results)
    _step("GOS dft offline verfuegbar", gos, results)
    _step("Hauptfenster", gui, results)

    if sample:
        from eels_app.core import preprocessing as pp
        from eels_app.core import quantification as q
        from eels_app.core.session import EELSSession

        def load():
            s = EELSSession("selftest")
            s.signal_ll = pp.load_signal(os.path.join(sample, "LL.dm4")).inav[0:4, 0:2]
            s.signal_hl = pp.load_signal(os.path.join(sample, "HL.dm4")).inav[0:4, 0:2]
            pp.align_zlp(s, -5.0, 5.0, calibrate=True, also_align_hl=True, n_iter=1)
            ctx["s"] = s
            return str(s.signal_hl.data.shape)

        def fit():
            s = ctx["s"]
            q.build_model(s, ["Mo", "S"], gos="dft",
                          fit_ranges=[[130.0, 330.0]], fine_structure=False)
            for _ in s.model.axes_manager:
                s.model.smart_fit()
            maps = q.compute_maps(s, as_atomic_percent=True)
            vals = {k: float(np.nanmean(m.data)) for k, m in maps.items()}
            assert abs(sum(vals.values()) - 100) < 1, vals
            return ", ".join(f"{k} {v:.1f} at%" for k, v in vals.items())

        def save_load():
            d = os.path.join(tempfile.mkdtemp(), "sess")
            ctx["s"].save(d)
            s2 = EELSSession.load(d)
            assert s2.model is not None, "Modell nach Laden weg"
            return d

        if _step(".dm4 laden + ZLP", load, results):
            if _step("Modell (GOS dft) + Fit + at%-Karten", fit, results):
                _step("Session speichern/laden", save_load, results)

    n_bad = sum(not ok for _, ok, _ in results)
    print(f"\nSelbsttest: {len(results) - n_bad}/{len(results)} bestanden", flush=True)
    return 1 if n_bad else 0
