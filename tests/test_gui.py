"""GUI-Aufbau, Anzeige-Optionen und Save/Save-As (offscreen, ohne Fitten)."""

import os
import shutil
import tempfile
import unittest

import numpy as np

from . import _base
from ._base import qapp

import hyperspy.api as hs
from PyQt5.QtWidgets import QFileDialog


class _Sig:
    def __init__(self, data, title):
        self.data = np.asarray(data)

        class _M:
            class General:
                pass
        self.metadata = _M()
        self.metadata.General.title = title


class TestGuiBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()
        from eels_app.ui.main_window import MainWindow
        cls.win = MainWindow()

    def test_all_tabs_present(self):
        titles = [self.win.tabs.tabText(i) for i in range(self.win.tabs.count())]
        self.assertEqual(
            titles, ["Vorverarbeitung", "Quantifizierung", "Plasmon",
                     "Pixel-Inspektor", "ROI", "Uebersichtsbilder",
                     "Kombinieren"])

    def test_busy_flag_default(self):
        self.assertFalse(self.win.busy)

    def test_mlls_scan_dialog_and_fixed_shift(self):
        """δ-Scan-Dialog baut sich auf, plottet ein Ergebnis und 'δ fixieren'
        hinterlegt den Versatz in der Referenz (Kopie)."""
        import exspy.signals as es
        from eels_app.core import mlls
        from eels_app.ui.mlls_scan_dialog import MllsShiftScanDialog
        qtab = self.win.quant_tab
        self.assertFalse(qtab.btn_mlls_scan.isEnabled())
        ref = es.EELSSpectrum(np.ones(50))
        ref.metadata.set_item("MLLS", {"source": "N0", "region": "alle",
                                       "elements": ["Mo"], "intensities": {"Mo": 1.0},
                                       "first_onset_eV": 227.0, "mode": "crossconv"})
        qtab._set_mlls_ref(ref, checked=True)
        self.assertTrue(qtab.btn_mlls_scan.isEnabled())
        qtab.elements_edit.setText("Mo, S, N")
        dlg = MllsShiftScanDialog(qtab)
        self.assertEqual(dlg.cb_num.currentText(), "N")
        rows = [{"shift": d, "chisq": 1 + d * d, "at": {"Mo": 30, "S": 50 - 5 * d,
                                                        "N": 20 + 5 * d},
                 "at_std": {}} for d in (-0.4, -0.2, 0.0, 0.2, 0.4)]
        dlg._result = {"rows": rows, "best_shift": 0.0,
                       "anchors": [{"window": [389, 396], "shift": 0.3, "r": 0.99}]}
        dlg._plot()
        self.assertIsNotNone(dlg.canvas_at.current_spec())
        self.assertIn("N/S", dlg.lbl_res.text())
        qtab._apply_fixed_shift(0.3)
        self.assertAlmostEqual(mlls.fixed_shift(qtab._mlls_ref), 0.3)
        self.assertIsNone(mlls.fixed_shift(ref))      # Original unveraendert
        qtab._apply_fixed_shift(None)
        self.assertIsNone(mlls.fixed_shift(qtab._mlls_ref))
        dlg.close()
        qtab._set_mlls_ref(None)

    def test_mlls_make_dialog_collects_settings(self):
        """'Aus Session erzeugen …' bis zum Worker-Start (exec_ gepatcht):
        MoS2-Vorgaben (Mo, Nur-Fit S+C, Kreuzfaltung, Kalibrierbereich)."""
        from unittest import mock
        from PyQt5.QtWidgets import QDialog, QMessageBox
        qtab = self.win.quant_tab
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, "session.json"), "w") as f:
                f.write("{}")
            qtab.elements_edit.setText("Mo, S, N")
            qtab.fit_ranges.setText("360-525")
            captured = {}
            sess = self.win.session
            with mock.patch.object(QDialog, "exec_", return_value=QDialog.Accepted), \
                    mock.patch.object(QMessageBox, "question",
                                      return_value=QMessageBox.Yes), \
                    mock.patch.object(type(sess), "has_hl", new=True, create=True), \
                    mock.patch.object(type(sess), "has_ll", new=True, create=True), \
                    mock.patch.object(qtab, "run_async",
                                      side_effect=lambda fn, done, msg, **k:
                                      captured.update(fn=fn, msg=msg)):
                qtab._mlls_make(tmp)
            self.assertIn("MLLS-Referenz", captured.get("msg", ""))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_combine_k_factor_choice(self):
        ctab = self.win.combine_tab
        self.assertTrue(hasattr(ctab, "chk_k"))
        self.assertIsNone(ctab._selected_k())   # aus -> keine k

    def test_control_panels_resizable(self):
        # Steuerspalten sitzen in einem ziehbaren Splitter (Breite anpassbar,
        # scrollbar) - verhindert gestauchte Buttons/abgeschnittene Labels.
        from PyQt5.QtWidgets import QScrollArea, QSplitter
        for tab in (self.win.preprocess_tab, self.win.quant_tab,
                    self.win.plasmon_tab):
            self.assertIsNotNone(tab.findChild(QSplitter))
            self.assertIsNotNone(tab.findChild(QScrollArea))

    def test_session_name_in_title(self):
        self.win.name_edit.setText("Probe X")
        self.win._rename_from_field()
        self.assertEqual(self.win.session.name, "Probe X")
        self.assertIn("Probe X", self.win.windowTitle())

    def test_metadata_dialog(self):
        x = np.arange(-20.0, 80.0, 0.2)
        ll = hs.signals.Signal1D(np.tile(1e4 * np.exp(-0.5 * (x / 0.4) ** 2) + 20,
                                         (2, 3, 1)))
        ax = ll.axes_manager.signal_axes[0]
        ax.offset, ax.scale, ax.units = float(x[0]), 0.2, "eV"
        ll.metadata.set_item("Acquisition_instrument.TEM.beam_energy", 300.0)
        old = (self.win.session.signal_ll, self.win.session.signal_hl)
        self.win.session.signal_ll = ll
        try:
            self.win.open_metadata()
            dlg = self.win._metadata_dialog
            self.assertTrue(dlg._rows)
            texts = []
            root = dlg.tree_over.invisibleRootItem()
            for i in range(root.childCount()):
                sec = root.child(i)
                texts += [(sec.child(j).text(0), sec.child(j).text(1))
                          for j in range(sec.childCount())]
            values = dict(texts)
            self.assertEqual(values["Beschleunigungsspannung"], "300 kV")
            self.assertTrue(values["Energieauflösung (ZLP-FWHM)"].endswith("eV"))
            self.assertEqual(dlg.combo_sig.currentText(), "Low-Loss")
            # Manuelle Spalte -> session.manual_metadata, Pflicht-Luecke weg
            self.assertIn("Mikroskop", dlg.lbl_status.text())
            mic = next(sec.child(j) for i in range(root.childCount())
                       for sec in [root.child(i)]
                       for j in range(sec.childCount())
                       if sec.child(j).text(0) == "Mikroskop")
            mic.setText(3, "Themis Z")
            self.assertEqual(self.win.session.manual_metadata["microscope"],
                             "Themis Z")
            dlg._refresh_overview()
            self.assertNotIn("Mikroskop", dlg.lbl_status.text())
            # Zusammenfassung zeigt den manuellen Wert + Methods-Text
            self.win.open_summary()
            sdlg = self.win._summary_dialog
            self.assertIn("Themis Z", sdlg.raw.toPlainText())
            self.assertIn("300 kV", sdlg.methods.toPlainText())
            sdlg.close()
            # Suche blendet Nicht-Treffer aus, Treffer bleibt sichtbar
            dlg.edit_filter.setText("beam_energy")
            md_root = dlg.tree_full.topLevelItem(0)
            self.assertFalse(md_root.isHidden())
            self.assertTrue(dlg.tree_full.topLevelItem(1).isHidden())
            # Waehrend einer Berechnung werden keine Signale gelesen
            self.win.busy = True
            dlg.refresh()
            self.assertIn("Berechnung", dlg.lbl_status.text())
        finally:
            self.win.busy = False
            self.win.session.signal_ll, self.win.session.signal_hl = old
            self.win.session.manual_metadata = {}
            if self.win._metadata_dialog is not None:
                self.win._metadata_dialog.close()

    def test_notes_dialog_writes_to_session(self):
        # Kopfzeilen-Button oeffnet den Notiz-Dialog; Text landet in session.notes.
        self.win.open_notes()
        dlg = self.win._notes_dialog
        self.assertIsNotNone(dlg)
        dlg.editor.setPlainText("# Probe\n\n| A | B |\n|---|---|\n| 1 | 2 |")
        self.assertIn("| A | B |", self.win.session.notes)
        dlg.close()

    def test_notes_subscript_wrap(self):
        from PyQt5.QtGui import QTextCursor
        self.win.open_notes()
        dlg = self.win._notes_dialog
        dlg.editor.setPlainText("MoS2")
        c = dlg.editor.textCursor()
        c.setPosition(3)
        c.setPosition(4, QTextCursor.KeepAnchor)  # "2" markieren
        dlg.editor.setTextCursor(c)
        dlg._wrap("sub")
        self.assertEqual(dlg.editor.toPlainText(), "MoS<sub>2</sub>")
        self.assertIn("<sub>2</sub>", self.win.session.notes)
        # Vorschau rendert es als Tiefstellung
        self.assertIn("vertical-align:sub", dlg.preview.toHtml())
        dlg.close()

    def test_notes_survive_new_session_switch(self):
        self.win.open_notes()
        self.win._notes_dialog.editor.setPlainText("Merker")
        # Neue Session: Dialog wird auf die leere Session umgestellt.
        self.win.session = type(self.win.session)()
        self.win._notes_dialog.load_from_session()
        self.assertEqual(self.win._notes_dialog.editor.toPlainText(), "")

    def test_manual_doc_path_exists(self):
        from eels_app.ui.markdown_view import project_doc_path
        self.assertTrue(os.path.exists(project_doc_path("Manual.md")))
        self.assertTrue(os.path.exists(project_doc_path("README.md")))

    def test_reference_tab_shows_loaded_image(self):
        img = hs.signals.Signal2D(np.random.rand(16, 20))
        self.win.reference_tab.session.reference_images = {"survey": img}
        self.win.reference_tab.refresh_after_load()
        self.assertEqual(self.win.reference_tab.combo.currentText(), "survey")
        self.assertGreaterEqual(
            len(self.win.reference_tab.canvas.figure.axes), 1)
        self.win.reference_tab.reset()
        self.assertEqual(self.win.reference_tab.combo.count(), 0)

    def test_reference_image_load_and_persist(self):
        from eels_app.core import preprocessing as pp
        from eels_app.core.session import EELSSession
        img_path = "example_data/N0_MoS2_pristine ADF Image (SI Survey).dm4"
        if not os.path.exists(img_path):
            self.skipTest("Beispielbild fehlt")
        sig = pp.load_image(img_path)
        self.assertEqual(sig.data.ndim, 2)
        s = EELSSession()
        s.reference_images["survey"] = sig
        tmp = tempfile.mkdtemp()
        try:
            folder = s.save(os.path.join(tmp, "sess"))
            s2 = EELSSession.load(folder)
            self.assertIn("survey", s2.reference_images)
            self.assertEqual(s2.reference_images["survey"].data.shape,
                             sig.data.shape)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_exclusion_persisted_and_wired(self):
        from eels_app.core import exclusion as exc
        from eels_app.core.session import EELSSession
        s = EELSSession()
        s.excluded_regions = [exc.make_rect(0, 4, 0, 2),
                              exc.make_polygon([[5, 5], [9, 5], [9, 9]])]
        s.exclusion_enabled = False
        tmp = tempfile.mkdtemp()
        try:
            s2 = EELSSession.load(s.save(os.path.join(tmp, "sess")))
            self.assertEqual(s2.excluded_regions, s.excluded_regions)
            self.assertFalse(s2.exclusion_enabled)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # Ein Editor fuer alle Reiter
        w = self.win
        for opener in (w.quant_tab.open_exclusion,
                       w.combine_tab.panel.open_exclusion,
                       w.roi_tab.panel.open_exclusion):
            self.assertEqual(opener, w.open_exclusion_dialog)

    def test_all_subshell_edge_markers(self):
        tab = self.win.quant_tab
        tab.elements_edit.setText("Mo")
        tab.fit_only_edit.setText("")
        tab.chk_edges.setChecked(True)
        tab.chk_all_sub.setChecked(False)
        tab._apply_edges()
        majors = {lbl for _, lbl in tab.canvas_ranges._edges}
        if not majors:
            self.skipTest("exspy-Kanten-DB nicht verfuegbar")
        tab.chk_all_sub.setChecked(True)
        tab._apply_edges()
        alls = {lbl for _, lbl in tab.canvas_ranges._edges}
        self.assertGreater(len(alls), len(majors))
        self.assertTrue(any("M3" in l or "M2" in l for l in alls))

    def test_candidate_markers_draw_and_clear(self):
        from eels_app.ui.mpl_canvas import SpectrumCanvas
        c = SpectrumCanvas()
        c.plot_xy_multi([(np.arange(300, 500), np.ones(200), "x")], "eV", "I")
        c.set_candidate_markers([(395.0, "Mo-M3"), (401.0, "N-K")], True)
        self.assertEqual(len(c._cand_artists), 4)  # 2 Linien + 2 Labels
        c.set_candidate_markers([], False)
        self.assertEqual(len(c._cand_artists), 0)

    def test_inspector_edge_markers_and_span_toggle(self):
        tab = self.win.inspect_tab
        # Marker-Quelle ist das Quant-Elementfeld (auch ohne erstelltes Modell).
        tab.session.elements = []
        self.win.quant_tab.elements_edit.setText("Mo, S")
        self.win.quant_tab.fit_only_edit.setText("")
        tab.chk_edges.setChecked(True)
        tab.chk_all_sub.setChecked(False)
        tab._apply_edges()
        labels = {lbl for _, lbl in tab.canvas_curves._edges}
        self.win.quant_tab.elements_edit.setText("N, Mo, S")  # zuruecksetzen
        if not labels:
            self.skipTest("exspy-Kanten-DB nicht verfuegbar")
        self.assertTrue(any(l.startswith("Mo") for l in labels))
        # Inspektor-Checkbox schaltet den Span aktiv/inaktiv
        tab.chk_inspector.setChecked(True)
        self.assertTrue(tab.canvas_curves._span.active)
        tab.chk_inspector.setChecked(False)
        self.assertFalse(tab.canvas_curves._span.active)
        # Callback zur Element-Uebernahme ist vom Hauptfenster verdrahtet
        self.assertEqual(tab.add_element_cb, self.win.quant_tab._add_element)

    def test_roi_tab_elnes_elements_from_model(self):
        # ELNES lebt im ROI-Reiter: Elementliste = Elemente des gewaehlten Modells.
        tab = self.win.roi_tab
        orig = tab.get_quant_config
        tab.cfg_model_combo.blockSignals(True)
        tab.cfg_model_combo.addItem("Mo+N")
        tab.cfg_model_combo.setCurrentText("Mo+N")
        tab.cfg_model_combo.blockSignals(False)
        tab.get_quant_config = lambda name: {"elements": ["Mo", "N"]}
        try:
            tab._sync_elnes_elements()
            items = [tab.elnes_el.itemText(i) for i in range(tab.elnes_el.count())]
            self.assertEqual(items, ["Mo", "N"])
        finally:
            tab.get_quant_config = orig
            tab.cfg_model_combo.clear()
            tab.elnes_el.clear()

    def test_roi_tab_rect_enables_fit(self):
        tab = self.win.roi_tab
        self.assertIsNotNone(tab.canvas_nav._rect_selector)
        self.assertFalse(tab.btn_fit.isEnabled())
        tab._on_rect(1, 0, 4, 1)
        self.assertTrue(tab.btn_fit.isEnabled())
        self.assertEqual(tab.get_quant_config, self.win.quant_tab.quant_config)

    def test_roi_tab_has_full_display_panel(self):
        # ROI-Karten teilen sich das Anzeige-Panel (Farbskala/Maske/RGB/Export/
        # Figuren-Editor) mit den Vollkarten; Navigator und Panel im Splitter.
        from PyQt5.QtWidgets import QSplitter
        from eels_app.ui.map_display import MapDisplayPanel
        tab = self.win.roi_tab
        self.assertIsInstance(tab.panel, MapDisplayPanel)
        self.assertIsNotNone(tab.findChild(QSplitter))
        for attr in ("cmap_combo", "chk_shared", "spin_cols", "chk_percentile",
                     "chk_mask", "chk_scalebar", "chk_zero", "rgb_r"):
            self.assertTrue(hasattr(tab.panel, attr))
        maps = {"Mo": hs.signals.Signal2D(np.full((3, 4), 30.0)),
                "S":  hs.signals.Signal2D(np.full((3, 4), 60.0))}
        tab.panel.set_maps(maps, "at%")
        self.assertEqual(set(tab.panel.elem_checks.keys()), {"Mo", "S"})
        self.assertGreaterEqual(len(tab.panel.canvas.figure.axes), 1)
        tab.panel.clear()
        self.assertEqual(tab.panel.elem_checks, {})

    def test_reference_overlay_source_selector(self):
        # „Auf Uebersicht" ist in die Uebersichtsbilder integriert: Overlay-Quelle
        # Quant-Karte ODER ROI-Karte. Ohne ROI-Fit bietet die ROI-Quelle nur die
        # ausdrueckliche „kein Overlay"-Option.
        from eels_app.ui.reference_tab import _NO_OVERLAY
        tab = self.win.reference_tab
        self.assertEqual(
            [tab.ov_source.itemText(i) for i in range(tab.ov_source.count())],
            ["Quant-Karte", "ROI-Karte"])
        tab.session.roi_session = None
        tab.ov_source.setCurrentText("ROI-Karte")   # loest _on_source_changed aus
        names = [tab.map_combo.itemText(i) for i in range(tab.map_combo.count())]
        self.assertEqual(names, [_NO_OVERLAY])
        tab.ov_source.setCurrentText("Quant-Karte")

    def test_background_curve_linestyle_and_csv(self):
        # Untergrund als eigene (gestrichelte) Kurve -> eigene CSV-Spalte und
        # Startwert „gestrichelt“ im Figuren-Editor.
        import csv
        from eels_app.core.export import write_spec_csv
        from eels_app.ui.figure_editor import FigureEditorDialog
        from eels_app.ui.mpl_canvas import SpectrumCanvas
        x = np.linspace(300.0, 500.0, 50)
        hl = hs.signals.Signal1D(1000.0 * (x / 300.0) ** -3 + 5.0)
        bg = hs.signals.Signal1D(1000.0 * (x / 300.0) ** -3)
        for s in (hl, bg):
            ax = s.axes_manager.signal_axes[0]
            ax.offset, ax.scale = 300.0, float(x[1] - x[0])
        c = SpectrumCanvas()
        c.plot_compare([(hl, "HL"), (bg, "Untergrund [0,0]")],
                       linestyles=["-", "--"])
        spec = c.current_spec()
        self.assertEqual(spec["linestyles"], ["-", "--"])
        self.assertEqual(c.ax.get_lines()[1].get_linestyle(), "--")
        path = os.path.join(tempfile.mkdtemp(), "bg.csv")
        write_spec_csv(spec, path)
        with open(path, encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0][1:], ["HL", "Untergrund [0,0]"])
        self.assertAlmostEqual(float(rows[1][2]), 1000.0, places=3)
        dlg = FigureEditorDialog(spec)
        self.assertEqual([cb.currentData() for cb in dlg._ls_combos], ["-", "--"])
        dlg.close()
        self.assertFalse(self.win.inspect_tab.chk_bg.isChecked())  # Standard aus

    def test_pre_edges_setting_roundtrip(self):
        qt_ = self.win.quant_tab
        qt_.chk_pre_bg.setChecked(False)
        self.assertFalse(qt_.quant_config()["pre_edges_bg"])
        qt_.chk_pre_bg.setChecked(True)
        self.assertTrue(qt_.quant_config()["pre_edges_bg"])
        self.assertTrue(qt_._ui_settings()["pre_edges_bg"])
        qt_._save_ui_to_model()
        mi = qt_.session.get_model_instance()
        self.assertTrue(mi.quant_params["pre_edges_bg"])
        # Modell ohne den Schluessel (aeltere Version) -> aus
        mi.quant_params.pop("pre_edges_bg")
        qt_._load_ui_from_model()
        self.assertFalse(qt_.chk_pre_bg.isChecked())
        qt_.chk_pre_bg.setChecked(True)

    def test_roi_tab_lists_models_created_after_load(self):
        # Modelle, die NACH dem Laden entstehen (Vorlage / 'Modell erstellen'),
        # muessen beim Wechsel in den ROI-Reiter in der Auswahl stehen - auch
        # ohne Karten-Fit.
        win = self.win
        sess = win.roi_tab.session   # andere Tests tauschen win.session
        before = list(sess.model_names())
        for name in ("MoS", "MoS-PCA"):
            if name not in sess.model_names():
                sess.add_model(name)
        try:
            win.tabs.setCurrentWidget(win.quant_tab)
            win.tabs.setCurrentWidget(win.roi_tab)
            items = [win.roi_tab.cfg_model_combo.itemText(i)
                     for i in range(win.roi_tab.cfg_model_combo.count())]
            self.assertIn("MoS", items)
            self.assertIn("MoS-PCA", items)
        finally:
            for name in list(sess.model_names()):
                if name not in before:
                    sess._models.pop(name, None)
            win.tabs.setCurrentWidget(win.quant_tab)

    def test_inspector_roi_view_is_display_only(self):
        # Inspektor: kein eigenes ROI-Rechteck, kein ROI-Fit, kein ELNES mehr;
        # benannte ROIs nur als Kaesten + Ansicht „ROI: <name>“ (Mittel).
        tab = self.win.inspect_tab
        self.assertIsNone(tab.canvas_nav._rect_selector)
        for gone in ("chk_roi", "btn_roi_fit", "elnes_combo", "btn_elnes",
                     "chk_elnes_cmp", "get_quant_config"):
            self.assertFalse(hasattr(tab, gone), gone)
        sess = tab.session
        saved = list(sess.rois)
        sess.rois = [
            {"name": "Korn", "x0": 1, "y0": 1, "x1": 3, "y1": 2,
             "color": "#1f77b4", "results": {}},
            {"name": "Gesamte Karte", "x0": 0, "y0": 0, "x1": 5, "y1": 4,
             "color": "#888888", "whole": True, "results": {}},
        ]
        calls = []
        orig_pix, orig_roi = tab._update_curves, tab._show_roi_mean_preview
        tab._update_curves = lambda: calls.append("pixel")
        tab._show_roi_mean_preview = lambda: calls.append("roi")
        try:
            tab._sync_view_combo()
            items = [tab.view_combo.itemText(i)
                     for i in range(tab.view_combo.count())]
            self.assertEqual(items, ["Einzelpixel", "ROI: Korn",
                                     "ROI: Gesamte Karte"])
            # Kaesten: nur echte Rechtecke (nicht „Gesamte Karte“)
            self.assertEqual([b["label"] for b in tab.canvas_nav._boxes],
                             ["Korn"])
            tab.view_combo.setCurrentIndex(1)
            self.assertEqual(calls[-1], "roi")
            self.assertTrue(tab.canvas_nav._boxes[0]["selected"])
            self.assertIn("6 px", tab.lbl_roi.text())
            # Pixel-Klick -> zurueck auf Einzelpixel
            tab._on_pixel(2, 2)
            self.assertEqual(tab.view_combo.currentIndex(), 0)
            self.assertEqual(calls[-1], "pixel")
            # geloeschte ROI faellt beim Abgleich auf Einzelpixel zurueck
            tab.view_combo.setCurrentIndex(1)
            sess.rois = sess.rois[1:]
            tab._sync_view_combo()
            self.assertEqual(tab.view_combo.currentIndex(), 0)
        finally:
            tab._update_curves, tab._show_roi_mean_preview = orig_pix, orig_roi
            sess.rois = saved
            tab._sync_view_combo()

    def test_element_selection_renormalizes(self):
        tab = self.win.quant_tab
        tab.session.maps = {
            "Mo": hs.signals.Signal2D(np.full((4, 5), 30.0)),
            "S":  hs.signals.Signal2D(np.full((4, 5), 50.0)),
            "N":  hs.signals.Signal2D(np.full((4, 5), 20.0)),
        }
        tab._last_map_kind = "at%"
        tab._refresh_elem_checks()
        maps, _ = tab._display_maps()
        self.assertEqual(set(maps), {"Mo", "S", "N"})  # alle an -> unveraendert
        # N abwaehlen -> Mo,S pixelweise auf 100 renormiert (30/80, 50/80)
        tab.elem_checks["N"].setChecked(False)
        maps, label = tab._display_maps()
        self.assertEqual(set(maps), {"Mo", "S"})
        self.assertAlmostEqual(float(np.nanmean(maps["Mo"].data)), 37.5, places=3)
        self.assertAlmostEqual(float(np.nanmean(maps["S"].data)), 62.5, places=3)
        self.assertIn("norm", label)
        # Renormierung aus -> reines Ausblenden, Werte unveraendert
        tab.chk_renorm.setChecked(False)
        maps, _ = tab._display_maps()
        self.assertAlmostEqual(float(np.nanmean(maps["Mo"].data)), 30.0, places=3)
        tab.session.maps = {}
        tab._refresh_elem_checks()

    def test_si_region_extracted_from_survey(self):
        from eels_app.core import preprocessing as pp
        from eels_app.core import annotations as ann
        img_path = "example_data/N0_MoS2_pristine ADF Image (SI Survey).dm4"
        if not os.path.exists(img_path):
            self.skipTest("Beispielbild fehlt")
        sig = pp.load_image(img_path)
        boxes = ann.overlay_boxes_for(sig)
        self.assertIn("Spectrum Image", [b["label"] for b in boxes])
        b = next(b for b in boxes if b["label"] == "Spectrum Image")
        for key, val in (("x", 137), ("y", 130), ("w", 611), ("h", 73)):
            self.assertAlmostEqual(b[key], val, delta=1)

    def test_plot_maps_overlay_in_spec(self):
        from eels_app.ui.mpl_canvas import MultiMapCanvas
        c = MultiMapCanvas()
        boxes = [{"x": 10, "y": 5, "w": 20, "h": 8, "color": (0, 1, 0),
                  "label": "SI"}]
        c.plot_maps({"A": np.random.rand(30, 40)}, origin="upper",
                    overlay_boxes=boxes)
        spec = c.current_spec()
        self.assertEqual(spec["origin"], "upper")
        self.assertEqual(spec["overlay_boxes"], boxes)

    def test_reference_map_overlay_into_si_box(self):
        from eels_app.core import preprocessing as pp
        tab = self.win.reference_tab
        img_path = "example_data/N0_MoS2_pristine ADF Image (SI Survey).dm4"
        if not os.path.exists(img_path):
            self.skipTest("Beispielbild fehlt")
        tab.session.reference_images = {"survey": pp.load_image(img_path)}
        tab.session.maps = {"Mo": hs.signals.Signal2D(np.random.rand(15, 40))}
        tab.refresh_after_load()
        tab.map_combo.setCurrentText("Mo")   # loest _show aus
        spec = tab.canvas.current_spec()
        self.assertIsNotNone(spec["overlay_image"])
        ext = spec["overlay_image"]["extent"]   # (left,right,bottom,top)=SI-Box
        for got, exp in zip(ext, (137, 748, 203, 130)):
            self.assertAlmostEqual(got, exp, delta=1)
        tab.session.reference_images = {}
        tab.session.maps = {}
        tab.reset()

    def test_notes_persist_through_save_load(self):
        from eels_app.core.session import EELSSession
        s = EELSSession()
        s.notes = "# Probe\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        tmp = tempfile.mkdtemp()
        try:
            folder = s.save(os.path.join(tmp, "sess"))
            s2 = EELSSession.load(folder)
            self.assertEqual(s2.notes, s.notes)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMapDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()
        from eels_app.ui.mpl_canvas import MultiMapCanvas
        cls.MultiMapCanvas = MultiMapCanvas

    def test_shared_scale_single_colorbar(self):
        maps = {f"E{i}": _Sig(np.random.rand(9, 20) * (i + 1), f"E{i}")
                for i in range(4)}
        c = self.MultiMapCanvas()
        c.plot_maps(maps, shared_scale=True, ncols=2)
        # 4 Karten + 1 gemeinsame Colorbar = 5 Achsen
        self.assertEqual(len(c.figure.axes), 5)

    def test_zero_floor_clamps_display_only(self):
        data = np.random.rand(9, 20) * 20 - 5  # teils negativ
        maps = {"N": _Sig(data.copy(), "N")}
        c = self.MultiMapCanvas()
        c.plot_maps(maps, zero_floor=True)
        vmin = c.figure.axes[0].images[0].get_clim()[0]
        self.assertEqual(vmin, 0.0)
        # Daten unverändert
        self.assertLess(maps["N"].data.min(), 0)

    def test_panel_thickness_norm(self):
        from eels_app.ui.map_display import MapDisplayPanel
        t = np.linspace(10.0, 50.0, 20)[None, :].repeat(9, axis=0)
        maps = {"Mo": _Sig(3.0 * t, "Mo"), "S": _Sig(6.0 * t, "S")}
        p = MapDisplayPanel(lambda *_: None,
                            thickness_provider=lambda: (t, "t [nm]"),
                            model_provider=lambda: "M1")
        p.set_maps(maps, "Intensitaet")
        self.assertNotIn("thickness_norm", p.canvas.current_spec())
        p.thick_combo.setCurrentIndex(p.thick_combo.findData("ratio"))
        spec = p.canvas.current_spec()
        self.assertEqual(spec["thickness_norm"]["mode"], "ratio")
        self.assertEqual(spec["thickness_norm"]["model"], "M1")
        np.testing.assert_allclose(spec["maps"]["S"], 6.0)
        self.assertIn("/ t [nm]", spec["colorbar_label"])
        # at%-Karten: keine Normierung, nur Hinweis
        p.set_maps(maps, "at%")
        self.assertNotIn("thickness_norm", p.canvas.current_spec())
        self.assertIn("nur fuer Intensitaets", p.lbl.text())

    def test_panel_exclusion_and_smoothing(self):
        from eels_app.ui.map_display import MapDisplayPanel
        data = np.ones((9, 20))
        data[0:3, 0:5] = 100.0                       # „Pt-Ecke"
        keep = np.ones((9, 20), bool)
        keep[0:3, 0:5] = False
        p = MapDisplayPanel(lambda *_: None,
                            exclusion_provider=lambda shape: keep)
        p.set_maps({"Mo": _Sig(data, "Mo")}, "Intensitaet")
        spec = p.canvas.current_spec()
        self.assertIs(spec["mask"].dtype, np.dtype(bool))
        self.assertEqual(int((~spec["mask"]).sum()), 15)
        self.assertIn("Mo: 1.00", p.lbl.text())          # Ecke nicht im Mittel
        self.assertIn("15 Pixel ausgeschlossen", p.lbl.text())
        p.chk_smooth.setChecked(True)
        spec = p.canvas.current_spec()
        self.assertIn("geglättet 3×3", spec["colorbar_label"])
        self.assertIn("Mo: 1.00", p.lbl.text())          # Mittel aus Rohdaten

    def test_exclusion_dialog_roundtrip(self):
        from eels_app.ui.exclusion_dialog import ExclusionDialog
        from eels_app.core import exclusion as exc
        regs = [exc.make_rect(0, 1, 0, 1)]
        dlg = ExclusionDialog(regs, True, {"Navigator": np.random.rand(6, 8)})
        dlg.add_region(exc.make_polygon([[2, 2], [6, 2], [6, 5]]))
        self.app.processEvents()
        self.assertEqual(len(dlg.result_regions()), 2)
        self.assertEqual(len(regs), 1)               # Original unveraendert
        self.assertIn("Pixeln ausgeschlossen", dlg.lbl_count.text())
        dlg.rb_poly.setChecked(True)                 # Werkzeugwechsel zeichnet neu
        dlg.list.setCurrentRow(0)
        dlg._remove_selected()
        self.assertEqual(dlg.result_regions()[0]["type"], "polygon")
        dlg.chk_enabled.setChecked(False)
        self.assertFalse(dlg.result_enabled())

    def test_columns_scroll_min_size(self):
        maps = {f"E{i}": _Sig(np.random.rand(9, 20), f"E{i}") for i in range(6)}
        c = self.MultiMapCanvas()
        c.plot_maps(maps, ncols=1)
        self.assertGreaterEqual(c.canvas.minimumHeight(), 6 * c._MIN_H)


class TestFigureEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qapp()

    def test_maps_spec_and_render(self):
        from eels_app.ui.mpl_canvas import MultiMapCanvas
        from eels_app.ui import figure_render as fr
        from matplotlib.figure import Figure

        c = MultiMapCanvas()
        maps = {"N": _Sig(np.random.rand(9, 20) - 0.3, "N"),
                "Mo": _Sig(np.random.rand(9, 20), "Mo")}
        c.plot_maps(maps, cmap="plasma", shared_scale=True, zero_floor=True)
        spec = c.current_spec()
        self.assertEqual(spec["kind"], "maps")
        self.assertTrue(spec["shared_scale"])
        fig = Figure()
        fr.render_figure(fig, spec, fr.default_style())
        # 2 Karten + 1 gemeinsame Colorbar
        self.assertEqual(len(fig.axes), 3)

    def test_page_titles_cbar(self):
        from eels_app.ui import figure_render as fr
        from matplotlib.figure import Figure

        spec = {"kind": "maps",
                "maps": {"N": np.random.rand(9, 20), "Mo": np.random.rand(9, 20)},
                "colorbar_label": "at%", "shared_scale": True,
                "clip_percentile": (2, 98), "mask": None, "scalebar": None,
                "zero_floor": True, "cmap": "viridis", "ncols": 2}
        style = fr.default_style()
        style["page"] = (29.7, 21.0)  # A4 quer
        style["titles"] = {"N": "Nitrogen", "Mo": "Molybdenum"}
        style["colorbar_label"] = "Composition (at%)"
        style["cbar_width"] = 0.12
        style["width_cm"], style["height_cm"] = 8.0, 5.0
        fig = Figure()
        fr.render_figure(fig, spec, style)
        # Vorschau: Figur auf Seitengröße (A4 quer in Zoll)
        self.assertAlmostEqual(fig.get_size_inches()[0], 29.7 / 2.54, places=2)
        # Seitenrahmen-Rechtecke vorhanden
        rects = [a for a in fig.artists if type(a).__name__ == "Rectangle"]
        self.assertGreaterEqual(len(rects), 2)

        # Export ignoriert den Seitenrahmen -> Figur in Bildgröße, keine Rahmen
        fig2 = Figure()
        fr.render_figure(fig2, spec, style, for_export=True)
        self.assertAlmostEqual(fig2.get_size_inches()[0], 8.0 / 2.54, places=2)
        self.assertAlmostEqual(fig2.get_size_inches()[1], 5.0 / 2.54, places=2)
        self.assertEqual(
            [a for a in fig2.artists if type(a).__name__ == "Rectangle"], [])

    def test_spectrum_spec_and_render(self):
        from eels_app.ui.mpl_canvas import SpectrumCanvas
        from eels_app.ui import figure_render as fr
        from matplotlib.figure import Figure

        sc = SpectrumCanvas()
        sc.plot_xy_multi([(np.arange(10), np.arange(10), "A"),
                          (np.arange(10), np.arange(10)[::-1], "B")], "x", "y")
        spec = sc.current_spec()
        self.assertEqual(spec["kind"], "spectrum")
        self.assertEqual(len(spec["series"]), 2)
        style = fr.default_style()
        style["linewidth"] = 2.0
        style["colors"] = ["#ff0000", "#0000ff"]
        style["xlim"] = (0, 5)
        fig = Figure()
        fr.render_figure(fig, spec, style)
        self.assertEqual(len(fig.axes), 1)
        self.assertEqual(fig.axes[0].get_xlim(), (0.0, 5.0))


class TestSaveAs(unittest.TestCase):
    def test_save_then_overwrite_without_dialog(self):
        app = qapp()
        from eels_app.ui.main_window import MainWindow
        win = MainWindow()
        win.session.name = "s1"
        win.session.maps = {"N": hs.signals.Signal2D(np.random.rand(2, 6))}

        tmp = tempfile.mkdtemp()
        try:
            target = os.path.join(tmp, "sess")
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
            self.assertIsNone(win.session_path)
            win.save_session()  # -> Save-As
            self.assertEqual(win.session_path, target)

            # Zweites Speichern darf KEINEN Dialog öffnen
            def _boom(*a, **k):
                raise AssertionError("Dialog sollte nicht erscheinen")
            QFileDialog.getSaveFileName = staticmethod(_boom)
            win.save_session()  # überschreibt still
            self.assertTrue(os.path.exists(os.path.join(target, "session.json")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
