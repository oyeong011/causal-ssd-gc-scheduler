# Claims and Limits — Pressure-Gated GC
Private. Machine-checked companion: `results/private/ch6/claim_evidence_matrix.csv`
(18 claims, every evidence path verified to resolve).

## How to read this

Each claim below is bounded by its **scope**. A claim outside its scope is not a weaker
version of the same claim — it is a different claim that this project did not test.

| ID | Claim | Evidence | Scope | Alternative explanation | Not claimed |
|---|---|---|---|---|---|
| C01 | Accounting repair is valid: FG/FB FTL state bit-identical pre/post fix | `results/private/exp1_postfix.csv` | simulator, 15 runs | none — state is timing-independent for these policies by construction | that latency metrics are unchanged |
| C02 | The published p99 claim fails its preregistered all-seed sign gate after repair (seed 1 → +2.11 %) | `results/private/phase0_verdict.txt` | simulator, 5 seeds | 5 seeds underpowered for p99 (published σ ≈ half the mean) | that queue_aware has no tail benefit |
| C03 | `pressure_gated(α=0)` **is** the corrected `queue_aware` | `tests/test_invariants.cc`, `results/private/ch4/{qa,pg_a0}.csv` | unit + 1.4 M-request integration | none | that α>0 inherits this equivalence |
| C04 | `q_allow` is pressure-adaptive, not a per-α constant (4–14 distinct values; 81–87 % expanded) | `results/private/ch5/events/` | representative seed 0 | none | that the adaptation is dynamically stabilising |
| C05 | α=0.5: aggregate-mean p99 −21.2 % (CI95 −22.67…−19.57), 10/10 seeds improved | `results/private/ch5/raw/ch5_runs.csv` | **preregistered bursty OVERLOAD trace only** | coupled to faster backlog drainage under overload | **steady-state NAND service-latency improvement** |
| C06 | That reduction costs +4.59 % WAF (CI95 +4.47…+4.71); no α dominates the baseline | same | same | none | endurance impact in a real device |
| C07 | Completion throughput +7.9 %; drain −123.4 s vs p99 −123.9 s (\|diff\| 0.59 s) | `results/private/ch6/overload_audit.csv` | same | **numerical agreement only** | that drainage is the proven cause |
| C08 | The α response is non-monotone; the optimum is interior (α=0.5) | same | same | none | that the optimum generalises to other geometries or OP |
| C09 | α=1.0 is Pareto-dominated by α=0.5 and α=0.75 | `results/private/ch6/pareto_points_unrounded.json` | **aggregate-mean objective space only** | none | **that α=1 is dominated in every individual seed** |
| C10 | α=0.5 vs α=0.75 differ by 0.0003 in mean WAF (numerically near-tied); α=0.5 has 7.0 s lower mean p99 | same | aggregate means only | display precision | **statistical indistinguishability or equivalence — no paired equivalence test was preregistered or run** |
| C11 | rand_write α=0.5 is bit-identical to baseline: the gate never opens (Q stays saturated above `q_allow`) | `results/private/ch5/ch5_analysis.txt` | sustained-saturation workload | none | that no α can ever help under saturation |
| C12 | rand_write α=1 loses on both axes (p99 +2.94 %, WAF +1.95 %, 0/10 seeds) | same | same | none | that the policy is harmful in general |
| C13 | **H2 PARTIAL**: endpoints move as preregistered, interior non-monotone (α=0.75 > α=0.5) | `results/private/ch5/ch5_summary.json` | preregistered mechanism check | emergency-GC reduction may contribute without being sufficient or monotonic | that emergency-GC reduction is proven not to contribute |
| C14 | **The reduced-total-GC-work explanation is falsified**: total write-blocking GC rises at every α (+9.2 % at α=0.5) while p99 falls | `figures/private/ch6/causal_accounting_before_after.png` | simulator | temporal redistribution is consistent with the data | causal identification of the decisive timing/overlap variable |
| C15 | **H4 substantive prediction FALSIFIED**: the larger gate-opening delta lands on rand_write, where the benefit is absent | `results/private/ch5/ch5_analysis.txt` | two workloads | the proxy measured gate openings, not their usefulness | that idle-window scarcity is irrelevant |
| C16 | **H5 BOUNDED**: pressure-adaptive, non-collapsed; distributions consistent with negative feedback | `results/private/ch5/events/` | representative seed | none | **dynamic self-stabilisation — no perturbation response was identified** |
| C17 | M2 was technically runnable but failed its validity gate: 31.6 % of reads target never-written LPNs even at a write-matched 9 M requests | `results/private/ch5/preflight/m2_audit.txt` | generator RNG replay + code read | none | that read-inflated queue depth has no effect — it was never measured |
| C18 | 80/80 runs accounting-clean, 20 hashed traces, no duplicates/missing/reruns | `results/private/ch5/raw/ch5_provenance.csv` | Chapter 5 matrix | none | that the result generalises beyond this simulator |

## Scope statements that must travel with every headline number

1. **p99 here is end-to-end completion latency on an overload trace.** Offered average
   2,499.7 req/s against 1,602–1,729 req/s completed — approximately **1.45–1.56× the
   observed completion throughput under this trace** (not an independently measured hardware
   capacity). It contains accumulated queue backlog and post-arrival drain. Device service
   is 0.6 ms; p50 is 61–80 ms.
2. **Pareto classification is aggregate-mean**, computed on unrounded means over 10 paired
   seeds. Seed-wise dominance was never computed.
3. **α=0.5 and α=0.75 are numerically near-tied in WAF, not equivalent.** No paired
   equivalence test exists for that pair.
4. **The mechanism is partially supported and not causally isolated.**

## Not claimed — explicitly

Real SSD latency improvement · steady-state QoS improvement · real NAND validation ·
firmware validation · NVMe-stack validation · endurance benefit · wear-levelling correctness ·
ECC behaviour · commercial-controller performance · universal workload generalisation ·
causal identification of the decisive timing variable · dynamic self-stabilisation proof ·
seed-wise Pareto dominance · α=0.5 / α=0.75 statistical equivalence · any result for the
mixed read/write workload (registered but not run).

## Simulator limitations

No real NAND · no NVMe or host stack · functional-timing, not cycle-accurate ·
single-threaded · no wear levelling, read disturb, ECC, or bad-block management · parallelism
modelled to channel granularity only (no multi-plane or superblock) · synthetic traces only ·
one geometry and one OP point in the confirmatory matrix · two workloads, one of which shows
no effect.
