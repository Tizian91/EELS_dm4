"""Gemeinsame Kanten-Werkzeuge fuer Quantifizierungs- und Pixel-Inspektor.

- ``element_edge_markers``: Onset-Marker der aktiven Elemente (optional inkl.
  aller Unterkanten).
- ``open_edge_inspector``: Kanten-Inspektor-Dialog (Kandidaten nahe einer
  Energie) mit farbigen Kandidaten-Linien im Plot; optional Uebernahme-Knoepfe.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple

from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def element_edge_markers(elements, all_subshells: bool = False
                         ) -> List[Tuple[float, str]]:
    """Onset-Marker ``(eV, 'El-Subshell')`` der Elemente (leer bei keiner)."""
    from ..core.edges import edge_positions
    if not elements:
        return []
    return edge_positions(elements, only_major=not all_subshells)


def open_edge_inspector(parent: QWidget, canvas: Any, center: float, width: float,
                        on_add: Optional[Callable[[str, bool], None]] = None,
                        warn: Optional[Callable[[str], None]] = None) -> None:
    """Zeigt Kandidaten-Kanten nahe ``center`` und blendet sie im ``canvas`` ein.

    ``on_add(element, fit_only)``: falls gesetzt, bekommt jede Zeile zwei
    Uebernahme-Knoepfe (→ Elemente / → Nur-Fit). Ohne ``on_add`` wird die Liste
    nur zur Identifikation gezeigt. Die Kandidaten erscheinen als rote Linien im
    ``canvas`` (``set_candidate_markers``), solange der Dialog offen ist.
    """
    from ..core.edges import suggest_edges
    cands = suggest_edges(center, width=width, only_major=False)
    if not cands:
        if warn is not None:
            warn(f"Keine Kanten-Kandidaten nahe {center:.0f} eV gefunden "
                 "(exspy-Datenbank nicht verfuegbar?).")
        return

    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Kanten-Inspektor: ~{center:.0f} eV")
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel(
        f"Kandidaten nahe {center:.0f} eV (±{width/2:.0f} eV), nach Naehe "
        "sortiert. Rote Linien im Spektrum zeigen die Lage."))
    for c in cands:
        row = QHBoxLayout()
        onset = f"{c['onset']:.0f} eV" if c["onset"] is not None else "? eV"
        tag = "Major" if c["major"] else "minor"
        lbl = QLabel(f"{c['name']}   ({onset}, {tag})")
        lbl.setMinimumWidth(170)
        row.addWidget(lbl, 1)
        if on_add is not None:
            b1 = QPushButton("→ Elemente")
            b1.clicked.connect(lambda _, el=c["element"]: on_add(el, False))
            b2 = QPushButton("→ Nur-Fit")
            b2.clicked.connect(lambda _, el=c["element"]: on_add(el, True))
            row.addWidget(b1)
            row.addWidget(b2)
        w = QWidget()
        w.setLayout(row)
        lay.addWidget(w)
    btn_close = QPushButton("Schliessen")
    btn_close.clicked.connect(dlg.accept)
    lay.addWidget(btn_close)

    cand_edges = [(c["onset"], c["name"]) for c in cands if c["onset"] is not None]
    canvas.set_candidate_markers(cand_edges, True)
    try:
        dlg.exec_()
    finally:
        canvas.set_candidate_markers([], False)
