#pragma once
#include <cstdint>
#include <deque>
#include <iosfwd>
#include <string>
#include <vector>

#include "ftlsim/Config.h"
#include "ftlsim/Metrics.h"
#include "ftlsim/Types.h"

namespace ftlsim {

struct NandGeometry {
  uint32_t page_size_bytes;
  uint32_t pages_per_block;
  uint32_t blocks_per_die;
  uint32_t dies_per_channel;
  uint32_t channels;
  double t_read_ns;
  double t_program_ns;
  double t_erase_ns;

  uint64_t blocksTotal() const {
    return static_cast<uint64_t>(blocks_per_die) * dies_per_channel * channels;
  }
  uint64_t pagesTotal() const { return blocksTotal() * pages_per_block; }

  static NandGeometry fromConfig(const Config& c);
};

struct FtlParams {
  double over_provisioning_pct;
  double critical_free_ratio;
  double background_free_ratio;
  uint32_t low_queue_threshold;
  GcPolicy gc_policy;
  uint32_t queue_depth;
  // PRESSURE_GATED only. 0 reproduces QUEUE_AWARE exactly (q_allow == Q0).
  double pressure_alpha = 0.0;

  static FtlParams fromConfig(const Config& c);
};

// Deterministic page-level FTL + NAND block model with three GC policies.
// One instance = one simulation run over one trace with fixed config/seed.
class Ftl {
 public:
  Ftl(NandGeometry geo, FtlParams params);

  // Optional per-decision GC event log. Default off: when unset, no row is
  // formatted and no policy decision or metric changes.
  void setEventLog(std::ostream* os) { event_log_ = os; }

  // u(F): 0 at/above the background watermark, 1 at/below critical.
  double urgency(double free_ratio) const;
  // q_allow(F): Q0 + round(alpha * u(F) * span), span = max(0, queue_depth-1 - Q0).
  // The span, not the base, is scaled — so alpha=0 yields exactly Q0 even in
  // degenerate configs where queue_depth-1 < Q0.
  uint32_t qAllow(double free_ratio) const;

  // Runs the full trace and returns metrics. `outstanding_hint` is filled in
  // by the caller via processRequest's internal admission-window model.
  RunMetrics run(const std::vector<Request>& trace);

  // Cross-checks internal state consistency: free+valid+invalid page counts
  // match block bookkeeping, and l2p/p2l form a bijection on the valid-page
  // set. Used by tests/test_invariants.cc; not called during run() itself
  // (would slow down large sweeps).
  bool validateInvariants(std::string* err = nullptr) const;

  uint64_t freePages() const { return free_pages_; }
  uint64_t logicalCapacityPages() const { return logical_capacity_pages_; }
  // -1 if lpn was never written (or out of range).
  int64_t physicalOf(uint64_t lpn) const { return lpn < l2p_.size() ? l2p_[lpn] : -1; }

 private:
  struct Block {
    uint32_t channel;
    uint16_t erase_count = 0;
    uint16_t valid_count = 0;
    uint16_t invalid_count = 0;
    bool is_free = true;  // fully erased, unused
  };

  NandGeometry geo_;
  FtlParams params_;

  std::vector<Block> blocks_;
  std::vector<PageState> page_state_;
  std::vector<int64_t> l2p_;  // logical page number -> physical page id, -1 if unmapped
  std::vector<int64_t> p2l_;  // physical page id -> lpn, -1 if not valid
  std::vector<std::deque<uint32_t>> free_blocks_per_channel_;
  std::vector<uint32_t> active_block_per_channel_;
  std::vector<uint32_t> active_offset_per_channel_;
  std::vector<double> channel_busy_until_ns_;
  uint32_t write_channel_rr_ = 0;

  uint64_t logical_capacity_pages_ = 0;
  uint64_t free_pages_ = 0;
  // Free blocks are strictly partitioned per channel (never shared), so GC
  // admission decisions must be made on a per-channel free ratio — a global
  // ratio can look healthy while one specific channel is fully exhausted.
  std::vector<uint64_t> free_pages_per_channel_;

  RunMetrics metrics_;

  uint32_t blockOf(uint64_t physical_page) const { return physical_page / geo_.pages_per_block; }
  double freePageRatio() const {
    return static_cast<double>(free_pages_) / geo_.pagesTotal();
  }
  double channelFreeRatio(uint32_t channel) const {
    uint64_t pages_per_channel = geo_.pagesTotal() / geo_.channels;
    return static_cast<double>(free_pages_per_channel_[channel]) / pages_per_channel;
  }

  // Allocates one free physical page on `channel`, advancing the write
  // frontier / pulling a new free block as needed. Never triggers GC itself
  // — callers must ensure a free page exists (checkAndRunGc first).
  uint64_t allocatePage(uint32_t channel);

  void invalidate(uint64_t physical_page);

  // Reclaims exactly ONE victim block on `channel` (greedy min-valid). Returns
  // pages moved. `decision_time_ns` is the causal instant the GC was decided —
  // the post-admission request start, not its arrival — and the cost is charged
  // from max(channel_busy_until, decision_time), never backdated into the past.
  uint32_t runGcOnChannel(uint32_t channel, bool foreground, double decision_time_ns,
                           RunMetrics& m);

  // Foreground/queue-aware/fixed-background admission check, called before
  // servicing a WRITE. May stall (foreground) or steal channel time
  // (background) — both are reflected in channel_busy_until_ns_.
  void checkAndRunGc(uint32_t channel, uint32_t outstanding, double decision_time_ns,
                     RunMetrics& m);

  // Records the per-channel free-ratio minimum. Called only at stable policy
  // observation points (GC admission entry, after a host write's allocation,
  // after a reclaim completes) — never inside valid-page migration, where free
  // pages dip by construction and would report pressure the policy never saw.
  void sampleFreeRatio(uint32_t channel);

  void logEvent(const char* decision, uint32_t channel, double free_before,
                double free_after, int64_t victim_valid, int64_t moved, double cost_ns);

  std::vector<double> min_free_ratio_per_channel_;
  std::ostream* event_log_ = nullptr;
  // Per-request context for the event log only; never read by policy code.
  uint64_t cur_request_index_ = 0;
  double cur_decision_time_ns_ = 0.0;
  uint32_t cur_outstanding_ = 0;
  double cur_urgency_ = -1.0;    // -1 => NA
  double cur_q_allow_ = -1.0;    // -1 => NA
};

}  // namespace ftlsim
