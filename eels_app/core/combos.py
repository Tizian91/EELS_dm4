"""Kombinierte Karten: Datenquelle (ganze Karte oder ROI) und festgehaltene
Ergebnisse.

DATENQUELLE: Eine Kombination rechnet entweder ausschliesslich mit den Modellen
der GANZEN Karte (``roi=None``) oder ausschliesslich mit den Pixelkarten EINER
ROI (``roi="ROI 1"``). Fuer die ROI liefert :class:`RoiView` eine Sicht, die
sich gegenueber :func:`quantification.combine_model_maps` wie eine Session
verhaelt (``model_names``/``get_model_instance``) - die Rechnung selbst
(skalengetreue Normierung, Arithmetik, Ankern, k-Faktoren) bleibt dieselbe.
Alle beteiligten Pixelkarten muessen denselben Ausschnitt haben.

FESTHALTEN: Eine berechnete Kombination ist zunaechst eine Vorschau.
:func:`hold` uebernimmt sie in ``session.combos`` mit Rezept (welche Elemente
aus welchen Modellen, Arithmetik, Typ, Anker, k-Faktoren), Herkunfts-Stempeln
je Modell (Fingerabdruck, Fit-Zeit, Pruefsumme der Intensitaeten), Kennzahlen
je Element und den Karten selbst. Gespeichert als ``combos.json`` plus
``combos/<id>/<element>.hspy`` im Session-Ordner. :func:`status` vergleicht die
Stempel mit dem aktuellen Stand (aktuell / veraltet / Quelle fehlt).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .session import EELSSession

COMBOS_FILE = "combos.json"
COMBOS_DIR = "combos"
WHOLE_LABEL = "Ganze Karte"

OP_LABELS = {"add": "A+B", "sub": "A−B", "mean": "(A+B)/2"}
STATUS_TEXT = {"ok": "aktuell", "stale": "veraltet", "missing": "Quelle fehlt",
               None: "ungeprüft"}


# ----------------------------------------------------------------------
# Datenquelle
# ----------------------------------------------------------------------
class RoiView:
    """Session-artige Sicht auf die Pixelkarten EINER ROI.

    ``model_names()`` = Modelle mit Pixelkarte dieser ROI;
    ``get_model_instance(name)`` liefert ``.model`` (gefittetes Ausschnitt-
    Modell), ``.maps`` (at%-Karten der Pixelkarte bzw. daraus berechnet) und
    ``.quant_params``. ``locs[name]`` = Ausschnitt ``(a, c, b, d)``.
    """

    def __init__(self, session: EELSSession, roi_name: str) -> None:
        from . import rois
        self.base = session
        self.roi = roi_name
        self._mi: Dict[str, Any] = {}
        self.locs: Dict[str, Tuple[int, int, int, int]] = {}
        self.entries: Dict[str, Dict[str, Any]] = {}
        rois.get(session, roi_name)          # KeyError, wenn die ROI fehlt
        for e in rois.map_entries(session):
            if e["roi"] != roi_name:
                continue
            model_name = e["model"]
            # Gespeicherte Pixelkarte oder (ROI „Gesamte Karte“) Verweis auf
            # den Ganzkarten-Fit.
            ms, _ = rois.get_map(session, roi_name, model_name)
            if ms is None:
                continue
            try:
                mi = ms.get_model_instance()
            except Exception:  # noqa: BLE001
                continue
            self._mi[model_name] = _RoiModel(model_name, mi, ms)
            self.locs[model_name] = tuple(int(v) for v in e.get("loc") or ())
            self.entries[model_name] = e

    @classmethod
    def empty(cls, session: EELSSession, roi_name: str) -> "RoiView":
        """Sicht ohne Pixelkarten (z. B. ROI geloescht)."""
        v = cls.__new__(cls)
        v.base, v.roi, v._mi, v.locs, v.entries = session, roi_name, {}, {}, {}
        return v

    def model_names(self) -> List[str]:
        return list(self._mi)

    def get_model_instance(self, name: Optional[str] = None):
        if name not in self._mi:
            raise KeyError(f"Keine Pixelkarte von '{name}' in ROI '{self.roi}'.")
        return self._mi[name]

    def add_log(self, msg: str) -> None:
        self.base.add_log(f"[ROI {self.roi}] {msg}")


class _RoiModel:
    """Modell einer ROI-Pixelkarte; ``maps`` (at%) erst bei Bedarf."""

    def __init__(self, name: str, mi, map_session) -> None:
        self.name = name
        self.model = getattr(mi, "model", None)
        self.quant_params = dict(getattr(mi, "quant_params", None) or {})
        self.signal_hl = getattr(map_session, "signal_hl", None)
        self._stored = dict(getattr(mi, "maps", None) or {})
        self._maps = None

    @property
    def maps(self) -> Dict[str, Any]:
        if self._maps is None:
            self._maps = self._stored or (
                _at_from_model(self.model) if self.model is not None else {})
        return self._maps


def _at_from_model(model) -> Dict[str, Any]:
    """at%-Karten aus den Intensitaeten eines Modells (alle Elemente)."""
    from . import quantification as q
    try:
        im = q._intensity_maps_from_model(model)
    except Exception:  # noqa: BLE001
        return {}
    if not im:
        return {}
    total = sum(np.asarray(s.data, dtype=float) for s in im.values())
    out = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for el, s in im.items():
            m = s.deepcopy()
            m.data = 100.0 * np.asarray(s.data, dtype=float) / total
            m.metadata.General.title = f"{el} (at%)"
            out[el] = m
    return out


def view(session: EELSSession, roi: Optional[str] = None):
    """Rechen-Grundlage: die Session selbst (ganze Karte) oder :class:`RoiView`."""
    return session if not roi else RoiView(session, roi)


def available_models(session: EELSSession, roi: Optional[str] = None) -> List[str]:
    """Modelle, die fuer die Quelle Karten haben (ROI: nur mit Pixelkarte)."""
    if not roi:
        return session.model_names()
    try:
        return RoiView(session, roi).model_names()
    except KeyError:
        return []


def rois_with_maps(session: EELSSession) -> List[str]:
    """ROIs mit mindestens einer Pixelkarte (Reihenfolge der ROI-Liste)."""
    from . import rois
    seen = []
    for e in rois.map_entries(session):
        if e["roi"] not in seen:
            seen.append(e["roi"])
    return seen


def common_loc(v, models: List[str]) -> Optional[Tuple[int, int, int, int]]:
    """Gemeinsamer Ausschnitt der Pixelkarten ``models`` (None = ganze Karte).

    Wirft ValueError, wenn die Pixelkarten an verschiedenen Stellen liegen."""
    if not isinstance(v, RoiView):
        return None
    locs = {m: v.locs[m] for m in models if m in v.locs}
    if not locs:
        return None
    distinct = set(locs.values())
    if len(distinct) > 1:
        txt = "; ".join(f"{m}: x {l[0]}–{l[2] - 1}, y {l[1]}–{l[3] - 1}"
                        for m, l in locs.items())
        raise ValueError(
            f"Die Pixelkarten der ROI '{v.roi}' liegen an verschiedenen Stellen "
            f"({txt}). Die ROI wurde zwischen den Fits verschoben - bitte die "
            "betroffenen Pixelkarten neu fitten.")
    return next(iter(distinct))


def keep_mask(session: EELSSession, roi: Optional[str], shape, loc=None):
    """Behalten-Maske fuer die Kartenform ``shape``: Pixel-Ausschluss (ganze
    Karte) bzw. Ausschluss + t/λ-Fenster der ROI, auf den Ausschnitt
    zugeschnitten. None = alles behalten."""
    from . import exclusion as exc
    if not roi:
        return exc.keep_mask(session, shape)
    from . import rois
    if not loc or len(loc) != 4:
        return None
    return rois.map_keep_mask(session, roi, shape, loc)


def source_text(roi: Optional[str], loc=None) -> str:
    if not roi:
        return WHOLE_LABEL
    if loc and len(loc) == 4:
        a, c, b, d = loc
        return f"ROI {roi} (x {a}–{b - 1}, y {c}–{d - 1})"
    return f"ROI {roi}"


# ----------------------------------------------------------------------
# Rezept -> Karten
# ----------------------------------------------------------------------
def involved_models(recipe: Dict[str, Any]) -> List[str]:
    out = []
    for m in (recipe.get("element_sources") or {}).values():
        if m and m not in out:
            out.append(m)
    if recipe.get("operation"):
        for m in (recipe.get("model_a"), recipe.get("model_b")):
            if m and m not in out:
                out.append(m)
    return out


def kind_text(recipe: Dict[str, Any]) -> str:
    if not recipe.get("as_atomic_percent", True):
        txt = "Intensität"
    elif recipe.get("renorm", True):
        txt = "at% (gemeinsam normiert)"
    else:
        txt = "at% je Modell"
    if recipe.get("operation"):
        txt += f" · {recipe.get('model_a')} {OP_LABELS.get(recipe['operation'], recipe['operation'])} {recipe.get('model_b')}"
    if recipe.get("anchor_element"):
        txt += (f" · geankert auf {recipe['anchor_element']} "
                f"(Ref {recipe.get('anchor_ref_model')})")
    if recipe.get("k_factors"):
        txt += " · k-kalibriert"
    return txt


def assignment_text(recipe: Dict[str, Any]) -> str:
    src = recipe.get("element_sources") or {}
    if recipe.get("operation"):
        op = OP_LABELS.get(recipe["operation"], recipe["operation"])
        return ", ".join(f"{el}←{recipe.get('model_a')} {op} {recipe.get('model_b')}"
                         for el in src) or "—"
    return ", ".join(f"{el}←{m}" for el, m in src.items()) or "—"


def compute(session: EELSSession, recipe: Dict[str, Any]) -> Dict[str, Any]:
    """Kombination nach ``recipe`` berechnen.

    Rueckgabe ``{"maps", "loc", "mask", "details", "stamps", "kind"}``.
    Wirft ValueError bei ungueltiger Quelle/Lage."""
    from . import quantification as q
    roi = recipe.get("roi") or None
    v = view(session, roi)
    models = involved_models(recipe)
    missing = [m for m in models if m not in v.model_names()]
    if missing:
        where = f"ROI '{roi}'" if roi else "der Session"
        raise ValueError(f"Modell(e) {', '.join(missing)} ohne Karten in {where}.")
    loc = common_loc(v, models)
    mask = None
    if roi:
        shape = _map_shape(v, models)
        if shape is not None:
            mask = keep_mask(session, roi, shape, loc)
    else:
        from . import exclusion as exc
        shape = exc.nav_shape(session)
        mask = exc.keep_mask(session, shape) if shape else None
    details: Dict[str, Any] = {}
    maps = q.combine_model_maps(
        v, element_sources=dict(recipe.get("element_sources") or {}),
        operation=recipe.get("operation"),
        model_a=recipe.get("model_a"), model_b=recipe.get("model_b"),
        as_atomic_percent=bool(recipe.get("as_atomic_percent", True)),
        renorm=bool(recipe.get("renorm", True)),
        anchor_element=recipe.get("anchor_element"),
        anchor_ref_model=recipe.get("anchor_ref_model"),
        mask=mask, k_factors=recipe.get("k_factors") or None,
        details=details)
    stamps = {m: stamp(session, roi, m, v=v) for m in models}
    return {"maps": maps, "loc": loc, "mask": mask, "details": details,
            "stamps": stamps, "kind": kind_text(recipe)}


def _map_shape(v: RoiView, models: List[str]):
    """(Zeilen, Spalten) der Pixelkarten (aus dem ersten Modell mit Karte)."""
    from . import quantification as q
    for m in models:
        try:
            mi = v.get_model_instance(m)
        except KeyError:
            continue
        maps = mi.maps or {}
        if not maps and mi.model is not None:
            maps = q._intensity_maps_from_model(mi.model)
        for s in maps.values():
            d = np.asarray(s.data)
            return tuple(d.shape) if d.ndim == 2 else (1, d.size)
    return None


# ----------------------------------------------------------------------
# Herkunfts-Stempel / Status
# ----------------------------------------------------------------------
def _checksum(v, model_name: str) -> Optional[str]:
    """Pruefsumme der gefitteten Intensitaeten (erkennt jeden Neu-Fit)."""
    from . import quantification as q
    try:
        mi = v.get_model_instance(model_name)
    except KeyError:
        return None
    if getattr(mi, "model", None) is None:
        return None
    try:
        im = q._intensity_maps_from_model(mi.model)
    except Exception:  # noqa: BLE001
        return None
    if not im:
        return None
    h = hashlib.sha1()
    for el in sorted(im):
        d = np.nan_to_num(np.asarray(im[el].data, dtype=float))
        h.update(el.encode())
        h.update(np.asarray(d, dtype=np.float32).tobytes())
    return h.hexdigest()[:16]


def _whole_fit_time(session: EELSSession, model_name: str) -> Optional[str]:
    for e in reversed(getattr(session, "processing", None) or []):
        if e.get("model") != model_name:
            continue
        if e.get("step") not in ("fit_map", "fit_explicit"):
            continue
        if (e.get("params") or {}).get("whole_map") is False:
            continue
        return e.get("time")
    return None


def stamp(session: EELSSession, roi: Optional[str], model_name: str,
          v=None) -> Dict[str, Any]:
    """Herkunft eines beteiligten Modells bzw. einer ROI-Pixelkarte."""
    from . import rois
    if v is None:
        try:
            v = view(session, roi)
        except KeyError:
            return {}
    out: Dict[str, Any] = {"checksum": _checksum(v, model_name)}
    if roi:
        e = getattr(v, "entries", {}).get(model_name) or {}
        out.update({"map_id": e.get("id"), "fit_time": e.get("time"),
                    "loc": list(e.get("loc") or []),
                    "fingerprint": e.get("fingerprint"),
                    "data_source": e.get("source", "raw")})
    else:
        fp, tpl = rois._settings_fingerprint(session, model_name)
        try:
            src = getattr(session.get_model_instance(model_name),
                          "source_signal", "raw")
        except KeyError:
            src = None
        out.update({"fit_time": _whole_fit_time(session, model_name),
                    "fingerprint": fp, "template": tpl,
                    "data_source": "pca" if src == "pca" else "raw"})
    return out


def status(session: EELSSession, e: Dict[str, Any]) -> Tuple[Optional[str], List[str]]:
    """``(code, gruende)``: ``"ok"``, ``"stale"``, ``"missing"`` oder None
    (nicht pruefbar, z. B. Modell ohne Live-Fit)."""
    roi = (e.get("recipe") or {}).get("roi") or None
    try:
        v = view(session, roi)
    except KeyError:
        return "missing", [f"ROI '{roi}' existiert nicht mehr."]
    reasons_missing, reasons_stale = [], []
    checked = False
    for m, old in (e.get("stamps") or {}).items():
        if m not in v.model_names():
            reasons_missing.append(
                f"{m}: keine Pixelkarte mehr in ROI '{roi}'." if roi
                else f"Modell '{m}' existiert nicht mehr.")
            continue
        now = stamp(session, roi, m, v=v)
        if roi and old.get("loc") and now.get("loc") and \
                list(old["loc"]) != list(now["loc"]):
            reasons_stale.append(f"{m}: Pixelkarte liegt an anderer Stelle.")
            checked = True
            continue
        if old.get("checksum") and now.get("checksum"):
            checked = True
            if old["checksum"] != now["checksum"]:
                reasons_stale.append(f"{m}: neu gefittet (Intensitäten geändert).")
        elif old.get("fit_time") and now.get("fit_time"):
            checked = True
            if old["fit_time"] != now["fit_time"]:
                reasons_stale.append(f"{m}: neu gefittet ({now['fit_time']}).")
    if reasons_missing:
        return "missing", reasons_missing + reasons_stale
    if reasons_stale:
        return "stale", reasons_stale
    return ("ok" if checked else None), []


# ----------------------------------------------------------------------
# Festgehaltene Eintraege
# ----------------------------------------------------------------------
def entries(session: EELSSession) -> List[Dict[str, Any]]:
    if not isinstance(getattr(session, "combos", None), list):
        session.combos = []
    return session.combos


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _new_id(session: EELSSession) -> str:
    used = {e.get("id") for e in entries(session)}
    i = 1
    while f"c{i}" in used:
        i += 1
    return f"c{i}"


def recipe_key(recipe: Dict[str, Any]) -> str:
    r = {k: v for k, v in recipe.items() if k != "k_model"}
    return json.dumps(_jsonable(r), sort_keys=True)


def auto_label(e: Dict[str, Any]) -> str:
    r = e.get("recipe") or {}
    src = f"ROI {r['roi']}" if r.get("roi") else WHOLE_LABEL
    typ = ("Int." if not r.get("as_atomic_percent", True) else "at%")
    return f"{src} · {assignment_text(r)} · {typ}"


def stats(maps: Dict[str, Any], mask=None) -> Dict[str, Dict[str, float]]:
    out = {}
    for el, s in (maps or {}).items():
        d = np.asarray(s.data, dtype=float)
        if mask is not None and getattr(mask, "shape", None) == d.shape:
            d = d[np.asarray(mask, dtype=bool)]
        d = d[np.isfinite(d)]
        out[el] = {"mean": float(np.mean(d)) if d.size else float("nan"),
                   "std": float(np.std(d)) if d.size else float("nan"),
                   "n": int(d.size)}
    return out


def hold(session: EELSSession, recipe: Dict[str, Any],
         result: Dict[str, Any], eid: Optional[str] = None) -> Dict[str, Any]:
    """Berechnete Kombination (``result`` von :func:`compute`) festhalten.

    Gleiches Rezept bzw. ``eid`` -> ersetzt den Eintrag (Id und Name bleiben).
    """
    e = {"recipe": _jsonable(dict(recipe)),
         "kind": result.get("kind") or kind_text(recipe),
         "loc": list(result["loc"]) if result.get("loc") else None,
         "stamps": _jsonable(result.get("stamps") or {}),
         "details": _jsonable(result.get("details") or {}),
         "stats": stats(result.get("maps"), result.get("mask")),
         "held": _now(),
         "_maps": {el: s.deepcopy() for el, s in (result.get("maps") or {}).items()}}
    lst = entries(session)
    key = recipe_key(e["recipe"])
    for i, old in enumerate(lst):
        if (eid and old.get("id") == eid) or (not eid and
                                               recipe_key(old.get("recipe") or {}) == key):
            e["id"] = old.get("id")
            old_auto = old.get("label") == auto_label(old)
            e["label"] = auto_label(e) if old_auto else old.get("label")
            lst[i] = e
            break
    else:
        e["id"] = _new_id(session)
        e["label"] = auto_label(e)
        lst.append(e)
    r = e["recipe"]
    session.record(
        "combine_hold", f"Combined maps kept: {e['label']}",
        source=source_text(r.get("roi"), e.get("loc")),
        element_sources=r.get("element_sources"),
        operation=r.get("operation"), model_a=r.get("model_a"),
        model_b=r.get("model_b"), result_type=e["kind"],
        anchor_element=r.get("anchor_element"),
        anchor_factors=e["details"].get("anchor_factors") or None,
        k_factors=r.get("k_factors"),
        mean={el: round(s["mean"], 4) for el, s in e["stats"].items()},
        std={el: round(s["std"], 4) for el, s in e["stats"].items()})
    return e


def get(session: EELSSession, eid: str) -> Optional[Dict[str, Any]]:
    for e in entries(session):
        if e.get("id") == eid:
            return e
    return None


def remove(session: EELSSession, eid: str) -> None:
    session.combos = [e for e in entries(session) if e.get("id") != eid]


def maps_of(e: Dict[str, Any]) -> Dict[str, Any]:
    return dict(e.get("_maps") or {})


def rename_roi(session: EELSSession, old: str, new: str) -> None:
    for e in entries(session):
        r = e.get("recipe") or {}
        if r.get("roi") == old:
            auto = e.get("label") == auto_label(e)
            r["roi"] = new
            if auto:
                e["label"] = auto_label(e)


def rename_model(session: EELSSession, old: str, new: str) -> None:
    def ren(x):
        return new if x == old else x

    for e in entries(session):
        auto = e.get("label") == auto_label(e)
        r = e.get("recipe") or {}
        r["element_sources"] = {el: ren(m) for el, m in
                                (r.get("element_sources") or {}).items()}
        for k in ("model_a", "model_b", "anchor_ref_model", "k_model"):
            if r.get(k) is not None:
                r[k] = ren(r[k])
        e["stamps"] = {ren(m): s for m, s in (e.get("stamps") or {}).items()}
        det = e.get("details") or {}
        if det.get("anchor_factors"):
            det["anchor_factors"] = {ren(m): f for m, f in det["anchor_factors"].items()}
        if auto:
            e["label"] = auto_label(e)


# ----------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------
def _fmt(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    return "" if not np.isfinite(v) else f"{v:.6g}".replace(".", ",")


def recipe_text(e: Dict[str, Any]) -> str:
    r = e.get("recipe") or {}
    parts = [assignment_text(r), e.get("kind") or kind_text(r)]
    af = (e.get("details") or {}).get("anchor_factors") or {}
    scaled = {m: f for m, f in af.items() if m != r.get("anchor_ref_model")}
    if scaled:
        parts.append("Anker-Faktoren " + ", ".join(
            f"{m} ×{float(f):.3f}" for m, f in scaled.items()))
    if r.get("k_factors"):
        parts.append("k (" + str(r.get("k_model") or "?") + "): " + ", ".join(
            f"{el}={float(k):.3f}" for el, k in r["k_factors"].items()))
    return " | ".join(parts)


def stamps_text(e: Dict[str, Any]) -> str:
    out = []
    for m, s in (e.get("stamps") or {}).items():
        src = "PCA" if s.get("data_source") == "pca" else "Roh"
        out.append(f"{m} ({src}, Fit {s.get('fit_time') or '?'})")
    return "; ".join(out)


def write_csv(session: EELSSession, items: List[Dict[str, Any]], path: str) -> int:
    """Festgehaltene Kombinationen als CSV (Semikolon, deutsches Komma):
    eine Zeile je Eintrag x Element."""
    import csv
    head = ["Name", "Quelle", "Element", "Element aus", "Typ", "Mittel", "Std",
            "Pixel", "Rezept", "Herkunft", "Status", "Festgehalten"]
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(head)
        for e in items:
            r = e.get("recipe") or {}
            code, _ = status(session, e)
            src = r.get("element_sources") or {}
            for el, st in (e.get("stats") or {}).items():
                if r.get("operation"):
                    frm = (f"{r.get('model_a')} {OP_LABELS.get(r['operation'], '')} "
                           f"{r.get('model_b')}")
                else:
                    frm = src.get(el, "")
                w.writerow([e.get("label", ""), source_text(r.get("roi"), e.get("loc")),
                            el, frm, e.get("kind", ""), _fmt(st.get("mean")),
                            _fmt(st.get("std")), st.get("n", ""), recipe_text(e),
                            stamps_text(e), STATUS_TEXT.get(code, ""),
                            e.get("held", "")])
                n += 1
    return n


# ----------------------------------------------------------------------
# Persistenz (combos.json + combos/<id>/<element>.hspy)
# ----------------------------------------------------------------------
def _jsonable(v):
    if isinstance(v, np.ndarray):
        return [_jsonable(x) for x in v.tolist()]
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return f if np.isfinite(f) else None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "x"


def save(session: EELSSession, path: str) -> None:
    import shutil
    from .session import _sanitize_signal_metadata
    fpath = os.path.join(path, COMBOS_FILE)
    cdir = os.path.join(path, COMBOS_DIR)
    lst = entries(session)
    if not lst:
        if os.path.exists(fpath):
            os.remove(fpath)
        shutil.rmtree(cdir, ignore_errors=True)
        return
    out = []
    keep_dirs = set()
    for e in lst:
        d = {k: v for k, v in e.items() if not str(k).startswith("_")}
        files = {}
        maps = e.get("_maps") or {}
        if maps:
            edir = os.path.join(cdir, e["id"])
            os.makedirs(edir, exist_ok=True)
            keep_dirs.add(e["id"])
            for el, s in maps.items():
                fname = f"{_safe(el)}.hspy"
                _sanitize_signal_metadata(s)
                s.save(os.path.join(edir, fname), overwrite=True)
                files[el] = fname
        d["map_files"] = files
        out.append(_jsonable(d))
    if os.path.isdir(cdir):
        for name in os.listdir(cdir):
            if name not in keep_dirs:
                shutil.rmtree(os.path.join(cdir, name), ignore_errors=True)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)


def load(session: EELSSession, path: str) -> None:
    session.combos = []
    fpath = os.path.join(path, COMBOS_FILE)
    if not os.path.exists(fpath):
        return
    import hyperspy.api as hs
    with open(fpath, "r", encoding="utf-8") as f:
        raw = json.load(f)
    for e in raw or []:
        maps = {}
        for el, fname in (e.pop("map_files", None) or {}).items():
            p = os.path.join(path, COMBOS_DIR, e.get("id", ""), fname)
            if os.path.exists(p):
                try:
                    maps[el] = hs.load(p)
                except Exception:  # noqa: BLE001
                    pass
        e["_maps"] = maps
        session.combos.append(e)
