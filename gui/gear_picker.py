"""Checklist of equipped / bag / vault items, grouped by slot, for Top Gear."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import formatting as fmt

GROUPS = [
    ("head", "Head"), ("neck", "Neck"), ("shoulder", "Shoulders"), ("back", "Back"),
    ("chest", "Chest"), ("wrist", "Wrists"), ("hands", "Hands"), ("waist", "Waist"),
    ("legs", "Legs"), ("feet", "Feet"), ("finger", "Rings"), ("trinket", "Trinkets"),
    ("main_hand", "Main hand"), ("off_hand", "Off hand"),
]
SLOT_TO_GROUP = {"finger1": "finger", "finger2": "finger", "trinket1": "trinket", "trinket2": "trinket"}
SOURCE = {"equipped": "Equipped", "bag": "Bags", "vault": "Vault"}
KEY_ROLE = Qt.UserRole
COL_ITEM, COL_ILVL, COL_SOURCE, COL_NOTE = range(4)


def group_of(slot: str) -> str:
    return SLOT_TO_GROUP.get(slot, slot)


class GearPicker(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        self._loaded = False
        self._items: dict[str, QTreeWidgetItem] = {}   # bag/vault key -> tree row
        self._equipped_ilvl: dict[str, list[int]] = {}

        self.hint = QLabel("Load a character on the SimC export tab first.", wordWrap=True)
        self.hint.setStyleSheet(f"color: {fmt.MUTED};")

        up = QPushButton("Select upgrades", clicked=self.select_upgrades)
        up.setToolTip("Tick bag and vault items with a higher item level than what you have equipped in that slot")
        allb = QPushButton("Select all", clicked=lambda: self._set_all(True))
        none = QPushButton("Clear", clicked=lambda: self._set_all(False))
        buttons = QHBoxLayout()
        for b in (up, allb, none):
            buttons.addWidget(b)
        buttons.addStretch()

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Item", "ilvl", "From", "Note"])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        h.setSectionResizeMode(COL_ITEM, QHeaderView.Stretch)
        for c in (COL_ILVL, COL_SOURCE, COL_NOTE):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self._on_item_changed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(buttons)
        lay.addWidget(self.hint)
        lay.addWidget(self.tree, 1)
        self.tree.setVisible(False)

    # -------------------------------------------------------------- public
    def set_character(self, parsed: dict, checked: set[str] | None = None):
        """Fill the tree from a /parse response, ticking the keys in `checked`."""
        self._loading = True
        self.tree.clear()
        self._items.clear()
        self._equipped_ilvl.clear()
        checked = checked or set()

        groups: dict[str, QTreeWidgetItem] = {}
        bold = QFont(); bold.setBold(True)
        for key, label in GROUPS:
            g = QTreeWidgetItem([label])
            g.setFont(COL_ITEM, bold)
            g.setFlags(Qt.ItemIsEnabled)
            groups[key] = g

        for it in parsed["equipped"]:
            grp = group_of(it["slot"])
            if grp not in groups:
                continue
            row = self._row(it)
            row.setFlags(Qt.ItemIsEnabled)                 # always included, can't untick
            row.setCheckState(COL_ITEM, Qt.Checked)
            row.setForeground(COL_ITEM, QBrush(QColor(fmt.MUTED)))
            groups[grp].addChild(row)
            if it.get("ilevel"):
                self._equipped_ilvl.setdefault(grp, []).append(it["ilevel"])

        for it in parsed["bags"] + parsed["vault"]:
            grp = group_of(it["slot"])
            if grp not in groups or it["key"] in self._items:
                continue
            row = self._row(it)
            if it.get("unusable"):
                row.setFlags(Qt.ItemIsEnabled)             # visible but not selectable
                row.setCheckState(COL_ITEM, Qt.Unchecked)
                grey = QBrush(QColor(fmt.MUTED))
                for c in range(4):
                    row.setForeground(c, grey)
                row.setDisabled(True)
            else:
                row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                row.setCheckState(COL_ITEM, Qt.Checked if it["key"] in checked else Qt.Unchecked)
                self._items[it["key"]] = row
            groups[grp].addChild(row)

        for key, _ in GROUPS:
            g = groups[key]
            if g.childCount() > 1 or (g.childCount() == 1 and g.child(0).data(0, KEY_ROLE + 1) != "equipped"):
                self.tree.addTopLevelItem(g)
                g.setExpanded(True)
        self._refresh_group_labels()
        self._loading = False

        has_options = bool(self._items)
        self._loaded = True
        self.tree.setVisible(True)
        self.hint.setVisible(not has_options)
        if not has_options:
            self.hint.setText("Nothing in your bags or Great Vault to compare against.")
        self.changed.emit()

    def clear(self):
        self._loaded = False
        self.tree.clear()
        self._items.clear()
        self.tree.setVisible(False)
        self.hint.setText("Load a character on the SimC export tab first.")
        self.hint.setVisible(True)
        self.changed.emit()

    def checked_keys(self) -> list[str]:
        return [k for k, row in self._items.items() if row.checkState(COL_ITEM) == Qt.Checked]

    def has_character(self) -> bool:
        return self._loaded

    def select_upgrades(self):
        """Tick items above the lowest equipped item level in their slot."""
        self._loading = True
        for key, row in self._items.items():
            grp = row.data(0, KEY_ROLE + 2)
            ilvl = row.data(0, KEY_ROLE + 3)
            equipped = self._equipped_ilvl.get(grp)
            better = bool(ilvl and equipped and ilvl > min(equipped))
            row.setCheckState(COL_ITEM, Qt.Checked if better else Qt.Unchecked)
        self._loading = False
        self._refresh_group_labels()
        self.changed.emit()

    # ------------------------------------------------------------ internals
    def _row(self, it: dict) -> QTreeWidgetItem:
        note = it.get("unusable") or ("two-handed" if it.get("two_handed") else "")
        row = QTreeWidgetItem([it.get("name") or f"item {it.get('item_id')}",
                               str(it.get("ilevel") or ""), SOURCE.get(it["source"], it["source"]), note])
        row.setData(0, KEY_ROLE, it["key"])
        row.setData(0, KEY_ROLE + 1, it["source"])
        row.setData(0, KEY_ROLE + 2, group_of(it["slot"]))
        row.setData(0, KEY_ROLE + 3, it.get("ilevel"))
        row.setTextAlignment(COL_ILVL, Qt.AlignRight | Qt.AlignVCenter)
        if it.get("unusable"):
            row.setToolTip(COL_ITEM, f"Can't be used: {it['unusable']}")
        return row

    def _set_all(self, on: bool):
        self._loading = True
        for row in self._items.values():
            row.setCheckState(COL_ITEM, Qt.Checked if on else Qt.Unchecked)
        self._loading = False
        self._refresh_group_labels()
        self.changed.emit()

    def _refresh_group_labels(self):
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            label = g.text(COL_ITEM).split("  ·")[0]
            n = sum(1 for j in range(g.childCount())
                    if g.child(j).data(0, KEY_ROLE + 1) != "equipped"
                    and g.child(j).checkState(COL_ITEM) == Qt.Checked)
            g.setText(COL_ITEM, f"{label}  · {n} selected" if n else label)

    def _on_item_changed(self, item, column):
        if self._loading or column != COL_ITEM:
            return
        self._loading = True
        self._refresh_group_labels()
        self._loading = False
        self.changed.emit()
