"""Regenerate the report figures from results/runs.csv and results/execution_plans (no database needed)."""
import json
import logging
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import FancyBboxPatch

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
RES = Path("results")
OUT = Path("figures")
OUT.mkdir(exist_ok=True)
BLUE, ORANGE, INK, GRID = "#257de0", "#f47230", "#191919", "#e6e6e6"
plt.rcParams.update({"font.family": ["Liberation Serif", "Times New Roman", "DejaVu Serif"],
                     "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
                     "legend.fontsize": 7, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": INK, "axes.linewidth": 0.7})
W = 3.5  # IEEE column width (inches)
runs = pd.read_csv(RES / "runs.csv")
STY = {("postgresql", "early"): ("PostgreSQL early", BLUE, "o", "-"),
       ("postgresql", "late"): ("PostgreSQL late", BLUE, "s", "--"),
       ("neo4j", "early"): ("Neo4j early", ORANGE, "^", "-"),
       ("neo4j", "late"): ("Neo4j late", ORANGE, "D", "--")}
ORDER = list(STY)


def case_means():
    return runs.groupby(["size", "depth", "window_minutes", "seed_account", "engine", "method"]).latency_ms.mean().reset_index()


# Fig. 1 - methodology flow -------------------------------------------------
def fig1():
    fig, ax = plt.subplots(figsize=(W, 4.1)); ax.set_xlim(0, 10); ax.set_ylim(0, 13.2); ax.axis("off")

    def box(x, y, w, h, text, fc="#f3f6fb"):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.18", fc=fc, ec=INK, lw=0.7))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=7)

    def arrow(x1, y1, x2, y2):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="-|>", lw=0.8, color=INK, shrinkA=0, shrinkB=0))

    box(1.2, 11.6, 7.6, 1.3, "1. Objectives, research questions and\nliterature review of 20 sources")
    box(1.2, 9.6, 7.6, 1.4, "2. Seeded synthetic transfers (seed 2102)\nN = 10,000 / 50,000 / 100,000")
    box(0.1, 6.9, 4.5, 2.0, "3a. PostgreSQL 16\nCOPY load, constraints,\nB-tree (src, ts),\nrecursive CTE")
    box(5.4, 6.9, 4.5, 2.0, "3b. Neo4j 5 Community\nUNWIND load, unique\nconstraints, Cypher\nfixed-length patterns")
    box(1.2, 4.9, 7.6, 1.3, "4. Late vs early time-window filter\n(4 variants, 1-3 hops, 2 windows, 5 origins)")
    box(1.2, 2.9, 7.6, 1.4, "5. Python oracle check, 1 warm-up + 10 timed\nruns, shuffled order (3,600 timings)")
    box(1.2, 0.5, 7.6, 1.5, "6. Latency, CIs, execution plans;\nseparate integrity and access-control tests", fc="#fdf1ea")
    arrow(5, 11.6, 5, 11.0); arrow(3.0, 9.6, 2.4, 8.9); arrow(7.0, 9.6, 7.6, 8.9)
    arrow(2.4, 6.9, 3.4, 6.2); arrow(7.6, 6.9, 6.6, 6.2); arrow(5, 4.9, 5, 4.3); arrow(5, 2.9, 5, 2.0)
    fig.savefig(OUT / "fig1_method_flow.png", dpi=300, bbox_inches="tight"); plt.close(fig)


# Fig. 2 - pooled mean latency with 95% CI ------------------------------------
def fig2():
    # Error bars come from results/confidence_intervals.csv (origin-cluster bootstrap); run analysis_stats.py first.
    ci = pd.read_csv(RES / "confidence_intervals.csv").set_index("quantity")
    key = {("postgresql", "early"): "PG early", ("postgresql", "late"): "PG late",
           ("neo4j", "early"): "Neo4j early", ("neo4j", "late"): "Neo4j late"}
    fig, ax = plt.subplots(figsize=(W, 2.3))
    labels, means, lo, hi = [], [], [], []
    for k in ORDER:
        r = ci.loc[f"mean latency, {key[k]} (ms)"]
        means.append(r.estimate); lo.append(r.estimate - r.ci95_low); hi.append(r.ci95_high - r.estimate)
        labels.append(STY[k][0].replace(" ", "\n"))
    for i, k in enumerate(ORDER):
        ax.bar(i, means[i], width=0.62, color=STY[k][1], hatch="" if k[1] == "early" else "///", edgecolor="white" if k[1] == "early" else INK, lw=0.6)
        ax.text(i, means[i] + hi[i] + 0.12, f"{means[i]:.3f}", ha="center", fontsize=7)
    ax.errorbar(range(4), means, yerr=[lo, hi], fmt="none", ecolor=INK, capsize=2.5, lw=0.8)
    ax.set_xticks(range(4)); ax.set_xticklabels(labels); ax.set_ylabel("Mean latency (ms)"); ax.set_ylim(0, 6.9)
    ax.yaxis.grid(True, color=GRID, lw=0.6); ax.set_axisbelow(True)
    fig.tight_layout(); fig.savefig(OUT / "fig2_overall.png", dpi=300); plt.close(fig)


# Fig. 3 - latency vs scale ---------------------------------------------------
def fig3():
    fig, ax = plt.subplots(figsize=(W, 2.4))
    g = runs.groupby(["size", "engine", "method"]).latency_ms.mean().reset_index()
    for k in ORDER:
        s = g[(g.engine == k[0]) & (g.method == k[1])]
        ax.plot(s["size"] / 1000, s.latency_ms, color=STY[k][1], marker=STY[k][2], ls=STY[k][3], lw=1.3, ms=4.5, label=STY[k][0])
    ax.set_xticks([10, 50, 100]); ax.set_xlabel("Transfers (thousands)"); ax.set_ylabel("Mean latency (ms)"); ax.set_ylim(0, 8)
    ax.yaxis.grid(True, color=GRID, lw=0.6); ax.set_axisbelow(True); ax.legend(frameon=False, loc="upper left")
    fig.tight_layout(); fig.savefig(OUT / "fig3_scale.png", dpi=300); plt.close(fig)


# Fig. 4 - depth and window ---------------------------------------------------
def fig4():
    fig, ax = plt.subplots(figsize=(W, 2.6))
    g = runs.groupby(["depth", "window_minutes", "engine", "method"]).latency_ms.mean()
    cfg = [(d, w) for d in (1, 2, 3) for w in (1440, 10080)]
    bw = 0.2
    for j, k in enumerate(ORDER):
        vals = [g[(d, w, k[0], k[1])] for d, w in cfg]
        ax.bar(np.arange(6) + (j - 1.5) * bw, vals, width=bw - 0.02, color=STY[k][1], hatch="" if k[1] == "early" else "///", edgecolor="white" if k[1] == "early" else INK, lw=0.5, label=STY[k][0])
    ax.set_yscale("log"); ax.set_ylim(0.2, 20); ax.set_yticks([0.3, 1, 3, 10]); ax.set_yticklabels(["0.3", "1", "3", "10"])
    ax.set_xticks(range(6)); ax.set_xticklabels([f"{d} hop\n{1 if w == 1440 else 7} d" for d, w in cfg])
    ax.set_ylabel("Mean latency (ms, log scale)"); ax.yaxis.grid(True, color=GRID, lw=0.6); ax.set_axisbelow(True)
    ax.legend(frameon=False, ncol=2, loc="upper left")
    fig.tight_layout(); fig.savefig(OUT / "fig4_depth_window.png", dpi=300); plt.close(fig)


# Fig. 5 - execution-plan work -------------------------------------------------
def fig5():
    P = RES / "execution_plans"

    def pg(name):
        p = json.loads((P / f"postgresql_{name}.json").read_text())["plan"][0]
        def walk(n):
            yield n
            for c in n.get("Plans", []): yield from walk(c)
        ru = next(n for n in walk(p["Plan"]) if n["Node Type"] == "Recursive Union")
        return ru["Actual Rows"], p["Execution Time"]

    def neo(name):
        plan = json.loads((P / f"neo4j_{name}.json").read_text())["plan"]
        hits, third = 0, None
        def walk(n):
            nonlocal hits, third
            hits += n["args"].get("DbHits", 0)
            if n["operatorType"].startswith("Expand") and "r3" in str(n["args"].get("Details", "")): third = n["args"]["Rows"]
            for c in n.get("children", []): walk(c)
        walk(plan); return third, hits

    (pl, pe), (nl, ne_) = (pg("late"), pg("early")), (neo("late"), neo("early"))
    items = [("PostgreSQL\nrecursive rows", pl[0], pe[0], BLUE), ("Neo4j third-hop\nexpansion rows", nl[0], ne_[0], ORANGE), ("Neo4j summed\nDB hits", nl[1], ne_[1], ORANGE)]
    fig, ax = plt.subplots(figsize=(W, 2.3))
    for i, (lab, late, early, c) in enumerate(items):
        ax.bar(i - 0.17, late, 0.32, color=c, hatch="///", edgecolor=INK, lw=0.5, label="Late" if i == 0 else None)
        ax.bar(i + 0.17, early, 0.32, color=c, edgecolor="white", lw=0.5, label="Early" if i == 0 else None)
        ax.text(i - 0.17, late * 1.15, f"{late:,}", ha="center", fontsize=6.5); ax.text(i + 0.17, early * 1.15, f"{early:,}", ha="center", fontsize=6.5)
    ax.set_yscale("log"); ax.set_ylim(100, 700000); ax.set_xticks(range(3)); ax.set_xticklabels([i[0] for i in items])
    ax.set_ylabel("Count (log scale)"); ax.yaxis.grid(True, color=GRID, lw=0.6); ax.set_axisbelow(True)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, fc="#bbbbbb", hatch="///", ec=INK, lw=0.5), plt.Rectangle((0, 0), 1, 1, fc="#bbbbbb", ec="white")], labels=["Late", "Early"], frameon=False, loc="upper center", ncol=2)
    fig.tight_layout(); fig.savefig(OUT / "fig5_plan_work.png", dpi=300); plt.close(fig)
    print("plan values", pl, pe, nl, ne_)


if __name__ == "__main__":
    fig1(); fig2(); fig3(); fig4(); fig5(); print("saved", sorted(p.name for p in OUT.iterdir()))
