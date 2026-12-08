"""HyperSpy-/exspy-Kernlogik der Vorverarbeitung.

Alle Funktionen sind GUI-unabhaengig und arbeiten auf einer
:class:`~eels_app.core.session.EELSSession`. Die Aufrufe spiegeln den
bestehenden Workflow aus ``scr/Sample.py`` und den Notebooks wider, sind
aber parametrisierbar gemacht, damit die GUI sie flexibel ansteuern kann.

Wichtig: ``import hyperspy.api`` und ``import exspy`` erfolgen verzoegert
innerhalb der Funktionen. So startet die GUI schnell und ein fehlendes
Paket faellt erst bei der konkreten Aktion auf (mit klarer Meldung).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .session import EELSSession


# ----------------------------------------------------------------------
# Laden
# ----------------------------------------------------------------------
def load_signal(path: str) -> Any:
    """Laedt ein Signal mit HyperSpy.

    Gatan ``.dm3/.dm4`` werden automatisch als EELS-Spektrum erkannt. Falls
    der Signaltyp nicht gesetzt ist, wird er auf ``EELS`` gesetzt, damit die
    exspy-spezifischen Methoden verfuegbar sind.
    """
    import hyperspy.api as hs
    import exspy  # noqa: F401  - aktiviert die EELS-Signalklassen

    signal = hs.load(path)
    if isinstance(signal, (list, tuple)):
        # Manche Dateien enthalten mehrere Datensaetze -> ersten nehmen.
        signal = signal[0]

    if "EELS" not in (signal.metadata.Signal.signal_type or ""):
        try:
            signal.set_signal_type("EELS")
        except Exception:
            pass
    return signal


def load_image(path: str) -> Any:
    """Laedt ein 2D-Bild (z. B. ADF-Uebersicht) - OHNE EELS-Signaltyp zu setzen.

    Fuer Uebersichts-/Referenzbilder, die nur den Messort dokumentieren. Bei
    Bildstapeln wird die erste Ebene genommen.
    """
    import hyperspy.api as hs
    import exspy  # noqa: F401  - aktiviert die HyperSpy-Erweiterungen

    signal = hs.load(path)
    if isinstance(signal, (list, tuple)):
        signal = signal[0]
    while getattr(signal.data, "ndim", 2) > 2:
        signal = signal.inav[0]
    return signal


def set_microscope_parameters(
    signal: Any,
    beam_energy: Optional[float] = None,
    convergence_angle: Optional[float] = None,
    collection_angle: Optional[float] = None,
) -> None:
    """Setzt die fuer die Quantifizierung noetigen TEM-Parameter."""
    signal.set_microscope_parameters(
        beam_energy=beam_energy,
        convergence_angle=convergence_angle,
        collection_angle=collection_angle,
    )


# ----------------------------------------------------------------------
# ZLP-Alignment
# ----------------------------------------------------------------------
def align_zlp(
    session: EELSSession,
    start: float = -5.0,
    stop: float = 5.0,
    calibrate: bool = True,
    also_align_hl: bool = True,
    n_iter: int = 2,
) -> EELSSession:
    """Richtet den Zero-Loss-Peak des Low-Loss aus.

    Optional wird das High-Loss simultan mit verschoben (``also_align``), und
    der ZLP wird im Bereich ``[start, stop]`` als separates Signal isoliert
    (fuer Dickenbestimmung und Dekonvolution).
    """
    if not session.has_ll:
        raise ValueError("Kein Low-Loss-Signal geladen.")

    also = []
    if also_align_hl and session.has_hl:
        also = [session.signal_hl]

    # WICHTIG: als float uebergeben. exspy deutet Integer-Grenzen als
    # Index-Positionen statt als eV-Werte (-> sonst leerer Bereich).
    start, stop = float(start), float(stop)

    for _ in range(max(1, n_iter)):
        session.signal_ll.align_zero_loss_peak(
            subpixel=True,
            interpolate=True,
            crop=True,
            calibrate=calibrate,
            signal_range=[start, stop],
            also_align=also,
        )

    session.signal_zlp = session.signal_ll.isig[start:stop]
    session.zlp_range = [start, stop]
    session.zlp_aligned = True
    session.calibrated = calibrate
    session.add_log(f"ZLP ausgerichtet im Bereich [{start}, {stop}] eV "
                    f"(calibrate={calibrate}, also_align_hl={bool(also)}).")
    session.record(
        "align_zlp", f"ZLP alignment in [{start}, {stop}] eV",
        method="exspy align_zero_loss_peak (sub-pixel, interpolated, cropped)",
        window_eV=[start, stop], calibrate_energy_axis=bool(calibrate),
        also_aligned_high_loss=bool(also), iterations=int(max(1, n_iter)))
    return session


def _refuse_after_crossconv(session: EELSSession, what: str) -> None:
    """Nach der Kreuzfaltung (MLLS-Referenz) traegt das Low-Loss zusaetzlich die
    Mehrfachstreuung/ZLP-Breite der Referenz -> t/λ und Dekonvolution waeren
    falsch. Diese Schritte muessen VOR der Kreuzfaltung laufen."""
    if getattr(session, "crossconv", None):
        raise ValueError(
            f"{what} nicht moeglich: Die Probendaten wurden bereits mit dem "
            "Low-Loss der MLLS-Referenz kreuzgefaltet (Low-Loss enthaelt dann "
            "auch deren Mehrfachstreuung). Bitte die Rohdaten neu laden bzw. eine "
            "Session von VOR der Kreuzfaltung oeffnen.")


# ----------------------------------------------------------------------
# Dicke
# ----------------------------------------------------------------------
def estimate_thickness(
    session: EELSSession,
    mean_free_path: Optional[float] = None,
    density: Optional[float] = None,
) -> EELSSession:
    """Bestimmt die relative Dicke t/lambda und (mit MFP und/oder Dichte) t in nm.

    Parameters
    ----------
    mean_free_path:
        Mittlere freie Weglaenge in nm. Ist sie gesetzt, wird die absolute
        Dicke t = (t/lambda) * MFP berechnet.
    density:
        Dichte des Materials in g/cm**3. Damit fuehrt exspy die Winkelkorrektur
        (begrenzter Kollektionswinkel) durch und schaetzt - falls keine MFP
        angegeben ist - die mittlere freie Weglaenge selbst (iMFP nach
        Iakoubovskii). Voraussetzung sind gesetzte Mikroskop-Parameter
        (Strahlenergie, Konvergenz-/Kollektionswinkel); bei deinen .dm4-Daten
        sind diese bereits vorhanden.
    """
    if session.signal_zlp is None:
        raise ValueError("ZLP nicht isoliert - bitte zuerst ZLP ausrichten.")
    _refuse_after_crossconv(session, "Dickenbestimmung")

    # Relatives t/lambda (ohne Winkelkorrektur) immer fuer die Anzeige/Map.
    session.thickness_tlambda = session.signal_ll.estimate_thickness(
        zlp=session.signal_zlp
    )
    session.results["t_lambda_mean"] = float(_safe_mean(session.thickness_tlambda))

    # Absolute Dicke in nm, sobald MFP und/oder Dichte vorliegen.
    if mean_free_path is not None or density is not None:
        session.thickness_t = session.signal_ll.estimate_thickness(
            zlp=session.signal_zlp,
            mean_free_path=mean_free_path,
            density=density,
        )
        session.mean_free_path = mean_free_path
        session.density = density
        session.results["t_mean_nm"] = float(_safe_mean(session.thickness_t))

    import numpy as np

    tl = np.asarray(session.thickness_tlambda.data, dtype=float)
    session.results["t_lambda_std"] = float(np.nanstd(tl))
    rec: Dict[str, Any] = {
        "method": "log-ratio (exspy estimate_thickness)",
        "zlp_window_eV": list(session.zlp_range or []),
        "t_lambda_mean": session.results["t_lambda_mean"],
        "t_lambda_std": session.results["t_lambda_std"],
    }
    if "t_mean_nm" in session.results and session.thickness_t is not None:
        tn = np.asarray(session.thickness_t.data, dtype=float)
        session.results["t_std_nm"] = float(np.nanstd(tn))
        rec.update(t_mean_nm=session.results["t_mean_nm"],
                   t_std_nm=session.results["t_std_nm"],
                   mean_free_path_nm=mean_free_path, density_g_cm3=density,
                   mfp_source=("user value" if mean_free_path is not None else
                               "Iakoubovskii et al. estimate from density "
                               "(exspy)"),
                   angular_correction=density is not None)
        md = session.signal_ll.metadata
        rec.update(
            beam_energy_keV=md.get_item("Acquisition_instrument.TEM.beam_energy"),
            convergence_mrad=md.get_item(
                "Acquisition_instrument.TEM.convergence_angle"),
            collection_mrad=md.get_item(
                "Acquisition_instrument.TEM.Detector.EELS.collection_angle"))
    session.record("thickness", "Relative thickness t/λ", **rec)

    msg = f"Dicke bestimmt: t/lambda_mean={session.results.get('t_lambda_mean'):.4f}"
    if "t_mean_nm" in session.results:
        msg += f", t_mean={session.results['t_mean_nm']:.2f} nm"
        if density is not None:
            msg += f" (Dichte={density} g/cm^3, mit Winkelkorrektur)"
    session.add_log(msg)
    return session


# ----------------------------------------------------------------------
# Dekonvolution
# ----------------------------------------------------------------------
def deconvolve(
    session: EELSSession,
    e_start: float = -5.0,
    e_stop: float = 120.0,
    add_zlp: bool = True,
) -> EELSSession:
    """Fourier-Log-Dekonvolution auf dem Low-Loss-Arbeitsbereich.

    Parameters
    ----------
    add_zlp:
        Wenn True, wird der Zero-Loss-Peak dem dekonvolvierten Spektrum wieder
        hinzugefuegt (wie im urspruenglichen Skript). Auf False gesetzt, bleibt
        der ZLP nach der Dekonvolution weg.
    """
    if session.signal_zlp is None:
        raise ValueError("ZLP nicht isoliert - bitte zuerst ZLP ausrichten.")
    _refuse_after_crossconv(session, "Dekonvolution")

    # float -> isig-Grenzen als eV interpretieren (nicht als Index).
    e_start, e_stop = float(e_start), float(e_stop)
    work = session.signal_ll.isig[e_start:e_stop]
    session.deconvolved = work.fourier_log_deconvolution(
        zlp=session.signal_zlp,
        add_zlp=add_zlp,
        crop=True,
    )
    session.deconv_range = [e_start, e_stop]
    session.add_log(
        f"Fourier-Log-Dekonvolution im Bereich [{e_start}, {e_stop}] eV "
        f"(ZLP {'hinzugefuegt' if add_zlp else 'entfernt'})."
    )
    session.record("deconvolution", "Fourier-log deconvolution of the low-loss",
                   method="Fourier-log (exspy fourier_log_deconvolution)",
                   range_eV=[e_start, e_stop], zlp_added_back=bool(add_zlp),
                   zlp_window_eV=list(session.zlp_range or []))
    return session


# ----------------------------------------------------------------------
# PCA-Rauschfilter (HyperSpy-Decomposition)
# ----------------------------------------------------------------------
def pca_decompose(
    session: EELSSession,
    normalize_poisson: bool = True,
    algorithm: str = "SVD",
) -> EELSSession:
    """Fuehrt die PCA-Zerlegung auf dem High-Loss-Signal aus.

    Das ist der erste Schritt des Rauschfilters: Er berechnet die Komponenten
    (fuer den Scree-Plot) OHNE schon zu rekonstruieren. Die zerlegte Kopie wird
    transient in ``session._pca_signal`` gehalten, damit :func:`pca_reconstruct`
    anschliessend ohne Neu-Zerlegung verschiedene ``n`` durchprobieren kann.

    Parameters
    ----------
    normalize_poisson:
        EELS sind Poisson-Zaehldaten -> ``normalize_poissonian_noise=True`` ist
        die korrekte Gewichtung. (Vertraegt sich NICHT mit ``centre``.)
    algorithm:
        HyperSpy-Zerlegungsalgorithmus (Standard ``"SVD"`` = klassische PCA).
    """
    if session.signal_hl is None:
        raise ValueError("Kein High-Loss-Signal geladen.")
    sig = session.signal_hl
    if int(getattr(sig.axes_manager, "navigation_size", 0)) <= 1:
        raise ValueError(
            "PCA braucht ein Spektrenbild (mehr als ein Pixel, "
            "navigation_size > 1)."
        )
    # Auf einer Kopie arbeiten - das Rohsignal bleibt unangetastet.
    work = sig.deepcopy()
    work.decomposition(
        normalize_poissonian_noise=bool(normalize_poisson),
        algorithm=algorithm,
    )
    session._pca_signal = work
    session.pca_params = {
        "normalize_poisson": bool(normalize_poisson),
        "algorithm": algorithm,
        "n_components": None,
    }
    session.add_log(
        f"PCA-Zerlegung ({algorithm}, Poisson-Normierung="
        f"{bool(normalize_poisson)}) auf dem High-Loss-Signal."
    )
    return session


def pca_scree(session: EELSSession):
    """Liefert ``(x, y)`` fuer den Scree-Plot (Komponenten-Index, erklaerte Varianz).

    ``x`` ist 1-basiert (Komponente 1..N), ``y`` das erklaerte-Varianz-Verhaeltnis
    (typisch logarithmisch aufgetragen). Erfordert eine vorherige
    :func:`pca_decompose`.
    """
    import numpy as np

    if getattr(session, "_pca_signal", None) is None:
        raise ValueError("Erst PCA-Zerlegung ausfuehren (pca_decompose).")
    evr = session._pca_signal.get_explained_variance_ratio()
    y = np.asarray(evr.data, dtype=float)
    x = np.arange(1, len(y) + 1)
    return x, y


def pca_reconstruct(session: EELSSession, n_components: int) -> EELSSession:
    """Rekonstruiert das entrauschte HL-Signal aus den ersten ``n`` Komponenten.

    Ergebnis landet in ``session.signal_hl_pca`` (Rohsignal bleibt unangetastet).
    Schnell - reine Rekonstruktion aus der bereits vorhandenen Zerlegung.
    """
    if getattr(session, "_pca_signal", None) is None:
        raise ValueError("Erst PCA-Zerlegung ausfuehren (pca_decompose).")
    n = int(n_components)
    if n < 1:
        raise ValueError("n_components muss >= 1 sein.")
    session.signal_hl_pca = session._pca_signal.get_decomposition_model(n)
    if not isinstance(session.pca_params, dict):
        session.pca_params = {}
    session.pca_params["n_components"] = n
    session.add_log(
        f"PCA-Rauschfilter: entrauschtes HL-Signal aus {n} Komponenten "
        f"rekonstruiert."
    )
    session.record("pca", f"PCA denoising with {n} components",
                   algorithm=session.pca_params.get("algorithm"),
                   poisson_normalization=session.pca_params.get(
                       "normalize_poisson"),
                   n_components=n)
    return session


def pca_residual(session: EELSSession):
    """Residuum ``signal_hl - signal_hl_pca`` (fuer den Rausch-Check).

    Im Residuum darf nur strukturloses Rauschen liegen - eine sichtbare Kanten-/
    Feinstruktur-Silhouette bedeutet, ``n`` ist zu klein gewaehlt (echtes Signal
    wurde mit weggefiltert).
    """
    if session.signal_hl is None or session.signal_hl_pca is None:
        raise ValueError("Roh- und PCA-HL-Signal noetig (erst rekonstruieren).")
    return session.signal_hl - session.signal_hl_pca


# ----------------------------------------------------------------------
# Hilfen
# ----------------------------------------------------------------------
def _safe_mean(signal: Any) -> float:
    import numpy as np

    return float(np.nanmean(signal.data))
