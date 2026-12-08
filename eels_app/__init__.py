"""EELS Auswertungs-GUI auf Basis von HyperSpy / exspy."""

__version__ = "0.1.0"

# Laufzeit-Konfiguration (dask/distributed) moeglichst frueh anwenden,
# bevor HyperSpy-Operationen laufen.
from .core.runtime import configure_runtime  # noqa: E402

configure_runtime()
