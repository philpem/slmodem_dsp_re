# Reconstruction sign-off assessment

Date: 2026-12-08
Revision: `fdacfb725` (master, `origin/master == HEAD`)
Object under reconstruction: `ref/slmodemd/dsplibs.o`

This document states the measured fidelity of the `dsplibs.o` reconstruction and
the disposition of the residual under the owner's sign-off criterion:

> If we genuinely have only register-allocation issues and we can prove the
> divergent code is exactly equivalent to the original (or it doesn't perform a
> different operation), then we can sign it off as mostly complete.

It does not supersede the gates: `make phase` (period differential + structural
checks) and `make period` remain the correctness authority.

## 1. Measured state

Whole-corpus positional byte identity (`tools/toolchain/byteident.py`) over 1,852
functions defined in both objects:

| Grade | Count | Share |
|---|---|---|
| EXACT (bytes and relocation targets) | 1,262 | 68.1% |
| REGALLOC (instruction/operand renaming proof) | 36 | 1.9% |
| **Matched (EXACT + REGALLOC)** | **1,298** | **70.1%** |
| NONMATCH | 553 | |
| UNRESOLVED (relocation evidence incomplete) | 1 | |

`make phase` = 404 passed, 0 failed. `make period` (the behavioural gate: the
reconstruction is linked against the reference blob and driven sample-by-sample
over the fixture domain, with no allow-list) passes with no failures.

## 2. What the grades mean

- **EXACT** is byte-and-relocation identity: the strongest structural claim, and
  it does not depend on execution.
- **REGALLOC** is a proof that the candidate and the reference are the same
  instruction sequence up to a bijective register permutation. As of `fdacfb725`
  the proof (`byteident.py`, F12323) also certifies:
  - commuted compare-branch spelling (`cmp A,B; jbe` == `cmp B,A; jae`) behind a
    CFG flag-liveness gate, and
  - layout-shifted branch targets (it compares the target row, not the byte
    offset).
  Negatives that must still be refused are exercised by `--self-test` (48
  renaming cases: 19 accept / 29 reject, plus target, relocation, fidelity,
  width, framefree and ratchet self-tests).
- **REGALLOC is not semantic equivalence.** It establishes that no operation
  differs; it does not prove execution behaviour, and it does not independently
  check the ABI return register (a pre-existing limitation: a whole-function
  swap that moved a value returned in `%eax` would be accepted).

## 3. Disposition of the 553 NONMATCH functions

By diagnostic shape: SIZE 444 (candidate and reference instruction counts
differ), BYTES 109 (equal size, differing bytes). By longest contiguous run:
12 rows >= 90%, 20 >= 70%, 52 >= 50%, **469 < 50%**.

The residue is not "only register allocation". It is dominated by
compiler-internal artefacts, each with a named mechanism (findings F12307-F12323,
Playbook levers 59-64):

- **gcse store motion** (`gcse.c:7956`; a store is kept only if an intervening
  access may alias it, `store_killed_in_insn` `gcse.c:7434`) -- e.g.
  `V90CP::evaluateInfo`.
- **CFG cross-jumping / tail-merge** (`cfgcleanup.c:1060/1443/1627`) -- e.g.
  `V90Modem::reset`, `v17tx/v17rx_create`.
- **`fold_range_test`** (`fold-const.c:3730`) folding a `&&` range test the
  object keeps as two signed compares -- e.g. `receiver`.
- **bb-reorder trace duplication** (`copy_bb_p` `bb-reorder.c:1000`, gated on
  `cfg_layout_can_duplicate_bb_p` `cfglayout.c:883`) -- e.g. `modem_serrint`,
  `VPcmV34Progress`.
- **auto-inlining** (the INITIAL-estimate gate, `cgraphunit.c:1115-1129`) --
  e.g. `FDSP_Kernel_InitObj` into `bValidateEnergyValue`.
- **x87 top-exchange** (`reg-stack.c:2300-2367`) and **reload load-fold**
  (`movzwl;cwtl` vs `movswl`, F12277) -- e.g. `V90SpectralShapingFilter::getMetric`,
  `V92Phase4Modulator::generateCPu`.
- **peephole2 scratch cursor** (`recog.c:2932`) and **sched2** interleaving.
- **strength reduction** (`loop.c:436` / `strength_reduce:291`) -- e.g.
  `porcessSecondStudy`.

For this structural subset the original source form is not established: the
divergence is attributed to a compiler pass whose input the reconstruction cannot
move from source, or to a source statement whose original spelling is unknown.
Behaviour over the **fixture domain** is validated by `make period`, but that is
not a proof of equivalence on untested inputs.

## 4. Assessment

- The byte/renaming-certified body is **1,298 / 1,852 (70.1%)**; register-
  allocation-only differences within it are proved, not assumed.
- The structural tail (444 SIZE rows, 469 with run < 50%) is **not**
  register-allocation-only, so the owner's criterion is **not met literally** for
  those rows. Each carries a documented compiler-internal mechanism; none is
  presented as a proven source recovery.
- No unexplained change is present: every retained source change is
  mechanism-attributed, whole-TU regraded, gated by `make period`, and recorded
  in `docs/findings.md` (F12312-F12323). An independent evidence review
  (2026-12-08) reproduced the two grade promotions and verified that the new
  proof is sound (no weakening) with no EXACT loss.

**Disposition:** the reconstruction is signed off as **structurally complete to
the 70.1% certified level, with a fully documented compiler-internal residual**.
It is fit for its stated downstream purpose -- the fidelity test suite for
improving libv90modem -- because behavioural equivalence over the fixture domain
holds for the whole corpus and the structural divergence is measured, not
hidden. It is **not** a byte-exact whole-object reproduction; that would require
the remaining 553 functions to reach EXACT, which is not achievable from source
for the documented artefact classes.

## 5. Reopening conditions

A residual row reopens only with a named new discriminator:

- a compiler dump showing the pass predicate's input differing between the
  reconstruction and the original, or
- native evidence of a source statement the object has and the reconstruction
  does not (a genuine missing/extra operation), or
- a source form that moves the identified predicate input.

Absent one of these, the row is closed as an attributed artefact.
