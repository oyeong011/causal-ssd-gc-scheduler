# Pressure-Gated GC — Integrated Private Technical Report
Chapter 1–6 · branch `research/pressure-gated-gc` · private · **external disclosure: none**

---

## 1. Executive verdict

> **PG-GC produced a reproducible completion-latency p99–WAF trade-off under the
> preregistered bursty overload trace.**
>
> **At alpha=0.5, aggregate-mean p99 decreased by 21.2 % while WAF increased by 4.6 %.
> The p99 reduction was strongly coupled to a 7.9 % increase in observed completion
> throughput and faster post-arrival backlog drainage.**
>
> **No benefit was observed under sustained rand_write saturation.**

**Read the headline only with these bounds — they are not footnotes, they are the scope:**

- **Not a steady-state NAND service-latency claim.** Device service is 0.6 ms per request;
  the p99 above is end-to-end completion latency on a trace whose offered rate exceeds the
  observed completion throughput, so it contains accumulated queue backlog and post-arrival
  drain. Evidence: `results/private/ch6/overload_audit.csv`.
- **Pareto classification is aggregate-mean.** Computed on unrounded means over 10 paired
  seeds. Seed-wise dominance was not computed and is not claimed.
- **No alpha dominates the baseline** — every improving point raises WAF.
- **alpha=1.0 is dominated** by alpha=0.5 and alpha=0.75 in aggregate-mean space.
- **alpha=0.5 and alpha=0.75 are numerically near-tied in WAF** (0.0003 apart), not proven
  equivalent; no paired equivalence test was preregistered or run.
- **Simulator only.** Synthetic traces. No firmware, NVMe-stack, or real-NAND validation.

Every number below carries its evidence path.

---

## 2. Reader orientation: NAND, pages, blocks, FTL, L2P

NAND flash reads and writes in **pages** (4 KB here) but erases only in **blocks**
(256 pages = 1 MB here). A written page cannot be overwritten in place. So an SSD writes
the new data elsewhere and marks the old page invalid — **out-of-place update** — and the
**FTL (Flash Translation Layer)** keeps the host's logical address to physical page
mapping in an **L2P table**, with the reverse **P2L** used during relocation.

Modeled device: 4 channels x 2 dies x 512 blocks x 256 pages = 1,048,576 pages = 4.29 GB.
Timing: read 50 us, program 600 us, erase 3,000 us. Over-provisioning 14 %, so the logical
capacity exposed to the host is 901,775 pages. Evidence: `configs/nand.conf`,
`configs/ftl_pressure_gated.conf`.

## 3. The GC scheduling problem

Invalid pages accumulate until free pages run out. **Garbage collection** picks a victim
block, copies its still-valid pages elsewhere, and erases it. Two costs follow:

- **WAF (write amplification factor)** — NAND page writes per host page write. Every valid
  page a GC copies raises it, and NAND blocks tolerate a finite number of erases.
- **Tail latency** — a request arriving during an erase waits behind 3 ms of NAND work.

So *when* to run GC is a real firmware design question: too late and free space runs out,
forcing GC in the host's path; too eagerly and pages that would soon have been invalidated
anyway get copied, inflating WAF.

## 4. Existing public baseline and repository boundary

| Repo | Visibility | Ref | Role |
|---|---|---|---|
| `queue-aware-ftl-simulator` | PRIVATE | `research/pressure-gated-gc` | all work in this report |
| `queue-aware-ftl-simulator-public` | PUBLIC | `main` @ `b6a30b6` | **frozen**, never modified |

`src/` and `include/` were byte-identical between the two repositories at the start, so the
entire pre-existing algorithm — including all three baseline GC policies — was already
public. Published headline (5 seeds, queue_aware vs foreground): p99 **-4.35 %**, GC stall
**-12.95 %**, WAF **+4.15 %**. Everything in sections 6-30 below is **new private work**.

## 5. Original hypothesis

*"The existing queue_aware policy looks only at host queue depth Q; adding device
free-space pressure F should improve the tail/WAF trade-off."* Reverse-engineering the code
showed this premise was wrong in two different ways.

## 6-9. Chapter 1 validity audit

**Vacuous free-space term.** `checkAndRunGc` already gated on both:
`if (F <= 0.20) if (outstanding <= 2) GC();`. But the measured per-channel free ratio sat at
**0.0501** on every seed, so the `F <= 0.20` predicate was **constant-true in steady state**.
The effective policy was a queue-only gate. Cause: the emergency loop exits the moment
`F > 0.05`, and one reclaim nets only ~100 free pages (0.038 % of a channel) because valid
pages are copied into the same channel first. Evidence: `results/private/exp1_prefix.csv`
(`free_page_ratio_end`), `~/lab/ftl-paper/chapter1-checkpoint.md`.

**Foreground degeneration under sustained load.** Arrivals are 62 ns apart against a 600 us
program time, so the queue saturates and the `Q <= 2` gate rarely opens. Measured: **76 %**
of queue_aware's GC was host-blocking foreground work. The published gain came from the
~7.5 % of generator gap events that actually presented a shallow queue.

**Non-causal accounting defect.** `channel_busy_until += cost` accumulated onto a possibly
stale value, so GC decided at time t could complete *before* t and vanish from every
request's latency, while the stall counter billed it unconditionally — an asymmetry that
systematically flatters whichever policy deliberately reclaims while idle.

## 10-13. Chapter 2: accounting repair and H0

Fix: `gc_start = max(old_busy, decision_time); busy_until = gc_start + cost`, where
`decision_time` is the **post-admission start**, not the arrival — GC cannot be decided
while the request is still blocked in the admission window.

**FG/FB bit-identical validation.** `foreground` and `fixed_background` never read the queue,
so their entire FTL state trajectory is timing-independent. Post-fix their GC counts, pages
moved, WAF and final state were **identical** to pre-fix on all runs — proving the patch
touched only the accounting it was meant to. Only `queue_aware` moved.

Hidden GC time (mean over 5 seeds): foreground **37.3 s**, queue_aware **67.6 s**,
fixed_background **2,935.6 s** — queue_aware benefited **1.8x** more than foreground, as
predicted. Evidence: `results/private/exp1_postfix.csv` (`gc_backdated_ns`).

**H0 FAIL.** Corrected deltas: p99 **-3.60 %** (per seed -5.63, **+2.11**, -3.58, -5.14,
-5.77), stall -11.45 %, WAF +3.36 %. The preregistered gate was "sign held on all 5 seeds";
seed 1 flipped, so H0 was declared **FAIL**. The model is valid; the published empirical
claim depended on non-causal accounting.

**The stall metric was a bucket transfer.** Under causal accounting background GC also
blocks the write that triggered it, so the honest quantity is
`total = gc_count*t_erase + pages_moved*(t_read+t_program)`. queue_aware: forced 1,460.1 s
(-11.45 %) but **total 1,763.6 s, +6.97 % vs foreground on all 5 seeds**. It did *more* GC
and still had lower p99.

## 14-16. Pressure-Gated GC

```
u(F)       = clamp((F_bg - F) / (F_bg - F_crit), 0, 1)
span       = max(0, (queue_depth - 1) - Q0)
q_allow(F) = Q0 + round(alpha * u(F) * span)
if (F <= F_bg) { if (Q <= q_allow(F)) GC(); else defer++; }
```

**alpha=0 baseline-equivalence property.** Scaling the *span* and not the base means
alpha=0 yields exactly `Q0` in every configuration, so `pressure_gated(0)` **is** the
corrected `queue_aware`. Verified as a unit test over full metrics plus final L2P state
(I15) and as a byte-identical CLI CSV comparison on a 1.4 M-request trace.

Preregistered before any run (`~/lab/ftl-paper/chapter3-second-prereg.md`): primary benefit
p99, primary cost WAF, GC interference measured as `total_write_blocking_gc_cost_ns` and
never as the forced-only column, alpha grid {0, 0.25, 0.5, 0.75, 1.0} frozen, 10 seeds,
bootstrap 10,000 resamples seeded 20260827.

## 17-18. Chapter 4: ambiguity and mutation testing

**`moved == 0` is ambiguous** — it means both "no reclaimable block" and "reclaimed a block
holding no valid pages". Counting no-victim off it would misclassify real reclaims, so the
implementation keys on the `gc_count` delta. A test constructs both cases.

**Mutations both caught**: reverting the causal charge to `+=` produced 2 failures; shifting
`q_allow` by one at alpha=0 produced 7 failures including both I15 assertions. 85 assertions
total, 0 failures. Instrumentation caused **no baseline drift**: all 26 pre-existing columns
identical across 15 runs.

## 19-21. Chapter 5: provenance, M2, matrix

20 traces (1.73 GB) generated once and SHA-256 frozen before any run; provenance shows every
alpha of a seed consumed the same trace hash. **M2 (`mix_70r30w`) was technically runnable
but failed its validity gate**: the generator draws READ LBAs from the whole working set
with no warm-up, and the simulator routes unmapped reads to channel 0 while still charging
`t_read`. Replaying the generator RNG showed **31.6 % of reads target never-written LPNs
even at a write-matched 9 M requests**. It was closed as **REGISTERED BUT NOT RUN** rather
than adding an uninterpretable block to inflate the run count. Executed: **80 runs**
(P 50 + M1 30), all accounting-clean, no duplicates, no reruns.

## 22-24. Full alpha sweep, Pareto, overload

| alpha | p99 (s) | dp99 | CI95 | seeds down/up | WAF | dWAF | aggregate-mean class |
|---:|---:|---:|---|---:|---:|---:|---|
| 0 | 584.1 | 0.00 % | — | — | 1.9768 | 0.00 % | baseline |
| 0.25 | 519.9 | -10.97 % | [-12.45, -9.45] | 10/0 | 2.0522 | +3.82 % | nondominated |
| **0.5** | **460.2** | **-21.19 %** | **[-22.67, -19.57]** | **10/0** | 2.0675 | +4.59 % | nondominated |
| 0.75 | 467.2 | -20.01 % | [-21.11, -18.78] | 10/0 | 2.0672 | +4.57 % | nondominated |
| 1.0 | 494.9 | -15.27 % | [-16.59, -13.85] | 10/0 | 2.1001 | +6.24 % | **DOMINATED by 0.5, 0.75** |

**Overload audit.** 2,700,000 requests injected over 1,080.1 s = **2,499.7 req/s offered**
against **1,602-1,729 req/s completed**: the average offered rate is approximately
**1.45-1.56x the observed completion throughput under this trace** (not an independently
measured hardware capacity). Post-arrival drain: 605.3 s at alpha=0 vs 481.9 s at alpha=0.5.
**Drain reduction 123.4 s vs p99 reduction 123.9 s** (|diff| = 0.59 s). p50 is 61-80 ms —
already ~100x the 0.6 ms device service time. Evidence:
`results/private/ch6/overload_audit.csv`. This is numerical agreement establishing a
relationship, **not a causal identification**.

## 25-26. Results by workload

**bursty_write**: alpha=0.5 gives -21.19 % p99 (CI95 [-22.67, -19.57], **10/10 seeds
improved**) for +4.59 % WAF, with throughput 1,602 -> 1,729 req/s (+7.9 %) and p95
501.2 -> 381.5 s. Response is **non-monotone**: the optimum is interior and alpha=1 is worse
on p99 *and* costs the most WAF.

**rand_write (negative result, retained)**: alpha=0.5 is **bit-identical** to the baseline —
with no idle gaps `outstanding` stays saturated at 15 while `q_allow` never exceeds 8, so
the gate never opens. alpha=1 reaches q_allow 14-15, opens, and **loses on both axes**
(p99 +2.94 %, WAF +1.95 %, 0/10 seeds improved).

## 27-30. Hypothesis adjudication

**H2 — PARTIAL SUPPORT.** Emergency entries 13,339 -> 11,091 -> 9,541 -> **9,603** -> **0**;
defer rate 0.9979 -> 0.9893. Endpoints move as preregistered but the interior is
non-monotone. More importantly, **emergency-GC reduction alone cannot explain the internal
optimum or the alpha-wise p99 ordering** — alpha=1 removes emergency GC entirely yet is
worse than alpha=0.5 on both axes. It may contribute; it is not a sufficient or monotonic
proxy.

**H3 — the reduced-total-GC-work explanation is falsified.** Total write-blocking GC rises
at every alpha (1,765 -> 1,927 s at alpha=0.5, +9.2 %) while p99 falls 21.2 %. The data are
consistent with beneficial temporal redistribution, but the decisive timing or overlap
variable was **not independently isolated**.

**H4 — substantive prediction falsified.** The preregistered proxy passes marginally
(pass-rate delta: rand +0.0090 > bursty +0.0086), but H4's substance — benefit grows where
idle windows are scarcer — is contradicted: rand_write gets the larger gate-opening delta
and delivers nothing or a loss.

**H5 — bounded.** `q_allow` takes 4-14 distinct values within a single alpha and 81-87 % of
checks see an expanded gate, so behaviour is **pressure-adaptive and non-collapsed**. Median
F at check rises 0.170 -> 0.194 while mean urgency falls 0.270 -> 0.049, which is consistent
with negative feedback. **Dynamic self-stabilisation was not independently identified.**

## 31. Claims established

Accounting repair validity (FG/FB bit-identical) · H0 failure on the published p99 claim ·
alpha=0 exact baseline equivalence · pressure-adaptive q_allow distribution · bursty
aggregate-mean p99 reduction with WAF increase · completion-throughput increase and
backlog-drain coupling · alpha non-monotonicity · alpha=1 aggregate-mean domination ·
rand_write exact collapse at alpha=0.5 and loss at alpha=1 · M2 non-execution ·
80/80 accounting-clean reproducibility. Full table: `docs/private/ch6/CLAIMS_AND_LIMITS.md`.

## 32. Claims NOT established

Real SSD latency improvement · steady-state QoS improvement · real NAND validation ·
firmware validation · NVMe-stack validation · endurance benefit · wear-levelling
correctness · ECC behaviour · commercial-controller performance · universal workload
generalisation · causal identification of the decisive timing variable · dynamic
self-stabilisation proof · seed-wise Pareto dominance · alpha=0.5 / alpha=0.75 equivalence.

## 33. Simulator limitations

No real NAND · no NVMe or host stack · functional-timing, not cycle-accurate ·
single-threaded · no wear levelling, read disturb, ECC, or bad-block management ·
parallelism modelled to channel granularity only (no multi-plane or superblock) ·
synthetic traces only · one geometry, one OP point in the confirmatory matrix.

## 34. Reproduction map

Cached verification and full reproduction: `docs/private/ch6/ARTIFACT_README.md`.
Raw rows `results/private/ch5/raw/ch5_runs.csv` (80) and
`ch5_provenance.csv` (80) · trace manifest `results/private/ch5/manifests/` ·
analysis `analysis/analyze_ch5_frontier.py`, `analysis/build_ch6_package.py` ·
figures `analysis/plot_ch6_figures.py`.

## 35. Employment relevance

C++ systems implementation · FTL/GC/WAF understanding · causal timing validation ·
metric-definition audit · invariant and mutation testing · paired reproducible
experimentation with hashed inputs and a frozen analysis method · negative-result judgment
(declared H0 FAIL against own published claim, declared M2 unrunnable, reported H2 as
partial and H4 as falsified). Brief: `docs/private/ch6/pressure_gated_gc_one_page_brief_ko.md`.

## 36. Final workload-bounded verdict

**Under the preregistered bursty overload trace, pressure-gated GC buys a 21.2 %
aggregate-mean reduction in completion-latency p99 for a 4.6 % WAF cost, coupled to a 7.9 %
completion-throughput increase and faster backlog drainage; under sustained rand_write
saturation it buys nothing, and at alpha=1 it loses on both axes.** The mechanism is
partially supported and not causally isolated. The methodological findings — that
non-causal timing accounting and a partial-bucket metric can each reverse a policy ranking —
are the most transferable results.
