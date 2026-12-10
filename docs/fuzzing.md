# Differential branch coverage and V.90 fuzzing

`make period` remains the deciding reconstruction gate. These opt-in tools
measure input breadth; neither coverage nor a finite clean fuzz run proves
equivalence.

## Source branch coverage

```sh
python3 tools/branchcov.py --self-test
make branchcov
python3 tools/branchcov.py --json build-cov/branches.json
```

`make branchcov` builds and runs the modern instrumented differential suite,
then records reconstructed basic-block totals and branch arms by function.
The standalone command reads existing counters. The JSON retains each
translation-unit instance, its source locations and untaken arms, unique
blob-symbol name correspondence, unmapped symbols, missing runtime data, and
the differential run's separate verdict. Header instantiations can have more
than one measured instance for a blob symbol; these are not deduplicated into
an invented single graph.

These are **source/compiler CFG counts**, not blob block coverage. Optimisation,
inlining and shared tails prevent a name match from identifying blob blocks.
`gcov` provides per-function block totals but not individual unexecuted block
addresses in this format. Untaken branch arms have source line/index locations.

A failing instrumented build or differential run stays nonzero. Available
binaries still supply an explicitly partial coverage report; their failures
are not excused by coverage. Logs live in `build-cov/build.log` and
`build-cov/run-logs/`, and `run.json` carries fixture denominators. No successful
portability count file is written for a failed run. The normal modern link
exception stale check remains active: only the instrumented link invocation
permits an otherwise link-excused fixture to become available.

## Period-guided V.90 component target

```sh
make fuzz FUZZ_ITERATIONS=1000 FUZZ_SEED=1
# Once built, repeat exploration without rebuilding:
python3 tools/fuzz_v90.py run --iterations 1000 --seed 2
# Exact, uninstrumented replay of one saved input:
build/fuzz/v90demprog/replay test/fuzz/corpus/v90demprog/constructed-v90.bin
```

The builder first runs the period `t_v90demprog` fixture. It records the full
compiler/link commands and baseline configuration in
`build/fuzz/v90demprog/manifest.json`, with a source/header fingerprint checked
before runs. It produces two 32-bit executables linked against the blob:
ordinary period replay and period replay with GCC 3.4 arc instrumentation only
on `V90Demodulator.cpp`. It uses no modern floating-point tolerance. Both
executables process every input; instrumentation cannot silently hide a replay
failure. A mismatch or crash stops exploration, preserves the input and logs,
and repeats uninstrumented replay for triage. It is never automatically
classified as an intentional deviation.

The Python controller keeps both targets alive using framed stdin, reads old
GCC arc counters after each completed input, and retains inputs that reach new
counters. It uses deterministic byte mutation and a declared iteration budget;
no AFL/libFuzzer installation is required. Counter IDs are checked against the
GCC 3.4 notes file and remain **instrumentation counters**, not a count of all
CFG edges. Reports include both TU-wide and `progress()` denominators.

The fixed 194-byte format is documented in `test/fuzz/v90demprog.cpp`: one
session selector, a 1–4 call count, and four blocks of 48 signed fixed-point
samples in [-1, 127/128]. Child components are constructed and destroyed on
each input. The receiver itself retains the existing fixture's seeded state
and synthetic inactive peers. Thus this is **synthetic component fidelity**,
not a public modem lifecycle or proof of line-signal reachability. More calls,
new state selectors, or changed transition thresholds need a separate fixture
validity audit: inactive Phase-4/equalizer peers are null.

The controls require A/B/A replay stability, identical reset counter vectors
for the two A cases, sensitivity to a one-call B case, and detection of the
isolated source mutation `samplesInPhase += nofIn` to `samplesInPhase = nofIn`.
The mutant is compiled from a copy under `build/`; reconstruction source is
never edited. `two-call-counter.bin` detects it at the **first** checkpoint
because the existing receiver fixture starts with a seeded counter. Do not
cite it as proof that a two-call lifecycle was necessary.

The initial seed-1 run of 1,003 cases reached 24/635 TU counters and 18/326
`progress()` counters, with no new coverage beyond the seeds. This exposes the
input-model limit: sample mutation in this short Phase-3 window does not reach
the remaining state arms. The 49 surviving `v90demprog` mutations remain open;
this target does not claim to retire them. Extend producer-driven lifecycle
coverage before adding arbitrary internal states. Findings F11516–F11517
record the measurements and limitations.
