"""HyperSpy-/exspy-Kernlogik der EELS-Quantifizierung.

Workflow (an die installierte exspy 0.3.2 angepasst):

1. Mikroskop-Parameter setzen (aus den .dm4-Metadaten meist schon vorhanden).
2. ``add_elements`` am High-/Core-Loss.
3. ``create_model(low_loss=...)`` - bindet das Low-Loss fuer die Korrektur der
   Mehrfachstreuung ein; ``GOS`` waehlt die Wirkungsquerschnitte.
4. Optional Feinstruktur aktivieren.
5. Fit: ``smart_fit`` (nur aktuelles Pixel, Vorschau) oder
   ``multifit(kind='smart')`` (ganzes Spektrumbild - noetig fuer Karten).
6. Karten je Element aus den Kanten-Intensitaeten ableiten. Die Unterschalen
   eines Elements (z. B. Mo M5/M4/M3/M2) sind in exspy per Twin an EINE
   gemeinsame Intensitaet gekoppelt - es zaehlt daher nur die Master-Kante je
   Element (NICHT summieren, sonst Ueberzaehlung). Optional pixelweise auf
   100 % normiert -> Atomprozent (at%).

Wichtig: ``model.quantify()` in dieser Version *druckt* nur die Intensitaeten
des aktuellen Pixels und liefert keine Karten - daher der Weg ueber
``intensity.as_signal()``. Die EELSCLEdge-Intensitaet enthaelt bereits den
GOS-Wirkungsquerschnitt, ihr Verhaeltnis entspricht also dem Atomverhaeltnis.
"""

from __future__ import annotations

import contextlib
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .session import EELSSession


# ----------------------------------------------------------------------
# Setup
# ----------------------------------------------------------------------
def parse_elements(text: str) -> List[str]:
    """Wandelt eine Eingabe wie 'N, Mo, S' in ['N', 'Mo', 'S']."""
    parts = re.split(r"[\s,;]+", text.strip())
    return [p for p in parts if p]


# Ein Bereich: zwei Zahlen, getrennt durch '-' (nur zwischen Ziffern, damit
# negative Startwerte wie '-5-120' funktionieren), ':', '..', 'to' oder Leerraum.
_RANGE_RE = re.compile(
    r"^([-+]?\d*\.?\d+)"
    r"(?:\s*(?:\.\.|to|[:–—])\s*|(?<=[\d.])-|\s+)"
    r"([-+]?\d*\.?\d+)$",
    re.IGNORECASE,
)


def parse_ranges(text: str) -> List[List[float]]:
    """Wandelt 'a-b, c-d' in [[a, b], [c, d]] (eV-Bereiche).

    Trenner zwischen Bereichen: Komma/Semikolon. Trenner der Grenzen: '-',
    ':', '..', 'to' oder Leerzeichen. Negative Startwerte ('-5-120') werden
    korrekt erkannt. Leere/ungueltige Eingabe -> [].
    """
    text = text.strip()
    if not text:
        return []
    ranges: List[List[float]] = []
    for chunk in re.split(r"[;,]", text):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _RANGE_RE.match(chunk)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            ranges.append([min(a, b), max(a, b)])
    return ranges


def parse_reference(text: str) -> Dict[str, float]:
    """Wandelt 'Mo=33, S=65, N=2' in {'Mo':33.0,'S':65.0,'N':2.0} (Referenz-at%).

    Trenner zwischen Elementen: Komma/Semikolon; Element und Wert per '='/':'.
    Ungueltige Teile werden ignoriert.
    """
    out: Dict[str, float] = {}
    for chunk in re.split(r"[;,]", text or ""):
        m = re.match(r"^\s*([A-Za-z]{1,3})\s*[=:]\s*([-+]?\d*\.?\d+)\s*$", chunk)
        if m:
            out[m.group(1)] = float(m.group(2))
    return out


def format_reference(ref: Dict[str, float], decimals: int = 1) -> str:
    """{'Mo':33.0,...} -> 'Mo=33.0, S=65.0' (fuer das Textfeld)."""
    return ", ".join(f"{el}={round(v, decimals)}" for el, v in ref.items())


def set_microscope_parameters(
    session: EELSSession,
    beam_energy: Optional[float] = None,
    convergence_angle: Optional[float] = None,
    collection_angle: Optional[float] = None,
) -> Dict[str, Any]:
    """Setzt die TEM-Parameter am High- und Low-Loss (sofern angegeben).

    Gibt die aktuell gesetzten Werte (aus den Metadaten) zurueck.
    """
    for sig in (session.signal_hl, session.signal_ll):
        if sig is None:
            continue
        kwargs = {}
        if beam_energy is not None:
            kwargs["beam_energy"] = beam_energy
        if convergence_angle is not None:
            kwargs["convergence_angle"] = convergence_angle
        if collection_angle is not None:
            kwargs["collection_angle"] = collection_angle
        if kwargs:
            sig.set_microscope_parameters(**kwargs)
    # Kein eigener Protokolleintrag: build_model haelt die benutzten Werte fest.
    return get_microscope_parameters(session)


def get_microscope_parameters(session: EELSSession) -> Dict[str, Any]:
    """Liest die TEM-Parameter aus den Metadaten des High-Loss."""
    out: Dict[str, Any] = {
        "beam_energy": None,
        "convergence_angle": None,
        "collection_angle": None,
    }
    sig = session.signal_hl or session.signal_ll
    if sig is None:
        return out
    md = sig.metadata
    out["beam_energy"] = md.get_item("Acquisition_instrument.TEM.beam_energy")
    out["convergence_angle"] = md.get_item(
        "Acquisition_instrument.TEM.convergence_angle")
    out["collection_angle"] = md.get_item(
        "Acquisition_instrument.TEM.Detector.EELS.collection_angle")
    return out


# ----------------------------------------------------------------------
# Modell + Fit
# ----------------------------------------------------------------------
def build_model(
    session: EELSSession,
    elements: List[str],
    gos: str = "dft",
    fit_ranges: Optional[List[List[float]]] = None,
    fine_structure: bool = True,
    use_low_loss: bool = True,
    free_edge_onsets: Optional[float] = None,
    source: str = "raw",
    reference: Any = None,
) -> Any:
    """Erstellt das EELS-Modell mit Elementen, GOS und optional Feinstruktur.

    ``reference``: optionales MLLS-Referenzspektrum (:mod:`.mlls`). Die von ihr
    vertretenen Elemente (z. B. Mo, S) bekommen dann KEINE GOS-Kanten, sondern
    werden durch die skalierte Referenz beschrieben (Weisslinien inklusive).

    ``fit_ranges``: Liste von ``[start, stop]``-Bereichen in eV. Der erste
    Bereich wird per ``set_signal_range`` gesetzt, weitere per
    ``add_signal_range`` hinzugefuegt - so lassen sich mehrere, nicht-
    zusammenhaengende Fenster (z. B. nur die Kanten) auswaehlen. None/leer
    -> ganzer Bereich.

    ``free_edge_onsets``: Wenn > 0, duerfen sich die Kantenenergien beim Fit
    innerhalb von ±delta eV um den Datenbankwert verschieben. None/0 -> Kanten
    bleiben fixiert (Standard).

    Hinweis: Fuer eine saubere Untergrund-Schaetzung sollte ein Vorkanten-
    Fenster vor der ersten Kante enthalten sein (PowerLaw).
    """
    import exspy  # noqa: F401

    if not session.has_hl:
        raise ValueError("Kein High-/Core-Loss-Signal geladen.")
    if reference is not None:
        from . import mlls as _mlls
        # Kreuzgefaltete Referenz: Probe (HL+LL) EINMALIG mit dem Referenz-
        # Low-Loss falten (in place, idempotent) - vor der Signalwahl.
        _mlls.prepare_session(session, reference)
        _mlls.check_low_loss(reference, session.signal_ll
                             if (use_low_loss and session.has_ll) else None)

    # Fit-QUELLE waehlen: "pca" -> auf dem entrauschten Signal fitten. Das rohe
    # signal_hl bleibt unangetastet. signal_hl_pca ist aus signal_hl abgeleitet
    # und traegt dessen Metadaten (inkl. Mikroskop-Parameter); zur Sicherheit
    # werden die Acquisition_instrument-Metadaten vor dem create_model kopiert,
    # falls sie erst nach der PCA-Rekonstruktion gesetzt wurden.
    if source == "pca":
        if session.signal_hl_pca is None:
            raise ValueError(
                "Kein PCA-Signal vorhanden - erst in der Vorverarbeitung "
                "'PCA-Zerlegung' + 'Rekonstruieren' ausfuehren.")
        hl = session.signal_hl_pca
        try:
            ai = session.signal_hl.metadata.get_item("Acquisition_instrument")
            if ai is not None:
                hl.metadata.set_item("Acquisition_instrument", ai.as_dictionary())
        except Exception:  # noqa: BLE001
            pass
    else:
        hl = session.signal_hl
    # WICHTIG (Multi-Modell): signal_hl ist ueber ALLE Modelle geteilt.
    # add_elements ADDIERT nur -> ohne Leeren wuerden sich die Elemente
    # frueherer Modelle ansammeln und create_model baut Kanten fuer die
    # Vereinigung (z. B. bekaeme 'Mo,N' eine S-Kante). Vor add_elements daher
    # elements UND subshells (Sets) + Sample.elements leeren (vgl. fit_roi,
    # CLAUDE.md-Eigenheit 14), damit GENAU die angeforderten Kanten entstehen.
    try:
        hl.elements = set()
        hl.subshells = set()
        hl.metadata.set_item("Sample.elements", [])
    except Exception:  # noqa: BLE001
        pass
    from . import mlls
    ref_els = mlls.reference_elements(reference) if reference is not None else []
    gos_elements = [e for e in elements if e not in ref_els]
    hl.add_elements(tuple(gos_elements))

    low_loss = session.signal_ll if (use_low_loss and session.has_ll) else None
    model = hl.create_model(low_loss=low_loss, GOS=gos)

    if fit_ranges:
        # Bereiche auf die Datenachse begrenzen, ausserhalb liegende verwerfen.
        axis = hl.axes_manager.signal_axes[0].axis
        lo, hi = float(axis.min()), float(axis.max())
        clean = []
        for a, b in fit_ranges:
            a, b = max(float(a), lo), min(float(b), hi)
            if b > a:
                clean.append((a, b))
        if clean:
            model.set_signal_range(clean[0][0], clean[0][1])
            for a, b in clean[1:]:
                model.add_signal_range(a, b)
            fit_ranges = clean

    if fine_structure:
        model.enable_fine_structure()

    shifts: Dict[str, float] = {}
    ref_shift = None
    if reference is not None:
        # Referenz-Versatz (+ ggf. Onsets) EINMAL auf dem Mittelspektrum
        # bestimmen, dann fuer die Karte fixieren (schnell, stabil).
        shifts, ref_shift = _calibrate_onsets_on_mean(
            hl, low_loss, gos_elements, gos, fit_ranges, fine_structure,
            free_edge_onsets, reference=reference)
        _apply_onset_shifts(model, shifts)
        comp = mlls.attach(model, reference, shift_free=False)
        comp.shift.value = float(ref_shift)
        session.add_log(
            f"MLLS-Referenz: {mlls.describe(reference)}; Energie-Versatz "
            f"{ref_shift:+.2f} eV (fixiert).")
    elif free_edge_onsets and free_edge_onsets > 0:
        shifts = _calibrate_onsets_on_mean(hl, low_loss, elements, gos,
                                           fit_ranges, fine_structure,
                                           free_edge_onsets)
        _apply_onset_shifts(model, shifts)
    if shifts:
        session.add_log(
            "Onset-Kalibrierung (Grid, ±%.1f eV): " % free_edge_onsets
            + ", ".join(f"{el} {d:+.2f} eV" for el, d in shifts.items()))

    session.model = model
    session.elements = list(elements)
    try:
        session._ensure_active_model().mlls_reference = reference
    except Exception:  # noqa: BLE001
        pass
    # Fit-Quelle am aktiven ModelInstance vermerken (fuer Persistenz/Anzeige).
    try:
        session._ensure_active_model().source_signal = (
            "pca" if source == "pca" else "raw")
    except Exception:  # noqa: BLE001
        pass
    session.add_log(
        f"Modell erstellt: Elemente={elements}, GOS={gos}, "
        f"Quelle={'PCA' if source == 'pca' else 'Roh'}, "
        f"Feinstruktur={'an' if fine_structure else 'aus'}, "
        f"Low-Loss={'ja' if low_loss is not None else 'nein'}"
        + (f", Fit-Bereiche={fit_ranges} eV" if fit_ranges else "")
        + (f", Kanten-Spielraum=±{free_edge_onsets} eV" if free_edge_onsets and free_edge_onsets > 0 else "")
    )
    session.record(
        "build_model", f"Model built: {', '.join(elements)}", per_model=True,
        elements=list(elements), gos=gos,
        edges=[c.name for c in _edge_components(model)],
        background=", ".join(type(c).__name__ for c in model
                             if type(c).__name__ in ("PowerLaw", "Polynomial",
                                                     "Exponential", "Offset"))
        or "none",
        fit_ranges_eV=fit_ranges or "full range",
        fine_structure=bool(fine_structure),
        low_loss_convolution=low_loss is not None,
        data_source="PCA-denoised" if source == "pca" else "raw",
        onset_grid_delta_eV=free_edge_onsets if free_edge_onsets else None,
        onset_shifts_eV=shifts or None,
        **({"mlls_reference_shift_eV": ref_shift} if reference is not None else {}),
        **mlls.record_info(reference),
        **{k: v for k, v in get_microscope_parameters(session).items()})
    return model


def format_ranges(ranges: List[List[float]], decimals: int = 1) -> str:
    """[[a, b], ...] -> 'a-b, c-d' (fuer das Textfeld)."""
    return ", ".join(f"{round(a, decimals)}-{round(b, decimals)}" for a, b in ranges)


def _clamp_ranges(signal: Any, ranges: List[List[float]]) -> List[List[float]]:
    """Begrenzt Bereiche auf die Signal-Energieachse, verwirft leere/aussere."""
    axis = signal.axes_manager.signal_axes[0].axis
    lo, hi = float(axis.min()), float(axis.max())
    out = []
    for a, b in ranges:
        a, b = max(float(a), lo), min(float(b), hi)
        if b > a:
            out.append([a, b])
    return out


def _ensure_background_active(session: EELSSession, model: Any) -> None:
    """Deaktivierten PowerLaw-Untergrund wieder einschalten (mit Log-Hinweis).

    Die GUI deaktiviert den Untergrund nie absichtlich. Ist er trotzdem aus,
    stammt das von einem abgebrochenen ``as_signal`` (s. _preserve_model_state)
    - ohne Reparatur scheitert der explizite Fit, und exspys fit_background
    tut still nichts.
    """
    bgs = list(getattr(model, "_background_components", []))
    if bgs and not any(c.active for c in bgs):
        for c in bgs:
            if c.active_is_multidimensional:
                c.active_is_multidimensional = False
            c.active = True
        session.add_log(
            "Hinweis: Untergrund-Komponente war deaktiviert (Folge eines "
            "abgebrochenen Vorgangs) - wieder aktiviert.")
    # PowerLaw: origin/left_cutoff muessen fest sein (exspy-Standard). Aeltere
    # Versionen des expliziten Fits haben sie per set_parameters_free()
    # freigegeben -> entarteter Fit. Bei so einem Modell still reparieren.
    fixed = []
    for c in bgs:
        if type(c).__name__ != "PowerLaw":
            continue
        for name in ("origin", "left_cutoff"):
            p = getattr(c, name, None)
            if p is not None and p.free:
                p.free = False
                fixed.append(f"{c.name}.{name}")
    if fixed:
        session.add_log("Hinweis: Untergrund-Parameter " + ", ".join(fixed)
                        + " waren faelschlich frei - wieder fixiert.")


def _explicit_pre_edges(model: Any, bg_end: float):
    """Kanten-Umbau fuer den expliziten Fit (einmal je Modell und Fenster).

    Kanten, deren Onset VOR dem Ende des Background-Fensters liegt (z. B.
    Mo-M4,5 bei 227 eV vor einem Fenster 350-380 eV), stecken mit ihrem
    Auslaeufer bereits im PowerLaw aus Schritt 1. Im Kanten-Fit (Schritt 2)
    muessen sie AUS bleiben - sonst wird ihr Auslaeufer doppelt gezaehlt und die
    gemeinsame Intensitaet des Elements (exspy koppelt alle Unterschalen per
    Twin) unphysikalisch (Modell im Background-Fenster ueber/unter den Daten).

    Liegt der Twin-Master (die Kante mit der freien Intensitaet) unter diesen
    Kanten, wird die erste verbleibende Kante des Elements neuer Master; die
    abgeschalteten haengen per Twin daran (gleiche Intensitaet, Karten bleiben
    richtig). Elemente, deren Kanten ALLE vor dem Fensterende liegen, bleiben
    unveraendert (sie lassen sich so nicht fitten -> Warnung).

    Rueckgabe ``(pre_edges, whole_elements)``. Der Umbau wird am Modell
    vermerkt und von :func:`_undo_explicit_pre_edges` (normaler Fit)
    zurueckgenommen.
    """
    _undo_explicit_pre_edges(model)
    groups: Dict[str, List[Any]] = {}
    for comp in model:
        if (hasattr(comp, "element") and hasattr(comp, "subshell")
                and hasattr(comp, "onset_energy")
                and not getattr(comp, "isbackground", False)):
            groups.setdefault(comp.element, []).append(comp)
    pre, whole, undo = [], [], []
    for el, comps in groups.items():
        before = [c for c in comps if float(c.onset_energy.value) < float(bg_end)]
        if not before:
            continue
        rest = [c for c in comps if c not in before]
        if not rest:
            whole.append(el)
            continue
        master = next((c for c in comps
                       if getattr(c.intensity, "twin", None) is None), None)
        state = [(c, c.intensity.twin, c.intensity.free, c.active) for c in comps]
        undo.append(state)
        if master is not None and master in before:
            new = rest[0]
            val = float(master.intensity.value)
            new.intensity.twin = None
            new.intensity.free = True
            new.intensity.value = val
            for c in comps:
                if c is not new:
                    c.intensity.twin = new.intensity
        for c in before:
            c.active = False
        pre.extend(before)
    model._eels_explicit_undo = undo
    return pre, whole


def _undo_explicit_pre_edges(model: Any) -> None:
    """Kanten-Umbau aus :func:`_explicit_pre_edges` zuruecknehmen (Twins,
    Frei-Status und Aktiv-Zustand wie vorher; Intensitaet bleibt erhalten)."""
    undo = getattr(model, "_eels_explicit_undo", None)
    if not undo:
        _undo_explicit_restored(model)
        return
    for state in undo:
        # aktuellen (gefitteten) Wert der Element-Intensitaet uebernehmen
        cur = next((c for c, *_ in state
                    if getattr(c.intensity, "twin", None) is None), None)
        val = float(cur.intensity.value) if cur is not None else None
        for c, twin, free, active in state:
            c.intensity.twin = None
        for c, twin, free, active in state:
            if twin is None and val is not None:
                c.intensity.value = val
            c.intensity.free = free
            c.active = active
        for c, twin, free, active in state:
            c.intensity.twin = twin
    model._eels_explicit_undo = None


def _undo_explicit_restored(model: Any) -> None:
    """Rueckbau ohne Vermerk (Modell aus einer gespeicherten Session): Kanten
    bleiben sonst nirgends dauerhaft aus - ist eine Kante eines Elements
    inaktiv, stammt das aus dem expliziten Fit. Dann wieder: alle aktiv, die
    erste Kante des Elements (Modell-Reihenfolge, wie exspy) traegt die freie
    Intensitaet, die uebrigen haengen per Twin daran."""
    groups: Dict[str, List[Any]] = {}
    for comp in model:
        if (hasattr(comp, "element") and hasattr(comp, "subshell")
                and not getattr(comp, "isbackground", False)):
            groups.setdefault(comp.element, []).append(comp)
    for comps in groups.values():
        if all(c.active for c in comps) or len(comps) < 2:
            continue
        cur = next((c for c in comps
                    if getattr(c.intensity, "twin", None) is None), None)
        val = float(cur.intensity.value) if cur is not None else None
        for c in comps:
            c.intensity.twin = None
        first = comps[0]
        if val is not None:
            first.intensity.value = val
        first.intensity.free = True
        for c in comps:
            c.active = True
            if c is not first:
                c.intensity.free = False
                c.intensity.twin = first.intensity


def _explicit_fitter(model: Any, bg: List[float], edges: List[List[float]],
                     pre_edges_bg: bool = True):
    """Zwei-Schritt-Fit EINES Spektrums (aktuelles Pixel) als Funktion.

    1. PowerLaw-Untergrund NUR in ``bg`` (Kanten aus), 2. Untergrund fixieren
    und Kanten in ``edges`` fitten, 3. Untergrund wieder freigeben. Gemeinsam
    genutzt von Karten-Fit (:func:`fit_explicit`), ROI-Mittelspektrum und
    ROI-Karte - damit alle exakt gleich rechnen.

    Kanten mit Onset vor dem Ende von ``bg`` bleiben im Kanten-Fit aus (ihr
    Auslaeufer ist Teil des Untergrunds), s. :func:`_explicit_pre_edges`. Die
    Funktion traegt ``pre_edges`` (Namen) und ``whole_elements`` als Attribute.
    """
    if pre_edges_bg:
        pre, whole = _explicit_pre_edges(model, bg[1])
    else:
        _undo_explicit_pre_edges(model)
        pre, whole = [], []
    pre_set = set(id(c) for c in pre)
    # Freie Untergrund-Parameter EINMAL festhalten (PowerLaw: nur A, r) und
    # nach jedem Pixel genau diese wiederherstellen. NICHT set_parameters_free():
    # das gibt auch origin/left_cutoff frei -> ab Pixel 2 entarteter Untergrund-
    # Fit ("Covariance ... could not be estimated") und verschobene Form.
    bg_free = [(p, p.free) for comp in
               list(getattr(model, "_active_background_components", []))
               for p in comp.parameters]

    def _bg_comps() -> List[Any]:
        # Ohne aktive Untergrund-Komponente wuerde der Kanten-Fit den Untergrund
        # still mitziehen -> falsche at%. Lieber klar scheitern (interne API).
        comps = list(getattr(model, "_active_background_components", []))
        if not comps:
            raise ValueError(
                "Kein aktiver Untergrund (PowerLaw) im Modell gefunden - der "
                "explizite Fit kann den Untergrund nicht fixieren.")
        return comps

    def fit_one() -> None:
        # 1. Untergrund allein
        model.enable_edges()
        model.disable_edges()              # alle Kanten deaktivieren
        model.set_signal_range(bg[0], bg[1])
        model.fit()
        for comp in _bg_comps():
            comp.set_parameters_not_free()  # Untergrund fixieren
        # 2. Kanten auf ihren Bereichen (Kanten vor dem Fensterende bleiben aus)
        model.enable_edges()
        for comp in model:
            if id(comp) in pre_set:
                comp.active = False
        model.set_signal_range(edges[0][0], edges[0][1])
        for a, b in edges[1:]:
            model.add_signal_range(a, b)
        model.fit()
        # 3. Untergrund wieder frei - exakt der vorherige Zustand
        for p, was_free in bg_free:
            p.free = was_free

    fit_one.pre_edges = [c.name for c in pre]
    fit_one.whole_elements = list(whole)
    return fit_one


def _fit_range_start(model: Any) -> Optional[float]:
    """Energie des ersten aktiven Kanals (Beginn des Fit-Bereichs)."""
    try:
        axis = np.asarray(model.axis.axis, dtype=float)
        sw = np.asarray(model._channel_switches, dtype=bool)
        return float(axis[sw][0]) if sw.any() else None
    except Exception:  # noqa: BLE001
        return None


def apply_pre_edges_auto(model: Any) -> str:
    """Automatik-Modus: Kanten mit Onset VOR dem Beginn des Fit-Bereichs
    gehoeren zum Untergrund (s. :func:`_explicit_pre_edges`). Gibt den
    Log-Text zurueck ('' wenn nichts umgebaut wurde)."""
    start = _fit_range_start(model)
    if start is None:
        return ""
    pre, whole = _explicit_pre_edges(model, start)

    class _Info:
        pass
    info = _Info()
    info.pre_edges = [c.name for c in pre]
    info.whole_elements = list(whole)
    return explicit_fit_note(info).replace("Background-Fensters",
                                           "Fit-Bereichs").replace(
        "Ende des Fit-Bereichs", "Beginn des Fit-Bereichs")


def explicit_fit_note(fit_one: Any) -> str:
    """Log-Text zum Kanten-Umbau des expliziten Fits ('' wenn keiner)."""
    out = []
    pre = getattr(fit_one, "pre_edges", None) or []
    whole = getattr(fit_one, "whole_elements", None) or []
    if pre:
        out.append("Im Untergrund (Onset vor Ende des Background-Fensters, im "
                   "Kanten-Fit aus): " + ", ".join(pre) + ".")
    if whole:
        out.append("⚠ " + ", ".join(whole) + ": alle Kanten liegen vor dem Ende "
                   "des Background-Fensters - so nicht sinnvoll fitbar "
                   "(Background-Fenster vor diese Kanten legen).")
    return " ".join(out)


def fit_signal(session: EELSSession, source: Optional[str] = "raw"):
    """HL-Signal fuer einen Fit: ``"pca"`` -> entrauschtes ``signal_hl_pca``
    (mit den Mikroskop-Metadaten des Rohsignals), sonst ``signal_hl``."""
    if source != "pca":
        return session.signal_hl
    if session.signal_hl_pca is None:
        raise ValueError(
            "Modell fittet auf PCA-Daten, aber kein PCA-Signal vorhanden - "
            "erst in der Vorverarbeitung 'PCA-Zerlegung' + 'Rekonstruieren'.")
    hl = session.signal_hl_pca
    try:
        ai = session.signal_hl.metadata.get_item("Acquisition_instrument")
        if ai is not None:
            hl.metadata.set_item("Acquisition_instrument", ai.as_dictionary())
    except Exception:  # noqa: BLE001
        pass
    return hl


def model_source(mi: Any) -> str:
    """Fit-Signal eines Modells: ``"pca"`` oder ``"raw"``."""
    src = getattr(mi, "source_signal", None)
    if src not in ("pca", "raw"):
        src = (getattr(mi, "quant_params", None) or {}).get("source_signal")
    return "pca" if src == "pca" else "raw"


def config_from_model_instance(mi: Any) -> Dict[str, Any]:
    """Fit-Einstellungen (Format wie ``QuantTab.quant_config``) aus den
    gespeicherten Parametern einer ModelInstance."""
    p = mi.quant_params or {}
    elements = list(mi.elements or [])
    fit_only = list(mi.fit_only_elements or [])
    all_el = elements + [e for e in fit_only if e not in elements]
    explicit = None
    if bool(p.get("explicit", False)):
        bgr = parse_ranges(p.get("bg_range_text", ""))
        edr = parse_ranges(p.get("edge_ranges_text", ""))
        fr = bgr + edr
        if bgr and edr:
            explicit = (bgr[0], edr)
    else:
        fr = parse_ranges(p.get("fit_ranges_text", ""))
    cal = p.get("calibration") or {}
    return {
        "elements": all_el,
        "gos": p.get("gos", "dft"),
        "fit_ranges": fr,
        "fine_structure": bool(p.get("fine_structure", False)),
        "use_low_loss": bool(p.get("use_low_loss", True)),
        "method": normalize_method(p.get("method")),
        "explicit": explicit,
        "exclude": fit_only,
        "k_factors": (cal.get("k_factors") if cal.get("enabled") else None),
        "beam_energy": p.get("beam_energy"),
        "convergence_angle": p.get("convergence_angle"),
        "collection_angle": p.get("collection_angle"),
        "free_edge_onsets": p.get("free_edge_onsets"),
        "reference": (getattr(mi, "mlls_reference", None)
                      if p.get("mlls") else None),
        "source": model_source(mi),
        "pre_edges_bg": bool(p.get("pre_edges_bg", False)),
    }


# Lesbare Namen der Fit-Einstellungen (Gegenprobe: was unterscheidet sich?)
FIT_SETTING_LABELS = {
    "elements": "Elemente", "exclude": "Nur-Fit-Elemente", "gos": "GOS",
    "fit_ranges": "Fit-Bereiche", "explicit": "Bereichs-Modus/Fenster",
    "fine_structure": "Feinstruktur", "use_low_loss": "Low-Loss",
    "method": "Fit-Methode", "beam_energy": "Strahlenergie",
    "convergence_angle": "Konvergenzwinkel",
    "collection_angle": "Kollektionswinkel",
    "free_edge_onsets": "Kantenenergien kalibrieren", "mlls": "MLLS-Referenz",
    "source": "Fit-Signal (Roh/PCA)",
    "pre_edges_bg": "Kanten vor Bereich → Untergrund",
}


def fit_settings_canonical(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Physikalisch relevante Fit-Einstellungen in vergleichbarer Form.

    Ohne k-Faktoren/Nur-at%-Auswahl-Wirkung auf den FIT? - Nur-Fit-Elemente
    gehoeren dazu (sie werden mitgefittet), k-Faktoren nicht (reine
    Umrechnung, beide Seiten der Gegenprobe nutzen dieselben).
    """
    def r(v, n=3):
        try:
            return None if v in (None, 0, 0.0) else round(float(v), n)
        except (TypeError, ValueError):
            return None

    def rng(lst):
        return [[round(float(a), 2), round(float(b), 2)] for a, b in (lst or [])]

    ex = cfg.get("explicit")
    ref = cfg.get("reference")
    ref_name = None
    if ref is not None:
        try:
            ref_name = str(ref.metadata.get_item("MLLS.source", "")) or "Referenz"
        except Exception:  # noqa: BLE001
            ref_name = "Referenz"
    return {
        "elements": sorted(cfg.get("elements") or []),
        "source": "pca" if cfg.get("source") == "pca" else "raw",
        "pre_edges_bg": bool(cfg.get("pre_edges_bg", False)),
        "exclude": sorted(cfg.get("exclude") or []),
        "gos": str(cfg.get("gos") or "dft").lower(),
        "fit_ranges": sorted(rng(cfg.get("fit_ranges"))),
        "explicit": ([rng([ex[0]])[0], sorted(rng(ex[1]))] if ex else None),
        "fine_structure": bool(cfg.get("fine_structure")),
        "use_low_loss": bool(cfg.get("use_low_loss", True)),
        # Bei explizitem Modus / MLLS bestimmt nicht die Methode den Fit.
        "method": (None if ex or ref is not None
                   else normalize_method(cfg.get("method"))),
        "beam_energy": r(cfg.get("beam_energy"), 2),
        "convergence_angle": r(cfg.get("convergence_angle"), 3),
        "collection_angle": r(cfg.get("collection_angle"), 3),
        "free_edge_onsets": r(cfg.get("free_edge_onsets"), 3),
        "mlls": ref_name,
    }


def fit_settings_differences(a: Dict[str, Any], b: Dict[str, Any]) -> List[str]:
    """Lesbare Namen der Einstellungen, in denen sich zwei kanonische Sätze
    unterscheiden (fehlende Schluessel werden nicht gewertet)."""
    return [FIT_SETTING_LABELS.get(k, k) for k in FIT_SETTING_LABELS
            if k in a and k in b and a[k] != b[k]]


def _map_fit_settings(session: EELSSession, method: Optional[str] = None,
                      explicit: Any = "keep") -> Dict[str, Any]:
    """Einstellungen des aktiven Modells fuer das Protokoll des Karten-Fits.

    ``method``: tatsaechlich verwendete Fit-Methode (Fit-Knopf), ueberschreibt
    die gespeicherte. Explizit gefittete Karten tragen ihre Fenster.
    """
    try:
        mi = session.get_model_instance(session.active_model_name())
        cfg = config_from_model_instance(mi)
        if method is not None:
            cfg["method"] = method
        if explicit != "keep":
            cfg["explicit"] = explicit   # tatsaechlich verwendete Fenster
        return {"fit_settings": fit_settings_canonical(cfg)}
    except Exception:  # noqa: BLE001 - Protokoll darf den Fit nie stoeren
        return {}


def normalize_method(method: Any) -> str:
    """'smart' | 'fast' | 'mlls' aus UI-Text ('smart (robust)', 'fast (schnell)')."""
    m = str(method or "smart").strip().lower()
    if m.startswith("fast"):
        return "fast"
    if m.startswith("mlls"):
        return "mlls"
    return "smart"


def _explicit_windows(signal: Any, explicit: Any):
    """``explicit=(bg_range, edge_ranges)`` -> geklemmt ``(bg, edges)`` oder None."""
    if not explicit:
        return None
    bg_range, edge_ranges = explicit
    bg = _clamp_ranges(signal, [bg_range]) if bg_range else []
    edges = _clamp_ranges(signal, edge_ranges or [])
    if not bg or not edges:
        raise ValueError("Expliziter Modus: Background- und Kanten-Bereich "
                         "liegen ausserhalb der Datenachse.")
    return bg[0], edges


def fit_explicit(
    session: EELSSession,
    bg_range: List[float],
    edge_ranges: List[List[float]],
    whole_map: bool = True,
    progress_cb: Optional[Any] = None,
    pre_edges_bg: bool = False,
) -> Any:
    """Expliziter Zwei-Schritt-Fit (klassische Fenster-Logik) pro Pixel.

    ``pre_edges_bg``: Kanten mit Onset vor dem Ende des Background-Fensters
    bleiben im Kanten-Fit aus (Auslaeufer = Untergrund).

    1. PowerLaw-Untergrund NUR im ``bg_range`` fitten (Kanten aus).
    2. Untergrund fixieren, Kanten in ``edge_ranges`` fitten.
    3. Untergrund wieder freigeben (fuer das naechste Pixel).

    So bestimmst du explizit, welcher Bereich den Untergrund definiert und
    welche Bereiche die Kanten - funktioniert pixelweise auch fuer Karten.
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    if not bg_range or not edge_ranges:
        raise ValueError("Background-Bereich und mindestens ein Kanten-Bereich noetig.")

    model = session.model
    bg = _clamp_ranges(session.signal_hl, [bg_range])
    edges = _clamp_ranges(session.signal_hl, edge_ranges)
    if not bg or not edges:
        raise ValueError("Bereiche liegen ausserhalb der Datenachse.")
    bg = bg[0]

    _ensure_background_active(session, model)
    fit_one = _explicit_fitter(model, bg, edges, pre_edges_bg=pre_edges_bg)
    note = explicit_fit_note(fit_one)
    if note:
        session.add_log(note)

    # Eigene Bereichsauswahl (aus build_model) sichern und am Ende wieder
    # herstellen - der Fit setzt sie auf die Kanten-Fenster um.
    saved_switches = model._channel_switches.copy()
    try:
        if whole_map:
            am = model.axes_manager
            total = int(am.navigation_size)
            for i, _ in enumerate(am):
                fit_one()
                if progress_cb is not None:
                    progress_cb(i + 1, total)
            session.add_log(
                f"Expliziter Fit ueber {total} Pixel: Background {bg} eV, "
                f"Kanten {edges} eV.")
        else:
            fit_one()
            session.add_log(
                f"Expliziter Fit (aktuelles Pixel): Background {bg} eV, "
                f"Kanten {edges} eV.")
    finally:
        model._channel_switches = saved_switches
    session.record("fit_explicit",
                   "Two-step fit: background window, then edge windows",
                   per_model=True, background_window_eV=list(bg),
                   edge_windows_eV=edges, whole_map=bool(whole_map),
                   **(_map_fit_settings(session, explicit=(list(bg), edges))
                      if whole_map else {}))
    return model


def fit_background(session: EELSSession, whole_map: bool = False,
                   bg_range: Optional[List[float]] = None) -> Any:
    """Fittet nur den Untergrund (PowerLaw) im Vorkanten-Bereich.

    ``bg_range=None``: exspy waehlt das Fenster selbst (Anfang des Fit-Bereichs
    bis kurz vor die erste Kante). ``bg_range=[a, b]`` (expliziter Modus): genau
    in DIESEM Fenster fitten, alle Kanten aus - wie Schritt 1 von
    :func:`fit_explicit`, nur ohne anschliessenden Kanten-Fit. So zeigt die
    Vorschau denselben Untergrund, den der explizite Fit benutzt.

    Die eigene (Mehrfach-)Bereichsauswahl und der Aktiv-Zustand der Kanten
    werden danach wiederhergestellt.
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    model = session.model
    # exspy.fit_background tut OHNE aktiven Untergrund still nichts.
    _ensure_background_active(session, model)
    saved = model._channel_switches.copy()
    where = "ganze Karte" if whole_map else "aktuelles Pixel"
    if bg_range is None:
        try:
            model.fit_background(only_current=not whole_map)
        finally:
            model._channel_switches = saved  # eigene Bereichsauswahl zurueck
        session.add_log(f"Untergrund gefittet ({where}, exspy-Vorkantenfenster).")
        return model

    rng = _clamp_ranges(session.signal_hl, [bg_range])
    if not rng:
        raise ValueError("Background-Bereich liegt ausserhalb der Datenachse.")
    a, b = rng[0]
    was_active = [e for e in model.edges if e.active]
    try:
        model.disable_edges()
        model.set_signal_range(a, b)
        if whole_map:
            model.multifit(show_progressbar=False)
        else:
            model.fit()
    finally:
        model._channel_switches = saved
        model.enable_edges(was_active)
    session.add_log(f"Untergrund gefittet ({where}, Fenster {a:g}-{b:g} eV).")
    return model


def fit_model(
    session: EELSSession,
    whole_map: bool = True,
    method: str = "smart",
    progress_cb: Optional[Any] = None,
    pre_edges_bg: bool = False,
) -> Any:
    """Fittet das Modell.

    ``pre_edges_bg``: Kanten mit Onset vor dem Beginn des Fit-Bereichs
    bleiben aus (ihr Auslaeufer gehoert zum Untergrund), s.
    :func:`apply_pre_edges_auto`.

    Parameters
    ----------
    whole_map:
        True  -> Fit ueber das ganze Spektrumbild (noetig fuer korrekte
                 Karten). Wird pixelweise durchlaufen, damit der Fortschritt
                 gemeldet werden kann (entspricht ``multifit`` - in einem
                 Aequivalenztest deckungsgleich).
        False -> nur am aktuellen Pixel (schnelle Vorschau).
    method:
        'smart' -> ``smart_fit`` (Kaskaden-Fit, robuster).
        'fast'  -> einfacher ``fit`` (ca. 2x schneller, weniger robust).
    progress_cb:
        Optionaler Callback ``progress_cb(done, total)`` fuer die GUI.
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden - bitte zuerst Modell erstellen.")

    model = session.model
    _undo_explicit_pre_edges(model)    # Umbau eines frueheren Fits
    _ensure_background_active(session, model)
    fit_once = (lambda: model.smart_fit()) if method == "smart" else (lambda: model.fit())
    from . import mlls
    if pre_edges_bg and not mlls.reference_components(model):
        note = apply_pre_edges_auto(model)
        if note:
            session.add_log(note)
    if mlls.reference_components(model):
        # MLLS: eigene Startwerte (ganze Karte bzw. Pixel) + einfacher Fit;
        # smart_fit wuerde den Untergrund quer durch die Referenzkanten fitten.
        mlls.init_parameters(model, only_current=not whole_map)
        fit_once = (lambda: mlls.fit_once(model))

    # Onsets sind (falls Grid-Kalibrierung aktiv war) bereits kalibriert und
    # fixiert - hier wird nur noch pixelweise gefittet.
    if not whole_map:
        fit_once()
        session.add_log(f"Fit ({method}) am aktuellen Pixel abgeschlossen.")
        return model

    am = model.axes_manager
    total = int(am.navigation_size)
    for i, _ in enumerate(am):
        fit_once()
        if progress_cb is not None:
            progress_cb(i + 1, total)
    session.add_log(
        f"Karten-Fit ({method}) ueber {total} Pixel abgeschlossen.")
    session.record("fit_map", f"Pixel-wise model fit over {total} spectra",
                   per_model=True,
                   method=("smart_fit (HyperSpy)" if method == "smart"
                           else "fit (least squares)"),
                   n_pixels=total,
                   **_map_fit_settings(session, method, explicit=None))
    return model


def roi_mean_spectrum(signal, x0, y0, x1, y1):
    """Mittelt ein Spektrumbild ueber ein Navigations-Rechteck -> ein Spektrum.

    ``x0,y0,x1,y1`` in Navigations-Pixeln (x=Spalte, y=Zeile); Reihenfolge egal.
    Hohes S/N gegenueber Einzelpixel, viel schneller als die ganze Karte.
    """
    am = signal.axes_manager
    if am.navigation_dimension >= 2:
        nx, ny = int(am.navigation_shape[0]), int(am.navigation_shape[1])
        a, b = sorted((int(round(x0)), int(round(x1))))
        c, d = sorted((int(round(y0)), int(round(y1))))
        a, b = max(0, a), min(nx, b + 1)
        c, d = max(0, c), min(ny, d + 1)
        sub = signal.inav[a:b, c:d]
    elif am.navigation_dimension == 1:
        n = int(am.navigation_shape[0])
        a, b = sorted((int(round(x0)), int(round(x1))))
        sub = signal.inav[max(0, a):min(n, b + 1)]
    else:
        return signal.deepcopy()
    nav = sub.axes_manager.navigation_axes
    out = sub.mean(nav) if len(nav) else sub.deepcopy()
    out.metadata.General.title = "ROI-Mittel"
    return out


def masked_mean_spectrum(signal, mask=None):
    """Mittelt ein Spektrumbild ueber die Pixel einer Bool-Maske (True = mit).

    ``mask`` hat die Form der Navigation in Datenreihenfolge ((Zeilen, Spalten)
    bei 2D). ``None`` -> ueber alle Pixel. Fuer beliebig geformte Auswahlen
    (z. B. t/λ-Fenster der MLLS-Referenz), die kein Rechteck sind.
    """
    am = signal.axes_manager
    if am.navigation_dimension == 0:
        return signal.deepcopy()
    if mask is None:
        out = signal.mean(am.navigation_axes)
        out.metadata.General.title = "Mittel"
        return out
    data = np.asarray(signal.data)
    m = np.asarray(mask, dtype=bool)
    if m.shape != data.shape[:-1]:
        raise ValueError(f"Maske {m.shape} passt nicht zur Navigation "
                         f"{data.shape[:-1]}.")
    if not m.any():
        raise ValueError("Maske waehlt keine Pixel aus.")
    mean = data[m].astype(float).mean(axis=0)
    out = signal.inav[(0,) * am.navigation_dimension].deepcopy()
    out.data = mean
    out.metadata.General.title = f"Masken-Mittel ({int(m.sum())} Pixel)"
    return out


def _percent(values: Dict[str, float],
             k_factors=None) -> Dict[str, float]:
    """at% = 100 * k_el*v_el / Summe (Skalare)."""
    k = k_factors or {}
    w = {el: float(k.get(el, 1.0)) * v for el, v in values.items()}
    total = sum(w.values())
    if not total:
        return {el: float("nan") for el in values}
    return {el: 100.0 * wv / total for el, wv in w.items()}


def _at_percent_std(values, stds, k_factors=None):
    """σ(at%) je Element via Fehlerfortpflanzung; scalar ODER array (Karten).

    ``at%_i = 100 w_i / S`` mit ``w_i = k_i v_i``, ``S = Σ w_j``. Es gehen die
    Intensitaets-Standardabweichungen ``stds`` ein (unkorreliert angenommen).
    """
    k = k_factors or {}
    els = list(values)
    w = {el: float(k.get(el, 1.0)) * np.asarray(values[el], dtype=float)
         for el in els}
    S = None
    for el in els:
        S = w[el] if S is None else S + w[el]
    out = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        S2 = S * S
        for i in els:
            ki = float(k.get(i, 1.0))
            var = None
            for j in els:
                kj = float(k.get(j, 1.0))
                d = (100.0 * ki * (S - w[i]) / S2 if j == i
                     else -100.0 * w[i] * kj / S2)
                term = (d * np.asarray(stds[j], dtype=float)) ** 2
                var = term if var is None else var + term
            res = np.sqrt(var)
            out[i] = float(res) if np.ndim(res) == 0 else res
    return out


def model_composition(model, exclude=None, k_factors=None):
    """(at%, σ_at%) aus einem gefitteten Einzelspektrum-Modell (Master-Kante).

    Nutzt die Fit-Standardabweichung ``intensity.std`` je Master-Kante.
    """
    vals: Dict[str, float] = {}
    stds: Dict[str, float] = {}
    for edge in _edge_components(model):
        if getattr(edge.intensity, "twin", None) is not None:
            continue
        vals[edge.element] = vals.get(edge.element, 0.0) + float(edge.intensity.value)
        st = edge.intensity.std
        stds[edge.element] = float(st) if st is not None else 0.0
    from . import mlls
    for el, (v, s) in mlls.reference_values(model).items():   # MLLS: a * I_ref
        vals[el] = vals.get(el, 0.0) + v
        stds[el] = float(np.hypot(stds.get(el, 0.0), s))
    exclude = set(exclude or [])
    vals = {el: v for el, v in vals.items() if el not in exclude}
    stds = {el: stds.get(el, 0.0) for el in vals}
    return _percent(vals, k_factors), _at_percent_std(vals, stds, k_factors)


def model_atomic_percent(model, exclude=None, k_factors=None) -> Dict[str, float]:
    """at% aus einem gefitteten Einzelspektrum-Modell (nur Werte)."""
    return model_composition(model, exclude=exclude, k_factors=k_factors)[0]


@contextlib.contextmanager
def _preserve_model_state(model):
    """Aktiv-Zustand aller Komponenten + aktuelles Pixel sichern/wiederherstellen.

    HyperSpys ``as_signal(component_list=...)`` deaktiviert die nicht gelisteten
    Komponenten ueber ``stash_active_state`` - OHNE try/finally. Bricht die
    Iteration ab (z. B. weil ein geschlossenes ``model.plot``-Fenster neu
    gezeichnet werden soll), bleiben sie deaktiviert: danach fehlt der PowerLaw
    ("Kein aktiver Untergrund"), bis das Modell neu erstellt wird. Hier wird der
    Zustand auch im Fehlerfall zurueckgesetzt.
    """
    states = []
    for c in model:
        if c.active_is_multidimensional:
            states.append((c, True, np.array(c._active_array, copy=True)))
        else:
            states.append((c, False, bool(c.active)))
    try:
        indices = tuple(model.axes_manager.indices)
    except Exception:  # noqa: BLE001
        indices = None
    try:
        yield
    except BaseException:
        for c, multi, st in states:
            try:
                if multi:
                    if not c.active_is_multidimensional:
                        c.active_is_multidimensional = True
                    c._active_array[:] = st
                else:
                    if c.active_is_multidimensional:
                        c.active_is_multidimensional = False
                    c.active = st
            except Exception:  # noqa: BLE001
                pass
        if indices is not None:
            try:
                model.axes_manager.indices = indices
                model.fetch_stored_values()
            except Exception:  # noqa: BLE001
                pass
        raise


def _model_as_signal(model, component_list=None):
    """``model.as_signal`` mit Workaround fuer einen HyperSpy-2.4-Fehler.

    ``as_signal`` wertet Komponenten MIT ``function_nd`` (PowerLaw-Untergrund)
    vektorisiert aus und danach die ohne (exspy-Kanten) im langsamen Pfad - der
    aber die Kanaele per Zuweisung UEBERSCHREIBT statt zu addieren. Ergebnis:
    das „volle“ Modell enthaelt nur die Kanten, der Untergrund fehlt. Darum
    beide Gruppen getrennt auswerten und addieren (NaN ausserhalb Fit-Bereich).
    """
    if component_list is None:
        comps = list(model.active_components)
    else:
        comps = [model._get_component(c) for c in component_list]
        comps = [c for c in comps if c.active]
    # Gefaltete Komponenten mit function_nd (MLLS-Referenz, entfaltet) in den
    # langsamen Pfad - nur der faltet mit dem Low-Loss.
    conv = bool(getattr(model, "convolved", False))

    def _fast(c):
        return hasattr(c, "function_nd") and not (conv and getattr(c, "convolved", False)
                                                  and not getattr(c, "isbackground", False))
    groups = ([c for c in comps if _fast(c)],
              [c for c in comps if not _fast(c)])
    out = None
    with _preserve_model_state(model):
        for group in groups:
            if not group:
                continue
            sig = model.as_signal(component_list=group, show_progressbar=False)
            if out is None:
                out = sig
            else:
                out.data = np.asarray(out.data, dtype=float) + sig.data
    if out is None:                      # keine aktiven Komponenten
        out = model.signal.deepcopy()
        out.data = np.zeros(out.data.shape, dtype=float)
    return out


def background_components(model) -> list:
    """Untergrund-Komponenten eines (exspy-)Modells.

    Das sind die von exspy als Untergrund gefuehrten Komponenten
    (``_background_components``: PowerLaw o. a. mit ``isbackground``) PLUS
    Kanten, die exspy als Untergrund markiert hat (Onset links vom Fitbereich -
    deren Auslaeufer wirken im Fenster wie Untergrund, z. B. Mo-M4,5/S-L im
    N-Fenster 360-525 eV). Die MLLS-Referenz gehoert NICHT dazu.
    """
    comps = list(getattr(model, "_background_components", None) or [])
    if not comps:
        comps = [c for c in model
                 if type(c).__name__ == "PowerLaw"
                 or getattr(c, "isbackground", False) is True]
    seen = {id(c) for c in comps}
    for c in model:
        if id(c) not in seen and getattr(c, "isbackground", False) is True:
            comps.append(c)
            seen.add(id(c))
    from . import mlls
    return [c for c in comps if not mlls.is_reference_component(c)]


def model_background_values(model) -> Optional[np.ndarray]:
    """Untergrund des Modells am AKTUELLEN Pixel (gefittete Parameter).

    Wertet nur die aktiven Untergrund-Komponenten (:func:`background_components`)
    aus - ueber HyperSpys ``_get_current_data`` (Binning/Faltung wie das Modell;
    der Untergrund selbst wird von exspy nicht gefaltet). Ueber der Spanne des
    Fitbereichs (erster bis letzter aktiver Kanal, auch zwischen mehreren
    Fenstern) gesetzt, ausserhalb NaN - die Power-Law-Extrapolation nach unten
    explodiert sonst und ist dort nicht gefittet. ``None``, wenn das Modell
    keinen aktiven Untergrund hat.
    """
    comps = [c for c in background_components(model) if c.active]
    if not comps:
        return None
    vals = np.asarray(model._get_current_data(
        onlyactive=True, component_list=comps, ignore_channel_switches=True),
        dtype=float)
    sw = np.flatnonzero(np.asarray(model._channel_switches, dtype=bool))
    out = np.full_like(vals, np.nan)
    if sw.size:
        out[sw[0]:sw[-1] + 1] = vals[sw[0]:sw[-1] + 1]
    return out


def _edge_onset_of(model, element: str) -> float:
    """Onset der Master-Kante (kleinster Onset) eines Elements im Modell."""
    onsets = [float(c.onset_energy.value) for c in _edge_components(model)
              if c.element == element]
    if not onsets:
        from . import mlls  # Element wird von der MLLS-Referenz vertreten?
        for c in mlls.reference_components(model):
            o = (mlls.component_info(c).get("onsets_eV") or {}).get(element)
            if o is not None:
                return float(o) + float(c.shift.value)
        raise ValueError(f"Keine Kante von {element!r} im Modell.")
    return min(onsets)


ELNES_METHODS = ("model", "preedge")


def roi_net_edge(session: EELSSession, x0, y0, x1, y1, elements: List[str],
                 isolate: str, net_method: str = "model",
                 preedge_window: Optional[List[float]] = None,
                 with_background: bool = False,
                 preedge_offsets: Optional[List[float]] = None, **fit_kwargs):
    """Isolierte, experimentelle Netto-Kante eines Elements (fuer ELNES/Bindung).

    Fittet das gemittelte ROI-Spektrum EINMAL mit ALLEN Elementen. Dann:

    - ``net_method="model"``: Netto = Daten - (Modell OHNE die Kanten von
      ``isolate``) = Daten - Untergrund - Nachbarkanten. Untergrund und Nachbarn
      stammen aus dem vollen Fit (die Kante von ``isolate`` ist dort per GOS
      beruecksichtigt) - so muss der Untergrund die Kante nicht „mitschlucken“.
      Noetig bei ueberlappenden Kanten (N-K auf Mo-M2,3).
    - ``net_method="preedge"``: klassischer Power-Law-Fit im Vorkanten-Fenster
      ``preedge_window`` (Standard: Onset-30 … Onset-3 eV), extrapoliert und
      abgezogen. Fuer frei stehende Kanten (S-L2,3 in MoS2) die sauberste
      ELNES; NUR bis zur naechsten Kante gueltig (danach stecken deren Beitraege
      mit drin).

    Frueher: Fit OHNE ``isolate`` -> Residuum. Das verzerrt den Untergrund (er
    muss die fehlende Kante auffangen: Vorkante negativ, Nachkante wellig).

    Rueckgabe: ``(net_spectrum, composition_at%, composition_sigma)``; mit
    ``with_background=True`` zusaetzlich ein Dict (4. Element) mit den Kurven
    hinter dem Abzug, je Signal oder ``None``:

    - ``"data"``: das gefittete (ROI-gemittelte) Spektrum,
    - ``"subtracted"``: was abgezogen wurde (``model``: Modell ohne die Kanten
      von ``isolate`` = Untergrund + Nachbarkanten; ``preedge``: Power-Law),
    - ``"background"``: nur der gefittete Untergrund des Modells (PowerLaw,
      nur bei ``model`` - bei ``preedge`` ist ``subtracted`` schon der
      Untergrund).
    """
    if net_method not in ELNES_METHODS:
        raise ValueError(f"Unbekannte Netto-Methode {net_method!r}.")
    if isolate not in elements:
        raise ValueError(f"{isolate!r} ist nicht unter den Elementen {elements}.")
    exclude = fit_kwargs.pop("exclude", None)
    k_factors = fit_kwargs.pop("k_factors", None)
    model, hl = _fit_roi_model(session, x0, y0, x1, y1, elements, **fit_kwargs)
    comp, comp_std = model_composition(model, exclude=exclude, k_factors=k_factors)

    net = hl.deepcopy()
    y = np.asarray(hl.data, dtype=float)
    subtracted = None
    if net_method == "preedge":
        onset = _edge_onset_of(model, isolate)
        if preedge_window:
            lo, hi = preedge_window
        elif preedge_offsets:
            # Fenster relativ zum Onset (z. B. (-30, -3)) - unabhaengig vom Element
            lo, hi = onset + float(preedge_offsets[0]), onset + float(preedge_offsets[1])
        else:
            lo, hi = onset - 30.0, onset - 3.0
        lo, hi = sorted((float(lo), float(hi)))
        axis = np.asarray(hl.axes_manager.signal_axes[0].axis, dtype=float)
        if int(((axis >= lo) & (axis <= hi) & (y > 0)).sum()) < 5:
            raise ValueError(
                f"Vorkanten-Fenster {lo:.0f}-{hi:.0f} eV liegt nicht (genug) im "
                "Spektrum - kein Power-Law-Fit moeglich.")
        subtracted = _powerlaw_background(axis, y, lo, hi)
        # Unterhalb des Fensters explodiert die Extrapolation -> NaN (wie das
        # Modell ausserhalb seines Fit-Bereichs), sonst kippt die y-Skalierung.
        subtracted[axis < lo] = np.nan
        net.data = y - subtracted
        net.metadata.General.title = (
            f"Netto {isolate} (Daten - Vorkanten-PowerLaw {lo:.0f}-{hi:.0f} eV)")
        session.add_log(f"Netto-Kante {isolate}: Vorkanten-Power-Law "
                        f"{lo:.1f}-{hi:.1f} eV (Onset {onset:.1f} eV).")
    else:
        from . import mlls
        # Vertritt die MLLS-Referenz das isolierte Element, muss sie mit raus
        # (Netto = Daten - Untergrund - uebrige GOS-Kanten).
        keep = [c for c in model if getattr(c, "element", None) != isolate
                and not (mlls.is_reference_component(c)
                         and isolate in mlls.reference_elements(mlls.component_info(c)))]
        subtracted = np.asarray(_model_as_signal(model, keep).data, dtype=float)
        net.data = y - subtracted
        removed = [isolate]
        for c in model:
            if (mlls.is_reference_component(c) and c not in keep):
                removed = mlls.reference_elements(mlls.component_info(c)) or removed
        net.metadata.General.title = (
            f"Netto {'+'.join(removed)} (Daten - Modell ohne {'+'.join(removed)})")
        session.add_log(f"Netto-Kante {isolate}: voller Fit, Modell ohne "
                        f"{isolate}-Kanten abgezogen.")
    rec = dict(region=_region_label(x0, y0, x1, y1), elements=list(elements),
               isolated=isolate, gos=fit_kwargs.get("gos", "dft"),
               fit_ranges_eV=fit_kwargs.get("fit_ranges") or "full range",
               low_loss_convolution=bool(fit_kwargs.get("use_low_loss", True)),
               fine_structure=bool(fit_kwargs.get("fine_structure", False)),
               **_mlls_record(fit_kwargs.get("reference")))
    if net_method == "preedge":
        rec.update(method="pre-edge power-law fit, extrapolated and subtracted",
                   preedge_window_eV=[lo, hi])
    else:
        rec.update(method="full model fit (all elements); data minus model "
                          f"without the {isolate} edges")
    session.record("elnes", f"Net {isolate} edge (ELNES)", **rec)
    if not with_background:
        return net, comp, comp_std
    extras: Dict[str, Any] = {"data": hl.deepcopy(), "subtracted": None,
                              "background": None,
                              "preedge_window": ([float(lo), float(hi)]
                                                 if net_method == "preedge"
                                                 else None)}
    extras["data"].metadata.General.title = "Daten (gefittetes Spektrum)"
    if subtracted is not None:
        sub = hl.deepcopy()
        sub.data = np.asarray(subtracted, dtype=float)
        sub.metadata.General.title = (
            "Untergrund (Vorkanten-Power-Law)" if net_method == "preedge"
            else f"Untergrund + Nachbarkanten (Modell ohne {isolate})")
        extras["subtracted"] = sub
    if net_method != "preedge":
        vals = model_background_values(model)
        if vals is not None and vals.shape == y.shape:
            bg = hl.deepcopy()
            bg.data = vals
            bg.metadata.General.title = "Untergrund (PowerLaw)"
            extras["background"] = bg
    return net, comp, comp_std, extras


def _region_label(x0, y0, x1, y1) -> str:
    """'x 3-10, y 0-4' (Pixel-Indizes, inklusive) fuer das Protokoll."""
    a, b = sorted((int(round(x0)), int(round(x1))))
    c, d = sorted((int(round(y0)), int(round(y1))))
    return f"x {a}-{b}, y {c}-{d}"


def _roi_slice(signal, x0, y0, x1, y1):
    """Beschneidet ein SI auf ein Navigations-Rechteck; gibt (crop, (a,c,b,d))."""
    am = signal.axes_manager
    nx, ny = int(am.navigation_shape[0]), int(am.navigation_shape[1])
    a, b = sorted((int(round(x0)), int(round(x1))))
    c, d = sorted((int(round(y0)), int(round(y1))))
    a, b = max(0, a), min(nx, max(a + 1, b + 1))
    c, d = max(0, c), min(ny, max(c + 1, d + 1))
    return signal.inav[a:b, c:d], (a, c, b, d)


def fit_roi_maps(session: EELSSession, x0, y0, x1, y1, elements: List[str],
                 gos: str = "dft", fit_ranges: Optional[List[List[float]]] = None,
                 fine_structure: bool = False, use_low_loss: bool = True,
                 method: str = "smart",
                 beam_energy: Optional[float] = None,
                 convergence_angle: Optional[float] = None,
                 collection_angle: Optional[float] = None,
                 free_edge_onsets: Optional[float] = None,
                 progress_cb: Optional[Any] = None,
                 reference: Any = None, explicit: Any = None,
                 source: Optional[str] = "raw", pre_edges_bg: bool = False):
    """Fittet NUR ein ROI-Rechteck pixelweise (eigenes Modell auf dem Ausschnitt).

    ``source="pca"``: auf dem PCA-entrauschten Signal (wie ein PCA-Modell auf
    der ganzen Karte), sonst Rohdaten.

    ``explicit=(bg_range, edge_ranges)``: Zwei-Schritt-Fit je Pixel wie
    :func:`fit_explicit` (expliziter Bereichsmodus des Modells).

    So lassen sich teure Fits (z. B. mit Feinstruktur) auf einen kleinen Bereich
    (etwa um eine Pore) beschraenken, statt die ganze Karte zu rechnen.

    ``free_edge_onsets``: Wenn > 0, duerfen sich die Kantenenergien beim Fit
    innerhalb von ±delta eV um den Datenbankwert verschieben.

    Rueckgabe: ``(roi_session, location)`` - eine EELSSession mit dem Ausschnitt
    + gefittetem Modell (fuer ``compute_maps`` etc.) und ``location=(a,c,b,d)``
    = die (geklemmten) Navigations-Indizes im vollen SI (fuer das Survey-Overlay).
    """
    import exspy  # noqa: F401

    if not session.has_hl:
        raise ValueError("Kein High-/Core-Loss-Signal geladen.")
    from . import mlls
    if reference is not None:
        mlls.prepare_session(session, reference)   # Kreuzfaltung (einmalig)
    hl, loc = _roi_slice(fit_signal(session, source), x0, y0, x1, y1)
    hl = hl.deepcopy()
    ll = None
    if use_low_loss and session.has_ll:
        ll, _ = _roi_slice(session.signal_ll, x0, y0, x1, y1)
        ll = ll.deepcopy()
    mlls.check_low_loss(reference, ll)

    try:
        hl.elements = set()
        hl.subshells = set()
        hl.metadata.set_item("Sample.elements", [])
    except Exception:  # noqa: BLE001
        pass
    mp = {}
    if beam_energy is not None:
        mp["beam_energy"] = beam_energy
    if convergence_angle is not None:
        mp["convergence_angle"] = convergence_angle
    if collection_angle is not None:
        mp["collection_angle"] = collection_angle
    if mp:
        hl.set_microscope_parameters(**mp)

    ref_els = mlls.reference_elements(reference) if reference is not None else []
    gos_elements = [e for e in elements if e not in ref_els]
    hl.add_elements(tuple(gos_elements))
    model = hl.create_model(low_loss=ll, GOS=gos)
    if fit_ranges:
        axis = hl.axes_manager.signal_axes[0].axis
        lo, hi = float(axis.min()), float(axis.max())
        clean = [(max(float(a), lo), min(float(b), hi)) for a, b in fit_ranges
                 if min(float(b), hi) > max(float(a), lo)]
        if clean:
            model.set_signal_range(clean[0][0], clean[0][1])
            for a, b in clean[1:]:
                model.add_signal_range(a, b)
    if fine_structure:
        model.enable_fine_structure()

    if reference is not None:
        shifts, ref_shift = _calibrate_onsets_on_mean(
            hl, ll, gos_elements, gos, fit_ranges, fine_structure,
            free_edge_onsets, reference=reference)
        _apply_onset_shifts(model, shifts)
        comp = mlls.attach(model, reference, shift_free=False)
        comp.shift.value = float(ref_shift)
        mlls.init_parameters(model, only_current=False)
        method = "mlls"
    elif free_edge_onsets and free_edge_onsets > 0:
        shifts = _calibrate_onsets_on_mean(hl, ll, elements, gos, fit_ranges,
                                           fine_structure, free_edge_onsets)
        _apply_onset_shifts(model, shifts)
        if shifts:
            session.add_log(
                "ROI Onset-Kalibrierung (Grid): "
                + ", ".join(f"{el} {d:+.2f} eV" for el, d in shifts.items()))

    method = normalize_method(method)
    win = _explicit_windows(hl, explicit) if reference is None else None
    saved = model._channel_switches.copy()
    if win is not None:
        fit_once = _explicit_fitter(model, *win, pre_edges_bg=pre_edges_bg)
        method = "explicit"
        note = explicit_fit_note(fit_once)
        if note:
            session.add_log("ROI-Karte: " + note)
    elif method == "mlls":
        fit_once = (lambda: mlls.fit_once(model))
    else:
        if pre_edges_bg:
            note = apply_pre_edges_auto(model)
            if note:
                session.add_log("ROI-Karte: " + note)
        fit_once = (model.smart_fit if method == "smart" else model.fit)
    am = model.axes_manager
    total = int(am.navigation_size)
    try:
        for i, _ in enumerate(am):
            fit_once()
            if progress_cb is not None:
                progress_cb(i + 1, total)
    finally:
        model._channel_switches = saved

    roi = EELSSession(name="ROI")
    roi.signal_hl = hl
    roi.signal_ll = ll
    roi.crossconv = dict(getattr(session, "crossconv", None) or {})
    roi.model = model
    if reference is not None:
        roi._ensure_active_model().mlls_reference = reference
    session.add_log(
        f"ROI-Karte gefittet: {total} Pixel bei [{loc[0]},{loc[1]}]-"
        f"[{loc[2]},{loc[3]}] (Feinstruktur={'an' if fine_structure else 'aus'}, "
        f"Signal={'PCA' if source == 'pca' else 'Roh'}).")
    session.record(
        "roi_map_fit", f"Pixel-wise fit of a sub-region ({total} spectra)",
        region=f"x {loc[0]}-{loc[2] - 1}, y {loc[1]}-{loc[3] - 1}",
        elements=list(elements), gos=gos,
        data_source="PCA-denoised" if source == "pca" else "raw",
        fit_ranges_eV=fit_ranges or "full range",
        fine_structure=bool(fine_structure),
        low_loss_convolution=ll is not None,
        method={"smart": "smart_fit (HyperSpy)", "fast": "fit",
                "explicit": "two-step (background window, then edges)",
                "mlls": "MLLS fit"}.get(method, method),
        onset_grid_delta_eV=free_edge_onsets if free_edge_onsets else None,
        **mlls.record_info(reference))
    return roi, loc


def atomic_percent_uncertainty_maps(session: EELSSession, exclude=None,
                                    k_factors=None) -> Dict[str, Any]:
    """σ(at%)-Karte je Element aus den per-Pixel-Intensitaeten + deren ``std``."""
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    vals, stds, templates = {}, {}, {}
    for edge in _edge_components(session.model):
        if getattr(edge.intensity, "twin", None) is not None:
            continue
        el = edge.element
        sig = edge.intensity.as_signal()
        vals[el] = np.asarray(sig.data, dtype=float)
        stds[el] = np.asarray(edge.intensity.map["std"], dtype=float)
        templates[el] = sig
    from . import mlls
    for el, (imap, std) in mlls.reference_intensity_maps(session.model).items():
        vals[el] = np.asarray(imap.data, dtype=float)
        stds[el] = np.nan_to_num(std)
        templates[el] = imap
    exclude = set(exclude or [])
    vals = {el: v for el, v in vals.items() if el not in exclude}
    stds = {el: stds[el] for el in vals}
    sig_std = _at_percent_std(vals, stds, k_factors)
    out: Dict[str, Any] = {}
    for el, arr in sig_std.items():
        t = templates[el].deepcopy()
        t.data = np.asarray(arr, dtype=float)
        t.metadata.General.title = f"{el} sigma(at%)"
        out[el] = t
    return out


def fit_roi(session: EELSSession, x0, y0, x1, y1, elements: List[str],
            gos: str = "dft", fit_ranges: Optional[List[List[float]]] = None,
            fine_structure: bool = False, use_low_loss: bool = True,
            exclude: Optional[List[str]] = None,
            k_factors: Optional[Dict[str, float]] = None,
            method: str = "smart",
            beam_energy: Optional[float] = None,
            convergence_angle: Optional[float] = None,
            collection_angle: Optional[float] = None,
            free_edge_onsets: Optional[float] = None,
            reference: Any = None,
            with_background: bool = False,
            mask: Any = "roi", explicit: Any = None,
            source: Optional[str] = "raw", pre_edges_bg: bool = False):
    """Fittet das ueber ein ROI gemittelte HL-Spektrum und liefert die at%.

    ``mask``: ``"roi"`` (Standard) = Rechteck x0..y1; sonst Bool-Maske ueber
    das ganze SI (``None`` = alle Pixel), z. B. fuer die ROI „Gesamte Karte“
    mit Pixel-Ausschluss.

    Baut ein EIGENES Modell auf dem gemittelten Spektrum (nicht das Karten-
    Modell). Rueckgabe: ``(composition_at%, composition_sigma, hl_mean,
    model_signal)`` fuer die Anzeige; mit ``with_background=True`` zusaetzlich
    die Untergrundkurve des Fits (Signal oder ``None``) als 5. Element.

    ``free_edge_onsets``: Wenn > 0, duerfen sich die Kantenenergien beim Fit
    innerhalb von ±delta eV um den Datenbankwert verschieben.
    """
    model, hl = _fit_roi_model(
        session, x0, y0, x1, y1, elements, gos=gos, fit_ranges=fit_ranges,
        fine_structure=fine_structure, use_low_loss=use_low_loss, method=method,
        beam_energy=beam_energy, convergence_angle=convergence_angle,
        collection_angle=collection_angle, free_edge_onsets=free_edge_onsets,
        reference=reference, mask=mask, explicit=explicit, source=source,
        pre_edges_bg=pre_edges_bg)
    comp, comp_std = model_composition(model, exclude=exclude, k_factors=k_factors)
    model_sig = _model_as_signal(model)
    model_sig.metadata.General.title = "Modell (ROI)"
    session.add_log(
        f"ROI-Fit ([{int(x0)},{int(y0)}]-[{int(x1)},{int(y1)}]"
        f"{', PCA' if source == 'pca' else ''}): "
        + ", ".join(f"{el}={v:.1f}±{comp_std.get(el, 0):.1f}"
                    for el, v in comp.items()))
    session.record(
        "roi_fit", "Fit of the region-averaged spectrum",
        region=_region_label(x0, y0, x1, y1), elements=list(elements),
        data_source="PCA-denoised" if source == "pca" else "raw",
        gos=gos, fit_ranges_eV=fit_ranges or "full range",
        fine_structure=bool(fine_structure),
        low_loss_convolution=bool(use_low_loss and session.has_ll),
        excluded_from_at_percent=list(exclude) if exclude else None,
        k_factors=dict(k_factors) if k_factors else None,
        at_percent=comp, at_percent_sigma=comp_std,
        **_mlls_record(reference))
    if with_background:
        bg_sig = None
        vals = model_background_values(model)
        if vals is not None and vals.shape == np.shape(model_sig.data):
            bg_sig = model_sig.deepcopy()
            bg_sig.data = vals
            bg_sig.metadata.General.title = "Untergrund (ROI)"
        return comp, comp_std, hl, model_sig, bg_sig
    return comp, comp_std, hl, model_sig


def roi_map_composition(session: EELSSession, model_name: str,
                        x0, y0, x1, y1,
                        exclude: Optional[List[str]] = None,
                        k_factors: Optional[Dict[str, float]] = None,
                        mask: Optional[np.ndarray] = None
                        ) -> Optional[Dict[str, Any]]:
    """Zusammensetzung, die die KARTE eines Modells fuer ein ROI liefert.

    ``mask``: optionale Bool-Maske im vollen Kartengitter (True = mitteln),
    z. B. Rechteck ∧ Ausschluss ∧ t/λ-Fenster; ersetzt dann das Rechteck.

    Gegenprobe zum ROI-Fit (Fit des aufsummierten Roh-Spektrums): Die
    Kanten-Intensitaeten der Karte werden im ROI gemittelt und erst DANN zu at%
    normiert - das entspricht dem Fit des Mittelspektrums (Intensitaet ist
    linear im Spektrum), anders als das Mittel der pixelweisen at%-Werte.

    Weichen beide deutlich ab, verfaelscht der Pixel-Fit die Zahlen (bei einer
    Karte auf PCA-Daten: PCA hat Signal verschoben/geglaettet; bei Rohdaten:
    Pixel-Fits mit zu wenig Signal sind verzerrt).

    Rueckgabe ``{"at": {el: at%}, "source": "raw"|"pca", "n_pixels": int,
    "model": name}`` oder ``None``, wenn das Modell nicht als Karte gefittet ist.
    """
    maps = element_intensity_maps_for(session, model_name)
    if not maps or session.signal_hl is None:
        return None
    _crop, (a, c, b, d) = _roi_slice(session.signal_hl, x0, y0, x1, y1)
    exclude = set(exclude or [])
    k = k_factors or {}
    means: Dict[str, float] = {}
    n_pix = 0
    for el, im in maps.items():
        if el in exclude:
            continue
        data = np.asarray(im.data, dtype=float)
        if data.ndim != 2:
            return None
        if mask is not None and np.shape(mask) == data.shape:
            roi = data[np.asarray(mask, dtype=bool)]
        else:
            roi = data[c:d, a:b]
        if roi.size == 0:
            return None
        n_pix = int(np.isfinite(roi).sum())
        means[el] = float(np.nanmean(roi)) * float(k.get(el, 1.0))
    total = sum(means.values())
    if not means or not np.isfinite(total) or total <= 0:
        return None
    mi = session.get_model_instance(model_name)
    return {
        "at": {el: 100.0 * v / total for el, v in means.items()},
        "source": getattr(mi, "source_signal", "raw"),
        "n_pixels": n_pix,
        "model": model_name,
    }


def pixel_map_composition(map_session: Any, loc,
                          exclude: Optional[List[str]] = None,
                          k_factors: Optional[Dict[str, float]] = None,
                          mask: Optional[np.ndarray] = None,
                          source: str = "raw") -> Optional[Dict[str, Any]]:
    """Wie :func:`roi_map_composition`, aber aus der PIXELKARTE einer ROI
    (``fit_roi_maps``-Session auf dem Ausschnitt ``loc=(a,c,b,d)``).

    ``mask`` im vollen Gitter wird auf den Ausschnitt zugeschnitten.
    Intensitaeten im Ausschnitt mitteln, dann zu at% normieren."""
    model = getattr(map_session, "model", None)
    if model is None:
        return None
    try:
        maps = _intensity_maps_from_model(model)
    except Exception:  # noqa: BLE001
        return None
    if not maps:
        return None
    a, c, b, d = (int(v) for v in loc)
    sub = None
    if mask is not None:
        m = np.asarray(mask, dtype=bool)
        if m.ndim == 2 and m.shape[0] >= d and m.shape[1] >= b:
            sub = m[c:d, a:b]
    exclude = set(exclude or [])
    k = k_factors or {}
    means: Dict[str, float] = {}
    n_pix = 0
    for el, im in maps.items():
        if el in exclude:
            continue
        data = np.asarray(im.data, dtype=float)
        if data.ndim == 1:
            data = data[np.newaxis, :]
        if sub is not None and sub.shape == data.shape:
            vals = data[sub]
        else:
            vals = data.ravel()
        if vals.size == 0:
            return None
        n_pix = int(np.isfinite(vals).sum())
        means[el] = float(np.nanmean(vals)) * float(k.get(el, 1.0))
    total = sum(means.values())
    if not means or not np.isfinite(total) or total <= 0:
        return None
    return {"at": {el: 100.0 * v / total for el, v in means.items()},
            "source": "pca" if source == "pca" else "raw",
            "kind": "pixel", "n_pixels": n_pix}


def compare_roi_fit_with_map(roi_at: Dict[str, float],
                             roi_sigma: Dict[str, float],
                             map_comp: Optional[Dict[str, Any]],
                             tol_at: float = 2.0) -> Optional[Dict[str, Any]]:
    """Vergleicht ROI-Fit (roh) und Karten-Mittel je Element.

    Ein Element gilt als abweichend, wenn |Karte - ROI-Fit| groesser ist als
    ``max(tol_at, 2 sigma_ROI)`` at%. Rueckgabe ``{"delta": {el: Karte-Fit},
    "flagged": [el, ...], "map": map_comp}``.
    """
    if not map_comp:
        return None
    delta, flagged = {}, []
    for el, v in roi_at.items():
        if el not in map_comp["at"]:
            continue
        dv = float(map_comp["at"][el]) - float(v)
        delta[el] = dv
        if abs(dv) > max(tol_at, 2.0 * float(roi_sigma.get(el, 0.0) or 0.0)):
            flagged.append(el)
    return {"delta": delta, "flagged": flagged, "map": map_comp}


def _mlls_record(reference: Any) -> Dict[str, Any]:
    from . import mlls
    return mlls.record_info(reference)


def _fit_roi_model(session: EELSSession, x0, y0, x1, y1, elements: List[str],
                   gos: str = "dft",
                   fit_ranges: Optional[List[List[float]]] = None,
                   fine_structure: bool = False, use_low_loss: bool = True,
                   method: str = "smart",
                   beam_energy: Optional[float] = None,
                   convergence_angle: Optional[float] = None,
                   collection_angle: Optional[float] = None,
                   free_edge_onsets: Optional[float] = None,
                   reference: Any = None, mask: Any = "roi",
                   explicit: Any = None, source: Optional[str] = "raw",
                   pre_edges_bg: bool = False):
    """Baut + fittet ein Modell auf dem ROI-Mittelspektrum -> ``(model, hl_mean)``.

    ``source="pca"``: Mittel des PCA-entrauschten Signals (wie der Karten-Fit
    eines PCA-Modells), sonst Rohdaten.

    ``explicit=(bg_range, edge_ranges)``: Zwei-Schritt-Fit wie der Karten-Fit
    im expliziten Bereichsmodus (sonst ein Fit ueber ``fit_ranges``).

    ``reference``: MLLS-Referenzspektrum (ersetzt die GOS-Kanten seiner
    Elemente, s. :mod:`.mlls`).
    ``mask``: Standard ``"roi"`` = Rechteck x0..y1; sonst Bool-Maske (bzw.
    ``None`` = alle Pixel) fuer :func:`masked_mean_spectrum`."""
    import exspy  # noqa: F401

    if not session.has_hl:
        raise ValueError("Kein High-/Core-Loss-Signal geladen.")
    from . import mlls
    if reference is not None:
        mlls.prepare_session(session, reference)   # Kreuzfaltung (einmalig)
    src_hl = fit_signal(session, source)
    if isinstance(mask, str) and mask == "roi":
        hl = roi_mean_spectrum(src_hl, x0, y0, x1, y1)
        ll = (roi_mean_spectrum(session.signal_ll, x0, y0, x1, y1)
              if use_low_loss and session.has_ll else None)
    else:
        hl = masked_mean_spectrum(src_hl, mask)
        ll = (masked_mean_spectrum(session.signal_ll, mask)
              if use_low_loss and session.has_ll else None)
    mlls.check_low_loss(reference, ll)

    # Mikroskop-Parameter aus den Eingabefeldern uebernehmen (falls angegeben),
    # sonst bleiben die Metadaten-Werte des Signals.
    mp = {}
    if beam_energy is not None:
        mp["beam_energy"] = beam_energy
    if convergence_angle is not None:
        mp["convergence_angle"] = convergence_angle
    if collection_angle is not None:
        mp["collection_angle"] = collection_angle
    if mp:
        hl.set_microscope_parameters(**mp)

    # Das gemittelte Spektrum erbt evtl. schon Elemente vom Karten-Modell
    # (sowohl als set-Attribut `elements` als auch in den Metadaten) -
    # zuruecksetzen, damit GENAU die angeforderten Elemente gefittet werden.
    try:
        hl.elements = set()
        hl.subshells = set()   # generate_subshells behaelt sonst geerbte Kanten
        hl.metadata.set_item("Sample.elements", [])
    except Exception:  # noqa: BLE001
        pass
    ref_els = mlls.reference_elements(reference) if reference is not None else []
    hl.add_elements(tuple(e for e in elements if e not in ref_els))
    model = hl.create_model(low_loss=ll, GOS=gos)

    if fit_ranges:
        axis = hl.axes_manager.signal_axes[0].axis
        lo, hi = float(axis.min()), float(axis.max())
        clean = [(max(float(a), lo), min(float(b), hi)) for a, b in fit_ranges
                 if min(float(b), hi) > max(float(a), lo)]
        if clean:
            model.set_signal_range(clean[0][0], clean[0][1])
            for a, b in clean[1:]:
                model.add_signal_range(a, b)
    if fine_structure:
        model.enable_fine_structure()

    if reference is not None:
        mlls.attach(model, reference, shift_free=True)
        shifts, ref_shift = mlls.fit_single(model, free_edge_onsets)
        session.add_log(
            f"ROI-Fit mit MLLS-Referenz: Versatz {ref_shift:+.2f} eV"
            + (", Onsets " + ", ".join(f"{el} {d:+.2f} eV"
                                       for el, d in shifts.items()) if shifts else ""))
        return model, hl

    # Das Modell liegt direkt auf dem gemittelten Spektrum -> Onset-Grid-
    # Kalibrierung in place (fixiert die Onsets), danach normaler Fit.
    if free_edge_onsets and free_edge_onsets > 0:
        shifts = _grid_calibrate_onsets(model, free_edge_onsets)
        if shifts:
            session.add_log(
                "ROI-Fit Onset-Kalibrierung (Grid): "
                + ", ".join(f"{el} {d:+.2f} eV" for el, d in shifts.items()))

    win = _explicit_windows(hl, explicit)
    if win is not None:
        saved = model._channel_switches.copy()
        try:
            fit_one = _explicit_fitter(model, *win, pre_edges_bg=pre_edges_bg)
            fit_one()
            note = explicit_fit_note(fit_one)
            if note:
                session.add_log("ROI-Fit: " + note)
        finally:
            model._channel_switches = saved   # Anzeige: alle Fit-Bereiche
        return model, hl
    if pre_edges_bg:
        note = apply_pre_edges_auto(model)
        if note:
            session.add_log("ROI-Fit: " + note)
    (model.smart_fit if normalize_method(method) == "smart" else model.fit)()
    return model, hl


def _sum_over_navigation(signal):
    """Summiert ein Signal ueber seine eigenen Navigationsachsen."""
    nav = signal.axes_manager.navigation_axes
    return signal.sum(nav) if len(nav) else signal.deepcopy()


def _display_data_signal(session: EELSSession):
    """Datensignal fuer Summen-Vorschauen: das Signal des AKTIVEN Modells
    (roh ODER PCA, je nach Fit-Quelle), sonst das rohe High-Loss.

    So passt die 'Daten (Summe)'-Kurve zum gefitteten Modell - ein auf PCA
    gefittetes Modell wird gegen die PCA-Daten gezeigt, nicht gegen die rohen.
    """
    m = getattr(session, "model", None)
    sig = getattr(m, "signal", None) if m is not None else None
    return sig if sig is not None else session.signal_hl


def summed_data(session: EELSSession):
    """Summiertes High-Loss-Spektrum (schnell, fuer die Anzeige)."""
    s = _sum_over_navigation(_display_data_signal(session))
    s.metadata.General.title = "Daten (Summe)"
    return s


def _powerlaw_background(axis: np.ndarray, y: np.ndarray,
                        lo: float, hi: float) -> np.ndarray:
    """EIN Power-Law-Untergrund ``A·E^r``, im Fenster [lo,hi] log-log gefittet.

    Robuster, geschlossener Fit (kein exspy-Optimierer) fuer die Anzeige.
    Gibt die Untergrundkurve ueber die ganze Achse zurueck; ohne brauchbares
    Fenster (zu wenige positive Punkte) Nullen (= kein Untergrundabzug).
    """
    m = ((axis >= lo) & (axis <= hi) & (axis > 0)
         & np.isfinite(y) & (y > 0))
    if int(m.sum()) < 5:
        return np.zeros_like(axis, dtype=float)
    r, ln_a = np.polyfit(np.log(axis[m]), np.log(y[m]), 1)  # ln y = r·ln E + ln A
    bg = np.zeros_like(axis, dtype=float)
    pos = axis > 0
    bg[pos] = np.exp(ln_a) * np.power(axis[pos], r)
    return bg


def background_check(session: EELSSession, col: int, row: int,
                     bg_range: Optional[List[float]] = None,
                     fit_start: Optional[float] = None,
                     elements: Optional[List[str]] = None) -> Dict[str, Any]:
    """Untergrund-Pruefung an EINEM Pixel - aendert das Modell NICHT.

    Fittet ``A·E^-r`` (log-log) im Fenster: ``bg_range`` (expliziter Modus)
    oder ``fit_start`` (Anfang des Fitbereichs, sonst Achsenanfang) bis 2 eV
    vor der ersten Kante. Die erste Kante kommt aus dem Modell, sonst aus
    ``elements`` (Kanten-Datenbank). Daten = Signal des aktiven Modells (roh
    oder PCA), sonst das rohe High-Loss.

    Rueckgabe: ``energy``, ``data``, ``background`` (ab Fensteranfang, davor
    NaN), ``net`` (Daten − Untergrund), ``window``, ``r``, ``n_window``,
    ``first_onset``, ``col``, ``row``.
    """
    sig = _display_data_signal(session)
    if sig is None:
        raise ValueError("Kein High-Loss-Signal geladen.")
    axis = np.asarray(sig.axes_manager.signal_axes[0].axis, dtype=float)
    nav = sig.axes_manager.navigation_dimension
    data = np.asarray(sig.data, dtype=float)
    if nav >= 2:
        y = data[int(row), int(col)]
    elif nav == 1:
        y = data[int(col)]
    else:
        y = data
    first_onset = None
    if bg_range:
        lo, hi = sorted(float(v) for v in bg_range)
    else:
        onsets = []
        model = getattr(session, "model", None)
        if model is not None:
            onsets = [float(e.onset_energy.value) for e in _edge_components(model)]
        if not onsets and elements:
            from .edges import edge_positions
            onsets = [e for e, _ in edge_positions(
                list(elements), only_major=True,
                e_range=(float(axis.min()), float(axis.max())))]
        start = float(fit_start) if fit_start is not None else float(axis.min())
        onsets = [o for o in onsets if o > start + 5.0]
        if not onsets:
            raise ValueError("Keine Kante hinter dem Fensteranfang gefunden - "
                             "Elemente eintragen oder Fit-Bereich prüfen.")
        first_onset = min(onsets)
        lo, hi = start, first_onset - 2.0
    m = ((axis >= lo) & (axis <= hi) & (axis > 0) & np.isfinite(y) & (y > 0))
    n = int(m.sum())
    if n < 5:
        raise ValueError(f"Untergrund-Fenster {lo:g}–{hi:g} eV enthält zu wenige "
                         "positive Kanäle (mindestens 5).")
    slope, ln_a = np.polyfit(np.log(axis[m]), np.log(y[m]), 1)
    bg = np.full_like(axis, np.nan)
    use = axis >= lo
    bg[use] = np.exp(ln_a) * np.power(axis[use], slope)
    return {"energy": axis, "data": y, "background": bg, "net": y - bg,
            "window": (lo, hi), "r": float(-slope), "n_window": n,
            "first_onset": first_onset, "col": int(col), "row": int(row)}


def fitted_pixel_fraction(model: Any) -> Optional[float]:
    """Anteil gefitteter Pixel (chisq endlich) oder None (unbekannt)."""
    try:
        data = np.asarray(model.chisq.data, dtype=float)
        return float(np.isfinite(data).mean()) if data.size else None
    except Exception:  # noqa: BLE001
        return None


def background_subtracted_summed(session: EELSSession):
    """Untergrund-bereinigtes Summenspektrum + Kanten-Modell.

    Zieht den PowerLaw-Untergrund von den Daten ab, sodass nur die
    Kantensignale uebrig bleiben (Standard-Darstellung in EELS). Gibt
    ``(daten_minus_untergrund, kanten_modell)`` als summierte Spektren zurueck.

    Robustheit (WICHTIG): Es wird EIN Untergrund auf das ueber ALLE Pixel
    SUMMIERTE Spektrum gefittet - NICHT der per-Pixel-Untergrund summiert.
    Untergrund und Kante sind pro Pixel teilweise entartet (mehr Untergrund <->
    weniger Kante bei gleichem Vollmodell); an verrauschten/schwachen Pixeln
    laeuft diese Aufteilung auseinander, und die Summe der per-Pixel-Untergruende
    explodiert (Kanten-Modell weit negativ) - obwohl das Vollmodell pro Pixel
    gut sitzt. Das summierte VOLLmodell ist dagegen gutartig (≈ Summendaten).
    Darum: einen sauberen Einzel-Untergrund vom Summen-Datenspektrum UND vom
    summierten Vollmodell abziehen. Kein Pixel wird verworfen.
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    model = session.model
    edges = _edge_components(model)
    if not edges:
        raise ValueError("Keine Kanten im Modell gefunden.")

    summed_data = _sum_over_navigation(_display_data_signal(session))
    summed_full = _sum_over_navigation(_model_as_signal(model))

    axis = np.asarray(summed_data.axes_manager.signal_axes[0].axis, dtype=float)
    y = np.asarray(summed_data.data, dtype=float)
    # Vorkanten-Fenster: Achsenanfang bis kurz vor die erste Kante.
    first_onset = min(float(e.onset_energy.value) for e in edges)
    bg = _powerlaw_background(axis, y, float(axis.min()), first_onset - 2.0)

    nd = summed_data.deepcopy()
    nd.data = y - bg
    nd.metadata.General.title = "Daten - Untergrund"
    em = summed_full.deepcopy()
    em.data = np.asarray(summed_full.data, dtype=float) - bg
    em.metadata.General.title = "Kanten-Modell"
    return nd, em


def model_vs_data_summed(session: EELSSession):
    """Summierte Spektren (Daten, Modell) zur visuellen Fit-Kontrolle.

    Achtung: ``as_signal`` wertet das Modell pixelweise aus (die exspy-Kanten
    haben kein ``function_nd``) - bei grossen Spektrumbildern dauert das. Daher
    erst NACH dem Fit aufrufen.
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    model_sig = _model_as_signal(session.model)
    data_sum = summed_data(session)
    model_sum = _sum_over_navigation(model_sig)
    model_sum.metadata.General.title = "Modell (Summe)"
    return data_sum, model_sum


# ----------------------------------------------------------------------
# Karten ableiten
# ----------------------------------------------------------------------
def _edge_components(model: Any) -> List[Any]:
    """Alle aktiven Ionisationskanten (EELSCLEdge) des Modells."""
    edges = []
    for comp in model:
        # Kanten haben element/subshell und sind kein Hintergrund.
        if (hasattr(comp, "element") and hasattr(comp, "subshell")
                and not getattr(comp, "isbackground", False)
                and getattr(comp, "active", True)):
            edges.append(comp)
    return edges


def _mean_spectrum(signal: Any) -> Any:
    """Mittelt ein Signal ueber ALLE Navigationsachsen -> ein Spektrum.

    Fuer die Onset-Kalibrierung (hohes S/N, einmalig statt pro Pixel).
    """
    nav = signal.axes_manager.navigation_axes
    return signal.mean(nav) if len(nav) else signal


def _grid_calibrate_onsets(model: Any, delta: float, step: float = 0.3) -> Dict[str, float]:
    """Bestimmt den Onset-Shift je Element per Grid-Scan (statt Gradienten-Fit).

    Hintergrund: ``onset_energy`` als freien Parameter im Levenberg-Marquardt-
    Fit freizugeben funktioniert NICHT - die Ableitung der GOS-Kante nach dem
    Onset ist lokal fast flach und entartet mit ``intensity``; der Optimierer
    laesst den Onset am Startwert kleben (empirisch: Start 165 -> 166 statt der
    wahren 168 eV). Stattdessen wird der Onset auf ein Raster ``±delta`` gelegt,
    je Kandidat werden nur die (linearen) Intensitaeten gefittet, und der
    Kandidat mit dem kleinsten ``chisq`` gewinnt (empirisch exakt getroffen).

    Arbeitet IN PLACE am ``model`` an dessen aktueller Navigationsposition
    (idealerweise ein gut gemitteltes Spektrum). Verschoben wird nur die
    Master-Kante je Element (getwinnte Unterschalen folgen automatisch),
    danach der Onset fixiert (``free = False``), damit der eigentliche
    (Karten-)Fit schnell bleibt.

    Rueckgabe: ``{element: shift_eV}``.
    """
    # Nur Master-Kanten anfassen: exspy koppelt Unterschalen-Onsets per Twin
    # (z. B. S-L1.onset = S-L2,3.onset + 64) - der Master zieht die Slaves
    # automatisch mit. Ein zusaetzliches Setzen der Slaves wuerde ueber die
    # Twin-Rueckpropagation den Shift verdoppeln.
    masters = [c for c in _edge_components(model)
               if getattr(c.onset_energy, "twin", None) is None]
    if not masters:
        return {}
    model.fit()  # Start-Intensitaeten
    grid = np.arange(-float(delta), float(delta) + 1e-9, float(step))
    shifts: Dict[str, float] = {}
    for master in masters:
        base = float(master.onset_energy.value)
        best_d, best_res = 0.0, float("inf")
        for d in grid:
            master.onset_energy.value = base + float(d)
            model.fit()
            res = float(np.nansum(np.asarray(model.chisq.data)))
            if res < best_res:
                best_res, best_d = res, float(d)
        master.onset_energy.value = base + best_d
        master.onset_energy.free = False
        model.fit()
        shifts[master.element] = best_d
    print(f"[ONSET] Grid-Kalibrierung: "
          f"{', '.join(f'{el} {d:+.2f} eV' for el, d in shifts.items())}", flush=True)
    return shifts


def edge_onset_offsets(model: Any) -> Dict[str, float]:
    """Tatsaechlich wirksame Onset-Verschiebung je Element (Master-Kante).

    = aktueller ``onset_energy`` minus Tabellenwert des GOS (exspy rechnet die
    Kante intern genauso). 0 = Tabellenwert. Zur Kontrolle in der GUI, ob eine
    (alte) Kalibrierung noch wirkt.
    """
    out: Dict[str, float] = {}
    for comp in _edge_components(model):
        if getattr(comp.onset_energy, "twin", None) is not None:
            continue
        gos = getattr(comp, "GOS", None)
        ref = getattr(gos, "onset_energy", None)
        if ref is None:
            continue
        out.setdefault(comp.element,
                       round(float(comp.onset_energy.value) - float(ref), 2))
    return out


def _apply_onset_shifts(model: Any, shifts: Dict[str, float]) -> None:
    """Uebertraegt Grid-Shifts auf ein (frisch gebautes) Modell und fixiert.

    Die Onsets stehen nach ``create_model`` auf dem Datenbankwert; ``shifts``
    (je Element) werden addiert und der Onset fixiert (``free = False``), damit
    der Karten-Fit die kalibrierte Lage pro Pixel beibehaelt.
    """
    # Nur Master-Onsets verschieben (Twin zieht die Unterschalen mit); ein
    # inkrementelles Setzen der getwinnten Slaves wuerde den Shift verdoppeln.
    for comp in _edge_components(model):
        if getattr(comp.onset_energy, "twin", None) is not None:
            continue
        d = shifts.get(comp.element)
        if d:
            comp.onset_energy.value = float(comp.onset_energy.value) + float(d)
        comp.onset_energy.free = False


def _calibrate_onsets_on_mean(hl: Any, low_loss: Any, elements: List[str],
                              gos: str, fit_ranges: Optional[List],
                              fine_structure: bool, delta: Optional[float],
                              reference: Any = None):
    """Onset-Grid-Kalibrierung auf dem ueber alle Pixel gemittelten Spektrum.

    Baut ein Wegwerf-Modell auf dem Mittelwert (hohes S/N), bestimmt den
    Onset-Shift je Element und gibt ihn zurueck - der eigentliche (Karten-)
    Fit uebernimmt die Shifts per ``_apply_onset_shifts`` und laesst die
    Onsets fixiert.

    Mit ``reference`` (MLLS) wird die Referenz angehaengt und zusaetzlich ihr
    Energie-Versatz bestimmt; Rueckgabe dann ``(shifts, ref_shift_eV)``.
    """
    mean_hl = _mean_spectrum(hl)
    try:  # geerbten Elementzustand leeren (Sets, s. CLAUDE.md), dann setzen
        mean_hl.elements = set()
        mean_hl.subshells = set()
        mean_hl.metadata.set_item("Sample.elements", [])
    except Exception:  # noqa: BLE001
        pass
    mean_hl.add_elements(tuple(elements))
    mean_ll = _mean_spectrum(low_loss) if low_loss is not None else None
    cal = mean_hl.create_model(low_loss=mean_ll, GOS=gos)
    if fit_ranges:
        axis = mean_hl.axes_manager.signal_axes[0].axis
        lo, hi = float(axis.min()), float(axis.max())
        clean = [(max(float(a), lo), min(float(b), hi)) for a, b in fit_ranges
                 if min(float(b), hi) > max(float(a), lo)]
        if clean:
            cal.set_signal_range(clean[0][0], clean[0][1])
            for a, b in clean[1:]:
                cal.add_signal_range(a, b)
    if fine_structure:
        cal.enable_fine_structure()
    if reference is not None:
        from . import mlls
        mlls.attach(cal, reference, shift_free=True)
        return mlls.fit_single(cal, delta)
    return _grid_calibrate_onsets(cal, delta)




def _intensity_maps_from_model(model: Any) -> Dict[str, Any]:
    """Intensitaets-Karte je Element aus einem konkreten exspy-Modell.

    Gemeinsame Basis fuer :func:`element_intensity_maps` (aktives Modell) und
    :func:`element_intensity_maps_for` (benanntes Modell, ohne das aktive zu
    wechseln - fuer die Multi-Modell-Kombination).
    """
    per_element: Dict[str, Any] = {}
    for edge in _edge_components(model):
        # WICHTIG: exspy koppelt die Unterschalen eines Elements (z. B. Mo
        # M5/M4/M3/M2 oder S L2,3/L1) per Twin an EINE gemeinsame Intensitaet
        # (= Flaechendichte). Die getwinnten Kopien tragen denselben Wert - sie
        # zu summieren wuerde das Element um die Zahl seiner Unterschalen
        # ueberzaehlen (Mo 4x, S 2x, N 1x -> falsche Stoechiometrie). Daher nur
        # die Master-Kante (twin is None) je Element zaehlen.
        if getattr(edge.intensity, "twin", None) is not None:
            continue
        element = edge.element
        imap = edge.intensity.as_signal()
        if element in per_element:
            per_element[element] = per_element[element] + imap
        else:
            per_element[element] = imap
        per_element[element].metadata.General.title = f"{element} Intensitaet"
    from . import mlls
    for element, (imap, _std) in mlls.reference_intensity_maps(model).items():
        per_element[element] = (per_element[element] + imap
                                if element in per_element else imap)
    return per_element


def _intensity_std_maps_from_model(model: Any) -> Dict[str, np.ndarray]:
    """Fit-Standardabweichung der Intensitaet je Element (Master-Kante bzw.
    MLLS-Referenz) als Array - Gegenstueck zu :func:`_intensity_maps_from_model`.
    Elemente ohne verwertbare ``std`` fehlen im Ergebnis."""
    out: Dict[str, np.ndarray] = {}
    try:
        edges = _edge_components(model)
    except Exception:  # noqa: BLE001
        return out
    for edge in edges:
        if getattr(edge.intensity, "twin", None) is not None:
            continue
        try:
            std = np.asarray(edge.intensity.map["std"], dtype=float)
        except Exception:  # noqa: BLE001
            continue
        el = edge.element
        out[el] = np.hypot(out[el], std) if el in out else std
    try:
        from . import mlls
        for el, (_imap, std) in mlls.reference_intensity_maps(model).items():
            std = np.asarray(std, dtype=float)
            out[el] = np.hypot(out[el], std) if el in out else std
    except Exception:  # noqa: BLE001
        pass
    return out


def element_intensity_maps(session: EELSSession) -> Dict[str, Any]:
    """Intensitaets-Karte je Element (Unterschalen summiert).

    Gibt ein Dict ``element -> Signal2D`` zurueck. Diese Werte sind
    proportional zur Atom-Flaechendichte (GOS-korrigiert).
    """
    if session.model is None:
        raise ValueError("Kein Modell vorhanden.")
    return _intensity_maps_from_model(session.model)


def element_intensity_maps_for(session: EELSSession,
                               model_name: str) -> Dict[str, Any]:
    """Intensitaets-Karten eines BENANNTEN Modells, ohne das aktive zu wechseln.

    Liest die gefitteten Kanten-Intensitaeten (``intensity.as_signal()``) direkt
    aus dem Live-Modell der ``ModelInstance``. Ist dort kein Modell geladen
    (z. B. nach dem Laden nur Karten, aber Modell nicht restauriert), wird ein
    leeres Dict zurueckgegeben - der Aufrufer faellt dann auf die gespeicherten
    Karten zurueck. Grundlage fuer die skalengetreue Kombination (Option A):
    Intensitaeten aller Modelle liegen - gleiches Pixel, gleiches I0, gleiches
    GOS - auf EINER absoluten Skala und duerfen gemeinsam normiert werden.
    """
    if model_name not in session.model_names():
        return {}
    mi = session.get_model_instance(model_name)
    if getattr(mi, "model", None) is None:
        return {}
    try:
        return _intensity_maps_from_model(mi.model)
    except Exception:  # noqa: BLE001 - defensiv: Fallback auf gespeicherte Karten
        return {}


def smooth_map(data, window: int):
    """NaN-sichere raeumliche Box-Glättung einer 2D-Karte (gleiche Form).

    Mittelt jedes Pixel ueber ein ``window``x``window``-Fenster, ignoriert dabei
    ungueltige (NaN) Nachbarn und laesst urspruenglich ungueltige Pixel ungueltig.
    ``window <= 1`` gibt die Daten unveraendert zurueck. Analog zur PCA-
    Rauschreduktion behaelt die Glättung die volle Aufloesung (kein Downsampling)
    - so lassen sich gleich stark geglaettete Roh- und PCA-Karten vergleichen.
    """
    a = np.asarray(getattr(data, "data", data), dtype=float)
    if window is None or int(window) <= 1:
        return a
    from scipy.ndimage import uniform_filter

    valid = np.isfinite(a).astype(float)
    filled = np.where(np.isfinite(a), a, 0.0)
    num = uniform_filter(filled, size=int(window), mode="nearest")
    den = uniform_filter(valid, size=int(window), mode="nearest")
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(den > 0, num / den, np.nan)
    # Urspruenglich ungueltige Pixel bleiben ungueltig (Kartendomaene unveraendert).
    return np.where(np.isfinite(a), out, np.nan)


def map_correlation(map_data, ref_data, mask=None) -> Optional[Dict[str, Any]]:
    """Pixelweise Pearson-Korrelation + lineare Regression zweier 2D-Karten.

    ``map_data``/``ref_data`` sind Signal2D ODER numpy-Arrays gleicher Form
    (z. B. eine at%-Karte gegen die t/lambda-Dickenkarte). ``mask`` ist eine
    optionale Bool-Maske (True = behalten, z. B. Vakuum-Maske).

    Rueckgabe-Dict: ``x`` (Referenz/Dicke), ``y`` (Karte), ``r`` (Pearson),
    ``slope``/``intercept`` (Regressionsgerade), ``n`` (Pixelzahl). ``None``,
    wenn die Formen nicht passen. Dient als Diagnose, ob eine at%-Karte
    (v. a. auf PCA-Daten) ein dickenkorreliertes Muster traegt.
    """
    a = np.asarray(getattr(map_data, "data", map_data), dtype=float)
    b = np.asarray(getattr(ref_data, "data", ref_data), dtype=float)
    if a.shape != b.shape:
        return None
    m = np.isfinite(a) & np.isfinite(b)
    if mask is not None and getattr(mask, "shape", None) == a.shape:
        m = m & np.asarray(mask, dtype=bool)
    x, y = b[m], a[m]
    out = {"x": x, "y": y, "n": int(x.size),
           "r": float("nan"), "slope": float("nan"), "intercept": float("nan")}
    if x.size >= 3 and np.std(x) > 0 and np.std(y) > 0:
        out["r"] = float(np.corrcoef(x, y)[0, 1])
        slope, intercept = np.polyfit(x, y, 1)
        out["slope"], out["intercept"] = float(slope), float(intercept)
    return out


# ----------------------------------------------------------------------
# Dicken-Normierung von Intensitaetskarten (reine Anzeige/Diagnose)
# ----------------------------------------------------------------------
#
# Physik: Mit Low-Loss-Faltung ist die gefittete Kanten-Intensitaet
# proportional zur FLAECHENdichte N_el = n_el * t (Atome pro Flaeche in
# Strahlrichtung). Die Dicke steckt also als FAKTOR drin - die passende
# Korrektur ist Division (-> Volumendichte n_el), nicht Subtraktion.
#   "ratio": I / t                    (∝ Volumendichte; Einheit: Int./t)
#   "trend": (I / (a*t + b) - 1)*100  (% Abweichung vom Dicken-Trend; der
#            Achsenabschnitt b faengt z. B. eine amorphe Deckschicht ohne
#            das Element ab, die I/t an duennen Stellen kuenstlich senkt)

THICKNESS_NORM_MODES = ("off", "ratio", "trend")


def thickness_reference(session: EELSSession, loc: Optional[Tuple] = None
                        ) -> Optional[Tuple[np.ndarray, str]]:
    """Dickenkarte fuer die Normierung: ``(2D-Array, Label)`` oder ``None``.

    Bevorzugt die absolute Dicke ``t (nm)``, sonst ``t/λ`` (fuer I/t nur ein
    konstanter Faktor Unterschied, solange λ ueber die Karte konstant ist).
    ``loc=(a, c, b, d)`` (wie von ``fit_roi_maps``/``_roi_slice``) schneidet auf
    einen ROI zu: Spalten a..b, Zeilen c..d.
    """
    for attr, label in (("thickness_t", "t [nm]"),
                        ("thickness_tlambda", "t/λ")):
        sig = getattr(session, attr, None)
        if sig is None:
            continue
        arr = np.asarray(getattr(sig, "data", sig), dtype=float)
        if arr.ndim != 2:
            continue
        if loc is not None:
            try:
                a, c, b, d = (int(v) for v in loc)
            except Exception:  # noqa: BLE001
                return None
            arr = arr[c:d, a:b]
        return arr, label
    return None


def _thickness_min(t: np.ndarray, mask=None, t_min_frac: float = 0.2) -> float:
    """Absolute Dicken-Schwelle = ``t_min_frac`` × Median der gueltigen Dicke."""
    valid = np.isfinite(t) & (t > 0)
    if mask is not None and getattr(mask, "shape", None) == t.shape:
        valid &= np.asarray(mask, dtype=bool)
    if not valid.any():
        return float("inf")
    return float(max(0.0, t_min_frac or 0.0) * np.median(t[valid]))


def _robust_linear_fit(x: np.ndarray, y: np.ndarray, clip_sigma: float = 3.0,
                       iterations: int = 5):
    """Lineare Regression y = a*x + b mit Sigma-Clipping (Ausreisser = lokale
    Chemie-Abweichungen, z. B. um Poren, sollen den Trend nicht verbiegen).
    Rueckgabe ``(a, b, keep_mask)`` oder ``None``."""
    keep = np.ones(x.shape, dtype=bool)
    a = b = None
    for _ in range(max(1, iterations)):
        if keep.sum() < 3 or np.std(x[keep]) == 0:
            return None if a is None else (a, b, keep)
        a, b = np.polyfit(x[keep], y[keep], 1)
        res = y - (a * x + b)
        s = np.std(res[keep])
        if not np.isfinite(s) or s == 0:
            break
        new = np.abs(res) <= clip_sigma * s
        if np.array_equal(new, keep):
            break
        keep = new
    return float(a), float(b), keep


def thickness_norm_params(data, thickness, mode: str = "ratio", mask=None,
                          t_min_frac: float = 0.2,
                          t_min: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Parameter der Dicken-Normierung EINER Karte (reproduzierbar anwendbar).

    ``mask``: Bool-Maske (True = behalten, z. B. Vakuum-Maske) - begrenzt den
    Trend-Fit und die Median-Bestimmung der Schwelle. ``t_min``: absolute
    Schwelle (ueberschreibt ``t_min_frac``). Pixel duenner als die Schwelle
    werden verworfen (dort explodiert I/t im Rauschen, z. B. am Porenrand).

    Rueckgabe-Dict ``{mode, t_min, [slope, intercept, r, n, pred_min]}`` oder
    ``None`` (Formen passen nicht / Trend nicht bestimmbar).
    """
    if mode not in ("ratio", "trend"):
        return None
    y = np.asarray(getattr(data, "data", data), dtype=float)
    t = np.asarray(getattr(thickness, "data", thickness), dtype=float)
    if y.shape != t.shape:
        return None
    if t_min is None:
        t_min = _thickness_min(t, mask, t_min_frac)
    params: Dict[str, Any] = {"mode": mode, "t_min": float(t_min)}
    valid = np.isfinite(y) & np.isfinite(t) & (t > 0) & (t >= t_min)
    if mask is not None and getattr(mask, "shape", None) == y.shape:
        valid &= np.asarray(mask, dtype=bool)
    if mode == "ratio":
        # Rest-Korrelation von I/t mit t: ≈0 -> I ∝ t, Division genuegt;
        # deutlich >0 -> Achsenabschnitt (Deckschicht o. ae.), Trend-Modus nehmen.
        params["r"] = float("nan")
        if valid.sum() >= 3:
            ratio, tv = y[valid] / t[valid], t[valid]
            if np.std(ratio) > 0 and np.std(tv) > 0:
                params["r"] = float(np.corrcoef(ratio, tv)[0, 1])
        return params
    if valid.sum() < 3:
        return None
    fit = _robust_linear_fit(t[valid], y[valid])
    if fit is None:
        return None
    a, b, keep = fit
    x_k, y_k = t[valid][keep], y[valid][keep]
    r = (float(np.corrcoef(x_k, y_k)[0, 1])
         if x_k.size >= 3 and np.std(y_k) > 0 else float("nan"))
    pred = a * t[valid] + b
    pos = pred[pred > 0]
    # Vorhersage nahe 0 -> Prozentwert explodiert; unter 10 % des Median-
    # Erwartungswerts verwerfen.
    pred_min = float(0.1 * np.median(pos)) if pos.size else float("inf")
    params.update(slope=a, intercept=b, r=r, n=int(keep.sum()),
                  pred_min=pred_min)
    return params


def apply_thickness_norm(data, thickness, params: Dict[str, Any]) -> np.ndarray:
    """Wendet zuvor bestimmte Normierungs-Parameter an (gleiche Form)."""
    y = np.asarray(getattr(data, "data", data), dtype=float)
    t = np.asarray(getattr(thickness, "data", thickness), dtype=float)
    ok = np.isfinite(y) & np.isfinite(t) & (t > 0) & (t >= params["t_min"])
    with np.errstate(divide="ignore", invalid="ignore"):
        if params["mode"] == "ratio":
            return np.where(ok, y / t, np.nan)
        pred = params["slope"] * t + params["intercept"]
        ok &= pred > max(params.get("pred_min", 0.0), 0.0)
        return np.where(ok, (y / pred - 1.0) * 100.0, np.nan)


def thickness_norm_label(mode: str, kind: str, t_label: str) -> str:
    """Achsen-/Farbbalken-Beschriftung einer normierten Karte."""
    if mode == "ratio":
        return f"{kind} / {t_label}"
    if mode == "trend":
        return f"Abw. vom Dicken-Trend (%) [{kind} vs. {t_label}]"
    return kind


def thickness_normalize_maps(maps: Dict[str, Any], thickness, mode: str,
                             mask=None, t_min_frac: float = 0.2):
    """Normiert ein Karten-Dict auf die Dicke (Anzeige-Kopien).

    Rueckgabe ``(norm_maps, params)``: ``norm_maps`` = Dict mit Kopien (Signal2D
    bzw. ndarray wie die Eingabe), ``params`` = je Element die Parameter (fuer
    die reproduzierbare Anwendung, z. B. im Uebersichtsbild-Overlay). Elemente,
    deren Normierung nicht bestimmbar ist, fehlen in beiden Dicts. Die Schwelle
    ist fuer alle Elemente gleich (aus der Dickenkarte).
    """
    t = np.asarray(getattr(thickness, "data", thickness), dtype=float)
    if mode not in ("ratio", "trend") or not maps:
        return dict(maps or {}), {}
    t_min = _thickness_min(t, mask, t_min_frac)
    out, params = {}, {}
    for el, m in maps.items():
        p = thickness_norm_params(m, t, mode, mask=mask, t_min=t_min)
        if p is None:
            continue
        arr = apply_thickness_norm(m, t, p)
        if hasattr(m, "deepcopy"):
            sig = m.deepcopy()
            sig.data = arr
            try:
                sig.metadata.General.title = (
                    f"{el} / t" if mode == "ratio" else f"{el} (Dicken-Trend %)")
            except Exception:  # noqa: BLE001
                pass
            out[el] = sig
        else:
            out[el] = arr
        params[el] = p
    return out, params


def mean_element_intensities(
    session: EELSSession, mask: Optional[Any] = None) -> Dict[str, float]:
    """Mittlere (Master-Kanten-)Intensitaet je Element ueber die Karte.

    ``mask``: optionales 2D-Bool-Array (True = behalten), z. B. die Vakuum-
    Maske, damit leere Pixel den Mittelwert nicht verfaelschen. Grundlage fuer
    die Kalibrier-k-Faktoren.
    """
    out: Dict[str, float] = {}
    for element, imap in element_intensity_maps(session).items():
        data = np.asarray(imap.data, dtype=float)
        if mask is not None and getattr(mask, "shape", None) == data.shape:
            data = data[mask]
        out[element] = float(np.nanmean(data)) if data.size else float("nan")
    return out


def calibration_factors(intensities: Dict[str, float],
                        reference_at: Dict[str, float]) -> Dict[str, float]:
    """Relative Sensitivitaets-(k-)Faktoren aus Referenz-at% und Intensitaeten.

    ``k_el = reference_at[el] / intensities[el]``, normiert auf das Element mit
    dem groessten Referenzanteil (dessen ``k = 1``). Auf die at%-Karten
    angewandt (``k_el * I_el``) reproduziert die Kalibrierregion die Referenz-
    Zusammensetzung. Elemente ohne Referenz erhalten spaeter implizit ``k = 1``
    (Annahme: ideale Sensitivitaet - z. B. N beim Transfer von N0).
    """
    raw: Dict[str, float] = {}
    for el, r in reference_at.items():
        I = intensities.get(el)
        if I is not None and np.isfinite(I) and I != 0 and r > 0:
            raw[el] = r / I
    if not raw:
        return {}
    anchor = max(raw, key=lambda e: reference_at.get(e, 0.0))
    base = raw[anchor]
    return {el: v / base for el, v in raw.items()}


def atomic_percent_maps(session: EELSSession,
                        exclude: Optional[List[str]] = None,
                        k_factors: Optional[Dict[str, float]] = None
                        ) -> Dict[str, Any]:
    """Atomprozent-Karten (pixelweise auf die Summe der Elemente normiert).

    ``exclude``: Elemente, die zwar mitgefittet werden (z. B. C-Kontamination),
    aber NICHT in die at% eingehen sollen - weder in den Zaehler noch in die
    Normierungs-Summe. Sie erscheinen dann nicht in den at%-Karten (die Roh-
    Intensitaets-Karten zeigen sie weiterhin).

    ``k_factors``: optionale Kalibrier-Faktoren je Element (siehe
    ``calibration_factors``). Die Intensitaet wird vor der Normierung mit
    ``k_el`` gewichtet (fehlender Eintrag -> 1.0), um Systematik-Fehler wie den
    Mo-M-Kanten-Bias per EDX-/Standard-Referenz herauszurechnen.
    """
    intensities = element_intensity_maps(session)
    if not intensities:
        return {}

    exclude = set(exclude or [])
    k = k_factors or {}
    included = {el: im for el, im in intensities.items() if el not in exclude}
    if not included:
        return {}

    # Kalibrier-Gewichtung (k_el * I_el), fehlendes k -> 1.0
    weighted = {el: im * float(k.get(el, 1.0)) for el, im in included.items()}

    # Pixelweise Gesamtsumme (nur der beruecksichtigten Elemente)
    total = None
    for imap in weighted.values():
        total = imap if total is None else total + imap

    at_maps: Dict[str, Any] = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for element, imap in weighted.items():
            at = (imap / total) * 100.0
            at.metadata.General.title = f"{element} (at%)"
            at_maps[element] = at
    return at_maps


def compute_maps(session: EELSSession, as_atomic_percent: bool = True,
                 exclude: Optional[List[str]] = None,
                 k_factors: Optional[Dict[str, float]] = None,
                 uncertainty: bool = False) -> Dict[str, Any]:
    """Erzeugt die Ergebnis-Karten und legt sie in ``session.maps`` ab.

    ``uncertainty=True`` -> σ(at%)-Karten (Fehlerfortpflanzung). Sonst at%
    (``as_atomic_percent``) bzw. Roh-Intensitaet. ``exclude``/``k_factors``
    wirken auf at% und Unsicherheit.
    """
    if uncertainty:
        maps = atomic_percent_uncertainty_maps(session, exclude=exclude,
                                               k_factors=k_factors)
    elif as_atomic_percent:
        maps = atomic_percent_maps(session, exclude=exclude, k_factors=k_factors)
    else:
        maps = element_intensity_maps(session)
    session.maps = maps

    # Mittelwerte ins Ergebnis-Dict (nanmean, da Raender nan sein koennen)
    kind = ("sigma(at%)" if uncertainty
            else "at%" if as_atomic_percent else "Intensitaet")
    for element, m in maps.items():
        session.results[f"{element}_{kind}_mean"] = float(np.nanmean(m.data))
    session.add_log(
        f"{len(maps)} Karten berechnet ({kind}): "
        + ", ".join(f"{el}={np.nanmean(m.data):.2f}" for el, m in maps.items())
    )
    session.record(
        "maps", f"{kind} maps computed", per_model=True,
        kind=("sigma_at%" if uncertainty else
              "at%" if as_atomic_percent else "intensity"),
        excluded_from_at_percent=sorted(exclude) if exclude else None,
        k_factors=dict(k_factors) if k_factors else None,
        mean={el: float(np.nanmean(m.data)) for el, m in maps.items()},
        std={el: float(np.nanstd(m.data)) for el, m in maps.items()})
    return maps


# ----------------------------------------------------------------------
# Multi-Modell-Kombination
# ----------------------------------------------------------------------


def model_consistency_map(
    session: EELSSession,
    anchor_element: str,
    ref_model: str,
    other_model: str,
    mask: Optional[Any] = None,
) -> Optional[Any]:
    """Pixelweise Ratio I_Anker(ref) / I_Anker(other) zweier Modelle (Diagnose).

    Zeigt featuregenau, wie konsistent zwei Modelle das GEMEINSAME Element (z. B.
    Mo) rekonstruieren: Wert ≈ 1 -> die Fits stimmen ueberein, eine Kombination
    aus beiden ist an dieser Stelle vertrauenswuerdig; starke/raeumlich
    strukturierte Abweichung -> die Zwei-Modell-Kombination traegt dort eine
    Inkonsistenz (verschiedener Untergrund/Kanten-Overlap). Reine Diagnose - es
    wird NICHTS korrigiert.

    ``mask``: optionale Bool-Maske (True = behalten), sonst alle endlichen Pixel.
    Rueckgabe: Signal2D der Ratio oder ``None`` (Anker fehlt / Formen passen nicht).
    """
    ref_maps = element_intensity_maps_for(session, ref_model)
    oth_maps = element_intensity_maps_for(session, other_model)
    if anchor_element not in ref_maps or anchor_element not in oth_maps:
        return None
    a = np.asarray(ref_maps[anchor_element].data, dtype=float)
    b = np.asarray(oth_maps[anchor_element].data, dtype=float)
    if a.shape != b.shape:
        return None
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(np.abs(b) > 0, a / b, np.nan)
    if mask is not None and getattr(mask, "shape", None) == ratio.shape:
        ratio = np.where(np.asarray(mask, dtype=bool), ratio, np.nan)
    sig = ref_maps[anchor_element].deepcopy()
    sig.data = ratio
    sig.metadata.General.title = (
        f"{anchor_element}: {ref_model} / {other_model} (Konsistenz)")
    return sig


def model_anchor_factor(
    session: EELSSession,
    anchor_element: str,
    ref_model: str,
    other_model: str,
    mask: Optional[Any] = None,
) -> Optional[float]:
    """Skalarer Anker-Faktor = mittlere I_Anker(ref) / mittlere I_Anker(other).

    Multipliziert man ``other_model``'s Intensitaeten mit diesem Faktor, trifft
    dessen mittlere Anker-Intensitaet exakt die von ``ref_model`` - die beiden
    Modelle liegen danach auf EINER Skala (Referenz = gemeinsames Element).
    Bewusst das VERHAELTNIS DER MITTELWERTE (nicht der Median pixelweiser
    Quotienten): rauschfrei und genau die Annahme eines *systematischen,
    proportionalen* Skalen-Offsets. ``mask`` grenzt auf die Probe ein (Vakuum
    raus). Rueckgabe ``None``, wenn der Anker fehlt oder der Nenner ~0 ist.
    """
    ref_maps = element_intensity_maps_for(session, ref_model)
    oth_maps = element_intensity_maps_for(session, other_model)
    if anchor_element not in ref_maps or anchor_element not in oth_maps:
        return None
    a = np.asarray(ref_maps[anchor_element].data, dtype=float)
    b = np.asarray(oth_maps[anchor_element].data, dtype=float)
    if a.shape != b.shape:
        return None
    if mask is not None and getattr(mask, "shape", None) == a.shape:
        m = np.asarray(mask, dtype=bool)
        a, b = a[m], b[m]
    ma, mb = np.nanmean(a), np.nanmean(b)
    if not np.isfinite(ma) or not np.isfinite(mb) or mb == 0:
        return None
    return float(ma / mb)


def combine_model_maps(
    session: EELSSession,
    element_sources: Dict[str, str],
    operation: Optional[str] = None,
    model_a: Optional[str] = None,
    model_b: Optional[str] = None,
    as_atomic_percent: bool = True,
    k_factors: Optional[Dict[str, float]] = None,
    renorm: bool = True,
    anchor_element: Optional[str] = None,
    anchor_ref_model: Optional[str] = None,
    mask: Optional[Any] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Baut kombinierte Karten aus mehreren Modellen.

    ``session`` darf auch eine ROI-Sicht sein (:class:`combos.RoiView`): dann
    stammen die Intensitaeten aus den ROI-Pixelkarten. ``details`` (Dict, wird
    gefuellt): ``basis``, ``anchor_factors``, ``anchor_skipped``,
    ``fallback_models`` - fuer die Nachvollziehbarkeit festgehaltener Ergebnisse.

    ``element_sources``: ``{"Mo": "Mo+N", "S": "Mo+S", "N": "Mo+N"}`` -
    jedes Element bezieht seine Intensitaets-/at%-Daten aus dem angegebenen
    Quellmodell.

    ``operation``: Optionale arithmetische Operation zwischen zwei Modellen:
    ``"add"``, ``"sub"``, ``"mean"``. ``model_a``/``model_b`` geben die
    beiden Modelle an, deren Maps elementweise verrechnet werden, BEVOR
    die elementweisen Quellen angewendet werden.

    ``renorm``: Bei at% die resultierenden Karten auf 100 % normieren.

    SKALENGETREUE KOMBINATION (Option A): Sobald ein gemeinsamer Massstab
    gebraucht wird - also bei ``Roh-Intensitaet`` ODER bei ``at% + renorm`` -
    zieht die Funktion je Element die *Intensitaet* aus dem Live-Modell der
    Quelle (``element_intensity_maps_for``) statt einer bereits im Modell
    normierten at%-Karte. Denn: alle Modelle fitten dasselbe Core-Loss (gleiches
    Pixel, gleiches I0, gleiches GOS) -> ihre Kanten-Intensitaeten liegen auf
    EINER absoluten Skala und duerfen gemeinsam EINMAL auf 100 % normiert werden.
    Wuerde man stattdessen schon je Modell normierte at%-Werte mischen und erneut
    normieren, verrechnete man Anteile aus verschiedenen Nennern (Doppel-
    normierung). Ist ein Quellmodell nicht (mehr) als Live-Modell geladen, faellt
    die Funktion je Element auf dessen gespeicherte Karte zurueck.
    Nur ``at% ohne renorm`` zeigt bewusst die urspruenglichen at%-Werte jedes
    Modells (kein gemeinsamer Massstab) - dort werden die gespeicherten Karten
    genutzt.

    ANKERN (Option B, optional): Sind ``anchor_element`` und ``anchor_ref_model``
    gesetzt (und wird ohnehin ueber Intensitaeten gerechnet), wird jedes andere
    Quellmodell mit seinem skalaren :func:`model_anchor_factor` multipliziert,
    sodass seine mittlere Anker-Intensitaet die des Referenzmodells trifft - die
    Modelle liegen dann explizit auf EINER Skala (Referenz = gemeinsames Element,
    z. B. Mo). Achtung: setzt einen *proportionalen* Skalen-Offset voraus; bei
    ueberlappenden Kanten (N-K/Mo-M₂,₃) kann das ueberkorrigieren - erst die
    :func:`model_consistency_map` pruefen. ``mask`` grenzt den Faktor auf die
    Probe ein.

    Gibt ein Dict ``{Element: Signal2D}`` zurueck (nicht session-gebunden).
    """
    maps: Dict[str, Any] = {}
    element_sources = dict(element_sources)  # nicht das Dict des Aufrufers mutieren

    # Braucht das Ergebnis einen gemeinsamen Massstab? -> Intensitaeten ziehen.
    want_intensity = (not as_atomic_percent) or renorm
    intens_cache: Dict[str, Dict[str, Any]] = {}  # model_name -> {el -> Signal2D}
    fallback_models: set = set()  # Modelle, fuer die auf gespeicherte Karten ausgewichen wurde

    # Anker-Faktoren je Quellmodell (Option B). Nur sinnvoll ueber Intensitaeten.
    anchoring = bool(anchor_element and anchor_ref_model and want_intensity)
    anchor_factors: Dict[str, float] = {}
    anchor_skipped: set = set()  # Modelle, in denen der Anker fehlt
    if anchoring:
        involved = set(element_sources.values())
        if model_a:
            involved.add(model_a)
        if model_b:
            involved.add(model_b)
        involved.discard("_combined_")
        for mn in involved:
            if mn == anchor_ref_model:
                anchor_factors[mn] = 1.0
                continue
            f = model_anchor_factor(session, anchor_element, anchor_ref_model,
                                    mn, mask)
            if f is None:
                anchor_skipped.add(mn)  # Anker fehlt -> Modell ungeskaliert
            else:
                anchor_factors[mn] = f

    def _source_map(el: str, model_name: str) -> Optional[Any]:
        """Karte fuer (Element, Quellmodell): skalengetreue Intensitaet oder
        gespeicherte (at%-)Karte - je nach ``want_intensity``; optional geankert."""
        mi = session.get_model_instance(model_name)
        if want_intensity:
            if model_name not in intens_cache:
                intens_cache[model_name] = element_intensity_maps_for(
                    session, model_name)
            im = intens_cache[model_name]
            if el in im:
                sig = im[el]
                f = anchor_factors.get(model_name)
                if f is not None and f != 1.0:
                    # deepcopy: den Cache nicht veraendern (auch das Anker-Element
                    # selbst wird skaliert -> Referenz bleibt unberuehrt).
                    sig = sig.deepcopy()
                    sig.data = np.asarray(sig.data, dtype=float) * f
                return sig
            # Kein Live-Modell/Element -> Fallback auf gespeicherte Karte.
            fallback_models.add(model_name)
        return (mi.maps or {}).get(el)

    # Schritt 1: Rohdaten aus den benannten Quellmodellen holen
    raw: Dict[str, Dict[str, Any]] = {}  # element -> {model_name -> Signal2D}
    for el, model_name in element_sources.items():
        if model_name not in session.model_names():
            continue
        sig = _source_map(el, model_name)
        if sig is None:
            continue
        raw.setdefault(el, {})[model_name] = sig

    if not raw:
        return {}

    # Schritt 2: Falls Arithmetik angefordert: Maps der beiden Modelle
    # elementweise verrechnen (auf derselben Datenquelle wie oben)
    if operation and model_a and model_b:
        if model_a not in session.model_names() or model_b not in session.model_names():
            raise ValueError(f"Modelle '{model_a}'/'{model_b}' nicht gefunden.")

        # Gemeinsame Elemente ueber die tatsaechlich verfuegbaren Quellkarten.
        def _avail(model_name: str) -> set:
            if want_intensity:
                if model_name not in intens_cache:
                    intens_cache[model_name] = element_intensity_maps_for(
                        session, model_name)
                if intens_cache[model_name]:
                    return set(intens_cache[model_name].keys())
            return set((session.get_model_instance(model_name).maps or {}).keys())

        common = _avail(model_a) & _avail(model_b)
        if not common:
            raise ValueError("Keine gemeinsamen Elemente in den beiden Modellen.")

        op_label = {"add": "+", "sub": "-", "mean": "Mittel"}.get(operation, operation)
        for el in common:
            sig_a = _source_map(el, model_a)
            sig_b = _source_map(el, model_b)
            if sig_a is None or sig_b is None:
                continue
            a_data = np.asarray(sig_a.data, dtype=float)
            b_data = np.asarray(sig_b.data, dtype=float)
            with np.errstate(divide="ignore", invalid="ignore"):
                if operation == "add":
                    combined = a_data + b_data
                elif operation == "sub":
                    combined = a_data - b_data
                elif operation == "mean":
                    combined = (a_data + b_data) / 2.0
                else:
                    combined = a_data  # fallback
            tpl = sig_a.deepcopy()
            tpl.data = combined
            tpl.metadata.General.title = f"{el} ({model_a}{op_label}{model_b})"
            raw.setdefault(el, {})["_combined_"] = tpl
            # Ueberschreibe element_sources fuer dieses Element
            element_sources[el] = "_combined_"

    # Schritt 3: Karten aus den Quellen zusammenbauen
    for el, model_name in element_sources.items():
        if el not in raw:
            continue
        entry = raw[el]
        if model_name in entry:
            sig = entry[model_name]
        else:
            sig = next(iter(entry.values()))
        maps[el] = sig.deepcopy()
        maps[el].metadata.General.title = f"{el} (Kombination)"

    if not maps:
        return {}

    # Schritt 4: at%-Renormierung
    if as_atomic_percent and renorm and len(maps) >= 2:
        k = k_factors or {}
        w_sum = None
        for el, m in maps.items():
            factor = float(k.get(el, 1.0))
            w = np.asarray(m.data, dtype=float) * factor
            w_sum = w if w_sum is None else w_sum + w
        if w_sum is not None:
            with np.errstate(divide="ignore", invalid="ignore"):
                for el, m in maps.items():
                    factor_w = float(k.get(el, 1.0))
                    at_data = 100.0 * (np.asarray(m.data, dtype=float) * factor_w) / w_sum
                    m.data = at_data
                    m.metadata.General.title = f"{el} (Kombination, at%)"

    # K-Faktoren anwenden (nur auf at% OHNE gemeinsame Normierung - bei
    # renorm stecken sie schon in der Normierung oben; ein zweites Multiplizieren
    # waere eine Doppel-Anwendung und die Summe nicht mehr 100 %).
    if as_atomic_percent and k_factors and not (renorm and len(maps) >= 2):
        for el, m in maps.items():
            if el in k_factors:
                m.data = np.asarray(m.data, dtype=float) * k_factors[el]

    # Nachvollziehbarkeit: worauf beruht die Kombination? (erklaert, warum sich
    # at%-Zahlen ggf. von einer frueheren Doppelnormierung unterscheiden.)
    if want_intensity:
        basis = ("Intensitaeten, gemeinsame Normierung (single-normalization)"
                 if as_atomic_percent else "Intensitaeten (roh)")
    else:
        basis = "gespeicherten at%-Karten je Modell (ohne gemeinsame Normierung)"
    msg = f"Kombinierte Karten aus {basis}: {', '.join(maps.keys())}"
    if anchoring:
        scaled = ", ".join(
            f"{mn} ×{f:.3f}" for mn, f in sorted(anchor_factors.items())
            if mn != anchor_ref_model)
        msg += (f" | Ankern auf {anchor_element} (Ref {anchor_ref_model})"
                + (f": {scaled}" if scaled else ""))
        if anchor_skipped:
            msg += (f" - ohne Anker (fehlt): {', '.join(sorted(anchor_skipped))}")
    if fallback_models:
        msg += (f" - Hinweis: fuer {', '.join(sorted(fallback_models))} kein "
                "Live-Modell, Rueckfall auf gespeicherte Karte")
    if details is not None:
        details.update({
            "basis": basis,
            "anchor_factors": dict(anchor_factors) if anchoring else {},
            "anchor_skipped": sorted(anchor_skipped),
            "fallback_models": sorted(fallback_models)})
    try:
        session.add_log(msg)
    except Exception:  # noqa: BLE001
        pass

    return maps
