"""HyperSpys interaktiver Modell-Plot (``model.plot``) - lesbar + sicher.

Zwei Aufgaben:

1. :func:`open_model_plot` oeffnet ``model.plot`` mit **Legende** und
   unterscheidbaren Farben. HyperSpy zeichnet Daten (Punkte) und Modell (Linie)
   beide blau und ohne Legende - kaum lesbar. Hier: Daten grau, Modell blau,
   Residuum gruen (nur im Fit-Bereich), Komponenten mit ihren Namen.

2. :func:`close_model_plots` schliesst diese Fenster VOR jeder Hintergrund-
   Berechnung. Ein offenes (oder unsauber geschlossenes) HyperSpy-Fenster haengt
   an den Parameter-Events des Modells: jeder Fit/``as_signal`` im Worker-Thread
   loest dann Zeichenbefehle aus (nicht thread-sicher). Ist die Figur schon zu,
   wirft das ``'NoneType' object has no attribute 'canvas'`` MITTEN in
   ``as_signal`` - und HyperSpys ``stash_active_state`` stellt die Komponenten
   dann nicht wieder her (PowerLaw bleibt deaktiviert).
"""

from __future__ import annotations

from typing import Any, Iterable

import numpy as np

DATA_COLOR = "0.45"      # grau: Messdaten (Punkte)
MODEL_COLOR = "tab:blue"
RESIDUAL_COLOR = "tab:green"


def _iter_models(session: Any) -> Iterable[Any]:
    """Alle Live-Modelle der Session (alle Multi-Modelle + ROI-Session)."""
    seen = set()
    sessions = ([session, getattr(session, "roi_session", None)]
                + list((getattr(session, "roi_maps", None) or {}).values()))
    for s in sessions:
        if s is None:
            continue
        for name in list(getattr(s, "model_names", lambda: [])()):
            try:
                m = s.get_model_instance(name).model
            except Exception:  # noqa: BLE001
                m = None
            if m is not None and id(m) not in seen:
                seen.add(id(m))
                yield m


def _disconnect_stale_lines(model: Any) -> None:
    """Haengengebliebene Linien-Updater von allen Parameter-Events loesen.

    Normalerweise erledigt das HyperSpys ``_close_plot``. Wurde der Plot aber
    mehrfach geoeffnet oder ein Fenster einzeln geschlossen, bleiben
    ``Signal1DLine._auto_update_line``-Callbacks ohne Figur verbunden.
    """
    for comp in model:
        events = [comp.events.active_changed] + [
            p.events.value_changed for p in comp.parameters]
        for ev in events:
            for f in list(ev.connected):
                if getattr(f, "__name__", "") == "_auto_update_line":
                    try:
                        ev.disconnect(f)
                    except Exception:  # noqa: BLE001
                        pass
        if hasattr(comp, "_component_line"):
            try:
                del comp._component_line
            except Exception:  # noqa: BLE001
                pass


def close_model_plot(model: Any) -> bool:
    """Schliesst den interaktiven Plot EINES Modells. True, wenn einer offen war."""
    was_open = False
    plot = getattr(model, "_plot", None)
    if plot is not None:
        try:
            was_open = bool(getattr(plot, "is_active", False))
        except Exception:  # noqa: BLE001
            was_open = False
        try:
            plot.close()            # loest model._close_plot ueber das Event aus
        except Exception:  # noqa: BLE001
            pass
    try:
        model._close_plot()
    except Exception:  # noqa: BLE001
        pass
    _disconnect_stale_lines(model)
    return was_open


def close_model_plots(session: Any) -> bool:
    """Schliesst die interaktiven Plots ALLER Modelle der Session.

    Muss im GUI-Thread laufen (vor dem Start eines Workers). True, wenn
    mindestens ein Fenster offen war.
    """
    closed = False
    for m in _iter_models(session):
        closed = close_model_plot(m) or closed
    return closed


def _restrict_to_fit_range(model: Any, fn):
    """Residuum nur im Fit-Bereich zeigen (ausserhalb extrapoliert das Modell
    nur - die riesigen Ausschlaege dort sagen nichts ueber die Fit-Guete)."""
    def wrapped(**kwargs):
        r = np.array(fn(**kwargs), dtype=float)
        sw = np.asarray(model._channel_switches, dtype=bool)
        if sw.shape == r.shape:
            r[~sw] = np.nan
        return r
    return wrapped


def open_model_plot(model: Any, plot_components: bool = False,
                    plot_residual: bool = True) -> None:
    """``model.plot`` mit Legende + unterscheidbaren Farben (GUI-Thread)."""
    close_model_plot(model)
    model.plot(plot_components=plot_components, plot_residual=plot_residual)
    sp = model._plot.signal_plot
    ax = sp.ax

    handles, labels = [], []
    data_line = sp.ax_lines[0]
    try:
        # Daten sind bei HyperSpy "scatter" -> Farbe ueber die Marker setzen.
        data_line.set_line_properties(markeredgecolor=DATA_COLOR,
                                      markerfacecolor=DATA_COLOR, markersize=2)
    except Exception:  # noqa: BLE001
        pass
    handles.append(data_line.line)
    labels.append("Daten")

    if model._model_line is not None:
        model._model_line.set_line_properties(color=MODEL_COLOR, linewidth=1.5)
        handles.append(model._model_line.line)
        labels.append("Modell (Summe)")

    if plot_residual and model._residual_line is not None:
        res = model._residual_line
        res.data_function = _restrict_to_fit_range(model, res.data_function)
        res.set_line_properties(color=RESIDUAL_COLOR, linewidth=1.0)
        res.update()
        handles.append(res.line)
        labels.append("Residuum (Daten − Modell)")

    if plot_components:
        for comp in model:
            line = getattr(comp, "_component_line", None)
            if comp.active and line is not None and line.line is not None:
                line.set_line_properties(linestyle="--", linewidth=1.0)
                handles.append(line.line)
                labels.append(comp.name)

    # Nulllinie als Bezug fuer das Residuum.
    ax.axhline(0.0, color="0.6", linewidth=0.6, zorder=0)
    ax.legend(handles, labels, loc="best", fontsize=8, framealpha=0.85,
              ncol=2 if len(labels) > 6 else 1)
    try:
        ax.figure.canvas.draw_idle()
    except Exception:  # noqa: BLE001
        pass
