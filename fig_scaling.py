#!/usr/bin/env python3
"""fig_scaling.py - figures for the scaling-arm report, drawn from scaling_results.json.

Every plotted value is read from scaling_results.json (written by analyse_scale.py).
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

H = Path.home() / "thesis"
R = json.loads((H / "scaling_results.json").read_text())
OUT = H / "fig"
OUT.mkdir(exist_ok=True)

COL = {"c0": "#EA580C", "c1": "#2563EB", "c2": "#0E9488"}
CONDS = ("c0", "c1", "c2")
plt.rcParams.update({"font.family": "serif", "font.size": 10, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": "#6B7280",
                     "axes.labelcolor": "#111827", "xtick.color": "#374151",
                     "ytick.color": "#374151", "axes.titleweight": "bold"})
W = 0.26


def grouped(ax, groups, values, labels, ylabel, title, note, ymax=None, fmt="{:.0f}"):
    """groups: x labels; values[g][c] -> number or None; labels[g][c] -> bar text."""
    for gi, g in enumerate(groups):
        for ci, c in enumerate(CONDS):
            v = values[gi].get(c)
            x = gi + (ci - 1) * W
            if v is None:
                ax.text(x, 0.02, "n/a", ha="center", va="bottom", fontsize=8, color="#6B7280",
                        transform=ax.get_xaxis_transform())
                ax.text(x, -0.02, c.upper(), ha="center", va="top", fontsize=7, color="#374151",
                        transform=ax.get_xaxis_transform())
                continue
            ax.bar(x, v, W * 0.92, color=COL[c], edgecolor="white", linewidth=1)
            ax.text(x, v, labels[gi][c], ha="center", va="bottom", fontsize=8, color="#111827")
            ax.text(x, -0.02, c.upper(), ha="center", va="top", fontsize=7, color="#374151",
                    transform=ax.get_xaxis_transform())
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(groups)
    ax.tick_params(axis="x", pad=14, length=0)
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10, loc="left")
    if ymax is not None:
        ax.set_ylim(0, ymax)
    ax.grid(axis="y", color="#E5E7EB", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_xlim(-0.6, len(groups) - 0.4)
    import textwrap
    width = int(62 * ax.get_position().width / 0.35)
    ax.text(0, -0.30, "\n".join(textwrap.wrap(note, width)), transform=ax.transAxes,
            fontsize=7.5, color="#4B5563", va="top")


def legend(fig):
    from matplotlib.patches import Patch
    names = {"c0": "C0 no memory", "c1": "C1 memory available", "c2": "C2 memory enforced"}
    fig.legend(handles=[Patch(color=COL[c], label=names[c]) for c in CONDS],
               loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.995))


# ---------------------------------------------------------------- figure 1: coordination
T = R["team_sizes"]
sizes = ["3", "4"]
groups = [f"team size {s}\n(n = {T[s]['n']})" for s in sizes]
fig, axs = plt.subplots(2, 2, figsize=(10, 8.8))
fig.subplots_adjust(hspace=0.8, wspace=0.28, top=0.9, bottom=0.17)
legend(fig)

v, l = [], []
for s in sizes:
    co = T[s]["coordination"]
    v.append({c: (None if co[c]["consulted_agents"] is None else
                  100.0 * co[c]["consulted_agents"] / co[c]["agent_slots"]) for c in CONDS})
    l.append({c: ("" if co[c]["consulted_agents"] is None else
                  f"{co[c]['consulted_agents']}/{co[c]['agent_slots']}") for c in CONDS})
grouped(axs[0, 0], groups, v, l, "agents that consulted (%)", "(a) Consultation of the shared memory",
        "Agents recorded by the protocol as having run ssmp read/status at least once, "
        "of team size x assignments. C0 has no memory.", ymax=115)

v, l = [], []
for s in sizes:
    co = T[s]["coordination"]
    v.append({c: co[c]["merge_conflicts"] for c in CONDS})
    l.append({c: f"{co[c]['merge_conflicts']}/{T[s]['n']}" for c in CONDS})
grouped(axs[0, 1], groups, v, l, "assignments with a merge conflict", "(b) Git merge conflicts",
        "From the N-way git merge in eval_n.py, not from the protocol.",
        ymax=max(T[s]["n"] for s in sizes) + 1)

v, l = [], []
for s in sizes:
    co = T[s]["coordination"]
    v.append({"c0": None, "c1": co["c1"]["replay_total"], "c2": co["c2"]["c2_refusals_total"]})
    l.append({"c0": "", "c1": str(co["c1"]["replay_total"]), "c2": str(co["c2"]["c2_refusals_total"])})
top = max(x for d in v for x in d.values() if x is not None)
grouped(axs[1, 0], groups, v, l, "commands refused by the gate", "(c) Gate refusals",
        "C2: refusals the live gate issued. C1: counterfactual, the C2 gate replayed over C1 "
        "commands using full (pre-compaction) trajectories. Different quantities; not a paired contrast.",
        ymax=top * 1.18)

v, l = [], []
for s in sizes:
    co = T[s]["coordination"]
    v.append({c: co[c]["repetition_pct"] for c in CONDS})
    l.append({c: f"{co[c]['repetition_pct']:.1f}%\n({co[c]['repeated_messages']}/{co[c]['messages']})" for c in CONDS})
top = max(x for d in v for x in d.values())
grouped(axs[1, 1], groups, v, l, "repeated messages (%)", "(d) Message repetition",
        "coopmetrics.py definition: a message >= 90% similar to an earlier message by the same "
        "agent in the same run; messages under 20 characters ignored.", ymax=top * 1.45)

fig.savefig(OUT / "scaling_coordination.png", dpi=200)
fig.savefig(OUT / "scaling_coordination.pdf")
plt.close(fig)

# ---------------------------------------------------------------- figure 2: usable merged trees
q = R["two_agent_quoted"]
rows = [("2", q["assignments"], q["usable"], "team size 2\n(frozen primary arm)")]
for s in sizes:
    rows.append((s, T[s]["n"], T[s]["usable"], f"team size {s}\n(scaling arm)"))
fig, ax = plt.subplots(figsize=(8.5, 4.8))
fig.subplots_adjust(top=0.84, bottom=0.27)
legend(fig)
v = [{c: 100.0 * u[c] / n for c in CONDS} for _, n, u, _ in rows]
l = [{c: f"{u[c]}/{n}" for c in CONDS} for _, n, u, _ in rows]
grouped(ax, [r[3] + f"\nn = {r[1]}" for r in rows], v, l, "usable merged trees (%)",
        "Usable merged trees by team size and condition",
        "Usable = not merged_tree_unusable (no merge conflict, the merged tree imports, the merged patch "
        "is non-empty). Team size 2 is quoted from the frozen primary arm (ANALYSIS_2026_09_25.txt); "
        "team sizes 3 and 4 are this collection. No test is performed at 3 or 4 (fewer than 8 assignments).",
        ymax=max(max(d.values()) for d in v) * 1.4 + 2)
ax.axvline(0.5, color="#9CA3AF", linewidth=0.8, linestyle="--")
fig.savefig(OUT / "scaling_usable_trees.png", dpi=200)
fig.savefig(OUT / "scaling_usable_trees.pdf")
plt.close(fig)
print("written:", *(str(p) for p in sorted(OUT.glob("scaling_*"))))
