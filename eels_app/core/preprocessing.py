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
    e_start: Optional[float] = None,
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
    e_start:
        Optional: Kanaele unterhalb dieser Energie (eV) NICHT zerlegen. Gedacht
        fuer Artefakte am Spektrumanfang (Detektorrand, Rand nach dem ZLP-
        Alignment), die sonst eine eigene Komponente beanspruchen. Bei der
        Rekonstruktion bleiben diese Kanaele unveraendert (Rohdaten), damit das
        PCA-Signal dieselbe Form wie das Rohsignal behaelt.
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
    ax = sig.axes_manager.signal_axes[0]
    e_used = None
    if e_start is not None and float(e_start) > float(ax.axis[0]):
        if float(e_start) >= float(ax.axis[-1]) - 10 * abs(float(ax.scale)):
            raise ValueError(
                f"PCA-Startenergie {e_start} eV liegt (fast) am Spektrumende "
                f"({ax.axis[-1]:.1f} eV).")
        work = sig.isig[float(e_start):].deepcopy()
        e_used = float(work.axes_manager.signal_axes[0].axis[0])
    else:
        work = sig.deepcopy()
    # Poisson-Normierung verlangt Werte >= 0. Nach Dunkelstrom-Abzug haben
    # Kanaele mit sehr wenigen Counts Rauschen um 0 (kleine negative Werte) -
    # HyperSpy bricht dann ab. Nur in der ARBEITSKOPIE auf 0 setzen (Rohsignal
    # bleibt unveraendert); Anzahl/Minimum werden protokolliert.
    clipped = None
    if normalize_poisson:
        import numpy as np
        data = np.asarray(work.data)
        neg = data < 0
        n_neg = int(neg.sum())
        if n_neg:
            clipped = {"n": n_neg, "fraction": float(n_neg / data.size),
                       "min": float(data.min())}
            work.data = np.where(neg, 0, data).astype(data.dtype, copy=False)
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
    if e_used is not None:
        session.pca_params["e_start"] = e_used
    if clipped:
        session.pca_params["clipped_negatives"] = clipped
    session.add_log(
        f"PCA-Zerlegung ({algorithm}, Poisson-Normierung="
        f"{bool(normalize_poisson)}"
        + (f", ab {e_used:.1f} eV" if e_used is not None else "")
        + ") auf dem High-Loss-Signal."
        + (f" {clipped['n']} negative Werte ({100 * clipped['fraction']:.2f} %, "
           f"min {clipped['min']:.2f}; Dunkelstrom-Rauschen) fuer die Zerlegung "
           "auf 0 gesetzt." if clipped else "")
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
    rec = session._pca_signal.get_decomposition_model(n)
    full = session.signal_hl
    n_skip = int(full.data.shape[-1]) - int(rec.data.shape[-1])
    if n_skip > 0:
        # Zerlegung lief erst ab e_start: die Kanaele davor bleiben roh, damit
        # Roh- und PCA-Signal dieselbe Energieachse haben.
        out = full.deepcopy()
        out.data = out.data.astype(rec.data.dtype, copy=False)
        out.data[..., n_skip:] = rec.data
        out.metadata.General.title = rec.metadata.General.title
        rec = out
    session.signal_hl_pca = rec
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
                   **({"start_energy_eV": session.pca_params["e_start"]}
                      if session.pca_params.get("e_start") is not None else {}),
                   n_components=n,
                   **({"negative_values_clipped_to_0": dict(
                       session.pca_params["clipped_negatives"])}
                      if session.pca_params.get("clipped_negatives") else {}),
                   **({"assessment": dict(session.pca_params["assessment"])}
                      if session.pca_params.get("assessment") else {}))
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
# PCA-Bewertung: Wie viele Komponenten sind echtes Signal?
# ----------------------------------------------------------------------
# Grundidee (objektive Version von "Karte zeigt Struktur vs. Salz-und-Pfeffer"):
# Rauschkomponenten sind von Pixel zu Pixel unabhaengig -> die Korrelation
# benachbarter Pixel ihrer Loading-Karte ist ~0. Echte Komponenten (Partikel,
# Raender, Dickengradient, Kontamination) sind raeumlich zusammenhaengend ->
# deutlich positive Nachbar-Korrelation. Die spektrale Glattheit des Factors
# ist nur ein Zusatzindiz: EELS-Detektoren haben eine Punktbildfunktion, daher
# ist auch reines Rauschen zwischen benachbarten Kanaelen etwas korreliert.

PCA_ASSESS_MAX = 50  # so viele fuehrende Komponenten werden bewertet


def _require_pca(session: EELSSession):
    work = getattr(session, "_pca_signal", None)
    if work is None:
        raise ValueError("Erst PCA-Zerlegung ausfuehren (pca_decompose).")
    return work


def _nav_shape_in_array(sig: Any) -> tuple:
    """Navigationsform in Array-Reihenfolge (z. B. (y, x))."""
    return tuple(sig.data.shape[:-1])


def _standardize(a):
    import numpy as np

    a = np.asarray(a, dtype=float)
    finite = np.isfinite(a)
    if finite.sum() < 3:
        return None
    m = a[finite].mean()
    s = a[finite].std()
    if not np.isfinite(s) or s <= 0:
        return None
    z = (a - m) / s
    z[~finite] = np.nan
    return z


def neighbour_correlation(arr) -> tuple:
    """Mittlere Korrelation benachbarter Pixel einer 1D/2D-Karte.

    Liefert ``(r, n_paare)``. Fuer unabhaengiges Rauschen ist ``r ~ 0`` mit
    Streuung ``~1/sqrt(n_paare)``; raeumliche Struktur ergibt ``r > 0``.
    """
    import numpy as np

    a = np.squeeze(np.asarray(arr, dtype=float))
    z = _standardize(a)
    if z is None:
        return 0.0, 0
    prods = []
    for axis in range(z.ndim):
        if z.shape[axis] < 2:
            continue
        lo = np.take(z, range(0, z.shape[axis] - 1), axis=axis)
        hi = np.take(z, range(1, z.shape[axis]), axis=axis)
        p = (lo * hi).ravel()
        prods.append(p[np.isfinite(p)])
    if not prods:
        return 0.0, 0
    allp = np.concatenate(prods)
    if allp.size == 0:
        return 0.0, 0
    return float(allp.mean()), int(allp.size)


def lag1_correlation(y) -> float:
    """Korrelation benachbarter Kanaele eines Spektrums (Glattheit)."""
    import numpy as np

    r, _ = neighbour_correlation(np.ravel(y))
    return r


def pca_component_data(session: EELSSession, ids) -> list:
    """Loading-Karten und Factor-Spektren der Komponenten ``ids`` (1-basiert).

    Jeder Eintrag: ``{"index", "loading" (Array in Navigationsform),
    "energy", "factor", "energy_label"}``.
    """
    import numpy as np

    work = _require_pca(session)
    lr = work.learning_results
    nav_shape = _nav_shape_in_array(work)
    ax = work.axes_manager.signal_axes[0]
    energy = np.asarray(ax.axis, dtype=float)
    elabel = f"{ax.name or 'Energy loss'} ({ax.units})" if ax.units else (
        ax.name or "Energy loss")
    n_tot = lr.factors.shape[1]
    out = []
    for i in ids:
        i = int(i)
        if i < 1 or i > n_tot:
            continue
        load = np.asarray(lr.loadings[:, i - 1], dtype=float)
        try:
            load = load.reshape(nav_shape)
        except ValueError:
            pass
        out.append({
            "index": i,
            "loading": load,
            "energy": energy,
            "factor": np.asarray(lr.factors[:, i - 1], dtype=float),
            "energy_label": elabel,
        })
    return out


def pca_scree_analysis(session: EELSSession) -> dict:
    """Automatische Hinweise aus dem Scree-Plot.

    - ``elbow_n``: Knick nach HyperSpy ``estimate_elbow_position`` (Kneedle-
      Verfahren auf log-Skala) -> Anzahl Komponenten bis einschliesslich Knick.
    - ``floor_n`` / ``floor_level``: Rauschschwelle nach Gavish & Donoho
      (IEEE Trans. Inf. Theory 60, 5040 (2014)) fuer unbekannten Rauschpegel:
      Singulaerwerte ueber ``omega(beta) * Median`` gelten als Signal. Setzt
      etwa gleichmaessiges Rauschen voraus - mit Poisson-Normierung erfuellt.
      ``floor_level`` ist die Schwelle umgerechnet auf die erklaerte Varianz.
    """
    import numpy as np

    work = _require_pca(session)
    x, y = pca_scree(session)
    res: dict = {"x": x, "y": y, "elbow_n": None, "floor_n": None,
                 "floor_level": None}
    try:
        res["elbow_n"] = int(work.estimate_elbow_position()) + 1
    except Exception:  # noqa: BLE001 - Hinweis, kein Muss
        pass

    sig_size = int(work.data.shape[-1])
    nav_size = int(np.prod(work.data.shape[:-1]))
    m_min, m_max = min(sig_size, nav_size), max(sig_size, nav_size)
    yv = np.clip(np.asarray(y, dtype=float), 0.0, None)
    # Nur bei vollstaendigem Singulaerwert-Spektrum ist der Median aussagekraeftig.
    if m_min >= 4 and len(yv) >= m_min:
        sv = np.sqrt(yv[:m_min])
        beta = m_min / m_max
        omega = 0.56 * beta ** 3 - 0.95 * beta ** 2 + 1.82 * beta + 1.43
        tau = omega * float(np.median(sv))
        res["floor_level"] = float(tau ** 2)
        res["floor_n"] = int(np.sum(sv > tau))
    return res


def pca_component_metrics(session: EELSSession,
                          n_max: int = PCA_ASSESS_MAX) -> dict:
    """Struktur-Kennzahlen je Komponente + Vorschlag fuer n.

    Rueckgabe (Arrays je Komponente 1..K):

    - ``spatial``: Nachbar-Korrelation der Loading-Karte (Hauptkriterium).
    - ``spectral``: Nachbar-Korrelation des Factor-Spektrums (Zusatzindiz).
    - ``thr_spatial``: Schwelle fuer "raeumlich strukturiert"
      (3/sqrt(n_paare), mindestens 0.05).
    - ``thr_spectral``: Schwelle aus den hinteren Komponenten (Median + 3 MAD) -
      beruecksichtigt die Kanal-Korrelation des Detektors.
    - ``structured``: Bool je Komponente (raeumlich ueber Schwelle).
    - ``suggested_n``: Komponenten vor dem ersten Paar aufeinanderfolgender
      strukturloser Komponenten.
    - ``thickness_r``: Pearson-Korrelation jeder Loading-Karte mit der
      t/lambda-Karte (``None``, wenn keine passende Dicken-Karte vorliegt).
      Das Vorzeichen einer Komponente ist willkuerlich -> |r| beurteilen;
      |r| gross = Komponente beschreibt vor allem Dickeneffekte (Intensitaet,
      Mehrfachstreuung), nicht Chemie.
    """
    import numpy as np

    work = _require_pca(session)
    n_tot = int(work.learning_results.factors.shape[1])
    k = int(max(1, min(n_max, n_tot)))
    comps = pca_component_data(session, range(1, k + 1))
    t_map = _thickness_array(session, comps[0]["loading"].shape if comps else None)
    thickness_r = [] if t_map is not None else None
    spatial, spectral, npairs = [], [], 0
    for c in comps:
        if t_map is not None:
            thickness_r.append(pearson(c["loading"], t_map))
        r, n_p = neighbour_correlation(c["loading"])
        spatial.append(r)
        npairs = max(npairs, n_p)
        spectral.append(lag1_correlation(c["factor"]))
    spatial = np.asarray(spatial)
    spectral = np.asarray(spectral)

    thr_spatial = max(3.0 / np.sqrt(npairs), 0.05) if npairs else 0.05
    tail = spectral[k // 2:] if k >= 8 else spectral
    med = float(np.median(tail))
    mad = float(np.median(np.abs(tail - med))) * 1.4826
    thr_spectral = float(min(med + 3.0 * mad, 0.99))

    structured = spatial > thr_spatial
    suggested = k
    for i in range(k - 1):
        if not structured[i] and not structured[i + 1]:
            suggested = i
            break
    else:
        if k >= 1 and not structured[k - 1]:
            suggested = k - 1
    suggested = int(max(1, suggested))

    return {
        "index": np.arange(1, k + 1),
        "spatial": spatial,
        "spectral": spectral,
        "thr_spatial": float(thr_spatial),
        "thr_spectral": thr_spectral,
        "structured": structured,
        "suggested_n": suggested,
        "n_pairs": int(npairs),
        "thickness_r": (np.asarray(thickness_r, dtype=float)
                        if thickness_r is not None else None),
    }


def _thickness_array(session: EELSSession, shape) -> Optional[Any]:
    """t/lambda-Karte als Array, nur wenn sie zur Navigationsform passt."""
    import numpy as np

    t = getattr(session, "thickness_tlambda", None)
    if t is None or shape is None:
        return None
    arr = np.asarray(getattr(t, "data", t), dtype=float)
    want = tuple(d for d in shape if d != 1)
    arr = np.squeeze(arr)
    return arr.reshape(shape) if arr.shape == want else None


def pearson(a, b) -> float:
    """Pearson-Korrelation zweier gleich grosser Arrays (NaN ignoriert)."""
    import numpy as np

    a = np.ravel(np.asarray(a, dtype=float))
    b = np.ravel(np.asarray(b, dtype=float))
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 3:
        return float("nan")
    a, b = a[m] - a[m].mean(), b[m] - b[m].mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den > 0 else float("nan")


def pca_residual_analysis(session: EELSSession, e_range=None,
                          top_percent: float = 2.0) -> dict:
    """Residuum ``Roh - PCA`` ueber das ganze Spektrenbild bewerten.

    - ``map``: je Pixel mittleres Residuum^2 im Energiefenster. Mit Poisson-
      Normierung als chi^2 pro Kanal (Residuum^2 / Modell; ~1 bei reinem
      Zaehlrauschen in Counts), sonst relativ zum Mittel (=1). Zeigt die Karte
      Probenstruktur, wurde echtes Signal weggefiltert -> n zu klein.
    - ``mean_residual`` mit ``sigma_mean``: Residuum gemittelt ueber die
      ``top_percent`` % Pixel mit dem groessten Residuum (mind. 5) und dessen
      Standardfehler. Beim Mitteln verschwindet Rauschen; eine Kanten-Silhouette
      ausserhalb +-3 sigma ist echtes, verlorenes Signal. (Ein Mittel ueber
      ALLE Pixel waere wertlos: das Residuum steht senkrecht auf den
      behaltenen Loadings, die erste ist fast konstant -> Mittel ~0.)
    - ``frac_outside``: Anteil Kanaele mit |Mittel| > 3 sigma (Rauschen: ~0.3 %).
    - ``map_r``: Nachbar-Korrelation der Residuum-Karte (Struktur-Indiz).
    """
    import numpy as np

    raw_sig, rec_sig = session.signal_hl, session.signal_hl_pca
    if raw_sig is None or rec_sig is None:
        raise ValueError("Roh- und PCA-HL-Signal noetig (erst rekonstruieren).")
    raw = np.asarray(raw_sig.data, dtype=np.float32)
    rec = np.asarray(rec_sig.data, dtype=np.float32)
    if raw.shape != rec.shape:
        raise ValueError(
            "Roh- und PCA-Signal haben unterschiedliche Form - bitte PCA neu "
            "berechnen.")
    ax = raw_sig.axes_manager.signal_axes[0]
    energy = np.asarray(ax.axis, dtype=float)
    sel = slice(None)
    e_pca = (session.pca_params or {}).get("e_start")
    if e_range is None and e_pca is not None:
        # Kanaele vor dem PCA-Start sind roh (Residuum 0) -> nicht mitteln.
        e_range = (float(e_pca), float(energy[-1]))
    if e_range is not None:
        lo, hi = float(min(e_range)), float(max(e_range))
        m = (energy >= lo) & (energy <= hi)
        if m.sum() >= 2:
            idx = np.nonzero(m)[0]
            sel = slice(int(idx[0]), int(idx[-1]) + 1)
    energy = energy[sel]
    raw = raw[..., sel]
    rec = rec[..., sel]
    nav_shape = raw.shape[:-1]
    res = raw - rec
    poisson = bool((session.pca_params or {}).get("normalize_poisson", True))
    if poisson:
        floor = max(1e-3 * float(np.mean(np.abs(rec))), 1e-12)
        chi = np.mean(res * res / np.clip(rec, floor, None), axis=-1)
        label = "chi^2 pro Kanal (Poisson)"
    else:
        msq = np.mean(res * res, axis=-1)
        chi = msq / (float(np.mean(msq)) or 1.0)
        label = "Residuum^2 (relativ zum Mittel)"
    flat_all = res.reshape(-1, res.shape[-1])
    chi_flat = chi.reshape(-1)
    n_sel = int(min(chi_flat.size,
                    max(5, round(chi_flat.size * top_percent / 100.0))))
    order = np.argsort(np.nan_to_num(chi_flat, nan=-np.inf))[::-1]
    flat = flat_all[order[:n_sel]]
    npix = flat.shape[0]
    mean_res = flat.mean(axis=0, dtype=np.float64)
    sigma = (flat.std(axis=0, ddof=1, dtype=np.float64) / np.sqrt(npix)
             if npix > 1 else np.zeros_like(mean_res))
    outside = np.abs(mean_res) > 3.0 * np.where(sigma > 0, sigma, np.inf)
    map_r, _ = neighbour_correlation(chi.reshape(nav_shape))
    return {
        "map": chi.reshape(nav_shape),
        "map_label": label,
        "map_r": float(map_r),
        "energy": energy,
        "mean_residual": mean_res,
        "sigma_mean": sigma,
        "n_selected": int(npix),
        "top_percent": float(top_percent),
        "frac_outside": float(outside.mean()) if outside.size else 0.0,
        "chi_mean": float(np.nanmean(chi)),
        "e_range": [float(energy[0]), float(energy[-1])] if energy.size else None,
    }


# ----------------------------------------------------------------------
# Hilfen
# ----------------------------------------------------------------------
def _safe_mean(signal: Any) -> float:
    import numpy as np

    return float(np.nanmean(signal.data))
