"""In Qt eingebettete matplotlib-Canvases fuer Spektren und Maps.

- :class:`SpectrumCanvas` zeigt ein 1D-EELS-Spektrum und erlaubt die Auswahl
  eines Energiebereichs per Maus (SpanSelector), z. B. fuer den ZLP-Bereich.
- :class:`ImageCanvas` zeigt eine 2D-Map (Dicke, Plasmonenergie, at%-Karte)
  mit Colorbar.

Beide besitzen die matplotlib-Navigationsleiste, ueber die sich Bilder per
Klick exportieren lassen; zusaetzlich gibt es :meth:`save_figure`.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, Tuple

import numpy as np
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)
from matplotlib.figure import Figure
from matplotlib.widgets import RectangleSelector, SpanSelector
from PyQt5.QtWidgets import QScrollArea, QVBoxLayout, QWidget


class _CanvasBase(QWidget):
    """Gemeinsame Basis: Figure + Canvas + Navigationsleiste."""

    def __init__(self, parent: Optional[QWidget] = None,
                 constrained: bool = False) -> None:
        super().__init__(parent)
        self.figure = Figure(figsize=(5, 3.2))
        # constrained_layout platziert (auch gemeinsame) Colorbars korrekt;
        # tight_layout kommt damit nicht zurecht (Colorbar ueberlappt).
        self.figure.set_layout_engine("constrained" if constrained else "tight")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        # Universeller Zugang zum Figuren-Editor fuer JEDEN Graphen (nicht nur
        # dort, wo ein eigener "Bearbeiten & Export"-Knopf sitzt). Lazy-Import,
        # da figure_editor -> figure_render -> mpl_canvas importiert (Zyklus).
        self.toolbar.addSeparator()
        act_edit = self.toolbar.addAction("Figur-Editor …", self._open_figure_editor)
        act_edit.setToolTip(
            "Bearbeiten & Export im Figuren-Editor (Groesse, Schrift, "
            "Titel/Achsen, Farbskala, Limits; Export als PNG/PDF/SVG).")
        act_csv = self.toolbar.addAction("Daten (CSV) …", self._export_csv)
        act_csv.setToolTip(
            "Die Zahlenwerte des angezeigten Graphen als Tabelle (CSV) speichern: "
            "Spektren als Energie + je Kurve eine Spalte, Karten als x, y, Wert.")
        self._last_spec: Optional[dict] = None  # Beschreibung des aktuellen Plots
        self._build_layout()

    def current_spec(self) -> Optional[dict]:
        """Beschreibung des aktuell gezeigten Plots (fuer den Figuren-Editor)."""
        return self._last_spec

    def _open_figure_editor(self) -> None:
        """Oeffnet den Figuren-Editor mit dem aktuell gezeigten Plot."""
        from .figure_editor import open_figure_editor
        open_figure_editor(self, self)

    def _export_csv(self) -> None:
        """Daten des aktuell gezeigten Graphen als CSV speichern."""
        import os
        from PyQt5.QtWidgets import QFileDialog, QMessageBox
        from ..core.export import write_spec_csv
        from . import settings
        spec = self.current_spec()
        if not spec:
            QMessageBox.information(self, "Hinweis", "Es wird gerade kein Graph angezeigt.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Graph-Daten als CSV speichern",
            os.path.join(settings.last_dir("export"), "graph_daten.csv"), "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        try:
            written = write_spec_csv(spec, path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Hinweis", f"CSV-Export fehlgeschlagen:\n{exc}")
            return
        QMessageBox.information(self, "CSV gespeichert", "\n".join(written))

    def _build_layout(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)

    def save_figure(self, path: str, dpi: int = 300) -> None:
        """Exportiert die aktuelle Figur (PNG/PDF/SVG je nach Endung)."""
        self.figure.savefig(path, dpi=dpi, bbox_inches="tight")

    def clear(self) -> None:
        self.figure.clear()
        self.canvas.draw_idle()


def _collapse_to_1d(signal: Any) -> Tuple[np.ndarray, np.ndarray, str, str]:
    """Reduziert ein (ggf. mehrdimensionales) Signal auf x/y zum Plotten.

    Navigationsdimensionen werden aufsummiert, sodass auch ein Spektrumbild
    als ein integriertes Spektrum dargestellt werden kann.
    """
    sig = signal
    nav_dim = signal.axes_manager.navigation_dimension
    if nav_dim > 0:
        sig = signal.sum(signal.axes_manager.navigation_axes)

    axis = sig.axes_manager.signal_axes[0]
    x = np.asarray(axis.axis)
    y = np.asarray(sig.data).ravel()
    xlabel = f"{axis.name or 'Energy loss'} ({axis.units or 'eV'})"
    title = signal.metadata.General.title or ""
    return x, y, xlabel, title


def _staggered_label_y(energies, span: float, min_frac: float = 0.025,
                       top: float = 0.98, step: float = 0.2,
                       levels: int = 3) -> list:
    """Hoehe (Achsenanteil) der Marker-Beschriftungen: liegen Kanten naeher als
    ``min_frac`` der sichtbaren Breite beieinander, wird die naechste
    Beschriftung eine Stufe tiefer gesetzt (zyklisch, ``levels`` Stufen) -
    sonst ueberdecken sich z. B. Mo-M5/Mo-M4/S-L1 (227-229 eV)."""
    out, prev, level = [], None, 0
    gap = max(float(span), 1e-9) * min_frac
    for e in energies:
        if prev is not None and float(e) - prev < gap:
            level = (level + 1) % levels
        else:
            level = 0
        out.append(top - level * step)
        prev = float(e)
    return out


class SpectrumCanvas(_CanvasBase):
    """Spektrum-Anzeige mit optionalem Energiebereichs-Selektor."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ax = self.figure.add_subplot(111)
        self._span: Optional[SpanSelector] = None
        self._span_range: Optional[Tuple[float, float]] = None
        self._on_span_changed: Optional[Callable[[float, float], None]] = None
        self._highlight = None
        # Mehrfach-Span (mehrere Fit-Bereiche)
        self._mspan: Optional[SpanSelector] = None
        self._multi_ranges: list = []
        self._multi_patches: list = []
        self._on_multi_change: Optional[Callable[[list], None]] = None
        # Kantenpositionen (aktive Elemente)
        self._edges: list = []
        self._show_edges: bool = False
        self._edge_artists: list = []
        # Kandidaten-Kanten (Kanten-Inspektor, eigene Farbe/Ebene)
        self._cand_edges: list = []
        self._show_cand: bool = False
        self._cand_artists: list = []

    def clear(self) -> None:
        """Achse leeren (feste Achse beibehalten)."""
        self.ax.clear()
        self._highlight = None
        self._span_range = None
        self.clear_ranges(notify=False)
        self.canvas.draw_idle()

    # -- Plotten ------------------------------------------------------
    def plot_signal(self, signal: Any, logy: bool = False,
                    label: Optional[str] = None) -> None:
        x, y, xlabel, title = _collapse_to_1d(signal)
        self._plot_xy(x, y, xlabel, title, logy, label)

    def plot_xy_multi(self, series, xlabel: str = "", ylabel: str = "Wert",
                      markers: bool = True) -> None:
        """Mehrere Kurven ``(x, y, label)`` ueberlagert (z. B. Linienprofile)."""
        self.ax.clear()
        self._highlight = None
        self._last_spec = {"kind": "spectrum", "xlabel": xlabel, "ylabel": ylabel,
                           "logy": False, "markers": bool(markers),
                           "series": [(np.asarray(x), np.asarray(y), lbl)
                                      for x, y, lbl in series]}
        for x, y, label in series:
            if markers:
                self.ax.plot(x, y, lw=1.1, marker=".", ms=3, label=label)
            else:
                self.ax.plot(x, y, lw=0.9, label=label)
        self.ax.set_xlabel(xlabel)
        self.ax.set_ylabel(ylabel)
        if any(s[2] for s in series):
            self.ax.legend(fontsize=8)
        self._edge_artists = []
        self._cand_artists = []
        self._refresh_edges()
        self._refresh_candidates()
        self.canvas.draw_idle()

    def plot_compare(self, signals_labels, linestyles=None) -> None:
        """Mehrere Spektren ueberlagert: ``signals_labels`` = Liste (signal, label).

        ``linestyles``: optional je Kurve ('-', '--', ...); landet in der Spec
        und ist damit Startwert im Figuren-Editor (z. B. Untergrund gestrichelt).
        """
        self.ax.clear()
        self._highlight = None
        xlabel = "Energy loss (eV)"
        series = []
        lss = list(linestyles or [])
        for i, (sig, lbl) in enumerate(signals_labels):
            x, y, xlabel, _ = _collapse_to_1d(sig)
            ls = lss[i] if i < len(lss) and lss[i] else "-"
            self.ax.plot(x, y, lw=0.9, label=lbl, linestyle=ls)
            series.append((x, y, lbl))
        self._last_spec = {"kind": "spectrum", "xlabel": xlabel,
                           "ylabel": "Intensitaet (a.u.)", "logy": False,
                           "markers": False, "series": series}
        if any(lss):
            self._last_spec["linestyles"] = [
                (lss[i] if i < len(lss) and lss[i] else "-")
                for i in range(len(series))]
        self.ax.set_xlabel(xlabel)
        self.ax.set_ylabel("Intensitaet (a.u.)")
        self.ax.legend(fontsize=8)
        if self._span is not None:
            self._install_span(self._on_span_changed)  # nach ax.clear neu binden
        self._edge_artists = []
        self._cand_artists = []
        self._refresh_edges()
        self._refresh_candidates()
        self.canvas.draw_idle()

    def _plot_xy(self, x, y, xlabel, title, logy, label) -> None:
        self.ax.clear()
        self._highlight = None
        self._last_spec = {"kind": "spectrum", "xlabel": xlabel,
                           "ylabel": "Intensitaet (a.u.)", "logy": logy,
                           "markers": False, "title": title,
                           "series": [(np.asarray(x), np.asarray(y), label or "")]}
        self.ax.plot(x, y, lw=0.9, label=label)
        self.ax.set_xlabel(xlabel)
        self.ax.set_ylabel("Intensitaet (a.u.)")
        if title:
            self.ax.set_title(title, fontsize=9)
        if logy:
            self.ax.set_yscale("log")
        if label:
            self.ax.legend(fontsize=8)
        self._xlim = (float(np.min(x)), float(np.max(x)))
        if self._span_range is not None:
            self._draw_highlight(*self._span_range)
        if self._span is not None:
            # SpanSelector neu an die aktuelle Achse binden
            self._install_span(self._on_span_changed)
        self._edge_artists = []
        self._cand_artists = []
        self._refresh_edges()
        self._refresh_candidates()
        self.canvas.draw_idle()

    def autoscale_y_visible(self) -> None:
        """y-Achse auf die Kurven im sichtbaren x-Fenster skalieren.

        Nach einem x-Zoom (z. B. auf eine Kante fuer ELNES) wuerde sonst der
        Bereich ausserhalb (etwa ~70 eV) die y-Skala bestimmen und die Kante
        flach druecken. Kanten-Marker (Achsenkoordinaten) werden ignoriert.
        """
        ax = self.ax
        lo, hi = sorted(ax.get_xlim())
        ys = []
        for line in ax.get_lines():
            if line.get_transform() is not ax.transData:
                continue
            x = np.asarray(line.get_xdata(), dtype=float)
            y = np.asarray(line.get_ydata(), dtype=float)
            if x.shape != y.shape:
                continue
            m = (x >= lo) & (x <= hi) & np.isfinite(y)
            if m.any():
                ys.append(y[m])
        if not ys:
            return
        y = np.concatenate(ys)
        ymin, ymax = float(y.min()), float(y.max())
        pad = 0.05 * (ymax - ymin or abs(ymax) or 1.0)
        ax.set_ylim(ymin - pad, ymax + pad)
        self.canvas.draw_idle()

    # -- Bereichsauswahl ---------------------------------------------
    def enable_span(self, callback: Callable[[float, float], None]) -> None:
        """Aktiviert die Maus-Auswahl eines Energiebereichs."""
        self._on_span_changed = callback
        self._install_span(callback)

    def set_span_active(self, active: bool) -> None:
        """Span-Auswahl an-/ausschalten, ohne sie zu entfernen."""
        if self._span is not None:
            try:
                self._span.set_active(bool(active))
            except Exception:  # noqa: BLE001
                self._span.active = bool(active)

    def _install_span(self, callback) -> None:
        def _on_select(vmin: float, vmax: float) -> None:
            if vmax - vmin <= 0:
                return
            self._span_range = (vmin, vmax)
            self._draw_highlight(vmin, vmax)
            self.canvas.draw_idle()
            if callback is not None:
                callback(vmin, vmax)

        self._span = SpanSelector(
            self.ax,
            _on_select,
            "horizontal",
            useblit=True,
            props=dict(alpha=0.25, facecolor="tab:orange"),
            interactive=True,
            drag_from_anywhere=True,
        )

    def set_span(self, vmin: float, vmax: float, notify: bool = False) -> None:
        """Setzt den Bereich programmatisch (z. B. aus Eingabefeldern)."""
        self._span_range = (vmin, vmax)
        self._draw_highlight(vmin, vmax)
        self.canvas.draw_idle()
        if notify and self._on_span_changed is not None:
            self._on_span_changed(vmin, vmax)

    def get_span(self) -> Optional[Tuple[float, float]]:
        return self._span_range

    def _draw_highlight(self, vmin: float, vmax: float) -> None:
        if self._highlight is not None:
            try:
                self._highlight.remove()
            except (ValueError, AttributeError):
                pass
        self._highlight = self.ax.axvspan(vmin, vmax, color="tab:orange", alpha=0.15)

    # -- Mehrfach-Bereichsauswahl (Fit-Bereiche) ---------------------
    def enable_multispan(self, on_change: Callable[[list], None]) -> None:
        """Aktiviert das Aufziehen mehrerer Bereiche mit der Maus.

        Jedes Aufziehen fuegt einen Bereich hinzu; ``on_change`` bekommt die
        aktuelle Liste ``[[a, b], ...]``.
        """
        self._on_multi_change = on_change

        def _on_select(vmin: float, vmax: float) -> None:
            if vmax - vmin <= 0:
                return
            self.add_range(vmin, vmax)
            if self._on_multi_change is not None:
                self._on_multi_change(self.get_ranges())

        self._mspan = SpanSelector(
            self.ax, _on_select, "horizontal", useblit=True,
            props=dict(alpha=0.2, facecolor="tab:green"),
        )

    def add_range(self, vmin: float, vmax: float) -> None:
        self._multi_ranges.append((vmin, vmax))
        patch = self.ax.axvspan(vmin, vmax, color="tab:green", alpha=0.18)
        self._multi_patches.append(patch)
        self.canvas.draw_idle()

    def set_ranges(self, ranges: list) -> None:
        """Setzt die angezeigten Bereiche (z. B. aus dem Textfeld)."""
        self.clear_ranges(notify=False)
        for a, b in ranges:
            self.add_range(a, b)

    def clear_ranges(self, notify: bool = True) -> None:
        for patch in self._multi_patches:
            try:
                patch.remove()
            except Exception:  # noqa: BLE001 - Patch ggf. schon entfernt (ax.clear)
                pass
        self._multi_patches = []
        self._multi_ranges = []
        self.canvas.draw_idle()
        if notify and self._on_multi_change is not None:
            self._on_multi_change([])

    def get_ranges(self) -> list:
        return [[float(a), float(b)] for a, b in self._multi_ranges]

    # -- Kantenpositionen --------------------------------------------
    def current_spec(self) -> Optional[dict]:
        """Spec + die aktuell gezeigten Kanten-Marker (fuer den Figuren-Editor).

        Die Marker liegen bereits als ``self._edges`` vor (aus ``set_edge_
        markers``) - sie werden hier einfach durchgereicht, ohne Modell/Elemente
        neu herleiten zu muessen. Rueckgabe ist eine Kopie (mutiert die Spec nicht).
        """
        spec = self._last_spec
        if spec and spec.get("kind") == "spectrum":
            spec = dict(spec)
            spec["edges"] = list(self._edges or [])
            spec["show_edges"] = bool(self._show_edges)
        return spec

    def set_edge_markers(self, edges: list, show: bool) -> None:
        """``edges`` = Liste ``(energie_eV, label)``; ``show`` schaltet an/aus."""
        self._edges = edges or []
        self._show_edges = bool(show)
        self._refresh_edges()

    def _refresh_edges(self) -> None:
        for art in self._edge_artists:
            try:
                art.remove()
            except Exception:  # noqa: BLE001
                pass
        self._edge_artists = []
        if self._show_edges and self._edges:
            x0, x1 = self.ax.get_xlim()
            lo, hi = min(x0, x1), max(x0, x1)
            visible = sorted((float(e), lbl) for e, lbl in self._edges
                             if lo <= float(e) <= hi)
            for energy, label, y in zip(
                    [v[0] for v in visible], [v[1] for v in visible],
                    _staggered_label_y([v[0] for v in visible], hi - lo)):
                ln = self.ax.axvline(energy, color="0.4", lw=0.8, ls="--", alpha=0.7)
                txt = self.ax.text(energy, y, f" {label}", rotation=90,
                                   va="top", ha="left", fontsize=7, color="0.3",
                                   transform=self.ax.get_xaxis_transform())
                self._edge_artists += [ln, txt]
        self.canvas.draw_idle()

    def set_candidate_markers(self, edges: list, show: bool) -> None:
        """Kandidaten-Kanten (Kanten-Inspektor) als eigene, farbige Ebene.

        ``edges`` = Liste ``(energie_eV, label)``. Unabhaengig von den
        Element-Markern - so sieht man beim Erkunden, wo die vorgeschlagenen
        Kanten relativ zum Signal liegen.
        """
        self._cand_edges = edges or []
        self._show_cand = bool(show)
        self._refresh_candidates()

    def _refresh_candidates(self) -> None:
        for art in self._cand_artists:
            try:
                art.remove()
            except Exception:  # noqa: BLE001
                pass
        self._cand_artists = []
        if self._show_cand and self._cand_edges:
            x0, x1 = self.ax.get_xlim()
            for energy, label in self._cand_edges:
                if not (min(x0, x1) <= energy <= max(x0, x1)):
                    continue
                ln = self.ax.axvline(energy, color="tab:red", lw=1.0, ls=":",
                                     alpha=0.85)
                txt = self.ax.text(energy, 0.02, f" {label}", rotation=90,
                                   va="bottom", ha="left", fontsize=7,
                                   color="tab:red",
                                   transform=self.ax.get_xaxis_transform())
                self._cand_artists += [ln, txt]
        self.canvas.draw_idle()


def _nice_length(target: float) -> float:
    """Runde Laenge (1/2/5 x 10^n) nahe ``target`` fuer den Massstabsbalken."""
    if target <= 0:
        return 1.0
    exp = np.floor(np.log10(target))
    base = target / (10 ** exp)
    nice = 1 if base < 1.5 else (2 if base < 3.5 else (5 if base < 7.5 else 10))
    return nice * (10 ** exp)


def _draw_scalebar(ax, shape, scale: float, units: str,
                   origin: str = "lower") -> None:
    """Zeichnet einen Massstabsbalken unten links in ``ax`` (origin-bewusst)."""
    rows, cols = shape
    target = cols * scale * 0.25
    nice = _nice_length(target)
    length_px = nice / scale if scale else 0
    if length_px <= 0 or length_px > cols:
        return
    x0 = cols * 0.05
    # "Unten" haengt vom origin ab: bei 'upper' ist die grosse Zeile unten.
    if origin == "upper":
        y0, ty = rows * 0.93, rows * 0.89
    else:
        y0, ty = rows * 0.06, rows * 0.10
    ax.plot([x0, x0 + length_px], [y0, y0], color="white", lw=3,
            solid_capstyle="butt", path_effects=None)
    label = f"{nice:g} {units}"
    ax.text(x0 + length_px / 2, ty, label, color="white",
            ha="center", va="center", fontsize=8,
            bbox=dict(boxstyle="round,pad=0.1", fc="black", ec="none", alpha=0.4))


def _draw_overlay(ax, overlay, origin: str):
    """Halbtransparente Karte in ein Bild einbetten (z. B. Komposition im Survey).

    ``overlay``: ``{data (2D), extent (left,right,bottom,top), cmap, alpha,
    clip_percentile, vmin, vmax}``. Wird an der ``extent``-Position ueber das
    Bild gelegt. Sind ``vmin``/``vmax`` gesetzt, werden sie genau so verwendet
    (z. B. um denselben Farbbalken wie im Karten-Reiter zu erzeugen); sonst wird
    aus ``clip_percentile`` auf den Overlay-Daten skaliert.

    Rueckgabe: das ``imshow``-Mappable (fuer eine Colorbar) oder ``None``.
    """
    if not overlay:
        return None
    od = np.asarray(overlay["data"], dtype=float)
    lo, hi = overlay.get("vmin"), overlay.get("vmax")
    if lo is None and hi is None:
        lo, hi = _scale_limits(od, overlay.get("clip_percentile"))
    # Achsengrenzen des Basisbilds sichern - imshow des Overlays wuerde sie sonst
    # auf die (kleinere) Overlay-Extent zuruecksetzen.
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    im = ax.imshow(od, extent=overlay["extent"], origin=origin,
                   cmap=overlay.get("cmap", "viridis"),
                   alpha=float(overlay.get("alpha", 0.6)),
                   vmin=lo, vmax=hi, zorder=5)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    return im


def _draw_boxes(ax, boxes) -> None:
    """Overlay-Rechtecke (z. B. EELS-SI-Bereich) in Datenkoordinaten zeichnen.

    ``boxes``: Liste ``{x, y, w, h, color(0..1 rgb), label}``. Koordinaten sind
    Bildpixel (row/col); funktioniert fuer origin 'lower' UND 'upper', da imshow
    die Zeile linear auf y abbildet.
    """
    from matplotlib.patches import Rectangle
    for b in boxes or []:
        col = b.get("color") or (0.0, 0.9, 0.0)
        x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        ax.add_patch(Rectangle((x, y), w, h, facecolor=col, alpha=0.15,
                               edgecolor="none"))
        ax.add_patch(Rectangle((x, y), w, h, fill=False, edgecolor=col, lw=1.6))
        if b.get("label"):
            ax.annotate(b["label"], (x, y), xytext=(2, 2),
                        textcoords="offset points", color=col, fontsize=7,
                        va="bottom", ha="left")


def _scale_limits(values: np.ndarray, clip_percentile) -> tuple:
    """vmin/vmax aus endlichen Werten, optional per Perzentil geklippt."""
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return None, None
    if clip_percentile:
        lo, hi = clip_percentile
        return float(np.percentile(finite, lo)), float(np.percentile(finite, hi))
    return float(finite.min()), float(finite.max())


def save_map_image(path: str, data, cmap: str = "viridis",
                   colorbar_label: str = "", vmin=None, vmax=None,
                   scalebar=None, title=None, dpi: int = 300, figsize=None,
                   title_fontsize: float = 11, label_fontsize: float = 10,
                   tick_fontsize: float = 9) -> None:
    """Rendert eine einzelne Karte mit den gegebenen Einstellungen in eine Datei.

    ``figsize``: (Breite, Hoehe) in Zoll. Schriftgroessen in pt.
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    data = np.asarray(data, dtype=float)
    fig = Figure(figsize=figsize or (4, 3.2))
    fig.set_layout_engine("constrained")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    im = ax.imshow(data, cmap=cmap, origin="upper", vmin=vmin, vmax=vmax)
    if title:
        ax.set_title(str(title), fontsize=title_fontsize)
    ax.set_xticks([])
    ax.set_yticks([])
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    if colorbar_label:
        cbar.set_label(colorbar_label, fontsize=label_fontsize)
    cbar.ax.tick_params(labelsize=tick_fontsize)
    if scalebar:
        _draw_scalebar(ax, data.shape, scalebar["scale"], scalebar["units"],
                       origin="upper")
    fig.savefig(path, dpi=dpi, bbox_inches="tight")


class MultiMapCanvas(_CanvasBase):
    """Zeigt mehrere 2D-Karten (ein Subplot je Karte), scrollbar."""

    # Mindestgroesse je Karte (px), damit sie bei vielen Elementen lesbar bleibt.
    _MIN_W = 300
    _MIN_H = 260

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, constrained=True)

    def _build_layout(self) -> None:
        # Canvas in eine Scroll-Flaeche legen: bei vielen Karten erscheinen
        # Scrollbalken, statt die Karten winzig zu quetschen.
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self.canvas)
        layout.addWidget(self._scroll)

    def _apply_grid_size(self, rows: int, cols: int) -> None:
        """Mindestgroesse des Canvas an das Raster koppeln (-> Scrollbalken)."""
        self.canvas.setMinimumSize(int(cols * self._MIN_W), int(rows * self._MIN_H))

    def plot_maps(self, maps: dict, cmap: str = "viridis",
                  colorbar_label: str = "", ncols: Optional[int] = None,
                  shared_scale: bool = False, clip_percentile=None,
                  mask=None, scalebar=None, zero_floor: bool = False,
                  origin: str = "upper", overlay_boxes=None,
                  overlay_image=None, spec_extra: Optional[dict] = None,
                  fixed_limits=None, own_scale: Optional[dict] = None) -> None:
        """``maps``: Dict ``name -> Signal2D`` (oder 2D-ndarray).

        ``own_scale``: ``{name: Farbbalken-Beschriftung}`` fuer Karten mit
        anderer Groesse (z. B. eine mitgezeigte Dickenkarte): eigene Farbskala
        und eigener Farbbalken, unabhaengig von gemeinsamer/fester Skala.

        ``fixed_limits``: ``(vmin, vmax)`` -> feste Farbskala fuer ALLE Karten
        (z. B. zwei Proben mit identischer Skala vergleichen); hat Vorrang vor
        Perzentil/Nullpunkt/gemeinsamer Skala. Landet in der Spec.

        ``spec_extra``: zusaetzliche Eintraege fuer ``current_spec()`` (z. B.
        ``thickness_norm`` - damit das Uebersichtsbild-Overlay dieselbe
        Dicken-Normierung anwenden kann). Beeinflusst das Zeichnen nicht.

        ``ncols``: Spaltenzahl. None -> automatisch (max 3). 1 -> untereinander.
        ``shared_scale``: gemeinsames vmin/vmax + eine Colorbar (vergleichbar).
        ``clip_percentile``: (lo, hi), z. B. (2, 98) -> robuster Kontrast.
        ``mask``: 2D-Bool-Array; wo False -> Pixel ausblenden (transparent).
        ``scalebar``: dict ``{'scale': float, 'units': str}`` -> Massstabsbalken.
        ``zero_floor``: True -> vmin auf 0 setzen (negative Pixel = dunkelster
        Wert). Aendert nur die Darstellung, nicht die Daten.
        """
        self.figure.clear()
        n = len(maps)
        if n == 0:
            self.canvas.draw_idle()
            return

        raw = {name: np.asarray(sig.data if hasattr(sig, "data") else sig,
                                dtype=float).copy() for name, sig in maps.items()}
        self._last_spec = {
            "kind": "maps", "maps": raw, "colorbar_label": colorbar_label,
            "shared_scale": shared_scale, "clip_percentile": clip_percentile,
            "mask": mask, "scalebar": scalebar, "zero_floor": zero_floor,
            "cmap": cmap, "ncols": ncols,
            "origin": origin, "overlay_boxes": overlay_boxes,
            "overlay_image": overlay_image,
            "fixed_limits": (tuple(fixed_limits) if fixed_limits else None),
            "own_scale": dict(own_scale or {}),
        }
        if spec_extra:
            self._last_spec.update(spec_extra)
        own = dict(own_scale or {})
        arrays = {}
        for name, data in raw.items():
            data = data.copy()
            if mask is not None and mask.shape == data.shape:
                data[~mask] = np.nan
            arrays[name] = data

        vmin = vmax = None
        shared_vals = [a.ravel() for k, a in arrays.items() if k not in own]
        if shared_scale and shared_vals:
            allvals = np.concatenate(shared_vals)
            vmin, vmax = _scale_limits(allvals, clip_percentile)
            if zero_floor and vmin is not None:
                vmin = 0.0

        cols = ncols if ncols else min(3, n)
        rows = int(np.ceil(n / cols))
        self._apply_grid_size(rows, cols)
        # Hat das Overlay einen eigenen Farbbalken (Farbskala aus dem Karten-
        # Reiter)? Dann NICHT zusaetzlich den Basisbild-Farbbalken zeichnen -
        # der Overlay-Farbbalken ersetzt ihn.
        overlay_cbar = bool(overlay_image and overlay_image.get("colorbar"))
        axes, im, ov_im, ov_ax = [], None, None, None
        for i, (name, data) in enumerate(arrays.items(), start=1):
            ax = self.figure.add_subplot(rows, cols, i)
            if name in own:
                lo, hi = _scale_limits(data, clip_percentile)
            elif fixed_limits:
                lo, hi = fixed_limits
            elif shared_scale:
                lo, hi = vmin, vmax
            else:
                lo, hi = _scale_limits(data, clip_percentile)
                if zero_floor and lo is not None:
                    lo = 0.0
            im = ax.imshow(data, cmap=cmap, origin=origin, vmin=lo, vmax=hi)
            ax.set_title(str(name), fontsize=9)
            ax.set_xticks([])
            ax.set_yticks([])
            if scalebar:
                _draw_scalebar(ax, data.shape, scalebar["scale"],
                               scalebar["units"], origin=origin)
            _im = _draw_overlay(ax, overlay_image, origin)
            if _im is not None:
                ov_im, ov_ax = _im, ax
            _draw_boxes(ax, overlay_boxes)
            if name in own:
                if not overlay_cbar:
                    cbar = self.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
                    if own[name]:
                        cbar.set_label(own[name], fontsize=8)
                continue
            axes.append(ax)
            shared_im = im
            if not shared_scale and not overlay_cbar:
                cbar = self.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
                if colorbar_label:
                    cbar.set_label(colorbar_label, fontsize=8)

        if shared_scale and axes and not overlay_cbar:
            cbar = self.figure.colorbar(shared_im, ax=axes, fraction=0.046, pad=0.04)
            if colorbar_label:
                cbar.set_label(colorbar_label, fontsize=8)

        if overlay_cbar and ov_im is not None:
            cbar = self.figure.colorbar(ov_im, ax=ov_ax, fraction=0.046, pad=0.04)
            lbl = overlay_image.get("colorbar_label", "")
            if lbl:
                cbar.set_label(lbl, fontsize=8)
        self.canvas.draw_idle()

    def plot_rgb(self, channels: dict, clip_percentile=None,
                 mask=None, scalebar=None, zero_floor: bool = False,
                 origin: str = "upper") -> None:
        """RGB-Komposit aus bis zu 3 Karten.

        ``channels``: dict mit Schluesseln 'R','G','B' -> (name, 2D-array) oder None.
        Jeder Kanal wird einzeln auf 0..1 normiert.
        """
        self.figure.clear()
        self._apply_grid_size(1, 1)
        self._last_spec = {
            "kind": "rgb", "channels": channels, "clip_percentile": clip_percentile,
            "mask": mask, "scalebar": scalebar, "zero_floor": zero_floor,
            "origin": origin,
        }
        ax = self.figure.add_subplot(111)

        shape = None
        for v in channels.values():
            if v is not None:
                shape = np.asarray(v[1]).shape
                break
        if shape is None:
            self.canvas.draw_idle()
            return

        rgb = np.zeros(shape + (3,), dtype=float)
        legend = []
        for idx, key in enumerate(("R", "G", "B")):
            entry = channels.get(key)
            if entry is None:
                continue
            name, arr = entry
            a = np.asarray(arr, dtype=float).copy()
            if mask is not None and mask.shape == a.shape:
                a[~mask] = np.nan
            lo, hi = _scale_limits(a, clip_percentile)
            if zero_floor and lo is not None:
                lo = 0.0
            if hi is None or lo is None or hi <= lo:
                norm = np.zeros_like(a)
            else:
                norm = np.clip((a - lo) / (hi - lo), 0, 1)
            norm[~np.isfinite(norm)] = 0
            rgb[..., idx] = norm
            legend.append(f"{key}={name}")

        ax.imshow(rgb, origin=origin)
        ax.set_title("RGB-Komposit:  " + "   ".join(legend), fontsize=9)
        ax.set_xticks([])
        ax.set_yticks([])
        if scalebar:
            _draw_scalebar(ax, shape, scalebar["scale"], scalebar["units"],
                           origin=origin)
        self.canvas.draw_idle()


class ImageCanvas(_CanvasBase):
    """Anzeige einer 2D-Map mit Colorbar, optional als anklickbarer Navigator."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ax = self.figure.add_subplot(111)
        self._cbar = None
        self._click_cb: Optional[Callable[[int, int], None]] = None
        self._marker = None
        self._line_cb: Optional[Callable[[float, float, float, float], None]] = None
        self._line_pts: list = []
        self._rect_cb: Optional[Callable[[float, float, float, float], None]] = None
        self._rect_selector = None
        self._rect_active = False
        self._boxes: list = []         # dauerhaft gezeigte ROIs (s. set_boxes)
        self._box_artists: list = []
        self.canvas.mpl_connect("button_press_event", self._on_click)

    def plot_map(self, signal: Any, cmap: str = "viridis",
                 title: Optional[str] = None,
                 colorbar_label: str = "", origin: str = "upper") -> None:
        """Stellt ein 2D-Signal (oder ein 2D-ndarray) als Bild dar."""
        data = signal.data if hasattr(signal, "data") else np.asarray(signal)
        data = np.asarray(data)
        if data.ndim != 2:
            raise ValueError(f"Erwarte 2D-Daten, erhalten {data.ndim}D.")

        self.figure.clear()
        self.ax = self.figure.add_subplot(111)
        self._marker = None
        self._line_pts = []
        if title is None and hasattr(signal, "metadata"):
            _t = getattr(signal.metadata.General, "title", "") or None
        else:
            _t = title
        self._last_spec = {"kind": "maps", "maps": {(_t or "Karte"): data.copy()},
                           "colorbar_label": colorbar_label, "shared_scale": False,
                           "clip_percentile": None, "mask": None, "scalebar": None,
                           "zero_floor": False, "cmap": cmap, "ncols": 1,
                           "origin": origin}
        im = self.ax.imshow(data, cmap=cmap, origin=origin)
        self._cbar = self.figure.colorbar(im, ax=self.ax, fraction=0.046, pad=0.04)
        if colorbar_label:
            self._cbar.set_label(colorbar_label)

        if title is None and hasattr(signal, "metadata"):
            title = getattr(signal.metadata.General, "title", "") or None
        if title:
            self.ax.set_title(title, fontsize=9)
        self.ax.set_xlabel("x (px)")
        self.ax.set_ylabel("y (px)")
        if self._rect_cb is not None:
            self.enable_rect_selection(self._rect_cb)  # nach ax-Neuaufbau neu binden
        self._box_artists = []
        self._draw_boxes()
        self.canvas.draw_idle()

    # -- benannte Rechtecke (ROIs) -------------------------------------
    def set_boxes(self, boxes: list) -> None:
        """Rechtecke dauerhaft einblenden.

        ``boxes``: Liste ``{x0, y0, x1, y1 (inklusive Pixel), color, label,
        selected, drop}``. ``drop`` (optional): Bool-Array im Bildgitter,
        True = Pixel der ROI, die NICHT gemittelt werden (Ausschluss/t/λ-
        Fenster) -> magenta eingefaerbt. Ersetzt die bisherigen; bleibt nach
        ``plot_map`` erhalten.
        """
        self._boxes = list(boxes or [])
        self._draw_boxes()
        self.canvas.draw_idle()

    def _draw_boxes(self) -> None:
        from matplotlib.patches import Rectangle
        for a in self._box_artists:
            try:
                a.remove()
            except (ValueError, AttributeError):
                pass
        self._box_artists = []
        if not self.ax.images:
            return
        for b in self._boxes:
            x, y = b["x0"] - 0.5, b["y0"] - 0.5
            w, h = b["x1"] - b["x0"] + 1, b["y1"] - b["y0"] + 1
            col = b.get("color") or "tab:red"
            sel = bool(b.get("selected"))
            if sel:
                self._box_artists.append(self.ax.add_patch(Rectangle(
                    (x, y), w, h, facecolor=col, alpha=0.18, edgecolor="none")))
            drop = b.get("drop")
            if drop is not None and np.any(drop):
                from matplotlib.colors import ListedColormap
                img = self.ax.images[0]
                if np.shape(drop) == np.shape(img.get_array())[:2]:
                    over = np.ma.masked_where(~np.asarray(drop, dtype=bool),
                                              np.ones(np.shape(drop)))
                    self._box_artists.append(self.ax.imshow(
                        over, cmap=ListedColormap(["#ff00ff"]), alpha=0.55,
                        extent=img.get_extent(), origin=img.origin,
                        interpolation="nearest", zorder=3, vmin=0, vmax=1))
            self._box_artists.append(self.ax.add_patch(Rectangle(
                (x, y), w, h, fill=False, edgecolor=col,
                lw=2.4 if sel else 1.3, ls="-" if sel else "--")))
            if b.get("label"):
                self._box_artists.append(self.ax.annotate(
                    b["label"], (x, y), xytext=(2, 2),
                    textcoords="offset points", va="bottom", color=col,
                    fontsize=8, fontweight="bold" if sel else "normal"))

    # -- Interaktion -------------------------------------------------
    def set_click_callback(self, cb: Optional[Callable[[int, int], None]]) -> None:
        """Callback ``cb(col, row)`` bei Klick auf ein Pixel (Bildkoordinaten)."""
        self._click_cb = cb

    def enable_line_selection(self,
                              cb: Optional[Callable[[float, float, float, float], None]]) -> None:
        """Zwei Klicks ziehen eine Linie; ``cb(x0, y0, x1, y1)`` in Pixelkoord."""
        self._line_cb = cb
        self._line_pts = []

    def enable_rect_selection(self,
                              cb: Optional[Callable[[float, float, float, float], None]]) -> None:
        """Rechteck-Auswahl (ROI); ``cb(x0, y0, x1, y1)`` in Pixelkoordinaten."""
        self._rect_cb = cb

        def onselect(eclick, erelease):
            x0, y0 = eclick.xdata, eclick.ydata
            x1, y1 = erelease.xdata, erelease.ydata
            if None in (x0, y0, x1, y1) or cb is None:
                return
            cb(x0, y0, x1, y1)

        self._rect_selector = RectangleSelector(
            self.ax, onselect, useblit=True, interactive=True, button=[1],
            props=dict(facecolor="tab:orange", alpha=0.2, edgecolor="tab:orange"))
        self._rect_selector.set_active(self._rect_active)

    def set_rect_active(self, active: bool) -> None:
        """ROI-Rechteck-Auswahl an-/ausschalten."""
        self._rect_active = bool(active)
        if self._rect_selector is not None:
            self._rect_selector.set_active(bool(active))

    def _on_click(self, event) -> None:
        if event.inaxes != self.ax or event.xdata is None or event.ydata is None:
            return
        if self._rect_active:
            return  # im ROI-Modus keine Einzelpixel-Auswahl
        # Linien-Modus: zwei Punkte sammeln
        if self._line_cb is not None:
            self._line_pts.append((event.xdata, event.ydata))
            self.ax.plot([event.xdata], [event.ydata], "o", color="red", ms=4)
            if len(self._line_pts) == 2:
                (x0, y0), (x1, y1) = self._line_pts
                self.ax.plot([x0, x1], [y0, y1], "-", color="red", lw=1.5)
                self.canvas.draw_idle()
                self._line_pts = []
                self._line_cb(x0, y0, x1, y1)
            else:
                self.canvas.draw_idle()
            return
        if self._click_cb is not None:
            self._click_cb(int(round(event.xdata)), int(round(event.ydata)))

    def mark_pixel(self, col: int, row: int) -> None:
        """Markiert das gewaehlte Pixel mit einem Kreuz."""
        if self._marker is not None:
            try:
                self._marker.remove()
            except (ValueError, AttributeError):
                pass
        self._marker, = self.ax.plot([col], [row], marker="+", color="red",
                                     markersize=12, markeredgewidth=2)
        self.canvas.draw_idle()
