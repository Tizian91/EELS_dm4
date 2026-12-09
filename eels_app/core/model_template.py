"""Modell-Vorlagen: Fit-Einstellungen speichern/laden + Fingerabdruck.

Zweck: fuer verschiedene Proben nachweislich DASSELBE Quantifizierungs-Modell
verwenden. Eine Vorlage ist eine kleine JSON-Datei mit allen Einstellungen, die
das Ergebnis beeinflussen (Elemente, GOS, Bereiche, Low-Loss, Feinstruktur,
Kalibrierung, Fit-Signal ...). Probenspezifisches (Daten, Karten, Anzeige) ist
NICHT enthalten.

Der **Fingerabdruck** ist ein Hash ueber die normierte Form der Einstellungen
(Bereiche geparst, Elemente sortiert, Zahlen gerundet). Er aendert sich nur,
wenn sich das Modell inhaltlich aendert - nicht bei Leerzeichen o. ae. So laesst
sich vor jedem Fit pruefen und im Protokoll festhalten, dass exakt die Vorlage
verwendet wurde.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

FORMAT = "eels_model_template"
VERSION = 1

# Einstellungen, die eine Vorlage ausmachen (Schluessel wie in quant_params).
SETTING_KEYS = (
    "elements", "fit_only_elements", "gos", "fine_structure", "use_low_loss",
    "free_edge_onsets", "explicit", "fit_ranges_text", "bg_range_text",
    "edge_ranges_text", "method", "beam_energy", "convergence_angle",
    "collection_angle", "source_signal", "mlls", "calibration",
    "pre_edges_bg",
)

# Lesbare Namen fuer Abweichungs-Meldungen.
LABELS = {
    "elements": "Elemente", "fit_only_elements": "Nur-Fit-Elemente",
    "gos": "GOS", "fine_structure": "Feinstruktur",
    "use_low_loss": "Low-Loss einbinden",
    "free_edge_onsets": "Kantenenergien kalibrieren", "explicit": "Bereichs-Modus",
    "fit_ranges": "Fit-Bereiche", "bg_range": "Background-Bereich",
    "edge_ranges": "Kanten-Bereiche", "method": "Fit-Methode",
    "beam_energy": "Strahlenergie", "convergence_angle": "Konvergenzwinkel",
    "collection_angle": "Kollektionswinkel", "source_signal": "Fit-Signal",
    "mlls": "MLLS-Referenz", "calibration": "Kalibrierung (k-Faktoren)",
    "pre_edges_bg": "Kanten vor Bereich → Untergrund",
}

# Kalibrier-Eintraege, die zum Modell gehoeren (nicht Anzeige).
_CAL_KEYS = ("enabled", "k_factors", "reference_text", "use_mask")


def _ranges(text: Any) -> List[List[float]]:
    from .quantification import parse_ranges

    try:
        return [[round(float(a), 3), round(float(b), 3)]
                for a, b in parse_ranges(str(text or ""))]
    except Exception:  # noqa: BLE001 - unparsbar -> als Text vergleichen
        return [[str(text)]]


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 6) if f else None   # 0 / leer = "aus den Metadaten"


def extract_settings(params: Dict[str, Any]) -> Dict[str, Any]:
    """Nur die modellrelevanten Eintraege aus ``quant_params`` (Kopie)."""
    out: Dict[str, Any] = {}
    for k in SETTING_KEYS:
        if k not in params:
            continue
        v = params[k]
        if k == "calibration":
            v = {ck: (v or {}).get(ck) for ck in _CAL_KEYS if (v or {}).get(ck)
                 is not None}
        elif isinstance(v, (list, tuple)):
            v = list(v)
        out[k] = v
    return json.loads(json.dumps(out))   # tiefe, JSON-feste Kopie


def canonical(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Normierte Form fuer Vergleich und Fingerabdruck."""
    s = settings or {}
    explicit = bool(s.get("explicit", False))
    cal = s.get("calibration") or {}
    cal_on = bool(cal.get("enabled"))
    method = str(s.get("method") or "smart").lower()
    canon: Dict[str, Any] = {
        "elements": sorted(str(e) for e in (s.get("elements") or [])),
        "fit_only_elements": sorted(str(e) for e in
                                    (s.get("fit_only_elements") or [])),
        "gos": str(s.get("gos") or "dft").lower(),
        "fine_structure": bool(s.get("fine_structure", False)),
        "use_low_loss": bool(s.get("use_low_loss", True)),
        "free_edge_onsets": _num(s.get("free_edge_onsets")),
        "explicit": explicit,
        "method": "smart" if method.startswith("smart") else "fast",
        "beam_energy": _num(s.get("beam_energy")),
        "convergence_angle": _num(s.get("convergence_angle")),
        "collection_angle": _num(s.get("collection_angle")),
        "source_signal": "pca" if s.get("source_signal") == "pca" else "raw",
        "mlls": bool(s.get("mlls", False)),
        "calibration": ({k: round(float(v), 6) for k, v in
                         sorted((cal.get("k_factors") or {}).items())}
                        if cal_on else None),
    }
    # Nur wenn an: aeltere Vorlagen/Modelle (ohne den Schluessel = aus)
    # behalten ihren Fingerabdruck.
    if bool(s.get("pre_edges_bg", False)):
        canon["pre_edges_bg"] = True
    # Nur die Bereiche des aktiven Modus zaehlen.
    if explicit:
        canon["bg_range"] = _ranges(s.get("bg_range_text"))
        canon["edge_ranges"] = _ranges(s.get("edge_ranges_text"))
    else:
        canon["fit_ranges"] = _ranges(s.get("fit_ranges_text"))
    return canon


def fingerprint(settings: Dict[str, Any]) -> str:
    """Kurzer, stabiler Hash (12 Hex-Zeichen) der normierten Einstellungen."""
    blob = json.dumps(canonical(settings), sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def differences(a: Dict[str, Any], b: Dict[str, Any]) -> List[str]:
    """Lesbare Namen der Einstellungen, in denen sich ``a`` und ``b`` unterscheiden."""
    ca, cb = canonical(a), canonical(b)
    keys = sorted(set(ca) | set(cb), key=lambda k: list(LABELS).index(k)
                  if k in LABELS else 99)
    return [LABELS.get(k, k) for k in keys if ca.get(k) != cb.get(k)]


def make_template(params: Dict[str, Any], name: str,
                  note: str = "") -> Dict[str, Any]:
    """Vorlage (Dict) aus ``quant_params`` bauen."""
    settings = extract_settings(params)
    return {
        "format": FORMAT,
        "version": VERSION,
        "name": str(name),
        "note": str(note or ""),
        "created": datetime.now().isoformat(timespec="seconds"),
        "fingerprint": fingerprint(settings),
        "settings": settings,
    }


def save_template(path: str, template: Dict[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(template, f, indent=2, ensure_ascii=False)


def load_template(path: str) -> Dict[str, Any]:
    """Vorlage lesen und pruefen. Wirft ``ValueError`` bei fremden Dateien."""
    with open(path, "r", encoding="utf-8") as f:
        try:
            tpl = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Keine gueltige JSON-Datei: {exc}") from exc
    if not isinstance(tpl, dict) or tpl.get("format") != FORMAT:
        raise ValueError("Die Datei ist keine EELS-Modell-Vorlage.")
    if int(tpl.get("version", 0)) > VERSION:
        raise ValueError(
            f"Vorlage hat Version {tpl.get('version')} - dieses Programm kennt "
            f"nur bis Version {VERSION}. Bitte Programm aktualisieren.")
    settings = tpl.get("settings")
    if not isinstance(settings, dict) or not settings.get("elements"):
        raise ValueError("Die Vorlage enthaelt keine Elemente.")
    fp = fingerprint(settings)
    stored = tpl.get("fingerprint")
    # Fingerabdruck immer aus dem Inhalt neu bilden; ein abweichender
    # gespeicherter Wert heisst: Datei wurde von Hand veraendert.
    tpl["fingerprint_stored"] = stored
    tpl["fingerprint"] = fp
    tpl["edited"] = bool(stored and stored != fp)
    return tpl


def template_status(current: Dict[str, Any],
                    template_info: Optional[Dict[str, Any]]
                    ) -> Optional[Dict[str, Any]]:
    """Vergleicht aktuelle Einstellungen mit der zugeordneten Vorlage.

    ``template_info`` = ``{"name", "fingerprint", "settings"}`` (so wie beim
    Laden/Speichern im Modell hinterlegt). Rueckgabe ``{"name", "fingerprint",
    "current", "unchanged", "differences"}`` oder ``None`` ohne Vorlage.
    """
    if not template_info:
        return None
    cur_fp = fingerprint(current)
    ref = template_info.get("settings") or {}
    same = cur_fp == template_info.get("fingerprint")
    return {
        "name": template_info.get("name", ""),
        "fingerprint": template_info.get("fingerprint", ""),
        "current": cur_fp,
        "unchanged": same,
        "differences": [] if same else differences(ref, current),
    }
