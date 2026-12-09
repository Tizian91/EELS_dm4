"""Reiter „ROI".

Arbeitsablauf: **ROI anlegen/auswaehlen → Modell waehlen → Analyse.**

- ROIs sind benannte Rechtecke (``session.rois``, s. :mod:`..core.rois`), die
  dauerhaft im Navigator eingeblendet und mit der Session gespeichert werden.
- **Mittelspektrum fitten**: mittelt die ROI zu einem Spektrum (Rohdaten) und
  fittet es mit den Einstellungen des gewaehlten Modells -> at% ± σ. Das
  Ergebnis gehoert zum Paar ROI × Modell; so laesst sich eine ROI mit mehreren
  Modellen auswerten und mehrere ROIs vergleichen (Ergebnistabelle, CSV).
- **ROI-Karte fitten**: fittet nur den Ausschnitt pixelweise (eigenes Modell,
  z. B. mit Feinstruktur) und zeigt die Karten mit denselben Werkzeugen wie die
  Vollkarten. (Derzeit eine ROI-Karte je Session.)

Das Einblenden der ROI-Karte ins Uebersichtsbild sitzt im Reiter
„Uebersichtsbilder" (Overlay-Quelle „ROI-Karte"). Einstellungen (Elemente,
Bereiche, GOS, Feinstruktur, Kalibrierung) kommen aus dem Quantifizierungs-Reiter.
"""

from __future__ import annotations

import os
from typing import Callable, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import inspect as insp
from ..core import quantification as qmod
from ..core import rois as roimod
from ..core.session import EELSSession
from . import settings
from .layout_helpers import make_split_layout
from .map_display import MapDisplayPanel
from .mpl_canvas import ImageCanvas, SpectrumCanvas


def _swatch(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class RoiTab(QWidget):
    def __init__(self, session: EELSSession, run_async: Callable,
                 log: Callable[[str], None], parent: QWidget = None) -> None:
        super().__init__(parent)
        self.session = session
        self.run_async = run_async
        self.log = log
        self.is_busy = lambda: False
        self.get_quant_config = None   # vom Hauptfenster gesetzt
        self._rect = None              # gezogenes, (noch) nicht gespeichertes Rechteck
        self._current: Optional[str] = None   # Name der ausgewaehlten ROI
        self._filling = False          # verhindert Rueckkopplung Liste/Tabelle

        root = QHBoxLayout(self)
        root.addWidget(make_split_layout(self._build_controls(),
                                         self._build_view(), init_left=310))

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_controls(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)

        # 1. ROI
        g_roi = QGroupBox("1. ROI")
        vr = QVBoxLayout(g_roi)
        hint = QLabel("Rechteck im Navigator ziehen, dann als ROI speichern. "
                      "Gespeicherte ROIs bleiben eingeblendet; Klick in der "
                      "Liste wählt sie aus.")
        hint.setWordWrap(True)
        vr.addWidget(hint)
        self.roi_list = QListWidget()
        self.roi_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.roi_list.currentItemChanged.connect(self._on_roi_selected)
        vr.addWidget(self.roi_list, 1)
        row = QHBoxLayout()
        self.btn_add = QPushButton("+ Auswahl als ROI")
        self.btn_add.setToolTip("Das gerade gezogene Rechteck als benannte ROI "
                                "speichern.")
        self.btn_add.setEnabled(False)
        self.btn_add.clicked.connect(self._add_roi)
        row.addWidget(self.btn_add)
        btn_ren = QPushButton("Umbenennen")
        btn_ren.clicked.connect(self._rename_roi)
        row.addWidget(btn_ren)
        btn_del = QPushButton("Löschen")
        btn_del.clicked.connect(self._delete_roi)
        row.addWidget(btn_del)
        vr.addLayout(row)
        v.addWidget(g_roi, 1)

        # 2. Modell
        g_mod = QGroupBox("2. Modell")
        vm = QVBoxLayout(g_mod)
        self.cfg_model_combo = QComboBox()
        self.cfg_model_combo.setToolTip(
            "Welches Quantifizierungsmodell liefert die Fit-Einstellungen\n"
            "(Elemente, GOS, Bereiche, Feinstruktur, Kalibrierung)?")
        self.cfg_model_combo.currentIndexChanged.connect(
            lambda *_: self._show_mean_preview())
        vm.addWidget(self.cfg_model_combo)
        self.chk_all_models = QCheckBox("Mittelspektrum mit allen Modellen fitten")
        self.chk_all_models.setToolTip(
            "Die ROI nacheinander mit jedem Modell der Session auswerten, das "
            "Elemente hat - Ergebnisse stehen danach nebeneinander in der Tabelle.")
        vm.addWidget(self.chk_all_models)
        v.addWidget(g_mod)

        # 3. Analyse
        g_an = QGroupBox("3. Analyse")
        va = QVBoxLayout(g_an)
        self.btn_fit_spec = QPushButton("Mittelspektrum fitten (at% ± σ)")
        self.btn_fit_spec.setToolTip(
            "Mittelt die ROI zu EINEM Spektrum (Rohdaten, hohes S/N) und fittet "
            "es mit den Einstellungen des Modells. Schnell. Ist das Modell als "
            "Karte gefittet, wird die Karte im selben ROI gegengeprüft.")
        self.btn_fit_spec.setEnabled(False)
        self.btn_fit_spec.clicked.connect(self._fit_spectrum)
        va.addWidget(self.btn_fit_spec)
        self.btn_fit = QPushButton("ROI-Karte fitten (pixelweise)")
        self.btn_fit.setToolTip("Fittet NUR die ROI pixelweise mit den "
                                "Einstellungen des Modells (inkl. Feinstruktur). "
                                "Langsamer; Fortschritt unten. Derzeit eine "
                                "ROI-Karte je Session (neuer Fit ersetzt sie).")
        self.btn_fit.setEnabled(False)
        self.btn_fit.clicked.connect(self._fit)
        va.addWidget(self.btn_fit)
        self.lbl = QLabel("-")
        self.lbl.setWordWrap(True)
        self.lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        va.addWidget(self.lbl)
        v.addWidget(g_an)

        # ROI-Karten-Anzeige
        g_map = QGroupBox("ROI-Karte: Anzeige")
        vk = QVBoxLayout(g_map)
        self.rb_at = QRadioButton("Atomprozent (at%)")
        self.rb_int = QRadioButton("Roh-Intensitaet")
        self.rb_unc = QRadioButton("Unsicherheit σ(at%)")
        self.rb_at.setChecked(True)
        for rb in (self.rb_at, self.rb_int, self.rb_unc):
            rb.toggled.connect(self._replot)
            vk.addWidget(rb)
        tip = QLabel("Einblenden ins Übersichtsbild: Reiter „Übersichtsbilder\" "
                     "(Overlay-Quelle „ROI-Karte\").")
        tip.setWordWrap(True)
        vk.addWidget(tip)
        v.addWidget(g_map)
        return panel

    def _build_view(self) -> QWidget:
        # Links: Navigator (ROIs) oben, Mittel-Spektrum unten. Rechts: Reiter
        # Ergebnistabelle (ROI x Modell) und ROI-Karte.
        split = QSplitter(Qt.Horizontal)
        left = QSplitter(Qt.Vertical)
        self.canvas_nav = ImageCanvas()
        self.canvas_nav.enable_rect_selection(self._on_rect)
        self.canvas_nav.set_rect_active(True)
        self.canvas_mean = SpectrumCanvas()
        left.addWidget(self.canvas_nav)
        left.addWidget(self.canvas_mean)
        left.setChildrenCollapsible(False)
        left.setSizes([420, 320])

        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(self._build_table(), "Ergebnisse (ROI × Modell)")
        self.panel = MapDisplayPanel(
            self.log,
            signal_provider=self._roi_signal,
            export_meta_provider=self._export_meta,
            thickness_provider=self._roi_thickness,
            model_provider=self._roi_model_name,
            exclusion_provider=self._roi_exclusion)
        # Scrollbar: das Panel ist breit; ohne Huelle wuerde seine Mindest-
        # breite (auch unsichtbar) den Navigator zusammendruecken.
        self._panel_scroll = QScrollArea()
        self._panel_scroll.setWidgetResizable(True)
        self._panel_scroll.setWidget(self.panel)
        self.right_tabs.addTab(self._panel_scroll, "ROI-Karte")
        split.addWidget(left)
        split.addWidget(self.right_tabs)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([560, 560])
        return split

    def _build_table(self) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_table_selected)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setMinimumWidth(240)
        v.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.lbl_table = QLabel("Noch keine Ergebnisse. ROI wählen → Modell → "
                                "„Mittelspektrum fitten\".")
        self.lbl_table.setWordWrap(True)
        row.addWidget(self.lbl_table, 1)
        btn_csv = QPushButton("Tabelle als CSV …")
        btn_csv.clicked.connect(self._export_csv)
        row.addWidget(btn_csv)
        v.addLayout(row)
        return wrap

    # ------------------------------------------------------------------
    # Provider fuer das Karten-Panel (ROI-Karte)
    # ------------------------------------------------------------------
    def _roi_signal(self):
        """HL-Signal der ROI-Karte (fuer Maske/Massstab im Anzeige-Panel)."""
        roi = getattr(self.session, "roi_session", None)
        if roi is not None and roi.has_hl:
            return roi.signal_hl
        return None

    def _roi_thickness(self):
        """Dickenkarte der Vollkarte, auf die ROI-Karte zugeschnitten (oder None)."""
        loc = getattr(self.session, "roi_location", None)
        if not loc or len(loc) != 4:
            return None
        return qmod.thickness_reference(self.session, loc=loc)

    def _roi_exclusion(self, shape):
        """Pixel-Ausschluss (volles SI-Gitter) auf die ROI-Karte verschoben."""
        from ..core import exclusion as exc
        loc = getattr(self.session, "roi_location", None)
        if not loc or len(loc) != 4:
            return None
        return exc.keep_mask(self.session, shape, loc=loc)

    def _roi_model_name(self):
        roi = getattr(self.session, "roi_session", None)
        try:
            return roi.active_model_name() if roi is not None else None
        except Exception:  # noqa: BLE001
            return None

    def _export_meta(self) -> dict:
        loc = getattr(self.session, "roi_location", None)
        name = next((r["name"] for r in roimod.rois(self.session)
                     if r.get("map_model") or r.get("legacy_map")), "")
        return {"quelle": "ROI-Karte", "roi_position": str(loc), "roi": name}

    # ------------------------------------------------------------------
    # ROI-Verwaltung
    # ------------------------------------------------------------------
    def refresh_navigator(self) -> None:
        if not self.session.has_hl:
            return
        self.canvas_nav.plot_map(insp.navigator_image(self.session.signal_hl),
                                 cmap="gray", title="Navigator - ROI ziehen")
        self.canvas_nav.set_rect_active(True)
        self._update_boxes()

    def _update_boxes(self) -> None:
        boxes = []
        for r in roimod.rois(self.session):
            x0, y0, x1, y1 = roimod.rect(r)
            boxes.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1,
                          "color": r.get("color"), "label": r["name"],
                          "selected": r["name"] == self._current})
        self.canvas_nav.set_boxes(boxes)

    def _refresh_list(self, select: Optional[str] = None) -> None:
        target = select if select is not None else self._current
        self._filling = True
        try:
            self.roi_list.clear()
            for r in roimod.rois(self.session):
                n_res = len(r.get("results") or {})
                txt = (f"{r['name']}   ({roimod.label(r)}, "
                       f"{roimod.n_pixels(r)} px"
                       + (f", {n_res} Ergebnis{'se' if n_res != 1 else ''}"
                          if n_res else "") + ")")
                it = QListWidgetItem(_swatch(r.get("color") or "#888888"), txt)
                it.setData(Qt.UserRole, r["name"])
                self.roi_list.addItem(it)
                if r["name"] == target:
                    self.roi_list.setCurrentItem(it)
        finally:
            self._filling = False
        if target not in roimod.names(self.session):
            self._current = None
        self._update_buttons()
        self._update_boxes()

    def _update_buttons(self) -> None:
        has_target = self._current is not None or self._rect is not None
        self.btn_fit_spec.setEnabled(has_target)
        self.btn_fit.setEnabled(has_target)
        self.btn_add.setEnabled(self._rect is not None)

    def _on_rect(self, x0, y0, x1, y1) -> None:
        """Neues Rechteck gezogen -> noch unbenannte Auswahl."""
        self._rect = (x0, y0, x1, y1)
        self._current = None
        self._filling = True
        self.roi_list.clearSelection()
        self.roi_list.setCurrentItem(None)
        self._filling = False
        a, c, b, d = roimod.clamp_rect(self.session, x0, y0, x1, y1)
        self.lbl.setText(f"Neue Auswahl: x {a}–{b}, y {c}–{d}. "
                         "→ „+ Auswahl als ROI\" (oder direkt fitten: wird dann "
                         "automatisch als ROI gespeichert).")
        self._update_buttons()
        self._update_boxes()
        self._show_mean_preview()

    def _on_roi_selected(self, cur, _prev=None) -> None:
        if self._filling:
            return
        name = cur.data(Qt.UserRole) if cur is not None else None
        self._current = name
        if name is not None:
            self._rect = None
            r = roimod.get(self.session, name)
            self.lbl.setText(self._roi_summary(r))
        self._update_buttons()
        self._update_boxes()
        self._show_mean_preview()

    def _roi_summary(self, r: dict) -> str:
        res = r.get("results") or {}
        lines = [f"ROI „{r['name']}“: {roimod.label(r)}, {roimod.n_pixels(r)} px"]
        for mname, rr in res.items():
            lines.append(f"• {mname}: " + ", ".join(
                f"{el} {v:.1f} ± {rr.get('sigma', {}).get(el, 0.0):.1f}"
                for el, v in rr.get("at", {}).items()))
        if not res:
            lines.append("Noch nicht ausgewertet.")
        return "\n".join(lines)

    def _add_roi(self, *_args, name: Optional[str] = None) -> Optional[str]:
        """Gezogenes Rechteck als ROI speichern; gibt den Namen zurueck."""
        if self._rect is None:
            return None
        if name is None:
            name, ok = QInputDialog.getText(
                self, "ROI speichern", "Name der ROI:",
                text=roimod.suggest_name(self.session))
            if not ok:
                return None
        r = roimod.add(self.session, name, *self._rect)
        self._rect = None
        self._current = r["name"]
        self._refresh_list(select=r["name"])
        self.lbl.setText(self._roi_summary(r))
        self.log(f"ROI „{r['name']}“ gespeichert ({roimod.label(r)}).")
        return r["name"]

    def _rename_roi(self) -> None:
        if self._current is None:
            return
        new, ok = QInputDialog.getText(self, "ROI umbenennen", "Neuer Name:",
                                       text=self._current)
        if not ok or not new.strip() or new.strip() == self._current:
            return
        try:
            roimod.rename(self.session, self._current, new)
        except ValueError as exc:
            QMessageBox.warning(self, "Hinweis", str(exc))
            return
        self._current = new.strip()
        self._refresh_list(select=self._current)
        self._refresh_table()

    def _delete_roi(self) -> None:
        if self._current is None:
            return
        r = roimod.get(self.session, self._current)
        n = len(r.get("results") or {})
        msg = f"ROI „{r['name']}“ löschen?"
        if n:
            msg += f"\n\nDabei gehen {n} Ergebnis(se) dieser ROI verloren."
        if QMessageBox.question(self, "ROI löschen", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        roimod.remove(self.session, r["name"])
        self.log(f"ROI „{r['name']}“ gelöscht.")
        self._current = None
        self._refresh_list()
        self._refresh_table()
        self.lbl.setText("-")

    def _target_rect(self):
        """Rechteck der ausgewaehlten ROI bzw. der ungespeicherten Auswahl."""
        if self._current is not None:
            return roimod.rect(roimod.get(self.session, self._current))
        return self._rect

    def _ensure_roi(self) -> Optional[str]:
        """Analyse braucht ein ROI-Objekt: Auswahl ggf. automatisch speichern."""
        if self._current is not None:
            return self._current
        if self._rect is not None:
            return self._add_roi(name=roimod.suggest_name(self.session))
        return None

    # ------------------------------------------------------------------
    # Vorschau
    # ------------------------------------------------------------------
    def _show_mean_preview(self) -> None:
        """Mittleres Spektrum + mittlere Modellkurve ueber die ROI (kein Fit).

        Signal-Mittel folgt der globalen HL-Anzeigequelle (roh/PCA). Die
        Modellkurve stammt aus dem BEREITS gefitteten Vollkarten-Modell.
        """
        r = self._target_rect()
        if self.is_busy() or r is None or not self.session.has_hl:
            return
        x0, y0, x1, y1 = r
        model_name = self.cfg_model_combo.currentText() or None
        src_pca = (self.session.hl_display_source == "pca"
                   and self.session.has_hl_pca())
        title = self._current or "Auswahl"

        def fn():
            sig = self.session.hl_for_display()
            mean_sig = qmod.roi_mean_spectrum(sig, x0, y0, x1, y1)
            model_curve = insp.roi_mean_model(
                self.session, x0, y0, x1, y1, model_name=model_name)
            return mean_sig, model_curve

        def on_done(res):
            mean_sig, model_curve = res
            tag = " (PCA)" if src_pca else ""
            pairs = [(mean_sig, f"{title}: HL{tag} (Mittel)")]
            if model_curve is not None:
                pairs.append((model_curve, "Karten-Modell (Mittel)"))
            self.canvas_mean.plot_compare(pairs)

        self.run_async(fn, on_done, "ROI-Mittel (Signal + Modell) ...")

    def refresh_hl_display(self) -> None:
        """Mittel-Vorschau mit aktueller HL-Anzeigequelle neu zeichnen."""
        if self._target_rect() is not None:
            self._show_mean_preview()

    # ------------------------------------------------------------------
    # Analyse
    # ------------------------------------------------------------------
    def _models_to_fit(self) -> list:
        if self.chk_all_models.isChecked():
            return list(self.session.model_names())
        name = self.cfg_model_combo.currentText()
        return [name] if name else []

    def _fit_spectrum(self) -> None:
        if self.is_busy() or not self.session.has_hl or not self.get_quant_config:
            return
        # Konfigurationen im GUI-Thread lesen (Widgets!), Fit im Hintergrund.
        jobs = []
        for name in self._models_to_fit():
            try:
                cfg = self.get_quant_config(name)
            except Exception:  # noqa: BLE001
                cfg = None
            if cfg and cfg.get("elements"):
                jobs.append((name, cfg))
        if not jobs:
            self.log("Kein Modell mit Elementen - bitte im Quantifizierungs-"
                     "Reiter Elemente eintragen.")
            return
        roi_name = self._ensure_roi()
        if roi_name is None:
            return

        def fn():
            out, errors = [], []
            for name, cfg in jobs:
                try:
                    out.append((name,) + roimod.fit_spectrum(
                        self.session, roi_name, name, cfg))
                except Exception as exc:  # noqa: BLE001
                    errors.append((name, str(exc)))
            return out, errors

        def on_done(res):
            out, errors = res
            for name, msg in errors:
                self.log(f"ROI „{roi_name}“ mit Modell '{name}' fehlgeschlagen: "
                         f"{msg}")
            if out:
                show = next((o for o in out
                             if o[0] == self.cfg_model_combo.currentText()), out[-1])
                name, result, hl, mdl, bg = show
                series = [(hl, f"{roi_name}: HL (Mittel, roh)"),
                          (mdl, f"Fit '{name}'")]
                styles = ["-", "-"]
                if bg is not None:
                    series.append((bg, "Untergrund"))
                    styles.append("--")
                self.canvas_mean.plot_compare(series, linestyles=styles)
                for name, result, *_ in out:
                    self.log(f"ROI „{roi_name}“ × '{name}': " + ", ".join(
                        f"{el} {v:.1f} ± {result['sigma'].get(el, 0):.1f}"
                        for el, v in result["at"].items()) + self._check_text(result))
            self._refresh_list(select=roi_name)
            self._refresh_table(select=(roi_name, out[-1][0]) if out else None)
            self.right_tabs.setCurrentIndex(0)
            self.lbl.setText(self._roi_summary(roimod.get(self.session, roi_name)))

        self.run_async(fn, on_done, f"Fitte ROI „{roi_name}“ ...")

    @staticmethod
    def _check_text(result: dict) -> str:
        chk = result.get("map_check")
        if not chk:
            return ""
        if chk.get("flagged"):
            return (f"  ⚠ Karte ({chk['source']}) weicht ab bei "
                    f"{', '.join(chk['flagged'])}")
        return f"  (Karte {chk['source']} stimmt überein)"

    def _fit(self) -> None:
        """ROI pixelweise fitten (eine ROI-Karte je Session)."""
        if self.is_busy() or not self.session.has_hl:
            return
        model_name = self.cfg_model_combo.currentText() or None
        cfg = self.get_quant_config(model_name) if self.get_quant_config else None
        if not cfg or not cfg.get("elements"):
            self.log("Keine Elemente im Quantifizierungs-Reiter eingetragen.")
            return
        roi_name = self._ensure_roi()
        if roi_name is None:
            return
        x0, y0, x1, y1 = roimod.rect(roimod.get(self.session, roi_name))

        def fn(progress_cb=None):
            roi, loc = qmod.fit_roi_maps(
                self.session, x0, y0, x1, y1,
                elements=cfg["elements"], gos=cfg["gos"],
                fit_ranges=cfg["fit_ranges"] or None,
                fine_structure=cfg["fine_structure"],
                use_low_loss=cfg["use_low_loss"], method=cfg["method"],
                beam_energy=cfg.get("beam_energy"),
                convergence_angle=cfg.get("convergence_angle"),
                collection_angle=cfg.get("collection_angle"),
                free_edge_onsets=cfg.get("free_edge_onsets"),
                progress_cb=progress_cb, reference=cfg.get("reference"))
            self.session.roi_session = roi
            self.session.roi_location = loc
            return True

        def on_done(_):
            for r in roimod.rois(self.session):
                r.pop("map_model", None)
            r = roimod.get(self.session, roi_name)
            r["map_model"] = model_name
            self.log(f"ROI-Karte gefittet: ROI „{roi_name}“, Modell "
                     f"'{model_name}'.")
            self._refresh_list(select=roi_name)
            self._replot()
            self.right_tabs.setCurrentWidget(self._panel_scroll)

        self.run_async(fn, on_done, f"Fitte ROI-Karte „{roi_name}“ ...",
                       with_progress=True)

    # ------------------------------------------------------------------
    # Ergebnistabelle
    # ------------------------------------------------------------------
    def _refresh_table(self, select=None) -> None:
        elements, rows = roimod.result_rows(self.session)
        headers = (["ROI", "Modell"] + [f"{el} (at%)" for el in elements]
                   + ["Karte-Gegenprobe", "Fingerabdruck", "Zeit"])
        self._filling = True
        try:
            self.table.clear()
            self.table.setColumnCount(len(headers))
            self.table.setHorizontalHeaderLabels(headers)
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                res = row["result"]
                it = QTableWidgetItem(row["roi"])
                it.setIcon(_swatch(row.get("color") or "#888888"))
                it.setData(Qt.UserRole, (row["roi"], row["model"]))
                self.table.setItem(i, 0, it)
                m = QTableWidgetItem(row["model"] + (
                    "" if row["model_exists"] else " (gelöscht)"))
                if not row["model_exists"]:
                    m.setForeground(QBrush(QColor("#888888")))
                self.table.setItem(i, 1, m)
                for j, el in enumerate(elements):
                    if el in res.get("at", {}):
                        txt = (f"{res['at'][el]:.1f} ± "
                               f"{res.get('sigma', {}).get(el, 0.0):.1f}")
                    else:
                        txt = "–"
                    cell = QTableWidgetItem(txt)
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(i, 2 + j, cell)
                chk = res.get("map_check")
                if chk:
                    src = "PCA" if chk.get("source") == "pca" else "Roh"
                    ctext = (f"⚠ {src}: " + ", ".join(
                        f"{el} {chk['delta'][el]:+.1f}" for el in chk["flagged"])
                        if chk.get("flagged") else f"✓ {src}")
                else:
                    ctext = "–"
                c = QTableWidgetItem(ctext)
                if chk and chk.get("flagged"):
                    c.setForeground(QBrush(QColor("#9a6700")))
                self.table.setItem(i, 2 + len(elements), c)
                fp = res.get("fingerprint") or "–"
                if res.get("template"):
                    fp += f" ({res['template']})"
                self.table.setItem(i, 3 + len(elements), QTableWidgetItem(fp))
                self.table.setItem(i, 4 + len(elements), QTableWidgetItem(
                    (res.get("time") or "").replace("T", " ")))
                if select and (row["roi"], row["model"]) == tuple(select):
                    self.table.selectRow(i)
            # Einmalig anpassen (ResizeToContents als Modus wuerde die Tabelle
            # zur Mindestbreite machen und den Navigator zusammendruecken).
            self.table.resizeColumnsToContents()
        finally:
            self._filling = False
        self.lbl_table.setText(
            f"{len(rows)} Ergebnis(se). Werte: Fit des Mittelspektrums "
            "(Rohdaten-Summe), at% ± σ. Gegenprobe: Karte des Modells im selben "
            "ROI." if rows else
            "Noch keine Ergebnisse. ROI wählen → Modell → „Mittelspektrum fitten\".")

    def _on_table_selected(self) -> None:
        if self._filling:
            return
        items = self.table.selectedItems()
        if not items:
            return
        first = self.table.item(items[0].row(), 0)
        roi_name, model_name = first.data(Qt.UserRole)
        if model_name in self.session.model_names():
            self.cfg_model_combo.blockSignals(True)
            self.cfg_model_combo.setCurrentText(model_name)
            self.cfg_model_combo.blockSignals(False)
        if roi_name != self._current:
            self._current = roi_name
            self._rect = None
            self._refresh_list(select=roi_name)
        self.lbl.setText(self._roi_summary(roimod.get(self.session, roi_name)))
        self._show_mean_preview()

    def _export_csv(self) -> None:
        if not roimod.result_rows(self.session)[1]:
            QMessageBox.information(self, "Hinweis", "Noch keine ROI-Ergebnisse.")
            return
        base = (getattr(self.session, "name", "") or "roi").strip() or "roi"
        path, _ = QFileDialog.getSaveFileName(
            self, "ROI-Ergebnisse als CSV",
            os.path.join(settings.last_dir("export"), f"{base}_roi_ergebnisse.csv"),
            "CSV (*.csv)")
        if not path:
            return
        settings.remember_path(path, "export")
        n = roimod.write_csv(self.session, path)
        self.log(f"{n} ROI-Ergebnis(se) exportiert: {path}")

    # ------------------------------------------------------------------
    # ROI-Karte (Anzeige)
    # ------------------------------------------------------------------
    def _roi_maps(self):
        roi = getattr(self.session, "roi_session", None)
        if roi is None or roi.model is None:
            return None, "at%"
        model_name = self._map_model_name()
        cfg = self.get_quant_config(model_name) if self.get_quant_config else {}
        cfg = cfg or {}
        exclude, k = cfg.get("exclude"), cfg.get("k_factors")
        as_at = self.rb_at.isChecked()
        unc = self.rb_unc.isChecked()
        use = as_at or unc
        maps = qmod.compute_maps(
            roi, as_atomic_percent=as_at, uncertainty=unc,
            exclude=(exclude if use else None), k_factors=(k if use else None))
        kind = "σ(at%)" if unc else ("at%" if as_at else "Intensitaet")
        return maps, kind

    def _map_model_name(self) -> Optional[str]:
        """Modell, mit dem die ROI-Karte gefittet wurde (sonst Combo)."""
        for r in roimod.rois(self.session):
            if r.get("map_model") in self.session.model_names():
                return r["map_model"]
        return self.cfg_model_combo.currentText() or None

    def _replot(self, *_) -> None:
        maps, kind = self._roi_maps()
        if not maps:
            self.panel.clear()
            return
        self.panel.set_maps(maps, kind)

    # ------------------------------------------------------------------
    def _refresh_model_combo(self) -> None:
        """Modell-Combo mit aktuellen Session-Modellen befuellen."""
        names = self.session.model_names()
        if not names:
            return
        cur = self.cfg_model_combo.currentText()
        self.cfg_model_combo.blockSignals(True)
        self.cfg_model_combo.clear()
        self.cfg_model_combo.addItems(names)
        if cur in names:
            self.cfg_model_combo.setCurrentText(cur)
        else:
            self.cfg_model_combo.setCurrentText(self.session.active_model_name())
        self.cfg_model_combo.blockSignals(False)

    def reset(self) -> None:
        self._rect = None
        self._current = None
        self.session.roi_session = None
        self.session.roi_location = None
        self.canvas_nav.set_boxes([])
        self.canvas_nav.clear()
        self.canvas_mean.clear()
        self.panel.clear()
        self.lbl.setText("-")
        self._refresh_list()
        self._refresh_table()
        self.cfg_model_combo.blockSignals(True)
        self.cfg_model_combo.clear()
        self.cfg_model_combo.blockSignals(False)

    def refresh_after_load(self) -> None:
        self._current = None
        self._rect = None
        self.refresh_navigator()
        self._refresh_model_combo()
        self._refresh_list()
        self._refresh_table()
        if getattr(self.session, "roi_session", None) is not None:
            self.session.roi_location = tuple(self.session.roi_location or ())
            self._replot()   # gespeicherte ROI-Karte wieder anzeigen
