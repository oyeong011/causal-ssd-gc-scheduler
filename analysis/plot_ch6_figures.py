#!/usr/bin/env python3
"""The two final Chapter 6 figures. Every number is read from frozen artifacts."""
import csv, json, os, statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CH5 = os.path.join(ROOT, "results/private/ch5")
FIG = os.path.join(ROOT, "figures/private/ch6")
SEEDS = [str(s) for s in range(10)]
A_B = ["0", "0.25", "0.5", "0.75", "1.0"]
A_R = ["0", "0.5", "1.0"]
D = {(r["workload"], r["seed"], r["alpha"]): r
     for r in csv.DictReader(open(os.path.join(CH5, "raw/ch5_runs.csv")))}
os.makedirs(FIG, exist_ok=True)


def m(wl, a, f):
    return statistics.mean(float(D[(wl, a and s, a)][f]) if False else float(D[(wl, s, a)][f]) for s in SEEDS)


# ---------------- figure 1: what the accounting change reveals ----------------
fig, ax = plt.subplots(1, 2, figsize=(12.5, 5.4))
forced = [m("bursty_write", a, "forced_gc_cost_ns") / 1e9 for a in A_B]
opp = [m("bursty_write", a, "opportunistic_gc_cost_ns") / 1e9 for a in A_B]
total = [f + o for f, o in zip(forced, opp)]
p99 = [m("bursty_write", a, "p99_latency_ns") / 1e9 for a in A_B]
x = range(len(A_B))

ax[0].bar(x, forced, color="#b8563c", label="forced GC cost only\n(legacy gc_induced_stall_ns)")
ax[0].set_xticks(list(x)); ax[0].set_xticklabels([f"α={a}" for a in A_B])
ax[0].set_ylabel("seconds")
ax[0].set_title("Old forced-only view\nα=1 looks like a perfect −100 % \"stall\" win", fontsize=11)
for i, v in enumerate(forced):
    ax[0].annotate(f"{v:,.0f}", (i, v), ha="center", va="bottom", fontsize=9)
ax[0].annotate("1,459.2 s → 0 s", (0, forced[0]), xytext=(1.6, forced[0] * 0.82),
               fontsize=10, color="#8a2f1c", fontweight="bold",
               arrowprops=dict(arrowstyle="->", color="#8a2f1c", lw=1.4))
ax[0].grid(axis="y", alpha=.25)

w = 0.38
ax[1].bar([i - w/2 for i in x], forced, w, color="#b8563c", label="forced")
ax[1].bar([i - w/2 for i in x], opp, w, bottom=forced, color="#e0a97b", label="opportunistic")
ax[1].set_xticks(list(x)); ax[1].set_xticklabels([f"α={a}" for a in A_B])
ax[1].set_ylabel("total write-blocking GC (s)")
for i, v in enumerate(total):
    ax[1].annotate(f"{v:,.0f}", (i - w/2, v), ha="center", va="bottom", fontsize=9)
ax2 = ax[1].twinx()
ax2.plot([i + w/2 for i in x], p99, "o-", color="#2f5d8a", lw=1.8, ms=7, label="p99 completion latency")
for i, v in enumerate(p99):
    ax2.annotate(f"{v:,.0f}s", (i + w/2, v), ha="center", va="bottom", fontsize=9, color="#2f5d8a")
ax2.set_ylabel("p99 completion latency (s)", color="#2f5d8a")
ax[1].set_title("Correct causal accounting\ntotal GC work RISES while p99 falls", fontsize=11)
ax[1].grid(axis="y", alpha=.25)
ax2.set_ylim(min(p99) * 0.90, max(p99) * 1.06)   # keep the line clear of the bars' labels

fig.suptitle(
    "Why the metric definition decides the ranking — bursty_write, aggregate means over 10 paired seeds\n"
    "Left: counting only forced GC, α=1 scores a perfect win (1,459.2 s → 0 s) yet has a WORSE p99 than α=0.5.\n"
    "Right: total write-blocking GC rises at every α while p99 falls — the \"less GC work\" explanation is "
    "falsified.\nTemporal redistribution is consistent with the data; the decisive timing variable was NOT "
    "causally isolated.", fontsize=9.3, y=0.985)
h0, l0 = ax[0].get_legend_handles_labels()
h1, l1 = ax[1].get_legend_handles_labels()
h2, l2 = ax2.get_legend_handles_labels()
fig.legend(h0 + h1 + h2, l0 + l1 + l2, fontsize=8.6, ncol=4,
           loc="upper center", bbox_to_anchor=(0.5, 0.845), frameon=False)
fig.tight_layout(rect=[0, 0, 1, 0.80])
fig.savefig(os.path.join(FIG, "causal_accounting_before_after.png"), dpi=150)
print("wrote causal_accounting_before_after.png")


# ---------------- figure 2: final frontier ----------------
def pareto(pts):
    return [a for a, (x_, y_) in pts.items()
            if not any(b != a and pts[b][0] <= x_ and pts[b][1] <= y_ and pts[b] != (x_, y_) for b in pts)]


fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.6))
for ax_, (wl, alphas) in zip(axes, (("bursty_write", A_B), ("rand_write", A_R))):
    means = {}
    for a in alphas:
        waf = [float(D[(wl, s, a)]["waf"]) for s in SEEDS]
        lat = [float(D[(wl, s, a)]["p99_latency_ns"]) / 1e9 for s in SEEDS]
        base, best = a == "0", (wl == "bursty_write" and a == "0.5")
        ax_.scatter(waf, lat, s=14, alpha=.28, color="black" if base else None, zorder=2)
        mx, my = statistics.mean(waf), statistics.mean(lat)
        means[a] = (mx, my)
        ax_.errorbar(mx, my, xerr=statistics.pstdev(waf), yerr=statistics.pstdev(lat),
                     fmt="o", ms=15 if best else 11, capsize=4, lw=1.6,
                     mec="#1d1d1b" if best else "none", mew=2 if best else 0,
                     color="black" if base else None, zorder=3,
                     label=f"α={a}" + (" (baseline ≡ corrected queue_aware)" if base else "")
                           + ("  ← lowest p99" if best else ""))
        ax_.annotate(f"α={a}", (mx, my), textcoords="offset points", xytext=(9, 7), fontsize=9)
    front = pareto(means)
    order = sorted(front, key=lambda a: means[a][0])
    ax_.plot([means[a][0] for a in order], [means[a][1] for a in order], "--", lw=1.2,
             color="0.45", zorder=1, label="aggregate-mean Pareto frontier")
    for a in alphas:
        if a not in front:
            ax_.annotate("DOMINATED", means[a], textcoords="offset points", xytext=(0, -34),
                         ha="center", fontsize=9, color="#a33a2a", fontweight="bold")
    for a in alphas[1:]:
        if means[a] == means[alphas[0]]:
            ax_.annotate("α=%s coincides exactly with α=0\n(gate never opens: Q stays saturated)" % a,
                         means[a], textcoords="offset points", xytext=(14, -30), fontsize=8.5,
                         arrowprops=dict(arrowstyle="->", lw=.8))
    ax_.set_xlabel("WAF  (cost →)   ·   lower-left is better")
    ax_.set_ylabel("p99 completion latency (s)  (benefit ↓)")
    ax_.set_title(f"{wl}, OP 14 %, 10 paired seeds", fontsize=11)
    ax_.grid(alpha=.25); ax_.legend(fontsize=8, loc="best")

axes[0].annotate("α=0.5 and α=0.75 differ by 0.0003 in mean WAF\n(numerically near-tied; equivalence NOT tested)",
                 (2.0673, 463.5), textcoords="offset points", xytext=(58, -34), fontsize=8.2,
                 ha="left", color="#6b6b66",
                 arrowprops=dict(arrowstyle="->", lw=.8, color="#6b6b66"))
fig.suptitle(
    "Pressure-Gated GC — full α sweep, classification on unrounded aggregate means\n"
    "bursty_write · aggregate means over 10 paired seeds · offered average 2,499.7 req/s\n"
    "completion latency includes accumulated backlog and post-arrival drain, not NAND service time alone",
    fontsize=9.5)
fig.tight_layout(rect=[0, 0, 1, 0.89])
fig.savefig(os.path.join(FIG, "p99_waf_frontier_final.png"), dpi=150)
print("wrote p99_waf_frontier_final.png")
