"""DigitalMicrograph-Annotationen aus DM3/DM4-Metadaten lesen.

Survey-/Uebersichtsbilder aus DigitalMicrograph enthalten oft eine grüne Box
mit Label ``Spectrum Image`` - sie zeigt, WO die EELS-Messung (das Spektrum-
bild) auf der Probe lag. Diese Info steckt in den DM-Tags unter
``DocumentObjectList...AnnotationGroupList`` als Rechteck (top, left, bottom,
right) in Bildpixeln. Diese Funktionen holen sie GUI-unabhaengig heraus.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _dm_color(c: Any, default=(0.0, 0.8, 0.0)) -> Tuple[float, float, float]:
    """DM-16-bit-Farbe (teils signed) -> RGB in 0..1; sonst Default (gruen)."""
    if not isinstance(c, (list, tuple)) or len(c) < 3:
        return default
    return tuple(max(0.0, min(1.0, (int(x) % 65536) / 65535.0)) for x in c[:3])


def annotation_rectangles(signal: Any) -> List[Dict[str, Any]]:
    """Beschriftete Rechteck-Annotationen aus den DM-Metadaten.

    Rueckgabe je Eintrag: ``{label, top, left, bottom, right, color}`` (Pixel).
    Nur Annotationen MIT ``Label``/``Name`` (das schliesst reine Text-/Skala-
    Annotationen aus). Leere Liste, falls keine/keine DM-Datei.
    """
    try:
        om = signal.original_metadata.as_dictionary()
    except Exception:  # noqa: BLE001
        return []

    out: List[Dict[str, Any]] = []

    def walk(d: Any) -> None:
        if isinstance(d, dict):
            rect = d.get("Rectangle")
            label = d.get("Label") or d.get("Name")
            if (label and isinstance(rect, (list, tuple)) and len(rect) == 4):
                top, left, bottom, right = (float(rect[0]), float(rect[1]),
                                            float(rect[2]), float(rect[3]))
                out.append({
                    "label": str(label),
                    "top": min(top, bottom), "left": min(left, right),
                    "bottom": max(top, bottom), "right": max(left, right),
                    "color": _dm_color(d.get("Color") or d.get("ForegroundColor")),
                })
            for v in d.values():
                walk(v)
        elif isinstance(d, (list, tuple)):
            for v in d:
                walk(v)

    walk(om)
    return out


def si_region(signal: Any) -> Optional[Dict[str, Any]]:
    """Die EELS-SI-Region (Annotation mit 'Spectrum'/'SI' im Label), falls vorhanden."""
    rects = annotation_rectangles(signal)
    for r in rects:
        if any(t in r["label"].lower() for t in ("spectrum image", "spectrum", "si")):
            return r
    return rects[0] if rects else None


def roi_survey_extent(location, full_nav_shape, si_region_dict):
    """Survey-Extent ``(left, right, bottom, top)`` fuer eine ROI im SI.

    ``location=(a, c, b, d)`` sind die Navigations-Indizes der ROI im vollen SI
    (x0,y0,x1,y1). ``full_nav_shape=(nx, ny)`` die volle SI-Groesse.
    ``si_region_dict`` die „Spectrum Image"-Box (aus ``si_region``) in Survey-
    Pixeln. Bildet die ROI linear auf das Sub-Rechteck der Box ab.
    """
    a, c, b, d = location
    nx, ny = full_nav_shape
    L, T = si_region_dict["left"], si_region_dict["top"]
    R, B = si_region_dict["right"], si_region_dict["bottom"]
    bw, bh = (R - L), (B - T)
    return (L + a / nx * bw, L + b / nx * bw,
            T + d / ny * bh, T + c / ny * bh)   # (left, right, bottom, top)


def overlay_boxes_for(signal: Any) -> List[Dict[str, Any]]:
    """Annotationen als Overlay-Boxen (x, y, w, h in Pixeln) fuer die Anzeige."""
    boxes = []
    for r in annotation_rectangles(signal):
        boxes.append({
            "x": r["left"], "y": r["top"],
            "w": r["right"] - r["left"], "h": r["bottom"] - r["top"],
            "color": r["color"], "label": r["label"],
        })
    return boxes
