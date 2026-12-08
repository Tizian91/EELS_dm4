"""Einstiegspunkt der EELS-GUI.

Start (in der HyperSpy-conda-Umgebung):

    python -m eels_app.main

oder ueber das Skript ``run_gui.ps1``.
"""
from __future__ import annotations

import sys

import matplotlib

# Qt5-Backend fuer die eingebetteten Canvases erzwingen, bevor pyplot greift.
matplotlib.use("QtAgg")

# Interaktiver Modus, damit von HyperSpy (model.plot(), signal.plot()) erzeugte
# Fenster im laufenden Qt-Event-Loop sofort erscheinen.
import matplotlib.pyplot as _plt  # noqa: E402

_plt.ion()

import traceback  # noqa: E402

from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

from eels_app.ui.main_window import MainWindow  # noqa: E402


def _install_excepthook() -> None:
    """Faengt sonst unbehandelte Exceptions ab, damit die GUI nicht abstuerzt.

    PyQt5 beendet bei einer unbehandelten Exception in einem Slot teils das
    ganze Programm. Stattdessen zeigen wir den Fehler und laufen weiter.
    """
    def hook(exc_type, exc_value, exc_tb):
        msg = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        sys.stderr.write(msg)
        try:
            QMessageBox.critical(None, "Unerwarteter Fehler", str(exc_value))
        except Exception:
            pass

    sys.excepthook = hook


def main() -> int:
    app = QApplication(sys.argv)
    app.setOrganizationName("UniKassel")
    app.setApplicationName("EELS Auswertung")
    _install_excepthook()
    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
