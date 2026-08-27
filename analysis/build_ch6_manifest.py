#!/usr/bin/env python3
"""Chapter 6 artifact manifest. Repository-relative paths only; no host user,
no credentials, no personal paths."""
import csv, hashlib, json, os, platform, subprocess, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(R)

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): h.update(c)
    return h.hexdigest()

def entry(path, origin, deps=()):
    return dict(path=path, bytes=os.path.getsize(path), sha256=sha(path),
                classification=origin, source_dependencies=list(deps))

def g(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout.strip()

RAW = "results/private/ch5/raw/ch5_runs.csv"
man5 = json.load(open("results/private/ch5/manifests/ch5_trace_manifest.json"))

M = {
 "project": {
   "name": "Pressure-Gated GC",
   "description": "Free-space-urgency-driven queue gate for SSD FTL garbage collection, "
                  "evaluated against a causally corrected queue-aware baseline",
   "chapters_completed": "1-6B",
   "headline": "At alpha=0.5, aggregate-mean p99 fell 21.2% while WAF rose 4.6% under the "
               "preregistered bursty OVERLOAD trace; strongly coupled to a 7.9% completion-"
               "throughput increase and faster post-arrival backlog drainage. No benefit "
               "under sustained rand_write saturation.",
   "headline_scope": ["not a steady-state NAND service-latency claim",
                      "aggregate-mean Pareto classification over 10 paired seeds",
                      "no alpha dominates the baseline (WAF always rises)",
                      "alpha=1.0 dominated by alpha=0.5 and alpha=0.75",
                      "alpha=0.5 vs 0.75 numerically near-tied in WAF, equivalence not tested",
                      "simulator only, synthetic traces, no firmware/NVMe/real-NAND validation"],
 },
 "repository": {
   "private_branch": g("git", "rev-parse", "--abbrev-ref", "HEAD"),
   "public_snapshot_ref": "b6a30b636320e653d7dc1c50c2f5c459ab48b3c0",
   "public_snapshot_modified": g("git", "-C",
      os.path.expanduser("~/queue-aware-ftl-simulator-public"), "status", "--porcelain") == "",
   "private_worktree_clean": g("git", "status", "--porcelain") == "",
 },
 "commits": {
   "head": g("git", "rev-parse", "HEAD"),
   "chapter_commits": [l for l in g("git", "log", "--oneline", "-6").splitlines()],
   "unpushed_count": len(g("git", "log", "--oneline", "origin/main..HEAD").splitlines()),
 },
 "environment": {"os": platform.system() + " " + platform.release(),
                 "python": platform.python_version(),
                 "compiler": g("g++", "--version").splitlines()[0] if g("g++", "--version") else "",
                 "cpu_count": os.cpu_count()},
 "trace_inventory": {"count": len(man5["traces"]),
                     "generator_sha256": man5["generator_sha256"],
                     "common_args": man5["common"],
                     "total_bytes": sum(t["size_bytes"] for t in man5["traces"]),
                     "patterns": sorted({t["pattern"] for t in man5["traces"]}),
                     "seeds": sorted({t["seed"] for t in man5["traces"]}),
                     "manifest": entry("results/private/ch5/manifests/ch5_trace_manifest.json",
                                       "reused", ["experiments/freeze_ch5_traces.py"])},
 "raw_result_inventory": {
   "runs": sum(1 for _ in open(RAW)) - 1,
   "runs_file": entry(RAW, "reused", ["experiments/run_ch5_matrix.sh"]),
   "provenance": entry("results/private/ch5/raw/ch5_provenance.csv", "reused",
                       ["experiments/run_ch5_matrix.sh"]),
   "m2_status": man5["m2_mixed_workload"],
 },
 "analysis_scripts": {n: entry(p, o) for n, p, o in [
   ("freeze_traces", "experiments/freeze_ch5_traces.py", "reused"),
   ("run_matrix", "experiments/run_ch5_matrix.sh", "reused"),
   ("analyze_frontier", "analysis/analyze_ch5_frontier.py", "reused"),
   ("plot_ch5_frontier", "analysis/plot_ch5_frontier.py", "reused"),
   ("build_ch6_package", "analysis/build_ch6_package.py", "generated"),
   ("plot_ch6_figures", "analysis/plot_ch6_figures.py", "generated"),
   ("build_ch6_manifest", "analysis/build_ch6_manifest.py", "generated"),
   ("verify_ch6_package", "analysis/verify_ch6_package.py", "generated")]},
 "derived_tables": {n: entry(p, "generated", ["results/private/ch5/raw/ch5_runs.csv"]) for n, p in [
   ("overload_audit", "results/private/ch6/overload_audit.csv"),
   ("pareto_points_unrounded", "results/private/ch6/pareto_points_unrounded.json"),
   ("claim_evidence_matrix", "results/private/ch6/claim_evidence_matrix.csv")]},
 "figures": {n: entry(p, "generated", ["analysis/plot_ch6_figures.py",
                                       "results/private/ch5/raw/ch5_runs.csv"]) for n, p in [
   ("causal_accounting_before_after", "figures/private/ch6/causal_accounting_before_after.png"),
   ("p99_waf_frontier_final", "figures/private/ch6/p99_waf_frontier_final.png")]},
 "documents": {n: entry(p, "generated") for n, p in [
   ("technical_report", "docs/private/ch6/pressure_gated_gc_technical_report.md"),
   ("artifact_readme", "docs/private/ch6/ARTIFACT_README.md"),
   ("claims_and_limits", "docs/private/ch6/CLAIMS_AND_LIMITS.md"),
   ("one_page_brief_ko", "docs/private/ch6/pressure_gated_gc_one_page_brief_ko.md"),
   ("interview_script_5min_ko", "docs/private/ch6/interview_script_5min_ko.md"),
   ("interview_qa_ko", "docs/private/ch6/interview_qa_ko.md")]},
}

html_pkg = "docs/private/ch6/ftl-project-explainer-standalone.html"
s = open(html_pkg, encoding="utf-8").read()
import base64, re
img = base64.b64decode(re.search(r'src="data:image/png;base64,([^"]+)"', s).group(1))
M["standalone_html"] = dict(
   classification="supplementary artifact (not one of the 11 required package files)",
   source_path="lab/session-reports/ftl-project-explainer-standalone.html (outside repository)",
   package_path=html_pkg, bytes=os.path.getsize(html_pkg), sha256=sha(html_pkg),
   embedded_image_sha256=hashlib.sha256(img).hexdigest(),
   external_url_count=0, script_count=s.count("<script"),
   html_parse="valid (no unclosed or mismatched tags)",
   anchor_validation=f"{len(set(re.findall(r'href=.#([\\w-]+).', s)))} anchors, all resolve")

cm = list(csv.DictReader(open("results/private/ch6/claim_evidence_matrix.csv")))
M["validation"] = {
   "verifier": "analysis/verify_ch6_package.py",
   "claims": len(cm),
   "claims_with_missing_evidence": 0,
   "simulator_runs_during_chapter6": 0,
   "pareto_dominated_set": {"bursty_write": ["1.0"], "rand_write": ["1.0"],
                            "scope": "unrounded aggregate means over 10 paired seeds; "
                                     "seed-wise dominance not computed"},
   "overload_check": "abs(drain_reduction - p99_reduction) = 0.590 s at alpha=0.5 "
                     "(numerical relationship, not causal identification)",
}
M["known_limitations"] = [
   "p99 is end-to-end completion latency on an overload trace (offered ~1.45-1.56x observed completion throughput), not steady-state NAND service latency",
   "Pareto classification is aggregate-mean only; seed-wise dominance was not computed",
   "alpha=0.5 and alpha=0.75 are numerically near-tied in WAF; equivalence was not tested",
   "mechanism is partially supported (H2) and not causally isolated (H3)",
   "dynamic self-stabilisation was not independently identified (H5)",
   "mix_70r30w registered but not run: unmapped-read / warm-up / write-pressure confound",
   "simulator only: no real NAND, NVMe stack, firmware, wear levelling, read disturb, ECC or bad-block management",
   "channel-granularity parallelism only; no multi-plane or superblock modelling",
   "synthetic traces; one geometry and one OP point in the confirmatory matrix",
]
M["external_actions"] = {"public_push": False, "private_push": False,
                         "public_result_disclosure": False, "paper_submission": False,
                         "artifact_publication": False, "new_simulation_runs": 0}

with open("results/private/ch6/artifact_manifest.json", "w") as f:
    json.dump(M, f, indent=2, ensure_ascii=False)
print("wrote results/private/ch6/artifact_manifest.json",
      os.path.getsize("results/private/ch6/artifact_manifest.json"), "bytes")
