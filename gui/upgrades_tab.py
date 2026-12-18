"""Upgrades tab: pick current-season bosses and an item level for the droptimizer."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSpinBox, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import formatting as fmt

ENC_ROLE = Qt.UserRole


class UpgradesTab(QWidget):
    changed = Signal()
    reload_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        self._loaded = False

        self.info = QLabel("Loot tables not loaded yet.", wordWrap=True)
        self.info.setStyleSheet(f"color: {fmt.MUTED};")
        reload_btn = QPushButton("Reload loot tables", clicked=self.reload_requested.emit)
        reload_btn.setToolTip("Fetch the current season's loot again from the Blizzard API")
        top = QHBoxLayout()
        top.addWidget(self.info, 1)
        top.addWidget(reload_btn)

        self.preset = QComboBox()
        self.ilevel = QSpinBox(minimum=100, maximum=1000, value=318)
        self.ilevel.setToolTip("Every drop is simmed at this item level")
        self.preset.currentIndexChanged.connect(self._preset_chosen)
        self.ilevel.valueChanged.connect(self._ilevel_edited)
        ilvl_row = QHBoxLayout()
        ilvl_row.addWidget(QLabel("Item level"))
        ilvl_row.addWidget(self.preset, 1)
        ilvl_row.addWidget(self.ilevel)

        self.catalyst = QCheckBox("Also sim catalyzed versions (your tier set)")
        self.catalyst.setToolTip("Drops for head, shoulders, chest, hands and legs are also simmed as your "
                                 "class's tier piece with the drop's stats, the way the Catalyst converts them")
        self.catalyst.toggled.connect(lambda _: self.changed.emit())

        all_btn = QPushButton("All raid bosses", clicked=lambda: self._select(kind="raid"))
        dung_btn = QPushButton("All dungeons", clicked=lambda: self._select(kind="dungeon"))
        none_btn = QPushButton("Clear", clicked=lambda: self._select(kind=None))
        sel_row = QHBoxLayout()
        for b in (all_btn, dung_btn, none_btn):
            sel_row.addWidget(b)
        sel_row.addStretch()

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Boss", "Drops"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self._on_item_changed)

        self.preview = QLabel("", wordWrap=True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addLayout(ilvl_row)
        lay.addWidget(self.catalyst)
        lay.addLayout(sel_row)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.preview)

    # ---------------------------------------------------------------- public
    def set_sources(self, data: dict, checked: set[int] | None = None, ilevel: int | None = None):
        self._loading = True
        self.tree.clear()
        bold = QFont(); bold.setBold(True)
        for kind, label in (("raid", "Raid"), ("dungeon", "Mythic+ dungeons")):
            sources = [s for s in data["sources"] if s["kind"] == kind]
            if not sources:
                continue
            for s in sources:
                inst = QTreeWidgetItem([f"{s['name']}", ""])
                inst.setFont(0, bold)
                inst.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
                inst.setData(0, ENC_ROLE + 1, kind)
                inst.setToolTip(0, label)
                for enc in s["encounters"]:
                    row = QTreeWidgetItem([enc["name"], str(len(enc["items"]))])
                    row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    row.setData(0, ENC_ROLE, enc["id"])
                    default = kind == "raid" if checked is None else enc["id"] in checked
                    row.setCheckState(0, Qt.Checked if default else Qt.Unchecked)
                    inst.addChild(row)
                self.tree.addTopLevelItem(inst)
                inst.setExpanded(kind == "raid")

        self.preset.blockSignals(True)
        self.preset.clear()
        for p in data.get("item_levels", []):
            self.preset.addItem(f"{p['label']} ({p['ilevel']})", p["ilevel"])
        self.preset.addItem("Custom", None)
        self.preset.blockSignals(False)
        self.ilevel.setValue(ilevel or data.get("default_item_level") or self.ilevel.value())
        self._sync_preset()

        msg = f"{data.get('season') or 'Current season'} · loot from the Blizzard API"
        if data.get("missing"):
            msg += f" · not found in the journal: {', '.join(data['missing'])}"
        self.info.setText(msg)
        self.info.setStyleSheet(f"color: {fmt.MUTED};")
        self._loaded = True
        self._loading = False
        self.changed.emit()

    def show_error(self, message: str):
        self.info.setText(message)
        self.info.setStyleSheet(f"color: {fmt.BAD};")

    def loaded(self) -> bool:
        return self._loaded

    def encounter_ids(self) -> list[int]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            inst = self.tree.topLevelItem(i)
            for j in range(inst.childCount()):
                row = inst.child(j)
                if row.checkState(0) == Qt.Checked:
                    out.append(row.data(0, ENC_ROLE))
        return out

    def item_level(self) -> int:
        return self.ilevel.value()

    # -------------------------------------------------------------- internals
    def _select(self, kind):
        self._loading = True
        for i in range(self.tree.topLevelItemCount()):
            inst = self.tree.topLevelItem(i)
            on = kind is not None and inst.data(0, ENC_ROLE + 1) == kind
            for j in range(inst.childCount()):
                inst.child(j).setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self._loading = False
        self.changed.emit()

    def _preset_chosen(self, idx):
        value = self.preset.itemData(idx)
        if value:
            self.ilevel.blockSignals(True)
            self.ilevel.setValue(value)
            self.ilevel.blockSignals(False)
            self.changed.emit()

    def _ilevel_edited(self, _):
        self._sync_preset()
        self.changed.emit()

    def _sync_preset(self):
        idx = self.preset.findData(self.ilevel.value())
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(idx if idx >= 0 else self.preset.count() - 1)
        self.preset.blockSignals(False)

    def _on_item_changed(self, item, column):
        if not self._loading and column == 0:
            self.changed.emit()
