#!/usr/bin/env python3
"""Chapter 5 analysis. Frozen before any performance result was inspected.

Order is deliberate and enforced by main(): V1 validity, then the urgency /
q_allow distributions, then mechanism counters, then -- only then -- the
p99-WAF frontier. Reading p99 first and fitting a mechanism story to it is the
failure mode this ordering exists to prevent.
"""
import csv, glob, gzip, json, math, os, random, statistics, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "results/private/ch5/raw/ch5_runs.csv")
EVENTS = os.path.join(ROOT, "results/private/ch5/events")
T_ERASE, T_READ, T_PROG = 3e6, 50e3, 600e3
BOOTSTRAP_N, BOOTSTRAP_SEED = 10000, 20260827
ALPHAS_P = ["0", "0.25", "0.5", "0.75", "1.0"]
ALPHAS_M1 = ["0", "0.5", "1.0"]
SEEDS = [str(s) for s in range(10)]


def load():
    rows = list(csv.DictReader(open(RAW)))
    d = {}
    for r in rows:
        d[(r["workload"], r["seed"], r["alpha"])] = r
    return rows, d


# ---------- V1 ----------
def v1(rows, d):
    fails = []
    for r in rows:
        g = lambda k: int(r[k])
        tag = f"{r['workload']}/s{r['seed']}/a{r['alpha']}"
        if g("gc_causality_violations") != 0: fails.append((tag, "causality"))
        if g("gc_gate_check_count") != g("gc_gate_pass_count") + g("gc_gate_defer_count"):
            fails.append((tag, "gate check != pass + defer"))
        if g("gc_gate_pass_count") != g("background_gc_count") + g("gc_no_victim_count"):
            fails.append((tag, "gate pass != bg reclaim + no-victim"))
        if g("forced_gc_cost_ns") != g("gc_induced_stall_ns"):
            fails.append((tag, "forced != legacy stall"))
        if g("total_write_blocking_gc_cost_ns") != g("forced_gc_cost_ns") + g("opportunistic_gc_cost_ns"):
            fails.append((tag, "total != forced + opportunistic"))
        model = g("gc_count") * T_ERASE + g("pages_moved_by_gc") * (T_READ + T_PROG)
        if abs(g("total_write_blocking_gc_cost_ns") - model) > g("gc_count") + 1:
            fails.append((tag, "total != NAND timing model"))
        if g("nand_write_pages") != g("host_write_pages") + g("pages_moved_by_gc"):
            fails.append((tag, "nand != host + moved"))
        if g("gc_emergency_entry_count") > g("foreground_gc_count"):
            fails.append((tag, "emergency entries > foreground reclaims"))
    expected = {("bursty_write", s, a) for s in SEEDS for a in ALPHAS_P} | \
               {("rand_write", s, a) for s in SEEDS for a in ALPHAS_M1}
    missing = expected - set(d)
    extra = set(d) - expected
    dup = len(rows) - len(d)
    return fails, missing, extra, dup


# ---------- events ----------
def event_stats():
    out = {}
    for path in sorted(glob.glob(os.path.join(EVENTS, "*.csv.gz"))):
        alpha = os.path.basename(path).split("_a")[1].replace(".csv.gz", "")
        q_allow, urg, fbefore, qobs, checks, expanded = Counter(), [], [], Counter(), 0, 0
        with gzip.open(path, "rt") as f:
            rd = csv.DictReader(f)
            for row in rd:
                if not row["decision"].startswith("GATE"):
                    continue
                checks += 1
                qa = int(row["q_allow"]); q_allow[qa] += 1
                if qa > 2: expanded += 1
                if len(urg) < 400000:
                    urg.append(float(row["urgency"])); fbefore.append(float(row["free_ratio_before"]))
                qobs[int(row["queue_depth_observed"])] += 1
        out[alpha] = dict(checks=checks, q_allow=dict(q_allow), expanded=expanded,
                          expansion_rate=expanded / checks if checks else 0.0,
                          urgency_mean=statistics.mean(urg) if urg else 0.0,
                          urgency_p50=statistics.median(urg) if urg else 0.0,
                          urgency_max=max(urg) if urg else 0.0,
                          free_before_p50=statistics.median(fbefore) if fbefore else 0.0,
                          q_obs_le_qallow_band=sum(v for k, v in qobs.items() if k <= 15))
    return out


# ---------- stats ----------
def paired(d, workload, alphas, field, cast=float):
    res = {}
    for a in alphas:
        deltas = []
        for s in SEEDS:
            base = cast(d[(workload, s, alphas[0])][field])
            val = cast(d[(workload, s, a)][field])
            deltas.append((val - base) / base * 100 if base else 0.0)
        res[a] = deltas
    return res


def boot_ci(deltas):
    rng = random.Random(BOOTSTRAP_SEED)
    n = len(deltas)
    means = sorted(statistics.mean(rng.choices(deltas, k=n)) for _ in range(BOOTSTRAP_N))
    return means[int(0.025 * BOOTSTRAP_N)], means[int(0.975 * BOOTSTRAP_N)]


def summarize(deltas):
    return dict(mean=statistics.mean(deltas), sd=statistics.pstdev(deltas),
                median=statistics.median(deltas), min=min(deltas), max=max(deltas),
                improved=sum(1 for x in deltas if x < 0), worsened=sum(1 for x in deltas if x > 0),
                ci=boot_ci(deltas))


def classify(d, workload, alpha, base="0"):
    p99 = statistics.mean(float(d[(workload, s, alpha)]["p99_latency_ns"]) for s in SEEDS)
    waf = statistics.mean(float(d[(workload, s, alpha)]["waf"]) for s in SEEDS)
    p99b = statistics.mean(float(d[(workload, s, base)]["p99_latency_ns"]) for s in SEEDS)
    wafb = statistics.mean(float(d[(workload, s, base)]["waf"]) for s in SEEDS)
    if p99 == p99b and waf == wafb: return "EXACT_COLLAPSE", p99, waf
    if p99 <= p99b and waf <= wafb: return "DOMINATES_BASELINE", p99, waf
    if p99 >= p99b and waf >= wafb: return "BASELINE_DOMINATES", p99, waf
    return "TRADEOFF_NONDOMINATED", p99, waf


def mean_of(d, workload, alpha, field, cast=float):
    return statistics.mean(cast(d[(workload, s, alpha)][field]) for s in SEEDS)


def main():
    rows, d = load()
    report = {}

    fails, missing, extra, dup = v1(rows, d)
    report["v1"] = dict(accounting_failures=fails[:20], n_failures=len(fails),
                        missing_runs=sorted(map(list, missing)), extra_runs=sorted(map(list, extra)),
                        duplicates=dup, total_runs=len(rows))
    print("=" * 78); print("V1 VALIDITY"); print("=" * 78)
    print(f"  runs={len(rows)}  accounting failures={len(fails)}  missing={len(missing)}  "
          f"extra={len(extra)}  duplicates={dup}")
    if fails or missing or extra or dup:
        print("  V1: FAIL"); print(json.dumps(report["v1"], indent=2)[:2000]); return 1
    print("  V1: PASS")

    print("\n" + "=" * 78); print("URGENCY / q_allow  (before any performance number)"); print("=" * 78)
    ev = event_stats()
    report["events"] = ev
    print(f"  {'alpha':>6} {'checks':>10} {'q_allow dist':>28} {'expansion':>10} "
          f"{'u mean':>10} {'u max':>9} {'F@check p50':>12}")
    for a in ALPHAS_P:
        e = ev.get(a)
        if not e: continue
        print(f"  {a:>6} {e['checks']:>10,} {str(sorted(e['q_allow'].items())):>28} "
              f"{e['expansion_rate']:>9.2%} {e['urgency_mean']:>10.3g} {e['urgency_max']:>9.3g} "
              f"{e['free_before_p50']:>12.4f}")

    print("\n" + "=" * 78); print("MECHANISM COUNTERS (seed-mean)"); print("=" * 78)
    for wl, alphas in (("bursty_write", ALPHAS_P), ("rand_write", ALPHAS_M1)):
        print(f"\n  [{wl}]")
        print(f"  {'alpha':>6} {'pass_rate':>10} {'defer_rate':>11} {'emergency':>11} "
              f"{'fg_gc':>10} {'bg_gc':>10} {'no_victim':>10} {'min_free':>9} {'moved_pg':>12}")
        report.setdefault("mechanism", {})[wl] = {}
        for a in alphas:
            chk = mean_of(d, wl, a, "gc_gate_check_count")
            ps = mean_of(d, wl, a, "gc_gate_pass_count")
            df = mean_of(d, wl, a, "gc_gate_defer_count")
            m = dict(pass_rate=ps / chk if chk else 0, defer_rate=df / chk if chk else 0,
                     emergency=mean_of(d, wl, a, "gc_emergency_entry_count"),
                     fg=mean_of(d, wl, a, "foreground_gc_count"),
                     bg=mean_of(d, wl, a, "background_gc_count"),
                     no_victim=mean_of(d, wl, a, "gc_no_victim_count"),
                     min_free=mean_of(d, wl, a, "min_observed_channel_free_ratio"),
                     moved=mean_of(d, wl, a, "pages_moved_by_gc"))
            report["mechanism"][wl][a] = m
            print(f"  {a:>6} {m['pass_rate']:>10.4f} {m['defer_rate']:>11.4f} {m['emergency']:>11,.0f} "
                  f"{m['fg']:>10,.0f} {m['bg']:>10,.0f} {m['no_victim']:>10,.0f} "
                  f"{m['min_free']:>9.4f} {m['moved']:>12,.0f}")

    print("\n" + "=" * 78); print("PRIMARY FRONTIER: p99 and WAF"); print("=" * 78)
    for wl, alphas in (("bursty_write", ALPHAS_P), ("rand_write", ALPHAS_M1)):
        print(f"\n  [{wl}]  paired vs alpha=0, 10 seeds, 95% bootstrap CI "
              f"({BOOTSTRAP_N} resamples, seed {BOOTSTRAP_SEED})")
        p99d = paired(d, wl, alphas, "p99_latency_ns")
        wafd = paired(d, wl, alphas, "waf")
        print(f"  {'alpha':>6} {'p99 mean%':>10} {'sd':>7} {'CI95':>18} {'+/-':>7} "
              f"{'WAF mean%':>10} {'sd':>7} {'CI95':>18} {'class':>22}")
        report.setdefault("frontier", {})[wl] = {}
        for a in alphas:
            sp, sw = summarize(p99d[a]), summarize(wafd[a])
            cls, p99abs, wafabs = classify(d, wl, a)
            report["frontier"][wl][a] = dict(p99=sp, waf=sw, cls=cls,
                                             p99_abs_ns=p99abs, waf_abs=wafabs)
            print(f"  {a:>6} {sp['mean']:>10.3f} {sp['sd']:>7.3f} "
                  f"[{sp['ci'][0]:>7.3f},{sp['ci'][1]:>7.3f}] {sp['improved']:>3}/{sp['worsened']:<3} "
                  f"{sw['mean']:>10.3f} {sw['sd']:>7.3f} [{sw['ci'][0]:>7.3f},{sw['ci'][1]:>7.3f}] "
                  f"{cls:>22}")

    print("\n" + "=" * 78); print("GC INTERFERENCE AND QUEUE WAIT (seed-mean, seconds / ns)"); print("=" * 78)
    for wl, alphas in (("bursty_write", ALPHAS_P), ("rand_write", ALPHAS_M1)):
        print(f"\n  [{wl}]")
        print(f"  {'alpha':>6} {'forced s':>12} {'opportun s':>12} {'total s':>12} "
              f"{'avg qwait':>13} {'p95 qwait':>13} {'p99 qwait':>13}")
        report.setdefault("interference", {})[wl] = {}
        for a in alphas:
            m = dict(forced=mean_of(d, wl, a, "forced_gc_cost_ns") / 1e9,
                     opp=mean_of(d, wl, a, "opportunistic_gc_cost_ns") / 1e9,
                     total=mean_of(d, wl, a, "total_write_blocking_gc_cost_ns") / 1e9,
                     avg_qw=mean_of(d, wl, a, "avg_queue_wait_ns"),
                     p95_qw=mean_of(d, wl, a, "p95_queue_wait_ns"),
                     p99_qw=mean_of(d, wl, a, "p99_queue_wait_ns"))
            report["interference"][wl][a] = m
            print(f"  {a:>6} {m['forced']:>12,.1f} {m['opp']:>12,.1f} {m['total']:>12,.1f} "
                  f"{m['avg_qw']:>13.4g} {m['p95_qw']:>13.4g} {m['p99_qw']:>13.4g}")

    print("\n" + "=" * 78); print("H4 WORKLOAD INTERACTION"); print("=" * 78)
    for wl, alphas in (("bursty_write", ALPHAS_P), ("rand_write", ALPHAS_M1)):
        r0 = report["mechanism"][wl]["0"]["pass_rate"]
        r1 = report["mechanism"][wl]["1.0"]["pass_rate"]
        print(f"  {wl:>14}: pass_rate alpha=0 {r0:.4f} -> alpha=1 {r1:.4f}   delta {r1-r0:+.4f}")
        report.setdefault("h4", {})[wl] = r1 - r0

    with open(os.path.join(ROOT, "results/private/ch5/ch5_summary.json"), "w") as f:
        json.dump(report, f, indent=2, default=str)
    print("\nwrote results/private/ch5/ch5_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
