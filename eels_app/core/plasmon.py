"""Plasmon-Analyse: Lorentz-Fit am dekonvolvierten Low-Loss.

Spiegelt den Workflow aus ``scr/Sample.py`` (``fit_plasmon``):

1. Modell auf dem dekonvolvierten Low-Loss anlegen.
2. Fit-Bereich um den Plasmon-Peak setzen (z. B. 15-35 eV).
3. Lorentz-Komponente hinzufuegen (Startzentrum, Amplitude = Max im Bereich).
4. Pixelweise fitten (multifit-aequivalent, fuer Fortschrittsanzeige).
5. Plasmonenergie-Karte = Lorentz-Zentrum; Elektronendichte = E_p^2 * Konstante.

GUI-unabhaengig.
"""

from __future__ import annotations

from typing import Any, List, Optional

import numpy as np

from .session import EELSSession


def deconvolved_summed(session: EELSSession):
    """Summiertes dekonvolviertes Spektrum (fuer Anzeige/Bereichswahl)."""
    if session.deconvolved is None:
        raise ValueError("Kein dekonvolviertes Signal - bitte im "
                         "Vorverarbeitungs-Tab die Dekonvolution ausfuehren.")
    sig = session.deconvolved
    nav = sig.axes_manager.navigation_axes
    s = sig.sum(nav) if len(nav) else sig.deepcopy()
    s.metadata.General.title = "Dekonvolviert (Summe)"
    return s


def fit_plasmon(
    session: EELSSession,
    fit_range: Optional[List[float]] = None,
    start_pos: float = 23.5,
    ed_constant: float = 0.2885,
    whole_map: bool = True,
    progress_cb: Optional[Any] = None,
) -> EELSSession:
    """Fittet den Plasmon-Peak (Lorentzian) und leitet Energie/Dichte ab."""
    import hyperspy.api as hs

    if session.deconvolved is None:
        raise ValueError("Kein dekonvolviertes Signal - bitte zuerst die "
                         "Fourier-Log-Dekonvolution ausfuehren.")

    lo, hi = (float(fit_range[0]), float(fit_range[1])) if fit_range else (15.0, 35.0)
    src = session.deconvolved

    model = src.create_model()
    model.set_signal_range(lo, hi)

    lorentz = hs.model.components1D.Lorentzian()
    model.append(lorentz)
    lorentz.centre.value = float(start_pos)
    lorentz.A.value = float(np.nanmax(src.isig[lo:hi].data))

    # Fit (pixelweise fuer Fortschritt, sonst nur aktuelles Pixel)
    am = model.axes_manager
    if whole_map and am.navigation_size > 1:
        total = int(am.navigation_size)
        for i, _ in enumerate(am):
            model.fit()
            if progress_cb is not None:
                progress_cb(i + 1, total)
    else:
        model.fit()

    session.plasmon_model = model

    # Plasmonenergie-Karte = Lorentz-Zentrum
    energy = lorentz.centre.as_signal()
    energy.metadata.General.title = "Plasmonenergie (eV)"
    session.plasmon_energy = energy
    session.results["avg_plasmon_energy"] = float(np.nanmean(energy.data))

    # Elektronendichte = E_p^2 * Konstante
    density = energy ** 2 * float(ed_constant)
    density.metadata.General.title = "Elektronendichte"
    session.electron_density = density
    session.results["electron_density_mean"] = float(np.nanmean(density.data))

    session.plasmon_params = {
        "fit_range": [lo, hi],
        "start_pos": float(start_pos),
        "ed_constant": float(ed_constant),
    }
    session.add_log(
        f"Plasmon-Fit [{lo}, {hi}] eV: E_p_mean="
        f"{session.results['avg_plasmon_energy']:.3f} eV, "
        f"n_e_mean={session.results['electron_density_mean']:.4g}.")
    session.record(
        "plasmon", "Plasmon peak fit (Lorentzian) on the deconvolved low-loss",
        fit_range_eV=[lo, hi], start_eV=float(start_pos),
        whole_map=bool(whole_map), ed_constant=float(ed_constant),
        plasmon_energy_mean_eV=session.results["avg_plasmon_energy"],
        plasmon_energy_std_eV=float(np.nanstd(energy.data)))
    return session


def plasmon_maps(session: EELSSession) -> dict:
    """Ergebnis-Karten (Plasmonenergie + Elektronendichte) als Dict."""
    maps = {}
    if session.plasmon_energy is not None:
        maps["Plasmonenergie (eV)"] = session.plasmon_energy
    if session.electron_density is not None:
        maps["Elektronendichte"] = session.electron_density
    return maps


def recompute_electron_density(session: EELSSession, ed_constant: float) -> None:
    """Elektronendichte mit neuer Konstante neu berechnen (ohne Neu-Fit)."""
    if session.plasmon_energy is None:
        raise ValueError("Keine Plasmonenergie-Karte vorhanden.")
    density = session.plasmon_energy ** 2 * float(ed_constant)
    density.metadata.General.title = "Elektronendichte"
    session.electron_density = density
    session.results["electron_density_mean"] = float(np.nanmean(density.data))
    session.plasmon_params["ed_constant"] = float(ed_constant)
