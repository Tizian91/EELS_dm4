"""Rendert eine Plot-Beschreibung (Spec) mit einem Style in eine Figur.

Spec-Arten:
- ``spectrum``: {series: [(x, y, label)], xlabel, ylabel, logy, markers}
- ``maps``: {maps: {name: 2D}, colorbar_label, shared_scale, clip_percentile,
             mask, scalebar, zero_floor, cmap, ncols}
- ``rgb``: {channels: {'R'/'G'/'B': (name, 2D)}, clip_percentile, mask,
            scalebar, zero_floor}

Style (alle optional):
  width_cm, height_cm, dpi, format, font_family,
  title_pt, label_pt, tick_pt, cmap, linewidth, colors (Liste),
  xlim (min,max)|None, ylim|None, ncols
"""

from __future__ import annotations

import numpy as np

from .mpl_canvas import _draw_boxes, _draw_overlay, _draw_scalebar, _scale_limits


def default_style() -> dict:
    return {
        "width_cm": 12.0, "height_cm": 9.0, "dpi": 300, "format": "png",
        "font_family": "", "title_pt": 11.0, "label_pt": 10.0, "tick_pt": 9.0,
        "legend_pt": 9.0, "edge_pt": 7.0, "show_edges": True, "grid": False,
        "cmap": "viridis", "linewidth": 1.2, "linewidths": None,
        "linestyles": None, "colors": None,
        "xlim": None, "ylim": None, "ncols": 0,
        "page": None, "cbar_width": 0.046,
        "title": None, "xlabel": None, "ylabel": None,
        "titles": None, "colorbar_label": None,
    }


def render_figure(fig, spec: dict, style: dict, for_export: bool = False) -> None:
    """Zeichnet ``spec`` mit ``style`` in ``fig`` (fig wird geleert).

    Der **Seitenrahmen** (``style['page']``) ist eine reine **Editor-Referenz**:
    die Figur wird auf Seitengröße gebracht und der Inhalt (Breite×Höhe cm)
    zentriert eingebettet, damit man das Größenverhältnis Bild↔Seite sieht.
    Beim **Export** (``for_export=True``) wird der Seitenrahmen ignoriert und
    die Abbildung in **Bildgröße** (Breite×Höhe cm) gerendert - nicht in
    Seitengröße.
    """
    fig.clear()
    fig.set_layout_engine("constrained")
    page = None if for_export else style.get("page")

    if page and page[0] and page[1]:
        pw, ph = float(page[0]), float(page[1])
        fig.set_size_inches(pw / 2.54, ph / 2.54)
        cw = min(float(style["width_cm"]), pw)
        ch = min(float(style["height_cm"]), ph)
        mx = max((pw - cw) / 2, 1e-3)
        my = max((ph - ch) / 2, 1e-3)
        gs = fig.add_gridspec(3, 3, width_ratios=[mx, cw, mx],
                              height_ratios=[my, ch, my])
        target = fig.add_subfigure(gs[1, 1])
        _draw_page_frame(fig, pw, ph, cw, ch)
    else:
        fig.set_size_inches(style["width_cm"] / 2.54, style["height_cm"] / 2.54)
        target = fig

    kind = spec.get("kind")
    if kind == "spectrum":
        _render_spectrum(target, spec, style)
    elif kind == "rgb":
        _render_rgb(target, spec, style)
    else:
        _render_maps(target, spec, style)
    if style.get("font_family"):
        _apply_font_family(fig, style["font_family"])


def _draw_page_frame(fig, pw, ph, cw, ch) -> None:
    """Seitenrahmen (ganze Figur) + Inhaltsrahmen (zentriert) einzeichnen."""
    from matplotlib.patches import Rectangle

    # Seitenrahmen leicht eingerückt, damit die Linie nicht am Figurenrand
    # abgeschnitten wird (sonst unsichtbar).
    fig.add_artist(Rectangle((0.004, 0.004), 0.992, 0.992,
                             transform=fig.transFigure, fill=False,
                             edgecolor="0.5", lw=1.2))
    fw, fh = cw / pw, ch / ph
    fig.add_artist(Rectangle(((1 - fw) / 2, (1 - fh) / 2), fw, fh,
                             transform=fig.transFigure, fill=False,
                             edgecolor="0.35", lw=1.0, linestyle="--"))


def _apply_font_family(fig, family: str) -> None:
    for txt in fig.findobj(match=lambda o: hasattr(o, "set_fontfamily")):
        try:
            txt.set_fontfamily(family)
        except Exception:  # noqa: BLE001
            pass


def _apply_limits(ax, style) -> None:
    if style.get("xlim"):
        ax.set_xlim(style["xlim"])
    if style.get("ylim"):
        ax.set_ylim(style["ylim"])


# ----------------------------------------------------------------------
def _render_spectrum(fig, spec, style) -> None:
    ax = fig.add_subplot(111)
    series = spec["series"]
    colors = style.get("colors") or []
    lw = style.get("linewidth", 1.2)
    lws = style.get("linewidths") or []
    lss = style.get("linestyles") or []
    markers = spec.get("markers", False)
    has_labels = False
    for i, (x, y, label) in enumerate(series):
        color = colors[i] if i < len(colors) and colors[i] else None
        lw_i = lws[i] if i < len(lws) and lws[i] else lw
        ls_i = lss[i] if i < len(lss) and lss[i] else "-"
        ax.plot(x, y, lw=lw_i, color=color, linestyle=ls_i,
                marker="." if markers else None, ms=3,
                label=(label or None))
        has_labels = has_labels or bool(label)
    xlabel = style.get("xlabel") if style.get("xlabel") is not None else spec.get("xlabel", "")
    ylabel = style.get("ylabel") if style.get("ylabel") is not None else spec.get("ylabel", "")
    ax.set_xlabel(xlabel, fontsize=style["label_pt"])
    ax.set_ylabel(ylabel, fontsize=style["label_pt"])
    if spec.get("logy"):
        ax.set_yscale("log")
    title = style.get("title") if style.get("title") is not None else spec.get("title")
    if title:
        ax.set_title(title, fontsize=style["title_pt"])
    if has_labels:
        ax.legend(fontsize=style.get("legend_pt") or style["label_pt"])
    ax.tick_params(labelsize=style["tick_pt"])
    if style.get("grid"):
        ax.grid(True, color="0.8", lw=0.6, alpha=0.7)
    _apply_limits(ax, style)

    # Kanten-Marker (aus dem Canvas uebernommen, wenn "Kanten zeigen" aktiv war).
    # Nach _apply_limits zeichnen, damit die Sichtbarkeitspruefung die finalen
    # x-Grenzen nutzt.
    if style.get("show_edges", True) and spec.get("edges"):
        x0, x1 = ax.get_xlim()
        lo, hi = min(x0, x1), max(x0, x1)
        for energy, label in spec["edges"]:
            if not (lo <= energy <= hi):
                continue
            ax.axvline(energy, color="0.4", lw=0.8, ls="--", alpha=0.7)
            ax.text(energy, 0.98, f" {label}", rotation=90, va="top", ha="left",
                    fontsize=style.get("edge_pt", 7.0), color="0.3",
                    transform=ax.get_xaxis_transform())


# ----------------------------------------------------------------------
def _masked(arr, mask):
    a = np.asarray(arr, dtype=float).copy()
    if mask is not None and getattr(mask, "shape", None) == a.shape:
        a[~mask] = np.nan
    return a


def _render_maps(fig, spec, style) -> None:
    maps = spec["maps"]
    mask = spec.get("mask")
    clip = spec.get("clip_percentile")
    zero = spec.get("zero_floor", False)
    cmap = style.get("cmap") or spec.get("cmap", "viridis")
    label = style.get("colorbar_label") if style.get("colorbar_label") is not None \
        else spec.get("colorbar_label", "")
    shared = spec.get("shared_scale", False)
    scalebar = spec.get("scalebar")
    origin = spec.get("origin", "upper")
    overlay_boxes = spec.get("overlay_boxes")
    overlay_image = spec.get("overlay_image")
    titles = style.get("titles") or {}
    # Colorbar-Breite: matplotlib ignoriert 'fraction' (v. a. unter constrained
    # layout) - die sichtbare Balkendicke steuert 'aspect' (Laenge/Breite).
    # Breiter = kleinerer aspect. cbw (~0.02..0.30) -> aspect = 1/cbw.
    cbw = float(style.get("cbar_width", 0.046))
    cbar_aspect = max(2.0, 1.0 / cbw) if cbw > 0 else 20.0

    arrays = {name: _masked(a, mask) for name, a in maps.items()}
    n = len(arrays)
    if n == 0:
        return
    ncols = style.get("ncols") or spec.get("ncols") or min(3, n)
    ncols = max(1, int(ncols))
    rows = int(np.ceil(n / ncols))

    own = dict(spec.get("own_scale") or {})
    vmin = vmax = None
    shared_vals = [a.ravel() for k, a in arrays.items() if k not in own]
    if shared and shared_vals:
        allv = np.concatenate(shared_vals)
        vmin, vmax = _scale_limits(allv, clip)
        if zero and vmin is not None:
            vmin = 0.0

    force_lo, force_hi = style.get("vmin"), style.get("vmax")
    if force_lo is None and force_hi is None and spec.get("fixed_limits"):
        force_lo, force_hi = spec["fixed_limits"]      # feste Skala der Anzeige
    # Hat das Overlay einen eigenen Farbbalken (Farbskala aus dem Karten-Reiter),
    # ersetzt er den Basisbild-Farbbalken (wie im Canvas).
    overlay_cbar = bool(overlay_image and overlay_image.get("colorbar"))
    axes, im, ov_im, ov_ax = [], None, None, None
    for i, (name, data) in enumerate(arrays.items(), start=1):
        ax = fig.add_subplot(rows, ncols, i)
        if name in own:
            lo, hi = _scale_limits(data, clip)
        elif force_lo is not None or force_hi is not None:
            lo, hi = force_lo, force_hi
        elif shared:
            lo, hi = vmin, vmax
        else:
            lo, hi = _scale_limits(data, clip)
            if zero and lo is not None:
                lo = 0.0
        im = ax.imshow(data, cmap=cmap, origin=origin, vmin=lo, vmax=hi)
        ax.set_title(str(titles.get(name, name)), fontsize=style["title_pt"])
        ax.set_xticks([]); ax.set_yticks([])
        if scalebar:
            _draw_scalebar(ax, data.shape, scalebar["scale"], scalebar["units"],
                           origin=origin)
        _im = _draw_overlay(ax, overlay_image, origin)
        if _im is not None:
            ov_im, ov_ax = _im, ax
        _draw_boxes(ax, overlay_boxes)
        if name in own:
            if not overlay_cbar:
                cb = fig.colorbar(im, ax=ax, aspect=cbar_aspect, pad=0.04)
                cb.set_label(own[name], fontsize=style["label_pt"])
                cb.ax.tick_params(labelsize=style["tick_pt"])
            continue
        axes.append(ax)
        shared_im = im
        if not shared and not overlay_cbar:
            cb = fig.colorbar(im, ax=ax, aspect=cbar_aspect, pad=0.04)
            cb.set_label(label, fontsize=style["label_pt"])
            cb.ax.tick_params(labelsize=style["tick_pt"])
    if shared and axes and not overlay_cbar:
        cb = fig.colorbar(shared_im, ax=axes, aspect=cbar_aspect, pad=0.04)
        cb.set_label(label, fontsize=style["label_pt"])
        cb.ax.tick_params(labelsize=style["tick_pt"])
    if overlay_cbar and ov_im is not None:
        cb = fig.colorbar(ov_im, ax=ov_ax, aspect=cbar_aspect, pad=0.04)
        ov_label = overlay_image.get("colorbar_label", "") or label
        cb.set_label(ov_label, fontsize=style["label_pt"])
        cb.ax.tick_params(labelsize=style["tick_pt"])


def _render_rgb(fig, spec, style) -> None:
    channels = spec["channels"]
    mask = spec.get("mask")
    clip = spec.get("clip_percentile")
    zero = spec.get("zero_floor", False)
    scalebar = spec.get("scalebar")
    origin = spec.get("origin", "upper")

    shape = None
    for v in channels.values():
        if v is not None:
            shape = np.asarray(v[1]).shape
            break
    if shape is None:
        return
    rgb = np.zeros(shape + (3,), dtype=float)
    legend = []
    for idx, key in enumerate(("R", "G", "B")):
        entry = channels.get(key)
        if entry is None:
            continue
        name, arr = entry
        a = _masked(arr, mask)
        lo, hi = _scale_limits(a, clip)
        if zero and lo is not None:
            lo = 0.0
        if hi is None or lo is None or hi <= lo:
            norm = np.zeros_like(a)
        else:
            norm = np.clip((a - lo) / (hi - lo), 0, 1)
        norm[~np.isfinite(norm)] = 0
        rgb[..., idx] = norm
        legend.append(f"{key}={name}")
    ax = fig.add_subplot(111)
    ax.imshow(rgb, origin=origin)
    title = style.get("title") if style.get("title") is not None \
        else "RGB:  " + "   ".join(legend)
    ax.set_title(title, fontsize=style["title_pt"])
    ax.set_xticks([]); ax.set_yticks([])
    if scalebar:
        _draw_scalebar(ax, shape, scalebar["scale"], scalebar["units"],
                       origin=origin)
