# EELS Auswertung (GUI)

Grafische Oberflaeche fuer EELS-Auswertungen auf Basis von
[HyperSpy](https://hyperspy.org/) und [exspy](https://hyperspy.org/exspy/).
Die GUI bettet die Plots direkt ein (matplotlib in Qt) und exportiert Bilder.

## Status

Ausbaustufe 1 — **Vorverarbeitung**:

- Low-Loss (LL) und High-/Core-Loss (HL) laden (`.dm3/.dm4/.hspy/.emd/.msa`)
- **Velox-`.emd`-Import (Thermo Fisher)** — eine Datei liefert in einem Schritt
  **Low-Loss + Core-Loss** (Dual-EELS automatisch getrennt), das **HAADF-Survey**
  und die **grüne SI-Markierung**; Energieachse und Mikroskop-Parameter aus den
  Velox-Metadaten. Eigener Parser (`core/velox.py`), da HyperSpy an den EDX-
  (sparse-)Daten scheitert
- Zero-Loss-Peak ausrichten (`align_zero_loss_peak`, optional HL mit-ausrichten, Kalibrierung)
  - Energiebereich des ZLP per Maus im Spektrum waehlbar (oranger Bereich)
- Relative Dicke `t/λ` und (mit mittlerer freier Weglaenge) `t` in nm als Karte
- Fourier-Log-Dekonvolution
- **PCA-Rauschfilter** — Hauptkomponenten-Zerlegung des HL-SI mit **Scree-Plot**
  (Komponentenzahl `n` wählen), Rekonstruktion des **entrauschten** Signals und
  Einzelpixel-Vergleich „PCA vs. Roh" + Residuum-Check. Das Rohsignal bleibt
  unangetastet (separates `signal_hl_pca`)
- **Globaler „HL-Anzeige: Roh/PCA"-Schalter** (Werkzeugleiste + Menü *Ansicht*) —
  schaltet in allen HL-Graphen (Pixel-Inspektor, ROI-Mittel) zwischen Roh und
  PCA-entrauscht um (reine Anzeige; Fits bleiben auf den Rohdaten)
- **Figuren-Editor** („Bearbeiten & Export") — Popup mit Live-Vorschau und
  Publikations-Kontrolle: Größe (cm), Schrift/-größe, **Titel & Achsen editierbar**
  (z. B. englisch), Farbskala, **Colorbar-Breite**, Liniendicke/-farbe, x/y-Limits,
  Spalten, **Seitenrahmen** (A4/PowerPoint/… oder benutzerdefiniert). Export gesamt
  oder Subfiguren einzeln (+ Colorbar separat), DPI/Format wählbar. Übernimmt die
  Anzeige-Einstellungen (Kontrast, Vakuum-Maske, Nullpunkt, Maßstab, gemeinsame Skala)
- **Datei → Neue Session** (Strg+N) macht alle Reiter frei
- **Session-Name** oben im Fenster (editierbar, immer sichtbar) + im Fenstertitel
  (Taskleiste/Alt-Tab) — hilft, mehrere geöffnete Instanzen auseinanderzuhalten
- **Proben-Info / Notizen** (Knopf in der Kopfzeile) — freies **Markdown**-Feld
  (Tabellen, Listen, Überschriften) mit Live-Vorschau, wird mit der Session
  gespeichert; ideal für EDX-Referenzen, Präparation, Messbedingungen
- **Metadaten / Messparameter** (Vorverarbeitung bzw. Menü Datei) — kuratierte
  Publikations-Übersicht aus DM4/Velox (Mikroskop, Spektrometer, Detektor,
  Dispersion, α/β, Belichtung, Pixelgröße, Dosis) + **gemessene Energie-
  auflösung** (ZLP-FWHM), fehlende Pflichtangaben markiert, Spalte **„Manuell"**
  für separat gemessene Werte (Auflösung, Strahlstrom → Dosis, geprüfte Winkel),
  Markdown-Export; dazu der komplette Metadatenbaum mit Suche
- **Auswertungs-Zusammenfassung** (Menü Datei) — was an den Daten gemacht wurde:
  Messung, ZLP/Dicke/PCA/Dekonvolution, je Modell GOS/Untergrund/Fit-Bereiche/
  Mehrfachstreuung/Feinstruktur/k-Faktoren/Zusammensetzung, Software-Versionen,
  chronologisches **Verarbeitungsprotokoll** + englischer **Methods-Textentwurf**;
  wird beim Speichern als `summary.md` + `processing.json` mitgeschrieben
- **Hilfe-Menü** — Anleitung (Manual) und Feature-Überblick (README) direkt im
  Programm lesbar
- **Übersichtsbilder** (eigener Reiter) — ADF-/HAADF-Survey-Bilder laden, die den
  **Ort der EELS-Messung** zeigen (Graustufen + Maßstab). Der **EELS-SI-Bereich**
  (grüne „Spectrum Image"-Box) wird automatisch erkannt und eingeblendet — aus
  **DigitalMicrograph-Tags** ebenso wie aus dem **Velox-EMD**-Import. Eine
  **Ergebnis-Karte** lässt sich halbtransparent **in die SI-Box einbetten** —
  **Overlay-Quelle** wählbar (volle **Quant-Karte** oder **ROI-Karte an ihrer
  echten Position**), **Modell** wählbar (z. B. Roh vs. PCA), **„(kein Overlay)"**
  schaltet ab. **„Farbbalken aus Karten-Reiter"** übernimmt Farbskala/Kontrast/
  Nullpunkt vom Karten-Reiter → Overlay und Einzelkarte direkt vergleichbar. Über
  den **Figuren-Editor** exportierbar und **mit der Session gespeichert**
- Session speichern/laden als **Ordner** (Signale/Karten als `.hspy`, Skalare als
  `session.json`) — HyperSpy-Signale lassen sich nicht mit pickle/dill speichern.
  **Alle Modelle** (Multi-Modell) werden mitgespeichert — Roh-Modelle eingebettet
  in `signal_hl.hspy`, PCA-Modelle in `signal_hl_pca.hspy` —, sodass kein langer
  Karten-Fit verloren geht; auch das PCA-Signal und die PCA-Parameter persistieren

Ausbaustufe 2 — **Quantifizierung**:

- **Mehrere Modelle je Session** — jedes mit eigenen Elementen, Fit-Bereichen,
  Kalibrierung und Karten (z. B. `Mo+S` und `Mo+N`, oder ein Roh- und ein
  PCA-Modell); Umschalten/Neu/Umbenennen/Löschen über die Modell-Auswahl
- Elemente eingeben, Mikroskop-Parameter (aus Metadaten vorbelegt, überschreibbar)
- **„Nur zum Fit"-Elemente** — werden mitmodelliert, aber aus den at%
  ausgeschlossen (z. B. C-Kontamination bei ~284 eV): korrigiert den Fit, ohne
  Fremdsignal als Probenbestandteil mitzuzählen
- **MLLS-Referenzspektrum** statt GOS (z. B. N-freies N0 für Mo, damit die
  Mo-M-Weißlinien nicht als Schein-N gefittet werden): Referenz aus einer
  gespeicherten Session, **Kreuzfaltung** (Probe ⊗ LL der Referenz, Referenz ⊗ LL
  der Probe → identische Auflösung + Mehrfachstreuung, auch bei schlechterer
  Referenz-Auflösung), Referenz-Pixel per **t/λ-Fenster**, **I₀-normiert**,
  **k-Faktoren aus bekannter Referenz-Zusammensetzung** (eigener S-Kalibrier-
  bereich) und **δ-Scan** (χ²/at% gegen den Energie-Versatz + unabhängige
  Kantenflanken-Anker, Versatz fest vorgebbar). Workflow: Manual §11
- **Kanten-Inspektor** — über eine unerklärte Stufe im Spektrum ziehen → Liste
  der Kandidaten-Elemente (Onset, Major/minor), per Klick in „Elemente" oder
  „Nur-Fit" übernehmbar
- `create_model(low_loss=...)` mit GOS-Auswahl (dft/hydrogenic/dirac), optional Feinstruktur
- **Fit-Signal wählbar: Roh oder PCA-entrauscht** (pro Modell). Für den bequemen
  Vergleich: **„→ auf PCA wiederholen"** legt einen PCA-**Zwilling** mit gleichen
  Einstellungen an und fittet ihn. *(Fit auf PCA ist umstritten — Zahlen aus dem
  Roh-Fit, PCA zum Vergleich/zur Interpretation)*
- **Fit-Warteschlange (Übernacht)** — mehrere Modelle mit je eigenen Einstellungen
  einreihen und **automatisch nacheinander** fitten. Pro Eintrag **ganze Karte**
  (+ Karten) **oder Pixel-Vorschau** (alle am selben Pixel, für schnellen
  Modell-Vergleich im Inspektor). Läuft seriell (thread-sicher); Fehler eines
  Modells überspringen statt stoppen; **„Abbrechen"** hält an, fertige bleiben
  erhalten. (Roh+PCA über Nacht: je ein Roh- und ein PCA-Modell einreihen.)
- **Fit-Bereiche**: mehrere, nicht-zusammenhängende Energiefenster (Textfeld `a-b, c-d`
  oder per **Maus** im Reiter „Bereiche wählen" aufziehen); auf die Datenachse begrenzt
- **Bereichs-Modus**:
  - *Automatisch (smart_fit)* — alle Bereiche in ein Feld; der Untergrund wird aus dem
    Teil vor der ersten Kante bestimmt
  - *Explizit* — getrennte Felder „Background-Bereich" und „Kanten-Bereiche"; pro Pixel
    wird der PowerLaw nur im Background-Fenster gefittet, fixiert, dann die Kanten gefittet
- **Untergrund separat fitten** (PowerLaw, aktuelles Pixel) per eigenem Button
- **„Fit interaktiv anzeigen"** öffnet HyperSpys Navigator (Daten/Modell/Komponenten/Residuum)
- Fit über die ganze Karte (`multifit`-äquivalente Pixelschleife) **mit Fortschrittsanzeige**
  oder nur am aktuellen Pixel (Vorschau); Methoden `smart` (robust) / `fast`
- Ergebnis-Karten je Element (Master-Kante je Element; Unterschalen sind in
  exspy an eine gemeinsame Intensität gekoppelt), umschaltbar **at% / Roh-Intensität
  / Unsicherheit σ(at%)** (Fehlerfortpflanzung aus der Fit-Standardabweichung)
- **Element-Auswahl je Karte** (Checkboxen) — nachträglich wählen, welche
  Element-Karten gezeigt/exportiert werden; optional **at% auf die sichtbaren
  Elemente renormieren** (z. B. Mo:S ohne N). Reine Anzeige, kein Neu-Fit
- **Kalibrierung (optional)** — Referenz-at% (EDX oder ideales Verhältnis) →
  relative Sensitivitäts-(k-)Faktoren, die Systematik wie den Mo-M-Kanten-Bias
  herausrechnen; k-Faktoren speicher-/ladbar für **Transfer** zwischen Proben
  (Referenzprobe → Zielprobe). Kein Neu-Fit nötig
- **Kartendarstellung**: Farbskala wählbar; **gemeinsame Normierung** über alle
  Elemente (vergleichbar); **Perzentil-Kontrast** (2–98 %); **Vakuum-Maske**
  (schwaches Signal ausblenden); **Glätten** (NaN-sichere Box, reine Anzeige —
  Mittelwerte/CSV bleiben roh); **Nullpunkt-Kappung** (vmin=0, nur Anzeige);
  **Maßstabsbalken** (aus dm4-Kalibrierung);
  **RGB-Komposit** (bis zu 3 Elemente in einem Bild); **Linienprofil** (Linie ziehen
  → Konzentrationsverlauf aller Elemente entlang der Linie); **Spaltenzahl** wählbar,
  Kartenfläche **scrollbar** (viele Elemente bleiben lesbar). Dicke-Map: Farbskala-Wahl
- **Dicke-Korrelation** (Diagnose) — Streudiagramm + Pearson-`r` jeder Karte gegen
  die Dickenkarte (t/λ). Zeigt, ob eine at%-Karte (v. a. eine PCA-Karte) ein
  dickenkorreliertes Muster trägt; zusammen mit „Glätten" lässt sich echte Physik
  (Mehrfachstreuung) von einem PCA-Artefakt trennen. Optional ein **ROI-Rechteck**
  auf einer Karte ziehen → gilt featuregenau für alle Streudiagramme gleichzeitig
- **Dicken-Normierung** von Intensitätskarten (Quant-, ROI- und Kombinieren-
  Reiter; reine Anzeige): **I / t** (∝ Volumendichte) oder **Abweichung vom
  Dicken-Trend in %** (robuster Fit I ≈ a·t + b je Element, fängt Deckschichten
  ab) — macht lokale An-/Abreicherung um Poren sichtbar, ohne at%-Normierung.
  Wirkt auch auf RGB, Linienprofil, CSV, Figur-Editor und Übersichtsbild-Overlay
- **Pixel ausschließen** (Rechteck/Polygon-Editor, mit der Session gespeichert) —
  z. B. die Pt-Schutzschicht der FIB-Lamelle: raus aus Anzeige, Mittelwerten,
  summary.csv, Dicken-Trend, Dicke-Korrelation, Kalibrierung, Anker-Faktor und
  Overlay; gilt für Quant-, ROI- (verschoben) und kombinierte Karten.
  **Glätten** auch im ROI- und Kombinieren-Reiter
- Fit-Vorschau (summierte Daten vs. Modell)
- Export: Bilder über den Figuren-Editor **oder** **Daten als CSV** (je Karte
  Spalten x, y, Wert + `summary.csv` mit Statistik je Element: Mittel/Median/maskiert)
- Berichteter Mittelwert berücksichtigt die **Vakuum-Maske** (robuster)

> Hinweis Geschwindigkeit: Die **Feinstruktur** verlangsamt den Fit ~17× (≈50 s/Pixel
> statt ≈3 s) und ist für at%-Karten nicht nötig — daher standardmäßig aus.

Ausbaustufe 3 — **Plasmon-Analyse**:

- Lorentz-Fit am **dekonvolvierten** Low-Loss (Fit-Bereich per Maus/Feld, Startposition)
- Fit über die ganze Karte (mit Fortschritt) oder aktuelles Pixel
- **Plasmonenergie-Karte** (Lorentz-Zentrum) und **Elektronendichte** = E_p² × Konstante
  (Konstante editierbar, Elektronendichte ohne Neu-Fit neu berechenbar)
- Farbskala-Wahl, Bildexport

Ausbaustufe 4 — **Pixel-Inspektor**:

- Anklickbare 2D-Navigator-Karte (integriertes HL/LL oder vorhandene Ergebnis-Karten)
- Klick auf ein Pixel → zeigt die zugehörigen Kurven (HL, LL, gefittetes Modell);
  die **HL**-Kurve folgt dem globalen Roh/PCA-Schalter
- Die **Modellkurve wird pro Klick nur für dieses Pixel** ausgewertet (schnell,
  kein Ganzkarten-Vorablauf) — sie erscheint nur innerhalb der Fit-Bereiche
- **„Modell:"-Auswähler** — bei mehreren Modellen bestimmt er, welches Modell
  Kurve/Navigatoren/Kanten-Marker liefert, ohne das aktive Modell zu ändern
- **Kanten-Werkzeuge** am Pixel-Spektrum: Onset-Marker (inkl. aller Unterkanten),
  Kanten-Inspektor (Bereich ziehen → Kandidaten)
- **ROI-Mittel**: Rechteck auf dem Navigator ziehen → **sofort** gemitteltes
  **Signal + Modellkurve aus dem vorhandenen Fit** (kein Neu-Fit); alternativ
  **„ROI-Spektrum fitten"** für einen eigenen Neu-Fit (z. B. mit Feinstruktur) →
  at% ± σ des Bereichs
- **Netto-Kante / ELNES**: isolierte, nachbar-bereinigte Kantenform (voller Fit,
  Daten − Modell ohne das gewählte Element; oder klassisch Vorkanten-Power-Law)
  → **Bindungs-Fingerabdruck** (z. B. N₂ vs. Nitrid), Pore-vs-Matrix-Vergleich

Ausbaustufe 5 — **ROI-Karten** (eigener Reiter):

- Nur einen **Ausschnitt** pixelweise fitten (eigenes Modell) — ermöglicht teure
  Fits **mit Feinstruktur** auf kleinem Raum (z. B. um eine Pore), ohne die ganze
  Karte rechnen zu müssen
- ROI-Karten je Element (at% / Roh-Intensität / σ(at%)) mit den **gleichen
  Anzeige-/Export-Werkzeugen wie die Vollkarten** (Farbskala, gemeinsame Skala,
  Spalten, Element-Auswahl + at%-Renormierung, Kontrast, Vakuum-Maske, Maßstab,
  Nullpunkt, RGB, Figuren-Editor, CSV). Navigator/Karten in einem ziehbaren
  Splitter
- **Dickenkarte je ROI**: per Haken neben den ROI-Karten (eigene Farbskala,
  mitexportiert) oder über „Dickenkarte der ROI …" für jede ROI auch ohne
  Pixelkarte - Anzeige, Figuren-Editor, CSV (x, y, Wert)
- **Einbettung an der echten Position** ins Übersichtsbild (SI-Box) — im Reiter
  *Übersichtsbilder* über die **Overlay-Quelle „ROI-Karte"**

Ausbaustufe 6 — **Kombinieren** (eigener Reiter):

- Karten **mehrerer Modelle** zu einem Satz zusammenführen (Element → Quellmodell),
  z. B. **Mo/S** aus `Mo+S` und **N** aus `Mo+N`
- optional **Arithmetik** zwischen Modellen (A±B, Mittel) und **at%-Renormierung**
  über die zusammengeführten Elemente; volle Anzeige-/Export-Werkzeuge
- **skalengetreu**: bei at%-Renormierung/Intensität werden die **Intensitäten**
  der Quellmodelle (gleiche absolute Skala) gemischt und **einmal gemeinsam**
  normiert — keine Doppelnormierung schon je Modell normierter at%-Werte
- **Ankern/Konsistenz** auf ein gemeinsames Element (z. B. Mo): **Konsistenzkarte**
  `I_Ref/I_Anderes` als featuregenaue Diagnose (≈1 = konsistent) + optionale
  **skalare Anker-Korrektur** (referenziert die anderen Modelle auf die Ref-Skala)
- reine Anzeige-Zusammenstellung (kein eigenes Modell in der Session)

Ausbaustufe 7 — **Verhältniskarten** (Unterreiter *Verhältnisse* im Quant- und
ROI-Reiter):

- pixelweise **Z/N** (z. B. N/Mo, S/Mo) mit Zähler und Nenner **aus demselben
  Modell**; Nenner-Schwelle, Pixel-Ausschluss/t/λ-Fenster, Glätten der
  Intensitäten **vor** dem Teilen, optional k-Faktoren der Kalibrierung
- Mittelwert als **ΣZ/ΣN**; **Homogenitäts-Kennzahl** = Streuung der Pixel /
  Pixelrauschen aus Nachbardifferenzen (≈ 1 → homogen im Rahmen des Rauschens),
  zusätzlich **je Binning** (2×2, 4×4, 8×8) → ab welcher Längenskala Variation
  auftritt
- **Korrelation mit der Dickenkarte** auf denselben Blöcken (r, robuster Trend,
  Streuung/Rauschen nach Abzug des Dickentrends) + Dialog mit Karten,
  Abweichung vom Trend und Streudiagramm, CSV der Blöcke
- **Normierung** auf den eigenen Wert oder einen **Referenzwert**, auch direkt
  aus dem Session-Ordner einer **anderen Probe** (mit Herkunft im Protokoll)
- **Festhalten** mit Status (aktuell/veraltet), CSV, Abschnitt in der
  Zusammenfassung + Methods-Text; **feste Farbskala** (min/max) für den
  Proben-Vergleich (auch Figuren-Editor/Overlay)

Außerdem: Die **Dicken-Map** zeigt jetzt `t/λ` und (bei gegebener MFP/Dichte) die
echte Dicke `t` in nm **untereinander**.


## Installation (Umgebung)

Die conda-Umgebung ist in `environment.yml` beschrieben (Kernpakete mit
festen Versionen). Auf einem neuen Rechner:

```powershell
conda env create -f environment.yml
```

Bestehende Umgebung nachziehen (z. B. neues Paket): `conda env update -n HyperSpy -f environment.yml`.

## Starten

In der HyperSpy-conda-Umgebung:

```powershell
# bequem ueber das Skript
./run_gui.ps1
```

oder manuell:

```powershell
& "C:\Users\uk008135\AppData\Local\miniconda3\envs\HyperSpy\python.exe" -m eels_app.main
```

In VS Code: Run-and-Debug-Konfiguration **„EELS GUI starten"** auswaehlen und F5.

## Als Windows-Programm (exe) bauen

Fuer Rechner ohne Python: `build_exe.ps1` baut mit PyInstaller den Ordner
`dist\EELS-Auswertung\` (~630 MB) mit `EELS-Auswertung.exe`. Den ganzen Ordner
weitergeben (z. B. als ZIP); auf dem Zielrechner ist keine Installation noetig.

1. Einmalig eine eigene Build-Umgebung anlegen (die Arbeitsumgebung bleibt
   unberuehrt):
   ```powershell
   conda create -n EELS-build -c conda-forge python=3.11 hyperspy=2.4.0 exspy=0.3.2 `
     pyqt=5.15 matplotlib=3.10 numpy=2.4 h5py dask numba scipy scikit-image `
     markdown-it-py=4.3 pooch pyinstaller
   ```
2. `./build_exe.ps1` (Fehlersuche: `./build_exe.ps1 -Console`, mit Konsolenfenster).
3. Pruefen: `dist\EELS-Auswertung\EELS-Auswertung.exe --selftest <Ordner mit LL.dm4 + HL.dm4>`
   testet ohne Fenster EELS-Plugin, GOS, Hauptfenster, Laden, Fit, at%-Karten und
   Speichern/Laden (Exitcode 0 = bestanden).

Hinweise: Die GOS-Datenbank „dft" (~41 MB) wird mitgepackt, wenn sie im lokalen
pooch-Cache liegt (also nach mindestens einem Fit in der Entwicklungsumgebung);
der erste Fit braucht dann kein Internet. Ohne Konsole schreibt die exe ihre
Ausgaben nach `%LOCALAPPDATA%\EELS-Auswertung\eels.log`. Konfiguration:
`packaging/eels.spec`, Starter: `packaging/launch_eels.py`.

## Aufbau

```
eels_app/
  core/                GUI-unabhaengige Logik (testbar)
    session.py         EELSSession: Multi-Modell-Datenmodell + Speichern/Laden
                       (Ordner: .hspy je Signal, session.json fuer Skalare)
    preprocessing.py   Laden, ZLP, Dicke, Dekonvolution, PCA-Rauschfilter
    velox.py           Parser fuer Thermo-Fisher/Velox-.emd (Dual-EELS + Survey)
    quantification.py  Modell, GOS, Fit, at%-/Intensitaets-Karten, Kalibrierung,
                       ROI-Fit, map_correlation/smooth_map (Diagnose)
    inspect.py         Navigator/Pixel-Kurven, ROI-Mittel-Modell (ohne Neu-Fit)
    plasmon.py         Lorentz-Fit -> Plasmonenergie/Elektronendichte
    edges.py           annotations.py   export.py (CSV)
    worker.py          QThread-Worker (+ Fortschritt), haelt die GUI responsiv
    power.py           runtime.py       (wach halten / dask-Fix)
  ui/
    main_window.py     Hauptfenster (Tabs, Toolbar Roh/PCA, Protokoll, Save/Load)
    preprocess_tab.py quant_tab.py plasmon_tab.py inspect_tab.py
    roi_tab.py reference_tab.py combine_tab.py         (die Reiter)
    correlation_dialog.py  Diagnose-Dialog „Dicke-Korrelation"
    map_display.py     wiederverwendbares Karten-Panel (ROI-Karten)
    mpl_canvas.py figure_editor.py figure_render.py    (Canvases + Figuren-Editor)
    edge_tools.py layout_helpers.py notes_dialog.py settings.py
  main.py              Einstiegspunkt
```

## Hinweis zur Umgebung

In dieser Installation ist das Paket `distributed` defekt (SSL-/Zertifikat-
Fehler beim Import von `tornado`). `eels_app/core/runtime.py` faengt das ab
und laesst dask lokal rechnen. Das ist nur ein Workaround — der saubere Fix
waere, `distributed`/`tornado` in der Umgebung zu reparieren oder zu
deinstallieren, falls es nicht gebraucht wird.
```
```

## Lizenz

Copyright (C) 2026 Tizian91

Dieses Programm ist freie Software: Sie koennen es unter den Bedingungen der
**GNU General Public License Version 3** (oder, nach Ihrer Wahl, jeder
spaeteren Version), wie von der Free Software Foundation veroeffentlicht,
weitergeben und/oder veraendern. Es wird in der Hoffnung verbreitet, dass es
nuetzlich ist, aber **ohne jede Gewaehrleistung**. Details: [`LICENSE`](LICENSE).

Verwendete Fremdkomponenten (u. a. HyperSpy, exspy, PyQt5, Qt) und die
mitgelieferte GOS-Datenbank (Segger, Guzzinati, Kohl, CC BY 4.0) sind in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) aufgefuehrt.
