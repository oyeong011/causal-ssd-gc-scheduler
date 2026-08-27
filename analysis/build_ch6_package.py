#!/usr/bin/env python3
"""Chapter 6B: derive every packaged number from the frozen Chapter 5 raw rows.

Nothing here runs the simulator. Every value written into the audit CSV, the
matrix and the figures is computed from results/private/ch5/raw/ch5_runs.csv and
the Chapter 2 post-fix CSV, so the package cannot drift from the evidence.
"""
import csv, json, os, statistics
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CH5 = os.path.join(ROOT, "results/private/ch5")
OUT = os.path.join(ROOT, "results/private/ch6")
SEEDS = [str(s) for s in range(10)]
A_BURSTY = ["0", "0.25", "0.5", "0.75", "1.0"]
A_RAND = ["0", "0.5", "1.0"]

rows = list(csv.DictReader(open(os.path.join(CH5, "raw/ch5_runs.csv"))))
D = {(r["workload"], r["seed"], r["alpha"]): r for r in rows}
MAN = json.load(open(os.path.join(CH5, "manifests/ch5_trace_manifest.json")))
ARR = {(e["pattern"], str(e["seed"])): (e["arrival_min_ns"], e["arrival_max_ns"]) for e in MAN["traces"]}


def m(wl, a, field, cast=float):
    """Unrounded seed mean. Pareto and every headline number use this, never the
    4-decimal display values."""
    return statistics.mean(cast(D[(wl, s, a)][field]) for s in SEEDS)


def overload_rows():
    out = []
    for wl, alphas in (("bursty_write", A_BURSTY), ("rand_write", A_RAND)):
        base = None
        for a in alphas:
            arr_lo = statistics.mean(ARR[(wl, s)][0] for s in SEEDS) / 1e9
            arr_hi = statistics.mean(ARR[(wl, s)][1] for s in SEEDS) / 1e9
            comp_hi = m(wl, a, "simulated_time_ns") / 1e9
            n = statistics.mean(int(D[(wl, s, a)]["request_count"]) for s in SEEDS)
            rec = dict(
                workload=wl, alpha=a, seed_count=len(SEEDS), request_count=n,
                first_arrival_s=arr_lo, last_arrival_s=arr_hi,
                arrival_span_s=arr_hi - arr_lo,
                # The simulator reports only the last completion; the first is not
                # recorded per run, so it is left blank rather than guessed.
                first_completion_s="", last_completion_s=comp_hi,
                completion_span_s=comp_hi,
                post_arrival_drain_s=comp_hi - arr_hi,
                offered_rate_req_s=n / (arr_hi - arr_lo),
                completion_throughput_req_s=m(wl, a, "throughput_reqs_per_sec"),
                offered_to_completion_ratio=(n / (arr_hi - arr_lo)) / m(wl, a, "throughput_reqs_per_sec"),
                p50_latency_s=m(wl, a, "p50_latency_ns") / 1e9,
                p95_latency_s=m(wl, a, "p95_latency_ns") / 1e9,
                p99_latency_s=m(wl, a, "p99_latency_ns") / 1e9,
                median_device_service_s=m(wl, a, "avg_device_service_ns") / 1e9,
            )
            if base is None:
                base = rec
                rec["drain_reduction_vs_baseline_s"] = 0.0
                rec["p99_reduction_vs_baseline_s"] = 0.0
            else:
                rec["drain_reduction_vs_baseline_s"] = base["post_arrival_drain_s"] - rec["post_arrival_drain_s"]
                rec["p99_reduction_vs_baseline_s"] = base["p99_latency_s"] - rec["p99_latency_s"]
            out.append(rec)
    return out


def pareto(wl, alphas):
    """Aggregate-mean domination only. Seed-wise dominance was not computed and
    is therefore not claimed anywhere in the package."""
    pts = {a: (m(wl, a, "p99_latency_ns"), m(wl, a, "waf")) for a in alphas}
    dom = {}
    for a, (p, w) in pts.items():
        by = [b for b, (p2, w2) in pts.items()
              if b != a and p2 <= p and w2 <= w and (p2, w2) != (p, w)]
        dom[a] = by
    return pts, dom


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    recs = overload_rows()
    cols = list(recs[0].keys())
    with open(os.path.join(OUT, "overload_audit.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(recs)

    r = next(x for x in recs if x["workload"] == "bursty_write" and x["alpha"] == "0.5")
    gap = abs(r["drain_reduction_vs_baseline_s"] - r["p99_reduction_vs_baseline_s"])
    assert gap < 1.0, gap
    print(f"overload_audit.csv: {len(recs)} rows; alpha=0.5 |drain-p99| = {gap:.3f} s (< 1.0)")
    print("  NOTE: numerical agreement only - this asserts a relationship, not causation.")

    for wl, alphas in (("bursty_write", A_BURSTY), ("rand_write", A_RAND)):
        pts, dom = pareto(wl, alphas)
        d = sorted(a for a, by in dom.items() if by)
        print(f"{wl}: aggregate-mean dominated = {d or 'none'}")
        for a in alphas:
            print(f"    a={a:>4} p99={pts[a][0]/1e9:9.4f}s waf={pts[a][1]:.6f}"
                  f"  {'DOMINATED by ' + ','.join(dom[a]) if dom[a] else 'nondominated'}")
    assert sorted(a for a, by in pareto("bursty_write", A_BURSTY)[1].items() if by) == ["1.0"]
    json.dump({"bursty_write": {a: list(v) for a, v in pareto("bursty_write", A_BURSTY)[0].items()},
               "rand_write": {a: list(v) for a, v in pareto("rand_write", A_RAND)[0].items()}},
              open(os.path.join(OUT, "pareto_points_unrounded.json"), "w"), indent=2)
    print("wrote results/private/ch6/{overload_audit.csv,pareto_points_unrounded.json}")
