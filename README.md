# Causal SSD GC Scheduler & Validation Framework

A page-level SSD **FTL + NAND simulator** in C++, used to ask one question honestly:

> **When should an SSD run garbage collection?**

The short version of what happened: I had already published a result saying my
queue-aware GC policy cut p99 latency by 4.35 %. While extending it, I found that the
simulator's timing accounting was **not causal** — and that the defect systematically
flattered exactly the kind of policy I was proposing. I fixed it, re-ran everything, and
**my own published claim failed its own preregistered test.**

This repository is the corrected work: the bug, the repair, the verification that the
repair is real, a new policy, and a preregistered 80-run experiment that says where the
new policy helps and where it does nothing at all.

---

## Contents

- [Background: why GC timing is a real problem](#background-why-gc-timing-is-a-real-problem)
- [What was wrong with the original result](#what-was-wrong-with-the-original-result)
- [The proposed policy: Pressure-Gated GC](#the-proposed-policy-pressure-gated-gc)
- [Results](#results)
- [What this does *not* claim](#what-this-does-not-claim)
- [Reproducing](#reproducing)
- [Repository map](#repository-map)

---

## Background: why GC timing is a real problem

NAND flash reads and writes in **pages** (4 KB here) but erases only in **blocks**
(256 pages = 1 MB here), and a written page cannot be overwritten in place. So an SSD
writes new data elsewhere and marks the old page invalid — *out-of-place update* — while
the **Flash Translation Layer (FTL)** keeps the logical-to-physical mapping (L2P).

Invalid pages accumulate. **Garbage collection** picks a victim block, copies its still-live
pages elsewhere, and erases it (3 ms — 5× a page program, 60× a page read). That creates two
costs that pull in opposite directions:

| | |
|---|---|
| **WAF** (write amplification) | NAND writes per host write. Every page GC copies raises it, and blocks tolerate a finite number of erases. |
| **Tail latency** | A request arriving during an erase waits behind it. The average stays fine while the 99th percentile blows up. |

Run GC too late and free space collapses, forcing GC into the host's path. Run it too
eagerly and you copy pages that would have been invalidated anyway. **The policy question is
*when*, not *how*.**

Modeled device: 4 channels × 2 dies × 512 blocks × 256 pages = **4.29 GB**, read 50 µs /
program 600 µs / erase 3 ms, 14 % over-provisioning.

| Policy | Runs GC when |
|---|---|
| `foreground` | free space hits the critical watermark — i.e. only when forced |
| `fixed_background` | free space below 20 %, unconditionally |
| `queue_aware` | free space below 20 % **and** host queue depth ≤ 2 |
| **`pressure_gated`** | queue-depth tolerance **widens continuously as free space gets scarce** |

---

## What was wrong with the original result

### 1. The free-space condition was doing nothing

`queue_aware` gated on both free space and queue depth. But the measured per-channel free
ratio sat at **0.0501** on every seed while the threshold was **0.20** — the free-space
predicate was *constant-true in steady state*. The effective policy was a queue-only gate.

Why it pins there: the emergency loop exits the moment free ratio exceeds 5 %, and one
reclaim nets only ~100 free pages (0.038 % of a channel), because live pages are copied
into the same channel first.

### 2. GC cost was charged to a stale clock

```cpp
channel_busy_until_ns_[channel] += cost;   // accumulates onto a possibly-stale value
```

If the channel had been idle, `busy_until` lay in the past, so GC decided at time *t* could
finish *before t* and disappear from every request's latency — while the stall counter billed
it anyway. Measured hidden GC time: **37.3 s** for `foreground` vs **67.6 s** for
`queue_aware`. The defect favoured the idle-seeking policy by **1.8×**.

The fix charges from the causal instant — the post-admission start, not the arrival:

```cpp
double gc_start = std::max(old_busy, decision_time_ns);
channel_busy_until_ns_[channel] = gc_start + cost;
```

**Validation that the fix touched only what it should:** `foreground` and `fixed_background`
never read the queue, so their entire FTL state trajectory is timing-independent. Post-fix
their GC counts, pages moved, WAF and final state were **bit-identical** to pre-fix.
Only `queue_aware` moved. ([`results/exp1_prefix_noncausal.csv`](results/exp1_prefix_noncausal.csv)
vs [`results/exp1_postfix_causal.csv`](results/exp1_postfix_causal.csv))

### 3. The headline "GC stall reduction" was a bucket transfer

`gc_induced_stall_ns` counted **forced** GC only. Under causal accounting, background GC also
blocks the write that triggered it, so the honest quantity is all of it:

| | forced GC | **total write-blocking GC** |
|---|---:|---:|
| `foreground` | 1,648.8 s | **1,648.8 s** |
| `queue_aware` | 1,460.1 s (−11.45 %) | **1,763.6 s (+6.97 %)** |

`queue_aware` moved 303.6 s of GC from one bucket to another. It did **more** total GC work
than `foreground` — and still had lower p99. That is a genuinely interesting result, and the
forced-only metric hid it.

### 4. The published p99 claim then failed its own gate

| metric | published | after the fix | per seed |
|---|---:|---:|---|
| p99 | −4.35 % | −3.60 % | −5.63, **+2.11**, −3.58, −5.14, −5.77 |
| GC stall | −12.95 % | −11.45 % | signs held |
| WAF | +4.15 % | +3.36 % | signs held |

The preregistered rule was "sign holds on all 5 seeds". Seed 1 flipped. **Declared FAIL.**
The model is valid; the published empirical claim had leaned on non-causal accounting.

---

## The proposed policy: Pressure-Gated GC

Generalise the fixed queue gate into a continuous function of free-space urgency:

```
u(F)       = clamp((F_bg − F) / (F_bg − F_crit), 0, 1)      // 0 = relaxed, 1 = at the cliff
span       = max(0, (queue_depth − 1) − Q0)
q_allow(F) = Q0 + round(α · u(F) · span)                    // how deep a queue we tolerate

if (F <= F_bg) { if (Q <= q_allow(F)) collect(); else defer(); }
```

One new parameter, **α**. Scaling the *span* rather than the base means **α = 0 reproduces the
corrected `queue_aware` exactly** — verified as a unit test over full metrics plus final L2P
state, and as a byte-identical CLI comparison on a 1.4 M-request trace. The proposal's zero
point *is* the baseline, so every comparison starts from an exact match rather than an
approximation.

**Verification is mutation-tested.** Reverting the causal charge to `+=` produces 2 test
failures; shifting `q_allow` by one step at α = 0 produces 7, including both equivalence
assertions. 85 assertions, 0 failures.

---

## Results

**Preregistered before any run**: primary benefit p99, primary cost WAF, GC interference
measured as *total* write-blocking cost (never the forced-only column), α grid
{0, 0.25, 0.5, 0.75, 1.0} frozen, 10 seeds, bootstrap 10,000 resamples seeded 20260827.
80 runs, all accounting-clean, no reruns. Traces were SHA-256 frozen before the matrix ran,
and provenance proves every α of a seed consumed the same bytes.

### Read this before the numbers: the trace is deliberately overloaded

2.7 M requests arrive over 1,080 s = **2,499.7 req/s offered**, against **1,602–1,729 req/s
completed** — roughly **1.45–1.56× the observed completion throughput under this trace**.
Backlog accumulates and the device keeps working after the last arrival.

| α | post-arrival drain | completion throughput | p99 | p50 | device service |
|---:|---:|---:|---:|---:|---:|
| 0 | 605.3 s | 1,602 req/s | 584.1 s | 0.080 s | 0.0006 s |
| 0.5 | **481.9 s** | **1,729 req/s** | **460.2 s** | 0.061 s | 0.0006 s |

Drain shrinks by 123.4 s; p99 shrinks by 123.9 s — agreement to **0.59 s**. So **this p99 is
end-to-end completion latency including queue backlog, not steady-state NAND service
latency** (which is 0.6 ms). The improvement is strongly coupled to faster backlog drainage.
That is a numerical relationship, not a causal identification.
([`results/overload_audit.csv`](results/overload_audit.csv))

### The frontier

![p99–WAF frontier over the full α sweep. Lower-left is better. α=1.0 is dominated by both α=0.5 and α=0.75 and is excluded from the frontier line.](figures/p99_waf_frontier_final.png)

| α | p99 (s) | Δp99 | 95 % CI | seeds better/worse | WAF | ΔWAF | class |
|---:|---:|---:|---|---:|---:|---:|---|
| 0 | 584.1 | — | — | — | 1.9768 | — | baseline |
| 0.25 | 519.9 | −10.97 % | [−12.45, −9.45] | 10 / 0 | 2.0522 | +3.82 % | nondominated |
| **0.5** | **460.2** | **−21.19 %** | **[−22.67, −19.57]** | **10 / 0** | 2.0675 | +4.59 % | nondominated |
| 0.75 | 467.2 | −20.01 % | [−21.11, −18.78] | 10 / 0 | 2.0672 | +4.57 % | nondominated |
| 1.0 | 494.9 | −15.27 % | [−16.59, −13.85] | 10 / 0 | 2.1001 | +6.24 % | **DOMINATED** |

Three things that a single headline number would have hidden:

1. **The response is non-monotone.** The optimum is interior. **α = 1.0 is Pareto-dominated**
   by both α = 0.5 and α = 0.75 — worse p99 *and* worse WAF. Turning the knob up is not
   "more of a good thing". *(Classification uses unrounded aggregate means over 10 paired
   seeds; per-seed dominance was not computed.)*
2. **No α dominates the baseline.** Every improving point pays WAF. −21 % p99 for +4.6 % WAF
   is a favourable exchange rate, but it is an exchange.
3. **Under sustained load the policy does nothing, then hurts.** On `rand_write` (no idle
   gaps) α = 0.5 is **bit-identical** to the baseline — the queue stays saturated at 15 while
   `q_allow` never exceeds 8, so the gate never opens. α = 1.0 opens it and **loses on both
   axes** (p99 +2.94 %, WAF +1.95 %, 0/10 seeds improved).

### Doing more GC while getting a better tail

![Left: counting only forced GC, α=1 scores a perfect −100 % win. Right: total write-blocking GC rises at every α while p99 falls.](figures/causal_accounting_before_after.png)

Total write-blocking GC **rises** at every α (1,765 → 1,927 s at α = 0.5, +9.2 %) while p99
falls 21.2 %. **The "it wins by doing less GC work" explanation is falsified.** The data are
consistent with beneficial temporal redistribution, but the decisive timing variable was not
independently isolated.

This is also why the metric choice was load-bearing: on the forced-only metric, α = 1 scores
a perfect −100 % "stall reduction" (1,459.2 s → 0 s) while delivering a *worse* tail than
α = 0.5. A policy designed to shift work from forced to opportunistic can win that metric by
relabeling.

### Where the preregistered hypotheses landed

| | verdict |
|---|---|
| **H1** frontier | supported — a non-dominated point exists at α = 0.5 |
| **H2** mechanism | **partial** — emergency GC falls 13,339 → 0 across α, but the interior is non-monotone, and α = 1 eliminates emergency GC entirely while being *worse* on both axes. Emergency-GC reduction is not a sufficient or monotonic proxy. |
| **H3** interference | direction was not pre-fixed; total GC work **rose** |
| **H4** workload interaction | **falsified** — the larger gate-opening delta lands on `rand_write`, where the benefit is absent |
| **H5** urgency behaviour | **bounded** — `q_allow` takes 4–14 distinct values per α (pressure-adaptive, not collapsed), and median free ratio at gate time rises 0.170 → 0.194 while urgency falls 0.270 → 0.049, consistent with negative feedback. **Dynamic self-stabilisation was not independently identified.** |

One workload was **registered but not run**: `mix_70r30w`. It is technically runnable, but the
generator draws read addresses from the whole working set with no warm-up and the simulator
routes unmapped reads to channel 0 — replaying the generator RNG shows **31.6 % of reads
target never-written pages even at a write-matched 9 M requests**. It cannot separate
read-inflated queue depth from unmapped-read handling, so it was closed rather than run to
inflate the result count. ([`results/m2_validity_audit.txt`](results/m2_validity_audit.txt))

---

## What this does *not* claim

Real SSD latency improvement · steady-state QoS improvement · real NAND validation · firmware
validation · NVMe-stack validation · endurance benefit · wear-levelling correctness · ECC
behaviour · commercial-controller performance · universal workload generalisation · causal
identification of the decisive timing variable · dynamic self-stabilisation · per-seed Pareto
dominance · statistical equivalence between α = 0.5 and α = 0.75 (their mean WAF differs by
0.0003 — **numerically near-tied, not tested for equivalence**).

**Simulator limits:** no real NAND · no NVMe or host stack · functional-timing, not
cycle-accurate · single-threaded · no wear levelling, read disturb, ECC or bad-block
management · parallelism modelled to channel granularity only · synthetic traces · one
geometry and one over-provisioning point in the confirmatory matrix.

Full claim-by-claim table with evidence paths and alternative explanations:
[`docs/CLAIMS_AND_LIMITS.md`](docs/CLAIMS_AND_LIMITS.md) ·
machine-checkable: [`results/claim_evidence_matrix.csv`](results/claim_evidence_matrix.csv)

---

## Reproducing

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
ctest --test-dir build --output-on-failure      # 85 assertions

python3 experiments/freeze_ch5_traces.py        # ~4 min, 1.73 GB, SHA-256 manifest
./experiments/run_ch5_matrix.sh                 # ~40 min, 80 runs
python3 analysis/analyze_ch5_frontier.py        # validity → distributions → mechanism → p99/WAF
python3 analysis/plot_ch6_figures.py
```

Traces are **not** committed (1.73 GB) but are fully determined by the arguments and seeds in
[`results/ch5_trace_manifest.json`](results/ch5_trace_manifest.json), which also records every
trace's SHA-256. Details, including a cached verification path that reruns no simulation:
[`docs/REPRODUCTION.md`](docs/REPRODUCTION.md).

The analysis script enforces its own reading order — validity gate, then the urgency and
`q_allow` distributions, then mechanism counters, and only then p99 and WAF. Looking at the
headline first and fitting a mechanism story to it is the failure mode that ordering exists
to prevent.

## Repository map

```
src/ include/    FTL + NAND model, 4 GC policies, causal timing, gate instrumentation
tests/           25 invariants / 85 assertions, incl. α=0 equivalence and causality guards
experiments/     trace freezing (hash manifest) and the preregistered 80-run matrix
analysis/        frontier analysis, package derivation, figures, package verifier
docs/            TECHNICAL_REPORT.md (full write-up) · CLAIMS_AND_LIMITS.md · REPRODUCTION.md
                 (architecture/methodology/results/validation/limitations are pre-correction,
                  kept for provenance and banner-marked as superseded)
results/         80 runs + provenance + trace manifest + overload audit + claim matrix
figures/         the two figures above
```

### Relationship to the earlier repository

[`queue-aware-ftl-simulator-public`](https://github.com/oyeong011/queue-aware-ftl-simulator-public)
is the **pre-correction** snapshot (`b6a30b6`). Its headline numbers are superseded by this
repository and it carries a correction notice pointing here. It is kept frozen so the
before/after comparison stays inspectable.

---

*Built as a systems-engineering portfolio project. The result I am most confident about is
not the policy — it is that **causal timing accounting and metric definitions can reverse a
policy ranking**, demonstrated by reversing one of my own.*
