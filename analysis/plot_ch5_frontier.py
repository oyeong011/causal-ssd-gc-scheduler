#!/usr/bin/env python3
"""Chapter 5 required figure: the p99-WAF frontier, all five alphas.

Separate from analyze_ch5_frontier.py so the frozen analysis script's hash stays
valid; this file only draws what that script computed.
"""
import csv, os, statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "results/private/ch5/raw/ch5_runs.csv")
OUT = os.path.join(ROOT, "figures/private/ch5")
PANELS = [("bursty_write", ["0", "0.25", "0.5", "0.75", "1.0"]),
          ("rand_write", ["0", "0.5", "1.0"])]


def pareto(pts):
    """Nondominated set, minimising both axes. Showing every alpha is honest;
    drawing a frontier line through every alpha is not -- a dominated point is
    worse on BOTH objectives and must not sit on the curve."""
    keep = []
    for a, (x, y) in pts.items():
        if not any(b != a and pts[b][0] <= x and pts[b][1] <= y and pts[b] != (x, y)
                   for b in pts):
            keep.append(a)
    return keep
SEEDS = [str(s) for s in range(10)]

d = {(r["workload"], r["seed"], r["alpha"]): r for r in csv.DictReader(open(RAW))}
os.makedirs(OUT, exist_ok=True)
fig, axes = plt.subplots(1, 2, figsize=(12, 5))

for ax, (wl, alphas) in zip(axes, PANELS):
    pts, means = {}, {}
    for a in alphas:
        p99 = [float(d[(wl, s, a)]["p99_latency_ns"]) / 1e9 for s in SEEDS]
        waf = [float(d[(wl, s, a)]["waf"]) for s in SEEDS]
        base = a == "0"
        ax.scatter(waf, p99, s=14, alpha=0.30,
                   color="black" if base else None, zorder=2)
        mx, my = statistics.mean(waf), statistics.mean(p99)
        sx, sy = statistics.pstdev(waf), statistics.pstdev(p99)
        ax.errorbar(mx, my, xerr=sx, yerr=sy, fmt="o", ms=11, capsize=4, lw=1.6,
                    color="black" if base else None, zorder=3,
                    label=f"α={a}" + (" (baseline ≡ corrected queue_aware)" if base else ""))
        ax.annotate(f"α={a}", (mx, my), textcoords="offset points", xytext=(9, 7), fontsize=9)
        pts[a] = (mx, my); means[a] = (mx, my)
    # An alpha that collapsed onto the baseline plots underneath it and would
    # otherwise read as a missing point rather than as the finding it is.
    for a in alphas[1:]:
        if pts[a] == pts[alphas[0]]:
            ax.annotate(f"α={a} coincides exactly with α=0\n(gate never opens: Q stays saturated)",
                        pts[a], textcoords="offset points", xytext=(14, -30), fontsize=8.5,
                        arrowprops=dict(arrowstyle="->", lw=0.8))
    front = pareto({a: (v[0], v[1]) for a, v in means.items()})
    order = sorted(front, key=lambda a: means[a][0])
    ax.plot([means[a][0] for a in order], [means[a][1] for a in order],
            "--", lw=1.2, color="0.45", zorder=1, label="Pareto frontier (nondominated)")
    for a in alphas:
        if a not in front:
            ax.annotate("DOMINATED", (means[a][0], means[a][1]),
                        textcoords="offset points", xytext=(0, -34), fontsize=9,
                        ha="center", color="#a33a2a", fontweight="bold")
    ax.set_xlabel("WAF  (cost →)   ·   lower-left is better")
    ax.set_ylabel("p99 latency (s)  (benefit ↓)")
    ax.set_title(f"{wl}, OP 14%, 10 seeds", fontsize=11)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8, loc="best")

fig.suptitle(
    "Pressure-Gated GC: full α sweep and Pareto frontier — lower-left is better\n"
    "10 paired seeds per α · small points = per-seed runs, large point = mean ±1σ · "
    "all α shown, dominated points labelled\n"
    "p99 = end-to-end latency on a preregistered OVERLOAD trace: 2,500 req/s offered vs "
    "~1,600–1,730 req/s completed,\nso it is dominated by queue backlog and post-arrival "
    "drain, not by NAND service time (device service = 0.6 ms)",
    fontsize=9.5)
fig.tight_layout(rect=[0, 0, 1, 0.90])
path = os.path.join(OUT, "ch5_p99_waf_frontier.png")
fig.savefig(path, dpi=150)
print("wrote", path)
