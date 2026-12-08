"""Pixel-Ausschluss: Bereiche, die nicht zur Auswertung gehoeren.

Beispiel: die Pt-Schutzschicht einer FIB-Lamelle, die in eine Ecke des
Spektrumbilds ragt - dort ist Material (t/λ normal), aber kein MoS2. Solche
Pixel verfaelschen Mittelwerte, Kalibrier-k-Faktoren, Anker-Faktoren und den
Dicken-Trend-Fit.

Formen liegen als JSON-taugliche Dicts in ``session.excluded_regions`` - im
Pixelgitter des VOLLEN SI (x = Spalte, y = Zeile, Pixelzentren auf ganzen
Zahlen wie bei ``imshow``):

- ``{"type": "rect", "x0": c0, "x1": c1, "y0": r0, "y1": r1}`` - inklusive
  Pixel-Indizes (Spalten c0..c1, Zeilen r0..r1).
- ``{"type": "polygon", "points": [[x, y], ...]}`` - Pixel, deren Zentrum im
  Polygon liegt.

Fuer ROI-Karten (Ausschnitt ab Spalte a, Zeile c) werden die Formen um
``(-a, -c)`` verschoben gerastert - kein Zugriff auf das volle Gitter noetig.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


def make_rect(c0: float, c1: float, r0: float, r1: float) -> Dict[str, Any]:
    """Rechteck aus (ggf. unsortierten) Pixelkoordinaten -> inklusive Indizes."""
    c0, c1 = sorted((int(round(c0)), int(round(c1))))
    r0, r1 = sorted((int(round(r0)), int(round(r1))))
    return {"type": "rect", "x0": c0, "x1": c1, "y0": r0, "y1": r1}


def make_polygon(points: Sequence[Sequence[float]]) -> Optional[Dict[str, Any]]:
    """Polygon aus Eckpunkten (x, y); ``None`` bei weniger als 3 Punkten."""
    pts = [[float(x), float(y)] for x, y in points]
    if len(pts) < 3:
        return None
    return {"type": "polygon", "points": pts}


def region_mask(region: Dict[str, Any], shape: Tuple[int, int],
                offset: Tuple[int, int] = (0, 0)) -> np.ndarray:
    """Bool-Array (True = in der Form) auf einem Gitter ``shape`` (Zeilen,
    Spalten). ``offset=(a, c)``: Gitter beginnt bei Spalte a, Zeile c des SI."""
    ny, nx = int(shape[0]), int(shape[1])
    a, c = int(offset[0]), int(offset[1])
    out = np.zeros((ny, nx), dtype=bool)
    kind = region.get("type")
    if kind == "rect":
        c0, c1 = int(region["x0"]) - a, int(region["x1"]) - a
        r0, r1 = int(region["y0"]) - c, int(region["y1"]) - c
        c0, r0 = max(c0, 0), max(r0, 0)
        c1, r1 = min(c1, nx - 1), min(r1, ny - 1)
        if c1 >= c0 and r1 >= r0:
            out[r0:r1 + 1, c0:c1 + 1] = True
    elif kind == "polygon":
        from matplotlib.path import Path

        pts = np.asarray(region.get("points") or [], dtype=float)
        if pts.ndim != 2 or len(pts) < 3:
            return out
        pts = pts - np.array([a, c], dtype=float)
        yy, xx = np.mgrid[0:ny, 0:nx]
        centers = np.column_stack([xx.ravel(), yy.ravel()]).astype(float)
        inside = Path(pts).contains_points(centers)
        out = inside.reshape(ny, nx)
    return out


def excluded_mask(regions: List[Dict[str, Any]], shape: Tuple[int, int],
                  offset: Tuple[int, int] = (0, 0)) -> Optional[np.ndarray]:
    """Vereinigung aller Formen (True = ausgeschlossen) oder ``None`` (keine)."""
    if not regions:
        return None
    out = np.zeros((int(shape[0]), int(shape[1])), dtype=bool)
    for reg in regions:
        try:
            out |= region_mask(reg, shape, offset)
        except Exception:  # noqa: BLE001 - kaputte Form ignorieren
            continue
    return out


def keep_mask(session, shape: Tuple[int, int],
              loc: Optional[Sequence[int]] = None) -> Optional[np.ndarray]:
    """Bool-Maske (True = behalten) fuer ein Kartengitter ``shape``.

    ``loc=(a, c, b, d)`` (wie ``fit_roi_maps``) fuer ROI-Karten. ``None``, wenn
    kein Ausschluss aktiv ist oder nichts ausgeschlossen wird.
    """
    regions = getattr(session, "excluded_regions", None) or []
    if not regions or not getattr(session, "exclusion_enabled", True):
        return None
    offset = (0, 0)
    if loc is not None:
        try:
            offset = (int(loc[0]), int(loc[1]))
        except Exception:  # noqa: BLE001
            return None
    ex = excluded_mask(regions, shape, offset)
    if ex is None or not ex.any():
        return None
    return ~ex


def nav_shape(session) -> Optional[Tuple[int, int]]:
    """(Zeilen, Spalten) des vollen SI aus dem HL-Signal (ohne Datenzugriff)."""
    sig = getattr(session, "signal_hl", None)
    if sig is None:
        return None
    try:
        nx, ny = sig.axes_manager.navigation_shape[:2]
        return int(ny), int(nx)
    except Exception:  # noqa: BLE001
        return None


def intersect(*masks) -> Optional[np.ndarray]:
    """Schnitt mehrerer Behalten-Masken; ``None``-Eintraege werden ignoriert."""
    out = None
    for m in masks:
        if m is None:
            continue
        m = np.asarray(m, dtype=bool)
        if out is None:
            out = m.copy()
        elif out.shape == m.shape:
            out &= m
    return out


def describe(region: Dict[str, Any]) -> str:
    """Kurzbeschreibung einer Form fuer Listen/Protokoll."""
    if region.get("type") == "rect":
        return (f"Rechteck x {region['x0']}–{region['x1']}, "
                f"y {region['y0']}–{region['y1']}")
    if region.get("type") == "polygon":
        pts = region.get("points") or []
        return f"Polygon ({len(pts)} Ecken)"
    return str(region)
