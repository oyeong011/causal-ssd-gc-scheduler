#!/usr/bin/env bash
# Chapter 5 preregistered matrix. Order is fixed: workload -> seed -> alpha.
#
#   P  bursty_write  alpha 0,.25,.5,.75,1  seeds 0-9  = 50 runs
#   M1 rand_write    alpha 0,.5,1          seeds 0-9  = 30 runs
#   M2 mix_70r30w    REGISTERED BUT NOT RUN (see manifest / m2_audit.txt)
#
# Every run records its trace hash, binary hash, commit and config hash so the
# summary can be reconciled against the raw rows afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."

TR=results/private/ch5/traces
OUT=results/private/ch5/raw/ch5_runs.csv
PROV=results/private/ch5/raw/ch5_provenance.csv
EV=results/private/ch5/events
CLI=./build/ftlsim_cli
BIN_HASH=$(sha256sum $CLI | cut -d' ' -f1)
CFG_HASH=$(cat configs/nand.conf configs/ftl_pressure_gated.conf | sha256sum | cut -d' ' -f1)
COMMIT=$(git rev-parse HEAD)

mkdir -p "$EV" "$(dirname "$OUT")"
: > "$OUT"
echo "workload,seed,alpha,trace_sha256,binary_sha256,config_sha256,commit,start_utc,end_utc,exit_code" > "$PROV"
first=1

run_one() {  # run_one <workload> <seed> <alpha> <event_log|"">
  local wl=$1 seed=$2 alpha=$3 ev=$4
  local trace="$TR/${wl}_seed${seed}.csv"
  local th; th=$(sha256sum "$trace" | cut -d' ' -f1)
  local t0; t0=$(date -u +%FT%TZ)
  local args=(--nand configs/nand.conf --ftl configs/ftl_pressure_gated.conf
              --alpha "$alpha" --trace "$trace" --label "${wl}_seed${seed}_a${alpha}")
  [ -n "$ev" ] && args+=(--event-log "$ev")
  local row rc=0
  row=$($CLI "${args[@]}") || rc=$?
  local t1; t1=$(date -u +%FT%TZ)
  if [ $first -eq 1 ]; then echo "workload,seed,alpha,$(echo "$row" | head -1)" >> "$OUT"; first=0; fi
  echo "${wl},${seed},${alpha},$(echo "$row" | tail -1)" >> "$OUT"
  echo "${wl},${seed},${alpha},${th},${BIN_HASH},${CFG_HASH},${COMMIT},${t0},${t1},${rc}" >> "$PROV"
  echo "done ${wl} seed${seed} alpha${alpha}${ev:+ (+event log)}" >&2
}

for seed in 0 1 2 3 4 5 6 7 8 9; do
  for alpha in 0 0.25 0.5 0.75 1.0; do
    ev=""
    # Representative seed only: logging is numerically inert (Chapter 4 T13),
    # so these double as confirmatory runs rather than extra ones.
    [ "$seed" = "0" ] && ev="$EV/bursty_seed0_a${alpha}.csv"
    run_one bursty_write "$seed" "$alpha" "$ev"
  done
done

for seed in 0 1 2 3 4 5 6 7 8 9; do
  for alpha in 0 0.5 1.0; do
    run_one rand_write "$seed" "$alpha" ""
  done
done

gzip -f "$EV"/*.csv
echo "wrote $OUT ($(( $(wc -l < "$OUT") - 1 )) runs)" >&2
