"""Gemeinsame Layout-Helfer fuer die Steuer-Reiter.

``make_split_layout`` packt die (linke) Steuerspalte in eine vertikal
scrollbare Flaeche und setzt sie zusammen mit dem (rechten) Anzeigebereich in
einen **ziehbaren Splitter**: So werden bei vielen Bedienelementen die Buttons
nicht mehr gestaucht (Scrollbar), und die Spaltenbreite laesst sich per Maus
anpassen (z. B. fuer lange Beschriftungen).
"""

from __future__ import annotations

from typing import Any

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QScrollArea, QSplitter, QWidget


def make_split_layout(controls: QWidget, plots: QWidget,
                      init_left: int = 360, min_left: int = 280) -> QSplitter:
    """Steuerspalte (scrollbar) + Anzeige in einen horizontalen Splitter setzen."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(controls)
    scroll.setMinimumWidth(min_left)

    splitter = QSplitter(Qt.Horizontal)
    splitter.addWidget(scroll)
    splitter.addWidget(plots)
    splitter.setStretchFactor(0, 0)   # Steuerspalte behaelt ihre Breite
    splitter.setStretchFactor(1, 1)   # Anzeige waechst mit dem Fenster
    splitter.setChildrenCollapsible(False)
    splitter.setSizes([init_left, 1000])
    return splitter
