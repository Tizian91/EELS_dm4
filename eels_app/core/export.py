"""CSV-Export von Ergebnis-Karten und ihrer Statistik (GUI-unabhaengig).

- ``map_statistics``: Mittel/Median (+ maskierte Varianten) je Element.
- ``write_results_csv``: schreibt ``summary.csv`` (Statistik) und je Karte
  ``map_<Element>.csv`` in einen Ordner - Spalten x, y, Wert (Standard) oder
  als 2D-Gitter.
- ``write_xy_csv``: Spalten-CSV fuer Graphen (Linienprofile, Spektren).
"""

from __future__ import annotations

import csv
import os
from typing import Any, Dict, List, Optional

import numpy as np


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name))


def _stats(data: Any, mask: Optional[Any] = None) -> Dict[str, float]:
    d = np.asarray(data, dtype=float)
    out = {
        "mean": float(np.nanmean(d)) if d.size else float("nan"),
        "median": float(np.nanmedian(d)) if d.size else float("nan"),
    }
    if mask is not None and getattr(mask, "shape", None) == d.shape:
        m = d[mask]
        out["mean_masked"] = float(np.nanmean(m)) if m.size else float("nan")
        out["median_masked"] = float(np.nanmedian(m)) if m.size else float("nan")
    return out


def map_statistics(maps: Dict[str, Any],
                   mask: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Statistik je Element: ``[{element, mean, median, (mean_masked, ...)}]``."""
    rows: List[Dict[str, Any]] = []
    for element, sig in maps.items():
        data = sig.data if hasattr(sig, "data") else sig
        row = {"element": element}
        row.update(_stats(data, mask))
        rows.append(row)
    return rows


def _axis_coords(sig: Any, n: int, idx: int):
    """(Koordinaten, Einheit) der Bildachse ``idx`` (0 = x/Spalte, 1 = y/Zeile)
    eines kalibrierten Signals, sonst (Pixelindex, 'px')."""
    try:
        ax = sig.axes_manager.signal_axes[idx]
        units = str(ax.units or "")
        if units and "undefined" not in units and int(ax.size) == n:
            xs = float(ax.offset) + float(ax.scale) * np.arange(n)
            if units in ("µm", "μm", "um"):        # STEM-Karten: nm lesbarer
                return xs * 1000.0, "nm"
            return xs, units
    except Exception:  # noqa: BLE001
        pass
    return np.arange(n, dtype=float), "px"


def write_map_xy_csv(path: str, sig: Any, name: str,
                     mask: Optional[Any] = None) -> str:
    """Eine Karte als Spalten ``x, y, Wert`` (eine Zeile je Pixel, Zeile 0 =
    oben wie in der Anzeige; x/y in der Einheit der Karte, sonst Pixel).
    NaN = leere Zelle. Mit ``mask`` (True = behalten) zusaetzlich die Spalte
    ``Maske (1=behalten)``."""
    data = np.asarray(getattr(sig, "data", sig), dtype=float)
    if data.ndim != 2:
        raise ValueError(f"Karte {name!r} ist nicht 2D ({data.shape}).")
    ny, nx = data.shape
    xs, ux = _axis_coords(sig, nx, 0)
    ys, uy = _axis_coords(sig, ny, 1)
    use_mask = mask is not None and getattr(mask, "shape", None) == (ny, nx)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([f"x ({ux})", f"y ({uy})", name]
                   + (["Maske (1=behalten)"] if use_mask else []))
        for r in range(ny):
            for c in range(nx):
                w.writerow([_fmt(xs[c]), _fmt(ys[r]), _fmt(data[r, c])]
                           + ([int(bool(mask[r, c]))] if use_mask else []))
    return path


def write_results_csv(folder: str, maps: Dict[str, Any], kind: str = "at%",
                      mask: Optional[Any] = None,
                      meta: Optional[Dict[str, Any]] = None,
                      layout: str = "xy",
                      value_labels: Optional[Dict[str, str]] = None) -> List[str]:
    """Schreibt ``summary.csv`` + je Karte ``map_<Element>.csv`` nach ``folder``.

    ``layout``: ``"xy"`` (Standard) = Spalten x, y, Wert (+ Maske), s.
    :func:`write_map_xy_csv`; ``"grid"`` = 2D-Gitter wie das Bild.
    ``value_labels``: Spaltenname je Karte (Standard ``"<Name> (<kind>)"``),
    z. B. fuer eine mitexportierte Dickenkarte.
    Gibt die geschriebenen Pfade zurueck. ``kind``: Beschriftung (at%/Intensitaet).
    """
    os.makedirs(folder, exist_ok=True)
    written: List[str] = []
    rows = map_statistics(maps, mask)
    has_mask = mask is not None and any("mean_masked" in r for r in rows)
    cols = ["element", "mean", "median"]
    if has_mask:
        cols += ["mean_masked", "median_masked"]

    summary = os.path.join(folder, "summary.csv")
    with open(summary, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([f"# Groesse: {kind}"])
        for k, v in (meta or {}).items():
            w.writerow([f"# {k}", v])
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])
    written.append(summary)

    for element, sig in maps.items():
        data = np.asarray(sig.data if hasattr(sig, "data") else sig, dtype=float)
        path = os.path.join(folder, f"map_{_safe(element)}.csv")
        if layout == "grid":
            np.savetxt(path, data, delimiter=",", fmt="%.6g")
        else:
            write_map_xy_csv(path, sig, (value_labels or {}).get(
                element, f"{element} ({kind})" if kind else str(element)), mask=mask)
        written.append(path)
    return written


def _fmt(v: float) -> str:
    """Zahl fuer CSV: NaN/inf -> leer (Excel-freundlich), sonst 6 sig. Stellen."""
    return f"{v:.6g}" if np.isfinite(v) else ""


def write_spec_csv(spec: Dict[str, Any], path: str) -> List[str]:
    """Schreibt die Daten eines angezeigten Graphen (Canvas-``current_spec()``).

    - ``spectrum``: eine Zeile je Energiekanal. Teilen alle Kurven dieselbe
      x-Achse -> ``x, Kurve1, Kurve2, ...``; sonst Spaltenpaare je Kurve
      (``x (Kurve)``, ``Kurve``), kuerzere Kurven mit Leerzellen aufgefuellt.
    - ``maps``/``rgb``: Langformat ``x (px), y (px), Karte1, Karte2, ...``
      (x = Spalte, y = Zeile, Zeile 0 oben) - bei gleicher Kartengroesse in
      EINER Datei, sonst je Karte ``<name>_<karte>.csv``. Eine Vakuum-Maske
      der Anzeige wird als Spalte ``Maske (1=behalten)`` mitgeschrieben.

    Komma als Trenner, Punkt als Dezimalzeichen, NaN = leere Zelle.
    Rueckgabe: geschriebene Pfade.
    """
    if not spec:
        raise ValueError("Kein Plot vorhanden.")
    kind = spec.get("kind")
    if kind == "spectrum":
        series = [(np.asarray(x, dtype=float).ravel(), np.asarray(y, dtype=float).ravel(),
                   str(lbl or f"Kurve {i + 1}"))
                  for i, (x, y, lbl, *_) in enumerate(spec.get("series") or [])]
        if not series:
            raise ValueError("Der Graph enthaelt keine Kurven.")
        xlabel = spec.get("xlabel") or "x"
        x0 = series[0][0]
        same = all(len(x) == len(x0) and np.allclose(x, x0, equal_nan=True)
                   for x, _, _ in series)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if same:
                w.writerow([xlabel] + [lbl for _, _, lbl in series])
                for i in range(len(x0)):
                    w.writerow([_fmt(x0[i])] + [_fmt(y[i]) if i < len(y) else ""
                                                 for _, y, _ in series])
            else:
                head = []
                for _, _, lbl in series:
                    head += [f"{xlabel} ({lbl})", lbl]
                w.writerow(head)
                n = max(len(x) for x, _, _ in series)
                for i in range(n):
                    row = []
                    for x, y, _ in series:
                        row += ([_fmt(x[i]), _fmt(y[i]) if i < len(y) else ""]
                                if i < len(x) else ["", ""])
                    w.writerow(row)
        return [path]

    if kind in ("maps", "rgb"):
        if kind == "maps":
            maps = dict(spec.get("maps") or {})
        else:   # rgb: {'R': (name, array) | None, ...}
            maps = {}
            for ch, v in (spec.get("channels") or {}).items():
                if v is not None:
                    name, arr = v
                    maps[f"{ch}: {name}"] = arr
        maps = {k: np.asarray(getattr(v, "data", v), dtype=float) for k, v in maps.items()}
        if not maps:
            raise ValueError("Der Graph enthaelt keine Karten.")
        mask = spec.get("mask")
        shapes = {a.shape for a in maps.values()}
        groups = ([(path, maps)] if len(shapes) == 1 else
                  [(f"{os.path.splitext(path)[0]}_{_safe(k)}.csv", {k: a})
                   for k, a in maps.items()])
        written = []
        for p, group in groups:
            arrs = list(group.values())
            ny, nx = arrs[0].shape[:2]
            use_mask = (mask is not None and getattr(mask, "shape", None) == (ny, nx))
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["x (px)", "y (px)"] + list(group.keys())
                           + (["Maske (1=behalten)"] if use_mask else []))
                for r in range(ny):
                    for c in range(nx):
                        w.writerow([c, r] + [_fmt(a[r, c]) for a in arrs]
                                   + ([int(bool(mask[r, c]))] if use_mask else []))
            written.append(p)
        return written
    raise ValueError(f"Tabellen-Export fuer Plot-Typ {kind!r} nicht verfuegbar.")


def write_xy_csv(path: str, columns: List[tuple], header: Optional[List[str]] = None
                 ) -> str:
    """Spalten-CSV fuer Graphen. ``columns`` = Liste von 1D-Arrays gleicher Laenge."""
    arrs = [np.asarray(c, dtype=float) for c in columns]
    n = min(len(a) for a in arrs) if arrs else 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if header:
            w.writerow(header)
        for i in range(n):
            w.writerow([f"{a[i]:.6g}" for a in arrs])
    return path
