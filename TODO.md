# TODO / Feature-Backlog

Priorisierte Wunschliste (Stand aktuelle Sitzung). Status: [ ] offen,
[~] in Arbeit, [x] erledigt.

## Erledigt (diese Sitzung)
- [x] **Tabellen-/CSV-Export** — Karten als 2D-Gitter + `summary.csv`
      (Mittel/Median/maskiert), Button „Daten exportieren (CSV)".
- [x] **ROI-gemitteltes Spektrum + Fit** — Rechteck auf dem Navigator ziehen → HL
      mitteln → gemitteltes Spektrum mit Quant-Einstellungen fitten (Pixel-
      Inspektor, Zeile „ROI"), mit at% ± σ.
- [x] **Kompositionskarte in den Survey einbetten** — Karte halbtransparent an
      der „Spectrum Image"-SI-Box (Reiter Übersichtsbilder, „Karte einblenden");
      Deckkraft/Farbskala wählbar, Export erhält das Overlay.
- [x] **Unsicherheits-/Fehlerabschätzung** der at% — Fehlerfortpflanzung aus der
      Fit-Standardabweichung: ROI-Fit „at% ± σ", Karten-Modus „Unsicherheit σ(at%)".
- [x] **ROI-Karten-Reiter** — nur einen Ausschnitt pixelweise fitten (eigenes
      Modell, z. B. mit Feinstruktur um eine Pore) + Karten je Element +
      **Einbettung an der echten Position ins Übersichtsbild** (SI-Box).
      **Mit der Session gespeichert** (Unterordner `roi/`, ein ROI je Session,
      neuer Fit überschreibt). *(erledigt)*
- [x] **ROI-Karten: volle Anzeige-Werkzeuge** — gemeinsames `MapDisplayPanel`
      (Farbskala/gemeinsame Skala/Spalten/Element-Auswahl+at%-Renorm/Kontrast/
      Maske/Massstab/Nullpunkt/RGB/Figuren-Editor/CSV) wie bei den Vollkarten;
      Navigator/Karten in ziehbarem Splitter. **„Auf Übersicht" in den Reiter
      Übersichtsbilder integriert** (Overlay-Quelle Quant-Karte ODER ROI-Karte).

## Offen
- [ ] **Robuste Karten-Statistik** — Median + ROI-Mittelwert für die berichtete
      Zusammensetzung. *(teilweise: CSV hat Median, angezeigter Mittelwert
      respektiert die Vakuum-Maske; GUI-Median-Umschaltung + ROI-Statistik folgen)*

## ROI als Objekt
- [x] **Schritt 1** — benannte ROIs (Liste, Navigator-Anzeige, Speichern),
      Mittelspektrum-Fit je ROI × Modell, Ergebnistabelle + CSV, Bericht.
- [x] **Schritt 2** — Pixel-Inspektor: nur noch Anzeige benannter ROIs
      (Kästen, Ansicht „ROI: Name"), kein eigenes Rechteck/Fit/ELNES.
- [x] **Schritt 3** — ELNES im ROI-Reiter (immer ROI-Mittel), ROI „Gesamte
      Karte" (respektiert Ausschluss), Pixelzahl + S/N, Warnung < 9 px,
      Overlay mehrerer ROIs.
- [x] **Schritt 4** — Pixelkarten je ROI × Modell speichern/auswählen
      (roi_maps/), Tabelle + Auswahl, Übersichtsbild-Overlay wählt ROI · Modell,
      alte roi/-Sessions werden migriert.
- [x] **t/λ-Fenster je ROI** (Median ± % oder absolut) + Pixel-Ausschluss in
      allen ROIs; verworfene Pixel magenta im Navigator.
- [x] **Fensterkarte** (Zwei-Fenster-Methode, ohne Modell) mit Warnung bei
      überlappenden Kanten.
- [ ] Optional: „Auswahl als ROI speichern" direkt im Pixel-Inspektor.
- [ ] MLLS-Referenz aus einer benannten ROI erzeugen.

## PCA (Bewertung + Interpretation)
- [x] **PCA-Bewertung** — Struktur-Kriterium, Gavish-Donoho-Rauschschwelle,
      Knick, Reiter PCA-Kennzahlen / PCA-Komponenten / PCA-Residuum.
- [x] **PCA ab (eV)** — Artefakt-Kanäle am Spektrumanfang von der Zerlegung
      ausschließen (bleiben im PCA-Signal roh).
- [x] **Dicken-Korrelation je Komponente** (Loading vs. t/λ) in Galerie,
      Kennzahlen und Hinweis.
- [x] **ROI-Gegenprobe** — Karte (Roh/PCA) vs. Fit der Rohdaten-Summe im
      selben ROI, Warnung bei > 2 at% bzw. 2σ.
- [ ] **Stabilitätstest n vs. n+2** — Elementkarten/at% mit beiden n rechnen,
      Differenzkarte; strukturlos → n reicht.
- [ ] **Drift-Hinweis** — Factor vs. Ableitung des Mittelspektrums korrelieren
      → „Energie-Alignment empfohlen".
- [ ] **Pixelweise Normierung vor der PCA** (Vorkantenfenster oder LL-Intensität)
      → Dicke dominiert die Komponenten weniger.
- [ ] **Fourier-Ratio-Dekonvolution des HL** — entfernt Mehrfachstreuung
      (physikalisch sauberster Weg gegen Dickeneffekte).
- [ ] **NMF/BSS** auf den ersten n Komponenten — besser deutbare Komponenten.
- [ ] PCA-Galerie/Residuum-Plots im Figuren-Editor bearbeitbar machen.
- [ ] Echter (kleiner) Datensatz als Testfall (`Sample/` fehlt im Repo).

## Später (bewusst zurückgestellt)
- [ ] **Multiprocessing-Kartenfit über Bild-Kacheln** — Fit ist single-threaded;
      Kacheln auf mehrere Prozesse. **Zurückgestellt (hohes Risiko):** HyperSpy-
      Signale/Modelle sind nicht pickle-bar → Fit-Pfad muss umgebaut werden
      (rohe ndarrays rein, Intensitäts-/σ-Arrays raus, Modell im Hauptprozess
      rekonstruieren inkl. `intensity.map`); Windows-„spawn" re-importiert alles;
      kaputtes `distributed`; Startwert-Weitergabe vs. serieller Fit; Fortschritt
      per IPC. Bei Umsetzung: opt-in + Fallback + gegen seriellen Fit validieren.
- [ ] **Klassische Zwei-Fenster-Quantifizierung** (Egerton, per-Kante-Untergrund)
      als Gegencheck zum Modell-Fit. **Neuer Workflow** (eigener Modus/Reiter) →
      bewusst später angehen.

- [x] **Netto-Kante / ELNES** — isolierte Kantenform (Fit ohne das gewählte
      Element → Residuum), gezoomt + Marker, Pore-vs-Matrix-Vergleich; für
      Bindungs-Zustand (N₂ vs. Nitrid). Pixel-Inspektor, Knopf „zeigen (ELNES)".
      *(erledigt)*

## Ideen (nicht angefordert)
- [ ] Dicke-Qualitätsmaske (t/λ ≳ 1 markieren/ausblenden).
- [ ] GUI-Umschaltung Mittel/Median (Rest der robusten Karten-Statistik).
