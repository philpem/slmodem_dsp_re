###########################################################################
#
#	dsplibs -- reconstruction of slmodemd/dsplibs.o
#
#	Self-contained: this tree never builds from, or writes into,
#	../slmodemd or ../re.  The only thing it reads outside itself is
#	the reference object ref/slmodemd/dsplibs.o.
#
###########################################################################

#
# OVERRIDABLE, so a worktree anywhere can build.  `git worktree add ../name`
# puts the tree beside this one and the relative path resolves, which is why
# sibling worktrees have always worked; a worktree somewhere else does not,
# and one session serialised its whole run believing that ruled out parallel
# trees entirely.  `make BLOB=/abs/path/dsplibs.o` now covers both.
#
# AND IT NO LONGER HAS TO BE PASSED.  Agent worktrees live under
# `.claude/worktrees/`, where `../slmodemd` is `.claude/worktrees/slmodemd` and
# does not exist, so every worktree run died at `No rule to make target
# 'ref/slmodemd/dsplibs.o'` until someone remembered the override.  The default
# is now resolved against the MAIN REPOSITORY rather than against $(CURDIR):
# `--git-common-dir` names the main tree's .git from inside any worktree, which
# is the same trick `prereq` below already uses to find spandsp, and outside a
# git tree the shell prints nothing and this collapses to the old relative
# path.  `?=` is kept, so an explicit BLOB= still wins.
#
# `:=` on the shell-out, so git runs once at parse time and not once per
# expansion.  `make -s print-BLOB` says what it resolved to.
#
GIT_COMMON_DIR := $(shell git rev-parse --git-common-dir 2>/dev/null)
BLOB       ?= ref/slmodemd/dsplibs.o
#
# EXPORTED, because the recipes are not the only thing that opens it.
# `tools/debugaudit.py` and `tools/coverage.py` are invoked with no path and
# default to the sibling one, so `make BLOB=/abs/path phase` used to fail at
# `strings` in any worktree that is not beside slmodemd -- the override
# covered the recipes and not the tools they run.  Both now read $BLOB with
# the same default, and `debugcov`'s sub-make inherits it too.
#
export BLOB

#
# PARALLEL BY DEFAULT, because nobody remembers the flags.
#
# Every object, every test binary and every test RUN is independent -- each
# test links its own copy of everything and touches no shared file -- so
# there is nothing here that wants to be serial.  Measured from clean on 12
# cores:
#
#     make test    27.7 s  ->   6.4 s
#     make phase   75.2 s  ->  26.6 s
#
# `phase` is the inner loop; a session runs it ten to twenty times per
# function, so this is minutes per function rather than seconds.
#
# --output-sync=target groups each recipe's output, or 77 tests interleave
# their PASS lines into nonsense.  It needs GNU make 4.0, and the spelling is
# `target`; `recipe` is not a sync type and make rejects it outright.
#
# `make J=1` for a serial build when a failure needs reading in order, and
# `make J=$(nproc)` when you genuinely have the machine to yourself.
#
# HALF THE CORES, NOT ALL OF THEM, and it is not politeness -- it is a
# correctness constraint on the bench.  This is a development box that also
# drives a REAL-TIME soft modem against live hardware over SIP: slmodemd has
# to produce and consume 9600 samples a second on schedule, and compilers
# occupying every core add scheduling jitter that shows up as sample slips.
# Sixteen calls of a pre-emphasis A/B were taken at load 10-11 and had to be
# discarded (testbench/captures/pab-DISCARDED.txt); the same class of jitter
# is what stopped a pjsua conference bridge carrying a V.34 handshake at all
# (finding 1468).  A build that finishes 20% sooner and invalidates the
# afternoon's measurements is not faster.
#
# It also NESTS.  `tools/toolchain/period.sh` spawns its own compilers and
# halves for exactly this reason -- with `nproc` here that was up to twice the
# machine's worth at once, which is the arithmetic that produced load 42 on
# twelve cores with three agents running.
J          ?= $(shell echo $$(( $$(nproc 2>/dev/null || echo 4) / 2 )) )
J          := $(if $(filter 0,$(J)),1,$(J))
#
# TOP LEVEL ONLY, and the guard is load-bearing.  `-j` set from a makefile is
# FORCED: a sub-make re-reading this file discards the jobserver it inherited
# ("make[1]: warning: -j6 forced in makefile: resetting jobserver mode") and
# starts its own $(J) jobs, so an explicit `make phase -j3` became -j6 in the
# sub-make and the caller's budget was silently doubled.  Measured on an
# eight-tier model: without the guard, `-j3` ran in 2.01 s, which is the -j6
# time; with it, 3.00 s, 2.00 s and 8.01 s for `-j3`, none and `-j1` -- exactly
# the numbers the non-recursive shape gives.  At MAKELEVEL 0 nothing changes.
#
# That matters to `phase` (3521) and to `one` above it, both of which recurse,
# and it matters more than tidiness: six agents each asking for -j3 and each
# getting -j6 is 36 jobs on twelve cores, which is the load the paragraph above
# says invalidates the bench.
ifeq ($(MAKELEVEL),0)
MAKEFLAGS  += -j$(J) --output-sync=target
endif
BUILD      := build

# The reference object forces 32-bit differential testing. `make check64`
# checks native compilation; it does not establish runtime pointer safety,
# native structure layouts or allocation extents.
ARCH32     := -m32
CC         := gcc
CXX        := g++
#
# Header-dependency generation, kept separate so it can be filtered back out.
# `check64` compiles with -fsyntax-only and no -o, and GCC then writes each
# .d beside the Makefile rather than into $(BUILD) -- 62 stray files in the
# working tree after every `make phase`.  They are gitignored, so this was
# untidiness rather than breakage, but the fix is to not emit them.
#
DEPFLAGS   := -MMD -MP
CFLAGS     := -fno-pie -fno-stack-protector -Wall -Wextra -Wno-unused-parameter -g -O2 -Iinclude $(DEPFLAGS)

# The same flags without the dependency generation, for syntax-only passes.
SYNCFLAGS   = $(filter-out $(DEPFLAGS),$(CFLAGS))
SYNCXXFLAGS = $(filter-out $(DEPFLAGS),$(CXXFLAGS))

# Bug-compatibility switch.
#
# The reconstruction fixes defects found in the original ONLY where leaving
# them in would break a working modem, and every such fix is behind this
# define so bit-exactness against the blob remains provable.  Currently one:
# D4, FPM_div's out-of-range table read, which silences an AGC block and drops
# a Bell 103 call (finding 40).
#
# The differential tier defines it -- those tests exist to prove equivalence
# and cannot do that against a fixed build.  Everything else, including the
# interop tier and anyone linking this library for real, gets the fix.
REPRODUCE  := -DDSPLIB_REPRODUCE_BUGS
PYTHON     := python3

# x87 with 80-bit intermediates, matching GCC 3.4.2's -m32 default and the
# blob's own code generation (5300 x87 instructions, zero SSE).  Do not
# change this without re-reading docs/findings.md section 8.
FPFLAGS    := -mfpmath=387

#
# WILDCARDED, all four, because each was a single line that every parallel
# agent had to edit.  Two of them collided in one merge; the CXXTESTS line
# alone was touched by eight batches in one session.  A directory listing
# cannot collide.  Checked equal to the explicit lists they replace -- 67
# sources, 9 C++ sources, 68 tests, 9 C++ tests -- so this is not a change
# in what gets built, only in who has to remember to add to it.
#
SRC        := $(shell find src -name '*.c' | sort)
CXXSRC     := $(shell find src -name '*.cpp' | sort)
# Assembly inputs, kept OUT of $(SRC)/($(CXXSRC) so no existing
# `gcc -fsyntax-only $(SRC)` or interop link line is handed a `.S`.  The
# reference object's only assembly input is `pow.S`; see F11407.
ASRC       := $(shell find src -name '*.S' | sort)
OBJ        := $(patsubst %.c,$(BUILD)/%.o,$(SRC)) \
              $(patsubst %.cpp,$(BUILD)/%.o,$(CXXSRC)) \
              $(patsubst %.S,$(BUILD)/%.o,$(ASRC))

# THE SECOND OBJECT TREE: the same sources built WITH -DDSPLIB_REPRODUCE_BUGS,
# i.e. a faithful reconstruction of the original binary rather than our fixed
# one.  $(OBJ) above is now the FIXED build and is what ships.
#
# Only the differential tier links these.  Those tests exist to prove we behave
# identically to the blob, and they cannot do that against a build carrying
# deliberate fixes the blob does not have -- D4's out-of-range table read in
# FPM_div being the worked example (finding 40).
# Stripped of the leading `src/` exactly as CXXOBJ64 is, so the stem matches
# the $(BUILD)/repro/%.o: src/%.c rule below.
OBJ_REPRO  := $(patsubst src/%.c,$(BUILD)/repro/%.o,$(SRC)) \
              $(patsubst src/%.cpp,$(BUILD)/repro/%.o,$(CXXSRC)) \
              $(patsubst src/%.S,$(BUILD)/repro/%.o,$(ASRC))

# The original was built -fno-exceptions -fno-rtti with no new/delete (zero
# __cxa_*, _Unwind_* or _ZTI* references -- docs/findings.md section 2), so
# match it.
#
# Deliberately NOT -ffloat-store: the original accumulates at 80-bit extended
# precision and rounds once at the end, and -ffloat-store would additionally
# round every intermediate product.  See src/dsp/FloatIIR.cpp.
# -nostdinc++ keeps <stdio.h> and friends resolving to the plain C headers.
# We use none of the C++ standard library (nor did the original), and the
# 32-bit libstdc++ headers are typically absent on a 64-bit host.
# -Wno-invalid-offsetof, and it is not a warning being swept away.  This tree
# pins every object map with `__builtin_offsetof` compile-time assertions, and
# the four `Resampler` classes are polymorphic -- which is a measurement, not a
# choice: the object has four vtables and `Resampler::resample` dispatches
# through one.  A polymorphic class is not standard-layout, so `offsetof` on it
# is "conditionally-supported" and GCC says so once per assertion.  GCC does
# support it, the assertions are the only thing checking the maps, and the
# alternative is 33 warnings out of V90Demodulator.cpp alone.
#
# -fno-lifetime-dse RESTORES A SEMANTIC THE ORIGINAL COMPILER HAD.  Modern GCC
# ends an object's lifetime at the closing brace of its destructor and deletes
# any store to a member that no call follows; GCC 3.4.2 has no such pass, so
# the blob's `~V92EchoCanceller` really does write NULL over the pointer it
# freed last and ours, compiled with the default, does not.  The differential
# test caught it as a four-byte disagreement at +0x04 and nothing else would
# have (finding 1272).  The flag is off by construction in every build this
# tree compares against, so turning it off here narrows the gap rather than
# widening it.
# -fno-sized-deallocation IS -fno-lifetime-dse's ARGUMENT A SECOND TIME:
# withdraw from GCC 13 a feature GCC 3.4.2 never had, so a construct in `src/`
# resolves the way the deciding compiler resolves it.  C++14 added SIZED
# DEALLOCATION, so by default GCC 13 calls `operator delete(void *, size_t)`
# for `delete p` on a class with a destructor -- an undefined `_ZdlPvj` in a
# tree that links no libstdc++, which is the link failure `dsplib/Resampler.h`
# documents and which finding F7816 hit across every test binary at once.
#
# It was patched then with a C++14 `#if` block in each of six `src/pump/v90/`
# files.  Every copy was correct and inert under 3.4.2 -- and it was still
# apparatus sitting inside the reconstruction, which is the one thing the
# period_compat.h rule exists to forbid.  The flag deletes the need instead of
# relocating it: with no sized deallocation to prefer, `delete p` reaches the
# UNSIZED `operator delete` each of those files already defines, and `src/`
# carries no C++14 text at all.  Finding F7900, which measured the move at all
# 200 period objects byte-identical.
CXXFLAGS   := $(CFLAGS) -fno-exceptions -fno-rtti -nostdinc++ \
              -Wno-invalid-offsetof -fno-lifetime-dse -fno-sized-deallocation

# Preserve bare-libm behavior used by reconstruction sources for certain math paths.
CXXFLAGS += -fno-math-errno

# The period math.h supplies the x87 logarithm inline bodies under this
# source profile. Keep fixture/oracle C++ code on the ordinary flags.
#
# -fno-finite-math-only is a measured MODERN-ONLY remedy. Both GCC 3.4.2
# and GCC 14 imply -ffinite-math-only under -ffast-math (the old claim that
# only modern GCC did so was false). Their optimizers USE those assumptions
# differently. Under -ffast-math GCC 14 is
# entitled to assume every operand is finite and folds `!(x >= 0.0f)` to
# `x < 0.0f`, which is FALSE for a NaN where the object takes the branch.
# The object's sources deliberately test unordered values this way
# (V90SdDetector::process's `!(thresh_0c >= ratio)`, Resampler::setNormalizedPhase's
# `!(p >= 0.0f)`, and their kin), so the assumption changes decisions, not
# rounding.  Withdrawing it restores a semantic the deciding compiler had
# without touching `src/`; the period build never receives these flags and is
# unchanged.  Finding F11368.
CXXMATHFLAGS := -ffast-math -fno-finite-math-only

# THE OBJECT'S FILE-LOCAL BINDING, in the host build.  The binding pass made
# a handful of symbols `static` to match the reference's LOCAL records, and
# GCC 13+ then transforms or removes them:
#
#   * `AnalyseDialString` (Dialer.c) is partially inlined to
#     `AnalyseDialString.part.0`; `bValidateEnergyValue` (Fdspkrnl.c) is
#     cloned for constant arguments to `bValidateEnergyValue.constprop.0`.
#     `-fno-partial-inlining -fno-ipa-cp` restores the plain names.
#     `-fno-ipa-cp` and NOT `-fno-ipa-cp-clone` alone -- the clone is made by
#     the earlier constant propagation, not by the clone pass (F11359).
#   * `pGlobalFDSPObj`/`uCorrelationReportsNo` (Fdsp.c), `v34initialbauds`
#     (VpcmFloModem.cpp) and the V.22/V.32 static tables are removed outright
#     because nothing takes their address.  `-fno-toplevel-reorder` keeps
#     them: it withdraws the reordering pass the elimination rides on.
#     F11359 measured `-fno-tree-dce`/`-fno-dce`/`-fkeep-static-consts` and
#     found no flag; `-fno-toplevel-reorder` was not tried there and is the
#     correction.  It is applied PER-TU (the target-specific lines below) and
#     not globally, because globally it ALSO drops a `static` function's
#     regparm(3) convention back to regparm(0), and the fixtures call two of
#     those functions directly.
#
# APPARATUS, not reconstruction: these withdraw transformations the object's
# own GCC 3.4.2 never performed, and they are applied to $(BUILD)/repro -- the
# faithful-original tree the differential fixtures link -- only.  `make period`
# builds its own tree with the period compiler and never sees them.  Never name
# a flag from `src/`; findings F11359 and docs/method/compilers.md.
#
# The header-only template weak copies (Agc, DiffCoder, LowPassFIR, Queue,
# Scrambler, SineWave) are NOT closable this way -- only `-fno-inline` keeps
# them and that changes every translation unit -- so those fixtures are
# declared in tools/linkdiverge.json.  Issue #77.
HOSTPORTFLAGS := -fno-partial-inlining -fno-ipa-cp

# The per-TU half.  A target-specific variable is inherited by that target's
# recipe and nothing else, so the flag reaches exactly the translation unit
# whose static data it preserves and no function's calling convention moves.
$(BUILD)/repro/service/Fdsp.o:          HOSTPORTFLAGS += -fno-toplevel-reorder
$(BUILD)/repro/pump/v22/V22.o:          HOSTPORTFLAGS += -fno-toplevel-reorder
$(BUILD)/repro/pump/v32/V32.o:          HOSTPORTFLAGS += -fno-toplevel-reorder
$(BUILD)/repro/pump/v90/VpcmFloModem.o: HOSTPORTFLAGS += -fno-toplevel-reorder

# v34hsstep.c is the per-dispatch-case fixture for `v34handshak`.  It lives
# here rather than inside one test file because #56-#58 are sixteen tests over
# the same object, and a fixture each of them copies is a fixture sixteen of
# them will drift.  It costs every other binary some .bss and nothing else.
HARNESS    := test/harness/harness.c test/harness/runtime.c \
              test/harness/fakedp.c test/harness/v34hsstep.c \
              test/harness/unwritten.c
HARNESS_OBJ:= $(patsubst %.c,$(BUILD)/%.o,$(HARNESS))
# `v34hsstep.o` calls ref_* symbols, so standalone safety probes link only the
# allocator and comparison support they actually use.
SAFETY_HARNESS := $(BUILD)/test/harness/harness.o $(BUILD)/test/harness/runtime.o

#
# THE MODERN TIER'S FLOAT TOLERANCE, and it is a property of the TIER.
#
# `make period` (GCC 3.4.2-r2) is the reconstruction authority: byte-exact
# against the blob, no allow-list.  The modern tier (GCC 14, x32->x64) is a
# PORTABILITY check -- codegen and x87 rounding legitimately differ -- so an
# exact-bits verdict there measures the compiler, not the source.  The relative
# epsilon below is handed to `diff_eq_float` only, where a call site stated no
# budget of its own; `diff_end` prints how many checks passed only because of
# it.  It is `|a-b| <= eps*max(|a|,|b|)`, never an absolute slack, and it
# reaches no `diff_eq_int` decision, no transcript `strcmp` and no raw
# `diff_eq_obj` byte compare -- those stay hard failures.
#
# IT IS A MAKEFILE-PROVIDED DEFINE AND NOT A `__GNUC__` TEST, which is what
# makes "the period build never receives it" provable.  period_inner.sh
# compiles test/harness/ from its own flag list and cannot see this line;
# `make -n period` and the period compile command are checked in
# docs/method/compilers.md.  The period gate must never be widened, and a
# tolerance is only ever a claim about the MODERN tier.
#
# 1e-6 is ~8 ULP at any binade; the largest measured harness-reachable modern
# divergence is 2 ULP (t_v90cdesign, F11363/F11364).  Tighter would leave a
# rounding-level difference failing; wider would start to hide a real error.
#
HARNESS_FLOAT_TOL := 1e-6
$(HARNESS_OBJ): CFLAGS += -DHARNESS_FLOAT_TOL=$(HARNESS_FLOAT_TOL)

TESTS      := $(basename $(notdir $(wildcard test/unit/t_*.c)))
CXXTESTS   := $(basename $(notdir $(wildcard test/unit/t_*.cpp)))
TESTBIN    := $(addprefix $(BUILD)/test/,$(TESTS) $(CXXTESTS))
# Coverage reads the undefined `ref_*` references from these objects, not
# from the linked executables.  Keeping this explicit makes `make coverage`
# build the entire denominator even after a previous test build stopped early.
TESTOBJ    := $(addprefix $(BUILD)/test/unit/,$(addsuffix .o,$(TESTS) $(CXXTESTS)))

REF        := $(BUILD)/dsplibs_ref.o
GLOBALS    := $(BUILD)/globals.txt
SYMMAP     := $(BUILD)/symmap.txt

#
# THE MIRROR OF $(GLOBALS) FOR OUR OWN TREE.
#
# The reference keeps many tables and datapump entry points file-LOCAL, so the
# reconstruction defines them `static` to match its defined-symbol records.  A
# differential test that names one -- a table it compares element by element,
# a `create`/`process` it drives directly -- then cannot link against the plain
# object: a static definition in one object cannot satisfy another object's
# undefined reference.  This is exactly the problem `symmap.py` solves for the
# blob by globalizing its locals, and the solution here is the same: the test
# binaries link a globalized COPY of each reconstructed object.  The partial
# link is untouched -- it consumes $(OBJ_REPRO) itself, so the candidate keeps
# the LOCAL binding the object has -- and `src/` carries no test-only text.
#
# The name list is generated, not hand-maintained: `testvisible.py` takes the
# LOCAL symbols our objects define, keeps the ones unique across the whole tree
# (a name in two translation units cannot be globalized), and keeps those a
# test source mentions.  A miss would be an undefined reference at link time,
# which is loud.
#
# `make period` MUST NOT DEPEND ON THIS TARGET.  This list is derived from
# $(OBJ_REPRO), the HOST tree, and the period tier exists precisely so that the
# deciding build is done by the container's GCC 3.4.2 -- the CI period job has
# no host 32-bit development headers at all.  period.sh therefore generates the
# same list from the PERIOD objects after its compile stage and globalizes from
# that; this target serves `make test`/`make one` only.
TESTVISIBLE  := $(BUILD)/test_visible.txt
# GCC 4+ mangles an INTERNAL-LINKAGE C++ variable (`_ZL10entFiltNum`) where
# GCC 3.4.2 -- the object's own compiler -- emits the plain name.  A test names
# the author's plain name, so the host test-host copy is renamed first.  The
# period objects already carry the plain name, so this file is empty there.
TESTREDEFINE := $(BUILD)/test_redefine.txt
TESTHOST_OBJ := $(patsubst $(BUILD)/repro/%.o,$(BUILD)/testhost/%.o,$(OBJ_REPRO))

# dsplibs.o predates modern hardening defaults: it wants an executable stack
# and has relocations in .rodata, which a PIE link cannot satisfy.  Both are
# properties of the 2003 reference object, not of anything we build, so relax
# them for test binaries only.
LDFLAGS    := -no-pie -Wl,-z,noexecstack,-z,notext

.PHONY: firewall strings offsets refs all test safety check64 docs clean interop capture coverage worklist debugcov phase portability phase-full blobfix blobfix-check onedef vendor banners period linkexc

# Keep intermediates: chained implicit rules otherwise delete them, forcing a
# full rebuild on every invocation.
.SECONDARY:

all: $(TESTBIN)

# --- reference object -----------------------------------------------------
#
# Rename every symbol the blob defines to ref_*, plus the stateful imports.
# tools/symmap.py refuses to run if an import is unclassified, so a future
# blob revision cannot silently gain a shared-state callback.

$(SYMMAP): tools/symmap.py $(BLOB) | $(BUILD)
	$(PYTHON) tools/symmap.py $(BLOB) --globals $(GLOBALS) -o $@

#
# TWO PASSES, because a symbol the object keeps file-local cannot be renamed
# while it is local -- and this tree said for a long time that it therefore
# could not be aliased at all.  It can: --globalize-symbols promotes them,
# then --redefine-syms sees ordinary globals.  That is 241 symbols, 15 of
# them functions already reconstructed here -- call_run, b103_process,
# v23_process, v8_process among them -- which had no ref_ alias and were
# reachable only through a caller.  Ten names are used by more than one
# translation unit and stay local; symmap.py names them each run.
#
# `tools/refrename.py` IS A PREREQUISITE, and leaving it out cost three
# separate people an hour each this round.  The recipe runs it, so a change to
# it must rebuild the reference object -- and when it does not, `make period`
# reports `0 passed, 157 failed` with every binary dying on a message that
# names a `.gnu.linkonce.r.*` vtable section and nothing else.  It reads
# exactly like "the merge broke everything", and the fix is `rm $(REF)`.
# Finding 1387.
#
# THE TWO `Vparser` STUBS COME OUT WEAK, and that is the only way the blob's
# `loadParams` can be observed at all.  `V90Parameters::loadParams` is 295
# calls to `Vparser_read_int`/`Vparser_read_float` and nothing else, and in
# the reference object BOTH the caller and the callee live in the same file --
# so the reference is not undefined at link time and `ld --wrap` cannot see
# it.  That is measured, not assumed: a two-function object linked with
# `--wrap=foo` calls the real `foo`, and the same object with `foo` weakened
# takes a strong definition from elsewhere.  Finding 6400, which supersedes
# 879's recommendation of `--wrap` for this job.
#
# Weakening changes no instruction and no address; it changes which definition
# wins if another object supplies one.  Exactly one binary does --
# `t_v90loadparams` -- and it asserts that its override took effect by
# requiring 295 logged calls, so a weakening that silently stopped working
# fails loudly rather than reporting a clean sequence of nothing.  Every other
# binary links the blob's own three-byte stubs, unchanged.
VPARSER_WEAK := --weaken-symbol=ref_Vparser_read_int \
                --weaken-symbol=ref_Vparser_read_float

# Observe lifecycle-produced request bytes in t_faxctlrequests. The blob's
# adapter table and callees share one object, so --wrap cannot interpose them.
# Only that fixture supplies these strong adapters; each records the request
# then forwards to the original upper-case control endpoint. Other fixtures
# retain the blob adapters. No instruction or relocation addend is changed.
FAX_ADAPTER_WEAK := --weaken-symbol=ref_v17tx_control \
                    --weaken-symbol=ref_v17rx_control \
                    --weaken-symbol=ref_v29rx_control \
                    --weaken-symbol=ref_v27rx_control

# `Makefile` IS A PREREQUISITE, for finding 1387's reason one level up: the
# weakening above is a recipe flag, not an input file, so an edit to it left a
# stale reference object with STRONG stubs and the one binary that overrides
# them died on `multiple definition of ref_Vparser_read_int`.  Loud, so not
# 1387's silent class -- but the fix is the same and costs one objcopy.
$(REF): $(SYMMAP) $(BLOB) tools/refrename.py Makefile
	objcopy --globalize-symbols=$(GLOBALS) $(BLOB) $(BUILD)/dsplibs_glob.o
	objcopy --redefine-syms=$(SYMMAP) $(VPARSER_WEAK) $(FAX_ADAPTER_WEAK) \
	        $(BUILD)/dsplibs_glob.o $@
	@# The blob's linkonce sections carry the SAME names our objects would
	@# use if built by the period compiler, and linkonce keeps only the
	@# first of a name -- so ours would silently discard the blob's copy and
	@# every ref_ alias inside it.  Finding 349.
	python3 tools/refrename.py $@

# --- compilation ----------------------------------------------------------

# NO $(REPRODUCE) HERE.  This is the DEFAULT tree and it carries our fixes --
# that is the whole point of the split, and it is what the interop tier, the
# bench hybrid and anyone linking this library for real will get.  The faithful
# variant is $(BUILD)/repro below.  Every `#ifdef DSPLIB_REPRODUCE_BUGS` site
# therefore marks a fix we added that the original does not have.
$(BUILD)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(FPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD)/%.o: %.cpp Makefile
	@mkdir -p $(dir $@)
	$(CXX) $(ARCH32) $(FPFLAGS) $(CXXFLAGS) $(if $(filter src/%,$<),$(CXXMATHFLAGS)) -c $< -o $@

$(BUILD)/%.o: %.S
	@mkdir -p $(dir $@)
	@# GCC's C front end records a FILE symbol under the BASENAME, but the
	@# assembler records the path as given.  Pass `pow.S` from its own
	@# directory so the FILE record is spelled `pow.S`, not `src/core/pow.S`
	@# (F11407); `as` has no flag that strips it.
	cd $(dir $<) && $(CC) $(ARCH32) -c $(notdir $<) -o $(abspath $@)

# The faithful-original tree.  Same sources, same flags, plus $(REPRODUCE).
# Pattern-matched on src/ specifically so it cannot collide with $(BUILD)/%.o
# above -- the two would otherwise both match $(BUILD)/repro/foo.o.
$(BUILD)/repro/%.o: src/%.c
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(FPFLAGS) $(CFLAGS) $(HOSTPORTFLAGS) $(REPRODUCE) -c $< -o $@

$(BUILD)/repro/%.o: src/%.S
	@mkdir -p $(dir $@)
	cd $(dir $<) && $(CC) $(ARCH32) $(REPRODUCE) -c $(notdir $<) -o $(abspath $@)

$(BUILD)/repro/%.o: src/%.cpp Makefile
	@mkdir -p $(dir $@)
	$(CXX) $(ARCH32) $(FPFLAGS) $(CXXFLAGS) $(HOSTPORTFLAGS) $(CXXMATHFLAGS) $(REPRODUCE) -c $< -o $@

# The test-only globalized copies.  See the $(TESTVISIBLE) note above: the
# partial link reads $(BUILD)/repro directly, so nothing here reaches the
# candidate.  `objcopy` ignores a listed name an object does not define, so the
# one tree-wide list applies to every object.
$(TESTVISIBLE) $(TESTREDEFINE) &: tools/testvisible.py $(OBJ_REPRO)
	@$(PYTHON) tools/testvisible.py --objects $(BUILD)/repro --tests test \
		-o $(TESTVISIBLE) --redefine $(TESTREDEFINE)

$(BUILD)/testhost/%.o: $(BUILD)/repro/%.o $(TESTVISIBLE) $(TESTREDEFINE) Makefile
	@mkdir -p $(dir $@)
	objcopy --redefine-syms=$(TESTREDEFINE) $< $@.redef
	objcopy --globalize-symbols=$(TESTVISIBLE) $@.redef $@
	rm -f $@.redef

# A D302 lookup can read beyond the named three-short table. Bind only the
# test-host function's read to the reference memory environment; table exports
# and fixture table comparisons retain their own ordinary definitions.
$(BUILD)/testhost/pump/v32/V32dec.o: $(BUILD)/repro/pump/v32/V32dec.o $(BUILD)/repro/pump/v32/v32dec_tables.o $(TESTVISIBLE) $(TESTREDEFINE) tools/testtable_context.py tools/test_table_binding.py Makefile
	@mkdir -p $(dir $@)
	objcopy --redefine-syms=$(TESTREDEFINE) $< $@.redef
	objcopy --globalize-symbols=$(TESTVISIBLE) $@.redef $@.unbound
	@$(PYTHON) tools/testtable_context.py default $@.unbound $(BUILD)/repro/pump/v32/v32dec_tables.o $@ > $@.binding.json
	rm -f $@.redef $@.unbound

$(BUILD)/context/d302/source.o $(BUILD)/context/d302/ref.o &: $(BUILD)/testhost/pump/v32/V32dec.o $(REF) tools/testtable_context.py tools/test_table_binding.py
	@mkdir -p $(BUILD)/context/d302
	@$(PYTHON) tools/testtable_context.py d302 $(BUILD)/testhost/pump/v32/V32dec.o $(REF) $(BUILD)/context/d302 > $(BUILD)/context/d302/binding.json

# FP_Pow preserves the original seventh read beyond its six-word table.
# Only test-host lookup operands share the reference memory environment.
$(BUILD)/testhost/dsp/FP_math.o: $(BUILD)/repro/dsp/FP_math.o $(REF) $(TESTVISIBLE) $(TESTREDEFINE) tools/testtable_context.py tools/test_table_binding.py Makefile
	@mkdir -p $(dir $@)
	objcopy --redefine-syms=$(TESTREDEFINE) $< $@.redef
	objcopy --globalize-symbols=$(TESTVISIBLE) $@.redef $@.unbound
	@$(PYTHON) tools/testtable_context.py fp-pow $@.unbound $(REF) $@ > $@.binding.json
	rm -f $@.redef $@.unbound

$(BUILD)/context/fp-pow-seventh/source.o $(BUILD)/context/fp-pow-seventh/ref.o &: $(BUILD)/testhost/dsp/FP_math.o $(REF) tools/testtable_context.py tools/test_table_binding.py
	@mkdir -p $(BUILD)/context/fp-pow-seventh
	@$(PYTHON) tools/testtable_context.py fp-pow-seventh $(BUILD)/testhost/dsp/FP_math.o $(REF) $(BUILD)/context/fp-pow-seventh > $(BUILD)/context/fp-pow-seventh/binding.json

# Linked with $(CC), not $(CXX): the C++ WE have written is -fno-exceptions
# -fno-rtti with no virtuals and no new/delete, so nothing needs libstdc++ --
# which is just as well, since the 32-bit one is often not installed alongside
# a 64-bit toolchain.
#
# This used to add "exactly as the original was built", and that clause was
# wrong about virtuals.  The original has four vtables -- Resampler,
# V90Resampler, ResamplerTiming, ResamplerTimingOffset -- and the dispatch is
# live rather than vestigial: V90Resampler::resample overrides
# Resampler::resample, and Resampler::timingCorrection is a one-byte `ret`,
# an empty base implementation for derived classes to replace.
#
# The rest of the clause stands, and the absence of typeinfo is what proves
# it: zero _ZTI/_ZTS alongside four vtables is exactly what -fno-rtti WITH
# virtual functions emits.  Zero __cxa_*, _Unwind_*, _Znw*, _Zdl*, _ZdaPv too.
# So exceptions, RTTI and new/delete are all still correctly described above,
# and the link still needs no libstdc++.
#
# It matters for layout, not for the build: a virtual class carries a vptr at
# offset 0, so every member of those four sits four bytes further along than a
# non-virtual reading of the disassembly would put it.  A struct that is right
# in size and wrong by four in every offset passes a size check and fails
# everything else.  tools/cppstruct.py flags this without going near a vtable:
# a destructor listed with a D0 variant is a deleting destructor, which GCC
# emits only for a virtual one.  Finding 228.
# $(OBJ_REPRO), NOT $(OBJ).  These are the differential tests: they exist to
# prove our source behaves identically to the blob, and they cannot do that
# against a build carrying deliberate fixes the blob does not have.  If this
# ever reverts to $(OBJ) the tier fails loudly rather than quietly passing --
# which is the right failure mode, and is why the split is safe.
#
# PER-BINARY LINK FLAGS, in `test/unit/<name>.ldflags`.  One test needs
# link-time interposition on a function OUR side calls across a translation
# unit (`--wrap` works there; see the $(REF) recipe for the half where it does
# not), and putting that on the shared link line would make all 92 binaries
# demand a `__wrap_` definition.  A binary with no such file reads nothing and
# links exactly as before.
#
# `tools/toolchain/period_inner.sh` READS THE SAME FILE.  Two link lines that
# can disagree is the shape of defect this tree keeps finding, so there is one
# source of the flags and both tiers take it from there.
TESTLDFLAGS = $(shell cat test/unit/$(notdir $@).ldflags 2>/dev/null)
#
# Per-test C++ compile flags, the same idea one step earlier.  A fixture that
# instantiates a source-profile template must be compiled under the source's
# math flags or it builds a different function from the one it is testing:
# `t_dspmath` calls `sinc`, whose body depends on `-ffast-math`.
#
TESTCXXFLAGS = $(shell cat test/unit/$(basename $(notdir $@)).cxxflags 2>/dev/null)
# An optional per-test flags file is not a pattern prerequisite (make cannot
# name a file that need not exist), so the one that does gets an explicit
# prerequisite-only rule.
$(BUILD)/test/unit/t_dspmath.o: test/unit/t_dspmath.cxxflags

# THE LINK GOES THROUGH tools/linkdiverge.py, and it is not a convenience.
# A fixture that names a symbol the period object emits and the modern object
# does not cannot link, and the honest handling is a DECLARED exception rather
# than a stub binary or a tolerance.  The wrapper links exactly as before when
# the fixture links; when it does not, it excuses the fixture only if the
# linker's undefined set is covered by tools/linkdiverge.json and every error
# is an undefined reference.  An excused fixture produces no binary and is
# never run -- `make test` prints LINK-EXCUSED and counts it.  `make period`
# does not consult the register.  Finding F11359, issue #82.
$(BUILD)/test/%: $(BUILD)/test/unit/%.o $(TESTHOST_OBJ) $(HARNESS_OBJ) $(REF)
	@mkdir -p $(dir $@)
	@$(PYTHON) tools/linkdiverge.py $(LINKDIVERGE_FLAGS) --test $* -- \
	    $(CC) $(ARCH32) $(LDFLAGS) $(TESTLDFLAGS) -o $@ $^ -lm

# The synthetic D302 fixture supplies its own backing storage. Keep every
# other test-host object, replacing exactly V32dec and the reference input.
$(BUILD)/test/t_v32d302: $(BUILD)/test/unit/t_v32d302.o $(filter-out $(BUILD)/testhost/pump/v32/V32dec.o,$(TESTHOST_OBJ)) $(HARNESS_OBJ) $(BUILD)/context/d302/source.o $(BUILD)/context/d302/ref.o
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) $(TESTLDFLAGS) -o $@ $^ -lm

$(BUILD)/test/t_fp_pow_seventh: $(BUILD)/test/unit/t_fp_pow_seventh.o $(filter-out $(BUILD)/testhost/dsp/FP_math.o,$(TESTHOST_OBJ)) $(HARNESS_OBJ) $(BUILD)/context/fp-pow-seventh/source.o $(BUILD)/context/fp-pow-seventh/ref.o
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) $(TESTLDFLAGS) -o $@ $^ -lm

$(BUILD)/test/unit/%.o: test/unit/%.c
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(FPFLAGS) $(CFLAGS) $(REPRODUCE) -Itest/harness -c $< -o $@

$(BUILD)/test/unit/%.o: test/unit/%.cpp Makefile
	@mkdir -p $(dir $@)
	$(CXX) $(ARCH32) $(FPFLAGS) $(CXXFLAGS) $(TESTCXXFLAGS) $(REPRODUCE) -Itest/harness -c $< -o $@

# Safety checks exercise deliberately fixed paths without defining
# DSPLIB_REPRODUCE_BUGS. Their expected values are source contracts,
# not differential claims.
$(BUILD)/safety/t_iir_sections: test/safety/t_iir_sections.c $(BUILD)/src/dsp/fpm_iir.o
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) -Iinclude -o $@ $^

.PHONY: check-iir-sections
check-iir-sections: $(BUILD)/safety/t_iir_sections
	@./$(BUILD)/safety/t_iir_sections

safety: check-iir-sections

$(BUILD)/safety/t_alloc_sizes: test/safety/t_alloc_sizes.c $(OBJ) $(SAFETY_HARNESS)
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) -Iinclude -Itest/harness -o $@ $^ -lm

# Same component cases as the differential test, with the repaired source.
# The reference remains linked to establish the original's quiet-input bug.
$(BUILD)/safety/t_v34info0carrier: test/unit/t_v34info0carrier.c $(OBJ) $(HARNESS_OBJ) $(REF)
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) -DINFO0_REPAIRED -Iinclude -Itest/harness -o $@ $^ -lm

.PHONY: check-info0-carrier
check-info0-carrier: $(BUILD)/safety/t_v34info0carrier
	@./$(BUILD)/safety/t_v34info0carrier

# The negative control for the modern float tolerance: a detector that cannot
# fail is a dead detector (F134/F2401).  It links only the comparison support,
# needs no reconstruction and no blob, and is ADAPTIVE -- under
# -DHARNESS_FLOAT_TOL a 1-ULP pair must pass and a beyond-eps pair must still
# fail; without the define both must fail.  It prints its own denominator.
$(BUILD)/safety/t_float_tol: test/safety/t_float_tol.c $(SAFETY_HARNESS)
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) -Iinclude -Itest/harness -o $@ $^ -lm

# The negative control for the field-typed object comparison
# (diff_eq_obj_float_): a float perturbed beyond the tolerance must still
# fail, and a changed index, flag or non-float tail word must still fail.  It
# is adaptive -- a 1-ULP float passes only under -DHARNESS_FLOAT_TOL -- and
# prints its own denominator.  It drives harness_float_tol_fixture for every
# pure-relative budget the sinc/FIR fixtures name (5e-5, 1e-4, 1.5e-2, 5e-2)
# AND harness_float_tol_fixture_mixed for every mixed abs+rel budget
# (1e-6/1e-4, 1e-6/5e-5, 1e-5/1.5e-2, 1e-4/5e-2), so each widened budget has
# its own beyond-budget, changed-decision and zero-reference control; both
# setters are inert without the define, which is the period arm.
$(BUILD)/safety/t_field_typed: test/safety/t_field_typed.c $(SAFETY_HARNESS)
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(LDFLAGS) -Iinclude -Itest/harness -o $@ $^ -lm

$(BUILD)/safety/t_region_float: test/safety/t_region_float.cpp $(BUILD)/test/harness/harness.o test/harness/region_float_graph.h
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(CXXFLAGS) $(LDFLAGS) -Itest/harness -o $@ $(filter-out %.h,$^) -lm

$(BUILD)/safety/harness_exact.o: test/harness/harness.c test/harness/harness.h
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(CFLAGS) -Itest/harness -c $< -o $@

$(BUILD)/safety/t_region_float_exact: test/safety/t_region_float.cpp $(BUILD)/safety/harness_exact.o test/harness/region_float_graph.h
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(CXXFLAGS) $(LDFLAGS) -Itest/harness -o $@ $(filter-out %.h,$^) -lm

$(BUILD)/safety/t_numeric_storage: test/safety/t_numeric_storage.c $(BUILD)/test/harness/harness.o
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(CFLAGS) $(LDFLAGS) -Itest/harness -o $@ $^ -lm

$(BUILD)/safety/t_numeric_storage_exact: test/safety/t_numeric_storage.c $(BUILD)/safety/harness_exact.o
	@mkdir -p $(dir $@)
	$(CC) $(ARCH32) $(CFLAGS) $(LDFLAGS) -Itest/harness -o $@ $^ -lm

$(BUILD)/safety/harness_modern64.o: test/harness/harness.c test/harness/harness.h
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -m64 -DHARNESS_FLOAT_TOL=$(HARNESS_FLOAT_TOL) -Itest/harness -c $< -o $@

$(BUILD)/safety/harness_exact64.o: test/harness/harness.c test/harness/harness.h
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -m64 -Itest/harness -c $< -o $@

$(BUILD)/safety/t_numeric_storage64: test/safety/t_numeric_storage.c $(BUILD)/safety/harness_modern64.o
	$(CC) $(CFLAGS) -m64 $(LDFLAGS) -Itest/harness -o $@ $^ -lm

$(BUILD)/safety/t_numeric_storage_exact64: test/safety/t_numeric_storage.c $(BUILD)/safety/harness_exact64.o
	$(CC) $(CFLAGS) -m64 $(LDFLAGS) -Itest/harness -o $@ $^ -lm

$(BUILD)/safety/t_fax_pointer64: test/safety/t_fax_pointer64.c src/fax/faxvmi.c src/fax/Vmi_v21.c src/fax/faxvmi_null.c $(wildcard include/dsplib/*.h)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -m64 $(LDFLAGS) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ test/safety/t_fax_pointer64.c src/fax/faxvmi.c src/fax/Vmi_v21.c src/fax/faxvmi_null.c

$(BUILD)/safety/t_class1_pointer64: test/safety/t_class1_pointer64.c src/fax/class1.c $(wildcard include/dsplib/*.h)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -m64 $(LDFLAGS) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ test/safety/t_class1_pointer64.c src/fax/class1.c

.PHONY: safety-class1-pointer64
safety-class1-pointer64: $(BUILD)/safety/t_class1_pointer64
	@./$(BUILD)/safety/t_class1_pointer64

.PHONY: safety-fax-pointer64
safety-fax-pointer64: $(BUILD)/safety/t_fax_pointer64
	@./$(BUILD)/safety/t_fax_pointer64

# Native runtime component check, separate from syntax-only check64 and period.
V90_PARAMETERS64_SRC := src/pump/v90/V90PreFilter.cpp \
 src/pump/v90/V90Parameters.cpp src/pump/v90/V90Phase2Info.cpp \
 src/pump/v90/V90PreFilterCoeffType1.cpp src/pump/v90/V90PreFilterCoeffType2.cpp \
 src/pump/v90/V90PreFilterCoeffType3.cpp src/pump/v90/V90PreFilterRefLoops.cpp \
 src/dsp/FloatFIR.cpp src/core/Vparser.c
$(BUILD)/safety/t_v90_parameters64: test/safety/t_v90_parameters64.cpp $(V90_PARAMETERS64_SRC) $(wildcard include/dsplib/*.h)
	@mkdir -p $(@D)
	$(CXX) $(CXXFLAGS) -m64 $(LDFLAGS) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ test/safety/t_v90_parameters64.cpp $(V90_PARAMETERS64_SRC) -lm

.PHONY: safety-v90-parameters64
safety-v90-parameters64: $(BUILD)/safety/t_v90_parameters64
	@./$(BUILD)/safety/t_v90_parameters64

safety: safety-class1-pointer64 safety-fax-pointer64 firewall strings offsets refs $(BUILD)/safety/t_alloc_sizes \
        $(BUILD)/safety/t_v34info0carrier \
        $(BUILD)/safety/t_float_tol $(BUILD)/safety/t_field_typed \
        $(BUILD)/safety/t_region_float $(BUILD)/safety/t_region_float_exact \
        $(BUILD)/safety/t_numeric_storage $(BUILD)/safety/t_numeric_storage_exact \
        $(BUILD)/safety/t_numeric_storage64 $(BUILD)/safety/t_numeric_storage_exact64
	@./$(BUILD)/safety/t_alloc_sizes
	@./$(BUILD)/safety/t_v34info0carrier
	@./$(BUILD)/safety/t_float_tol
	@./$(BUILD)/safety/t_field_typed
	@./$(BUILD)/safety/t_region_float
	@./$(BUILD)/safety/t_region_float_exact
	@./$(BUILD)/safety/t_numeric_storage
	@./$(BUILD)/safety/t_numeric_storage_exact
	@./$(BUILD)/safety/t_numeric_storage64
	@./$(BUILD)/safety/t_numeric_storage_exact64
	@python3 -m unittest discover -s test/safety -p test_gccdiverge.py -v

# Observer probes for the measured GCC 14 ILP32 profile, not a period gate
# or an exemption validator. A changed baseline must fail these controls.
.PHONY: safety-p4dnan-gcc14
safety-p4dnan-gcc14: $(BUILD)/test/t_v90p4dnan
	@DSPLIB_P4DNAN_BINARY="$(abspath $(BUILD)/test/t_v90p4dnan)" python3 -m unittest discover -s test/safety -p test_v90p4dnan_fixture.py -v

$(BUILD):
	@mkdir -p $(BUILD)

# --- targets --------------------------------------------------------------

#
# THE INNER LOOP.  A named function batch usually touches only a few binaries,
# while the phase boundary runs the whole period differential.  This builds and
# runs only what you name:
#
#     make one T=t_v90jd
#     make one T="t_v90jd t_v92jd"
#
# It runs the cheap correctness gates too -- firewall, strings, offsets, refs
# are seconds, and they are the ones that catch a licence leak or an invented
# literal early.  It does NOT run check64, interop, coverage or debugcov.
#
# `make phase` before every commit regardless.  This is for the twenty runs
# between commits, not the one that decides.
#
#
# Ask make what a variable expands to, rather than having tools grep this
# file for it.  debugcov.py did, with a regex for
# `^TESTS\s*:=(.*)$`, and the moment TESTS became a wildcard expression they
# got the expression as text and tried to build a target called
# `$(basename`.  A tool that parses a Makefile is a tool that breaks when the
# Makefile is edited.
#
#     make print-TESTS
#
print-%:
	@echo '$($*)'

one: firewall strings offsets refs
	@test -n "$(T)" || { echo "usage: make one T=t_name [T=...]"; exit 1; }
	@$(MAKE) --no-print-directory $(addprefix $(BUILD)/test/,$(T))
	@rc=0; for t in $(T); do \
	    if [ -x ./$(BUILD)/test/$$t ]; then ./$(BUILD)/test/$$t || rc=1; \
	    else $(PYTHON) tools/linkdiverge.py --run $$t || rc=1; fi; \
	done; exit $$rc

#
# EVERY TEST IS ITS OWN TARGET, so `make -j` runs them in parallel as well as
# building them in parallel.  A serial shell loop over $(TESTBIN) does not
# care how many cores there are, and the 77 binaries are wholly independent:
# each links its own copy of everything and touches no shared file.
#
# Measured on 12 cores, from clean:
#
#     build   18.5 s serial   ->  3.3 s at -j12
#     run      7.7 s serial   ->  1.4 s at -j12
#
# NO STAMP FILES.  The obvious version records a `.ran` marker so a passing
# test is not re-run, which turns `make test` into something that can report
# success without having executed anything -- the exact failure this tree
# keeps finding in its own checks.  These are phony, so they always run.
#
# Use `--output-sync=recipe` with -j or the PASS lines interleave; `make
# phase` sets it for you.
#
RUNTESTS := $(addprefix run-,$(TESTS) $(CXXTESTS))
.PHONY: $(RUNTESTS)
#
# Through tools/gccdiverge.py rather than bare, so that a site where MODERN
# GCC provably cannot reproduce the object can be declared instead of being
# forced from the source.  The register is empty by default and the wrapper
# is then exactly `./$<` with an extra process; see that tool for the
# discipline, and docs/method/compilers.md for why it exists at all.
#
# A fixture tools/linkdiverge.py has declared link-excused has NO binary, so
# it cannot go through gccdiverge.  The `else` reports the declared exception
# and nothing else; a missing binary that is NOT declared still fails.
#
# `make period` has NO allow-list and is not getting one.
#
$(RUNTESTS): run-%: $(BUILD)/test/%
	@if [ -x ./$< ]; then $(PYTHON) tools/gccdiverge.py $* ./$<; \
	 else $(PYTHON) tools/linkdiverge.py --run $*; fi

test: firewall strings offsets refs $(RUNTESTS)

#
# THE COVERAGE-GUIDED DIFFERENTIAL FUZZ TARGET (libFuzzer).  This is a
# SEPARATE harness binary, apparatus (`test/fuzz/`), and is deliberately NOT
# part of `make period`: the period gate is the reconstruction authority and
# stays untouched, while this fuzzer is the frontier-handoff section 5
# candidate B brought to a running tool.  See test/fuzz/t_fuzzcov.cpp for
# what it drives and why.
#
# THE TOOLING.  clang + the libFuzzer runtime; pinned clang-19 is the
# compiler (Debian 13 trixie ships clang-19.1.7; record its version -- a
# different clang can change coverage counters and CmpTrace behaviour).  The
# target is 32-bit because it links the blob's i386 `ref_*` object.
#
# THE ONE NON-OBVIOUS DEPENDENCY.  The libFuzzer runtime is itself C++ and
# needs a 32-bit libstdc++.  The host here has none (no g++-multilib), so it
# is extracted once from the PINNED modern container
# `slmodem-modern:24.04` (which carries g++-13-multilib) into
# $(FUZZ_DIR)/libstdc++32.a, then linked by explicit path with -nostdlib++.
# Documenting the source image is what makes the setup reproducible.
FUZZ_CC       := clang-19
FUZZ_DIR      := $(BUILD)/fuzz
FUZZ_FLAGS    := -m32 -nostdinc++ -ffast-math -fno-finite-math-only \
                 -fno-exceptions -fno-rtti -DDSPLIB_REPRODUCE_BUGS \
                 -fno-sized-deallocation -fno-math-errno -Iinclude
FUZZ_REPRO_SRC:= src/pump/v90/V90SignBitsExtractor.cpp src/pump/v90/V92Mapper.cpp
FUZZ_REPRO_OBJ:= $(patsubst src/%.cpp,$(FUZZ_DIR)/%.o,$(FUZZ_REPRO_SRC))

$(FUZZ_DIR)/libstdc++32.a: tools/modern/Dockerfile
	@mkdir -p $(FUZZ_DIR)
	@docker run --rm -v $(CURDIR)/$(FUZZ_DIR):/out slmodem-modern:24.04 \
	    bash -c 'cp /usr/lib/gcc/x86_64-linux-gnu/13/32/libstdc++.a /out/libstdc++32.a'

$(FUZZ_DIR)/t_fuzzcov.o: test/fuzz/t_fuzzcov.cpp
	@mkdir -p $(FUZZ_DIR)
	$(FUZZ_CC) $(FUZZ_FLAGS) -fsanitize=fuzzer,address -Itest/harness -c $< -o $@

$(FUZZ_DIR)/%.o: src/%.cpp
	@mkdir -p $(dir $@)
	$(FUZZ_CC) $(FUZZ_FLAGS) -fsanitize=fuzzer,address -Itest/harness -c $< -o $@

$(FUZZ_DIR)/t_fuzzcov: $(FUZZ_DIR)/t_fuzzcov.o $(FUZZ_REPRO_OBJ) \
    $(REF) $(BUILD)/test/harness/runtime.o $(FUZZ_DIR)/libstdc++32.a
	$(FUZZ_CC) -m32 -fsanitize=fuzzer,address -nostdlib++ -o $@ \
	    $(FUZZ_DIR)/t_fuzzcov.o $(FUZZ_REPRO_OBJ) $(REF) \
	    $(BUILD)/test/harness/runtime.o $(FUZZ_DIR)/libstdc++32.a -lc -lm -lgcc

fuzz: $(FUZZ_DIR)/t_fuzzcov
	@echo "built build/fuzz/t_fuzzcov; run it under ASAN_OPTIONS=detect_leaks=0"
.PHONY: fuzz

#
# The link-exception census.  tools/linkdiverge.py owns the register; this
# prints its denominator and catches a STALE entry -- a declared fixture that
# now LINKS fails here rather than sitting in the register for ever.  The
# summary line is written for the portability boundary, which refuses to
# pronounce on a tier that did not measure.  `make period` never consults it.
#
LINKEXCCOUNTS := $(BUILD)/linkexc.txt

linkexc:
	@$(PYTHON) tools/linkdiverge.py --check --build $(BUILD) \
	    --counts $(LINKEXCCOUNTS)

# --- repairing the blob we still depend on --------------------------------
#
# NOT part of `phase`, and that is the whole design.  The reconstruction's
# contract is to behave IDENTICALLY to the blob, so a build that has fixed
# the blob's defects is not the build the differential tier may test against.
# `make phase` runs with both fixes off, and this target is the only thing
# that ever turns one on.
#
# `make blobfix` writes build/blobfix/{blobfix.c,dsplibs_fixed.o}, which are
# what `slmodemd` would link in place of `dsplibs.o`; nothing here writes to
# ../slmodemd.  `make blobfix-check` builds six probes and reads the link
# back.  docs/blobfix.md is the argument; tools/blobfix.py is the mechanism.
#
BLOBFIX ?= --fix D1 --fix D4

blobfix:
	@$(PYTHON) tools/blobfix.py --blob $(BLOB) generate \
	    --outdir $(BUILD)/blobfix $(BLOBFIX)

blobfix-check:
	@sh test/blobfix/run.sh

# The licence firewall, mechanically.  SpanDSP is LGPL and this tree is BSD,
# and the rule is that no SpanDSP header, source, table or algorithm is
# reachable from src/ -- it is a test peer and nothing else.
#
# Checked as an INCLUDE rather than as the bare word, which is what
# third_party/README.md always meant: a comment may refer to an interop test
# by name, and src/pump/v23/bwchdem.c does exactly that, recording what the
# third party settled about its resonators.  A grep for the word would fail on
# that and teach everyone to ignore the check.
firewall:
	@if grep -rnE '^[ \t]*#[ \t]*include.*spandsp' src/ include/; then \
	    echo "LICENCE FIREWALL BREACHED: the line above includes a SpanDSP header from src/"; \
	    exit 1; \
	fi
	@echo "licence firewall: no SpanDSP include reachable from src/  OK"

# No string in src/ that the object does not also hold.
#
# Same shape as the firewall above and here for the same reason: a policy the
# differential tier is structurally blind to.  Four invented format strings
# survived full differential tests because `dsplibs_debug_level` ships at zero,
# so a wrong string and a right one behave identically (finding 180).  A check
# nobody runs decays into a check that passes because it never ran, which is
# finding 134's own argument, so it runs here rather than on request.
strings:
	@out=`$(PYTHON) tools/debugaudit.py --invented` || { \
	    echo "$$out"; \
	    echo "INVENTED STRING: the lines above are in src/ and not in the blob"; \
	    exit 1; \
	}; \
	echo "$$out" | tail -1

# Every `/* +0xNNN */` in the headers, against what the compiler lays out.
#
# The paddings between fields are stated as absolute spans, so one wrong span
# slides every field after it -- and both spellings compile.  A merge that
# interleaves two branches' fields has to recompute those by hand, which is
# exactly when nothing else in the tree can tell.  See tools/offcheck.py.
offsets:
	@$(PYTHON) tools/offcheck.py
#
# AND THAT THE GUARDED ONES ARE ALIVE.  offcheck compares ANNOTATIONS
# against __builtin_offsetof under `gcc -m32`, where __SIZEOF_POINTER__ is
# predefined; it therefore cannot see the period build losing the flag.
# 1,705 of the tree's assertions exist only at 32 bits, and with the flag
# missing they read `#if 0` and vanish while every file compiles clean.
# See tools/assertlive.py -- it fails on an inert guard, a build script
# that stopped passing -D__SIZEOF_POINTER__=4, and a DECREASE in the count.
#
	@$(PYTHON) tools/assertlive.py

# V90Parameters.h and V92Parameters.h against the blob's own `loadParams`.
#
# Those two headers are LAYOUT ONLY -- not one member is written -- so `test`
# cannot see them at all, and half the constructors in VPcmV34Main.cpp's span
# take a pointer to one.  A later batch moving a field would leave every gate
# in this tree green.  So the object is the oracle directly: tools/vparse.py
# re-reads the 295 + 54 (name, offset, int-or-float) triples out of the two
# `loadParams` members and paramcheck.py compares them with the header text.
# The syntax check is here rather than in `check64` because nothing includes
# either header yet, and an uncompiled header is not a checked one.
params: | $(BUILD)
	@$(PYTHON) tools/paramcheck.py --emit $(BUILD)
	@for h in V90Parameters V92Parameters; do \
	    $(CXX) $(ARCH32) $(CXXFLAGS) -fsyntax-only $(BUILD)/_$$h.cpp || exit 1; \
	    $(CXX) $(SYNCXXFLAGS) -fsyntax-only $(BUILD)/_$$h.cpp || exit 1; \
	done
	@echo "parameter headers: layout matches the object, and the compiler agrees"

# How many diagnostic call sites the suite never reaches.
#
# TRACKED, NOT GATED.  53 of 279 are dead today and retiring them is task #50;
# a check that is red from its first run is a check somebody turns off.  What
# this is for is the trend -- the number should fall at every phase boundary,
# and a RISE means a batch of sites was placed without anything to drive them.
#
# It builds a second, instrumented tree in build-cov/ and runs all 62 binaries
# there, which is why it is last in the opt-in portability gate.
# The one thing it does fail on is an instrumented test disagreeing with the
# blob -- for the ordinary reason, since the goal is a replacement that behaves
# identically and any disagreement is a hard failure whatever build it came
# from.  See finding 192 and tools/debugcov.py.
debugcov:
	@$(PYTHON) tools/debugcov.py --summary

# Coverage-guided component exploration; the period binary decides every
# input. This is deliberately opt-in, and never replaces the period gate.
FUZZ_ITERATIONS ?= 1000
FUZZ_SEED ?= 1
.PHONY: branchcov fuzz-build fuzz-control fuzz
branchcov:
	@$(PYTHON) tools/debugcov.py --summary --branches

fuzz-build:
	@$(PYTHON) tools/fuzz_v90.py build --negative-control

fuzz-control: fuzz-build
	@$(PYTHON) tools/fuzz_v90.py controls

fuzz: fuzz-control
	@$(PYTHON) tools/fuzz_v90.py run --iterations $(FUZZ_ITERATIONS) --seed $(FUZZ_SEED)

# The prose half of the same job.  `offsets` holds the compiler to the
# /* +0xNNN */ annotations; nothing at all held the `finding N` and `DN`
# citations, and those are renumbered BY HAND every time a merge makes
# room for two sessions' findings. The default check catches dangling or
# duplicated references; comparing meaning across a merge needs its parent
# revisions:
#
#     git log --merges -1 --format=%P | tr ' ' '\n' | \
#         xargs -I{} tools/refcheck.py --since {}
# Mutation suites and anchor/snapshot maintenance are deprecated. This target
# validates citations and fixture bindings; source recovery is gated by period differential.
refs:
	@$(PYTHON) -m unittest discover -s test/safety -p test_table_binding.py -v
#
	@$(PYTHON) tools/ci/test_refcheck.py
	@$(PYTHON) tools/refcheck.py

# Everything the historical full boundary checked, split into the default
# reconstruction gate (`make phase`) and the explicit portability gate
# (`make portability`).
#
# This exists because `make test` and `make interop` link DIFFERENT runtimes,
# so a module added to $(SRC) can build and pass every differential test while
# leaving the interop tier unbuildable.  That is exactly what happened when
# v34filters.c became the first module to import the debug hooks: 546 tests
# passed and `make interop` had been broken for two commits.
#
# Run `make phase` at every reconstruction boundary, not `make test`.
#
# PREREQUISITES, CHECKED BEFORE ANYTHING RUNS.  Finding 1563: `make phase`
# exited 2 in every agent worktree since the baseline and nobody noticed for
# weeks, because `third_party/spandsp` is gitignored so `git worktree add` does
# not bring it, the interop link failed in the first ten lines, and 1,573 PASS
# lines scrolled past afterwards.  Every caller was reading grep's exit status
# rather than make's.  A real defect shipped behind that (a missing declaration
# in t_v32smc.c) and surfaced only at a merge.
#
# So this runs FIRST and refuses, rather than failing somewhere in the middle
# of a log nobody reads to the end.
#
# It also FIXES the common case instead of only reporting it: a worktree can
# borrow the main tree's spandsp with a symlink -- 36 MB not re-cloned and not
# rebuilt -- and .gitignore's pattern is deliberately written without a
# trailing slash so the symlink is ignored too.  `--git-common-dir` points at
# the main repository's .git from inside any worktree, which is how the main
# tree is located without hard-coding a path.
#
# `blobcheck` runs first, because everything downstream is measured AGAINST the
# blob and a wrong one is not detectable from the results.
#
# The reference object.  Every differential and codegen number this tree has
# ever quoted is relative to it.
#
BLOB_SHA256 := 1f3e56d0dfae1a6aaf4eb6fcc4875a4524905e010d5758114cde288b3cf0b379

# WHY THIS EXISTS.  The guards added in 3110 and 3122 refuse an EMPTY
# denominator -- no objects, no symbols.  They cannot refuse a WRONG one: a
# different but valid ELF compares perfectly happily and yields confident
# numbers that are all measured against the wrong binary.  There are four files
# named `dsplibs.o*` under the sibling `d-modem/` tree and three of them are
# different objects; `d-modem/slmodemd/dsplibs.o` is the most plausible-looking
# path of the lot and is NOT the reference.  Only `.bak` beside it matches.
# This is the last silent-wrong-input hole in the apparatus, on the one input
# that cannot be reconstructed if it is wrong.
#
blobcheck:
	@test -f $(BLOB) || { \
	    echo "blobcheck: REFUSING to run -- BLOB does not exist."; \
	    echo "    BLOB = $(BLOB)"; \
	    echo "  From a worktree the default resolves through"; \
	    echo "  \`git rev-parse --git-common-dir\`; pass BLOB=/abs/path if that"; \
	    echo "  is not where the object lives."; \
	    exit 1; }
	@command -v sha256sum >/dev/null || { \
	    echo "blobcheck: REFUSING to run -- no sha256sum, so the blob's"; \
	    echo "  identity cannot be established.  A check that cannot run must"; \
	    echo "  not report OK (finding 134)."; \
	    exit 1; }
	@got=$$(sha256sum $(BLOB) | cut -d' ' -f1); \
	if [ "$$got" != "$(BLOB_SHA256)" ]; then \
	    echo "blobcheck: REFUSING to run -- BLOB is NOT the reference object."; \
	    echo "    BLOB     $(BLOB)"; \
	    echo "    sha256   $$got"; \
	    echo "    expected $(BLOB_SHA256)"; \
	    echo "  Every number below would be measured against the wrong binary"; \
	    echo "  and would look entirely normal.  Three files under d-modem/"; \
	    echo "  share this name and are different objects; the verified backup"; \
	    echo "  is d-modem/slmodemd/dsplibs.o.bak, not the .o beside it."; \
	    exit 1; \
	fi; \
	echo "blobcheck: $(BLOB) is the reference object ($$(echo $$got | cut -c1-16)...)"

prereq: blobcheck
	@if [ ! -e $(SPANDSP) ]; then \
	    main=$$(cd $$(git rev-parse --git-common-dir)/.. && pwd); \
	    if [ -d "$$main/$(SPANDSP)" ]; then \
	        mkdir -p $$(dirname $(SPANDSP)); \
	        ln -s "$$main/$(SPANDSP)" $(SPANDSP); \
	        echo "prereq: linked $(SPANDSP) -> $$main/$(SPANDSP)"; \
	    fi; \
	fi
	@test -f $(SPANDSP_LIB) || { \
	    echo "prereq: REFUSING to run -- $(SPANDSP_LIB) is missing."; \
	    echo "  The interop tier cannot link, and a phase that cannot run"; \
	    echo "  must say so rather than print PASS lines and exit non-zero"; \
	    echo "  where nobody looks (finding 1563)."; \
	    echo "  Fix: see third_party/README.md, or run make from a tree that"; \
	    echo "  has it and this target will symlink it for you."; \
	    exit 1; }

#
# THE CLOSING LINE QUOTES ITS DENOMINATORS, and refuses to be printed without
# them.  It is the one line a human reads to call the tree green, and it used
# to carry no numbers at all -- so a coverage tier that measured NOTHING
# ("0.0% (0/0)", "0 of 0 anchored") was aggregated into "all OK" and the whole
# gate passed on an empty measurement.  `tools/debugcov.py --summary` now
# refuses on a zero denominator and writes what it measured to $(COVCOUNTS)
# after its last guard; a missing file therefore means the tier did not get as
# far as measuring, and this stops rather than pronouncing on it.  Findings 134
# and 2401 -- "a detector must report its denominator".
#
# THE PATH IS SPELT TWICE, here and as `COUNTS` in tools/debugcov.py, which is
# the same two-places-one-path shape that caused finding 3100 in the first
# place.  It is safe HERE and only here, because the two diverging makes
# `test -s` fail and the boundary refuse -- loudly, in the direction that stops
# the gate.  Do not "fix" the duplication by having this target stop checking.
COVCOUNTS  := build-cov/measured.txt

# THE TIERS SIT BEHIND `prereq`, NOT BESIDE IT.  This used to read
#
#     phase: prereq period test check64 interop params coverage debugcov onedef
#
# which makes `prereq` a PREREQUISITE and not a barrier: under -jN make starts
# it alongside the other eight instead of before them.  Measured, and it is not
# a near miss -- in one -j3 run `onedef`, the LAST name on that line, finished
# before `prereq`, the first, had done anything, with 778 compiles already
# launched; on a WARM tree, where the five interop link rules are runnable at
# once, `prereq` did not run at all and `make phase -j3` died at
# `Makefile:685: build/test/t_spandsp_b103` naming a link line rather than the
# missing library -- which is the exact diagnosis finding 1563 added `prereq`
# to prevent.
#
# An order-only `| prereq` on the eight tiers does NOT fix it, and that was
# measured too: what fails is `build/test/t_spandsp_b103`, a PREREQUISITE of
# `interop`, and make builds it concurrently with `prereq` however `interop`'s
# own edges are drawn.  A target with ONE prerequisite has nothing to race, so
# `prereq` stays alone on the line and the tiers move into the recipe.
#
# `$(MAKE)` is what marks that line recursive, which is what carries -jN into
# the sub-make through the jobserver, so the eight still run in parallel with
# each other.  Findings 1563, 3215 and 3521.
# The default gate is the reconstruction gate: compare against the blob with
# the recovered Gentoo period compiler, plus the structural/provenance checks
# that do not depend on a modern compiler reproducing period x87 behaviour.
# Modern GCC, 64-bit cleanliness, SpanDSP interop and coverage remain valuable,
# but are portability/analysis tiers and deliberately opt-in.  See F11201.
PHASE_TIERS := firewall strings offsets refs period params onedef vendor \
               banners partial-compare-selftest tumap-selftest period-selection-selftest \
               dis-selftest period-compile-selftest diffvector-selftest

PORTABILITY_TIERS := test linkexc check64 interop coverage debugcov native-layout-checks

.PHONY: native-layout-checks
native-layout-checks: safety-v90-parameters64 fax-native safety-cid-owner64 \
                      safety-fax-pointer64 safety-class1-pointer64

phase: prereq
	@$(MAKE) --no-print-directory $(PHASE_TIERS)
	@echo
	@echo "phase boundary: period differential and structural checks all OK"

.PHONY: diffvector-selftest
diffvector-selftest:
	@$(PYTHON) -m unittest discover -s test/safety -p test_diffvector.py -v

.PHONY: dis-selftest
dis-selftest:
	@$(PYTHON) test/safety/test_dis_sections.py

portability: prereq
	@$(MAKE) --no-print-directory $(PORTABILITY_TIERS)
	@echo
	@test -s $(COVCOUNTS) || { \
	    echo "portability boundary: REFUSING to say OK -- $(COVCOUNTS) is missing,"; \
	    echo "  so the coverage and deviation tiers measured nothing and there"; \
	    echo "  is no denominator to stand behind.  Findings 134, 2401."; \
	    exit 1; }
	@test -s $(LINKEXCCOUNTS) || { \
	    echo "portability boundary: REFUSING to say OK -- $(LINKEXCCOUNTS) is missing,"; \
	    echo "  so the link-exception census did not run and its denominator is"; \
	    echo "  unknown.  Findings 134, 2401, F11359."; \
	    exit 1; }
	@echo "portability boundary: modern, 64-bit, interop, coverage and debug sites all OK"
	@printf '                '; cat $(COVCOUNTS)
	@printf '                '; cat $(LINKEXCCOUNTS)

phase-full: phase portability

# SpanDSP interop.  A SEPARATE 64-bit binary: the system SpanDSP is amd64 and
# the blob is i386, so the two tiers cannot share a build.  That is a feature --
# this tier answers "is it a correct Bell 103 modem", which the blob cannot be
# the judge of.  Needs libspandsp-dev.
# THE 64-BIT LINK NEEDS THE C++ HALF OF src/ TOO, since `v34handshak`'s
# microstate arm 51 calls `V34SetINFO1aBits` and that lives in a .cpp.  It is
# the tree's first .c -> .cpp reference and it is the object's, not a choice
# here: 0x6ba1a is a call and inlining the callee instead would put a second
# copy of 1,401 bytes next to the one `t_v34info1a.c` already sweeps.
#
# Objects and not sources on the link line, because `g++` would compile the
# .c half as C++.  No -lstdc++: CXXFLAGS is -fno-exceptions -fno-rtti
# -nostdinc++ and the reconstruction uses no runtime.
CXXOBJ64   := $(patsubst src/%.cpp,$(BUILD)/64/%.o,$(CXXSRC))

$(BUILD)/64/%.o: src/%.cpp Makefile
	@mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) $(CXXMATHFLAGS) -c $< -o $@

INTEROP_SRC := test/interop/t_spandsp_b103.c test/interop/runtime64.c
SPANDSP     := third_party/spandsp
SPANDSP_LIB := $(SPANDSP)/src/.libs/libspandsp.a

# Freeze a SpanDSP signal so the 32-bit differential harness can replay it.
capture: $(BUILD)/capture/spandsp_b103.pcm

$(BUILD)/capture/spandsp_b103.pcm: test/interop/gen_spandsp_capture.c $(SPANDSP_LIB)
	@mkdir -p $(BUILD)/capture
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -o $(BUILD)/gen_capture $< \
	    $(SPANDSP_LIB) -lm
	@./$(BUILD)/gen_capture $(BUILD)/capture

interop: $(BUILD)/test/t_spandsp_b103 $(BUILD)/test/t_spandsp_v23 \
        $(BUILD)/test/t_spandsp_v8 \
        $(BUILD)/test/t_spandsp_v8neg $(BUILD)/test/t_spandsp_v8sock \
        $(BUILD)/test/v8peer $(BUILD)/test/v8peer_ref
	@./$(BUILD)/test/t_spandsp_b103
	@./$(BUILD)/test/t_spandsp_v23
	@./$(BUILD)/test/t_spandsp_v8
	@./$(BUILD)/test/t_spandsp_v8neg
	@./$(BUILD)/test/t_spandsp_v8sock

# V.23, four directions: two channels each way.  Same 64-bit build as the
# Bell 103 interop test and for the same reason.
$(BUILD)/test/t_spandsp_v23: test/interop/t_spandsp_v23.c \
        test/interop/runtime64.c $(SRC) $(CXXOBJ64) | $(BUILD)
	@test -f $(SPANDSP_LIB) || { \
	    echo "SpanDSP not built; run: (cd $(SPANDSP) && ./configure && make)"; \
	    exit 1; }
	@mkdir -p $(BUILD)/test
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -o $@ test/interop/t_spandsp_v23.c \
	    test/interop/runtime64.c $(SRC) $(CXXOBJ64) $(SPANDSP_LIB) -lm

V8NEG_SRC  := test/interop/v8neg.c test/interop/v8spandsp.c \
              test/interop/runtime64.c

$(BUILD)/test/t_spandsp_v8neg: test/interop/t_spandsp_v8neg.c \
        $(V8NEG_SRC) $(SRC) $(CXXOBJ64) | $(BUILD)
	@test -f $(SPANDSP_LIB) || { \
	    echo "SpanDSP not built; run: (cd $(SPANDSP) && ./configure && make)"; \
	    exit 1; }
	@mkdir -p $(BUILD)/test
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -Itest/interop -o $@ \
	    test/interop/t_spandsp_v8neg.c $(V8NEG_SRC) $(SRC) $(CXXOBJ64) \
	    $(SPANDSP_LIB) -lm

$(BUILD)/test/t_spandsp_v8sock: test/interop/t_spandsp_v8sock.c \
        $(V8NEG_SRC) $(SRC) $(CXXOBJ64) | $(BUILD)
	@test -f $(SPANDSP_LIB) || { \
	    echo "SpanDSP not built; run: (cd $(SPANDSP) && ./configure && make)"; \
	    exit 1; }
	@mkdir -p $(BUILD)/test
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -Itest/interop -o $@ \
	    test/interop/t_spandsp_v8sock.c $(V8NEG_SRC) $(SRC) $(CXXOBJ64) \
	    $(SPANDSP_LIB) -lm

# The peer, twice.  64-bit against the reconstruction...
$(BUILD)/test/v8peer: test/interop/v8peer.c test/interop/v8neg.c \
        test/interop/runtime64.c $(SRC) $(CXXOBJ64) | $(BUILD)
	@mkdir -p $(BUILD)/test
	$(CC) $(CFLAGS) -no-pie -Itest/interop -o $@ test/interop/v8peer.c \
	    test/interop/v8neg.c test/interop/runtime64.c $(SRC) \
	    $(CXXOBJ64) -lm

# ...and 32-bit against the blob, which is the only way SpanDSP can be made
# to talk to the original: it is i386 and the SpanDSP here is amd64, so they
# cannot share a process, only a socket.
$(BUILD)/test/v8peer_ref: test/interop/v8peer.c test/interop/v8neg.c \
        $(OBJ) $(HARNESS_OBJ) $(REF) | $(BUILD)
	@mkdir -p $(BUILD)/test
	$(CC) $(ARCH32) $(FPFLAGS) $(CFLAGS) $(REPRODUCE) -DV8PEER_REF \
	    -Itest/interop -Itest/harness $(LDFLAGS) -o $@ \
	    test/interop/v8peer.c test/interop/v8neg.c \
	    $(OBJ) $(HARNESS_OBJ) $(REF) -lm

$(BUILD)/test/t_spandsp_v8: test/interop/t_spandsp_v8.c test/interop/runtime64.c $(SRC) $(CXXOBJ64) | $(BUILD)
	@test -f $(SPANDSP_LIB) || { \
	    echo "SpanDSP not built; run: (cd $(SPANDSP) && ./configure && make)"; \
	    exit 1; }
	@mkdir -p $(BUILD)/test
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -o $@ test/interop/t_spandsp_v8.c \
	    test/interop/runtime64.c $(SRC) $(CXXOBJ64) $(SPANDSP_LIB) -lm

$(BUILD)/test/t_spandsp_b103: $(INTEROP_SRC) $(SRC) $(CXXOBJ64) | $(BUILD)
	@test -f $(SPANDSP_LIB) || { \
	  echo "$(SPANDSP_LIB) not built -- see third_party/README.md"; \
	  echo "(do NOT substitute the distro libspandsp: 0.0.6 has the"; \
	  echo " Bell 103 channels swapped)"; exit 1; }
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -no-pie -I$(SPANDSP)/src -o $@ $(INTEROP_SRC) $(SRC) \
	    $(CXXOBJ64) $(SPANDSP_LIB) -lm

# The reconstruction must not depend on 32-bit; only the reference does.
check64:
	@$(CC) $(SYNCFLAGS) -fsyntax-only $(SRC) \
	  && $(CXX) $(SYNCXXFLAGS) -fsyntax-only $(CXXSRC) \
	  && $(CC) $(SYNCFLAGS) $(REPRODUCE) -fsyntax-only $(SRC) \
	  && $(CXX) $(SYNCXXFLAGS) $(REPRODUCE) -fsyntax-only $(CXXSRC) \
	  && echo "64-bit syntax check, both configurations: OK"

# Native Caller ID owner-allocation boundary.
$(BUILD)/safety/t_cid_owner64: test/safety/t_cid_owner64.c src/service/cidcore/cid.c $(wildcard include/dsplib/*.h)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -m64 $(LDFLAGS) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ test/safety/t_cid_owner64.c src/service/cidcore/cid.c

.PHONY: safety-cid-owner64
safety-cid-owner64: $(BUILD)/safety/t_cid_owner64
	@./$(BUILD)/safety/t_cid_owner64

safety: safety-cid-owner64

# Regenerate the analysis documents from the blob.
# Two numbers, both from symbol tables rather than from grepping source:
# how much of the blob has a same-named function in this tree, and how much
# of that some test drives against the blob itself.
# $(REF) is a prerequisite because coverage.py reads the alias set out of it:
# which symbols have a `ref_` name is what decides the `tested` denominator,
# and asking that question of an object that is not there gets an answer that
# is plausible and wrong.
# The period-toolchain build and the similarity ratchet.  NOT part of `phase`:
# it needs docker and the tools/toolchain image, which not every checkout will
# have, and it answers a different question from correctness -- see finding 349.
#
# ONE TYPE, ONE HOME.  Two definitions of a class in two headers is undefined
# behaviour the moment both reach a translation unit, and it silently picks a
# winner -- so every offset and every sizeof in the losing half is wrong with
# nothing failing.  Cheap, so it runs in `phase`.  tools/onedef.py for the two
# entries this tree still carries and why.
#
onedef:
	@$(PYTHON) tools/onedef.py

#
# BANNERS.  Every `.text 0xNNNN  N bytes` in a source banner, checked against
# `nm -S` on the blob.  A wrong address or size is invisible to every other
# tier -- no test can fail on a comment -- and the record is the deliverable,
# so this is the only thing that can catch it.  It earned its place: it found
# four stale addresses in `src/fax/class1tx.c`, all off by 0x30, and a size
# recorded as 33 where the object says 0x15.  C++ banners are matched through
# `nm -SC`, so a name mangled in the object still resolves to what the author
# wrote.  Finding F8535.
#
banners:
	@$(PYTHON) tools/bannercheck.py

#
# THE VENDORED HEADERS ARE STILL VERBATIM.  `third_party/slmodem/*.h` are
# slmodemd's own, copied byte for byte, and they are the only non-derived
# statement this tree has of the boundary types -- `struct dp`,
# `struct dp_operations`, `enum DP_ID`, the `DPSTAT_*` codes.  A hand copy of
# a layout is `onedef.py`'s failure mode one repository out: both halves
# compile and every offset in the loser is quietly wrong.
#
# Cheap -- seven sha256es -- so it runs in `phase`.  It checks the copies
# against tools/vendor.json ALWAYS, and upstream against the copies only when
# upstream is present, saying which it did.  A fresh clone or an agent
# worktree has no upstream, and a skip that renders as a pass is F2400.
#
vendor:
	@$(PYTHON) tools/vendorcheck.py

#
# THE PERIOD DIFFERENTIAL -- the same suite, built and run by GCC 3.4.2 and
# linked against the blob by binutils 2.15.  THIS IS THE TIER THAT DECIDES:
# our source and the object compiled by the same compiler and compared at
# runtime, so a difference is a difference in the code and not in the
# toolchain.
#
# PART OF `phase`, which means `make phase` now needs docker and the
# tools/toolchain image.  That is deliberate.  The goal is to reconstruct the
# source using PERIOD tools; making the tree build on a modern compiler is a
# later step, and while the modern build was the only gate, every place the
# two compilers disagreed had to be absorbed in the reconstruction's own
# source.  docs/method/compilers.md is the register of what that cost.
#
# It is incremental and sound -- an object is reused only if it is newer than
# its source and than every header -- so an unchanged tree relinks rather than
# rebuilding.  `make period T=t_resampler` for one binary.
#
period: $(REF)
	@REF=$(REF) tools/toolchain/period.sh

# The period-toolchain build and the similarity ratchet.  NOT part of `phase`:
#
# `tc` IS THAT BUILD, and it is a real makefile now rather than a shell script
# that rebuilt all 205 objects, serially, on every run.
# `tools/toolchain/period.mk` has one rule per object and `-MMD -MP` header
# dependencies, so an edited source recompiles ONE object, an edited header
# recompiles exactly its includers, and an unchanged tree compiles nothing.
# `-j$(J)`, never `-j$$(nproc)`, for the reason at the top of this file.
#
# BOTH READERS DEPEND ON IT, AND THEY USED NOT TO.  That is why
# `byteident.py::_staleness` exists -- "no Makefile rule depends on it, so any
# change to src/ leaves it behind while every count here keeps rendering as a
# clean, plausible, WRONG number", which happened, and read a merge's grades
# off objects compiled before the merge.  A dependency is the fix that guard
# was standing in for.  The guard STAYS: it still catches the directory being
# read by something that did not come through make.
#
.PHONY: tc tc-repro byteident byteident-ratchet similarity structsim contentgap partial-link \
	partial-compare partial-compare-exact partial-compare-selftest placement-ledger \
	placement-ledger-selftest castscan castscan-selftest \
	offsetcensus offsetcensus-selftest \
	bbalign bbalign-selftest
tc:
	@$(MAKE) -f tools/toolchain/period.mk -j$(J)

# A dedicated faithful-object tree.  The normal byte-identity census omits
# DSPLIB_REPRODUCE_BUGS so it can measure the shipping/fixed source; a candidate
# for the lost object must enable the one deliberately reproduced defect.
tc-repro:
	@$(MAKE) -f tools/toolchain/period.mk -j$(J) \
		TC_OUT='$(abspath $(BUILD)/tc_repro)' \
		TC_EXTRA='-DDSPLIB_REPRODUCE_BUGS'

# The census resolves an UNDEFINED private-frame callee through the
# recovered-order partial link, so that artifact is part of this target.  It
# never resolves a callee DEFINED in the per-TU object, and a tree without the
# link keeps the older refusal (the grade stays UNRESOLVED) rather than
# borrowing a body from the blob.
byteident: tc partial-link
	@$(PYTHON) tools/toolchain/byteident.py

byteident-ratchet: tc partial-link
	@$(PYTHON) tools/toolchain/byteident.py --ratchet

similarity: tc
	@$(PYTHON) tools/toolchain/compare.py --ratchet

#
# STRUCTURAL SIMILARITY, as a MEASURE and not a grade.  `byteident` answers
# exact-or-not and its grade 1 rejects any length difference, so a function
# two instructions out and one that shares nothing both read the same.
# `structsim` reports the longest common contiguous run and the LCS between
# the object's copy and ours, registers canonicalised and per-TU section
# addends masked.  A pure renaming scores 100% (measured on v8_fsktxfilter,
# grade 1, and v8_fskmodulate, grade 0), so it measures SHAPE.
#
# NOT a gate and NOT a ratchet: LCS falls when the compiler schedules
# independent statements differently, and a whole-tree score invites
# hill-climbing a number -- the fit-versus-recovery rule declines that.
# `make structsim S=SYMBOL` is the single-symbol form; `--worst N` ranks the
# least structurally right symbols first (about 34 s on 8 cores, because it
# objdumps each symbol on each side).
#
structsim: tc
	@$(PYTHON) tools/toolchain/structsim.py $(S)

# `contentgap` answers a different question from `structsim`: does a size gap
# mean MISSING CODE or a different ARRANGEMENT?  It aligns the two instruction
# lists and reports the multiset surplus at three levels -- mnemonic only,
# operands masked, operands kept.  A structure-level ZERO proves arrangement
# (nothing is missing at that granularity); a surplus is a question, because
# GCC substitutes `lea` for `add` and `xor` for `mov $0` without any source
# difference.  Not a gate: use `S=SYMBOL`, or `--worst 40` to rank the tree.
contentgap: tc
	@$(PYTHON) tools/toolchain/contentgap.py $(S)

# `inlineedges` screens CALL-EDGE differences that can mean an inline boundary
# moved.  GCC 3.4.2 decides inlining from a frontend cost estimate (~100
# instructions), not from a lexeme, so a body-identical spelling can move a
# call out of line (#333 recovered V92ConvolutionEncoder::process this way).
# The screen diffs each symbol's direct-call and tail-jump multisets against
# the object and prints only rows whose differing target is itself grade-0
# EXACT.  A row is a LEAD, not a verdict: the same edge can differ because the
# object inlined a helper this tree keeps out of line, because the two files
# were one input file in the object, or because a statement is missing.
inlineedges: tc
	@$(PYTHON) tools/toolchain/byteident.py --list-exact > $(BUILD)/inlineedges-exact.txt
	@$(PYTHON) tools/toolchain/inlineedges.py --exact-list $(BUILD)/inlineedges-exact.txt $(S)

# `widthaudit` reports every memory access whose WIDTH or EXTENSION disagrees
# with the object, keyed by owning base and displacement.  A store-width
# disagreement is a field or local type fact; a load-extension disagreement is
# a signedness fact when the value is live (`extcheck.py` decides that).  Two
# classes are suppressed because they carry no type information: a `movzwl`
# immediately re-sign-extended, and `%esp` slots.  `EXACT_LIST=... --exact-only`
# is the calibration check (2 of 1,118 EXACT symbols at fc174e5fc, both
# displacement collisions).  Triage aid, never a gate.
widthaudit: tc
	@$(PYTHON) tools/toolchain/widthaudit.py $(S)

# Cast audit: explicit numeric casts the context already performs (issue #69,
# finding F11353).  clang is analysis apparatus, not a reconstruction
# authority, so this is deliberately NOT a phase tier.
castscan:
	@$(PYTHON) tools/castscan.py --by-file

castscan-selftest:
	@$(PYTHON) tools/castscan.py --self-test

# Raw-offset access census for issue #260: every site where an object's
# layout is expressed as an address rather than a typed member, re-keyed
# by (owner shape, resolved offset, access width) so a cleanup wave has a
# denominator that moves.  A triage ledger, not a gate.
offsetcensus:
	@$(PYTHON) tools/offsetcensus.py

offsetcensus-selftest:
	@$(PYTHON) tools/offsetcensus.py --self-test

# Link with binutils 2.15 in the period image.  DIFFERENT is the expected
# report until convergence, so partial-compare is a census rather than a phase
# gate.  partial-compare-exact requires semantic and literal raw identity.
$(BUILD)/partial/attribution.json: tools/tuattrib.py tools/tumap.py tools/elfinfo.py $(BLOB)
	@mkdir -p '$(BUILD)/partial'
	@$(PYTHON) tools/tuattrib.py $(BLOB) --verify --json $@

partial-link: tc-repro $(BUILD)/partial/attribution.json
	@mkdir -p '$(BUILD)/partial'
	@$(PYTHON) tools/toolchain/recoverorder.py --blob $(BLOB) \
		--attribution $(BUILD)/partial/attribution.json \
		--manifest $(BUILD)/tc_repro/tc_manifest.txt \
		--output $(BUILD)/tc_repro/tc_link_manifest.txt \
		--json $(BUILD)/partial/link-order.json
	@tools/toolchain/partiallink.sh $(BUILD)/partial/dsplibs.o \
		$(BUILD)/tc_repro/tc_link_manifest.txt

partial-compare: partial-link
	@$(PYTHON) tools/toolchain/partialcmp.py $(BLOB) \
		$(BUILD)/partial/dsplibs.o

partial-compare-exact: partial-link
	@$(PYTHON) tools/toolchain/partialcmp.py $(BLOB) \
		$(BUILD)/partial/dsplibs.o --require-exact --require-raw-exact

partial-compare-selftest:
	@$(PYTHON) tools/toolchain/test_framefree.py
	@$(PYTHON) tools/toolchain/partialcmp.py --self-test
	@$(PYTHON) tools/toolchain/recoverorder.py --self-test

# Causal placement ledger: why each linked function moved, one owner category
# per delta step.  Reads the artifacts partial-link writes; refuses a missing
# or empty one rather than printing a clean zero.
placement-ledger: partial-link
	@$(PYTHON) tools/toolchain/placementledger.py $(S)

placement-ledger-selftest:
	@$(PYTHON) tools/toolchain/placementledger.py --self-test

tumap-selftest:
	@$(PYTHON) tools/tumap.py $(BLOB) --self-test

.PHONY: period-selection-selftest
period-selection-selftest:
	@$(PYTHON) tools/toolchain/period_selection_selftest.py

.PHONY: period-compile-selftest
period-compile-selftest:
	@$(PYTHON) tools/toolchain/period_compile_selftest.py

# The anchor aligner's firing proof.  NOT a phase tier: it needs `tc`'s
# build/tc_out, which `make phase` does not build, and it is apparatus rather
# than a reconstruction authority.  It REFUSES to pass if the identity control
# is not clean, if a register-only difference is reported as an unmatched
# region, or if the cross-object denominator is zero (F134, F2401).
bbalign:
	@$(PYTHON) tools/bbalign.py $(SYMBOL) --anchors

bbalign-selftest: tc
	@$(PYTHON) tools/bbalign.py --anchor-self-test

coverage: $(BUILD)/tumap.json $(OBJ) $(REF) $(TESTOBJ) $(HARNESS_OBJ)
	@$(PYTHON) tools/coverage.py --md docs/coverage.md

# The same measurement enumerated rather than summarised: which functions,
# not what percentage.  Deliberately NOT in `phase` -- it gates nothing, and
# a list that changes on every landed function would make every commit touch
# a generated file.
worklist: $(BUILD)/tumap.json $(OBJ)
	@$(PYTHON) tools/worklist.py --obj $(BLOB) --md docs/worklist.md

$(BUILD)/tumap.json: tools/tumap.py $(BLOB) | $(BUILD)
	@$(PYTHON) tools/tumap.py $(BLOB) --json $@ >/dev/null

docs:
	$(PYTHON) tools/tumap.py    $(BLOB) --md docs/modules.md
	$(PYTHON) tools/tuattrib.py $(BLOB) --verify --md docs/attribution.md \
		--json docs/attribution.json

clean:
	rm -rf $(BUILD) build-cov
	@rm -f a-*.d *.d

# Auto-generated header dependencies (-MMD), so editing a header rebuilds
# everything that includes it.
# Pure variable queries do not build anything. Avoid walking experiment trees
# for their dependency files, including period.sh's nested source-list queries.
# A default invocation or any non-query goal still loads all dependencies.
ifneq ($(if $(MAKECMDGOALS),$(filter-out print-%,$(MAKECMDGOALS)),default),)
-include $(shell find $(BUILD) -name '*.d' 2>/dev/null)
endif

# Native fax RX component lifecycle, using the actual modem and DSP endpoints.
# Separate from the period differential and syntax-only check64 tiers.
FAX_NATIVE_DIR := $(BUILD)/fax-native
FAX_NATIVE_FLAGS := -g -O1 -ffunction-sections -fdata-sections -fsanitize=address,undefined -Iinclude -Itest/harness
FAX_NATIVE_SRC := $(wildcard src/fax/*.c src/dsp/*.c)
FAX_NATIVE_OBJ := $(patsubst %.c,$(FAX_NATIVE_DIR)/%.o,$(FAX_NATIVE_SRC))
FAX_NATIVE_APP := $(FAX_NATIVE_DIR)/test/safety/t_fax_rx_native.o $(FAX_NATIVE_DIR)/test/harness/runtime.o $(FAX_NATIVE_DIR)/test/harness/harness.o
.PHONY: fax-native
fax-native: $(FAX_NATIVE_DIR)/t_fax_rx_native
	UBSAN_OPTIONS=halt_on_error=1 $<
$(FAX_NATIVE_DIR)/%.o: %.c $(shell find include -name '*.h') Makefile
	@mkdir -p $(dir $@)
	$(CC) $(FAX_NATIVE_FLAGS) -c $< -o $@
$(FAX_NATIVE_DIR)/libfax.a: $(FAX_NATIVE_OBJ)
	$(AR) rcs $@ $^
$(FAX_NATIVE_DIR)/t_fax_rx_native: $(FAX_NATIVE_APP) $(FAX_NATIVE_DIR)/libfax.a
	$(CC) -fsanitize=address,undefined -Wl,--gc-sections -o $@ $^ -lm
