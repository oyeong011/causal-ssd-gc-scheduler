#!/usr/bin/env python3
"""Generate and freeze the Chapter 5 traces, then record a hash manifest.

Traces are regenerable from (generator, args, seed), but the whole point of the
manifest is that every alpha of a given seed provably ran on the *same bytes* --
a paired comparison is meaningless otherwise.
"""
import hashlib, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results/private/ch5/traces")
MAN = os.path.join(ROOT, "results/private/ch5/manifests/ch5_trace_manifest.json")
GEN = os.path.join(ROOT, "workloads/generator.py")

# Frozen: identical to the Exp1 specification except for the pattern itself.
COMMON = dict(capacity_pages=900000, count=2700000, working_set_frac=1.0, qd=16)
PATTERNS = ["bursty_write", "rand_write"]
SEEDS = range(10)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.dirname(MAN), exist_ok=True)
    entries = []
    for pattern in PATTERNS:
        for seed in SEEDS:
            path = os.path.join(OUT, f"{pattern}_seed{seed}.csv")
            cmd = [sys.executable, GEN, "--pattern", pattern,
                   "--capacity-pages", str(COMMON["capacity_pages"]),
                   "--count", str(COMMON["count"]),
                   "--working-set-frac", str(COMMON["working_set_frac"]),
                   "--qd", str(COMMON["qd"]), "--seed", str(seed), "--out", path]
            if not os.path.exists(path):
                subprocess.run(cmd, check=True, stderr=subprocess.DEVNULL)
            reads = writes = rows = 0
            amin, amax, lmin, lmax = None, None, None, None
            with open(path) as f:
                next(f)
                for line in f:
                    t, op, lba, _, _ = line.rstrip("\n").split(",")
                    rows += 1
                    t, lba = int(t), int(lba)
                    if op == "READ": reads += 1
                    else: writes += 1
                    amin = t if amin is None else min(amin, t)
                    amax = t if amax is None else max(amax, t)
                    lmin = lba if lmin is None else min(lmin, lba)
                    lmax = lba if lmax is None else max(lmax, lba)
            entries.append(dict(pattern=pattern, seed=seed, path=os.path.relpath(path, ROOT),
                                command=" ".join(cmd), trace_sha256=sha256(path),
                                size_bytes=os.path.getsize(path), rows=rows,
                                read_count=reads, write_count=writes,
                                arrival_min_ns=amin, arrival_max_ns=amax,
                                lba_min=lmin, lba_max=lmax, **COMMON))
            print(f"{pattern} seed{seed}: rows={rows} w={writes} r={reads}", file=sys.stderr)
    manifest = dict(
        generator_sha256=sha256(GEN),
        common=COMMON,
        m2_mixed_workload=dict(
            status="REGISTERED BUT NOT RUN",
            reason="unmapped-read / warm-up / write-pressure confound; see "
                   "results/private/ch5/preflight/m2_audit.txt"),
        traces=entries)
    with open(MAN, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"manifest: {MAN} ({len(entries)} traces)", file=sys.stderr)


if __name__ == "__main__":
    main()
