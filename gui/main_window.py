"""Main window: paste a /simc export, pick options, run, read results."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QSettings, Qt, QThreadPool, QTimer
from PySide6.QtGui import QAction, QFont, QFontDatabase, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QMessageBox,
    QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QMainWindow,
    QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

from . import formatting as fmt
from .api_client import DEFAULT_URL, ApiClient

from . import server_control, updates
from .update_dialog import UpdateRunDialog, UpdatesDialog
from .gear_picker import GearPicker
from .stat_plot import StatPlot
from .stats_tab import StatsTab
from .upgrades_tab import UpgradesTab
from .tasks import Task

FIGHT_STYLES = [
    ("Patchwerk", "Patchwerk (single target, no movement)"),
    ("CastingPatchwerk", "Casting Patchwerk"),
    ("LightMovement", "Light movement"),
    ("HeavyMovement", "Heavy movement"),
    ("DungeonSlice", "Dungeon slice"),
    ("HecticAddCleave", "Hectic add cleave"),
    ("CleaveAdd", "Cleave add"),
]

PLACEHOLDER = """Paste your SimulationCraft addon export here.

In game: type /simc, press Ctrl+A then Ctrl+C in the window that opens,
and paste it into this box (Ctrl+V)."""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("simforge")
        self.settings = QSettings("simforge", "gui")
        url = os.environ.get("SIMFORGE_API") or self.settings.value("api_url", DEFAULT_URL)
        self.client = ApiClient(url)
        self.pool = QThreadPool.globalInstance()
        self.current: Task | None = None
        self._tasks: set[Task] = set()   # keep tasks alive until they finish (else their signals are lost)
        self._parse_gen = 0
        self._count_gen = 0
        self._parsed_ok = False
        self._char_name: str | None = None
        self._count: dict | None = None
        self._drop_preview: dict | None = None
        self._drop_gen = 0
        self._region = "us"

        self._build_ui()
        self._restore()

        self.parse_timer = QTimer(self, singleShot=True, interval=500, timeout=self._parse_input)
        self.input.textChanged.connect(self.parse_timer.start)
        self.count_timer = QTimer(self, singleShot=True, interval=300, timeout=self._update_count)
        self.picker.changed.connect(self._on_selection_changed)
        self.drop_timer = QTimer(self, singleShot=True, interval=400, timeout=self._update_drop_preview)
        self.upgrades.changed.connect(self._on_drops_changed)
        self.upgrades.reload_requested.connect(lambda: self._load_sources(refresh=True))
        self.stats_tab.measure_requested.connect(self._measure_stats)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.health_timer = QTimer(self, interval=15000, timeout=self._check_health)
        self.health_timer.start()
        QTimer.singleShot(0, self._check_health)
        if self.input.toPlainText().strip():
            self.parse_timer.start()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)

        # Left: input + options + run buttons
        self.input = QPlainTextEdit(placeholderText=PLACEHOLDER)
        self.input.setFont(mono)
        self.input.setLineWrapMode(QPlainTextEdit.NoWrap)

        paste_btn = QPushButton("Paste", clicked=self._paste)
        open_btn = QPushButton("Open file…", clicked=self._open_file)
        clear_btn = QPushButton("Clear", clicked=self.input.clear)
        input_buttons = QHBoxLayout()
        for b in (paste_btn, open_btn, clear_btn):
            input_buttons.addWidget(b)
        input_buttons.addStretch()

        self.parse_label = QLabel("No character loaded", wordWrap=True)
        self.parse_label.setStyleSheet(f"color: {fmt.MUTED};")

        self.fight = QComboBox()
        for key, label in FIGHT_STYLES:
            self.fight.addItem(label, key)
        self.targets = QSpinBox(minimum=1, maximum=20, value=1)
        self.length = QSpinBox(minimum=30, maximum=900, value=300, singleStep=30, suffix=" s")
        options = QGroupBox("Fight")
        form = QFormLayout(options)
        form.addRow("Style", self.fight)
        form.addRow("Targets", self.targets)
        form.addRow("Length", self.length)

        self.quick_btn = QPushButton("Quick Sim", clicked=lambda: self._run("quick"))
        self.topgear_btn = QPushButton("Top Gear", clicked=lambda: self._run("topgear"))
        self.stop_btn = QPushButton("Stop waiting", clicked=self._stop, visible=False)
        self.drop_btn = QPushButton("Find Upgrades", clicked=lambda: self._run("droptimizer"))
        self.stat_btn = QPushButton("Stat Surface", clicked=lambda: self._run("stats"))
        self.bonus_btn = QPushButton("Bonus Rolls", clicked=lambda: self._run("bonusroll"))
        self.bonus_btn.setToolTip("Expected DPS from one bonus roll on each boss ticked on the Upgrades tab, "
                                  "per difficulty")
        self.stat_btn.setToolTip("Sim every split of your secondary stats (settings on the Stats tab)")
        self.drop_btn.setToolTip("Sim this season's drops from the bosses ticked on the Upgrades tab")
        for b in (self.quick_btn, self.topgear_btn, self.drop_btn, self.stat_btn, self.bonus_btn):
            b.setMinimumHeight(34)
            f = b.font(); f.setBold(True); b.setFont(f)
        self.topgear_btn.setToolTip("Compares every combination of your equipped, bag and vault items")
        run_row = QHBoxLayout()
        run_row.addWidget(self.quick_btn)
        run_row.addWidget(self.topgear_btn)
        run_row.addWidget(self.drop_btn)
        run_row.addWidget(self.stat_btn)
        run_row.addWidget(self.bonus_btn)
        run_row.addWidget(self.stop_btn)

        self.progress = QProgressBar(visible=False, textVisible=False, maximumHeight=6)
        self.status = QLabel("", wordWrap=True)

        export_tab = QWidget()
        ev = QVBoxLayout(export_tab)
        ev.addWidget(self.input, 1)
        ev.addLayout(input_buttons)
        ev.addWidget(self.parse_label)

        self.picker = GearPicker()
        self.count_label = QLabel("", wordWrap=True)
        gear_tab = QWidget()
        gv = QVBoxLayout(gear_tab)
        gv.addWidget(self.picker, 1)
        gv.addWidget(self.count_label)

        self.tabs = QTabWidget()
        self.tabs.addTab(export_tab, "SimC export")
        self.tabs.addTab(gear_tab, "Gear")
        self.tabs.setTabToolTip(1, "Choose which bag and vault items Top Gear compares")
        self.upgrades = UpgradesTab()
        self.tabs.addTab(self.upgrades, "Upgrades")
        self.tabs.setTabToolTip(2, "Find upgrades from this season's raid and dungeon drops")
        self.stats_tab = StatsTab()
        self.tabs.addTab(self.stats_tab, "Stats")
        self.tabs.setTabToolTip(3, "DPS for every split of your secondary stats")

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(self.tabs, 1)
        lv.addWidget(options)
        lv.addLayout(run_row)
        lv.addWidget(self.progress)
        lv.addWidget(self.status)

        # Right: results
        self.output = QTextBrowser(openExternalLinks=False)
        self.output.setPlaceholderText("Results appear here.")
        copy_btn = QPushButton("Copy", clicked=self._copy_output)
        save_btn = QPushButton("Save…", clicked=self._save_output)
        out_buttons = QHBoxLayout()
        out_buttons.addStretch()
        out_buttons.addWidget(copy_btn)
        out_buttons.addWidget(save_btn)

        right = QWidget()
        rv = QVBoxLayout(right)
        self.plot = StatPlot()
        self.results_tabs = QTabWidget()
        self.results_tabs.addTab(self.output, "Report")
        self.results_tabs.addTab(self.plot, "Stat plot")
        rv.addWidget(self.results_tabs, 1)
        rv.addLayout(out_buttons)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 3)
        self.setCentralWidget(self.splitter)

        self.server_label = QLabel()
        self.simc_label = QLabel("")
        self.simc_label.setStyleSheet(f"color: {fmt.MUTED};")
        self.simc_label.setToolTip("Which simc the server runs, and how far behind GitHub it is")
        self.details_btn = QPushButton("What's new", clicked=self._show_update_popup, visible=False, flat=True)
        self.update_btn = QPushButton("Update simc", clicked=self._run_update, visible=False)
        self.update_btn.setToolTip("Compile the newest simc from GitHub and restart the server")
        self.statusBar().addPermanentWidget(self.simc_label)
        self.statusBar().addPermanentWidget(self.details_btn)
        self.statusBar().addPermanentWidget(self.update_btn)
        self._update_info: dict | None = None
        self._update_raw: dict[str, tuple[float, dict]] = {}   # base commit -> (time, GitHub reply)
        self._update_checking = False
        self._popup_shown = False
        self._update_dialog: UpdateRunDialog | None = None
        self._update_stage: str | None = None      # None, or building / ready / restarting while updating
        self._class_key: str | None = None
        self._class_label: str | None = None
        self.start_btn = QPushButton("Start server", clicked=self._start_server, visible=False)
        self.start_btn.setToolTip("Runs docker compose up -d in your LocalWowSim folder")
        self.statusBar().addPermanentWidget(self.start_btn)
        self.statusBar().addPermanentWidget(self.server_label)

        run_quick = QAction(self, shortcut=QKeySequence("Ctrl+Return"), triggered=lambda: self._run("quick"))
        run_tg = QAction(self, shortcut=QKeySequence("Ctrl+Shift+Return"), triggered=lambda: self._run("topgear"))
        self.addActions([run_quick, run_tg])
        self.quick_btn.setToolTip("Simulate your equipped gear (Ctrl+Enter)")
        self.topgear_btn.setToolTip(self.topgear_btn.toolTip() + " (Ctrl+Shift+Enter)")

    # ------------------------------------------------------------ settings
    def _restore(self):
        s = self.settings
        if geo := s.value("geometry"):
            self.restoreGeometry(geo)
        else:
            self.resize(1300, 800)
        if st := s.value("splitter"):
            self.splitter.restoreState(st)
        self.input.setPlainText(s.value("addon", ""))
        i = self.fight.findData(s.value("fight_style", "Patchwerk"))
        self.fight.setCurrentIndex(max(i, 0))
        self.targets.setValue(int(s.value("targets", 1)))
        self.length.setValue(int(s.value("length", 300)))

    def closeEvent(self, event):
        dlg = self._update_dialog
        if dlg and dlg.running():
            if self._update_stage == "restarting":
                msg = ("The server is restarting on the new simc right now; it takes a few seconds. "
                       "Quit anyway? (Docker finishes the restart on its own.)")
            else:
                msg = ("simc is still building. Quitting stops the update; your current simc keeps "
                       "running and you can update again later.\n\nQuit anyway?")
            if QMessageBox.question(self, "Update in progress", msg) != QMessageBox.Yes:
                event.ignore()
                return
            if self._update_stage != "restarting":
                dlg.stop()
        s = self.settings
        s.setValue("geometry", self.saveGeometry())
        s.setValue("splitter", self.splitter.saveState())
        s.setValue("addon", self.input.toPlainText())
        s.setValue("fight_style", self.fight.currentData())
        s.setValue("targets", self.targets.value())
        s.setValue("length", self.length.value())
        if self.current:
            self.current.cancelled = True
        super().closeEvent(event)

    def _start(self, task: Task) -> Task:
        self._tasks.add(task)
        task.signals.done.connect(lambda t=task: self._tasks.discard(t))
        self.pool.start(task)
        return task

    # ------------------------------------------------------------- actions
    def _paste(self):
        text = QGuiApplication.clipboard().text()
        if text:
            self.input.setPlainText(text)

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open SimC export", os.path.expanduser("~"),
                                              "Text files (*.txt *.simc);;All files (*)")
        if path:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.input.setPlainText(f.read())

    def _copy_output(self):
        QGuiApplication.clipboard().setText(self.output.toPlainText())
        self.statusBar().showMessage("Results copied", 2000)

    def _save_output(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save results", os.path.expanduser("~/sim-results.html"),
                                              "HTML (*.html);;Text (*.txt)")
        if path:
            text = self.output.toPlainText() if path.endswith(".txt") else self.output.toHtml()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def _options(self) -> dict:
        return {"fight_style": self.fight.currentData(),
                "desired_targets": self.targets.value(),
                "max_time": self.length.value()}

    def _set_running(self, running: bool):
        for w in (self.quick_btn, self.topgear_btn, self.drop_btn, self.stat_btn, self.bonus_btn, self.input):
            w.setEnabled(not running)
        self.stop_btn.setVisible(running)
        self.progress.setVisible(running)
        self.progress.setRange(0, 0)

    def _run(self, kind: str):
        if self._update_stage == "restarting":
            self.status.setText("The server is restarting on the new simc; try again in a few seconds.")
            return
        if self.current:
            return
        addon = self.input.toPlainText().strip()
        if not addon:
            self.status.setText("Paste your /simc export first.")
            return
        extra = {}
        if kind == "topgear":
            c = self._count
            if not self.picker.has_character() or not c or not c.get("ok"):
                self.tabs.setCurrentIndex(1)
                self.status.setText("Pick some bag or vault items on the Gear tab first."
                                    if not c or not c.get("combinations") else
                                    f"Too many gear sets ({c['combinations']:,}); untick some items on the Gear tab.")
                return
            extra["include"] = self.picker.checked_keys()
        elif kind == "bonusroll":
            if not self.upgrades.loaded() or not self.upgrades.encounter_ids():
                self.tabs.setCurrentIndex(2)
                if not self.upgrades.loaded():
                    self._load_sources()
                self.status.setText("Tick the bosses to rate on the Upgrades tab first.")
                return
            extra["encounter_ids"] = self.upgrades.encounter_ids()
            extra["catalyst"] = self.upgrades.catalyst.isChecked()
        elif kind == "stats":
            if not self.stats_tab.ready():
                self.tabs.setCurrentIndex(3)
                self.status.setText("Your stats aren't measured yet, or the held value is too high (Stats tab).")
                return
            extra.update(self.stats_tab.settings())
        elif kind == "droptimizer":
            pv = self._drop_preview
            if not self.upgrades.loaded() or not self.upgrades.encounter_ids() or not pv or not pv.get("sims"):
                self.tabs.setCurrentIndex(2)
                self.status.setText("Tick some bosses with usable drops on the Upgrades tab first.")
                return
            if pv["sims"] > pv["limit"]:
                self.tabs.setCurrentIndex(2)
                self.status.setText(f"Too many drops ({pv['sims']:,}); untick some bosses.")
                return
            extra["encounter_ids"] = self.upgrades.encounter_ids()
            extra["ilevel"] = self.upgrades.item_level()
            extra["catalyst"] = self.upgrades.catalyst.isChecked()
        self._set_running(True)
        self.status.setText("Submitting…")
        task = Task(self.client.run, kind, addon, self._options(), with_progress=True, **extra)
        task.signals.progress.connect(self._on_progress)
        task.signals.result.connect(lambda d, k=kind: self._on_result(k, d))
        task.signals.error.connect(self._on_error)
        task.signals.done.connect(self._on_done)
        self.current = task
        self._start(task)

    def _stop(self):
        if self.current:
            self.current.cancelled = True
            self.status.setText("Stopping…")

    def _on_progress(self, d: dict):
        status = d.get("status")
        if status == "queued" and "job" in d and "combinations" in d["job"]:
            self.status.setText(f"Queued · {d['job']['combinations']} gear sets to compare")
            return
        if status == "queued" and "job" in d and "points" in d["job"]:
            self.status.setText(f"Queued · {d['job']['points']} stat splits to sim")
            return
        if status == "queued" and "job" in d and "pools" in d["job"]:
            self.status.setText(f"Queued · {d['job']['sims']} sims over {d['job']['pools']} boss/difficulty pools")
            return
        if status == "queued" and "job" in d and "sims" in d["job"]:
            self.status.setText(f"Queued · {d['job']['sims']} drops to sim")
            return
        p = d.get("progress") or {}
        if status == "queued":
            pos = d.get("position")
            self.status.setText("Queued" + (f" (position {pos + 1})" if isinstance(pos, int) else ""))
        elif status == "started":
            total, done = p.get("total") or 0, p.get("done") or 0
            if total:
                self.progress.setRange(0, total)
                self.progress.setValue(done)
            self.status.setText(p.get("message") or "Simulating…")

    def _on_result(self, kind: str, d: dict):
        payload = d["result"]
        render = {"quick": fmt.quick_html, "topgear": fmt.topgear_html,
                  "droptimizer": fmt.droptimizer_html, "stats": fmt.stat_html,
                  "bonusroll": fmt.bonus_roll_html}[kind]
        self.output.setHtml(render(payload))
        if kind == "stats":
            self.plot.set_result(payload)
            self.results_tabs.setCurrentIndex(1)
        else:
            self.results_tabs.setCurrentIndex(0)
        took = payload.get("elapsed")
        self.status.setText("Done" + (f" in {took:.1f}s of simulation" if took else ""))

    def _on_error(self, message: str):
        self.output.setHtml(fmt.error_html(message))
        self.status.setText("Failed, see the results box.")

    def _on_done(self):
        self.current = None
        self._set_running(False)
        if self._update_stage == "ready":
            self._update_dialog.restart()           # the held restart can go now
        elif self._update_stage == "restarting":
            self._set_sims_enabled(False)

    # ------------------------------------------------------ background bits
    def _parse_input(self):
        text = self.input.toPlainText().strip()
        self._parse_gen += 1
        gen = self._parse_gen
        if not text:
            self._parsed_ok = False
            self.picker.clear()
            self.parse_label.setText("No character loaded")
            self.parse_label.setStyleSheet(f"color: {fmt.MUTED};")
            return
        task = Task(self.client.parse, text)
        task.signals.result.connect(lambda p: gen == self._parse_gen and self._show_parse(p))
        task.signals.error.connect(lambda e: gen == self._parse_gen and self._show_parse_error(e))
        self._start(task)

    def _show_parse(self, p: dict):
        self._parsed_ok = True
        if p["name"] != self._char_name or not self.picker.has_character():
            saved = self.settings.value(f"selection/{p['name']}", [])
            checked = set(saved if isinstance(saved, list) else [saved] if saved else [])
        else:
            checked = set(self.picker.checked_keys())
        self._char_name = p["name"]
        self.settings.setValue("addon", self.input.toPlainText())   # don't rely on a clean close
        self.picker.set_character(p, checked)
        self._region = p.get("region") or "us"
        if p["class"] != self._class_key:
            self._class_key = p["class"]
            self._class_label = updates.CLASS_NAMES.get(p["class"], p["class"].title())
            self._refresh_update_info()
            if getattr(self, "_popup_pending", False):
                QTimer.singleShot(300, self._pending_popup)
        if not self.upgrades.loaded() and self.tabs.currentIndex() == 2:
            self._load_sources()
        self.drop_timer.start()
        self._measure_stats()
        self.parse_label.setText("✓ " + fmt.parse_summary(p))
        self.parse_label.setStyleSheet(f"color: {fmt.GOOD};")

    def _show_parse_error(self, msg: str):
        self._parsed_ok = False
        self.picker.clear()
        self.stats_tab.clear()
        self.parse_label.setText("✗ " + msg.split("\n")[0])
        self.parse_label.setStyleSheet(f"color: {fmt.BAD};")

    def _on_selection_changed(self):
        keys = self.picker.checked_keys()
        self.tabs.setTabText(1, f"Gear ({len(keys)} selected)" if keys else "Gear")
        if self._char_name and self.picker.has_character():
            self.settings.setValue(f"selection/{self._char_name}", keys)
        self._count = None
        self.count_label.setText("Counting gear sets…" if self.picker.has_character() else "")
        self.count_label.setStyleSheet(f"color: {fmt.MUTED};")
        if self.picker.has_character():
            self.count_timer.start()

    def _update_count(self):
        self._count_gen += 1
        gen = self._count_gen
        task = Task(self.client.count, self.input.toPlainText().strip(), self.picker.checked_keys())
        task.signals.result.connect(lambda c: gen == self._count_gen and self._show_count(c))
        task.signals.error.connect(lambda e: gen == self._count_gen and self._show_count({"error": e}))
        self._start(task)

    def _show_count(self, c: dict):
        self._count = c
        if "error" in c:
            text, color = "Couldn't count gear sets: " + c["error"].split("\n")[0], fmt.BAD
        elif c["combinations"] == 0:
            text, color = "Tick bag or vault items to compare them with your equipped gear.", fmt.MUTED
        elif c["ok"]:
            text, color = f"Top Gear will compare {c['combinations']:,} gear sets.", fmt.GOOD
        else:
            text, color = (f"{c['combinations']:,} gear sets is over the {c['limit']:,} limit. "
                           "Untick some items."), fmt.BAD
        self.count_label.setText(text)
        self.count_label.setStyleSheet(f"color: {color};")

    # --------------------------------------------------------------- stats tab
    def _measure_stats(self):
        addon = self.input.toPlainText().strip()
        if not addon:
            return
        task = Task(self.client.stat_budget, addon)
        task.signals.result.connect(self.stats_tab.set_budget)
        task.signals.error.connect(lambda e: self.stats_tab.show_error("Couldn't measure stats: " + e.split("\n")[0]))
        self._start(task)

    # ------------------------------------------------------------ upgrades tab
    def _on_tab_changed(self, idx: int):
        if idx == 2 and not self.upgrades.loaded():
            self._load_sources()

    def _load_sources(self, refresh: bool = False):
        self.upgrades.info.setText("Loading this season's loot tables" +
                                   (" from the Blizzard API…" if refresh else "…"))
        task = Task(self.client.drop_sources, self._region, refresh)
        task.signals.result.connect(self._show_sources)
        task.signals.error.connect(lambda e: self.upgrades.show_error(e.split("\n")[0]))
        self._start(task)

    def _show_sources(self, data: dict):
        saved = self.settings.value("drop/encounters")
        checked = {int(x) for x in (saved if isinstance(saved, list) else [saved])} if saved else None
        ilevel = int(self.settings.value("drop/ilevel", 0)) or None
        self.upgrades.catalyst.blockSignals(True)
        self.upgrades.catalyst.setChecked(str(self.settings.value("drop/catalyst", "false")).lower() == "true")
        self.upgrades.catalyst.blockSignals(False)
        self.upgrades.set_sources(data, checked, ilevel)

    def _on_drops_changed(self):
        if self.upgrades.loaded():
            self.settings.setValue("drop/encounters", [str(i) for i in self.upgrades.encounter_ids()])
            self.settings.setValue("drop/ilevel", self.upgrades.item_level())
            self.settings.setValue("drop/catalyst", self.upgrades.catalyst.isChecked())
        self._drop_preview = None
        self.drop_timer.start()

    def _update_drop_preview(self):
        addon = self.input.toPlainText().strip()
        if not (self.upgrades.loaded() and self._parsed_ok and addon):
            self.upgrades.preview.setText("Load a character on the SimC export tab to see which drops fit."
                                          if self.upgrades.loaded() else "")
            self.upgrades.preview.setStyleSheet(f"color: {fmt.MUTED};")
            return
        self._drop_gen += 1
        gen = self._drop_gen
        task = Task(self.client.drop_preview, addon, self.upgrades.encounter_ids(), self.upgrades.item_level(),
                    self.upgrades.catalyst.isChecked())
        task.signals.result.connect(lambda pv: gen == self._drop_gen and self._show_drop_preview(pv))
        task.signals.error.connect(lambda e: gen == self._drop_gen and self._show_drop_preview({"error": e}))
        self._start(task)

    def _show_drop_preview(self, pv: dict):
        self._drop_preview = None if "error" in pv else pv
        label = self.upgrades.preview
        if "error" in pv:
            label.setText("Couldn't check drops: " + pv["error"].split("\n")[0])
            label.setStyleSheet(f"color: {fmt.BAD};")
            return
        skipped = pv["skipped"]
        text = f"{len(pv['usable'])} drops fit your character ({pv['sims']} sims at item level {pv['ilevel']}"
        text += f", {pv['catalyzed']} of them catalyzed)" if pv.get("catalyzed") else ")"
        if self.upgrades.catalyst.isChecked() and not pv.get("catalyst_available", True):
            text += " · no tier set found for your class this season"
        if skipped:
            text += f" · {len(skipped)} skipped (hover for why)"
        label.setText(text)
        label.setToolTip("<br>".join(f"{fmt.escape(s['name'])} ({fmt.escape(s['boss'])}): {fmt.escape(s['reason'])}"
                                     for s in skipped[:40]))
        ok = 0 < pv["sims"] <= pv["limit"]
        label.setStyleSheet(f"color: {fmt.GOOD if ok else fmt.BAD};")
        if pv["sims"] > pv["limit"]:
            label.setText(text + f" · over the {pv['limit']:,} limit, untick some bosses")

    def _check_health(self):
        task = Task(self.client.health)
        task.signals.result.connect(lambda h: self._show_health(True, h))
        task.signals.error.connect(lambda e: self._show_health(False, e))
        self._start(task)

    def _show_health(self, ok: bool, info):
        if ok:
            q = info.get("queued", 0)
            self.server_label.setText(f"<span style='color:{fmt.GOOD}'>●</span> Server online"
                                      + (f" · {q} queued" if q else ""))
            self._maybe_check_updates(info.get("simc_ref"))
        elif not getattr(self, "_starting", False):
            self.server_label.setText(f"<span style='color:{fmt.BAD}'>●</span> Server offline")
        self.start_btn.setVisible(not ok and not getattr(self, "_starting", False)
                                  and self.client.base_url.startswith(("http://localhost", "http://127.0.0.1")))
        self.server_label.setToolTip(self.client.base_url)

    # ----------------------------------------------------------- simc updates
    def _maybe_check_updates(self, ref):
        if self._update_checking or (self._update_dialog and self._update_dialog.running()):
            return
        cached = self._update_raw.get(ref or "")
        if self._update_info is not None and self._update_info.get("base") == ref and cached \
                and time.time() - cached[0] < 3600:
            return                                          # checked this commit within the hour
        if not ref or not updates.re.fullmatch(r"[0-9a-f]{7,40}", ref):
            self._update_info = {"pinned": False}
            self._render_update_line()
            return
        self._update_checking = True
        task = Task(updates.fetch, ref)
        task.signals.result.connect(lambda raw, r=ref: self._got_updates(r, raw))
        task.signals.error.connect(self._update_check_failed)
        task.signals.done.connect(lambda: setattr(self, "_update_checking", False))
        self._start(task)

    def _got_updates(self, ref, raw):
        self._update_raw[ref] = (time.time(), raw)
        self._update_info = {"pinned": True, "base": ref}
        self._refresh_update_info()
        info = self._update_info
        dismissed = self.settings.value("updates/dismissed_head")
        if not self._popup_shown and info.get("behind") and info.get("head") != dismissed:
            self._popup_shown = True
            if self._class_key is None and self.input.toPlainText().strip():
                # An export is loading: wait for it so the popup can highlight your class.
                self._popup_pending = True
                QTimer.singleShot(4000, self._pending_popup)
            else:
                QTimer.singleShot(300, self._show_update_popup)

    def _pending_popup(self):
        if getattr(self, "_popup_pending", False):
            self._popup_pending = False
            self._show_update_popup()

    def _refresh_update_info(self):
        """Re-sort commits for the current class without asking GitHub again."""
        info = self._update_info
        if not info or not info.get("pinned"):
            self._render_update_line()
            return
        cached = self._update_raw.get(info["base"])
        if cached:
            self._update_info = {"pinned": True, "base": info["base"],
                                 **updates.summarize(cached[1], self._class_key)}
        self._render_update_line()

    def _update_check_failed(self, msg):
        self.simc_label.setText("simc update check failed")
        self.simc_label.setToolTip(msg.split("\n")[0])

    def _render_update_line(self):
        if self._update_stage:
            text, color = {
                "building": ("Building new simc… sims still work", fmt.MUTED),
                "ready": ("simc built · restarts when this sim finishes", fmt.MUTED),
                "restarting": ("Restarting server… wait a few seconds", fmt.BAD),
            }[self._update_stage]
            self.simc_label.setText(text)
            self.simc_label.setStyleSheet(f"color: {color};")
            return
        info = self._update_info
        if info is None:
            return
        self.simc_label.setText(updates.describe(info, self._class_label))
        behind = bool(info.get("behind")) or not info.get("pinned")
        self.simc_label.setStyleSheet(f"color: {fmt.GOOD if info.get('class_commits') else fmt.MUTED};")
        self.details_btn.setVisible(bool(info.get("behind")))
        self.update_btn.setVisible(behind)

    def _show_update_popup(self):
        info = self._update_info
        if not info or not info.get("behind"):
            return
        dlg = UpdatesDialog(info, self._class_label, self)
        result = dlg.exec()
        if dlg.dismiss.isChecked():
            self.settings.setValue("updates/dismissed_head", info.get("head"))
        if result == QDialog.Accepted:
            self._run_update()

    def _run_update(self):
        if self._update_dialog and self._update_dialog.running():
            self._update_dialog.show()
            self._update_dialog.raise_()
            return
        folder = server_control.guess_project_dir(self.settings.value("project_dir"))
        if not folder:
            folder = QFileDialog.getExistingDirectory(
                self, "Where is your LocalWowSim folder? (the one with docker-compose.yml)",
                os.path.expanduser("~"))
            if not folder or not server_control.is_project(folder):
                return
            self.settings.setValue("project_dir", folder)
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Updating…")
        dlg = UpdateRunDialog(folder, self)
        dlg.finished_ok.connect(self._update_finished)
        dlg.stage.connect(self._on_update_stage)
        self._update_dialog = dlg
        self._on_update_stage("building")
        dlg.show()

    def _on_update_stage(self, stage: str):
        self._update_stage = stage
        if stage == "ready" and not self.current:
            self._update_dialog.restart()           # emits "restarting"
            return
        if stage == "ready":
            self.status.setText("simc is built; the server restarts when this sim finishes.")
        if stage == "restarting":
            self._set_sims_enabled(False)
            self.status.setText("Restarting the server on the new simc; sims are paused for a few seconds.")
        self._render_update_line()

    def _set_sims_enabled(self, on: bool):
        for w in (self.quick_btn, self.topgear_btn, self.drop_btn, self.stat_btn, self.bonus_btn):
            w.setEnabled(on)

    def _update_finished(self, ok):
        self._update_stage = None
        if not self.current:
            self._set_sims_enabled(True)
        self._render_update_line()
        self.update_btn.setEnabled(True)
        self.update_btn.setText("Update simc")
        if ok:
            self._update_info = None
            self.status.setText("simc updated; the server restarted on the new version.")
            for delay in (3000, 8000, 15000):
                QTimer.singleShot(delay, self._check_health)

    def _start_server(self):
        folder = server_control.guess_project_dir(self.settings.value("project_dir"))
        if not folder:
            folder = QFileDialog.getExistingDirectory(
                self, "Where is your LocalWowSim folder? (the one with docker-compose.yml)",
                os.path.expanduser("~"))
            if not folder:
                return
            if not server_control.is_project(folder):
                self.status.setText(f"No docker-compose.yml in {folder}.")
                return
        self.settings.setValue("project_dir", folder)
        self._starting = True
        self.start_btn.setVisible(False)
        self.server_label.setText(f"<span style='color:{fmt.MUTED}'>●</span> Starting server…")
        task = Task(server_control.start_stack, folder)
        task.signals.result.connect(lambda _: self._after_start(None))
        task.signals.error.connect(self._after_start)
        self._start(task)

    def _after_start(self, error):
        self._starting = False
        if error:
            self.output.setHtml(fmt.error_html("Couldn't start the server:\n" + error))
            self.results_tabs.setCurrentIndex(0)
            self._show_health(False, None)
            return
        self.status.setText("Server starting… (the API takes a few seconds)")
        for delay in (2000, 5000, 10000):     # check soon instead of waiting for the next 15 s poll
            QTimer.singleShot(delay, self._check_health)
