#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace ftlsim {

struct RunMetrics {
  uint64_t request_count = 0;
  uint64_t completed_request_count = 0;
  uint64_t simulated_time_ns = 0;

  double throughput_reqs_per_sec = 0.0;
  double avg_latency_ns = 0.0;
  double p50_latency_ns = 0.0;
  double p95_latency_ns = 0.0;
  double p99_latency_ns = 0.0;
  double avg_queue_wait_ns = 0.0;
  double avg_device_service_ns = 0.0;

  uint64_t host_write_pages = 0;
  uint64_t nand_write_pages = 0;
  double waf = 0.0;  // nand_write_pages / host_write_pages

  uint64_t gc_count = 0;
  uint64_t foreground_gc_count = 0;
  uint64_t background_gc_count = 0;
  uint64_t pages_moved_by_gc = 0;
  uint64_t gc_induced_stall_ns = 0;
  // How much GC cost the pre-Chapter-2 accounting (`busy_until += cost`) would
  // have absorbed into already-elapsed time and hidden from every request.
  // Diagnostic only — it quantifies the artifact, it does not cause it.
  uint64_t gc_backdated_ns = 0;
  // Must be 0. Nonzero means a GC completion was scheduled before
  // decision_time + cost, i.e. the causal charge was reverted or broken.
  uint64_t gc_causality_violations = 0;

  // Cost split. Under causal accounting every GC runs on the WRITE path and
  // blocks the write that triggered it, so `total` — not `forced` — is the
  // honest measure of GC interference. forced_gc_cost_ns duplicates the legacy
  // gc_induced_stall_ns column, whose name predates this distinction.
  uint64_t forced_gc_cost_ns = 0;
  uint64_t opportunistic_gc_cost_ns = 0;
  uint64_t total_write_blocking_gc_cost_ns = 0;

  // Gate mechanism counters (QUEUE_AWARE / PRESSURE_GATED only).
  uint64_t gc_gate_check_count = 0;   // F <= F_bg and the queue gate was evaluated
  uint64_t gc_gate_pass_count = 0;    // gate admitted the reclaim (victim or not)
  uint64_t gc_gate_defer_count = 0;   // gate refused: Q > q_allow
  uint64_t gc_no_victim_count = 0;    // admitted but no reclaimable block existed
  uint64_t gc_emergency_entry_count = 0;  // episodes, not blocks: one per triggering write

  // Sampled only at stable policy-observation boundaries (see Ftl::sampleFreeRatio):
  // never mid-migration, where free pages dip transiently by construction.
  double min_observed_channel_free_ratio = 1.0;

  double p95_queue_wait_ns = 0.0;
  double p99_queue_wait_ns = 0.0;

  double free_page_ratio_end = 0.0;
  double invalid_page_ratio_end = 0.0;

  double erase_count_mean = 0.0;
  double erase_count_stddev = 0.0;
  uint32_t erase_count_max = 0;

  // Raw per-request latencies, kept for percentile computation and for
  // free-page-ratio-over-time / GC timeline figures.
  std::vector<double> latencies_ns;
  std::vector<double> queue_waits_ns;

  static double percentile(std::vector<double> v, double p) {
    if (v.empty()) return 0.0;
    std::sort(v.begin(), v.end());
    size_t idx = static_cast<size_t>(p * (v.size() - 1));
    return v[idx];
  }

  void finalizeLatencyStats() {
    if (latencies_ns.empty()) return;
    double sum = 0;
    for (double l : latencies_ns) sum += l;
    avg_latency_ns = sum / latencies_ns.size();
    p50_latency_ns = percentile(latencies_ns, 0.50);
    p95_latency_ns = percentile(latencies_ns, 0.95);
    p99_latency_ns = percentile(latencies_ns, 0.99);
  }

  void finalizeQueueWaitStats() {
    if (queue_waits_ns.empty()) return;
    p95_queue_wait_ns = percentile(queue_waits_ns, 0.95);
    p99_queue_wait_ns = percentile(queue_waits_ns, 0.99);
  }

  static void eraseStats(const std::vector<uint32_t>& erase_counts, double& mean,
                          double& stddev, uint32_t& max_v) {
    if (erase_counts.empty()) {
      mean = stddev = 0;
      max_v = 0;
      return;
    }
    double sum = 0;
    max_v = 0;
    for (auto e : erase_counts) {
      sum += e;
      max_v = std::max(max_v, e);
    }
    mean = sum / erase_counts.size();
    double sq = 0;
    for (auto e : erase_counts) sq += (e - mean) * (e - mean);
    stddev = std::sqrt(sq / erase_counts.size());
  }
};

}  // namespace ftlsim
