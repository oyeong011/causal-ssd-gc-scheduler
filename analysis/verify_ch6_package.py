#!/usr/bin/env python3
"""Cached verification of the Chapter 6 package. Runs no simulation."""
import base64, csv, hashlib, json, os, re, statistics, struct, subprocess, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(R)
FAIL = []
def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{('  — ' + detail) if detail else ''}")
    if not ok: FAIL.append(name)

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): h.update(c)
    return h.hexdigest()

REQUIRED = [
 "docs/private/ch6/pressure_gated_gc_technical_report.md",
 "docs/private/ch6/ARTIFACT_README.md",
 "docs/private/ch6/CLAIMS_AND_LIMITS.md",
 "results/private/ch6/claim_evidence_matrix.csv",
 "results/private/ch6/overload_audit.csv",
 "results/private/ch6/artifact_manifest.json",
 "docs/private/ch6/pressure_gated_gc_one_page_brief_ko.md",
 "figures/private/ch6/causal_accounting_before_after.png",
 "figures/private/ch6/p99_waf_frontier_final.png",
 "docs/private/ch6/interview_script_5min_ko.md",
 "docs/private/ch6/interview_qa_ko.md",
]
SEEDS = [str(s) for s in range(10)]
A_B = ["0", "0.25", "0.5", "0.75", "1.0"]; A_R = ["0", "0.5", "1.0"]

print("=" * 78); print("CHAPTER 6 PACKAGE VERIFICATION (no simulator run)"); print("=" * 78)

print("\n[1] required files")
for p in REQUIRED: check(os.path.basename(p), os.path.exists(p))

print("\n[2] experiment cache")
rows = list(csv.DictReader(open("results/private/ch5/raw/ch5_runs.csv")))
prov = list(csv.DictReader(open("results/private/ch5/raw/ch5_provenance.csv")))
D = {(r["workload"], r["seed"], r["alpha"]): r for r in rows}
expect = {("bursty_write", s, a) for s in SEEDS for a in A_B} | {("rand_write", s, a) for s in SEEDS for a in A_R}
check("raw rows == 80", len(rows) == 80, str(len(rows)))
check("provenance rows == 80", len(prov) == 80, str(len(prov)))
check("exit failures == 0", all(p["exit_code"] == "0" for p in prov))
check("no missing cells", not (expect - set(D)))
check("no duplicate cells", len(rows) == len(D))
man = json.load(open("results/private/ch5/manifests/ch5_trace_manifest.json"))
check("traces == 20", len(man["traces"]) == 20)
check("trace hashes unique", len({t["trace_sha256"] for t in man["traces"]}) == 20)
check("M2 registered but not run", man["m2_mixed_workload"]["status"] == "REGISTERED BUT NOT RUN")
byhash = {}
for p in prov: byhash.setdefault((p["workload"], p["seed"]), set()).add(p["trace_sha256"])
check("one trace hash per (workload, seed)", all(len(v) == 1 for v in byhash.values()))

print("\n[3] derived tables regenerated from raw")
before = sha("results/private/ch6/overload_audit.csv")
subprocess.run([sys.executable, "analysis/build_ch6_package.py"], check=True, stdout=subprocess.DEVNULL)
check("overload_audit.csv reproducible", before == sha("results/private/ch6/overload_audit.csv"))

print("\n[4] Pareto regression (unrounded aggregate means)")
def m(wl, a, f): return statistics.mean(float(D[(wl, s, a)][f]) for s in SEEDS)
for wl, al in (("bursty_write", A_B), ("rand_write", A_R)):
    pts = {a: (m(wl, a, "p99_latency_ns"), m(wl, a, "waf")) for a in al}
    dom = sorted(a for a, (p, w) in pts.items()
                 if any(b != a and pts[b][0] <= p and pts[b][1] <= w and pts[b] != (p, w) for b in pts))
    check(f"{wl}: dominated set == {{1.0}}", dom == ["1.0"], str(dom))

print("\n[5] overload arithmetic")
oa = {(r["workload"], r["alpha"]): r for r in csv.DictReader(open("results/private/ch6/overload_audit.csv"))}
r5 = oa[("bursty_write", "0.5")]
gap = abs(float(r5["drain_reduction_vs_baseline_s"]) - float(r5["p99_reduction_vs_baseline_s"]))
check("|drain reduction - p99 reduction| < 1.0 s at alpha=0.5", gap < 1.0, f"{gap:.3f} s (relationship, not causation)")
ratio = float(r5["offered_to_completion_ratio"])
check("offered/completion ratio in 1.4-1.6", 1.4 < ratio < 1.6, f"{ratio:.3f}")

print("\n[6] figures")
for f in ["causal_accounting_before_after.png", "p99_waf_frontier_final.png"]:
    p = os.path.join("figures/private/ch6", f)
    d = open(p, "rb").read()
    w, h = struct.unpack(">II", d[16:24])
    check(f"{f} valid PNG {w}x{h}", d[:8] == b"\x89PNG\r\n\x1a\n" and w > 0 and h > 0)
pngs = sorted(x for x in os.listdir("figures/private/ch6") if x.endswith(".png"))
check("exactly two PNGs in figures/private/ch6", len(pngs) == 2, str(pngs))

print("\n[7] claim matrix evidence paths")
cm = list(csv.DictReader(open("results/private/ch6/claim_evidence_matrix.csv")))
bad = [(c["claim_id"], k, c[k]) for c in cm for k in
       ("raw_evidence_path", "analysis_script", "derived_table", "figure_path")
       if c[k] and (c[k].startswith("MISSING") or not os.path.exists(c[k]))]
check(f"all evidence paths resolve ({len(cm)} claims)", not bad, str(bad[:3]))

print("\n[8] wording guards")
docs = {p: open(p, encoding="utf-8").read() for p in REQUIRED if p.endswith(".md")}
joined = "\n".join(docs.values())
check("no 'statistically indistinguishable' claim", "statistically indistinguishable" not in joined)
check("overload/backlog stated in technical report",
      all(k in docs["docs/private/ch6/pressure_gated_gc_technical_report.md"]
          for k in ("overload", "backlog", "drain", "2,499.7")))
check("aggregate-mean Pareto scope stated",
      "aggregate-mean" in joined and "Seed-wise dominance was not computed" in joined
      or "seed-wise dominance" in joined.lower())
check("rand_write negative result retained", "rand_write" in joined and "bit-identical" in joined)
check("M2 non-execution retained", "REGISTERED BUT NOT RUN" in joined)

print("\n[9] standalone html")
h = "docs/private/ch6/ftl-project-explainer-standalone.html"
s = open(h, encoding="utf-8").read()
check("no external http(s) reference", "http://" not in s and "https://" not in s)
check("no <script>", "<script" not in s)
img = re.search(r'src="data:image/png;base64,([^"]+)"', s)
check("embedded PNG decodes", bool(img) and base64.b64decode(img.group(1))[:8] == b"\x89PNG\r\n\x1a\n")
anchors = set(re.findall(r'href="#([\w-]+)"', s)); ids = set(re.findall(r'id="([\w-]+)"', s))
check("all anchors resolve", anchors <= ids, str(sorted(anchors - ids)))

print("\n[10] repository boundary")
pub = os.path.expanduser("~/queue-aware-ftl-simulator-public")
g = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout.strip()
check("public snapshot still b6a30b6", g("git", "-C", pub, "rev-parse", "HEAD").startswith("b6a30b6"))
check("public worktree unmodified", g("git", "-C", pub, "status", "--porcelain") == "")
check("git diff --check clean", g("git", "diff", "--check") == "")
check("no remote push (5 unpushed commits)", g("git", "log", "--oneline", "origin/main..HEAD").count("\n") + 1 >= 5)

print("\n" + "=" * 78)
print(f"RESULT: {'ALL CHECKS PASS' if not FAIL else 'FAILURES: ' + ', '.join(FAIL)}")
sys.exit(0 if not FAIL else 1)
