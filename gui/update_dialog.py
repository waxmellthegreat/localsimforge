"""Dialogs for simc updates: what's new (launch popup) and running the update."""
from __future__ import annotations

from html import escape
from pathlib import Path

import os
import subprocess
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QTextBrowser,
    QVBoxLayout,
)

from . import formatting as fmt


def update_command(project_dir: str) -> tuple[str, list[str]]:
    """The simc update script for this OS: scripts/update_simc.sh, or windows/update_simc.py on Windows."""
    root = Path(project_dir)
    if os.name != "nt":
        return "sh", [str(root / "scripts" / "update_simc.sh")]
    script = str(root / "windows" / "update_simc.py")
    candidates = [root / ".venv" / "Scripts" / "python.exe"]
    if not getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).with_name("python.exe"))   # not pythonw: we read its output
    for py in candidates:
        if py.is_file():
            return str(py), ["-u", script]
    return "py", ["-3", "-u", script]


def commits_html(info: dict, class_label: str | None, limit: int = 60) -> str:
    rows = []
    commits = sorted(info["commits"], key=lambda c: {"class": 0, "general": 1, "": 2}[c["relevance"]])
    for c in commits[:limit]:
        mark = ""
        if c["relevance"] == "class":
            mark = f"<b style='color:{fmt.GOOD}'>{escape(class_label or 'your class')}</b> "
        elif c["relevance"] == "general":
            mark = f"<b style='color:{fmt.MUTED}'>game data</b> "
        date = (c.get("date") or "")[:10]
        title = escape(c["title"])
        link = f"<a href='{escape(c['url'])}'>{c['sha'][:7]}</a>" if c.get("url") else c["sha"][:7]
        rows.append(f"<tr><td class='muted'>{date}</td><td class='muted'>{link}</td><td>{mark}{title}</td></tr>")
    more = (f"<p class='muted'>…and {len(commits) - limit} more on GitHub.</p>"
            if len(commits) > limit else "")
    return fmt.STYLE + "<table>" + "".join(rows) + "</table>" + more


class UpdatesDialog(QDialog):
    """Launch popup: newer simc commits exist. Result: Accepted = update now."""

    def __init__(self, info: dict, class_label: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("simc updates available")
        self.resize(720, 480)
        age = info.get("age_days")
        age_txt = f", built from a commit {age} day{'s' if age != 1 else ''} old" if age else ""
        bits = []
        if info["class_commits"] and class_label:
            bits.append(f"<b style='color:{fmt.GOOD}'>{info['class_commits']} for {escape(class_label)}</b>")
        if info["general_commits"]:
            bits.append(f"{info['general_commits']} live game data")
        detail = f" ({', '.join(bits)})" if bits else ""
        head = QLabel(f"<p>Your simc is <b>{info['behind']} commit{'s' if info['behind'] != 1 else ''} "
                      f"behind</b> GitHub{detail}{age_txt}.</p>"
                      "<p>Updating compiles the newest simc (a few minutes) and restarts the server. "
                      "If the build fails, the current version keeps running.</p>")
        head.setWordWrap(True)
        log = QTextBrowser(openExternalLinks=True)
        log.setHtml(commits_html(info, class_label))
        self.dismiss = QCheckBox("Don't remind me until there are newer commits")
        buttons = QDialogButtonBox()
        update = buttons.addButton("Update now", QDialogButtonBox.AcceptRole)
        buttons.addButton("Later", QDialogButtonBox.RejectRole)
        update.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(log, 1)
        lay.addWidget(self.dismiss)
        lay.addWidget(buttons)


class UpdateRunDialog(QDialog):
    """Runs scripts/update_simc.sh and shows its output."""
    finished_ok = Signal(bool)
    stage = Signal(str)        # "building" -> "ready" (built, waiting for the go) -> "restarting"

    def __init__(self, project_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Updating simc")
        self.resize(760, 460)
        self.ok = False
        self.status = QLabel("Building the newest simc. This takes a few minutes. Sims keep working on the "
                             "current version meanwhile, and you can close this window; the update keeps going. "
                             "Only quitting the app stops it.", wordWrap=True)
        self.bar = QProgressBar(textVisible=False, maximumHeight=6)
        self.bar.setRange(0, 0)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.setMaximumBlockCount(4000)
        self.close_btn = QPushButton("Close", clicked=self.close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addWidget(self.bar)
        lay.addWidget(self.log, 1)
        lay.addWidget(self.close_btn, 0, Qt.AlignRight)

        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(project_dir)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SIMFORGE_HOLD_RESTART", "1")
        self.proc.setProcessEnvironment(env)
        self.current_stage = "building"
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        program, args = update_command(project_dir)
        self.proc.start(program, args)

    def running(self) -> bool:
        return self.proc.state() != QProcess.NotRunning

    def _read(self):
        text = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        if "@@BUILD_DONE" in text:
            text = text.replace("@@BUILD_DONE\n", "").replace("@@BUILD_DONE", "")
            self._set_stage("ready")
            self.status.setText("simc is built. The server restarts as soon as no sim is running.")
        self.log.moveCursor(QTextCursor.End)
        self.log.insertPlainText(text)
        self.log.moveCursor(QTextCursor.End)

    def _set_stage(self, stage: str):
        self.current_stage = stage
        self.stage.emit(stage)

    def restart(self):
        """Let the script go on and restart the server (it waits for this after building)."""
        if self.running() and self.current_stage == "ready":
            self._set_stage("restarting")
            self.status.setText("Restarting the server on the new simc (a few seconds)…")
            self.proc.write(b"go\n")

    def stop(self):
        """Stop the script and the docker build it started; the running server is left alone."""
        if not self.running():
            return
        pid = self.proc.processId()
        if pid and os.name == "nt":
            # The script and the docker build it started (taskkill /T takes the whole process tree).
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif pid:
            subprocess.run(["pkill", "-TERM", "-P", str(pid)], check=False)
        self.proc.kill()
        self.proc.waitForFinished(3000)

    def _done(self, code, _status):
        self.current_stage = "done"
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.ok = code == 0
        if self.ok:
            last = self.log.toPlainText().strip().splitlines()[-1:] or [""]
            self.status.setText(f"<b style='color:{fmt.GOOD}'>Done.</b> {escape(last[0])}")
        else:
            self.status.setText(f"<b style='color:{fmt.BAD}'>The update failed (exit {code}).</b> "
                                "The previous simc is still running. The log below says why.")
        self.finished_ok.emit(self.ok)

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self.bar.setRange(0, 1)
            self.status.setText(f"<b style='color:{fmt.BAD}'>Couldn't start the update script.</b>")
            self.finished_ok.emit(False)
