"""Laufzeit-Konfiguration fuer dask, damit HyperSpy stabil rechnet.

Hintergrund: In dieser conda-Umgebung ist das Paket ``distributed`` nicht
importierbar (``tornado`` scheitert beim Laden des Windows-Zertifikat-
speichers mit ``ssl.SSLError``). dask versucht beim Rechunking und bei der
Scheduler-Wahl, ``distributed`` zu importieren, faengt dabei aber nur
``ImportError`` ab - der ``SSLError`` schlaegt deshalb bis in die EELS-
Operationen durch.

:func:`configure_runtime` entschaerft das, indem es

1. dask die ``tasks``-Rechunk-Methode vorgibt (umgeht den Autodetect-Import),
2. ``distributed`` nur dann als nicht importierbar markiert, wenn der Import
   wirklich fehlschlaegt. Auf gesunden Systemen bleibt ``distributed`` damit
   voll funktionsfaehig.

Die Funktion ist idempotent und wird beim Import von :mod:`eels_app`
einmalig aufgerufen.
"""

from __future__ import annotations

import sys

_CONFIGURED = False


def configure_runtime() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True

    try:
        import dask

        dask.config.set({"array.rechunk.method": "tasks"})
        # Lokaler, synchroner Scheduler: vermeidet die distributed-Suche und
        # rechnet deterministisch im Worker-Thread (kein Thread-Pool-Overhead,
        # keine Race-Risiken bei den HyperSpy-Operationen).
        dask.config.set(scheduler="synchronous")
    except Exception:  # noqa: BLE001 - dask optional/abweichende Version
        pass

    # 'distributed' nur blockieren, wenn der Import tatsaechlich scheitert.
    if "distributed" not in sys.modules:
        try:
            import distributed  # noqa: F401
        except Exception:  # noqa: BLE001 - z. B. SSLError in dieser Umgebung
            # Sentinel None -> 'import distributed' wirft kuenftig ImportError,
            # den dask sauber abfaengt und auf den lokalen Scheduler ausweicht.
            sys.modules["distributed"] = None
