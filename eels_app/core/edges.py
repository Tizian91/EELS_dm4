"""Kanten-Onset-Energien aus HyperSpys Element-Datenbank.

Die Onset-Energien stehen NICHT in der GOS-Datei (die enthält die
Wirkungsquerschnitts-Formen), sondern in ``exspy``/``hyperspy`` als
tabellierte Werte. Damit lassen sich die Kantenpositionen der Elemente in
Spektren einblenden - zum Abgleich, ob alle Elemente beruecksichtigt sind,
und zur Beurteilung der Modellguete.

``suggest_edges`` geht den umgekehrten Weg: zu einer Energie (z. B. einer
unerklaerten Stufe im Spektrum) liefert es Kandidaten-Kanten - so laesst sich
erkennen, welches Element sich dort verbergen koennte (z. B. C-K bei ~284 eV
durch Kontamination).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _load_elements_db() -> Optional[Any]:
    """Element-Datenbank aus exspy (bevorzugt) oder hyperspy laden."""
    try:
        from exspy._misc.elements import elements_db
        return elements_db
    except Exception:  # noqa: BLE001
        try:
            from hyperspy.misc.elements import elements as elements_db
            return elements_db
        except Exception:  # noqa: BLE001
            return None


def _binding_energies(el: str) -> Dict[str, Any]:
    """Bindungsenergien-Dict eines Elements (Subshell -> Info) oder leer."""
    db = _load_elements_db()
    if db is None:
        return {}
    try:
        return db[el]["Atomic_properties"]["Binding_energies"].as_dictionary()
    except Exception:  # noqa: BLE001
        return {}


def edge_positions(elements, only_major: bool = True,
                   e_range: Optional[Tuple[float, float]] = None
                   ) -> List[Tuple[float, str]]:
    """Liste ``(onset_eV, 'El-Subshell')`` fuer die gegebenen Elemente.

    ``only_major``: nur die 'Major'-Kanten (uebersichtlicher).
    ``e_range``: optional auf einen Energiebereich beschraenken.
    """
    out: List[Tuple[float, str]] = []
    for el in elements:
        be = _binding_energies(el)
        for sub, info in be.items():
            if only_major and info.get("relevance") != "Major":
                continue
            e = info.get("onset_energy (eV)")
            if e is None:
                continue
            e = float(e)
            if e_range and not (e_range[0] <= e <= e_range[1]):
                continue
            out.append((e, f"{el}-{sub}"))
    return sorted(out)


def _edge_info(el: str, sub: str) -> Tuple[Optional[float], bool]:
    """(Onset-Energie, ist_Major) fuer eine einzelne Kante El/Subshell."""
    info = _binding_energies(el).get(sub, {})
    onset = info.get("onset_energy (eV)")
    return (float(onset) if onset is not None else None,
            info.get("relevance") == "Major")


def suggest_edges(energy: float, width: float = 20.0, only_major: bool = False,
                  max_results: int = 15) -> List[Dict[str, Any]]:
    """Kandidaten-Kanten nahe einer Energie (fuer den Kanten-Inspektor).

    Nutzt exspys ``get_edges_near_energy`` (Ranking nach Naehe zur Energie) und
    reichert jede gefundene Kante mit Onset-Energie und Major/Minor an.

    ``energy``: Zielenergie in eV (z. B. Mitte einer unerklaerten Stufe).
    ``width``: Suchfenster in eV (energy +/- width/2).
    ``only_major``: nur die spektroskopisch wichtigen Kanten.
    ``max_results``: hoechstens so viele Kandidaten.

    Rueckgabe: Liste von Dicts ``{name, element, subshell, onset, major}``
    nach Naehe sortiert; leer, falls exspy die Funktion nicht bereitstellt.
    """
    try:
        from exspy._misc.eels.tools import get_edges_near_energy
    except Exception:  # noqa: BLE001
        return []
    try:
        names = get_edges_near_energy(
            energy=float(energy), width=float(width),
            only_major=only_major, order="closest")
    except Exception:  # noqa: BLE001
        return []

    out: List[Dict[str, Any]] = []
    for name in names[:max_results]:
        el, _, sub = name.partition("_")
        onset, major = _edge_info(el, sub)
        out.append({
            "name": name.replace("_", "-"),
            "element": el,
            "subshell": sub,
            "onset": onset,
            "major": major,
        })
    return out
