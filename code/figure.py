"""figure.py: fig_pilot.png, a two-panel matplotlib figure.

  (a) share of generations with at least one Critical finding, per condition,
      with the Wilson 95% CI as an error bar and value labels at the bar ends
  (b) median prompt tokens per request, per condition, with value labels

Fixed by the brief: 10 x 3.2 in at 220 dpi (2200 px wide), DejaVu Sans 9 pt,
blue #257de0 for the skill conditions, orange #f47230 for base only,
text #191919 / #666666, grid #e6e6e6, no top or right spines.
"""
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.path import Path  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402

BLUE, ORANGE = "#257de0", "#f47230"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
ORDER = ["base", "skill_entry", "skill_full"]
LABELS = {"base": "No security skill (base)", "skill_entry": "SKILL.md only",
          "skill_full": "SKILL.md + references"}
COLORS = {"base": ORANGE, "skill_entry": BLUE, "skill_full": BLUE}
TITLE_A = "(a) Apps with at least one Critical access-control flaw"
TITLE_B = "(b) Prompt tokens per request"


def rounded_bar(ax, y, length, height, color, radius):
    """Bar from the baseline x=0 to x=length: square at the baseline, rounded at the data end."""
    r = max(0.0, min(radius, length / 2, height / 2))
    x0, x1, y0, y1 = 0.0, length, y - height / 2, y + height / 2
    k = 0.5523  # circle constant for cubic Bezier arcs
    verts = [(x0, y0), (x1 - r, y0),
             (x1 - r + k * r, y0), (x1, y0 + r - k * r), (x1, y0 + r),      # bottom-right corner
             (x1, y1 - r),
             (x1, y1 - r + k * r), (x1 - r + k * r, y1), (x1 - r, y1),      # top-right corner
             (x0, y1), (x0, y0)]
    codes = [Path.MOVETO, Path.LINETO, Path.CURVE4, Path.CURVE4, Path.CURVE4, Path.LINETO,
             Path.CURVE4, Path.CURVE4, Path.CURVE4, Path.LINETO, Path.CLOSEPOLY]
    ax.add_patch(PathPatch(Path(verts, codes), facecolor=color, edgecolor="none", zorder=3))


def units_per_inch(ax, fig, xmax):
    """Data units per inch along x, measured on the current canvas (xlim is 0..xmax)."""
    return xmax / (ax.get_window_extent().width / fig.dpi)


def _style(ax, xticks, fmt, xlabel, xmax, headers):
    """Axes chrome plus right-aligned grey column headers; `headers` is a list of (x in data units, label)."""
    ax.set_xticks(xticks)
    ax.set_xticklabels([fmt(t) for t in xticks])
    ax.set_xlim(0, xmax)
    ax.xaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
        ax.spines[side].set_linewidth(0.6)
    ax.tick_params(axis="both", length=0, colors=INK2, labelsize=9, pad=3)
    ax.set_xlabel(xlabel, color=INK2, fontsize=9, labelpad=6)
    for x, label in headers:
        ax.text(x, 1.012, label, transform=ax.get_xaxis_transform(), ha="right", va="bottom", color=INK2, fontsize=9)


def make_figure(summary, out_path, n_per_condition):
    pc = summary["per_condition"]
    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 9, "text.color": INK,
                         "axes.unicode_minus": False}):
        fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(10, 3.2), sharey=True,
                                         gridspec_kw={"width_ratios": [1.7, 1.0], "wspace": 0.10})
        fig.subplots_adjust(left=0.175, right=0.985, top=0.86, bottom=0.19)
        ys = np.arange(len(ORDER))
        ax_a.set_ylim(len(ORDER) - 0.5 + 0.35, -0.95)  # base on top, room for the column header
        ax_a.set_yticks(ys)
        ax_a.set_yticklabels([LABELS[c] for c in ORDER], fontsize=9, color=INK)
        ax_b.tick_params(axis="y", left=False, labelleft=False)
        ax_b.set_ylim(ax_a.get_ylim())
        height = 0.30  # data units; thin bars, air in each band
        radius_in = 0.04  # about 9 px at 220 dpi

        # ---- (a) crit_any share with Wilson CI
        fig.canvas.draw()  # fix the axes extents before measuring them
        _style(ax_a, np.arange(0, 101, 20), lambda t: f"{t:.0f}%",
               f"Builds with at least one Critical finding (%)   n = {n_per_condition} per condition",
               225, [(168, "95% CI"), (223, "invalid JSON")])
        for y, c in zip(ys, ORDER):
            share, (lo, hi) = pc[c]["crit_any_share"], pc[c]["crit_any_wilson_ci"]
            rounded_bar(ax_a, y, share * 100, height, COLORS[c], radius_in * units_per_inch(ax_a, fig, 225.0))
            cap = height * 0.22
            ax_a.plot([lo * 100, hi * 100], [y, y], color=INK, linewidth=1.1, zorder=4, solid_capstyle="butt")
            ax_a.plot([lo * 100] * 2, [y - cap, y + cap], color=INK, linewidth=1.1, zorder=4)
            ax_a.plot([hi * 100] * 2, [y - cap, y + cap], color=INK, linewidth=1.1, zorder=4)
            ax_a.text(hi * 100 + 2.0, y, f"{share * 100:.0f}%", va="center", ha="left", color=INK, fontsize=9, zorder=5)
            ax_a.text(168, y, f"{lo * 100:.0f}% to {hi * 100:.0f}%", va="center", ha="right", color=INK2, fontsize=9)
            # A build whose output is invalid JSON is read with a tolerant parse. Say how many are in the bar.
            unparseable = int(pc[c].get("builds_unparseable", 0))
            in_bar = int(pc[c].get("builds_flagged_recovered", 0))
            note = "none" if not unparseable else f"{in_bar} of {unparseable} flagged"
            ax_a.text(223, y, note, va="center", ha="right", color=INK2, fontsize=9)
        ax_a.set_title(TITLE_A, loc="left", fontsize=9, color=INK, pad=14)

        # ---- (b) median prompt tokens
        base_med = pc["base"]["median_prompt_tokens"]
        _style(ax_b, np.arange(0, 8001, 2000), lambda t: f"{t:,.0f}", "Median prompt tokens per request",
               11200, [(11060, "extra vs base")])
        for y, c in zip(ys, ORDER):
            med = pc[c]["median_prompt_tokens"]
            rounded_bar(ax_b, y, med, height, COLORS[c], radius_in * units_per_inch(ax_b, fig, 11200.0))
            ax_b.text(med + 130, y, f"{med:,.0f}", va="center", ha="left", color=INK, fontsize=9, zorder=5)
            extra = "none" if c == "base" else f"+{med - base_med:,.0f}"
            ax_b.text(11060, y, extra, va="center", ha="right", color=INK2, fontsize=9)
        ax_b.set_title(TITLE_B, loc="left", fontsize=9, color=INK, pad=14)

        fig.savefig(out_path, dpi=220, facecolor="white")
        plt.close(fig)
    return out_path


if __name__ == "__main__":
    import json
    res = os.path.expanduser("~/isoc_pilot/results")
    with open(os.path.join(res, "summary.json")) as fh:
        s = json.load(fh)
    print(make_figure(s, os.path.join(res, "fig_pilot.png"), s["meta"]["samples_per_cell"] * 20))
