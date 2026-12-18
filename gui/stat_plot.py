"""Stat surface plot: a ternary DPS heatmap (or 3D surface) with hover readouts."""
from __future__ import annotations

import math

import matplotlib
import matplotlib.ticker
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.tri import Triangulation
from PySide6.QtWidgets import QApplication, QButtonGroup, QHBoxLayout, QLabel, QRadioButton, QVBoxLayout, QWidget

# Sequential blue ramp (one hue, light -> dark): low DPS recedes toward the surface.
RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
        "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]
LIGHT = {"surface": "#ffffff", "text": "#191919", "muted": "#666666", "grid": "#d9d9d9"}
DARK = {"surface": "#191919", "text": "#efefef", "muted": "#9c9c9c", "grid": "#3a3a3a"}
NAMES = {"crit": "Crit", "haste": "Haste", "mastery": "Mastery", "versatility": "Vers"}
H = math.sqrt(3) / 2


def _is_dark() -> bool:
    app = QApplication.instance()
    return bool(app) and app.palette().window().color().lightness() < 128


def tern_xy(a: float, b: float, c: float) -> tuple[float, float]:
    """Fractions of the three free stats -> point in a triangle with corners
    free[0] bottom-left (0,0), free[1] bottom-right (1,0), free[2] top (0.5, h)."""
    return b + c / 2, c * H


class StatPlot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result: dict | None = None
        self.fig = Figure(figsize=(7, 6), layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.mpl_connect("motion_notify_event", self._on_move)

        self.tri_btn = QRadioButton("Triangle", checked=True)
        self.surf_btn = QRadioButton("3D surface")
        group = QButtonGroup(self)
        for b in (self.tri_btn, self.surf_btn):
            group.addButton(b)
            b.toggled.connect(lambda on: on and self.draw())
        self.readout = QLabel("Run a stat surface to see it here. Hover the triangle for the numbers.")
        self.readout.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.tri_btn)
        top.addWidget(self.surf_btn)
        top.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.readout)

    # ---------------------------------------------------------------- public
    def set_result(self, result: dict):
        self.result = result
        self.draw()

    def draw(self):
        r = self.result
        if not r:
            return
        theme = DARK if _is_dark() else LIGHT
        ramp = RAMP if theme is LIGHT else list(reversed(RAMP))
        cmap = LinearSegmentedColormap.from_list("seq", ramp)
        self.fig.clear()
        self.fig.set_facecolor(theme["surface"])
        if self.tri_btn.isChecked():
            self._draw_triangle(r, theme, cmap)
        else:
            self._draw_surface(r, theme, cmap)
        self.canvas.draw_idle()

    # ------------------------------------------------------------- internals
    def _xy(self, r, p):
        f = r["free"]
        return tern_xy(*(p["pct"][s] / 100 for s in f))

    def _title(self, r):
        held = f"{NAMES[r['hold']]} held at {r['hold_value']:,} rating"
        return f"DPS by secondary split\n{held} · budget {r['budget']['total']:,.0f} rating"

    def _draw_triangle(self, r, theme, cmap):
        pts = r["points"]
        f = r["free"]
        ax = self.fig.add_subplot()
        ax.set_facecolor(theme["surface"])
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_xlim(-0.28, 1.28)
        ax.set_ylim(-0.14, H + 0.12)
        xs, ys = zip(*(self._xy(r, p) for p in pts))
        dps = [p["dps"] for p in pts]
        tri = Triangulation(xs, ys)
        cf = ax.tricontourf(tri, dps, levels=12, cmap=cmap)
        # faint 20% guide lines parallel to each edge
        for k in range(1, 5):
            t = k / 5
            for a, b in ((tern_xy(t, 1 - t, 0), tern_xy(t, 0, 1 - t)),
                         (tern_xy(1 - t, t, 0), tern_xy(0, t, 1 - t)),
                         (tern_xy(1 - t, 0, t), tern_xy(0, 1 - t, t))):
                ax.plot([a[0], b[0]], [a[1], b[1]], color=theme["surface"], lw=0.8, alpha=0.6)
        ax.plot([0, 1, 0.5, 0], [0, 0, H, 0], color=theme["muted"], lw=1)
        style = dict(color=theme["text"], fontsize=9)
        ax.text(-0.02, -0.04, f"100% {NAMES[f[0]]}", ha="right", va="top", **style)
        ax.text(1.02, -0.04, f"100% {NAMES[f[1]]}", ha="left", va="top", **style)
        ax.text(0.5, H + 0.03, f"100% {NAMES[f[2]]}", ha="center", va="bottom", **style)

        best = max(pts, key=lambda p: p["dps"])
        bx, by = self._xy(r, best)
        ax.plot(bx, by, marker="o", ms=10, mfc=theme["text"], mec=theme["surface"], mew=2, zorder=5)
        ax.annotate(f"Best {best['delta_pct']:+.1f}%", (bx, by), xytext=(10, 6), textcoords="offset points",
                    color=theme["text"], fontsize=9, zorder=6,
                    bbox=dict(boxstyle="round,pad=0.2", fc=theme["surface"], ec="none", alpha=0.85))
        cur = r["current_split"]
        cx, cy = tern_xy(*(cur[s] / 100 for s in f))
        ax.plot(cx, cy, marker="o", ms=10, mfc="none", mec=theme["text"], mew=2, zorder=5)
        ax.annotate("Your split", (cx, cy), xytext=(10, -14), textcoords="offset points",
                    color=theme["text"], fontsize=9, zorder=6,
                    bbox=dict(boxstyle="round,pad=0.2", fc=theme["surface"], ec="none", alpha=0.85))

        cb = self.fig.colorbar(cf, ax=ax, shrink=0.7, pad=0.02)
        cb.set_label("DPS", color=theme["muted"], fontsize=9)
        cb.ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        cb.ax.tick_params(colors=theme["muted"], labelsize=8)
        cb.outline.set_visible(False)
        self.fig.suptitle(self._title(r), color=theme["text"], fontsize=10)
        self._tri_points = [(x, y, p) for x, y, p in zip(xs, ys, pts)]
        self._tri_ax = ax
        err = max(p["dps_error"] or 0 for p in pts if p.get("precise")) if any(p.get("precise") for p in pts) else 0
        self.readout.setText(
            f"Best: {self._split_text(r, best)} → {best['dps']:,.0f} DPS ({best['delta_pct']:+.2f}% vs your gear). "
            f"Ring = your gear's split. Differences under about ±{err:,.0f} DPS are noise.")

    def _draw_surface(self, r, theme, cmap):
        pts = r["points"]
        f = r["free"]
        ax = self.fig.add_subplot(projection="3d")
        ax.set_box_aspect(None, zoom=0.82)     # leave room for the axis labels
        ax.set_facecolor(theme["surface"])
        x = [p["pct"][f[0]] for p in pts]
        y = [p["pct"][f[1]] for p in pts]
        z = [p["dps"] for p in pts]
        ax.plot_trisurf(x, y, z, cmap=cmap, linewidth=0.2, edgecolor=theme["surface"], antialiased=True)
        ax.set_xlabel(f"{NAMES[f[0]]} %", color=theme["text"], labelpad=6)
        ax.set_ylabel(f"{NAMES[f[1]]} %", color=theme["text"], labelpad=6)
        ax.set_zlabel("DPS", color=theme["text"], labelpad=14)
        ax.zaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.set_pane_color((0, 0, 0, 0))
            axis._axinfo["grid"]["color"] = theme["grid"]
        ax.tick_params(colors=theme["muted"], labelsize=8)
        held = f"{NAMES[r['hold']]} held at {r['hold_value']:,} rating"
        self.fig.suptitle(f"DPS by secondary split · {held}\n"
                          f"{NAMES[f[2]]} % = 100 − {NAMES[f[0]]} % − {NAMES[f[1]]} %",
                          color=theme["text"], fontsize=10)
        self._tri_points = []
        self.readout.setText(f"Budget {r['budget']['total']:,.0f} rating split between {NAMES[f[0]]}, "
                             f"{NAMES[f[1]]} and {NAMES[f[2]]}; {NAMES[f[2]]} is whatever the other two leave. "
                             "Drag to rotate.")

    def _split_text(self, r, p):
        return " · ".join(f"{NAMES[s]} {p['pct'][s]}%" for s in r["free"])

    def _on_move(self, event):
        if not self.result or not getattr(self, "_tri_points", None) or event.inaxes is not getattr(self, "_tri_ax", None):
            return
        if event.xdata is None:
            return
        x, y, p = min(self._tri_points, key=lambda t: (t[0] - event.xdata) ** 2 + (t[1] - event.ydata) ** 2)
        if (x - event.xdata) ** 2 + (y - event.ydata) ** 2 > 0.004:
            return
        r = self.result
        ratings = " · ".join(f"{NAMES[s]} {p['ratings'][s]:,}" for s in r["free"])
        sp = p.get("stat_pct") or {}
        pct = " · ".join(f"{NAMES[s]} {sp[s]:.1f}%" for s in ("crit", "haste", "mastery", "versatility") if s in sp)
        approx = "" if p.get("precise") else " (rough)"
        self.readout.setText(
            f"{self._split_text(r, p)} → {p['dps']:,.0f} DPS{approx} ({p['delta_pct']:+.2f}%, ±{p['dps_error']:,.0f})\n"
            f"Rating: {ratings}   ·   In-game: {pct}")
