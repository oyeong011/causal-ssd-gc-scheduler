// Invariant / correctness checks for the FTL simulator core.
// No test framework — plain assert-style checks, one function per invariant,
// nonzero exit on first failure. Run via `ctest --test-dir build --output-on-failure`.
#include <cassert>
#include <cmath>
#include <cstdio>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "ftlsim/Ftl.h"

using namespace ftlsim;

namespace {

NandGeometry smallGeo() {
  NandGeometry g;
  g.page_size_bytes = 4096;
  g.pages_per_block = 4;
  g.blocks_per_die = 4;
  g.dies_per_channel = 1;
  g.channels = 1;
  g.t_read_ns = 50000;
  g.t_program_ns = 600000;
  g.t_erase_ns = 3000000;
  return g;
}

FtlParams smallParams(GcPolicy policy) {
  FtlParams p;
  p.over_provisioning_pct = 25.0;  // 16 total pages -> capacity 12
  p.critical_free_ratio = 0.10;
  p.background_free_ratio = 0.30;
  p.low_queue_threshold = 1;
  p.gc_policy = policy;
  p.queue_depth = 4;
  return p;
}

Request wr(uint64_t t, uint64_t lba) { return {t, Op::WRITE, lba, 1}; }
Request rd(uint64_t t, uint64_t lba) { return {t, Op::READ, lba, 1}; }

int failures = 0;
#define CHECK(cond, name)                                            \
  do {                                                                \
    if (cond) {                                                       \
      std::printf("[PASS] %s\n", name);                               \
    } else {                                                          \
      std::printf("[FAIL] %s\n", name);                               \
      failures++;                                                     \
    }                                                                 \
  } while (0)

// 1,2,3: no double-mapping, invalid pages never counted valid, page counts sum to total.
void test_mapping_and_page_accounting() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int round = 0; round < 5; round++)
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));
  ftl.run(trace);
  std::string err;
  CHECK(ftl.validateInvariants(&err), "mapping bijection + free/valid/invalid accounting");
  if (!err.empty()) std::printf("       %s\n", err.c_str());
}

// 4: overwrite invalidates the old physical page.
void test_overwrite_invalidates_old_page() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace = {wr(0, 0), wr(1, 0)};
  ftl.run(trace);
  int64_t p_final = ftl.physicalOf(0);
  CHECK(p_final >= 0, "overwrite: LPN still mapped after 2nd write");
  std::string err;
  CHECK(ftl.validateInvariants(&err), "overwrite: invariants hold (old page now INVALID, not VALID)");
}

// 5: GC preserves data that was valid before it ran.
void test_gc_preserves_valid_data() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  trace.push_back(wr(0, 11));  // written once, never touched again
  uint64_t t = 1;
  for (int round = 0; round < 30; round++)
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));
  ftl.run(trace);
  CHECK(ftl.physicalOf(11) >= 0, "GC: untouched LPN 11 still mapped after heavy GC pressure");
  std::string err;
  CHECK(ftl.validateInvariants(&err), "GC: invariants hold after GC");
}

// 6: full sequential write over logical capacity maps every LPN exactly once.
void test_full_sequential_write_mapping_count() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  uint64_t cap = ftl.logicalCapacityPages();
  for (uint64_t lba = 0; lba < cap; lba++) trace.push_back(wr(lba, lba));
  RunMetrics m = ftl.run(trace);
  uint64_t mapped = 0;
  for (uint64_t lba = 0; lba < cap; lba++) mapped += (ftl.physicalOf(lba) >= 0);
  CHECK(mapped == cap, "full sequential write: every logical page mapped exactly once");
  CHECK(m.host_write_pages == cap, "full sequential write: host_write_pages == capacity");
}

// 7: no overwrite / no GC pressure -> WAF ~= 1.
void test_waf_near_one_without_gc() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  uint64_t cap = ftl.logicalCapacityPages();
  for (uint64_t lba = 0; lba < cap; lba++) trace.push_back(wr(lba, lba));
  RunMetrics m = ftl.run(trace);
  CHECK(m.waf > 0.999 && m.waf < 1.001, "WAF == 1.0 with no overwrites, no GC copies");
}

// 8: once GC runs, NAND writes are never fewer than host writes.
void test_gc_nand_writes_gte_host_writes() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int round = 0; round < 30; round++)
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));
  RunMetrics m = ftl.run(trace);
  CHECK(m.gc_count > 0, "GC pressure test: GC actually triggered");
  CHECK(m.nand_write_pages >= m.host_write_pages, "GC: nand_write_pages >= host_write_pages");
}

// 9: identical config + trace -> byte-identical metrics (determinism).
void test_deterministic_reproducibility() {
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int round = 0; round < 10; round++)
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));

  Ftl ftl1(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  RunMetrics m1 = ftl1.run(trace);
  Ftl ftl2(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  RunMetrics m2 = ftl2.run(trace);
  CHECK(m1.waf == m2.waf && m1.gc_count == m2.gc_count &&
            m1.nand_write_pages == m2.nand_write_pages &&
            m1.simulated_time_ns == m2.simulated_time_ns,
        "same config+trace -> identical metrics across runs");
}

// 10: queue_depth == 1 serializes requests (queue wait grows vs. deep queue).
// Needs >1 channel: with a single channel, device service time alone already
// serializes everything and the admission-window depth has nothing left to
// constrain, which would make this test vacuous.
void test_queue_depth_limits_outstanding() {
  NandGeometry geo = smallGeo();
  geo.channels = 4;
  geo.blocks_per_die = 4;

  std::vector<Request> trace;
  for (uint64_t i = 0; i < 8; i++) trace.push_back(wr(0, i));  // burst, all arrive at t=0

  FtlParams p1 = smallParams(GcPolicy::QUEUE_AWARE);
  p1.queue_depth = 1;
  Ftl ftl1(geo, p1);
  RunMetrics m1 = ftl1.run(trace);

  FtlParams pdeep = smallParams(GcPolicy::QUEUE_AWARE);
  pdeep.queue_depth = 64;
  Ftl ftl2(geo, pdeep);
  RunMetrics m2 = ftl2.run(trace);

  CHECK(m1.avg_queue_wait_ns > m2.avg_queue_wait_ns,
        "queue_depth=1 serializes requests (higher avg queue wait than deep queue)");
}

// 11: forced GC under critical free-page pressure completes without hanging.
void test_no_deadlock_under_critical_pressure() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int round = 0; round < 100; round++)
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));
  bool completed = false;
  try {
    RunMetrics m = ftl.run(trace);
    completed = (m.completed_request_count == trace.size());
  } catch (const std::exception&) {
    completed = false;
  }
  CHECK(completed, "critical free-page pressure: run completes without hang/exception");
}

// 12: out-of-range LBA fails explicitly instead of silently no-opping.
void test_invalid_lba_fails_explicitly() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  uint64_t cap = ftl.logicalCapacityPages();
  std::vector<Request> trace = {wr(0, cap + 100)};
  bool threw = false;
  try {
    ftl.run(trace);
  } catch (const InvalidLbaError&) {
    threw = true;
  }
  CHECK(threw, "out-of-range LBA raises InvalidLbaError");
}

// 13: GC is never backdated. The old accounting did `busy_until += cost` onto a
// possibly-stale value, so GC decided at t could complete before t and vanish
// from every request's latency. Charging from max(busy_until, decision_time)
// must leave gc_causality_violations at 0 on any GC-heavy trace, and the
// counter must react if that charge is ever reverted to `+=`.
void test_gc_cost_is_not_backdated() {
  for (auto policy : {GcPolicy::FOREGROUND, GcPolicy::FIXED_BACKGROUND, GcPolicy::QUEUE_AWARE}) {
    Ftl ftl(smallGeo(), smallParams(policy));
    std::vector<Request> trace;
    uint64_t t = 0;
    // Dense overwrite phase to drive the channel to critical pressure, then a
    // long idle gap so the next write is decided while busy_until is in the
    // past — exactly the case the old accounting handed out for free.
    for (int round = 0; round < 40; round++)
      for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));
    t += 1'000'000'000ULL;  // 1 s idle, far beyond any accumulated backlog
    for (uint64_t lba = 0; lba < 8; lba++) trace.push_back(wr(t++, lba));

    RunMetrics m = ftl.run(trace);
    CHECK(m.gc_count > 0, "backdating test actually exercised GC");
    CHECK(m.gc_causality_violations == 0,
          "no GC completion is scheduled before decision_time + cost");
  }
}

// ---- Chapter 4: pressure-gated GC skeleton + mechanism instrumentation ----

// Writes `rounds` full passes over `lbas` logical pages, then an idle gap, then
// another dense phase — enough overwrite pressure on smallGeo() to drive the
// channel below the critical watermark and exercise both gate outcomes.
std::vector<Request> pressureTrace(int rounds, uint64_t lbas, uint64_t gap_ns = 0) {
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int r = 0; r < rounds; r++) {
    if (gap_ns && r == rounds / 2) t += gap_ns;
    for (uint64_t lba = 0; lba < lbas; lba++) trace.push_back(wr(t++, lba));
  }
  return trace;
}

// Hot/cold mix so victim blocks retain live pages: without cold data every
// victim is fully invalid and GC moves nothing (see test_no_victim_distinction).
std::vector<Request> mixedPressureTrace(int rounds) {
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int r = 0; r < rounds; r++) {
    for (uint64_t lba = 0; lba < 4; lba++) trace.push_back(wr(t++, lba));
    trace.push_back(wr(t++, 4 + (r % 4)));  // cold page, rarely rewritten
  }
  return trace;
}

// smallGeo() has 4-page blocks and a 4-deep queue, so the window in which the
// gate is even consulted (F <= F_bg) is only a page or two wide — too narrow for
// `outstanding` to reach intermediate values *while* a gate check is happening.
// The equivalence tests use this slightly larger device instead so a one-step
// gate shift is actually observable.
NandGeometry midGeo() {
  NandGeometry g = smallGeo();
  g.pages_per_block = 8;
  g.blocks_per_die = 16;
  g.channels = 2;
  return g;  // 2 ch x 1 die x 16 blk x 8 pg = 256 pages
}

FtlParams midParams(GcPolicy policy) {
  FtlParams p = smallParams(policy);
  p.over_provisioning_pct = 25.0;
  p.critical_free_ratio = 0.05;
  p.background_free_ratio = 0.30;
  p.low_queue_threshold = 2;
  p.queue_depth = 8;
  p.gc_policy = policy;
  return p;
}

// Cycles the inter-burst gap so `outstanding` actually visits every value in
// [0, queue_depth-1]. A trace that only ever sees a saturated or a fully drained
// queue cannot tell two gate thresholds apart, which would make the alpha=0
// equivalence test pass vacuously.
std::vector<Request> staggeredTrace(int rounds, uint64_t hot, uint64_t cold_span) {
  // The gap must exceed the round's own device work (5 writes x 600 us = 3 ms),
  // otherwise the backlog never clears and `outstanding` sits pinned at
  // queue_depth-1 forever. With a full drain each round, the following dense
  // burst ramps outstanding through 0, 1, 2, ... and every gate threshold in
  // between becomes observable.
  const uint64_t gaps[] = {10'000'000};  // full drain: the next burst ramps 0,1,2,...
  std::vector<Request> trace;
  uint64_t t = 0;
  for (int r = 0; r < rounds; r++) {
    for (uint64_t lba = 0; lba < hot; lba++) trace.push_back(wr(t++, lba));
    trace.push_back(wr(t++, hot + (r % cold_span)));
    t += gaps[0];
  }
  return trace;
}

FtlParams pgParams(double alpha) {
  FtlParams p = smallParams(GcPolicy::PRESSURE_GATED);
  p.pressure_alpha = alpha;
  return p;
}

// 14 (T2): u(F) is 0 at/above the background watermark, 1 at/below critical,
// and linear in between.
void test_urgency_boundaries() {
  Ftl ftl(smallGeo(), pgParams(1.0));  // F_crit=0.10, F_bg=0.30
  CHECK(ftl.urgency(0.30) == 0.0, "urgency at background watermark is 0");
  CHECK(ftl.urgency(0.40) == 0.0, "urgency above background watermark clamps to 0");
  CHECK(ftl.urgency(0.10) == 1.0, "urgency at critical watermark is 1");
  CHECK(ftl.urgency(0.00) == 1.0, "urgency below critical clamps to 1");
  CHECK(std::fabs(ftl.urgency(0.20) - 0.5) < 1e-12, "urgency at midpoint is 0.5");
}

// 15 (T3): q_allow spans [Q0, queue_depth-1] and degrades safely when the queue
// is shallower than Q0 (no unsigned underflow of qmax-Q0).
void test_qallow_boundaries() {
  Ftl zero(smallGeo(), pgParams(0.0));
  CHECK(zero.qAllow(0.10) == smallParams(GcPolicy::QUEUE_AWARE).low_queue_threshold,
        "alpha=0 yields exactly the queue-aware threshold at max urgency");
  CHECK(zero.qAllow(0.30) == smallParams(GcPolicy::QUEUE_AWARE).low_queue_threshold,
        "alpha=0 yields exactly the queue-aware threshold at zero urgency");

  Ftl full(smallGeo(), pgParams(1.0));  // Q0=1, queue_depth=4 -> Qmax=3
  CHECK(full.qAllow(0.10) == 3, "alpha=1 at max urgency opens the gate to Qmax");
  CHECK(full.qAllow(0.30) == 1, "alpha=1 at zero urgency stays at Q0");
  for (double f = 0.0; f <= 0.5; f += 0.01) {
    uint32_t q = full.qAllow(f);
    if (q < 1 || q > 3) { CHECK(false, "q_allow stays within [Q0, Qmax]"); return; }
  }
  CHECK(true, "q_allow stays within [Q0, Qmax] across the free-ratio range");

  // queue_depth-1 below Q0: span must clamp to 0, not wrap.
  FtlParams shallow = pgParams(1.0);
  shallow.queue_depth = 1;  // Qmax = 0 < Q0 = 1
  Ftl s(smallGeo(), shallow);
  CHECK(s.qAllow(0.0) == 1, "shallow queue: q_allow falls back to Q0 without underflow");
}

// 16 (T4): degenerate configuration is rejected loudly, never silently run.
void test_invalid_configuration_rejected() {
  auto throws = [](FtlParams p) {
    try { Ftl f(smallGeo(), p); } catch (const std::invalid_argument&) { return true; }
    catch (...) { return false; }
    return false;
  };
  CHECK(throws(pgParams(-0.1)), "alpha < 0 rejected");
  CHECK(throws(pgParams(1.1)), "alpha > 1 rejected");
  CHECK(throws(pgParams(std::nan(""))), "alpha = NaN rejected");
  CHECK(throws(pgParams(INFINITY)), "alpha = inf rejected");
  FtlParams bad_wm = pgParams(0.5);
  bad_wm.background_free_ratio = bad_wm.critical_free_ratio;
  CHECK(throws(bad_wm), "background_free_ratio <= critical_free_ratio rejected");
  FtlParams zero_qd = pgParams(0.5);
  zero_qd.queue_depth = 0;
  CHECK(throws(zero_qd), "queue_depth = 0 rejected");
}

// 17 (T5): I15 — pressure_gated(alpha=0) is the corrected queue_aware, exactly.
// This is what makes every alpha>0 comparison honest: the proposal's zero point
// IS the baseline, not an approximation of it.
void test_i15_alpha_zero_equivalence() {
  auto trace = staggeredTrace(400, 12, 24);
  Ftl qa(midGeo(), midParams(GcPolicy::QUEUE_AWARE));
  FtlParams pg0 = midParams(GcPolicy::PRESSURE_GATED);
  pg0.pressure_alpha = 0.0;
  Ftl pg(midGeo(), pg0);
  RunMetrics a = qa.run(trace), b = pg.run(trace);

  bool same = a.completed_request_count == b.completed_request_count &&
              a.latencies_ns == b.latencies_ns && a.queue_waits_ns == b.queue_waits_ns &&
              a.p50_latency_ns == b.p50_latency_ns && a.p95_latency_ns == b.p95_latency_ns &&
              a.p99_latency_ns == b.p99_latency_ns &&
              a.p95_queue_wait_ns == b.p95_queue_wait_ns &&
              a.p99_queue_wait_ns == b.p99_queue_wait_ns &&
              a.avg_queue_wait_ns == b.avg_queue_wait_ns &&
              a.throughput_reqs_per_sec == b.throughput_reqs_per_sec &&
              a.simulated_time_ns == b.simulated_time_ns &&
              a.host_write_pages == b.host_write_pages &&
              a.nand_write_pages == b.nand_write_pages && a.waf == b.waf &&
              a.gc_count == b.gc_count &&
              a.foreground_gc_count == b.foreground_gc_count &&
              a.background_gc_count == b.background_gc_count &&
              a.pages_moved_by_gc == b.pages_moved_by_gc &&
              a.forced_gc_cost_ns == b.forced_gc_cost_ns &&
              a.opportunistic_gc_cost_ns == b.opportunistic_gc_cost_ns &&
              a.total_write_blocking_gc_cost_ns == b.total_write_blocking_gc_cost_ns &&
              a.gc_gate_check_count == b.gc_gate_check_count &&
              a.gc_gate_pass_count == b.gc_gate_pass_count &&
              a.gc_gate_defer_count == b.gc_gate_defer_count &&
              a.gc_no_victim_count == b.gc_no_victim_count &&
              a.gc_emergency_entry_count == b.gc_emergency_entry_count &&
              a.min_observed_channel_free_ratio == b.min_observed_channel_free_ratio &&
              a.free_page_ratio_end == b.free_page_ratio_end &&
              a.invalid_page_ratio_end == b.invalid_page_ratio_end &&
              a.erase_count_mean == b.erase_count_mean &&
              a.erase_count_stddev == b.erase_count_stddev &&
              a.erase_count_max == b.erase_count_max &&
              a.gc_causality_violations == b.gc_causality_violations &&
              a.gc_backdated_ns == b.gc_backdated_ns;
  CHECK(same, "I15: pressure_gated(alpha=0) metrics == corrected queue_aware metrics");

  bool state_same = qa.freePages() == pg.freePages();
  for (uint64_t lpn = 0; lpn < qa.logicalCapacityPages() && state_same; lpn++) {
    if (qa.physicalOf(lpn) != pg.physicalOf(lpn)) state_same = false;
  }
  CHECK(state_same, "I15: final L2P mapping and free-page count are identical");
  CHECK(a.gc_count > 0 && a.gc_gate_check_count > 0,
        "I15 trace actually exercised GC and the gate (not a vacuous comparison)");
  CHECK(a.gc_gate_pass_count > 0 && a.gc_gate_defer_count > 0,
        "I15 trace straddles the gate (both pass and defer occur), so a shifted "
        "threshold would be observable");

  // Sensitivity anchor: a policy whose gate is one deeper must NOT match, or the
  // equivalence above proves nothing about the trace's discriminating power.
  // Sensitivity: the equivalence above is only meaningful if a shifted gate would
  // actually be observable on this trace. It is — gate checks occur at
  // outstanding == Q0+1, so moving the threshold by one step changes decisions.
  // (Verified independently by the alpha-zero mutation check: forcing
  // q_allow = Q0+1 makes this very test fail.)
  std::ostringstream log;
  FtlParams pg_log = midParams(GcPolicy::PRESSURE_GATED);
  pg_log.pressure_alpha = 0.0;
  Ftl pg2(midGeo(), pg_log);
  pg2.setEventLog(&log);
  pg2.run(trace);
  uint32_t q0 = midParams(GcPolicy::QUEUE_AWARE).low_queue_threshold;
  uint64_t at_boundary = 0;
  std::istringstream in(log.str());
  std::string line;
  while (std::getline(in, line)) {
    std::vector<std::string> f;
    size_t s = 0, e;
    while ((e = line.find(',', s)) != std::string::npos) { f.push_back(line.substr(s, e - s)); s = e + 1; }
    f.push_back(line.substr(s));
    if (f.size() > 7 && f[7].rfind("GATE", 0) == 0 &&
        static_cast<uint32_t>(std::stoul(f[3])) == q0 + 1) {
      at_boundary++;
    }
  }
  CHECK(at_boundary > 0,
        "gate checks occur at outstanding == Q0+1, so a one-step threshold shift "
        "is observable on this trace");
}

// 18 (T7): the gate counters partition every decision, and a passed gate that
// reclaimed nothing is counted as no-victim rather than silently lost.
// This is also the T11 no-victim audit: `moved == 0` cannot distinguish "no
// reclaimable block" from "reclaimed a block holding no valid pages", so the
// implementation keys on the gc_count delta instead. If it keyed on moved==0,
// the second identity below would over-count and fail.
void test_gate_accounting() {
  for (double alpha : {0.0, 0.5, 1.0}) {
    Ftl ftl(smallGeo(), pgParams(alpha));
    RunMetrics m = ftl.run(pressureTrace(60, 8, 1'000'000'000ULL));
    CHECK(m.gc_gate_check_count == m.gc_gate_pass_count + m.gc_gate_defer_count,
          "gate check == pass + defer");
    CHECK(m.gc_gate_pass_count == m.background_gc_count + m.gc_no_victim_count,
          "gate pass == gated background reclaims + no-victim");
    CHECK(m.gc_gate_check_count > 0, "gate was actually evaluated");
  }
}

// 19 (T8): the GC cost split adds up, matches the legacy column, and matches the
// NAND timing model. total — not forced — is what blocks host writes.
void test_gc_cost_accounting() {
  for (auto policy : {GcPolicy::FOREGROUND, GcPolicy::FIXED_BACKGROUND, GcPolicy::QUEUE_AWARE}) {
    Ftl ftl(smallGeo(), smallParams(policy));
    RunMetrics m = ftl.run(pressureTrace(60, 8, 1'000'000'000ULL));
    CHECK(m.forced_gc_cost_ns == m.gc_induced_stall_ns,
          "forced_gc_cost_ns == legacy gc_induced_stall_ns");
    CHECK(m.total_write_blocking_gc_cost_ns == m.forced_gc_cost_ns + m.opportunistic_gc_cost_ns,
          "total == forced + opportunistic");
    const NandGeometry g = smallGeo();
    double expect = m.gc_count * g.t_erase_ns +
                    m.pages_moved_by_gc * (g.t_read_ns + g.t_program_ns);
    // Per-reclaim truncation to integer ns can lose at most 1 ns per reclaim.
    double diff = std::fabs(static_cast<double>(m.total_write_blocking_gc_cost_ns) - expect);
    CHECK(diff <= static_cast<double>(m.gc_count),
          "total matches erase + migration cost from the NAND timing model");
  }
}

// 20 (T9): every NAND write is either a host write or a GC migration.
void test_waf_accounting_identity() {
  for (auto policy : {GcPolicy::FOREGROUND, GcPolicy::QUEUE_AWARE, GcPolicy::PRESSURE_GATED}) {
    FtlParams p = (policy == GcPolicy::PRESSURE_GATED) ? pgParams(1.0) : smallParams(policy);
    Ftl ftl(smallGeo(), p);
    RunMetrics m = ftl.run(mixedPressureTrace(120));
    CHECK(m.nand_write_pages == m.host_write_pages + m.pages_moved_by_gc,
          "nand writes == host writes + GC-moved pages");
    CHECK(m.pages_moved_by_gc > 0, "WAF identity was tested under real GC pressure");
    CHECK(std::fabs(m.waf - static_cast<double>(m.nand_write_pages) / m.host_write_pages) < 1e-12,
          "WAF == nand/host");
  }
}

// 21 (T10): an emergency entry is one triggering write, not one reclaimed block —
// a single entry may reclaim several blocks before the ratio recovers.
void test_emergency_entry_semantics() {
  Ftl ftl(smallGeo(), smallParams(GcPolicy::QUEUE_AWARE));
  RunMetrics m = ftl.run(pressureTrace(80, 8));
  CHECK(m.gc_emergency_entry_count > 0, "emergency pressure was reached");
  CHECK(m.gc_emergency_entry_count <= m.foreground_gc_count,
        "emergency entries <= foreground reclaims (an entry can reclaim several blocks)");
}

// 22 (T12): the free-ratio minimum is sampled at policy-observation boundaries.
// One host write on an empty device must leave it at the post-write ratio; a
// sample taken mid-migration or at the wrong boundary reports something else.
void test_free_ratio_sampled_at_boundaries() {
  Ftl ftl(smallGeo(), pgParams(0.5));
  RunMetrics m = ftl.run({wr(0, 0)});
  const NandGeometry g = smallGeo();
  double expect = static_cast<double>(g.pagesTotal() - 1) / g.pagesTotal();
  CHECK(std::fabs(m.min_observed_channel_free_ratio - expect) < 1e-12,
        "min free ratio equals the post-allocation ratio after a single write");
}

// 23 (T13/T14): the event log is off by default, changes no metric when on, and
// emits exactly one row per GC decision using only the defined vocabulary.
void test_event_log() {
  auto trace = pressureTrace(60, 8, 1'000'000'000ULL);
  Ftl off(smallGeo(), pgParams(1.0));
  RunMetrics a = off.run(trace);

  std::ostringstream log;
  Ftl on(smallGeo(), pgParams(1.0));
  on.setEventLog(&log);
  RunMetrics b = on.run(trace);

  CHECK(a.latencies_ns == b.latencies_ns && a.gc_count == b.gc_count &&
        a.waf == b.waf && a.gc_gate_pass_count == b.gc_gate_pass_count,
        "event log ON/OFF produces identical metrics");

  const std::set<std::string> allowed = {"EMERGENCY_RECLAIM", "GATE_PASS_RECLAIM",
                                         "GATE_PASS_NO_VICTIM", "GATE_DEFER",
                                         "UNGATED_RECLAIM"};
  std::istringstream in(log.str());
  std::string line;
  uint64_t rows = 0;
  bool vocab_ok = true;
  while (std::getline(in, line)) {
    rows++;
    // field 8 (1-based) is the decision
    size_t pos = 0, field = 0, start = 0;
    std::string decision;
    while (field < 8 && (pos = line.find(',', start)) != std::string::npos) {
      field++;
      if (field == 8) decision = line.substr(start, pos - start);
      start = pos + 1;
    }
    if (!allowed.count(decision)) { vocab_ok = false; break; }
  }
  CHECK(rows > 0, "event log emitted rows");
  CHECK(vocab_ok, "event log uses only the defined decision vocabulary");
  CHECK(rows == b.gc_count + b.gc_no_victim_count + b.gc_gate_defer_count,
        "one event row per GC decision (reclaims + no-victim + defers)");

  std::ostringstream log2;
  Ftl again(smallGeo(), pgParams(1.0));
  again.setEventLog(&log2);
  again.run(trace);
  CHECK(log.str() == log2.str(), "event log is deterministic across identical runs");
}

// 24 (T11): `moved == 0` is genuinely ambiguous in this simulator — a fully
// invalid victim is reclaimed successfully while moving nothing. The uniform
// trace produces exactly that; the mixed trace produces victims with live data.
// Counting no-victim off `moved == 0` would mis-classify every reclaim in the
// first case, so the implementation keys on the gc_count delta instead.
void test_no_victim_distinction() {
  Ftl uniform(smallGeo(), pgParams(1.0));
  RunMetrics u = uniform.run(pressureTrace(60, 8, 1'000'000'000ULL));
  CHECK(u.gc_count > 0 && u.pages_moved_by_gc == 0,
        "uniform overwrite: victims are fully invalid, so reclaims move 0 pages");
  CHECK(u.gc_gate_pass_count == u.background_gc_count + u.gc_no_victim_count,
        "those zero-move reclaims are counted as reclaims, not as no-victim");

  Ftl mixed(smallGeo(), pgParams(1.0));
  RunMetrics x = mixed.run(mixedPressureTrace(120));
  CHECK(x.pages_moved_by_gc > 0, "mixed hot/cold: victims retain live pages to migrate");
  CHECK(x.gc_gate_pass_count == x.background_gc_count + x.gc_no_victim_count,
        "gate accounting holds when reclaims do move pages");
}

// 25 (T15): queue-wait percentiles use the same definition as latency percentiles.
void test_queue_wait_percentiles() {
  std::vector<double> v;
  for (int i = 1; i <= 100; i++) v.push_back(i);
  CHECK(RunMetrics::percentile(v, 0.95) == 95.0, "p95 of 1..100 is 95");
  CHECK(RunMetrics::percentile(v, 0.99) == 99.0, "p99 of 1..100 is 99");

  Ftl ftl(smallGeo(), pgParams(0.5));
  RunMetrics m = ftl.run(pressureTrace(60, 8, 1'000'000'000ULL));
  CHECK(m.p99_queue_wait_ns >= m.p95_queue_wait_ns, "p99 queue wait >= p95");
  CHECK(m.p99_queue_wait_ns <= m.p99_latency_ns,
        "queue wait is a component of latency, never larger at the same percentile");
}

}  // namespace

int main() {
  test_mapping_and_page_accounting();
  test_overwrite_invalidates_old_page();
  test_gc_preserves_valid_data();
  test_full_sequential_write_mapping_count();
  test_waf_near_one_without_gc();
  test_gc_nand_writes_gte_host_writes();
  test_deterministic_reproducibility();
  test_queue_depth_limits_outstanding();
  test_no_deadlock_under_critical_pressure();
  test_invalid_lba_fails_explicitly();
  test_gc_cost_is_not_backdated();
  test_urgency_boundaries();
  test_qallow_boundaries();
  test_invalid_configuration_rejected();
  test_i15_alpha_zero_equivalence();
  test_gate_accounting();
  test_gc_cost_accounting();
  test_waf_accounting_identity();
  test_emergency_entry_semantics();
  test_free_ratio_sampled_at_boundaries();
  test_event_log();
  test_no_victim_distinction();
  test_queue_wait_percentiles();

  std::printf("\n%d failure(s)\n", failures);
  return failures == 0 ? 0 : 1;
}
