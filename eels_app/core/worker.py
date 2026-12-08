"""Generischer Hintergrund-Worker fuer langlaufende HyperSpy-Operationen.

ZLP-Alignment oder Multifit ueber ein Spektrumbild koennen mehrere Sekunden
dauern. Damit die GUI in dieser Zeit nicht einfriert, laeuft die eigentliche
Arbeit in einem ``QThread``. Der Worker fuehrt eine beliebige Callable aus und
meldet Ergebnis bzw. Fehler ueber Signale zurueck.
"""

from __future__ import annotations

import threading
import traceback
from typing import Any, Callable, Optional

from PyQt5.QtCore import QObject, QThread, pyqtSignal


class FitCancelled(Exception):
    """Signalisiert einen vom Nutzer angeforderten Abbruch (kein Fehler)."""


class Worker(QObject):
    """Fuehrt ``fn(*args, **kwargs)`` in einem Thread aus.

    Wenn ``pass_progress=True``, wird ``fn`` zusaetzlich ein Keyword
    ``progress_cb`` uebergeben, ueber das es ``(done, total)`` melden kann.
    Die Meldung wird ueber das ``progress``-Signal (thread-sicher, Queued
    Connection) an die GUI weitergereicht.

    Abbruch: ``cancel()`` setzt ein Event. Beim naechsten ``progress_cb``-Aufruf
    (also z. B. nach jedem gefitteten Pixel) wirft der Worker ``FitCancelled``,
    das durch die Fit-Schleife nach oben propagiert und als ``cancelled``-Signal
    gemeldet wird (statt als Fehler). Kooperativ - nur Operationen mit
    Fortschritts-Callback lassen sich so abbrechen.
    """

    finished = pyqtSignal(object)   # Ergebnis der Funktion
    error = pyqtSignal(str)         # formatierter Traceback
    progress = pyqtSignal(int, int)  # (done, total)
    cancelled = pyqtSignal()        # vom Nutzer abgebrochen

    def __init__(self, fn: Callable[..., Any], *args: Any,
                 pass_progress: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._pass_progress = pass_progress
        self._cancel = threading.Event()

    def cancel(self) -> None:
        """Fordert den Abbruch an (thread-sicher)."""
        self._cancel.set()

    def run(self) -> None:
        try:
            if self._pass_progress:
                self._kwargs["progress_cb"] = self._emit_progress
            result = self._fn(*self._args, **self._kwargs)
        except FitCancelled:
            self.cancelled.emit()
        except Exception:  # noqa: BLE001 - Fehler an die GUI weiterreichen
            self.error.emit(traceback.format_exc())
        else:
            self.finished.emit(result)

    def _emit_progress(self, done: int, total: int) -> None:
        if self._cancel.is_set():
            raise FitCancelled()
        self.progress.emit(int(done), int(total))


def run_in_thread(
    parent: QObject,
    fn: Callable[..., Any],
    on_finished: Callable[[Any], None],
    on_error: Callable[[str], None],
    *args: Any,
    on_progress: Optional[Callable[[int, int], None]] = None,
    on_cancelled: Optional[Callable[[], None]] = None,
    **kwargs: Any,
) -> tuple[QThread, Worker]:
    """Startet ``fn`` in einem QThread und verdrahtet die Callbacks.

    Gibt ``(thread, worker)`` zurueck. Der Aufrufer sollte beide Referenzen
    halten (z. B. in einer Liste am Fenster), bis der Thread beendet ist,
    damit sie nicht vorzeitig vom Garbage Collector eingesammelt werden.

    Ist ``on_progress`` gesetzt, bekommt ``fn`` ein ``progress_cb``-Keyword und
    Fortschritts-Updates werden an ``on_progress`` weitergereicht.
    """
    thread = QThread(parent)
    worker = Worker(fn, *args, pass_progress=on_progress is not None, **kwargs)
    worker.moveToThread(thread)

    thread.started.connect(worker.run)
    worker.finished.connect(on_finished)
    worker.error.connect(on_error)
    if on_progress is not None:
        worker.progress.connect(on_progress)
    if on_cancelled is not None:
        worker.cancelled.connect(on_cancelled)

    # Aufraeumen
    worker.finished.connect(thread.quit)
    worker.error.connect(thread.quit)
    worker.cancelled.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    return thread, worker
