"""Run blocking functions on Qt's thread pool and report back through signals."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, Signal


class TaskSignals(QObject):
    progress = Signal(object)
    result = Signal(object)
    error = Signal(str)
    done = Signal()


class Task(QRunnable):
    """Calls fn(*args, progress=emit, **kwargs) on a worker thread if fn accepts
    `progress`; otherwise fn(*args, **kwargs). Signals arrive on the UI thread."""

    def __init__(self, fn, *args, with_progress: bool = False, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.with_progress = with_progress
        self.signals = TaskSignals()
        self.cancelled = False

    def run(self):
        try:
            if self.with_progress:
                self.kwargs["on_progress"] = lambda d: self._emit(self.signals.progress, d)
                self.kwargs["should_stop"] = lambda: self.cancelled
            out = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # noqa: BLE001 - everything is shown to the user
            msg = str(e) or e.__class__.__name__
            if not getattr(e, "__module__", "").startswith("gui"):
                msg += "\n\n" + traceback.format_exc(limit=3)
            self._emit(self.signals.error, msg)
        else:
            self._emit(self.signals.result, out)
        finally:
            self._emit(self.signals.done)

    @staticmethod
    def _emit(signal, *args):
        try:
            signal.emit(*args)
        except RuntimeError:
            pass   # the window closed while we were working; nobody is listening
