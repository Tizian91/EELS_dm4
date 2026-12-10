"""ELNES-Rezepte: feste Auswerte-Einstellungen je Element.

Zweck: Netto-Kanten verschiedener Proben nachweislich mit DENSELBEN
Einstellungen berechnen und normieren, damit Zustaende vergleichbar bleiben.
Ein Rezept ist eine kleine JSON-Datei mit, je Element,

* ``method``      - ``"model"`` (voll − Element) oder ``"preedge"``
                    (Vorkanten-Power-Law),
* ``preedge``     - Untergrund-Fenster relativ zum Onset (nur ``preedge``),
* ``norm``        - Normierfenster relativ zum Onset,
* ``model``       - optional ``{"name", "fingerprint"}``: Fingerabdruck der
                    Modell-Einstellungen (s. :mod:`model_template`), mit denen
                    das Rezept erstellt wurde. Bei Methode Modell legen die
                    Fit-Bereiche des Modells den Untergrund fest.

Der **Fingerabdruck** ist ein Hash ueber die normierte Form (Zahlen gerundet,
Fenster sortiert). Abweichungen werden gemeldet, aber nicht gesperrt.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

FORMAT = "eels_elnes_recipe"
VERSION = 1
RECIPE_FILE = "elnes_recipe.json"
DEFAULT_PREEDGE = [-30.0, -3.0]


def _win(w) -> Optional[List[float]]:
    if not w or len(w) != 2:
        return None
    return sorted(round(float(v), 2) for v in w)


def canonical_element(spec: Dict[str, Any]) -> Dict[str, Any]:
    method = "preedge" if (spec or {}).get("method") == "preedge" else "model"
    out: Dict[str, Any] = {"method": method, "norm": _win(spec.get("norm"))}
    if method == "preedge":
        out["preedge"] = _win(spec.get("preedge")) or list(DEFAULT_PREEDGE)
    mdl = spec.get("model") or {}
    if mdl.get("fingerprint"):
        out["model"] = str(mdl["fingerprint"])
    return out


def canonical(elements: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {str(el): canonical_element(spec)
            for el, spec in sorted((elements or {}).items())}


def fingerprint(elements: Dict[str, Dict[str, Any]]) -> str:
    blob = json.dumps(canonical(elements), sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def make(name: str, elements: Dict[str, Dict[str, Any]],
         note: str = "") -> Dict[str, Any]:
    """Rezept (Dict) bauen. ``elements``: ``{el: {method, preedge, norm,
    model}}``."""
    els = {}
    for el, spec in (elements or {}).items():
        c = canonical_element(spec)
        e = {"method": c["method"], "norm": c["norm"]}
        if c["method"] == "preedge":
            e["preedge"] = c["preedge"]
        mdl = spec.get("model") or {}
        if mdl.get("fingerprint"):
            e["model"] = {"name": str(mdl.get("name") or ""),
                          "fingerprint": str(mdl["fingerprint"])}
        els[str(el)] = e
    if not els:
        raise ValueError("Das Rezept enthält keine Elemente.")
    return {"format": FORMAT, "version": VERSION, "name": str(name),
            "note": str(note or ""),
            "created": datetime.now().isoformat(timespec="seconds"),
            "fingerprint": fingerprint(els), "elements": els}


def save_file(path: str, recipe: Dict[str, Any]) -> None:
    out = {k: v for k, v in recipe.items()
           if k not in ("fingerprint_stored", "edited")}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)


def validate(recipe: Any) -> Dict[str, Any]:
    """Rezept pruefen, Fingerabdruck aus dem Inhalt neu bilden."""
    if not isinstance(recipe, dict) or recipe.get("format") != FORMAT:
        raise ValueError("Die Datei ist kein ELNES-Rezept.")
    if int(recipe.get("version", 0)) > VERSION:
        raise ValueError(
            f"Rezept hat Version {recipe.get('version')} - dieses Programm "
            f"kennt nur bis Version {VERSION}. Bitte Programm aktualisieren.")
    els = recipe.get("elements")
    if not isinstance(els, dict) or not els:
        raise ValueError("Das Rezept enthält keine Elemente.")
    fp = fingerprint(els)
    stored = recipe.get("fingerprint")
    recipe["fingerprint_stored"] = stored
    recipe["fingerprint"] = fp
    recipe["edited"] = bool(stored and stored != fp)
    return recipe


def load_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        try:
            r = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Keine gültige JSON-Datei: {exc}") from exc
    return validate(r)


def spec_for(recipe: Optional[Dict[str, Any]], element: Optional[str]
             ) -> Optional[Dict[str, Any]]:
    if not recipe or not element:
        return None
    s = (recipe.get("elements") or {}).get(element)
    return canonical_element(s) if s else None


def _wtxt(w) -> str:
    return f"{w[0]:+g}…{w[1]:+g} eV" if w else "–"


def differences(recipe: Optional[Dict[str, Any]], element: str,
                method: Optional[str] = None,
                preedge: Optional[List[float]] = None,
                model_fp: Optional[str] = None,
                norm: Any = "skip") -> List[str]:
    """Lesbare Abweichungen der Einstellungen von ``recipe`` fuer
    ``element``. ``norm="skip"`` -> Normierfenster nicht pruefen; ``None`` =
    Normierung aus."""
    spec = spec_for(recipe, element)
    if spec is None:
        return [f"{element} nicht im Rezept"]
    out = []
    if method is not None:
        m = "preedge" if method == "preedge" else "model"
        if m != spec["method"]:
            out.append("Methode")
        elif m == "preedge" and _win(preedge) != spec.get("preedge"):
            out.append(f"Vorkanten-Fenster ({_wtxt(_win(preedge))} statt "
                       f"{_wtxt(spec.get('preedge'))})")
    if spec.get("model") and model_fp is not None and model_fp != spec["model"]:
        mdl = ((recipe.get("elements") or {}).get(element) or {}).get("model") or {}
        out.append(f"Modell-Einstellungen ≠ „{mdl.get('name', '')}“")
    if norm != "skip" and spec.get("norm") and _win(norm) != spec["norm"]:
        out.append(f"Normierfenster ({_wtxt(_win(norm))} statt "
                   f"{_wtxt(spec['norm'])})" if norm else
                   "Normierung aus")
    return out


def stamp(recipe: Optional[Dict[str, Any]], element: str, method: str,
          preedge: Optional[List[float]], model_fp: Optional[str]
          ) -> Dict[str, Any]:
    """Rezept-Vermerk fuer eine berechnete Netto-Kante (leer ohne Rezept)."""
    if not recipe:
        return {}
    spec = spec_for(recipe, element)
    return {"recipe": {"name": recipe.get("name", ""),
                       "fingerprint": recipe.get("fingerprint", ""),
                       "norm": (spec or {}).get("norm")},
            "recipe_diff": differences(recipe, element, method, preedge,
                                       model_fp)}


def entry_status(e: Dict[str, Any], norm: Any = "skip"):
    """(``None`` ohne Rezept | ``True`` passt | ``False``, Abweichungen) eines
    festgehaltenen Eintrags; ``norm`` = verwendetes Normierfenster."""
    r = e.get("recipe")
    if not r:
        return None, []
    diffs = list(e.get("recipe_diff") or [])
    if norm != "skip" and r.get("norm") and _win(norm) != _win(r["norm"]):
        diffs.append(f"Normierfenster ({_wtxt(_win(norm))} statt "
                     f"{_wtxt(_win(r['norm']))})" if norm else "Normierung aus")
    return not diffs, diffs


def summary(recipe: Dict[str, Any]) -> str:
    parts = []
    for el, s in sorted((recipe.get("elements") or {}).items()):
        c = canonical_element(s)
        txt = f"{el}: " + ("Modell" if c["method"] == "model"
                           else f"Vorkante {_wtxt(c['preedge'])}")
        txt += f", Norm {_wtxt(c['norm'])}"
        parts.append(txt)
    return "; ".join(parts)


# ----------------------------------------------------------------------
# Session (aktives Rezept)
# ----------------------------------------------------------------------
def active(session) -> Optional[Dict[str, Any]]:
    r = getattr(session, "elnes_recipe", None)
    return r if isinstance(r, dict) else None


def set_active(session, recipe: Optional[Dict[str, Any]],
               source: str = "") -> None:
    session.elnes_recipe = recipe
    if recipe:
        session.record("elnes_recipe", f"ELNES recipe '{recipe.get('name')}' "
                       "activated", recipe=recipe.get("name"),
                       fingerprint=recipe.get("fingerprint"),
                       edited=bool(recipe.get("edited")), file=source or None,
                       settings=summary(recipe))
    else:
        session.record("elnes_recipe", "ELNES recipe released")


def save_session(session, path: str) -> None:
    fpath = os.path.join(path, RECIPE_FILE)
    r = active(session)
    if not r:
        if os.path.exists(fpath):
            os.remove(fpath)
        return
    save_file(fpath, r)


def load_session(session, path: str) -> None:
    session.elnes_recipe = None
    fpath = os.path.join(path, RECIPE_FILE)
    if not os.path.exists(fpath):
        return
    try:
        session.elnes_recipe = load_file(fpath)
    except (OSError, ValueError):
        session.elnes_recipe = None
