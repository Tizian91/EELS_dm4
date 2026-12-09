"""Persistente GUI-Einstellungen (zuletzt genutzte Ordner) via QSettings.

QSettings legt die Werte plattformabhaengig ab (unter Windows in der
Registry unter ``HKCU\\Software\\<Org>\\<App>``). So merkt sich das Programm
ueber Neustarts hinweg, wo zuletzt geladen/gespeichert/exportiert wurde.

Es werden mehrere Schluessel gefuehrt, damit z. B. der Daten-Ordner und der
Export-Ordner unabhaengig voneinander gemerkt werden.
"""

from __future__ import annotations

import os

from PyQt5.QtCore import QSettings

# Muss zu QApplication.setOrganizationName/-ApplicationName passen.
ORG = "UniKassel"
APP = "EELS Auswertung"


def _settings() -> QSettings:
    return QSettings(ORG, APP)


def last_dir(key: str = "data") -> str:
    """Zuletzt genutzter Ordner fuer den gegebenen Zweck (z. B. 'data')."""
    value = _settings().value(f"paths/{key}", "", type=str)
    return value if value and os.path.isdir(value) else ""


def remember_path(path: str, key: str = "data") -> None:
    """Merkt sich den Ordner des angegebenen Datei-/Ordnerpfads."""
    if not path:
        return
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if folder:
        _settings().setValue(f"paths/{key}", folder)


def get_json(key: str, default=None):
    """Beliebiger JSON-Wert unter ``values/<key>`` (Default bei Fehler)."""
    import json
    raw = _settings().value(f"values/{key}", "", type=str)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def set_json(key: str, value) -> None:
    import json
    _settings().setValue(f"values/{key}", json.dumps(value))
