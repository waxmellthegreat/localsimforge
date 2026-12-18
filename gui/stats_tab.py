"""Stats tab: settings for the secondary-stat surface."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from . import formatting as fmt

STATS = [("crit", "Crit"), ("haste", "Haste"), ("mastery", "Mastery"), ("versatility", "Versatility")]
STEPS = [(20, 21), (10, 66), (5, 231), (4, 351)]


class StatsTab(QWidget):
    changed = Signal()
    measure_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.budget: dict | None = None

        intro = QLabel(
            "Takes your total crit + haste + mastery + versatility rating from gear, holds one stat "
            "at a rating you choose, and sims every split of the rest between the other three. "
            "Your items stay equipped, so their special effects still count.", wordWrap=True)
        intro.setStyleSheet(f"color: {fmt.MUTED};")

        self.budget_label = QLabel("Load a character to measure its stats.", wordWrap=True)
        measure = QPushButton("Measure again", clicked=self.measure_requested.emit)

        self.hold = QComboBox()
        for key, label in STATS:
            self.hold.addItem(label, key)
        self.hold.setCurrentIndex(3)
        self.hold_value = QSpinBox(minimum=0, maximum=100_000, singleStep=50, suffix=" rating")
        zero = QPushButton("0", clicked=lambda: self.hold_value.setValue(0))
        mine = QPushButton("Mine", clicked=self._use_mine)
        mine.setToolTip("Your gear's current rating for this stat")
        hv = QHBoxLayout()
        hv.addWidget(self.hold_value, 1)
        hv.addWidget(zero)
        hv.addWidget(mine)

        self.step = QComboBox()
        for step, n in STEPS:
            self.step.addItem(f"{step}% steps ({n} sims)", step)
        self.step.setCurrentIndex(1)

        form = QFormLayout()
        form.addRow("Hold", self.hold)
        form.addRow("At", hv)
        form.addRow("Split the rest in", self.step)

        self.summary = QLabel("", wordWrap=True)

        top = QHBoxLayout()
        top.addWidget(self.budget_label, 1)
        top.addWidget(measure)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(intro)
        lay.addLayout(top)
        lay.addLayout(form)
        lay.addWidget(self.summary)
        lay.addStretch()

        for w in (self.hold, self.step):
            w.currentIndexChanged.connect(self._update)
        self.hold_value.valueChanged.connect(self._update)
        self._update()

    # -------------------------------------------------------------- public
    def set_budget(self, budget: dict):
        first = self.budget is None
        self.budget = budget
        r = budget["ratings"]
        parts = " · ".join(f"{label} {r[k]:,.0f}" for k, label in STATS)
        self.budget_label.setText(f"Your secondary rating from gear: {parts} = <b>{budget['total']:,.0f}</b>")
        self.budget_label.setStyleSheet("")
        self.hold_value.setMaximum(int(budget["total"]))
        if first and self.hold_value.value() == 0 and self.hold.currentData() != "versatility":
            self._use_mine()
        self._update()

    def show_error(self, msg: str):
        self.budget_label.setText(msg)
        self.budget_label.setStyleSheet(f"color: {fmt.BAD};")

    def clear(self):
        self.budget = None
        self.budget_label.setText("Load a character to measure its stats.")
        self.budget_label.setStyleSheet("")
        self._update()

    def settings(self) -> dict:
        return {"hold": self.hold.currentData(), "hold_value": self.hold_value.value(),
                "step": self.step.currentData()}

    def ready(self) -> bool:
        return self.budget is not None and self.hold_value.value() < self.budget["total"]

    # ----------------------------------------------------------- internals
    def _use_mine(self):
        if self.budget:
            self.hold_value.setValue(round(self.budget["ratings"][self.hold.currentData()]))

    def _update(self, *_):
        s = self.settings()
        name = self.hold.currentText()
        if not self.budget:
            self.summary.setText("")
        elif s["hold_value"] >= self.budget["total"]:
            self.summary.setText(f"{name} at {s['hold_value']:,} uses the whole budget; lower it.")
            self.summary.setStyleSheet(f"color: {fmt.BAD};")
        else:
            rest = self.budget["total"] - s["hold_value"]
            others = ", ".join(label for k, label in STATS if k != s["hold"])
            n = dict(STEPS)[s["step"]]
            self.summary.setText(f"{rest:,.0f} rating split between {others} in {s['step']}% steps: {n} sims.")
            self.summary.setStyleSheet(f"color: {fmt.GOOD};")
        self.changed.emit()
