# EELS-Auswertung — Anleitung zur Quantifizierung

Schritt-für-Schritt von den Rohdaten bis zu den fertigen Atomprozent-Karten.

---

## 0. Programm starten

- Im VS-Code-Terminal: `./run_gui.ps1`
  (oder Run-and-Debug → **„EELS GUI starten"** → F5)
- Es öffnet sich das Fenster mit den Reitern **Vorverarbeitung**,
  **Quantifizierung**, **Plasmon**, **Pixel-Inspektor**, **ROI**,
  **Übersichtsbilder** und **Kombinieren**.
- In der **Werkzeugleiste** oben sitzt der Umschalter **„HL-Anzeige: PCA-
  entrauscht"** (auch im Menü **Ansicht**). Er ist erst aktiv, nachdem du in der
  Vorverarbeitung ein PCA-Signal erzeugt hast (§3b), und schaltet in allen
  HL-Graphen (Pixel-Inspektor, ROI-Mittel) zwischen **Rohdaten** und
  **PCA-entrauscht** um — nur die Anzeige, der Fit bleibt auf den Rohdaten.
- Unten liegt das **Protokoll**, in dem jeder Schritt mitgeschrieben wird.
- Oben rechts der Knopf **„📝 Proben-Info …"** öffnet ein freies **Markdown**-
  Notizfeld (Tabellen, Listen …) — halte hier alles zur Probe fest (Herkunft,
  Präparation, **EDX-Referenz mit Linien/Bedingungen**, Messparameter). Es wird
  **mit der Session gespeichert**. **Tief-/Hochstellen** (z. B. MoS₂, E²) über die
  Knöpfe oder direkt mit `<sub>…</sub>` / `<sup>…</sup>`; **LaTeX (`$…$`) wird
  nicht unterstützt**.
- Über das Menü **Hilfe** ist diese **Anleitung** (und der README-Überblick)
  jederzeit im Programm nachlesbar.

> Während einer Berechnung hält das Programm den PC wach (kein Ruhemodus) und
> sperrt parallele Aktionen. Langlaufende Fits (ganze Karte, PCA-Zwilling) lassen
> sich über den **„Abbrechen"**-Knopf in der Statusleiste stoppen — der Abbruch
> greift nach dem aktuell gefitteten Pixel (Teilergebnisse werden verworfen).

---

## 1. Daten laden (Reiter *Vorverarbeitung*)

1. **„Low-Loss laden …"** → deine `LL.dm4`
2. **„High-Loss laden …"** → deine `HL.dm4`

Das Low-Loss-Spektrum erscheint rechts. Der zuletzt genutzte Ordner wird
gemerkt. Beide Signale werden komplett in den Speicher geladen (nicht vom
Server nachgeladen). Unterstützt werden `.dm3/.dm4`, `.hspy`, `.emd`, `.msa`.

### Thermo-Fisher / Velox-`.emd` (Dual-EELS in einer Datei)

**„Velox-EMD laden (EELS + Survey) …"** liest eine Velox-`.emd` in **einem
Schritt**: die **EELS-Spektrenbilder**, **alle HAADF-Bilder** und die **grüne
SI-Bereichsmarkierung**. **Energieachse** und **Mikroskop-Parameter** kommen aus
den Velox-Metadaten — danach läuft alles wie bei DM-Daten. *(Die LL/HL-Knöpfe
erkennen `.emd` ebenfalls.)*

> **HAADF-Bilder (Reiter Übersichtsbilder, §8b):** Geladen werden das niedrig
> vergrößerte **„SI Survey (HAADF)"** (mit der grünen SI-Box — der Kontext, *wo*
> auf der Lamelle gemessen wurde) **und** das kleine **„SI-HAADF Scanfläche"**
> (das simultan zum Spektrenbild aufgenommene HAADF der Messfläche selbst — genau
> die Ansicht, die Velox als „HAADF" zeigt). Zwischen beiden wechselst du dort
> über **„Bild:"**.

**DualEELS / mehrere Energiefenster:** Velox nimmt oft **zwei Energiefenster**
auf (z. B. ein weites **−34…312 eV**-Fenster mit **ZLP + S-L + Mo-M** und ein
separates **Mo-L-Fenster** bei ~2466 eV; der Bereich dazwischen wird nicht
gemessen). Enthält ein Fenster **sowohl den ZLP als auch Kernverlust-Kanten**,
wird es als **Low-Loss *und* High-Loss** geladen (dasselbe Fenster in beiden
Rollen — das Programm braucht die Aufteilung, das Fenster liefert beides: ZLP für
Ausrichtung/Dicke, Kanten für die Quantifizierung). Gibt es **weitere HL-Fenster**
(z. B. Mo-L), erscheint der Auswähler **„HL-Fenster:"** — damit schaltest du das
aktive High-Loss um (danach ggf. neu fitten).

> Für das **S:Mo-Verhältnis** brauchst du das weite Fenster als High-Loss (nur
> dort liegt **S-L** bei 165 eV); das **Mo-L**-Fenster allein liefert kein
> Verhältnis (kein S), ist aber der sauberere Mo-Nachweis (kein Weißlinien-
> Problem). Hinweis: Wenn Low-Loss und High-Loss **dasselbe** Fenster sind, lass
> **„Low-Loss einbinden"** (§4d) bei dickeren Proben ggf. aus (sonst Selbst-
> Faltung); bei dünnen Proben ist der Effekt vernachlässigbar.

> HyperSpy allein kann diese Dateien nicht lesen, wenn EDX-Daten (sparse)
> enthalten sind — der eingebaute Parser umgeht das und liest die EELS-Daten
> direkt.

> **Intensitätskalibrierung:** Velox speichert **Rohwerte** mit einem
> Dunkelniveau (z. B. 100 pro Kanal) und legt die Umrechnung in den Metadaten
> ab (`IntensityScale`/`IntensityOffset`, z. B. Wert = (roh − 100)/12). Der
> Parser wendet sie beim Laden an. **Ältere Sessions**, die vor dieser Korrektur
> aus einer `.emd` gespeichert wurden, tragen noch den konstanten Sockel (er
> verfälscht t/λ, Untergrund, at%, Low-Loss-Faltung, Plasmon) — beim Laden
> erscheint eine **Warnung**: dann die `.emd` neu laden und neu auswerten.
> **DM-Dateien sind nicht betroffen.**

### Metadaten / Messparameter (für Publikationen)

Knopf **„Metadaten / Messparameter …"** (unter den Lade-Knöpfen) oder **Datei →
Metadaten / Messparameter …**. Nicht-modales Fenster mit zwei Reitern:

- **Übersicht (Publikation)** — die Angaben, die in einem EELS-Methods-Teil
  üblich sind, nebeneinander für **Low-Loss** und **High-Loss**, mit Quelle und
  Hinweis. Spalte **„Paper"**: **● Pflicht** / **○ empfohlen**. Fehlende Werte
  sind **orange** (Pflicht) bzw. grau markiert; oben steht, welche Pflicht-
  angaben **fehlen**.
  **Spalte „Manuell (Vorrang)"** (Doppelklick): hier trägst du ein, was die
  Dateien nicht oder falsch liefern — **separat gemessene Energieauflösung**,
  **Strahlstrom** (z. B. „150 pA" → daraus wird die **Dosis** berechnet),
  **geprüfte Winkel**, bei Velox das **Spektrometer**. Mit Einheit eingeben.
  Manuelle Werte haben in Übersicht und Zusammenfassung **Vorrang**, werden mit
  der Session gespeichert und wirken **nicht** auf den Fit (dafür die
  Mikroskop-Parameter im Quant-Reiter, §4b).
  **Als Markdown kopieren** / **Speichern …** für Laborbuch oder Paper.
- **Alle Metadaten** — der komplette Baum (`metadata` = was der Fit benutzt,
  `original_metadata` = Rohtags der Datei, bei Velox entpackt) für Low-Loss,
  High-Loss und die Übersichtsbilder, mit **Suchfeld** (Schlüssel UND Werte,
  z. B. „dispersion", „aperture", „detector") und **Auswahl kopieren**.

**Was in einem Paper zu EELS üblicherweise steht** (und wo es herkommt):

| Angabe | Quelle |
|---|---|
| Mikroskop, Beschleunigungsspannung, STEM, Quelle (Cold-FEG/Monochromator) | Datei (DM: *Microscope Info*; Velox: *Instrument/Optics*) |
| Konvergenz- α und Sammelhalbwinkel β | Datei — **bei DM von Hand eingetragen, prüfen!** (β hängt an Kameralänge + Blende) |
| Spektrometer, Detektor/Kamera | Datei (Velox nennt das Spektrometer nicht → manuell) |
| Dispersion (eV/Kanal), Energiebereich | Energieachse |
| **Energieauflösung** (ZLP-FWHM) | **steht nicht in der Datei** → aus dem Low-Loss **gemessen** (Mittel ± σ über die Pixel) |
| Belichtung je Spektrum, SI-Größe, Pixelgröße | Datei / Achsen |
| Strahlstrom → **Dosis** (e⁻/Å²) | Velox: ja; DM: meist 0 (nicht erfasst) → messen/angeben |
| Dicke t/λ (+ λ-Quelle) | Vorverarbeitung §3 |
| Auswertung: ZLP-Ausrichtung, PCA, Untergrundmodell + Fenster, Mehrfachstreuung (Fourier-Log **oder** Faltung mit Low-Loss), GOS-Typ, Kanten/Fit-Bereiche, Feinstruktur, Onset-Verschiebungen, k-Faktoren, Unsicherheiten, Software-Versionen | **Auswertungs-Zusammenfassung** (§9a) |

**An der Messsitzung selbst festhalten** (steht in keiner Datei verlässlich):
1. **Energieauflösung** — eigenen ZLP im **Vakuum**, gleiche Dispersion, **kurze
   Belichtung** (keine Sättigung) aufnehmen und dessen FWHM notieren.
2. **Strahlstrom** — messen (Schirm/Velox) und notieren (→ Dosis).
3. **α und β** prüfen — β ergibt sich aus Kameralänge + Spektrometerblende,
   α aus C2-Blende/Sondenmodus; in DM werden sie von Hand eingetragen.

Diese Werte dann in der Spalte **„Manuell"** eintragen.

> ⚠️ **Energieauflösung kritisch lesen:** Liegt sie nahe der Kanalbreite, ist sie
> **abtastbegrenzt**. Beim **zählenden K3** kann ein intensiver ZLP **sättigen**
> und breiter erscheinen — die gemessene FWHM ist dann eine **Obergrenze**; die
> echte Auflösung besser separat (kurze Belichtung, im Vakuum) bestimmen. Haben
> nur wenige Spektren einen ZLP (zu kurze Belichtung), sagt das Fenster es.
>
> **DM-Eingabefelder** (Probe, Winkel) sind oft **veraltet** — z. B. stand in den
> MoS₂-Beispieldaten „Mg20Ni" als Probe.

---

## 2. Zero-Loss-Peak ausrichten (Pflicht)

Der ZLP muss exakt auf 0 eV liegen — Grundlage für alles Weitere.

1. Im Low-Loss-Plot mit der **Maus** den orangefarbenen Bereich um den ZLP
   ziehen (typisch **−5 bis 5 eV**) — oder die Felder **Start/Stop** nutzen.
2. Optionen:
   - **kalibrieren** (an) — setzt den ZLP auf 0 eV
   - **High-Loss mit ausrichten** (an) — verschiebt das HL synchron mit
   - **Iterationen** = 2 (robuster)
3. **„ZLP ausrichten"** klicken.

Damit ist das High-Loss energiekalibriert — Voraussetzung für die Kanten.

---

## 3. Dicke bestimmen (optional, empfohlen)

Nur zur Information/Qualitätskontrolle — für die Quantifizierung nicht zwingend.

1. Optional **Mittlere freie Weglänge (nm)** und/oder **Dichte (g/cm³)**
   eintragen (leer = nur relatives t/λ).
2. **„Dicke bestimmen"** → Reiter **Dicke-Map** zeigt t/λ und (bei MFP/Dichte)
   die echte Dicke t in nm, untereinander. Farbskala oben wählbar.

> Für sehr dicke Proben (t/λ ≳ 1) wird die Quantifizierung ungenauer.

---

## 3a. Fourier-Log-Dekonvolution (optional)

Entfernt die **Mehrfachstreuung** aus dem Low-Loss-Arbeitsbereich (Entfaltung mit
dem ZLP) — nützlich, wenn dickenabhängige Plural-Scattering-Effekte stören.
Voraussetzung: **ZLP ausgerichtet** (§2, der ZLP wird dabei isoliert).

1. **Start/Stop (eV)** des Low-Loss-Bereichs setzen (typisch **−5 bis 120 eV**).
2. **„ZLP nach Dekonvolution hinzufügen"** (an) — behält den ZLP im Ergebnis.
3. **„Dekonvolution"** → Reiter **Dekonvolviert** zeigt das entfaltete Spektrum.

> Für die reine at%-Quantifizierung ist das meist **nicht** nötig (der Fit bindet
> die Mehrfachstreuung über „Low-Loss einbinden" ein, §4d). Sinnvoll v. a., wenn
> du dickenkorrelierte Muster in den Karten reduzieren willst (vgl. §7,
> „Dicke-Korrelation").

---

## 3b. PCA-Rauschfilter (optional)

Reduziert das **Rauschen** im High-Loss-Spektrenbild per Hauptkomponenten-
Zerlegung (PCA): Man behält nur die signifikanten Komponenten (Signal) und wirft
die rauschdominierten weg. **Das Rohsignal bleibt unangetastet** — das entrauschte
Signal wird separat gehalten und ist überall optional zuschaltbar.

1. **„PCA-Zerlegung berechnen"** — zerlegt das HL-SI (Poisson-Normierung für
   Zähldaten ist Standard). Rechnet noch nichts um. **„PCA ab (eV)"** schließt
   optional die ersten Kanäle aus — sinnvoll, wenn eine Komponente nur aus einer
   Spitze ganz am Spektrumanfang besteht (Detektorrand oder Rand nach dem
   ZLP-Alignment). Diese Kanäle bleiben im PCA-Signal roh.
2. **n bestimmen.** Unter dem Feld *Komponenten n* stehen drei automatische
   Hinweise; **„Vorschlag übernehmen"** setzt n auf das Struktur-Kriterium.
   Zur Kontrolle gibt es drei Reiter (die rote Linie markiert jeweils das
   gewählte n und wandert beim Ändern mit):
   - **PCA-Scree:** erklärte Varianz je Komponente (logarithmisch). Am **Knick**
     zwischen steilem Abfall (Signal) und flachem „Geröll"-Schwanz (Rauschen)
     liegt das sinnvolle n. Eingezeichnet: geschätzter Knick (orange), die
     **Rauschschwelle** nach Gavish-Donoho (punktiert; alles darüber ist
     statistisch mehr als Rauschen) und der Struktur-Vorschlag (grün).
   - **PCA-Komponenten:** je Komponente die räumliche **Karte** (Loading) und das
     **Spektrum** (Factor), seitenweise. *Echtes Signal:* Karte zeigt
     Probenstruktur (Partikel, Ränder, Dickengradient, Kontamination), Spektrum
     zeigt Kanten oder Verläufe. *Rauschen:* Karte wie Salz und Pfeffer,
     Spektrum nur hochfrequentes Zittern. Grün = behalten (≤ n).
   - **PCA-Kennzahlen:** dieselbe Beurteilung als Zahl. *Karte:* Korrelation
     benachbarter Pixel — Rauschen ≈ 0, Struktur deutlich > 0 (Hauptkriterium,
     daraus der Vorschlag: n endet vor den ersten zwei strukturlosen Karten).
     *Spektrum:* Korrelation benachbarter Kanäle — nur Zusatzindiz, weil der
     Detektor auch Rauschen über Nachbarkanäle etwas verschmiert.
     *Dicke* (nur wenn die t/λ-Karte bestimmt ist, §3): Korrelation der Karte
     mit t/λ. Die stärksten Komponenten sind fast immer **dickengeprägt**
     (Intensität, Mehrfachstreuung) — das ist echtes Signal und gehört zum
     Entrauschen dazu, ist aber **keine chemische Phase**. Komponenten mit
     Struktur, aber kleiner Dicken-Korrelation sind die chemisch interessanten.
   Im Zweifel **1–2 Komponenten mehr** nehmen: etwas mehr Restrauschen schadet
   weniger als eine weggeschnittene echte Komponente.
3. **Komponenten n** wählen → **„Entrauschtes HL rekonstruieren"**.
4. Reiter **PCA-Residuum** prüfen (öffnet sich automatisch): Residuum = Roh − PCA.
   - Die **Karte** (χ² pro Kanal; ≈ 1 bei reinem Zählrauschen) darf **keine
     Probenstruktur** zeigen. Ein Fleck/Partikel darin heißt: dort wurde echtes
     Signal weggefiltert → **n zu klein**.
   - Das **Spektrum** mittelt das Residuum über die 2 % auffälligsten Pixel.
     Rauschen mittelt sich weg; eine **Kanten-Silhouette außerhalb des grauen
     ±3σ-Bands** ist verlorenes Signal.
   - Optional ein **Energiefenster** um die interessierende Kante setzen und
     „Residuum berechnen" klicken (Start = Stop → ganzes Spektrum).
   Der Reiter **PCA vs. Roh** zeigt zusätzlich ein einzelnes Pixel (Bildmitte):
   verrauschte Rohkurve, glatte PCA-Kurve, Residuum.

Die Hinweise (Struktur-Vorschlag, Knick, Rauschschwelle) landen im Protokoll und
in der Auswertungs-Zusammenfassung.

> **Integriert sieht man den Effekt nicht** — über alle Pixel summiert mittelt
> sich das Rauschen ohnehin weg. Der Entrausch-Effekt ist **nur pro Pixel**
> sichtbar (deshalb der Einzelpixel-Vergleich).

**Anzeigen des PCA-Signals:** Der Umschalter **„HL-Anzeige: PCA-entrauscht"**
(Werkzeugleiste / Menü **Ansicht**) ist jetzt aktiv. Angehakt zeigen der
**Pixel-Inspektor** und die **ROI-Mittel** (§8) das entrauschte statt des rohen
Signals — reine Anzeige zur **Interpretation**, der Fit bleibt auf den Rohdaten.

> ⚠️ **PCA zum Interpretieren, nicht blind zum Quantifizieren.** Für at%-Zahlen
> ist der Roh-Fit maßgeblich (§4d „Fit-Signal"). Ein Fit **auf** PCA kann schwache
> Kanten wegdrücken und lässt die Fehlerbalken zu klein aussehen — mehr dazu in
> §4d und §6 (PCA-Zwilling).

**Diagnose-Nutzen:** Der Scree-Plot verrät auch, ob eine schwache Kante (z. B.
**N-K**) überhaupt eine eigenständige Komponente über dem Rauschschwanz hat — ist
sie nur im Rauschen, ist ein vermeintliches N eher Überlapp-Artefakt (Mo-M₂,₃)
als echte Chemie.

---

## 4. Vorbereitung der Quantifizierung (Reiter *Quantifizierung*)

### Mehrere Modelle verwalten (Gruppe „Modelle", oben)

Eine Session kann **mehrere Quantifizierungsmodelle** halten — jedes mit
**eigenen** Elementen, Fit-Bereichen, Kalibrierung und Ergebnis-Karten. Typisch:
`Mo+S` und `Mo+N` als getrennte Modelle, oder ein Roh- und ein PCA-Modell
(§6). Über **„Aktives Modell"** wechselst du; **„+ Neu / Umbenennen / Löschen"**
verwalten die Liste. Alle folgenden Schritte (Elemente, Fit, Karten) beziehen
sich immer auf das **aktive** Modell. Andere Reiter (Pixel-Inspektor, Kombinieren,
Übersicht) können gezielt ein bestimmtes Modell lesen, ohne das aktive zu ändern.

### Modell-Vorlagen: dasselbe Modell für alle Proben

Damit verschiedene Proben **nachweislich mit identischen Einstellungen**
ausgewertet werden, lässt sich ein Modell als **Vorlage** speichern
(`*.eelsmodel.json`) und in jeder anderen Session wieder laden.

- **„Vorlage speichern …"** — sichert alles, was das Ergebnis beeinflusst:
  Elemente und Nur-Fit-Elemente, GOS, Low-Loss, Feinstruktur, Kantenenergie-
  Kalibrierung, Bereichs-Modus mit allen Bereichen, Fit-Methode, Fit-Signal
  (Roh/PCA), eingetragene Mikroskop-Werte und die k-Faktor-Kalibrierung.
  **Nicht** enthalten: Daten, Karten, Anzeige-Einstellungen und ein
  MLLS-Referenzspektrum (das separat über „Exportieren/Laden" läuft).
- **„Vorlage laden …"** — füllt alle Felder. Hat das aktive Modell schon
  Ergebnisse, wird ein **neues Modell** mit dem Namen der Vorlage angelegt;
  bestehende Fits werden nie überschrieben. Danach **„Modell erstellen"** und fitten.
- **Fingerabdruck:** Jede Vorlage hat eine 12-stellige Kennung, berechnet aus den
  Einstellungen selbst. Die Zeile unter den Knöpfen zeigt laufend an, ob die
  aktuellen Felder **noch exakt der Vorlage entsprechen** (grün ✓) oder davon
  **abweichen** (orange, mit Namen der geänderten Einstellung). Rein kosmetische
  Unterschiede (Leerzeichen, Reihenfolge der Elemente) ändern ihn nicht.
- Beim **„Modell erstellen"** wird Vorlage, Fingerabdruck und ggf. die Abweichung
  ins **Protokoll** geschrieben — so ist für jede Probe dokumentiert, mit welchem
  Modell sie ausgewertet wurde. Gleicher Fingerabdruck in zwei Auswertungen =
  dasselbe Modell.

> Mikroskop-Werte (Strahlenergie, Winkel) stehen mit in der Vorlage. Felder mit
> **0** bedeuten „aus den Metadaten der Datei" — wurden die Proben unter
> verschiedenen Bedingungen gemessen, die Werte in der Vorlage auf 0 lassen.

### 4a. Elemente
Feld **Elemente**: Symbole durch Komma getrennt, z. B. `N, Mo, S`. Diese
Elemente gehen in die **Atomprozent** (at%) ein.

Feld **Nur zum Fit (nicht in at%)**: Elemente, die zwar **mitmodelliert**
werden, aber **nicht** in die at% eingehen. Klassischer Fall: **Kohlenstoff**
(C-K bei ~284 eV) aus **Kontamination** oder dem Trägerfilm. Modellierst du C
nicht, wird sein Kantensignal fälschlich dem Untergrund oder benachbarten
Kanten zugeschlagen → verfälschte at%. Trägst du C hier ein, korrigiert das
Modell die C-Kante sauber, ohne dass C als „Probenbestandteil" mitgezählt
wird. In den **Roh-Intensitäts-Karten** erscheint C weiterhin.

> **Kantenpositionen in Spektren zeigen** (Häkchen darunter) blendet die
> Onset-Energien aller eingetragenen Elemente (auch der Nur-Fit-Elemente) als
> gestrichelte Linien ein — zum Abgleich, ob alle sichtbaren Kanten erklärt
> sind. Mit **„… auch alle Unterkanten"** werden zusätzlich die minoren
> Unterschalen gezeigt (z. B. **Mo-M₃ bei ~395 eV** neben N-K bei 401) — so
> erkennst du überlappende Kanten und ob ein Buckel wirklich zum vermuteten
> Element gehört.

### 4a′. Unbekannte Kante? — Kanten-Inspektor
Siehst du im Spektrum eine Stufe, die **keiner** deiner Elementkanten
entspricht, finde per Inspektor heraus, welches Element dort liegt:

1. Reiter **„Bereiche wählen"** → **„HL-Spektrum anzeigen/aktualisieren"**.
2. Dropdown **„Aufgezogener Bereich →"** auf **„Kanten-Inspektor"** stellen.
3. Mit der **Maus über die unerklärte Stufe** ziehen.
4. Ein Fenster listet die **Kandidaten-Kanten** nahe der Mitte (nach Nähe
   sortiert, mit Onset-eV und Major/minor). Solange das Fenster offen ist,
   werden **alle Kandidaten als rote Linien im Spektrum** eingeblendet — du
   siehst also direkt, welcher Kandidat auf dem Merkmal liegt. Je Eintrag zwei
   Knöpfe:
   - **„→ Elemente"** — nimmt das Element in die at%-Auswertung auf.
   - **„→ Nur-Fit"** — nimmt es nur zur Fit-Verbesserung auf (nicht in at%).

So identifizierst du z. B. die typische ~284-eV-Stufe als **C-K** und ordnest
Kohlenstoff mit einem Klick dem richtigen Feld zu.

### 4b. Mikroskop-Parameter
**„Werte aus Metadaten lesen"** — bei `.dm4`-Daten sind Strahlenergie,
Konvergenz- und Kollektionswinkel meist bereits hinterlegt. Nur überschreiben,
wenn du es besser weißt.

### 4c. Fit-Bereiche festlegen
Wechsle auf den Unter-Reiter **„Bereiche wählen"**:
1. **„HL-Spektrum anzeigen"** — zeigt das summierte High-Loss.
2. Mit der **Maus** die Energiefenster aufziehen. **Wichtig:** immer ein
   **Vorkanten-Fenster vor der ersten Kante** einschließen — daraus wird der
   Untergrund bestimmt.
3. Die Bereiche landen automatisch im Textfeld (mehrere möglich, z. B.
   `120-150, 150-520`).

### 4d. Modell-Einstellungen
- **GOS**: `dft` (genau, liegt lokal vor) — Standard belassen.
- **Low-Loss einbinden** (an) — korrigiert die Mehrfachstreuung.
- **Feinstruktur**: **aus** lassen! Sie verlangsamt den Fit ~17× und ist für
  at%-Karten nicht nötig.
- **Bereichs-Modus**:
  - **Automatisch (smart_fit)** — alle Bereiche in ein Feld; der Untergrund
    wird automatisch aus dem Teil vor der ersten Kante bestimmt. *(Empfehlung
    für den Start.)*
  - **Explizit** — getrennte Felder „Background-Bereich" und „Kanten-Bereiche"
    für volle Kontrolle (Untergrund wird separat gefittet und fixiert).
- **Fit-Signal**: **Roh** (Standard, empfohlen) oder **PCA-entrauscht**. Nur aktiv,
  wenn ein PCA-Signal vorliegt (§3b). Auf PCA zu fitten ist **umstritten**: es kann
  schwache Kanten wegdrücken und macht die Fehlerbalken (σ) zu klein. Für den
  bequemen Vergleich gibt es stattdessen den **PCA-Zwilling** (§6) — belasse hier
  im Normalfall **Roh**.
- **Referenzspektrum (MLLS) statt GOS**: ersetzt die GOS-Kanten ausgewählter
  Elemente (z. B. Mo) durch das **gemessene Spektrum einer Referenzprobe** ohne
  das gesuchte Element (N-freie Referenzprobe). Nötig, wenn eine schwache Kante (N-K) auf einer
  Kante liegt, deren Form das GOS nicht trifft (Mo-M-Weißlinien → Schein-N).
  Knöpfe **„Aus Session erzeugen …"** (mit **Kreuzfaltung**, t/λ-Fenster und k-
  Faktoren aus der Referenz-Zusammensetzung) / **„Laden …"** / **„Exportieren …"**
  / **„δ-Scan …"** (Energie-Versatz der Referenz prüfen und fixieren). Kompletter
  Ablauf in **§11**.

### 4e. Modell erstellen
**„Modell erstellen"** — legt PowerLaw-Untergrund + Kanten an (auf dem gewählten
Fit-Signal).

---

## 5. Fit prüfen (empfohlen, schnell)

Bevor du die ganze Karte rechnest (Minuten!), am aktuellen Pixel testen:

1. Fit-Modus auf **„Nur aktuelles Pixel (Vorschau)"** stellen.
2. **„Fit starten (Untergrund + Kanten)"**.
3. **„Fit interaktiv anzeigen"** — öffnet HyperSpys Navigator:
   - **Häkchen „Residuum"** an (Standard) → das grüne Residuum sollte über den
     Kanten **flach um Null** liegen. Dann sitzt der Fit.
   - **„Kanten zeigen (Untergrund abgezogen)"** stellt das Netto-Kantensignal
     dar — die Kanten als klare Stufen.

Passt es nicht, die Bereiche anpassen und Schritt 4c–5 wiederholen.

---

## 6. Ganze Karte fitten

1. Fit-Modus auf **„Ganze Karte (multifit)"**.
2. **Methode**: `smart` (robust) empfohlen; `fast` ist ~2× schneller, weniger
   robust.
3. **„Fit starten (jetzt)"** — fittet sofort; der Fortschrittsbalken zeigt Pixel
   X/Y. *(Alternativ **„+ Zur Warteschlange"** für einen Übernacht-Batch, s. u.)*

> Dauer: grob ~3 s/Pixel ohne Feinstruktur. Bei 684 Pixeln also ~30 min.
> Der PC bleibt dabei wach. **Nicht** auf den Pixel-Inspektor wechseln, während
> es rechnet (das Programm pausiert die Inspektion automatisch). Verklickt oder
> zu lang? **„Abbrechen"** in der Statusleiste stoppt den Fit nach dem aktuellen
> Pixel (die Teilergebnisse werden verworfen — einfach neu starten).

### Fit-Warteschlange (mehrere Modelle über Nacht)

Für **Übernacht-Läufe** mit mehreren Modellen (z. B. „MoS" 130–320 und „N+Mo"
360–460, §8c-Workflow): richte ein Modell mit seinen Einstellungen ein → in
Abschnitt **4. Fit** auf **„+ Zur Warteschlange"** (Name vergeben) → Einstellungen
fürs nächste Modell ändern → wieder hinzufügen. **„▶ Warteschlange fitten (alle)"**
fittet sie dann **nacheinander automatisch**. Der **eigentliche Fit startet erst**
mit diesem Knopf — „+ Zur Warteschlange" reiht nur ein. („Fit starten (jetzt)"
bleibt für den direkten Einzel-Lauf.)

- **Ganze Karte vs. Pixel-Vorschau:** Der Fit-Modus (**„Ganze Karte"** /
  **„Nur aktuelles Pixel"**) wird **pro Eintrag** mit übernommen. Ganze-Karte-
  Einträge fitten die Karte + rechnen Karten. **Pixel-Vorschau-Einträge fitten
  nur EIN Pixel** (keine Karten) — und zwar **alle am selben Pixel** (dem zuletzt
  im Pixel-Inspektor angeklickten). So kannst du **mehrere Modelle schnell an
  demselben Pixel** fitten und ihre Modellkurven im Pixel-Inspektor (über den
  „Modell:"-Auswähler) direkt vergleichen, ohne auf volle Karten-Fits zu warten.
- **„auch PCA-Zwilling einreihen":** Ist das Häkchen beim **„+ Zur Warteschlange"**
  gesetzt (nur mit PCA-Signal + Fit-Signal „Roh"), wird direkt nach dem Roh-Modell
  automatisch ein **„<Name> (PCA)"**-Zwilling mit eingereiht und auf dem PCA-Signal
  gefittet — so bekommst du über Nacht **Roh + PCA in einem Rutsch** je Modell.
- Läuft **seriell** (ein Fit nach dem anderen) — das ist beabsichtigt (HyperSpy
  ist nicht thread-sicher). Für echte Parallelität eine **zweite Programm-Instanz**
  starten (eigener Prozess, eigener Kern), dann sind die Ergebnisse aber in
  getrennten Sessions.
- **Fehler** bei einem Modell (z. B. Tippfehler im Element) stoppen die anderen
  **nicht** — das fehlerhafte Modell wird übersprungen und am Ende im Protokoll
  gemeldet.
- **„Abbrechen"** (Statusleiste) stoppt die Warteschlange nach dem aktuellen
  Pixel; **bereits fertig gefittete Modelle bleiben erhalten**, das gerade
  laufende wird verworfen.

### Roh ↔ PCA vergleichen (nur mit PCA-Signal, §3b)

Für den Vergleich, ob das Entrauschen die Quantifizierung verändert:

- **„→ auf PCA wiederholen (Zwilling fitten)"** (Abschnitt 4. Fit) — legt ein
  zweites Modell **„<Name> (PCA)"** mit **denselben Einstellungen** an, fittet es
  auf dem PCA-Signal und rechnet die Karten. Danach schaltest du über **„Aktives
  Modell"** zwischen Roh- und PCA-Ergebnis um. Kostet einen **zweiten** Karten-Fit.
- Für **Übernacht-Läufe mit Roh + PCA**: einfach beide als eigene Modelle in die
  **Fit-Warteschlange** einreihen (eines mit Fit-Signal „Roh", eines mit „PCA").

> Erwartung: Die **mittleren at%-Verhältnisse** von Roh und PCA sind meist nahezu
> identisch (gutes Zeichen). Zeigt die **PCA-Karte** räumlich Muster, die der
> **Dickenkarte** ähneln, prüfe das mit der **Dicke-Korrelation** (§7) — die
> Zahlen selbst nimmst du aus dem **Roh-Fit**.

---

## 7. Karten berechnen

1. **Ergebnis-Karten**: **Atomprozent (at%)**, **Roh-Intensität** oder
   **Unsicherheit σ(at%)** wählen. Die σ-Karte kommt aus der **Fit-Standard-
   abweichung** der Kanten-Intensitäten (Fehlerfortpflanzung auf die at%) — sie
   zeigt die **statistische** Streuung je Pixel (Rauschen).

> ⚠️ **σ ist statistische Unsicherheit, KEINE Richtigkeit.** Es misst nur, wie gut
> das Modell die Daten trifft — nicht, ob die Zusammensetzung stimmt. **Feinstruktur
> senkt σ drastisch** (viele freie Nahkanten-Parameter → kleineres Residuum →
> Overfitting), macht das Ergebnis bei überlappenden Kanten aber eher **falscher**
> (z. B. Schein-N steigt). Also: für die Quantifizierung **Feinstruktur AUS**, σ
> nur **relativ** lesen (rauschige vs. saubere Pixel). Systematische Richtigkeit
> kommt nur über die **EDX-Kalibrierung**, nicht über kleines σ.
2. **„Karten berechnen"** → Reiter **Karten** zeigt je Element eine Karte.
   (Die Unterschalen eines Elements sind in exspy an **eine** gemeinsame
   Flächendichte gekoppelt; gezählt wird die Master-Kante je Element.)

### Darstellung anpassen (wirkt sofort, ohne Neu-Fit)
- **Elemente ein-/ausblenden** (Checkboxen „Elemente:") — wähle nachträglich,
  welche Element-Karten gezeigt/exportiert werden. Mit **„at% auf Auswahl
  normieren"** werden die sichtbaren Elemente pixelweise **neu auf 100 %**
  gerechnet (z. B. Mo:S ohne N). Das ist mathematisch identisch zu einer
  Neuberechnung nur über diese Elemente — **kein Neu-Fit nötig** und keine
  Verfälschung, solange klar ist, dass auf die Auswahl normiert wurde (die
  Colorbar-Beschriftung vermerkt es). Nützlich, wenn ein Element unzuverlässig
  ist (z. B. N durch N-K/Mo-M₂,₃-Überlapp).
- **Farbskala** wählen
- **Gemeinsame Farbskala (alle Elemente)** — ein globales min/max → Karten
  direkt vergleichbar
- **Kontrast 2–98 %** — robust gegen Ausreißer/Hot-Pixel
- **Vakuum maskieren** (+ Schwelle %) — schwaches Signal ausblenden
- **Glätten** (+ Fenster `n=`) — **reine Anzeige-Glättung** (NaN-sichere Box,
  volle Auflösung), der PCA-Rauschreduktion nachempfunden. **Mittelwerte, CSV und
  gespeicherte Karten bleiben roh** — nur Bild, RGB und die „Dicke-Korrelation"
  nutzen die geglättete Fassung. Zweck: eine **Roh-Karte gleich stark glätten wie
  PCA entrauscht** und beide vergleichen (siehe Diagnose unten).
- **Massstab** — Balken aus der `.dm4`-Kalibrierung
- **RGB**: je ein Element auf R/G/B → **„RGB anzeigen"** (alle in einem Bild)
- Reiter **Linienprofil**: Karte wählen, zwei Punkte klicken → Konzentrations-
  verlauf aller Elemente entlang der Linie

### Diagnose: Dicke-Korrelation

**„Dicke-Korrelation …"** (bei den Export-Knöpfen) trägt **jede angezeigte Karte
gegen die Dickenkarte** (t/λ) auf: ein **Streudiagramm** je Element mit
Regressionsgerade und dem **Pearson-Korrelationskoeffizienten r**. Nutzt die
aktive **Vakuum-Maske** und — falls **Glätten** an ist — die geglätteten Karten.

**ROI (featuregenau):** Links im Dialog eine Karte als Hintergrund wählen
(**ROI-Karte**: Dicke oder eine Elementkarte) und mit der Maus ein **Rechteck**
ziehen. Das ROI ist rein räumlich und gilt sofort für **alle** Streudiagramme
(gleiches Pixelgitter) — so prüfst du, ob eine Dickenkorrelation nur **lokal**
(an einem Feature, z. B. einer Pore) oder global besteht. **„ROI zurücksetzen"**
geht wieder auf die ganze Karte. Das ROI wird mit der Vakuum-Maske verschnitten.

**Wozu?** So erkennst du, ob eine at%-Karte ein **dickenkorreliertes Muster**
trägt (großes |r| = spürbarer Dickeneinfluss, nicht zwingend echte Chemie). Das
ist besonders bei **PCA-Karten** relevant: PCA macht ein Dickenmuster sichtbar,
das im Roh-Rauschen unterging.

**So trennst du echte Physik vom PCA-Artefakt:**
1. **Roh-Modell** aktiv → **„Glätten"** an, `n` so wählen, dass das Rauschen
   ähnlich wie bei PCA verschwindet → „Dicke-Korrelation" → r merken.
2. **PCA-Zwilling** aktiv (ohne Glätten, ist ja schon entrauscht) →
   „Dicke-Korrelation" → r vergleichen.
3. **Gleiches r** → echte Physik (Mehrfachstreuung; Gegenmittel: Dekonvolution §3a,
   dünnere Bereiche). **Stärkeres r bei PCA** → PCA-Artefakt (Komponenten-
   „Bleeding"; Gegenmittel: **n größer** im Scree-Plot).

### Pixel ausschließen (z. B. Pt-Schutzschicht)

**Wozu?** Ragt ein Bereich ins Spektrumbild, der nicht zur Probe gehört — typisch
die **Pt-Schutzschicht der FIB-Lamelle** in einer Ecke —, verfälscht er Mittelwerte,
k-Faktoren, Anker-Faktoren und den Dicken-Trend. Die Vakuum-Maske hilft dort
nicht: Pt hat viel Signal und normales t/λ, nur kein Mo/S.

**„Pixel ausschließen …"** (Quant-, ROI- und Kombinieren-Reiter, bei den Export-
Knöpfen) öffnet **einen** Editor für die ganze Session:
- **Hintergrund** wählen (Navigator, Dicke oder eine Elementkarte jedes Modells).
- **Rechteck:** Maustaste halten und ziehen. **Polygon:** Ecken anklicken, zum
  Schließen den ersten Punkt erneut anklicken (Esc verwirft).
- Ausgeschlossene Pixel werden rot eingefärbt; ein Pixel zählt, wenn sein
  **Zentrum** in der Form liegt. Liste rechts: einzelne Bereiche entfernen.
- **„Ausschluss aktiv"** aus → Formen bleiben gespeichert, wirken aber nicht
  (Vergleich mit/ohne).

Die Formen gelten im Pixelgitter der **vollen** Karte und werden für ROI-Karten
automatisch verschoben. Sie werden mit der Session gespeichert und im
Verarbeitungsprotokoll vermerkt. Ausgeschlossene Pixel sind **transparent** und
fehlen in: Mittelwerten (Statuszeile „n Pixel ausgeschlossen"), `summary.csv`
(maskierte Spalten; die Gitter-CSVs bleiben vollständig), Dicken-Trend-Fit,
Dicke-Korrelation, RGB, Linienprofil, **Kalibrierung** (immer — auch wenn
„Vakuum-Maske bei Mittelung" aus ist), **Anker-Faktor/Konsistenzkarte**
(Kombinieren) und Übersichtsbild-Overlay. Gefittet wird weiterhin alles (kein
Neu-Fit nötig).

> Die Pixel direkt an der Pt-Grenze sind **Mischpixel** (Strahlverbreiterung) —
> lieber eine Pixelreihe mehr ausschließen.

**Glätten** gibt es jetzt auch im ROI- und Kombinieren-Reiter (reine Anzeige,
Mittelwerte bleiben roh) — z. B. für die verrauschte N-Karte.

### Dicken-Normierung von Intensitätskarten

**Wozu?** Eine **Roh-Intensitätskarte** sieht meist aus wie die Dickenkarte:
Mit Low-Loss-Faltung ist die Kanten-Intensität ∝ **Flächendichte** = Volumen-
dichte × Dicke. Will man um Poren **optisch vergleichen**, ob ein Element lokal
zu- oder abnimmt, überdeckt dieser Dickenkontrast die Chemie. at% sind zwar
dickenfrei, für MoS₂ aber zu ungenau (Weißlinien, gemeinsame Normierung). Die
Dicken-Normierung hält jedes Element **für sich** und nimmt nur die Dicke heraus.

**Zeile „Dicken-Normierung"** (unter Kontrast/Maske; gleich im Quant-, ROI- und
Kombinieren-Reiter). Wirkt **nur bei Roh-Intensität** (bei at% steht ein Hinweis),
ist **reine Anzeige** (kein Neu-Fit, gespeicherte Karten bleiben roh) und wird pro
Modell mitgespeichert:

- **I / t (Volumendichte)** — teilt pixelweise durch die Dickenkarte (t in nm,
  falls bestimmt, sonst t/λ). Die Statuszeile zeigt die **Rest-Korrelation** von
  I/t mit t: ≈ 0 → I ∝ t, die Division genügt. Deutlich > 0 → es gibt einen
  **Achsenabschnitt** (siehe unten) → Trend-Modus nehmen.
- **Abweichung vom Dicken-Trend (%)** — fittet je Element **robust** (Sigma-
  Clipping, Vakuum-Maske) die Gerade I ≈ a·t + b und zeigt (I / (a·t + b) − 1)·100.
  0 % = so viel, wie die Dicke erwarten lässt; +10 % = lokal angereichert. Der
  Achsenabschnitt b fängt Material **ohne** das Element ab (amorphe FIB-Schicht,
  Kontamination, Oxid), das I/t an dünnen Stellen (Porenrand!) künstlich senkt.
  Lokale Abweichungen (Poren-Umgebung) sind eine Minderheit der Pixel und werden
  vom Clipping aus dem Trend-Fit genommen. Die Statuszeile zeigt r der Rohkarte.
- **t-Schwelle (% vom Median)** — Pixel dünner als dieser Anteil der Median-Dicke
  werden verworfen (dort explodiert I/t im Rauschen: Pore, Vakuum).

Gilt für **Karten, Mittelwerte, RGB, Linienprofil, CSV** (Kopf vermerkt Modus +
Trend-Parameter), **Figur-Editor**, die **Dicke-Korrelation** (nach der Normierung
sollte r ≈ 0 sein) und das **Übersichtsbild-Overlay** (bei „Farbbalken aus
Karten-Reiter" und gleichem Modell mit exakt denselben Parametern).

> **Tipps:** Für den Trend-Modus **„Nullpunkt (0) fixieren" ausschalten** (die
> Werte schwanken um 0) und eine divergierende Farbskala (**coolwarm**) mit
> **gemeinsamer Farbskala** nehmen. I/t allein reicht oft **nicht**: Hat der
> Trend einen negativen Achsenabschnitt b (z. B. eine Oberflächen-/Oxidschicht
> ohne das Element), bleibt nach I/t eine deutliche Dickenkorrelation stehen; der
> Trend-Modus nimmt sie heraus (Dicke-Korrelation danach r ≈ 0). Über einen **sehr
> großen Dickenbereich** wächst I aber oft **überproportional** — eine Gerade
> bleibt dann eine Näherung; für Poren-Vergleiche lokal arbeiten (ROI-Karten).

### Export
- **„Bearbeiten & Export …"** — Figuren-Editor (Bilder als PNG/PDF/SVG/TIFF,
  gesamt oder Subfiguren einzeln); siehe Abschnitt 10.
- **„Daten exportieren (CSV) …"** — schreibt die **aktuell angezeigten** Karten
  (inkl. Element-Auswahl/Renormierung) als **2D-CSV-Gitter** (`map_<Element>.csv`)
  plus eine **`summary.csv`** mit **Statistik je Element** (Mittel/Median; bei
  aktiver Vakuum-Maske zusätzlich die maskierten Werte) und einem Kopf mit der
  verwendeten Kalibrierung. Für die Weiterverarbeitung/Archivierung der Rohzahlen.

> Der oben angezeigte **Mittelwert** berücksichtigt jetzt die **Vakuum-Maske**
> (falls aktiv) — steht dann als „… · maskiert" dabei.

### Kalibrierung mit EDX/Standard (optional, Gruppe „6. Kalibrierung")

**Wozu?** EELS unterschätzt/überschätzt manche Kanten systematisch — bei MoS₂
z. B. die **Mo-M₄,₅-Kante** (Weißlinien, vom GOS schlecht abgebildet). Ein guter
Fit kann so eine falsche Stöchiometrie liefern. Mit einer bekannten Referenz-
Zusammensetzung rechnest du das über **relative Sensitivitäts-(k-)Faktoren**
heraus.

> ## ⚠️ UNBEDINGT ZUERST LESEN — sonst werden die Ergebnisse unbrauchbar
>
> Dies ist der **einzige** Auswerteschritt, der die Ergebnisse **unmerklich
> falsch** machen kann: Die Zahlen sehen danach immer plausibel aus, auch wenn
> sie es nicht sind. Deshalb die **goldene Regel**:
>
> > **Was du als Referenz eingibst, IST der Mittelwert, den EELS danach zeigt.**
> > EELS liefert ab dann nur noch die **Verteilung um diesen Anker** — der
> > Mittelwert selbst trägt keine unabhängige Information mehr.
>
> Daraus folgt die **wichtigste Verbotsregel**:
>
> > ❌ **Kalibriere eine Probe NIEMALS gegen das ideale Verhältnis, wenn du
> > gerade ihre Abweichung vom Ideal messen willst.**
> > Beispiel MoS₂: eine (evtl. unterstöchiometrische) Schicht gegen „ideal
> > S:Mo = 2:1" zu kalibrieren zwingt sie im Mittel auf 2:1 und **löscht damit
> > genau die Unterstöchiometrie**, die du sehen wolltest — ohne jede Warnung.
> > Das ideale Verhältnis ist nur zulässig, wenn die Kalibrier-Probe
> > **nachweislich stöchiometrisch** ist (z. B. PVD-Schichten sind es oft
> > **nicht**). Im Zweifel: **immer EDX** als Referenz.

**Welches Vorgehen wofür?** (drei saubere Szenarien)

| Ziel | Referenz / Vorgehen | Was du bekommst |
|------|---------------------|-----------------|
| **Absolute Zusammensetzung von Probe X, EELS-gemessen** | EDX einer **Referenzprobe bekannter Zusammensetzung** → k bestimmen → **Transfer** auf X | Absolutwert von X — **unter der Annahme, dass der EELS-Systematikfehler auf beiden Proben gleich ist** (gleiches Gerät/Kanten, ähnliche Dicke) |
| **Lokale Verteilung in Probe X auf absoluter Skala** | **EDX von X selbst** → Anker auf X | Mittel = EDX (zuverlässig), **räumliche Unterschiede** = EELS (hohe Ortsauflösung). Beste lokale Aussagekraft |
| **Trend zwischen zwei Proben (Referenz- vs. Zielprobe)** | **dasselbe** k auf **beide** anwenden | Belastbarer **relativer** Unterschied — egal ob k aus EDX oder ideal (beide gleich behandelt) |

**Merke zu den Szenarien:**
- **Anker auf sich selbst** (EDX von X → X): der Mittelwert ist danach = EDX,
  du vergleichst zwischen Proben also im Grunde **EDX gegen EDX**. Sinn macht es
  für die **lokale** Verteilung *innerhalb* des EELS-Ausschnitts.
- **Transfer** (k von der Referenzprobe auf die Zielprobe): die Zielprobe wird
  **wirklich mit EELS gemessen** (mit den Sensitivitäten der Referenz). Ist der
  Systematikfehler übertragbar, ist das Ergebnis nicht nur relativ, sondern
  **absolut** gültig. Elemente, die in der Referenzprobe **nicht vorkommen**
  (z. B. ein Dotier-/Zusatzelement, das nur in der Zielprobe steckt), bleiben
  **unkalibriert** (Faktor 1) — eine K-Kante (wie N-K) ist ohnehin relativ
  vertrauenswürdig; alternativ dieses Element über die EDX der Zielprobe selbst
  kalibrieren.

**Nur das Verhältnis zählt — keine Normierung auf 100 nötig.** Die k-Faktoren
hängen allein vom **Verhältnis** der eingegebenen Elemente ab (der gemeinsame
Maßstab kürzt sich heraus). Enthält deine EDX weitere Elemente (C, Si …), sodass
Mo und S allein nicht auf 100 kommen, gib Mo und S trotzdem **unverändert** ein —
`Mo=30, S=60` liefert dasselbe k wie `Mo=33.3, S=66.7`. Elemente, die **nicht im
EELS-Modell** stehen (z. B. Si), werden ignoriert. Beachte: die EELS-at%-Karten
normieren über die **EELS-Elemente**, geben also nicht die EDX-Absolutwerte
(inkl. Si/C) wieder — kalibriert wird das **Verhältnis** (die Sensitivität).

**So geht's (Bedienung):**
1. Fitten und **„Karten berechnen"** wie gewohnt.
2. **Referenz-at%** eintragen, z. B. `Mo=38, S=62` (EDX) — beliebige
   Elemente/Werte. (`Mo=33.3, S=66.7` = ideal nur bei belegter Stöchiometrie.)
3. Optional **Vakuum-Maske** für die Mittelung anlassen (leere Pixel raus).
4. **„k-Faktoren aus aktueller Karte bestimmen"** → die Faktoren erscheinen.
5. **„Kalibrierung auf at%-Karten anwenden"** anhaken → **„Karten berechnen"**
   erneut. Kein Neu-Fit nötig — die Faktoren wirken nur auf die at%-Ableitung.
6. Für den **Transfer**: k an der Referenzprobe **„k speichern …"**, in der
   Ziel-Session **„k laden …"**.

**Grenzen der EDX-Referenz — im Bericht unbedingt festhalten:**

- **Welche EDX-Linien?** Bei MoS₂ überlappen **Mo-Lα (≈ 2,293 keV)** und
  **S-Kα (≈ 2,307 keV)** fast vollständig. Am genauesten ist **Mo-K
  (≈ 17,5 keV)** — kein Überlapp, aber nur bei **hoher Beschleunigungsspannung**
  (≳ 20 kV) angeregt. Bei **niedriger Spannung** (z. B. Aufsicht auf eine dünne
  Schicht bei wenigen kV) bleibt nur **Mo-L**; dann muss der Überlapp
  **entfaltet** werden und die Referenz ist selbst ungenauer (grob ~5–15 % statt
  ~2–5 % bei Mo-K). Halte fest, **über welche Linien** die EDX quantifiziert
  wurde — das bestimmt die Unsicherheit der ganzen Kalibrierung.
- **Gleicher Präparationszustand?** Kommt die **EELS**-Messung von einer
  **FIB-Lamelle** und die **EDX**-Referenz von der **unbearbeiteten** Probe
  (z. B. Aufsicht), sind es **zwei verschiedene Präparationszustände**. Die
  Kalibrierung vermischt dann den EELS-Systematikfehler mit einer eventuell
  **echten** Zusammensetzungsdifferenz — z. B. **FIB-/strahlinduziertem
  Schwefelverlust** in der Lamelle. Die absoluten at% sind danach an den Zustand
  der **EDX-Probe** gekoppelt. Dokumentiere daher **explizit, welche Probe und
  Präparation** EDX bzw. EELS gesehen hat.
- **N nur aus EELS.** N ist in EDX unzuverlässig (niederenergetisch, Absorption,
  Überlapp) → N über die EELS-K-Kante bestimmen, nicht über EDX.

> Die k-Faktoren werden in der Session gespeichert (reproduzierbar) und beim
> Laden wiederhergestellt. Notiere dir in der Session, **welche Referenz** (Probe,
> Präparation, EDX-Linien) du verwendet hast — der Kalibrier-Modus lässt sich dem
> Ergebnis nicht ansehen.

---

## 8. Ergebnisse prüfen (Reiter *Pixel-Inspektor*)

1. **Navigator-Karte** wählen (integriertes HL/LL oder eine Ergebnis-Karte).
2. Auf ein **Pixel klicken** → rechts erscheinen sofort die Kurven dieses
   Pixels: **HL** (Daten) und die **Modellkurve**. Über die Häkchen **HL /
   LL / Modell** blendest du die Kurven ein/aus.
3. So prüfst du, ob der Fit **überall** sitzt (Probenmitte vs. Rand).

> **„Modell:"-Auswähler** — bei mehreren Modellen (§4) bestimmt er, welches Modell
> die **Modellkurve**, die Karten-Navigatoren und die Kanten-Marker liefert, **ohne
> das aktive Modell** im Quant-Reiter zu ändern. So vergleichst du z. B. Roh- und
> PCA-Modell an derselben Stelle.
>
> **HL-Anzeige Roh/PCA:** Ist der Umschalter **„HL-Anzeige: PCA-entrauscht"**
> (§3b) an, zeigt die **HL**-Kurve das entrauschte Signal (Label „HL (PCA)").
4. **„Bearbeiten & Export …"** öffnet die gezeigte Spektren-Ansicht (HL/LL/Modell
   **bzw. den ROI-Fit**) im **Figuren-Editor** (Größe, Schrift, Titel/Achsen,
   Export als PNG/PDF/SVG). Für ein schnelles PNG genügt auch das 💾-Symbol in
   der Werkzeugleiste über dem Plot.

> Die Modellkurve wird **beim Klick nur für dieses eine Pixel** ausgewertet
> (schnell) — ein Vorab-Rechnen für die ganze Karte ist nicht mehr nötig. Sie
> wird nur **innerhalb der Fit-Bereiche** gezeichnet (außerhalb bewusst leer):
> so siehst du direkt, wo das Modell tatsächlich angepasst wurde.

### Kantenweise analysieren (Zeile „Kanten:")

Direkt am Pixel-Spektrum — hilfreich an **lokalen Kompositionsgrenzen**:
- **„zeigen"** — blendet die Onset-Marker der aktiven Elemente ein.
- **„alle Unterkanten"** — zusätzlich die minoren Unterschalen (z. B. Mo-M₃/M₂),
  um Überlappungen zu erkennen (z. B. ob ein Buckel Mo-M₃ oder N-K ist).
- **„Kanten-Inspektor (Bereich ziehen)"** — aktivieren, dann im Spektrum einen
  Bereich aufziehen → die **Kandidaten-Kanten** dort erscheinen als rote Linien
  + Liste (mit Onset/Major-minor). Über die Knöpfe lassen sie sich direkt in die
  Quantifizierungs-Elemente übernehmen (→ Elemente / → Nur-Fit).

### ROI-Mittel (Zeile „ROI") — Vorschau und Fit

Für **schwache Signale** (z. B. N) und **lokale Bereiche** (harte Kompositions-
grenzen) viel aussagekräftiger als ein Einzelpixel und schneller als die ganze
Karte. **„ROI (Bereich ziehen)"** anhaken → auf der **Navigator-Karte** ein
Rechteck aufziehen. Dann gibt es zwei Wege:

**a) Sofort-Vorschau (ohne Neu-Fit).** Beim Aufziehen erscheint **automatisch**
rechts das über das ROI **gemittelte Signal** **und** die **mittlere Modellkurve
aus dem bereits vorhandenen (Vollkarten-)Fit** — es wird **nichts neu gefittet**.
Ideal, um nach einem Karten-Fit schnell in einen Bereich hineinzusehen. Die
Vorschau folgt den **HL/LL/Modell**-Häkchen und dem **Roh/PCA**-Schalter (§3b).

**b) ROI-Spektrum fitten (eigener Neu-Fit).** **„ROI-Spektrum fitten"** mittelt
das ROI zu **einem** Spektrum und fittet es frisch mit den **Einstellungen des
Quantifizierungs-Reiters** — z. B. **mit Feinstruktur** oder um gezielt einen
kleinen Bereich zu quantifizieren. Rechts Daten + Modell, daneben die **at% ± σ**
des Bereichs (σ aus der Fit-Standardabweichung — je kleiner, desto verlässlicher).

**Gegenprobe Karte ↔ ROI-Fit (automatisch).** Ist das gewählte Modell bereits als
**Karte** gefittet, steht unter dem Ergebnis zusätzlich, welche Zusammensetzung
**die Karte im selben ROI** liefert — mit Differenz in Klammern und der Angabe,
ob die Karte auf **Roh-** oder **PCA-Daten** gefittet wurde. Der ROI-Fit läuft
immer auf den **aufsummierten Rohdaten** und ist damit die Referenz: viel Signal,
keine PCA. Die Karten-Zahl wird passend dazu aus den im ROI **gemittelten
Intensitäten** gebildet (nicht als Mittel der Pixel-at%). Weicht ein Element um
mehr als **2 at%** bzw. **2σ** ab, erscheint eine Warnung: Dann verfälscht der
Pixel-Fit die Zahlen — bei PCA-Karten typischerweise, weil PCA schwache Kanten
geglättet/verschoben hat, bei Rohkarten, weil das Einzelpixel zu wenig Signal hat.
Am besten ein ROI in einem homogenen Bereich wählen. Ergebnis steht auch im Protokoll.

> **Ein** Spektrum, **eine** Zusammensetzung. Für eine **Orts-Karte** des Bereichs
> ist der Reiter **„ROI"** zuständig (§8a) — nicht verwechseln.
> Der ROI-Fit baut ein **eigenes** Modell auf dem gemittelten Spektrum. **„Modell
> erstellen" ist nicht nötig** — er übernimmt die aktuellen Quant-Reiter-
> Einstellungen. Voraussetzung: **ZLP ausgerichtet** und **Elemente eingetragen**.
> (Die **Sofort-Vorschau** setzt einen vorhandenen Fit voraus, der **Neu-Fit**
> nicht.)

### Netto-Kante / Bindung (ELNES)

Um den **Bindungszustand** eines Elements zu prüfen (z. B. **N₂-Gas in Poren vs.
gebundenes Nitrid**), braucht man die **reine Kantenform** — frei von der
überlappenden Nachbarkante (N-K überlappt Mo-M₂,₃!).

1. Bereich ziehen (ROI) **oder** ein Pixel wählen.
2. **„Netto-Kante:"** das zu isolierende Element wählen (z. B. **N**).
3. **Methode** wählen (Auswahl neben dem Element):
   - **„Modell (voll − Element)"** (Standard): das Spektrum wird mit **allen**
     Elementen gefittet; gezeigt wird **Daten − (Modell ohne die Kanten dieses
     Elements)** = Daten − Untergrund − Nachbarkanten. Nötig bei **überlappenden**
     Kanten (N-K auf Mo-M₂,₃).
   - **„Vorkanten-Power-Law"**: klassischer Power-Law-Fit im Fenster **30–3 eV vor
     der Kante**, extrapoliert und abgezogen. Die **sauberste ELNES für frei
     stehende Kanten** (z. B. **S-L₂,₃** in MoS₂) — aber nur **bis zur nächsten
     Kante** gültig (bei S: bis Mo-M₄,₅ ≈ 227 eV).
4. **„zeigen (ELNES)"** → die **isolierte, experimentelle Kante** — auf ihre
   Onset-Region gezoomt, mit Markern (Mo-M₃/N-K/Mo-M₂).

> Früher wurde **ohne** das Element gefittet und das Residuum gezeigt. Das verzerrt
> den Untergrund (er muss die fehlende Kante auffangen → Vorkante negativ, Nachkante
> wellig). Zusätzlich fehlte durch einen HyperSpy-2.4-Fehler der Untergrund in der
> Modellkurve ganz (Netto-Kante ≈ Rohdaten). Beides ist behoben.

5. Kontrolle: vor der Kante muss die Netto-Kurve **um 0** liegen. Ein Sprung bei
   **~284 eV** ist die **C-K-Kante** (Trägerfilm/Kontamination), nicht Teil der
   gesuchten Kante.
6. **„vergleichen"** (der Kern des Vergleichs — genau lesen):
   - Der Haken **speichert einfach die vorige Messung**: die **zuletzt gezeigte**
     Netto-Kante bleibt beim nächsten „zeigen"-Klick **stehen**, und die **neue**
     wird **darübergelegt** — statt sie zu ersetzen. „Vorige" = das Ergebnis deines
     **letzten „zeigen"-Klicks**.
   - So vergleichst du **zwei Orte**: (a) ROI auf die **Pore** → „zeigen"; (b) Haken
     **„vergleichen"** setzen; (c) ROI auf die **Matrix** verschieben → „zeigen" →
     **beide Kurven übereinander**.
   - **Einzelpixel** (ohne ROI) geht genauso: Ort **A** anklicken → „zeigen"; Haken
     **„vergleichen"** setzen; Ort **B** anklicken → „zeigen". Wichtig: solange der
     Haken gesetzt ist **und** eine Referenz existiert, **verwirft** der Klick auf
     B die Referenzkurve **nicht** mehr (sie bleibt stehen, nur der Pixel-Marker
     wandert); erst „zeigen" legt die Kante von B darüber. *(Ohne Haken ersetzt
     jeder Pixel-Klick wie gewohnt das Spektrum.)* Einzelpixel sind allerdings
     **verrauschter** — für die Bindungsdeutung ist ein **ROI vorzuziehen**.
   - **Warum sie sich unterscheiden:** die zwei Kurven stammen aus **zwei
     verschiedenen Bereichen** (unterschiedliches lokales Untergrundniveau → leicht
     andere Höhe). Kämen sie aus **demselben** ROI, wären sie **identisch** und lägen
     exakt übereinander (der Fit ist deterministisch).
   - **„Vergleich zurücksetzen"** löscht die gespeicherte vorige Kurve — der nächste
     „zeigen"-Klick startet wieder allein. (Ohne Haken ersetzt ohnehin jeder Klick
     die vorige.)
   - Die Kurven tragen **Ort und Methode im Namen** (`Netto N · ROI[11-13,7-9] ·
     Modell` vs. `Netto N · Px(0,0) · Vorkante`), damit man sie auseinanderhält.
7. **Untergrund mitzeigen** (Häkchen **„Untergrund"** oben neben HL/LL/Modell):
   „zeigen (ELNES)" zeichnet dann zusätzlich die **Daten** (das gefittete
   Spektrum), die **abgezogene Kurve** (gestrichelt; Methode Modell: *Untergrund +
   Nachbarkanten (ohne N)*, also inkl. Mo-M₂,₃ unter N-K; Methode Vorkante: das
   Power-Law) und bei Methode Modell den **reinen PowerLaw-Untergrund**
   (gepunktet). Es gilt exakt **Netto = Daten − abgezogene Kurve**. Mit
   „vergleichen" bleiben alle Kurven der vorigen Messung stehen. Über **„Daten
   (CSV) …"** / den Figuren-Editor landet jede Kurve als **eigene Spalte** im
   Export.

### Untergrund-Kurve im Pixel-Inspektor

Das Häkchen **„Untergrund"** (Standard aus) blendet den **gefitteten Untergrund**
(PowerLaw des Modells, plus Kanten, deren Onset vor dem Fitbereich liegt und die
exspy als Untergrund führt) als **eigene, gestrichelte Kurve** ein:

- **Einzelpixel**: mit den Parametern dieses Pixels (wie die Modellkurve).
- **ROI-Sofort-Vorschau**: über das ROI gemittelt (kein Neu-Fit).
- **„ROI-Spektrum fitten"**: der Untergrund **dieses** ROI-Fits.
- **„zeigen (ELNES)"**: siehe Punkt 7 oben.

Gezeigt wird er über die **Spanne des Fitbereichs** (erster bis letzter
gefitteter Kanal); darunter ist er leer, weil die Power-Law-Extrapolation zu
kleinen Energien explodiert und dort nicht gefittet ist. Beim **Export**
(„Daten (CSV) …" an der Grafik oder Figuren-Editor) wird er als **eigene
Spalte** mitgeschrieben; im Figuren-Editor ist er als „gestrichelt" vorbelegt.

> **Zwei Proben vergleichen** (verschiedene Sessions): je Session ROI wählen →
> mit „Untergrund" „zeigen (ELNES)" (N) → CSV exportieren und extern
> überlagern. Für **arbitrary units** nicht die Roh-Counts vergleichen
> (I₀/Dicke/Belichtung unterscheiden sich), sondern normieren, z. B. jede
> Kurve durch den **Untergrund bei der N-K-Kante** (≈ Sprungverhältnis) oder
> durch die **Mo-/S-Netto-Intensität** derselben Session. Die Energieachsen
> der Sessions sind verschieden (Eigenheit 21) → je Kurve die **eigene x-Spalte**
> nutzen.

**Deutung:** scharfer **π\*-Peak auf ~401 eV** (+ σ\* ~417) → **molekulares N₂**;
**breite/verschobene** Kante → **Mo-N-Bindung (Nitrid)**. **Flach/kein Peak** →
in diesem Bereich **kein nachweisbares N**.

> ⚠️ Qualitativ (Bindungs-Fingerabdruck), **keine** Quantifizierung. Der Fit läuft
> hier **bewusst OHNE Feinstruktur**: Die N-K (401) liegt im Feinstruktur-Fenster
> der Mo-M₂,₃ (395–420) — mit Feinstruktur würden die freien Mo-Koeffizienten den
> **gesuchten N-Peak mitschlucken** und ihn im Residuum verstecken. Ohne Feinstruktur
> bleibt der scharfe N-Peak sichtbar (die glatte Mo-Restabweichung ist breit und gut
> vom scharfen N-Peak unterscheidbar). Die definitive **N₂-Vibrationsstruktur**
> (~0,24 eV) braucht **Monochromator-Auflösung**; ohne die ist die Unterscheidung
> plausibel, aber nicht wasserdicht.

---

## 8a. ROI — benannte Bereiche auswerten und vergleichen (Reiter *ROI*)

Arbeitsablauf: **ROI anlegen oder auswählen → Modell wählen → Analyse.** Jede ROI
ist ein **benanntes Rechteck**, das dauerhaft im Navigator eingeblendet und mit der
Session gespeichert wird. Ergebnisse gehören immer zum Paar **ROI × Modell** — so
lässt sich eine ROI mit mehreren Modellen auswerten und mehrere ROIs vergleichen
(z. B. „Pore 1" gegen „Matrix").

**1. ROI**
- Auf dem **Navigator** ein **Rechteck ziehen** → **„+ Auswahl als ROI"** →
  Namen vergeben. Alle ROIs bleiben farbig mit Namen eingeblendet; die
  ausgewählte ist durchgezogen und hinterlegt, die übrigen gestrichelt.
- Klick in der **ROI-Liste** wählt eine ROI aus (Navigator-Markierung und
  Mittelspektrum folgen). **Umbenennen / Löschen** darunter.
- Wer direkt nach dem Ziehen fittet, bekommt die Auswahl automatisch als
  „ROI n" gespeichert — Ergebnisse sind also **immer** einer ROI zugeordnet.

**2. Modell** — Auswahl des Quantifizierungsmodells, dessen Einstellungen
(Elemente, Bereiche, GOS, Feinstruktur, Kalibrierung) verwendet werden. Mit
**„Mittelspektrum mit allen Modellen fitten"** wird die ROI in einem Durchgang mit
jedem Modell ausgewertet, das Elemente hat.

**3. Analyse**
- **„Mittelspektrum fitten (at% ± σ)"** — mittelt die ROI zu **einem** Spektrum
  (Rohdaten, hohes S/N) und fittet es. Schnell. Ist das Modell schon als Karte
  gefittet, prüft das Programm zusätzlich, was die **Karte im selben ROI** liefert
  (Spalte „Karte-Gegenprobe": ✓ oder ⚠ mit Abweichung, siehe Pixel-Inspektor §8).
  Ein erneuter Fit desselben Paares ROI × Modell ersetzt nur dieses Ergebnis.
- **„ROI-Karte fitten (pixelweise)"** — fittet nur die ROI pixelweise (eigenes
  Modell, z. B. **mit Feinstruktur** um eine Pore). Ergebnis im rechten Reiter
  **„ROI-Karte"** mit denselben Anzeige-/Export-Werkzeugen wie die Vollkarten
  (Ergebnis-Art links unter „ROI-Karte: Anzeige"). Ins Übersichtsbild legen:
  Reiter **„Übersichtsbilder"**, Overlay-Quelle **„ROI-Karte"** (siehe 8b).
  *Derzeit eine ROI-Karte je Session — ein neuer Karten-Fit ersetzt sie.*

**Ergebnistabelle (rechts, „Ergebnisse (ROI × Modell)")** — eine Zeile je ROI und
Modell: at% ± σ je Element, Karte-Gegenprobe, **Fingerabdruck** der
Modell-Einstellungen (mit Vorlagenname, siehe §4 „Modell-Vorlagen") und Zeitpunkt.
Klick auf eine Zeile wählt ROI und Modell aus. **„Tabelle als CSV …"** exportiert
alles (Semikolon-getrennt, Dezimalkomma — direkt in Excel). Die Tabelle steht
auch in der Auswertungs-Zusammenfassung.

> Ältere Sessions mit einer ROI-Karte werden beim Laden als **„ROI 1"** übernommen.
> Der Fit des Mittelspektrums läuft immer auf den **Rohdaten**, auch wenn das
> Modell für die Karte auf PCA-Daten eingestellt ist.

---

## 8b. Übersichtsbilder — Messort dokumentieren (Reiter *Übersichtsbilder*)

Rein zur **Dokumentation**, nicht zur Auswertung: Lade hier die ADF-/HAADF-
**Survey-Bilder**, die zeigen, **wo** die EELS-Messung liegt. Gerade über längere
Auswertungen hinweg schafft das Klarheit — der Messort kann für die Interpretation
durchaus relevant sein.

1. **„Bild(er) laden …"** — `.dm3/.dm4/.emd/.tif/.png/.hspy`; mehrere möglich.
2. Über **„Bild:"** zwischen geladenen Bildern wechseln; **Farbskala** (Standard
   Graustufen), **Maßstab** (aus der Bildkalibrierung) und **EELS-Bereich**
   wählbar. Letzteres blendet den **SI-Messbereich** als grüne Box ein — die
   Annotation *„Spectrum Image"* (zeigt genau, **wo** die EELS-Messung auf der
   Probe lag). Wird bei **DM3/DM4**-Survey-Bildern automatisch erkannt und
   ebenso beim **Velox-EMD**-Import (§1), wo die grüne SI-Markierung direkt aus
   der Datei übernommen wird.
3. **„Bearbeiten & Export …"** öffnet den **Figuren-Editor** (Größe, Schrift,
   Titel, Maßstab, Limits, Export) — siehe Abschnitt 10.
4. **„Entfernen"** löscht das gewählte Bild aus der Session.
5. **„Karte einblenden:"** — legt eine **Ergebnis-Karte** halbtransparent ins
   Survey → man sieht direkt, welche **Zusammensetzung wo** gemessen wurde.
   Über **Overlay-Quelle** wählen:
   - **Quant-Karte** — die **volle** Quantifizierungs-Karte, in die „Spectrum
     Image"-SI-Box gelegt.
   - **ROI-Karte** — die im Reiter **ROI** gefittete Teil-Karte, an ihrer
     **echten Position innerhalb** der SI-Box (z. B. um eine Pore).

   Bei mehreren Modellen (§4) wählt **„Modell:"**, aus welchem Modell die Karten
   kommen (z. B. Roh- vs. PCA-Modell). Dann **Element**, **Farbskala** und
   **Deckkraft** wählen. **„(kein Overlay)"** in der Element-Auswahl blendet das
   Overlay wieder aus. Voraussetzung: das Bild hat die „Spectrum Image"-Box und die
   jeweilige Karte ist berechnet/gefittet. Das Overlay bleibt beim **Export**
   (Figuren-Editor) erhalten.

   > **„Farbbalken aus Karten-Reiter"** (Standard an) übernimmt für das Overlay
   > **dieselbe Farbskala** (cmap, Kontrast, Nullpunkt, gemeinsame Skala) wie der
   > Quant- bzw. ROI-Karten-Reiter und zeichnet einen echten Overlay-Farbbalken —
   > so sind eingeblendete Karte und Einzelkarte **direkt vergleichbar**. Aus:
   > eigene Farbskala (Auswahl daneben) mit festem 2–98-%-Kontrast.

> Die Bilder werden **mit der Session gespeichert** (Ordner `reference/`) und beim
> Laden wiederhergestellt.

> **Orientierung:** Übersichtsbilder **und** alle Ergebnis-Karten (Dicke,
> at%, Plasmon, Navigator) werden in **DigitalMicrograph-Orientierung** gezeigt
> (Scan-Zeile 0 oben) — so passt der grüne SI-Bereich lagegleich zu den Karten.

---

## 8c. Karten mehrerer Modelle mischen (Reiter *Kombinieren*)

Wenn verschiedene Elemente am besten aus **verschiedenen Modellen** kommen (z. B.
**Mo/S** aus dem Modell `Mo+S`, **N** aus `Mo+N`), fügt dieser Reiter die Karten
zu **einem** Kartensatz zusammen:

1. **Element → Quellmodell** zuordnen (welches Modell liefert welche Element-Karte).
2. **Ergebnis-Typ** wählen: **Roh-Intensität** oder **Atomprozent (at%)** mit
   **„at% auf Auswahl normieren"**.
3. Optional **„k-Faktoren aus Modell:"** – wendet die Kalibrierung (Gruppe 6)
   eines Modells bei der gemeinsamen at%-Normierung an (nur mit „at% + normieren").
   Nötig, wenn S/Mo aus verschiedenen Modellen kommt (§11, Schritt 8).
4. Optional **Arithmetik** zwischen zwei Modellen (A±B, Mittel).
5. Optional **Ankern** auf ein gemeinsames Element (siehe unten).
6. **„Kombinierte Karten berechnen"** → Anzeige mit den vollen Karten-Werkzeugen.

> Die kombinierten Karten sind eine **Anzeige-Zusammenstellung** — sie werden
> **nicht** als eigenes Modell in die Session geschrieben (die Quellmodelle
> bleiben maßgeblich).

### Warum das physikalisch sauber ist (skalengetreu)

Alle Modelle fitten **dasselbe Core-Loss** (gleiches Pixel, gleiche
Einfallsintensität I₀, gleiches GOS). Die gefittete **Kanten-Intensität** ist
eine GOS-kalibrierte **Flächendichte** — die Intensitäten *verschiedener* Modelle
liegen also auf **einer** absoluten Skala und dürfen gemeinsam verrechnet werden.
Der **getrennte Untergrund** je Modell verschiebt diese Skala **nicht**.

Damit das trägt, kombiniert der Reiter **über die Intensitäten**, nicht über schon
normierte at%:

- **Roh-Intensität** und **at% + normieren** ziehen je Element die **Intensität**
  aus dem Quellmodell und normieren (bei at%) **einmal gemeinsam** auf 100 %.
  → korrekt, **keine Doppelnormierung**.
- **at% ohne normieren** zeigt bewusst den **ursprünglichen at%-Wert** jedes
  Elements aus seinem eigenen Modell (verschiedene Nenner — nur zum Vergleich).

Die **Protokollzeile** vermerkt die Grundlage („aus Intensitäten, single-
normalization"). *Hinweis:* Ist ein Quellmodell nach dem Laden nicht als Live-Modell
verfügbar, fällt der Reiter für dieses Element auf die gespeicherte Karte zurück
(ebenfalls im Protokoll vermerkt).

> **Empfohlener Ablauf für at%:** Ergebnis-Typ **„at%"** + **„normieren"** an.
> (Willst du absolute Flächendichten vergleichen, nimm **„Roh-Intensität"**.)

### Ankern auf ein gemeinsames Element (Konsistenz prüfen & korrigieren)

Der getrennte Untergrund verschiebt zwar nicht die *Skala*, kann aber die
*Einzel*-Intensität eines Elements **biasen** — vor allem bei **überlappenden
Kanten** (N-K/Mo-M₂,₃): das gemeinsame Element (z. B. **Mo**) kann zwischen
`Mo+S` und `Mo+N` **abweichen**. Dieser Bereich macht das sichtbar und optional
korrigierbar.

**Anker-Element** = ein Element, das in **mehreren** Quellmodellen vorkommt
(Kandidaten werden automatisch angeboten). **Referenzskala** = das Modell, aus dem
du dieses Element beziehst (wird automatisch aus deiner Element-Zuordnung
abgeleitet und angezeigt).

**Zwei Werkzeuge — bewusst getrennt:**

1. **„Konsistenzkarte zeigen" (Diagnose, ändert nichts).** Zeigt pixelweise
   **I_Anker(Ref) / I_Anker(Anderes)**. **≈ 1** = die Modelle stimmen dort überein
   → die Kombination ist an dieser Stelle vertrauenswürdig. **Abweichung / räumliche
   Struktur** = die Zwei-Modell-Kombination trägt dort eine Diskrepanz (z. B. an
   dicken Stellen oder Poren). **Immer zuerst diese Karte anschauen.**

2. **„Ankern aktivieren" (Korrektur).** Skaliert jedes andere Quellmodell mit
   einem **skalaren** Faktor (Verhältnis der **mittleren** Anker-Intensitäten),
   sodass seine mittlere Anker-Intensität die der Referenz trifft — die Modelle
   liegen danach explizit auf **einer** Skala. Der Faktor steht im Protokoll
   (z. B. „Ankern auf Mo (Ref Mo+S): Mo+N ×0.92"). Wirkt nur bei **Roh-Intensität**
   oder **at% + normieren**.

> ⚠️ **Vorsicht bei überlappenden Kanten.** Das Ankern nimmt einen **proportionalen**
> Skalenfehler an (alle Kanten eines Modells um denselben Faktor daneben). Beim
> **N-K/Mo-M₂,₃**-Überlapp muss das nicht gelten — dort kann Ankern **N
> überkorrigieren**. Deshalb: Ankern **nie blind** anwenden, sondern **erst die
> Konsistenzkarte** prüfen. Merksatz: **Kombinieren = korrekt zusammenfügen,
> Konsistenzkarte = wissen, ob man dem Ergebnis trauen darf.**

---

## 9. Session speichern / laden

- **Datei → Session speichern** (Strg+S) — beim **ersten Mal** wird ein
  **Ordner** abgefragt; danach überschreibt „Speichern" **denselben Ordner
  ohne Nachfrage**. Nach dem Laden ist der Ordner gesetzt → „Speichern"
  überschreibt ihn direkt.
- **Datei → Session speichern unter …** (Strg+Umschalt+S) — fragt einen neuen
  Ordner ab (mit Überschreib-Rückfrage, falls vorhanden).
- **Datei → Session laden** → diesen Ordner wählen.

Gespeichert/geladen werden:
- alle Signale (inkl. **ZLP-korrigiertem** LL/HL) und Karten als `.hspy` — inkl.
  dem **PCA-entrauschten HL** (falls erzeugt, §3b) und dem Dekonvolutions-Ergebnis.
- **alle Modelle** (§4) mit ihren Karten und Parametern → jeder gefittete Fit
  (Roh **und** PCA-Zwilling) geht nicht verloren. Roh-Modelle werden im
  `signal_hl.hspy` eingebettet, PCA-Modelle im `signal_hl_pca.hspy`; beim Laden
  wird jedes Modell aus seiner richtigen Quelle wiederhergestellt.
- alle Skalarwerte und Parameter in `session.json` — für **Reproduzierbarkeit**:
  ZLP-Bereich, MFP, Dichte, Dekonvolutionsbereich, **PCA-Parameter** (n, Normierung),
  berechnete Werte (t/λ, t), je Modell Elemente/Nur-Fit/GOS/Fit-Bereiche/Modus/
  **Fit-Signal (Roh/PCA)**, Mikroskop-Parameter, **Kalibrier-k-Faktoren** und die
  **Proben-Notizen** (Markdown).
- die **Übersichtsbilder** (Ordner `reference/`, inkl. der SI-Box) und der
  **ROI-Fit** (Unterordner `roi/`).

Nach dem Laden sind auch die **Eingabefelder und Ergebnis-Anzeigen** (z. B.
t/λ-Mittelwert, at%-Mittelwerte) wiederhergestellt — du siehst also, mit
welchen Werten gerechnet wurde.

Zusätzlich schreibt jedes Speichern **`summary.md`** (lesbare Zusammenfassung)
und **`processing.json`** (maschinenlesbar) in den Session-Ordner (§9a), dazu
das **Verarbeitungsprotokoll** und die **manuellen Messparameter**.

## 9a. Auswertungs-Zusammenfassung (für Paper / Laborbuch)

**Datei → Auswertungs-Zusammenfassung …** zeigt, **was an den Daten gemacht
wurde**:

- **Messung** — die Messparameter (Datei + deine manuellen Angaben; fehlende
  Pflichtangaben mit ⚠).
- **Vorverarbeitung** — Dateien, ZLP-Ausrichtung (Fenster, Kalibrierung, HL
  mitverschoben), Dicke (t/λ ± σ, t in nm, **Quelle von λ**), Fourier-Log-
  Dekonvolution, PCA (Komponenten), Plasmon.
- **Quantifizierung je Modell** — Elemente (at% / nur mitgefittet), Kanten mit
  Onsets, **GOS**, **Untergrund** (Power-Law, simultan oder explizit),
  **Fit-Bereiche**, **Mehrfachstreuung** (Faltung mit dem Low-Loss ja/nein),
  Feinstruktur, Onset-Kalibrierung, im Modell verwendete E₀/α/β, k-Faktoren,
  Zusammensetzung (Mittel ± σ über die Karte).
- **ROI / ELNES**, **Software-Versionen** und das **chronologische
  Verarbeitungsprotokoll** (jeder Schritt mit Zeitstempel und Parametern).
- Reiter **„Methods-Text (englisch)"** — ein **Entwurf** für den Methods-Teil.
  Platzhalter in **[eckigen Klammern]** ergänzen, Zitate prüfen (HyperSpy/eXSpy
  wie auf hyperspy.org empfohlen zitieren).

> Die Zusammenfassung baut auf dem **aktuellen Zustand** auf — sie funktioniert
> auch für ältere Sessions ohne Protokoll. Das Protokoll ergänzt Details
> (z. B. Onset-Verschiebungen, λ-Quelle, ELNES-Methode), die nur beim Rechnen
> anfallen; es wird erst ab dieser Programmversion geschrieben.
>
> **Hinweis Mehrfachstreuung:** Für die Quantifizierung wird sie hier durch
> **Faltung des Modells mit dem Low-Loss** desselben Pixels berücksichtigt
> (nicht durch Fourier-Log/Fourier-Ratio-Dekonvolution der Daten). Die
> Fourier-Log-Dekonvolution (§3a) dient nur der Plasmon-Auswertung.

---

## 10. Abbildungen bearbeiten & exportieren (Figuren-Editor)

Fast jede Abbildung lässt sich publikationsfertig aufbereiten. Überall dort,
wo ein Knopf **„Bearbeiten & Export …"** liegt (Reiter *Karten*, die
*Dicke-Map* in der Vorverarbeitung, die *Plasmon*-Karten, Spektren-Plots),
öffnet er ein Popup mit **Live-Vorschau links‑Steuerung / rechts‑Bild**.

Zeige zuerst die gewünschte Abbildung an (z. B. „Karten berechnen"), dann
**„Bearbeiten & Export …"**. Alle Änderungen wirken sofort in der Vorschau;
die zugrunde liegenden Daten werden **nicht** verändert — nur die Darstellung.

> **Zahlenwerte statt Bild:** In der Werkzeugleiste **jedes** Graphen sitzt neben
> „Figur-Editor …" der Knopf **„Daten (CSV) …"**. Er speichert genau das, was
> gerade angezeigt wird, als Tabelle (Komma-getrennt, Punkt als Dezimalzeichen,
> leere Zelle = kein Wert):
> - **Spektren** (ROI-Mittel, Netto-Kanten/ELNES, Pixel-Spektren, Vergleiche):
>   Energie + eine Spalte je Kurve. Haben die Kurven verschiedene Energieachsen
>   (z. B. HL und LL), bekommt jede Kurve ein eigenes Spaltenpaar.
> - **Karten**: Langformat `x (px), y (px), Karte1, Karte2, …` (Zeile 0 = oben,
>   wie angezeigt), mit einer Masken-Spalte, wenn „Vakuum maskieren" aktiv ist.
>
> In Excel (deutsche Einstellung) über **Daten → Aus Text/CSV** öffnen und
> „Komma" als Trennzeichen wählen.

### Was der Editor kann

- **Größe (cm)** — Breite/Höhe der Abbildung in Zentimetern (nicht Pixel), für
  reproduzierbare Abmessungen in Papern/Folien.
- **Seitenrahmen (Referenz)** — zeigt in der **Vorschau** einen Rahmen einer
  Vorlage (A4/A5 quer/hoch, PowerPoint 16:9 / 4:3 oder **benutzerdefiniert**)
  und die Abbildung darin zentriert, damit du das **Größenverhältnis Bild ↔
  Seite** siehst. **Reine Editor-Referenz:** der **Export erfolgt in Bildgröße**
  (Breite×Höhe), nicht in Seitengröße.
- **Schrift** — Familie (Arial, Times New Roman, Calibri …) und getrennte
  Punktgrößen für **Titel**, **Beschriftung** (Achsentitel) und **Ticks**.
- **Achsen-Limits** — x/y min/max festsetzen (leer = automatisch).
- **Beschriftung** (für englische Publikationen editierbar):
  - Spektren: **Titel**, **x-Achse**, **y-Achse** frei überschreibbar.
  - Karten: **Colorbar-Titel** und **je Karte ein eigener Titel** (z. B.
    Elementname umbenennen).
  - RGB: eigener **Titel**.
- **Karte** (bei Karten/RGB): **Farbskala**, **Colorbar-Breite** (relativ zur
  Karte) und **Spaltenzahl** des Karten-Rasters.
- **Linien** (bei Spektren): **Liniendicke** und **Farbe je Kurve** (Farbwähler).

### Export

- **DPI** und **Format** (PNG / PDF / SVG / TIFF) oben im Export-Block wählen.
- **„Gesamt exportieren …"** — die komplette Abbildung als eine Datei.
- **„Subfiguren einzeln (+ Colorbar) …"** (nur bei mehreren Karten) — speichert
  **jede Karte als eigene Datei** in einen Ordner, alle mit **gemeinsamer
  Farbskala** (damit direkt vergleichbar), plus die **Colorbar als separates
  Bild**. Die Dateinamen folgen den (ggf. umbenannten) Kartentiteln.

> Tipp: Die Anzeige-Einstellungen aus dem Karten-Reiter (Perzentil-Kontrast,
> Vakuum-Maske, Nullpunkt-Kappung, Maßstab, gemeinsame Skala) werden vom
> Editor übernommen — stelle die Karte also erst wie gewünscht ein, dann
> „Bearbeiten & Export …".

---

## 11. Praxis-Workflow: Stickstoff in MoS₂ mit Referenzspektrum (MLLS)

Dieser Abschnitt führt **von den Rohdaten bis zu belastbaren N/S-, S/Mo- und
O/S-Werten** für N-haltige MoS₂-Proben mit einer N-freien Referenzprobe
(Dual-EELS-SI von Probe und Referenz, z. B. 300 kV, α 30 / β 40 mrad). Die
Zahlenwerte unten sind Beispiele/Startwerte – an die eigenen Daten anpassen.

### Warum nicht einfach der normale GOS-Fit?

Die GOS-Kanten sind idealisierte Atom-Rechnungen. Die **Weißlinien** der Mo-M-
Kanten kennen sie nicht. Bei ~400 eV liegt **N-K direkt auf Mo-M₂,₃** – der Fit
„erklärt" den fehlenden Mo-Rest dann mit Stickstoff (auf einer **N-freien** Probe
kann so **deutliches Schein-N** entstehen). Abhilfe: das **gemessene Spektrum der
Referenzprobe** vertritt Mo als **eine** skalierbare Komponente (MLLS); die N-K-
Kante (GOS) nimmt nur noch auf, was die Probe **zusätzlich** zur Referenz hat.

> **Worauf es ankommt** (auch bei eigenen Skript-Auswertungen):
> 1. **Energieachsen:** Nach `align_zero_loss_peak(calibrate=True)` haben die
>    HL-Achsen zweier Messungen **verschiedene Offsets**. Legt man beide Arrays
>    auf eine gemeinsame Achse, entsteht ein Energieversatz (scheinbare Kanten-
>    verschiebung, falsch interpretiertes δ). Das Programm interpoliert die
>    Referenz immer über **ihre eigene Achse** – dieser Fehler kann hier nicht
>    passieren.
> 2. **Auflösung:** Haben Probe und Referenz verschiedene ZLP-Breiten, ist eine
>    Entfaltung auf die bessere Auflösung schlecht gestellt; richtig ist die
>    **Kreuzfaltung** (beide Spektren gleich *verschlechtern*).
> 3. **Dickenfenster:** Bei dickeninhomogener Referenz nur Referenz-Pixel ähnlicher
>    Dicke (t/λ) verwenden.
> 4. **Energieversatz δ und Fenstergrenzen** sind die größten Stellschrauben.
>    δ nie blind frei fitten (→ δ-Scan); das N-Fenster **nicht** direkt an der
>    Mo-M₃-Kante beginnen lassen (→ Schritt 6).

### Was du brauchst

| | Probe | Referenz |
|---|---|---|
| Daten | Low-Loss **und** High-Loss (Dual-EELS) | Low-Loss **und** High-Loss, als **gespeicherte Session** |
| Bedingungen | – | **N-frei**, bekannte Zusammensetzung (MoS₂ bzw. EDX); **gleiche** Strahlenergie, Winkel, Dispersion |
| Vorverarbeitung | ZLP ausgerichtet (HL mit), **Dicke** | ZLP ausgerichtet (HL mit), **Dicke** (für das t/λ-Fenster) |

### Schritt 1 – Referenz-Session vorbereiten (einmalig je Referenzprobe)

1. **Vorverarbeitung**: Low-Loss und High-Loss der Referenzprobe laden (§1).
2. **ZLP ausrichten**, „High-Loss mit ausrichten" **an** (§2).
3. **Dicke bestimmen** (§3) – **Pflicht** für das t/λ-Fenster.
4. Ggf. Pixel ausschließen (Pt-Schicht, Löcher; §7).
5. **Session speichern** (§9). Einen Quant-Fit brauchst du dort nicht.

### Schritt 2 – Probe laden und vorverarbeiten

1. Low-Loss + High-Loss der Probe laden, **ZLP ausrichten** (HL mit).
2. **Dicke bestimmen – jetzt.** Nach der Kreuzfaltung (Schritt 4) trägt das
   Low-Loss auch die Streuung der Referenz; Dicke und Dekonvolution sind dann
   **gesperrt**.
3. Ggf. Pixel ausschließen. Keine Fourier-Log-Dekonvolution, kein PCA-Fit.
4. **Session speichern** (z. B. `Probe_roh`) – die Kreuzfaltung verändert die
   Daten dieser Session dauerhaft; so bleibt ein Rohstand.

### Schritt 3 – Modell „N" anlegen

Gruppe „Modelle" → **„+ Neu"** → Name **`N`**.

| Feld | Einstellung | Warum |
|---|---|---|
| **Elemente** | `Mo, N` | Mo wird durch die Referenz vertreten |
| **Nur zum Fit** | leer | C-K liegt unterhalb des Fensters |
| **Mikroskop-Parameter** | 300 kV, 30 mrad, 40 mrad | wie Referenz |
| **Fit-Bereiche** | z. B. **`365-525`** | im Plateau-Bereich wählen, s. Schritt 6 (zu tiefer Fensteranfang verfälscht das Ergebnis) |
| **GOS** | `dft` | genauer als hydrogenisch |
| **Low-Loss einbinden** | **an** | Pflicht (I₀-Normierung der Referenz + Mehrfachstreuung) |
| **Feinstruktur** | **aus** | würde den N-Peak in die Mo-M₂,₃-Feinstruktur schlucken |
| **Bereichs-Modus / Fit-Signal** | Automatisch / Roh | |

### Schritt 4 – Referenz erzeugen (mit Kreuzfaltung)

Gruppe **3. Modell** → **„Aus Session erzeugen …"** → Session-Ordner der Referenz wählen.
Im Dialog (für MoS₂ vorbelegt):

| Feld | Wert | Bedeutung |
|---|---|---|
| **Fitbereich Referenz-Fit** | `130-330` | GOS-Fit der Referenz (Mo-Kante muss drin liegen, ~35 eV Vorkante) |
| **Referenz-Elemente** | **`Mo`** | **nur Mo!** Mit `Mo, S` wäre S/Mo der Probe fest gleich dem der Referenz |
| **Abziehen (Nur-Fit)** | `S, C` | werden in der Referenz gefittet und aus dem Muster entfernt. **N nie eintragen** |
| **Angleichung** | **Kreuzfaltung** | Referenz ⊗ LL(Probe), Probe ⊗ LL(Referenz) |
| **t/λ von … bis** | t/λ(Probe) ± 0,05 (vorbelegt) | nur Referenz-Pixel ähnlicher Dicke |
| **Faltungskern bis** | 150 eV | ZLP + Plasmonen |
| **Zusammensetzung Referenz** | `Mo=33.33, S=66.67` | nur wenn die Referenz nachweislich MoS₂ ist – sonst **EDX-Werte der Referenz** |
| **S-Kalibrierbereich** | **`130-215`** | S der Referenz mit reinem GOS-S-Fit; **das S-Modell der Probe muss genau diesen Bereich nutzen** |
| **k übernehmen** | an | setzt die k-Faktoren ins Modell `N` (Gruppe 6) |

Die Abfrage „Probe kreuzfalten?" mit **Ja** bestätigen. Das Protokoll zeigt dann
u. a. die verwendeten Referenz-Pixel (t/λ-Fenster, Anzahl), die ZLP-FWHM von
Referenz und Probe sowie die k-Faktoren.

> Die Kreuzfaltung passiert **einmal** (idempotent). Eine Referenz mit **anderem**
> Kern (andere Referenzprobe/anderes t/λ-Fenster) wird abgelehnt → Rohstand aus
> Schritt 2 öffnen. „Exportieren …" speichert die Referenz; sie enthält den
> Low-Loss-Kern der **Probe**, für die sie erzeugt wurde – für eine andere Probe
> neu erzeugen.

### Schritt 5 – Energieversatz δ prüfen und fixieren (δ-Scan)

**„δ-Scan …"** → Bereich −1,5 … +1,5 eV, Anker-Fenster `389-396, 409-418` →
**„Scan starten"**. Der Dialog zeigt N/S (oder at%) und χ² gegen δ sowie die
**unabhängigen Anker** (Kreuzkorrelation der Kantenflanken). Die Mo-M₃-Flanke
(389–396 eV) liegt **unter** dem N-K-Onset und ist der sauberste Anker.

- **δ fixieren** auf den M₃-Anker → „Modell erstellen".
- Liegen χ²-Minimum und Anker weit auseinander **und** ändert sich N/S stark mit
  δ, die Spanne als systematische Unsicherheit angeben.

### Schritt 6 – Fenster prüfen: Mo-Konsistenz (nicht überspringen)

Ein zweites Modell **`O`**: Elemente `Mo, O`, Bereich `480-600`, gleiche Referenz
(MLLS an). Es misst Mo **unabhängig** von der N-Überlappung. Beide Modelle fitten,
dann im Reiter **Kombinieren** → Anker-Element **Mo** → **„Konsistenzkarte
zeigen"**: Mo(N-Modell)/Mo(O-Modell) sollte **≈ 1** sein.

Vorgehen: den **Anfang des N-Fensters schrittweise variieren** (z. B. 330, 345,
355, 360, 370 eV … bis 525 eV) und je Fenster Mo(O)/Mo(N), S/Mo und N/S notieren.
Beginnt das Fenster zu tief, kann der Power-Law-Untergrund das Ausläufer-Gemisch
(C-K, Mo-M₄,₅, S-L) nicht abbilden; Mo und N tauschen dann Intensität
(Mo(O)/Mo(N) deutlich ≠ 1, N/S zu hoch). Ab einem bestimmten Fensteranfang
stellt sich ein **Plateau** ein (Mo(O)/Mo(N) ≈ 1, Werte stabil). **Fenster im
Plateau wählen** und die Plateau-Spanne als Unsicherheit angeben. Dasselbe gilt
für ein Untergrundfenster in eigenen Skripten.

### Schritt 7 – Modell „S"

Modell **`S`**: Elemente `S`, Bereich **`130-215`** (= S-Kalibrierbereich aus
Schritt 4), **MLLS aus** (reines GOS; Mo-M₄,₅ beginnt erst bei 227 eV).

### Schritt 8 – Karten fitten und kombinieren

1. Alle drei Modelle (`N`, `S`, `O`) über die ganze Karte fitten (Warteschlange,
   §6). Mit Referenz läuft automatisch ein einfacher Fit mit eigenen Startwerten.
2. Reiter **Kombinieren**: **S ← `S`**, **Mo, N ← `N`**, **O ← `O`**, **at% +
   auf Auswahl normieren**, **„k-Faktoren aus Modell: `N`"** an.
3. Für die Zahl ohne O die Zeile O weglassen (at% bezogen auf Mo + S + N).

Die Rechnung entspricht damit: S/Mo = 2 · (I_S,Probe / I_S,Referenz) / yscale
(Mo relativ zur Referenz), N/S = I_N / I_S (beide GOS).

### Schritt 9 – Plausibilität

O unbedingt mitbetrachten: Ein hoher O-Anteil kann zeigen, dass eine Probe eher
oxidiert als nitridiert ist. Die Unsicherheit ist **systematisch** (Fensterwahl,
Mo-Weißlinien-Änderung durch Oxidation, GOS ~10–20 %), nicht statistisch.
Pflicht-Gegenproben:

1. **Zweite Messung der Referenzprobe** mit derselben Referenz → Erwartung N ≈ 0.
2. **EDX** als Anker (N, O, S/Mo) – mit den Vorbehalten aus §7.
3. **Netto-Kante** (Pixel-Inspektor, „Modell (voll − Element)", N): vor 395 eV ≈ 0.

### Schritt 10 – Speichern und dokumentieren

1. **Session speichern** – Modelle, Referenz (`mlls_reference__<Modell>.hspy`),
   Kreuzfaltungs-Kern (`session.json → crossconv`) und Karten.
2. **Auswertungs-Zusammenfassung** (§9a): Kreuzfaltung, Referenz-Pixel, Modus,
   Versatz (fest/gefittet) und k-Faktoren stehen im Protokoll und im Methods-Text.
3. In **Proben-Info**: Referenzprobe, Plateau-Spanne aus Schritt 6, EDX-Werte,
   Ergebnis der Gegenprobe.

### Andere Werkstoffe

Nichts davon ist auf MoS₂ festgelegt. Das Prinzip gilt immer, wenn ein leichtes
Element auf der Kante eines Matrix-Elements liegt, dessen Form das GOS schlecht
trifft (Weißlinien von Übergangsmetallen, z. B. Ti-L₂,₃ / V-L₂,₃ / Cr-L₂,₃ auf
bzw. neben N-K oder O-K). Vorgehen: Referenzprobe **ohne** das gesuchte Element
messen und als Session speichern → in Schritt 4 deren **Matrix-Elemente** als
„Referenz-Elemente" eintragen (z. B. `Ti, O`) → Rest wie oben.

---

## Kurz-Checkliste

1. LL + HL laden (DM-Dateien **oder** Velox-`.emd` in einem Schritt)
2. ZLP ausrichten (HL mit)
3. *(optional: Dicke · Dekonvolution §3a · PCA-Rauschfilter §3b)*
4. Elemente (+ ggf. **Nur-Fit** wie C) → *unerklärte Kante?* **Kanten-
   Inspektor** → Mikroskop-Parameter → **Bereiche wählen** (Vorkanten-Fenster!)
   → Modell-Optionen (Feinstruktur AUS, **Fit-Signal = Roh**) → **Modell erstellen**
5. Einzelpixel-Fit + **interaktiv prüfen** (Residuum flach?)
6. **Ganze Karte fitten** *(optional Roh+PCA-Zwilling zum Vergleich)*
7. **Karten berechnen** (at%) → Darstellung anpassen → **Bearbeiten & Export**
8. **Session speichern** (Ordner, inkl. aller Modelle)

**N in MoS₂ (oder schwache Kante auf Weißlinien-Kante):** zusätzlich
**MLLS-Referenz** (§11) – Dicke VOR der Kreuzfaltung → „Aus Session erzeugen …"
(N-freie Referenz, nur **Mo**, S+C abziehen, **Kreuzfaltung**, t/λ-Fenster, Zusammensetzung +
S-Kalibrierbereich 130–215) → **δ-Scan**, δ am Mo-M₃-Anker fixieren → Modelle
`N` (Mo, N, ≥ 360–525), `O` (Mo, O, 480–600), `S` (S, 130–215, ohne MLLS) →
**Mo-Konsistenz** prüfen → **Kombinieren** mit k-Faktoren → Gegenprobe/EDX.

---

## Häufige Stolpersteine

- **Warnung „invalid value in divide"** bei at%: einzelne Pixel haben 0
  Gesamtsignal (Vakuum) → 0/0 = NaN. Mit **Vakuum maskieren** ausblenden.
- **Kein Vorkanten-Fenster** gewählt → Untergrund schlecht angepasst →
  falsche at%. Immer ein Fenster vor der ersten Kante einschließen.
- **Unerklärte Stufe im Spektrum** (oft ~284 eV) → meist **Kohlenstoff**
  (Kontamination/Trägerfilm). Mit dem **Kanten-Inspektor** identifizieren und
  als **Nur-Fit**-Element aufnehmen (mitmodelliert, aber nicht in at%).
- **Ein PowerLaw über einen sehr breiten Bereich** (z. B. 130–500 eV) sitzt im
  hohen Energiebereich oft schlecht und bei überlappenden Kanten (z. B. N-K /
  Mo-M₂,₃ um 400 eV) wird die Trennung ungenau. Fit-Fenster enger/aufgeteilt
  wählen und problematische Überlappungsbereiche ggf. aussparen.
- **Viel N auf einer N-freien Probe** (GOS-Fit) → Mo-M₂,₃-Weißlinien-
  Rest landet in N-K. Mit **MLLS-Referenz** auswerten (§11).
- **MLLS: „Kein Vorkanten-Fenster vor … eV"** → „Fitbereich Referenz-Fit" beginnt
  zu spät; der Untergrund braucht ~35 eV vor der ersten Kante (S-L₂,₃: ab ~130 eV).
- **MLLS: S:Mo ändert sich zwischen Proben nicht** → Referenz mit `Mo, S` erzeugt;
  dann ist es das Verhältnis der Referenz. Referenz nur mit **Mo** erzeugen (§11).
- **MLLS: N und S/Mo springen mit dem Fitbereich** → N-Fenster zu tief gestartet;
  Mo-Konsistenz mit einem O-Modell prüfen und im Plateau bleiben (§11, Schritt 6).
- **„Dickenbestimmung nicht möglich: … kreuzgefaltet"** → Dicke muss VOR der
  Kreuzfaltung bestimmt werden; Rohstand-Session öffnen.
- **„Probe ist bereits mit dem Low-Loss einer ANDEREN Referenz kreuzgefaltet"** →
  pro Session nur ein Kern; Rohstand öffnen und Referenz neu erzeugen.
- **Zwei Proben-Spektren außerhalb des Programms vergleichen** (eigene Skripte):
  nie beide Arrays auf EINE Energieachse legen – nach der ZLP-Kalibrierung haben
  die Sessions verschiedene Offsets (typisch: bis zu einigen eV).
- **Feinstruktur an** → Fit dauert ewig. Für at%-Karten ausschalten.
- **Fit sehr langsam / nur ~1 Kern ausgelastet** — das ist normal (HyperSpy
  fittet pixelweise single-threaded). Enger gewählte Bereiche und Methode
  `fast` verkürzen die Zeit.
- **PCA-Karten zeigen ein Dickenmuster** — normal: PCA macht ein dickenkorreliertes
  Muster sichtbar, das im Roh-Rauschen unterging. Mit **„Dicke-Korrelation"** (§7)
  prüfen, ob es echte Physik oder ein PCA-Artefakt ist; **Zahlen aus dem Roh-Fit**
  nehmen. Residuum im „PCA vs. Roh"-Reiter (§3b) muss strukturlos sein — sonst **n**
  erhöhen.
- **„HL-Anzeige: PCA-entrauscht" ist ausgegraut** — es wurde noch kein PCA-Signal
  erzeugt. Erst in der Vorverarbeitung **„PCA-Zerlegung"** + **„Rekonstruieren"**
  (§3b) ausführen.
- **Nach dem Laden stehen die Nur-Fit-Elemente wieder korrekt getrennt** — richtig
  so; sie zählen weiterhin nur zum Fit, nicht in die at%.
