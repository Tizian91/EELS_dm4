"""Hauptfenster der EELS-GUI."""

from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Callable, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..core import power
from ..core.session import EELSSession
from ..core.worker import run_in_thread
from . import hs_plot, settings
from .combine_tab import CombineTab
from .inspect_tab import InspectTab
from .plasmon_tab import PlasmonTab
from .preprocess_tab import PreprocessTab
from .quant_tab import QuantTab
from .reference_tab import ReferenceTab
from .roi_tab import RoiTab


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("EELS Auswertung")
        self.resize(1200, 760)

        self.session = EELSSession()
        self._threads: List[Any] = []  # Referenzen halten (GC-Schutz)
        self.busy = False  # True, solange ein Hintergrund-Worker laeuft
        self.session_path: Optional[str] = None  # zuletzt gespeicherter/geladener Ordner
        self._notes_dialog = None  # Proben-Info-Fenster (nicht-modal)
        self._metadata_dialog = None  # Metadaten-Fenster (nicht-modal)
        self._summary_dialog = None   # Auswertungs-Zusammenfassung (nicht-modal)
        self._help_dialogs: List[Any] = []  # offene Anleitungs-Fenster (GC-Schutz)

        self._build_menu()
        self._build_toolbar()
        self._build_log_dock()
        self._build_tabs()

        # Fortschrittsleiste in der Statuszeile (anfangs versteckt)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(260)
        self.progress_bar.setVisible(False)
        self.statusBar().addPermanentWidget(self.progress_bar)
        # Abbruch-Knopf fuer langlaufende Berechnungen (nur bei Fortschritt sichtbar)
        self._active_worker = None
        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.setToolTip(
            "Bricht die laufende Berechnung ab. Wirkt nach dem aktuell "
            "gefitteten Pixel (kooperativer Abbruch).")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._request_cancel)
        self.statusBar().addPermanentWidget(self.btn_cancel)
        self.statusBar().showMessage("Bereit.")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt-Signatur
        power.allow_sleep()  # Ruhemodus wieder freigeben
        super().closeEvent(event)

    def _on_progress(self, done: int, total: int) -> None:
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(done)
        self.progress_bar.setFormat(f"%v / %m Pixel (%p%)")
        self.statusBar().showMessage(f"Fit laeuft: Pixel {done}/{total}")

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_tabs(self) -> None:
        self.tabs = QTabWidget()
        self.preprocess_tab = PreprocessTab(self.session, self.run_async, self.log)
        self.quant_tab = QuantTab(self.session, self.run_async, self.log)
        self.inspect_tab = InspectTab(self.session, self.run_async, self.log)
        self.plasmon_tab = PlasmonTab(self.session, self.run_async, self.log)
        self.reference_tab = ReferenceTab(self.session, self.run_async, self.log)
        self.roi_tab = RoiTab(self.session, self.run_async, self.log)
        self.combine_tab = CombineTab(self.session, self.run_async, self.log)
        # Tabs sollen waehrend laufender Worker nicht auf die Signale/Modelle
        # zugreifen (HyperSpy ist nicht thread-sicher).
        self.inspect_tab.is_busy = lambda: self.busy
        self.quant_tab.is_busy = lambda: self.busy
        self.plasmon_tab.is_busy = lambda: self.busy
        self.roi_tab.is_busy = lambda: self.busy
        self.combine_tab.is_busy = lambda: self.busy
        self.roi_tab.get_quant_config = self.quant_tab.quant_config
        self.roi_tab.enqueue_roi_map = self.quant_tab.enqueue_roi_map
        self.quant_tab.on_queue_done = self._after_queue
        self.preprocess_tab.open_metadata = self.open_metadata
        # Pixel-Ausschluss (z. B. Pt-Schutzschicht): ein Editor fuer alle Reiter.
        self.quant_tab.open_exclusion = self.open_exclusion_dialog
        self.combine_tab.panel.open_exclusion = self.open_exclusion_dialog
        self.roi_tab.panel.open_exclusion = self.open_exclusion_dialog
        self.quant_tab.ratio_panel.open_exclusion = self.open_exclusion_dialog
        self.roi_tab.ratio_panel.open_exclusion = self.open_exclusion_dialog
        # Kanten-Inspektor im Pixel-Inspektor kann Elemente in den Quant-Tab
        # uebernehmen (→ Elemente / → Nur-Fit) und nutzt dessen Elementliste
        # fuer die Kantenmarker (auch ohne erstelltes Modell).
        self.inspect_tab.add_element_cb = self.quant_tab._add_element
        self.inspect_tab.get_elements = self.quant_tab.current_elements
        # Uebersichtsreiter nutzt die Farbskala (current_spec) der Quant-/ROI-
        # Karten-Canvas, damit das eingeblendete Overlay denselben Farbbalken hat.
        self.reference_tab._quant_spec = self.quant_tab.canvas_maps.current_spec
        self.reference_tab._roi_spec = self.roi_tab.panel.canvas.current_spec
        # Wenn in der Vorverarbeitung ein PCA-Signal entsteht/wegfaellt, den
        # globalen HL-Anzeigeschalter (Ansicht-Menue) neu bewerten.
        self.preprocess_tab.on_pca_changed = self._update_view_menu
        # Nach dem Laden eines Survey-Bilds (z. B. aus einer Velox-EMD) den
        # Uebersichts-Reiter (Bildauswahl) auffrischen.
        self.preprocess_tab.on_survey_loaded = self.reference_tab.refresh_after_load
        self.tabs.addTab(self.preprocess_tab, "Vorverarbeitung")
        self.tabs.addTab(self.quant_tab, "Quantifizierung")
        self.tabs.addTab(self.plasmon_tab, "Plasmon")
        self.tabs.addTab(self.inspect_tab, "Pixel-Inspektor")
        self.tabs.addTab(self.roi_tab, "ROI")
        self.tabs.addTab(self.reference_tab, "Uebersichtsbilder")
        self.tabs.addTab(self.combine_tab, "Kombinieren")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Prominente Kopfzeile mit editierbarem Session-Namen (immer sichtbar).
        container = QWidget()
        v = QVBoxLayout(container)
        v.setContentsMargins(8, 4, 8, 0)
        header = QHBoxLayout()
        lbl = QLabel("Session:")
        self.name_edit = QLineEdit(self.session.name)
        font = self.name_edit.font()
        font.setPointSize(font.pointSize() + 4)
        font.setBold(True)
        self.name_edit.setFont(font)
        self.name_edit.setToolTip("Session-Name - hilft, mehrere geoeffnete "
                                  "Instanzen auseinanderzuhalten.")
        self.name_edit.editingFinished.connect(self._rename_from_field)
        header.addWidget(lbl)
        header.addWidget(self.name_edit, 1)
        btn_notes = QPushButton("📝 Proben-Info …")
        btn_notes.setToolTip("Freie Notizen zur Probe (Markdown, mit Tabellen) - "
                             "wird mit der Session gespeichert.")
        btn_notes.clicked.connect(self.open_notes)
        header.addWidget(btn_notes)
        v.addLayout(header)
        v.addWidget(self.tabs, 1)
        self.setCentralWidget(container)
        self._update_title()

    def _rename_from_field(self) -> None:
        name = self.name_edit.text().strip() or "untitled"
        self.session.name = name
        self._update_title()

    def _update_title(self) -> None:
        self.setWindowTitle(f"EELS - {self.session.name}")

    def _sync_name_field(self) -> None:
        """Namensfeld + Titel an die aktuelle Session angleichen."""
        self.name_edit.setText(self.session.name)
        self._update_title()

    def _on_tab_changed(self, index: int) -> None:
        # Beim Wechsel auf den Inspektor die Navigatoren auffrischen -
        # aber NICHT, solange ein Worker die Signale benutzt (Thread-Sicherheit).
        if self.tabs.widget(index) is self.inspect_tab and not self.busy:
            self.inspect_tab.refresh_navigators()
        if self.tabs.widget(index) is self.reference_tab:
            # Neu zeichnen: uebernimmt auch eine inzwischen im Karten-Reiter
            # geaenderte Farbskala ins Overlay (_show ruft _sync_map_combo).
            self.reference_tab._refresh_model_combo()   # neue ROI-Karten
            self.reference_tab._show()
        if self.tabs.widget(index) is self.roi_tab and not self.busy:
            self.roi_tab.refresh_navigator()
            # Modelle koennen seit dem Laden neu entstanden sein (Vorlage,
            # 'Modell erstellen', Umbenennen) -> Auswahl + Tabelle angleichen.
            self.roi_tab.refresh_models()
        if self.tabs.widget(index) is self.combine_tab:
            self.combine_tab._refresh_model_combos()
            self.combine_tab.refresh_list()   # Status (veraltet?) aktualisieren
        self._update_view_menu()

    def _after_queue(self) -> None:
        """Nach der Fit-Warteschlange: neue Ganzkarten-Fits und Pixelkarten
        im ROI-Reiter und im Kombinieren-Reiter sichtbar machen."""
        self.roi_tab.refresh_models()
        self.quant_tab.ratio_panel.mark_dirty()
        self.combine_tab._refresh_model_combos()
        self.combine_tab.refresh_list()

    # ------------------------------------------------------------------
    # Globale HL-Anzeigequelle (roh / PCA-entrauscht)
    # ------------------------------------------------------------------
    def _update_view_menu(self) -> None:
        """Verfuegbarkeit/Zustand des HL-PCA-Schalters an die Session angleichen."""
        if not hasattr(self, "act_hl_pca"):
            return
        has_pca = self.session.has_hl_pca()
        self.act_hl_pca.setEnabled(has_pca)
        # Ohne PCA-Signal zwingend Roh; sonst Haken an die Session-Quelle koppeln.
        if not has_pca:
            self.session.hl_display_source = "raw"
        self.act_hl_pca.blockSignals(True)
        self.act_hl_pca.setChecked(self.session.hl_display_source == "pca")
        self.act_hl_pca.blockSignals(False)
        # Fit-auf-PCA-Bedienelemente im Quant-Reiter mitfuehren.
        try:
            self.quant_tab._update_pca_controls()
        except Exception:  # noqa: BLE001
            pass

    def _on_hl_source_toggled(self, checked: bool) -> None:
        self.session.hl_display_source = "pca" if checked else "raw"
        self._apply_hl_display_source()
        self.log(f"HL-Anzeige: {'PCA-entrauscht' if checked else 'Rohdaten'}.")

    def _apply_hl_display_source(self) -> None:
        """HL-basierte Graphen mit der aktuellen Anzeige-Quelle neu zeichnen."""
        if self.busy:
            return
        try:
            self.inspect_tab.refresh_hl_display()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.roi_tab.refresh_hl_display()
        except Exception:  # noqa: BLE001
            pass

    def _placeholder(self, text: str):
        w = QPlainTextEdit(text)
        w.setReadOnly(True)
        return w

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&Datei")
        act_new = m.addAction("Neue Session", self.new_session)
        act_new.setShortcut("Ctrl+N")
        m.addSeparator()
        act_save = m.addAction("Session speichern", self.save_session)
        act_save.setShortcut("Ctrl+S")
        act_save_as = m.addAction("Session speichern unter ...", self.save_session_as)
        act_save_as.setShortcut("Ctrl+Shift+S")
        m.addAction("Session laden ...", self.load_session)
        m.addSeparator()
        m.addAction("Proben-Info / Notizen ...", self.open_notes)
        m.addAction("Metadaten / Messparameter ...", self.open_metadata)
        m.addAction("Auswertungs-Zusammenfassung ...", self.open_summary)
        m.addSeparator()
        m.addAction("Beenden", self.close)

        # --- Ansicht: globale HL-Anzeigequelle (roh / PCA-entrauscht) ---
        v = self.menuBar().addMenu("&Ansicht")
        self.act_hl_pca = v.addAction("High-Loss: PCA-entrauscht anzeigen")
        self.act_hl_pca.setCheckable(True)
        self.act_hl_pca.setChecked(False)
        self.act_hl_pca.setEnabled(False)
        self.act_hl_pca.setToolTip(
            "Zeigt in den HL-Graphen (z. B. Pixel-Inspektor) das PCA-entrauschte "
            "Signal statt der Rohdaten. Nur die ANZEIGE - Fits laufen immer auf "
            "den Rohdaten. Erst nach 'PCA-Zerlegung' + 'Rekonstruieren' in der "
            "Vorverarbeitung verfuegbar.")
        self.act_hl_pca.toggled.connect(self._on_hl_source_toggled)

        h = self.menuBar().addMenu("&Hilfe")
        h.addAction("Anleitung (Manual) ...",
                    lambda: self._open_doc("Manual.md", "Anleitung - Manual"))
        h.addAction("Feature-Ueberblick (README) ...",
                    lambda: self._open_doc("README.md", "Feature-Ueberblick - README"))

    def _build_toolbar(self) -> None:
        """Sichtbare Werkzeugleiste fuer den globalen HL-Anzeigeschalter.

        Dieselbe QAction wie im Menue 'Ansicht' - Menue und Toolbar bleiben
        automatisch synchron. So ist das Umschalten roh<->PCA jederzeit sichtbar
        (nicht im Menue versteckt).
        """
        tb = QToolBar("Ansicht")
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.addWidget(QLabel(" HL-Anzeige: "))
        tb.addAction(self.act_hl_pca)
        self.addToolBar(tb)

    def _open_doc(self, filename: str, title: str) -> None:
        from .markdown_view import project_doc_path, show_markdown_file
        dlg = show_markdown_file(self, project_doc_path(filename), title)
        if dlg is not None:
            self._help_dialogs.append(dlg)
            dlg.finished.connect(
                lambda _=0, d=dlg: self._help_dialogs.remove(d)
                if d in self._help_dialogs else None)

    def open_notes(self) -> None:
        """Oeffnet das (nicht-modale) Proben-Info-Fenster fuer die aktuelle Session."""
        from .notes_dialog import NotesDialog
        if self._notes_dialog is None:
            self._notes_dialog = NotesDialog(self)
        else:
            self._notes_dialog.load_from_session()
        self._notes_dialog.show()
        self._notes_dialog.raise_()
        self._notes_dialog.activateWindow()

    def open_metadata(self) -> None:
        """Oeffnet das (nicht-modale) Metadaten-/Messparameter-Fenster."""
        from .metadata_dialog import MetadataDialog
        if self._metadata_dialog is None:
            self._metadata_dialog = MetadataDialog(self)
        else:
            self._metadata_dialog.refresh()
        self._metadata_dialog.show()
        self._metadata_dialog.raise_()
        self._metadata_dialog.activateWindow()

    def open_exclusion_dialog(self) -> None:
        """Editor fuer ausgeschlossene Pixel (modal) - wirkt auf alle Reiter."""
        if self.busy:
            QMessageBox.information(self, "Bitte warten",
                                    "Es laeuft eine Berechnung. Bitte abwarten.")
            return
        import numpy as np

        from ..core import exclusion as exc
        from ..core import inspect as insp
        from ..core import quantification as qmod
        from .exclusion_dialog import ExclusionDialog

        s = self.session
        grid = exc.nav_shape(s)
        backdrops = {}
        if s.has_hl:
            try:
                backdrops["Navigator (HL-Summe)"] = np.asarray(
                    insp.navigator_image(s.signal_hl).data, dtype=float)
            except Exception:  # noqa: BLE001
                pass
        thick = qmod.thickness_reference(s)
        if thick is not None:
            backdrops[f"Dicke ({thick[1]})"] = thick[0]
        for mn in s.model_names():
            mi = s.get_model_instance(mn)
            for el, m in (mi.maps or {}).items():
                backdrops[f"Karte {mn}: {el}"] = np.asarray(m.data, dtype=float)
        if grid is None and backdrops:
            grid = next(iter(backdrops.values())).shape
        backdrops = {k: v for k, v in backdrops.items()
                     if getattr(v, "ndim", 0) == 2 and v.shape == tuple(grid or ())}
        if not backdrops:
            QMessageBox.information(self, "Hinweis",
                                    "Kein Spektrumbild/keine Karte geladen.")
            return
        dlg = ExclusionDialog(s.excluded_regions, s.exclusion_enabled,
                              backdrops, self)
        if dlg.exec_() != dlg.Accepted:
            return
        s.excluded_regions = dlg.result_regions()
        s.exclusion_enabled = dlg.result_enabled()
        ex = exc.excluded_mask(s.excluded_regions, grid)
        n = int(ex.sum()) if ex is not None else 0
        state = "aktiv" if s.exclusion_enabled else "inaktiv"
        s.record("exclusion", "Pixels excluded from evaluation",
                 regions=s.excluded_regions, n_excluded_pixels=n,
                 enabled=s.exclusion_enabled)
        self.log(f"Pixel-Ausschluss ({state}): {len(s.excluded_regions)} "
                 f"Bereich(e), {n} Pixel.")
        self.refresh_exclusion()

    def refresh_exclusion(self) -> None:
        """Alle Karten-Anzeigen nach geaendertem Pixel-Ausschluss neu zeichnen."""
        for fn in (self.quant_tab._replot_maps, self.combine_tab.panel._replot,
                   self.roi_tab.panel._replot, self.reference_tab._show):
            try:
                fn()
            except Exception as exc_:  # noqa: BLE001
                self.log(f"Neuzeichnen nach Ausschluss fehlgeschlagen: {exc_}")

    def open_summary(self) -> None:
        """Oeffnet die (nicht-modale) Auswertungs-Zusammenfassung."""
        from .summary_dialog import SummaryDialog
        if self._summary_dialog is None:
            self._summary_dialog = SummaryDialog(self)
        else:
            self._summary_dialog.refresh()
        self._summary_dialog.show()
        self._summary_dialog.raise_()
        self._summary_dialog.activateWindow()

    def _build_log_dock(self) -> None:
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        dock = QDockWidget("Protokoll", self)
        dock.setWidget(self.log_view)
        dock.setAllowedAreas(Qt.BottomDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)

    # ------------------------------------------------------------------
    # Infrastruktur fuer Tabs
    # ------------------------------------------------------------------
    def log(self, message: str) -> None:
        ts = _dt.datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{ts}] {message}")
        self.log_view.moveCursor(QTextCursor.End)
        self.session.add_log(message)

    def run_async(
        self,
        fn: Callable,
        on_finished: Callable[[Any], None],
        busy_msg: str = "Arbeite ...",
        *args: Any,
        with_progress: bool = False,
        **kwargs: Any,
    ) -> None:
        """Fuehrt ``fn(*args, **kwargs)`` im Hintergrund aus und haelt die GUI responsiv.

        Mit ``with_progress=True`` bekommt ``fn`` ein ``progress_cb(done, total)``
        und die Fortschrittsleiste wird angezeigt.
        """
        if self.busy:
            # HyperSpy-Objekte sind nicht thread-sicher -> nur ein Worker zugleich.
            QMessageBox.information(
                self, "Bitte warten",
                "Es laeuft bereits eine Berechnung. Bitte abwarten, bis sie "
                "abgeschlossen ist.")
            return
        # Interaktive HyperSpy-Fenster (model.plot) VOR dem Worker schliessen:
        # sie haengen an den Parameter-Events und wuerden aus dem Worker-Thread
        # neu gezeichnet (nicht thread-sicher; bei geschlossener Figur Absturz
        # mitten in as_signal -> Komponenten bleiben deaktiviert).
        try:
            if hs_plot.close_model_plots(self.session):
                self.log("Interaktives HyperSpy-Fenster geschlossen (wird waehrend "
                         "Berechnungen nicht aktualisiert) - danach neu oeffnen.")
        except Exception:  # noqa: BLE001
            pass
        self.statusBar().showMessage(busy_msg)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.busy = True
        power.prevent_sleep()  # PC waehrend der Berechnung wachhalten
        self.log(busy_msg)

        if with_progress:
            self.progress_bar.setRange(0, 0)  # unbestimmt bis zum ersten Update
            self.progress_bar.setVisible(True)
            self.btn_cancel.setEnabled(True)
            self.btn_cancel.setText("Abbrechen")
            self.btn_cancel.setVisible(True)

        def _finish_common():
            self.busy = False
            power.allow_sleep()
            QApplication.restoreOverrideCursor()
            self.progress_bar.setVisible(False)
            self._hide_cancel()

        def _done(result):
            _finish_common()
            self.statusBar().showMessage("Fertig.", 4000)
            try:
                on_finished(result)
            except Exception as exc:  # noqa: BLE001
                self._error(f"Fehler bei der Anzeige: {exc}")

        def _err(tb: str):
            _finish_common()
            self.statusBar().showMessage("Fehler.", 6000)
            self._error(tb)

        def _cancelled():
            _finish_common()
            self.statusBar().showMessage("Abgebrochen.", 4000)
            self.log("Berechnung abgebrochen (Teilergebnisse verworfen).")

        on_progress = self._on_progress if with_progress else None
        thread, worker = run_in_thread(
            self, fn, _done, _err, *args, on_progress=on_progress,
            on_cancelled=_cancelled, **kwargs)
        self._active_worker = worker
        # Referenz halten (GC-Schutz) und beim Thread-Ende wieder entfernen.
        # Wichtig: NICHT ueber t.isRunning() filtern - das wuerde auf bereits
        # via deleteLater geloeschte QThread-Objekte zugreifen ("wrapped
        # C/C++ object of type QThread has been deleted").
        holder = (thread, worker)
        self._threads.append(holder)
        thread.finished.connect(
            lambda: self._threads.remove(holder) if holder in self._threads else None
        )

    def _request_cancel(self) -> None:
        """Fordert den Abbruch der laufenden Berechnung an."""
        w = self._active_worker
        if w is not None:
            w.cancel()
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("Abbruch …")
            self.statusBar().showMessage(
                "Abbruch angefordert - das aktuelle Pixel wird noch beendet ...")

    def _hide_cancel(self) -> None:
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("Abbrechen")
        self._active_worker = None

    def _error(self, message: str) -> None:
        self.log("FEHLER:\n" + message)
        QMessageBox.critical(self, "Fehler", message.splitlines()[-1]
                             if message.strip() else "Unbekannter Fehler")

    # ------------------------------------------------------------------
    # Session-Persistenz
    # ------------------------------------------------------------------
    def new_session(self) -> None:
        """Setzt alles zurueck: leere Session, alle Reiter freigemacht."""
        if self.busy:
            QMessageBox.information(self, "Bitte warten",
                                    "Es laeuft eine Berechnung. Bitte abwarten.")
            return
        if QMessageBox.question(
                self, "Neue Session",
                "Neue Session anlegen? Nicht gespeicherte Ergebnisse gehen "
                "verloren.") != QMessageBox.Yes:
            return
        self.session = EELSSession()
        self.session_path = None
        for tab in (self.preprocess_tab, self.quant_tab, self.plasmon_tab,
                    self.inspect_tab, self.reference_tab, self.roi_tab,
                    self.combine_tab):
            tab.session = self.session
            tab.reset()
        if self._notes_dialog is not None:
            self._notes_dialog.load_from_session()
        if self._metadata_dialog is not None:
            self._metadata_dialog.refresh()
        if self._summary_dialog is not None:
            self._summary_dialog.refresh()
        self._sync_name_field()
        self._update_view_menu()
        self.log("Neue Session angelegt.")
        self.statusBar().showMessage("Neue Session.", 4000)

    def save_session(self) -> None:
        """Speichert in den bekannten Ordner (ohne Dialog); sonst wie 'unter'."""
        if self.busy:
            QMessageBox.information(self, "Bitte warten",
                                    "Es laeuft eine Berechnung. Bitte abwarten.")
            return
        if not self.session_path:
            self.save_session_as()
            return
        self._do_save(self.session_path)

    def save_session_as(self) -> None:
        """Fragt einen (neuen) Ordner ab und speichert dorthin."""
        if self.busy:
            QMessageBox.information(self, "Bitte warten",
                                    "Es laeuft eine Berechnung. Bitte abwarten.")
            return
        start = settings.last_dir("session") or "sample_saves"
        path, _ = QFileDialog.getSaveFileName(
            self, "Session speichern unter (Ordnername eingeben)",
            f"{start}/{self.session.name}", "EELS-Session-Ordner")
        if not path:
            return
        base, ext = os.path.splitext(path)
        if ext:
            path = base
        # Ueberschreiben eines vorhandenen, nicht leeren Ordners bestaetigen
        if os.path.isdir(path) and os.listdir(path):
            if QMessageBox.question(
                    self, "Ueberschreiben?",
                    f"Der Ordner existiert bereits:\n{path}\n\nInhalt ueberschreiben?"
            ) != QMessageBox.Yes:
                return
        self._do_save(path)

    def _do_save(self, path: str) -> None:
        try:
            folder = self.session.save(path)
            self.session_path = folder
            # Elternordner merken -> Lade-/Speichern-Dialog landet naechstes Mal
            # NEBEN den Session-Ordnern (bei den Daten), nicht IM Ordner selbst.
            # Hier zentral, damit JEDES Speichern (auch normales "Speichern",
            # nicht nur "Speichern unter ...") den Ort aufzeichnet.
            settings.remember_path(os.path.dirname(folder) or folder, "session")
            self._update_title()
            self.log(f"Session gespeichert: {folder}")
            self.statusBar().showMessage("Session gespeichert.", 4000)
        except Exception as exc:  # noqa: BLE001
            self._error(f"Speichern fehlgeschlagen: {exc}")

    def load_session(self) -> None:
        if self.busy:
            QMessageBox.information(self, "Bitte warten",
                                    "Es laeuft eine Berechnung. Bitte abwarten.")
            return
        start = settings.last_dir("session") or "sample_saves"
        path = QFileDialog.getExistingDirectory(
            self, "Session-Ordner laden", start)
        if not path:
            return
        # Elternordner merken (nicht den geladenen Ordner selbst) -> naechstes
        # Mal oeffnet der Dialog NEBEN den Session-Ordnern, bei den Daten.
        settings.remember_path(os.path.dirname(path) or path, "session")
        try:
            self.session = EELSSession.load(path)
        except Exception as exc:  # noqa: BLE001
            self._error(f"Laden fehlgeschlagen: {exc}")
            return
        # Tabs auf die neue Session umstellen
        self.preprocess_tab.session = self.session
        self.preprocess_tab.refresh_after_load()
        self.quant_tab.session = self.session
        self.quant_tab.refresh_after_load()
        self.inspect_tab.session = self.session
        self.inspect_tab.refresh_after_load()
        self.plasmon_tab.session = self.session
        self.plasmon_tab.refresh_after_load()
        self.reference_tab.session = self.session
        self.reference_tab.refresh_after_load()
        self.roi_tab.session = self.session
        self.roi_tab.refresh_after_load()
        self.combine_tab.session = self.session
        self.combine_tab.refresh_after_load()
        if self._notes_dialog is not None:
            self._notes_dialog.load_from_session()
        if self._metadata_dialog is not None:
            self._metadata_dialog.refresh()
        if self._summary_dialog is not None:
            self._summary_dialog.refresh()
        from ..core.velox import uncalibrated_warning
        warn = uncalibrated_warning(self.session)
        if warn:
            self.log("WARNUNG: " + warn.replace("\n\n", " "))
            QMessageBox.warning(self, "Velox-Daten nicht kalibriert", warn)
        # Pfad merken -> 'Speichern' ueberschreibt kuenftig genau diesen Ordner
        self.session_path = path
        self._sync_name_field()
        self._update_view_menu()
        self.log(f"Session geladen: {path}")
        self.statusBar().showMessage("Session geladen.", 4000)
