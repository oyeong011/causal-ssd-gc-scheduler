# Artifact README — Pressure-Gated GC (private)

Two tiers. **A was executed during Chapter 6B; B was not.**

---

## A. Cached verification — no simulator run (seconds)

Verifies that the packaged claims still match the frozen evidence. One command:

```bash
cd ~/queue-aware-ftl-simulator
python3 analysis/verify_ch6_package.py
```

It checks, in order:

1. frozen result inventory — 80 raw rows, 80 provenance rows, exit failures 0, no
   duplicate or missing (workload, seed, alpha) cells
2. trace manifest — 20 traces, generator SHA-256, per-pattern hash uniqueness, and that
   every alpha of a seed consumed the same trace hash
3. analysis and figure script hashes
4. derived tables regenerated from raw (`overload_audit.csv`,
   `pareto_points_unrounded.json`) and compared
5. **Pareto regression** on unrounded aggregate means — dominated set must be exactly
   `{1.0}` for both workloads
6. **overload arithmetic** — |drain reduction − p99 reduction| < 1.0 s at α=0.5
7. figure regeneration and PNG validity
8. document link check — every evidence path in the claim matrix resolves
9. manifest completeness and hash agreement

Expected: all checks PASS, no simulator invocation, no new timestamps in
`results/private/ch5/raw/`.

---

## B. Full reproduction — documented only, **not executed during Chapter 6B**

```bash
cd ~/queue-aware-ftl-simulator
git checkout research/pressure-gated-gc

# 1. build + invariants                       ~5 s
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
ctest --test-dir build --output-on-failure          # 85 assertions, 0 failures expected

# 2. freeze traces                            ~4 min, 1.73 GB
python3 experiments/freeze_ch5_traces.py            # 20 traces, SHA-256 manifest

# 3. preregistered matrix                     ~40 min
./experiments/run_ch5_matrix.sh                     # 80 runs (P 50 + M1 30)

# 4. analysis and figures                     ~10 s
python3 analysis/analyze_ch5_frontier.py            # V1 → distributions → mechanism → p99/WAF
python3 analysis/build_ch6_package.py
python3 analysis/plot_ch6_figures.py

# 5. package validation
python3 analysis/verify_ch6_package.py
```

**Expected counts**: 20 traces (2 patterns × 10 seeds), 80 runs, 80 provenance rows,
0 failures. **Storage**: ~1.73 GB traces + ~700 MB representative event logs (gzipped).
**Wall clock**: ~45 min on 8 cores.

**Known invalid workload**: `mix_70r30w` is **REGISTERED BUT NOT RUN**. It is technically
runnable but fails its validity gate — the generator draws READ LBAs from the whole working
set with no warm-up, and the simulator routes unmapped reads to channel 0 while still
charging `t_read`, so 31.6 % of reads target never-written LPNs even at a write-matched 9 M
requests. Running it would add an uninterpretable block, not evidence.

**Repository boundary**: all work is on the private branch `research/pressure-gated-gc`.
The public snapshot `queue-aware-ftl-simulator-public` @ `b6a30b6` is **frozen and must not
be modified**. No push of any kind. Results under `results/private/`, `figures/private/`
and `docs/private/` are gitignored and must not be published.

```
Not executed during Chapter 6B.
```
