"""Verhindert den Windows-Ruhemodus waehrend laufender Berechnungen.

Nutzt die Win32-API ``SetThreadExecutionState`` (kernel32). Waehrend eine
Berechnung laeuft, signalisiert das Programm dem System "ich arbeite" und
unterdrueckt so das automatische Einschlafen bei Inaktivitaet. Nach Abschluss
wird der Normalzustand wiederhergestellt.

Auf Nicht-Windows-Systemen sind die Funktionen wirkungslose No-Ops.
"""

from __future__ import annotations

import sys

# Flags laut Win32-Doku
_ES_CONTINUOUS = 0x80000000       # Zustand gilt bis zum naechsten Aufruf
_ES_SYSTEM_REQUIRED = 0x00000001  # System darf nicht schlafen
# (ES_DISPLAY_REQUIRED liesse zusaetzlich den Bildschirm an - bewusst weggelassen.)

_active = False


def prevent_sleep() -> None:
    """Unterdrueckt den automatischen Ruhemodus (idempotent)."""
    global _active
    if sys.platform != "win32" or _active:
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(
            _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
        _active = True
    except Exception:  # noqa: BLE001 - Energieverwaltung ist optional
        pass


def allow_sleep() -> None:
    """Gibt den normalen Ruhemodus wieder frei (idempotent)."""
    global _active
    if sys.platform != "win32" or not _active:
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        _active = False
    except Exception:  # noqa: BLE001
        pass
