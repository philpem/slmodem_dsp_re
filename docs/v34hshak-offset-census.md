# V34hshak.c raw-offset / typecast inventory

A mechanical scan of `src/pump/v34/V34hshak.c`.  Each row is a place where the
code reaches into the V.34 object (or one of its embedded owners) through a
pointer cast plus a byte offset instead of a named struct member.  The list is
the work queue for the structural reconstruction: replace each site with a
member of the owner type, keeping one type in one home.

Offsets are resolved to absolute `v34_object` offsets.  `base` names the
local alias the site uses; the alias chain is followed, and macro constants
are expanded.  A result of `v34_object::<unmapped_...>` or `(pad_... )` is a
region that has no named member yet -- those are the genuine reconstruction
targets.  A result naming a field means the member already exists and the
site only needs migrating.

`(obj + off)` with a non-constant `off` is a generic accessor
(`t3c_getb`/`t3c_put*`); the offset is a parameter, so no field can be named.

Scope is this one translation unit.  The scan tracks the local alias chain
(`objp` -> `obj` -> `m`/`rx`/`mod`, and `f->m`/`f->rx` in the state-machine
helpers), expands `#define`d offset constants, and resolves the resulting
absolute offset against `struct v34_object` and its embedded
`v34_receiver`/`v34_modulator`/`v34_detector` views, the `struct v34_dftbin`
banks and the `v34_bitsource` records.  Offsets that do not land on a named
member are reported against the `unmapped_`/`pad_` placeholder that covers
them.  It does not scan sibling TUs.

## Summary

- 192 raw-offset sites scanned.
- 66 already resolve to a named member (migration only).
- 117 land in an `unmapped_`/`pad_`/`gap_` region (need a member).
- 9 are bound to a runtime offset parameter (accessors).

| function | sites |
|---|---:|
| `fsk_clear` | 1 |
| `dpskinit` | 3 |
| `v34modeminit` | 24 |
| `setfinalrate` | 8 |
| `setupreceiver` | 4 |
| `v34handshakinit` | 44 |
| `probeselect` | 23 |
| `settxlevel` | 3 |
| `v34setuptxmit` | 5 |
| `t3m_errrec_core` | 13 |
| `t3m_micro49` | 1 |
| `t3m_micro51` | 3 |
| `t3m_micro59` | 2 |
| `t3m_micro55` | 1 |
| `t3m_micro58` | 3 |
| `t3c_getb` | 1 |
| `t3c_putb` | 1 |
| `t3c_geti` | 1 |
| `t3c_puti` | 1 |
| `t3c_putp` | 1 |
| `t3c_micro_moh_tone` | 2 |
| `t41_getp` | 1 |
| `t41_info_marks` | 1 |
| `t46_init_record` | 13 |
| `t46_body_detected` | 1 |
| `t46_body_retrain` | 4 |
| `t46_micro_tx_phase1_ans` | 1 |
| `t44_record` | 1 |
| `t44_det_info_restart` | 1 |
| `t44_accept_len26` | 2 |
| `t44_accept_len4d` | 4 |
| `t44_det_info_accept` | 1 |
| `t53_rx_det_ab` | 3 |
| `t72_nsamples` | 1 |
| `t72_update_both` | 1 |
| `t72_probe_done` | 2 |
| `t72_ladder` | 1 |
| `t72_rx_l1` | 2 |
| `v34handshak` | 1 |
| `dp_rxget` | 1 |
| `dp_rxput` | 1 |
| `V34SetupDemodulator` | 1 |
| `setInitialPhase` | 1 |
| `setTimingStateParameters` | 1 |
| `TimingV34` | 1 |

## Reconstruction targets

Regions that raw sites reach into and that carry no named member yet, most
touched first.  Region names are the placeholders in the owner header.

| region | sites |
|---|---:|
| `unmapped_a948` | 58 |
| `unmapped_aa10` | 24 |
| `unmapped_aa98` | 10 |
| `unmapped_aa80` | 8 |
| `pad_000` | 5 |
| `unmapped_0240` | 4 |
| `unmapped_25d6` | 3 |
| `unmapped_a8a0` | 1 |
| `unmapped_0e84` | 1 |
| `unmapped_2a68` | 1 |
| `unmapped_3598` | 1 |
| `pad_264` | 1 |

### Owner types that already exist for these regions

- `struct v34_dftbin` (`include/dsplib/v34det.h:165`) is a 0x2c-byte record
  and tiles `retrain_bins[3]` at +0xa81c, `nl_noise_bins[4]` at +0xa76c and
  `probe_bins[25]` at +0xa320 exactly.  The `v34modeminit` loop at line 519
  is writing `retrain_bins[i].phase/acc_re/acc_im/thresh_lo/thresh_hi`.
- `struct v34_bitsource` (`include/dsplib/v34hshak.h:689`) is a 0x30-byte
  record.  Its fields at +0x14 (+0x16, +0x18 .. +0x2c) are precisely the
  `r + 0x14 .. r + 0x2c` block written by `t3m_errrec_core`, `t46_init_record`
  and `v34handshakinit`.  The five bases `+0xa94c`, `+0xa97c`, `+0xa9ac`,
  `+0xa9dc` and `+0xaa0c` lie on a 0x30 stride, so the `unmapped_a948` and
  `unmapped_a9*` span is five `struct v34_bitsource` records; the fifth is
  the word the object also reads as `info_rates`/`info_caps`.
- `struct v34_receiver` is embedded at +0x264, `struct v34_modulator` at
  +0x1450 and `struct v34_detector` at +0x3564; the entry-point casts at
  those offsets should become direct member accesses once the object models
  those fields (today `+0x264` is the placeholder `rxq`).

## Entry points: `void *` parameter cast to an owner type

Every one of these functions takes `void *` and immediately recasts to a
concrete owner.  The cast target is the type the parameter should have been
declared with once the owner type is reconstructed (the object is a single
`struct v34_object`; the sub-owners are embedded at fixed offsets).

| function | first parameter | cast target | line |
|---|---|---|---:|
| `dpskDetectInfo1Init` | `void *objp` | `v34_object *` | 396 |
| `dpskinit` | `void *objp` | `v34_object *` | 417 |
| `v34modeminit` | `void *objp` | `v34_object *` | 504 |
| `setfinalrate` | `void *objp` | `v34_object *` | 642 |
| `setupreceiver` | `void *objp` | `v34_object *` | 806 |
| `preemp_get` | `const void *p` | `?` | 925 |
| `preempindex` | `void *p` | `?` | 931 |
| `dftRetrainDetInit` | `void *objp` | `v34_object *` | 1111 |
| `detectRetrainReq` | `void *objp` | `v34_object *` | 1158 |
| `v34handshakinit` | `void *objp` | `v34_object *` | 1286 |
| `txmitdibit` | `void *obj` | `v34_object *` | 1631 |
| `txmitquadbit` | `void *obj` | `v34_object *` | 1659 |
| `probeselect` | `void *objp` | `v34_object *` | 2139 |
| `settxlevel` | `void *objp` | `v34_object *` | 2690 |
| `v34setuptxmit` | `void *objp` | `v34_object *` | 2766 |
| `ApplyBulkDelay` | `void *objp` | `v34_object *` | 2826 |
| `v34handshak` | `void *vobj` | `v34_object *` | 9046 |
| `datapumpv34` | `void *objp` | `v34_object *` | 9640 |
| `v34FreezeEcho` | `void *objp` | `v34_object *` | 9802 |
| `V34SetupDemodulator` | `void *objp` | `v34_object *` | 9920 |
| `setInitialPhase` | `void *objp` | `v34_object *` | 10014 |
| `setTimingStateParameters` | `void *objp` | `v34_object *` | 10116 |
| `TimingV34` | `void *objp` | `v34_object *` | 10205 |

`preemp_get` and `preempindex` take a `void *` that is not the modem object:
it points at a pre-emphasis table, addressed through the `PREEMP_*` offsets,
so it is a separate owner rather than a view of `v34_object`.

## Sites by function

### fsk_clear

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 356 | `obj + 0xaae6` | 0xaae6 | `v34_object::fsk_interp` | `short *p = (short *)((char *)obj + 0xaae6);` |

### dpskinit

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 420 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |
| 426 | `obj + 0x1450` | 0x1450 | `v34_modulator::taps` | `V34SetupModulator((struct v34_modulator *)((char *)obj + 0x1450),` |
| 460 | `rx + 0x13c` | 0x3a0 | `v34_receiver::rms_buf` | `short *w = (short *)((char *)rx + 0x13c);` |

### v34modeminit

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 507 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |
| 510 | `obj + 0x1450` | 0x1450 | `v34_modulator::taps` | `(struct v34_modulator *)((char *)obj + 0x1450);` |
| 520 | `m + 0xa81c` | 0xa81c | `v34_object::retrain_bins` | `unsigned char *r = m + 0xa81c + i * 0x2c;` |
| 528 | `m + 0xa81e` | 0xa81e | `v34_object::retrain_bins[0].inc` | `*(short *)(m + 0xa81e) = 0x600;` |
| 529 | `m + 0xa84a` | 0xa84a | `v34_object::retrain_bins[1].inc` | `*(short *)(m + 0xa84a) = 0x800;` |
| 530 | `m + 0xa876` | 0xa876 | `v34_object::retrain_bins[2].inc` | `*(short *)(m + 0xa876) = 0xa00;` |
| 532 | `m + 0xa24a` | 0xa24a | `v34_object::retrain_state` | `*(short *)(m + 0xa24a) = 1;` |
| 533 | `m + 0xa24c` | 0xa24c | `v34_object::retrain_phase` | `*(int *)(m + 0xa24c) = 0;` |
| 534 | `m + 0xa250` | 0xa250 | `v34_object::retrain_runs` | `*(short *)(m + 0xa250) = 0;` |
| 535 | `m + 0xa252` | 0xa252 | `v34_object::retrain_quiet_runs` | `*(short *)(m + 0xa252) = 3;` |
| 536 | `m + 0xa254` | 0xa254 | `v34_object::retrain_tone_runs` | `*(short *)(m + 0xa254) = 9;` |
| 537 | `m + 0xa8a0` | 0xa8a0 | `v34_object::<unsigned char unmapped_a8a0[0xa8a4 - 0xa8a0];>` | `*(int *)(m + 0xa8a0) = 0;` |
| 544 | `m + 0x3588` | 0x3588 | `v34_object::short_3588` | `*(short *)(m + 0x3588) = 0;` |
| 545 | `m + 0x358a` | 0x358a | `v34_object::short_358a` | `*(short *)(m + 0x358a) = 0;` |
| 546 | `m + 0xaa78` | 0xaa78 | `v34_object::short_aa78` | `*(short *)(m + 0xaa78) = 0;` |
| 547 | `m + 0x2aa0` | 0x2aa0 | `v34_object::tx_fill_target` | `*(short *)(m + 0x2aa0) = 6;` |
| 548 | `m + 0x2aa2` | 0x2aa2 | `v34_object::vect_idx` | `*(short *)(m + 0x2aa2) = 0;` |
| 549 | `m + 0x25d6` | 0x25d6 | `v34_object::<unsigned char unmapped_25d6[0x25dc - 0x25d6];>` | `*(short *)(m + 0x25d6) = (short)0x8990;` |
| 550 | `m + 0x25d8` | 0x25d8 | `v34_object::<unsigned char unmapped_25d6[0x25dc - 0x25d6];>` | `*(short *)(m + 0x25d8) = 0;` |
| 551 | `m + 0x25da` | 0x25da | `v34_object::<unsigned char unmapped_25d6[0x25dc - 0x25d6];>` | `*(short *)(m + 0x25da) = 0;` |
| 555 | `m + 0xe84` | 0xe84 | `v34_object::<unsigned char unmapped_0e84[0x2074 - 0xe84];>` | `*(short *)(m + 0xe84 + i * 2) = 0;` |
| 556 | `m + 0x2a68` | 0x2a68 | `v34_object::<unsigned char unmapped_2a68[0x2a80 - 0x2a68];>` | `*(short *)(m + 0x2a68 + i * 2) = 0;` |
| 595 | `rx + 0x13c` | 0x3a0 | `v34_receiver::rms_buf` | `short *w = (short *)((char *)rx + 0x13c);` |
| 606 | `obj + 0x3564` | 0x3564 | `v34_detector::coeff` | `detectorinit((struct v34_detector *)((char *)obj + 0x3564),` |

### setfinalrate

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 646 | `m + 0xa9de` | 0xa9de | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `unsigned short a9de = *(unsigned short *)(m + 0xa9de);` |
| 647 | `m + 0xa9e0` | 0xa9e0 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `unsigned short a9e0 = *(unsigned short *)(m + 0xa9e0);` |
| 648 | `m + 0xa9e2` | 0xa9e2 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `unsigned short a9e2 = *(unsigned short *)(m + 0xa9e2);` |
| 649 | `m + 0xaa84` | 0xaa84 | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_baud    = (short *)(m + 0xaa84);` |
| 650 | `m + 0xaa8a` | 0xaa8a | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_preemp  = (short *)(m + 0xaa8a);` |
| 652 | `m + 0xaa94` | 0xaa94 | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_carrier = (short *)(m + 0xaa94);` |
| 653 | `m + 0xaa96` | 0xaa96 | `v34_object::baud_rate` | `short *rx_baud    = (short *)(m + 0xaa96);` |
| 654 | `m + 0xaaa8` | 0xaaa8 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *rx_carrier = (short *)(m + 0xaaa8);` |

### setupreceiver

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 809 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |
| 811 | `m + 0xaa96` | 0xaa96 | `v34_object::baud_rate` | `short baud = *(short *)(m + 0xaa96);` |
| 812 | `m + 0xaaa8` | 0xaaa8 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short carrier = *(short *)(m + 0xaaa8);` |
| 884 | `obj + 0x3564` | 0x3564 | `v34_detector::coeff` | `detectorinit((struct v34_detector *)((char *)obj + 0x3564),` |

### v34handshakinit

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 1289 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |
| 1294 | `m + 0x2218` | 0x2218 | `v34_object::hs_mode` | `*(int *)(m + 0x2218) = 0;` |
| 1296 | `m + 0x248` | 0x248 | `v34_object::<unsigned char unmapped_0240[0x24c - 0x240];>` | `delta = *(int *)(m + 0x248);` |
| 1298 | `m + 0x238` | 0x238 | `v34_object::sample_count` | `unsigned d = (unsigned)(*(int *)(m + 0x238) - delta);` |
| 1301 | `m + 0x238` | 0x238 | `v34_object::sample_count` | `*(int *)(m + 0x238) = (int)d;` |
| 1302 | `m + 0x248` | 0x248 | `v34_object::<unsigned char unmapped_0240[0x24c - 0x240];>` | `*(int *)(m + 0x248) = 0;` |
| 1304 | `m + 0x238` | 0x238 | `v34_object::sample_count` | `*(int *)(m + 0x238) = 0;` |
| 1305 | `m + 0x248` | 0x248 | `v34_object::<unsigned char unmapped_0240[0x24c - 0x240];>` | `*(int *)(m + 0x248) = (int)0xfff15a00;` |
| 1309 | `m + 0x238` | 0x238 | `v34_object::sample_count` | `base = *(int *)(m + 0x238);` |
| 1310 | `m + 0x244` | 0x244 | `v34_object::<unsigned char unmapped_0240[0x24c - 0x240];>` | `*(int *)(m + 0x244) = base;` |
| 1311 | `m + 0x23c` | 0x23c | `v34_object::timeout_deadline` | `*(int *)(m + 0x23c) = base + 0x69780;` |
| 1337 | `m + 0xaa70` | 0xaa70 | `v34_object::paa70` | `*(short **)(m + 0xaa70) = (short *)(m + 0xa97c);` |
| 1349 | `m + 0xa97c` | 0xa97c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `V34SetINFO0dBits(obj, (short *)(m + 0xa97c));` |
| 1362 | `m + 0xac14` | 0xac14 | `v34_object::short_ac14` | `short n = (short)(*(unsigned short *)(m + 0xac14) + 1);` |
| 1368 | `m + 0xac12` | 0xac12 | `v34_object::short_ac12` | `(short)(*(unsigned short *)(m + 0xac12) + 1));` |
| 1406 | `m + 0xaa0c` | 0xaa0c | `v34_object::info_rates` | `unsigned char *r = m + 0xaa0c;` |
| 1408 | `r + 0x14` | 0xaa20 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x14) = -1;` |
| 1409 | `r + 0x16` | 0xaa22 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x16) = 0;` |
| 1410 | `r + 0x18` | 0xaa24 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x18) = 0;` |
| 1411 | `r + 0x1a` | 0xaa26 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1a) = 0;` |
| 1412 | `r + 0x1c` | 0xaa28 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1c) = 0;` |
| 1413 | `r + 0x1e` | 0xaa2a | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1e) = 0;` |
| 1414 | `r + 0x20` | 0xaa2c | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x20) = 0;` |
| 1415 | `r + 0x22` | 0xaa2e | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x22) = 0;` |
| 1416 | `r + 0x24` | 0xaa30 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(int *)(r + 0x24) = 0;` |
| 1417 | `r + 0x28` | 0xaa34 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x28) = 0;` |
| 1418 | `r + 0x2a` | 0xaa36 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x2a) = 0;` |
| 1419 | `r + 0x2c` | 0xaa38 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(int *)(r + 0x2c) = 0;` |
| 1457 | `m + 0xaa70` | 0xaa70 | `v34_object::paa70` | `*(short **)(m + 0xaa70) = (short *)(m + 0xa97c);` |
| 1459 | `m + 0xaa6c` | 0xaa6c | `v34_object::paa6c` | `*(short **)(m + 0xaa6c) = (short *)(m + 0xa94c);` |
| 1461 | `m + 0xa94c` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `VPcmV34SetMohMessageBits(obj, (short *)(m + 0xa94c));` |
| 1474 | `r + 0x14` | 0xaa20 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x14) = -1;` |
| 1475 | `r + 0x16` | 0xaa22 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x16) = 1;` |
| 1476 | `r + 0x18` | 0xaa24 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x18) = 8;` |
| 1477 | `r + 0x1a` | 0xaa26 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1a) = 0;` |
| 1478 | `r + 0x1c` | 0xaa28 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1c) = 8;` |
| 1479 | `r + 0x1e` | 0xaa2a | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x1e) = 0;` |
| 1480 | `r + 0x20` | 0xaa2c | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x20) = 0;` |
| 1481 | `r + 0x22` | 0xaa2e | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x22) = 0;` |
| 1482 | `r + 0x24` | 0xaa30 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(int *)(r + 0x24) = 0xf72;` |
| 1483 | `r + 0x28` | 0xaa34 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x28) = 0xc;` |
| 1484 | `r + 0x2a` | 0xaa36 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(short *)(r + 0x2a) = 0xc;` |
| 1485 | `r + 0x2c` | 0xaa38 | `v34_object::<unsigned char unmapped_aa10[0xaa3c - 0xaa10];>` | `*(int *)(r + 0x2c) = 0xf72;` |
| 1499 | `m + 0x3564` | 0x3564 | `v34_detector::coeff` | `detectorinit((struct v34_detector *)(m + 0x3564),` |

### probeselect

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 2144 | `m + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)(m + 0x264);` |
| 2145 | `m + 0xa9ac` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `short *msg = (short *)(m + 0xa9ac);` |
| 2153 | `m + 0xaa84` | 0xaa84 | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_baud		= (short *)(m + 0xaa84);` |
| 2154 | `m + 0xaa8a` | 0xaa8a | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_preemp	= (short *)(m + 0xaa8a);` |
| 2156 | `m + 0xaa94` | 0xaa94 | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `short *tx_carrier	= (short *)(m + 0xaa94);` |
| 2157 | `m + 0xaa96` | 0xaa96 | `v34_object::baud_rate` | `short *rx_baud		= (short *)(m + 0xaa96);` |
| 2158 | `m + 0xaaa8` | 0xaaa8 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *rx_carrier	= (short *)(m + 0xaaa8);` |
| 2161 | `m + 0xaa9a` | 0xaa9a | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *pe2400		= (short *)(m + 0xaa9a);` |
| 2162 | `m + 0xaa9c` | 0xaa9c | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *pe2800		= (short *)(m + 0xaa9c);` |
| 2163 | `m + 0xaaa0` | 0xaaa0 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *pe3000		= (short *)(m + 0xaaa0);` |
| 2164 | `m + 0xaaa2` | 0xaaa2 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *pe3200		= (short *)(m + 0xaaa2);` |
| 2165 | `m + 0xaaa4` | 0xaaa4 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `short *pe3429		= (short *)(m + 0xaaa4);` |
| 2191 | `m + 0xaac4` | 0xaac4 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `snr_l1 = *(int *)(m + 0xaac4);` |
| 2192 | `m + 0xaac8` | 0xaac8 | `v34_object::<unsigned char unmapped_aa98[0xaad0 - 0xaa98];>` | `snr_l2 = *(int *)(m + 0xaac8);` |
| 2412 | `m + 0x359c` | 0x359c | `v34_object::role` | `role = *(short *)(m + 0x359c);` |
| 2414 | `m + 0x359a` | 0x359a | `v34_object::<unsigned char unmapped_3598[0x359c - 0x3598];>` | `if (*(short *)(m + 0x359a) != 0)` |
| 2439 | `m + 0xa9ea` | 0xa9ea | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `((*(unsigned short *)(m + 0xa9ea) >> 1)` |
| 2482 | `m + 0xa9e8` | 0xa9e8 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `((*(unsigned short *)(m + 0xa9e8) >> 2)` |
| 2540 | `m + 0xa9e6` | 0xa9e6 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `((*(unsigned short *)(m + 0xa9e6) >> 3)` |
| 2601 | `m + 0xa9e4` | 0xa9e4 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `((*(unsigned short *)(m + 0xa9e4) >> 4) & 0xf), 4);` |
| 2628 | `m + 0xa9e0` | 0xa9e0 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `if ((*(unsigned short *)(m + 0xa9e0) & 0x3c) == 0)` |
| 2636 | `m + 0xa9de` | 0xa9de | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(((*(unsigned short *)(m + 0xa9de) & 3) << 2)` |
| 2637 | `m + 0xa9e0` | 0xa9e0 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `\| ((*(unsigned short *)(m + 0xa9e0) & 0xc0) >> 6)),` |

### settxlevel

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 2696 | `m + 0x25d4` | 0x25d4 | `v34_object::tx_scale` | `int scale = *(short *)(m + 0x25d4);` |
| 2738 | `m + 0x25d4` | 0x25d4 | `v34_object::tx_scale` | `(int)*(short *)(m + 0x25d4), (int)want,` |
| 2741 | `m + 0x25d4` | 0x25d4 | `v34_object::tx_scale` | `*(short *)(m + 0x25d4) = (short)((scale * 0x4b4b + 0x2000) >> 14);` |

### v34setuptxmit

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 2770 | `m + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)(m + 0x264);` |
| 2773 | `m + 0xa9dc` | 0xa9dc | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `settxlevel(obj, (const short *)(m + 0xa9dc));` |
| 2777 | `m + 0x1450` | 0x1450 | `v34_modulator::taps` | `V34SetupModulator((struct v34_modulator *)(m + 0x1450),` |
| 2778 | `m + 0xaa84` | 0xaa84 | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `*(short *)(m + 0xaa84), *(short *)(m + 0xaa94),` |
| 2779 | `m + 0xaa8a` | 0xaa8a | `v34_object::<unsigned char unmapped_aa80[0xaa96 - 0xaa80];>` | `*(short *)(m + 0xaa8a), pcm, 1);` |

### t3m_errrec_core

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 3531 | `f->m + T3M_MSGREC0` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `unsigned char *r = f->m + T3M_MSGREC0;` |
| 3562 | `r + 0x14` | 0xa960 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x14) = -1;` |
| 3563 | `r + 0x16` | 0xa962 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x16) = 1;` |
| 3564 | `r + 0x18` | 0xa964 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x18) =` |
| 3567 | `r + 0x1a` | 0xa966 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1a) = 0;` |
| 3568 | `r + 0x1c` | 0xa968 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1c) = 8;` |
| 3569 | `r + 0x1e` | 0xa96a | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1e) = 0;` |
| 3570 | `r + 0x20` | 0xa96c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x20) = 1;` |
| 3571 | `r + 0x22` | 0xa96e | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x22) = 0;` |
| 3572 | `r + 0x24` | 0xa970 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(int *)(r + 0x24) = 0xf72;` |
| 3573 | `r + 0x28` | 0xa974 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x28) = 0xc;` |
| 3574 | `r + 0x2a` | 0xa976 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x2a) = 0xc;` |
| 3575 | `r + 0x2c` | 0xa978 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(int *)(r + 0x2c) = 0xf72;` |

### t3m_micro49

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 3953 | `f->rx + T3M_RX_F264` | 0x264 | `v34_object::rxq` | `*(short *)((unsigned char *)f->rx + T3M_RX_F264) = f->rx->agc_gain;` |

### t3m_micro51

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4108 | `f->m + T3M_DETECTOR` | 0x3564 | `v34_detector::coeff` | `detectorinit((struct v34_detector *)(f->m + T3M_DETECTOR),` |
| 4129 | `f->m + T3M_INFOREC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `w = (unsigned short *)(f->m + T3M_INFOREC);` |
| 4182 | `f->m + T3M_SELFPTR` | 0xaa6c | `v34_object::paa6c` | `r = *(unsigned char **)(f->m + T3M_SELFPTR);` |

### t3m_micro59

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4350 | `f->m + T3M_DETECTOR` | 0x3564 | `v34_detector::coeff` | `(struct v34_detector *)(f->m + T3M_DETECTOR),` |
| 4435 | `f->m + T3M_SELFPTR` | 0xaa6c | `v34_object::paa6c` | `*(unsigned char **)(f->m + T3M_SELFPTR) = f->m + T3M_MSGREC0;` |

### t3m_micro55

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4561 | `f->m + T3M_SELFPTR` | 0xaa6c | `v34_object::paa6c` | `*(unsigned char **)(f->m + T3M_SELFPTR) = f->m + T3M_MSGREC0;` |

### t3m_micro58

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4640 | `f->m + T3M_SELFPTR` | 0xaa6c | `v34_object::paa6c` | `unsigned char *r = *(unsigned char **)(f->m + T3M_SELFPTR);` |
| 4675 | `f->rx + T3M_RX_F264` | 0x264 | `v34_object::rxq` | `*(short *)((unsigned char *)f->rx + T3M_RX_F264) =` |
| 4704 | `f->m + T3M_SELFPTR` | 0xaa6c | `v34_object::paa6c` | `*(unsigned char **)(f->m + T3M_SELFPTR) =` |

### t3c_getb

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4745 | `obj + off` | param | `?` | `return *((const unsigned char *)obj + off);` |

### t3c_putb

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4751 | `obj + off` | param | `?` | `*((unsigned char *)obj + off) = v;` |

### t3c_geti

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4757 | `obj + off` | param | `?` | `return *(const int *)((const char *)obj + off);` |

### t3c_puti

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4763 | `obj + off` | param | `?` | `*(int *)((char *)obj + off) = v;` |

### t3c_putp

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4769 | `obj + off` | param | `?` | `*(void **)((char *)obj + off) = p;` |

### t3c_micro_moh_tone

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 4961 | `obj + T3C_BLK_A97C` | 0xa97c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T3C_PTR_AA70, (char *)obj + T3C_BLK_A97C);` |
| 4962 | `obj + T3C_BLK_A94C` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T3C_PTR_AA6C, (char *)obj + T3C_BLK_A94C);` |

### t41_getp

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 5104 | `obj + off` | param | `?` | `return *(void *const *)((const char *)obj + off);` |

### t41_info_marks

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 5566 | `obj + T41_BLK_A9AC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T41_PTR_AA6C, (char *)obj + T41_BLK_A9AC);` |

### t46_init_record

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 5749 | `obj + T46_INFO0A` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `char *r = (char *)obj + T46_INFO0A;` |
| 5753 | `r + 0x14` | 0xa960 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x14) = -1;` |
| 5754 | `r + 0x1a` | 0xa966 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1a) = 0;` |
| 5755 | `r + 0x1e` | 0xa96a | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1e) = 0;` |
| 5756 | `r + 0x22` | 0xa96e | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x22) = 0;` |
| 5757 | `r + 0x18` | 0xa964 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x18) = arm;` |
| 5758 | `r + 0x1c` | 0xa968 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x1c) = 8;` |
| 5759 | `r + 0x16` | 0xa962 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x16) = 1;` |
| 5760 | `r + 0x24` | 0xa970 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(int *)(r + 0x24) = 0xf72;` |
| 5761 | `r + 0x2c` | 0xa978 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(int *)(r + 0x2c) = 0xf72;` |
| 5762 | `r + 0x28` | 0xa974 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x28) = 0xc;` |
| 5763 | `r + 0x2a` | 0xa976 | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x2a) = 0xc;` |
| 5764 | `r + 0x20` | 0xa96c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `*(short *)(r + 0x20) = 1;` |

### t46_body_detected

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 5838 | `obj + T46_INFO0A` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T3C_PTR_AA6C, (char *)obj + T46_INFO0A);` |

### t46_body_retrain

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 5863 | `obj + T46_INFO0A` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T3C_PTR_AA6C, (char *)obj + T46_INFO0A);` |
| 5864 | `obj + T46_INFO0D` | 0xa97c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T3C_PTR_AA70, (char *)obj + T46_INFO0D);` |
| 5866 | `obj + T46_INFO0A` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `V34SetINFO0aBits(obj, (short *)((char *)obj + T46_INFO0A));` |
| 5869 | `obj + T3C_PTR_AA70` | 0xaa70 | `v34_object::paa70` | `*(short **)((char *)obj + T3C_PTR_AA70));` |

### t46_micro_tx_phase1_ans

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6039 | `obj + T3C_PTR_AA6C` | 0xaa6c | `v34_object::paa6c` | `short *r = *(short **)((char *)obj + T3C_PTR_AA6C);` |

### t44_record

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6217 | `obj + off` | param | `?` | `return *(short *const *)((const char *)obj + off);` |

### t44_det_info_restart

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6257 | `obj + T44_BLK_A94C` | 0xa94c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `short *blk = (short *)((char *)obj + T44_BLK_A94C);` |

### t44_accept_len26

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6616 | `obj + T44_PROBE` | 0xa320 | `v34_object::probe_bins` | `V34GiveProbeResults(obj, (const char *)obj + T44_PROBE);` |
| 6699 | `obj + T44_REC_A9DC` | 0xa9dc | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(const short *)((const char *)obj + T44_REC_A9DC));` |

### t44_accept_len4d

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6747 | `obj + T44_REC_A9DC` | 0xa9dc | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(const short *)((const char *)obj + T44_REC_A9DC));` |
| 6754 | `obj + T44_REC_A9AC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T44_PTR_AA6C, (char *)obj + T44_REC_A9AC);` |
| 6758 | `obj + T44_PROBE` | 0xa320 | `v34_object::probe_bins` | `V34GiveProbeResults(obj, (const char *)obj + T44_PROBE);` |
| 6794 | `obj + T44_REC_A9AC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(const short *)((const char *)obj + T44_REC_A9AC));` |

### t44_det_info_accept

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 6896 | `obj + T44_REC_A97C` | 0xa97c | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `V34GiveINFO0dBits(obj, (const short *)((char *)obj + T44_REC_A97C));` |

### t53_rx_det_ab

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 7223 | `obj + T41_BLK_A9AC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(char *)obj + T41_BLK_A9AC);` |
| 7225 | `obj + T41_BLK_A9AC` | 0xa9ac | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(short *)((char *)obj + T41_BLK_A9AC));` |
| 7270 | `obj + 0xa9dc` | 0xa9dc | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `t3c_putp(obj, T41_PTR_AA70, (char *)obj + 0xa9dc);` |

### t72_nsamples

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 8451 | `rx + T72_RX_SAMPS` | 0x370 | `v34_receiver::<unsigned char pad_000[0x120 - 0x0];>` | `- (const short *)((const char *)rx + T72_RX_SAMPS));` |

### t72_update_both

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 8464 | `rx + T72_RX_SAMPS` | 0x370 | `v34_receiver::<unsigned char pad_000[0x120 - 0x0];>` | `const short *in = (const short *)((const char *)rx + T72_RX_SAMPS);` |

### t72_probe_done

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 8600 | `rx + T72_RX_F238` | 0x49c | `v34_object::timing_offset` | `*(const int *)((const char *)rx + T72_RX_F238));` |
| 8628 | `rx + T3M_RX_F264` | 0x4c8 | `v34_receiver::<unsigned char pad_264[0x266 - 0x264];>` | `((const char *)rx + T3M_RX_F264);` |

### t72_ladder

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 8663 | `rx + T72_RX_SAMPS` | 0x370 | `v34_receiver::<unsigned char pad_000[0x120 - 0x0];>` | `(const short *)((const char *)rx + T72_RX_SAMPS), n);` |

### t72_rx_l1

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 8890 | `obj + T72_BLK_A9DC` | 0xa9dc | `v34_object::<unsigned char unmapped_a948[0xaa0c - 0xa948];>` | `(char *)obj + T72_BLK_A9DC);` |
| 8946 | `rx + T72_RX_SAMPS` | 0x370 | `v34_receiver::<unsigned char pad_000[0x120 - 0x0];>` | `(const short *)((const char *)rx + T72_RX_SAMPS),` |

### v34handshak

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 9317 | `frame.rx + T3M_RX_FSKIN` | 0x370 | `v34_receiver::<unsigned char pad_000[0x120 - 0x0];>` | `fskin = (const short *)((unsigned char *)frame.rx + T3M_RX_FSKIN);` |

### dp_rxget

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 9617 | `obj->rxq + off` | param | `?` | `return *(const short *)((const char *)&obj->rxq + off);` |

### dp_rxput

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 9623 | `obj->rxq + off` | param | `?` | `*(short *)((char *)&obj->rxq + off) = v;` |

### V34SetupDemodulator

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 9923 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |

### setInitialPhase

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 10017 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |

### setTimingStateParameters

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 10119 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |

### TimingV34

| line | base + off | abs | resolves to | source |
|---:|---|---:|---|---|
| 10208 | `obj + 0x264` | 0x264 | `v34_object::rxq` | `struct v34_receiver *rx = (struct v34_receiver *)((char *)obj + 0x264);` |

## Remaining `(char *)` / byte-pointer lines

Every other line in the file that casts through `char *` or
`unsigned char *` but is not one of the rows above, with the reason it is
not resolved to an object offset.  Alias declarations and `#define`s are
context rather than access sites; `via pointer` means the base is a value
loaded from the object (a staged record) and the offset is relative to that
record, not to the object.

| line | source | note |
|---:|---|---|
| 508 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 645 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 810 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 1290 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 1471 | `unsigned char *r = (unsigned char *)` | alias declaration |
| 2142 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 2693 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 2769 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 2829 | `unsigned char *m = (unsigned char *)obj;` | alias declaration |
| 2989 | `#define T3C_DET(obj)	((struct v34_detector *)((char *)(obj) + T3C_DETECTOR))` | macro definition |
| 3267 | `f->m = (unsigned char *)obj;` | via pointer |
| 4351 | `(const short *)((unsigned char *)f->rx` | via pointer |
| 5098 | `#define T41_RX(obj)	((struct v34_receiver *)((char *)(obj) + 0x0264))` | macro definition |
| 5099 | `#define T41_DET(obj)	((struct v34_detector *)((char *)(obj) + T41_DETECTOR))` | macro definition |
| 5230 | `*(short *)((char *)rec + 0x14) = -1;` | via pointer |
| 6229 | `*(short *)((char *)rec + off) = v;` | via pointer |
| 6235 | `*(int *)((char *)rec + off) = v;` | via pointer |
| 7400 | `#define T4_RX(obj)	((struct v34_receiver *)((char *)(obj) + 0x0264))` | macro definition |
| 7401 | `#define T4_M(p)		((unsigned char *)(p))` | macro definition |
| 7406 | `#define T4_U8(p, off)	(*(unsigned char *)(T4_M(p) + (off)))` | macro definition |

## Appendix: offset constants defined in this file

The later half of the file already abstracts most offsets behind named
constants.  They are listed here so the reconstruction can retire them as
the members they name are added; the *base* a constant applies to is not
uniform -- some are object offsets, some are receiver offsets, and the
`T44_R_*` family offsets a staged message record.  The site tables above
show the base actually used at each reference, which is the authority.

| constant | offset |
|---|---:|
| `T3C_TIMER_LO` | 0x238 |
| `T3C_TIMER_HI` | 0x23c |
| `T3C_LVL_COUNT` | 0x234 |
| `T3C_MODE` | 0x2218 |
| `T3C_DETECTOR` | 0x3564 |
| `T3C_F358C` | 0x358c |
| `T3C_FSKGATE` | 0xa8a0 |
| `T3C_BLK_A94C` | 0xa94c |
| `T3C_BLK_A97C` | 0xa97c |
| `T3C_COUNT` | 0xaa78 |
| `T3C_COUNT_SRC` | 0xaa7c |
| `T3C_PTR_AA6C` | 0xaa6c |
| `T3C_PTR_AA70` | 0xaa70 |
| `T3C_F356A` | 0x356a |
| `T3C_FAAE2` | 0xaae2 |
| `T3C_FABE4` | 0xabe4 |
| `T3C_FABE6` | 0xabe6 |
| `T3C_FABF8` | 0xabf8 |
| `T3C_FABF9` | 0xabf9 |
| `T3C_FABFC` | 0xabfc |
| `T3C_RX_SAMPS` | 0x10c |
| `T3M_TICK` | 0x234 |
| `T3M_ELAPSED` | 0x238 |
| `T3M_DEADLINE` | 0x23c |
| `T3M_MODE` | 0x2218 |
| `T3M_COUNTER` | 0xaa78 |
| `T3M_FSKGATE` | 0xa8a0 |
| `T3M_TOGGLE` | 0x358c |
| `T3M_F3588` | 0x3588 |
| `T3M_F358A` | 0x358a |
| `T3M_FABAE` | 0xabae |
| `T3M_FABC2` | 0xabc2 |
| `T3M_FABFF` | 0xabff |
| `T3M_F0240` | 0x240 |
| `T3M_FILTDELAY` | 0xaa7c |
| `T3M_F35A0` | 0x35a0 |
| `T3M_F35A2` | 0x35a2 |
| `T3M_INFOREC` | 0xa9ac |
| `T3M_SELFPTR` | 0xaa6c |
| `T3M_TXBAUD` | 0xaa84 |
| `T3M_TXSCALE` | 0xaa90 |
| `T3M_TXCARRIER` | 0xaa94 |
| `T3M_RXCARRIER` | 0xaaa8 |
| `T3M_RXSCALE` | 0xaaac |
| `T3M_DETECTOR` | 0x3564 |
| `T3M_RX_F264` | 0x264 |
| `T3M_MSGREC0` | 0xa94c |
| `T3M_RX_FSKIN` | 0x10c |
| `T3M_F0E4C` | 0xe4c |
| `T41_DETECTOR` | 0x3564 |
| `T41_F3588` | 0x3588 |
| `T41_F358A` | 0x358a |
| `T41_F358C` | 0x358c |
| `T41_F35A0` | 0x35a0 |
| `T41_BLK_A94C` | 0xa94c |
| `T41_BLK_A9AC` | 0xa9ac |
| `T41_PTR_AA6C` | 0xaa6c |
| `T41_PTR_AA70` | 0xaa70 |
| `T41_COUNT` | 0xaa78 |
| `T41_FAA7A` | 0xaa7a |
| `T41_RTD` | 0xaa7e |
| `T41_ABAE` | 0xabae |
| `T41_FABC2` | 0xabc2 |
| `T41_FABE8` | 0xabe8 |
| `T41_FABF8` | 0xabf8 |
| `T41_RX_SAMPS` | 0x10c |
| `T46_V90RX` | 0x24c |
| `T46_F3588` | 0x3588 |
| `T46_F358A` | 0x358a |
| `T46_F358C` | 0x358c |
| `T46_INFO0A` | 0xa94c |
| `T46_INFO0D` | 0xa97c |
| `T46_COUNT3` | 0xaa7a |
| `T46_MSG` | 0xabae |
| `T46_MSG_LAST` | 0xabc2 |
| `T46_RETRAIN` | 0xac00 |
| `T46_CNT_LOW` | 0xc7 |
| `T46_CNT_HIGH` | 0x4b0 |
| `T46_TONE_LIMIT` | 0x18f |
| `T46_COUNT3_LIM` | 0xc |
| `T44_BLK_A94C` | 0xa94c |
| `T44_REC_A97C` | 0xa97c |
| `T44_COUNT_SRC` | 0xaa7c |
| `T44_PTR_AA6C` | 0xaa6c |
| `T44_PTR_AA70` | 0xaa70 |
| `T44_COUNT` | 0xaa78 |
| `T44_FAA7A` | 0xaa7a |
| `T44_F3588` | 0x3588 |
| `T44_F358A` | 0x358a |
| `T44_FABAE` | 0xabae |
| `T44_FABC2` | 0xabc2 |
| `T44_F356A` | 0x356a |
| `T44_F358C` | 0x358c |
| `T44_F35A2` | 0x35a2 |
| `T44_PROBE` | 0xa320 |
| `T44_REC_A9AC` | 0xa9ac |
| `T44_REC_A9DC` | 0xa9dc |
| `T44_TXBAUD` | 0xaa84 |
| `T44_CARRIER` | 0xaaa8 |
| `T44_RXCARRDESC` | 0xaab0 |
| `T44_FAA80` | 0xaa80 |
| `T44_FABF8` | 0xabf8 |
| `T44_R_BYTES` | 0x0 |
| `T44_R_CRC` | 0x14 |
| `T44_R_F16` | 0x16 |
| `T44_R_NBITS` | 0x18 |
| `T44_R_F1A` | 0x1a |
| `T44_R_F1C` | 0x1c |
| `T44_R_F1E` | 0x1e |
| `T44_R_F20` | 0x20 |
| `T44_R_F22` | 0x22 |
| `T44_R_F24` | 0x24 |
| `T44_R_F28` | 0x28 |
| `T44_R_F2A` | 0x2a |
| `T44_R_F2C` | 0x2c |
| `T4_RXF11C` | 0x11c |
| `T4_RXF11E` | 0x11e |
| `T4_RXF120` | 0x120 |
| `T4_PLLCNT` | 0x25da |
| `T4_MPCOEF` | 0x2a68 |
| `T4_F356C` | 0x356c |
| `T4_F3570` | 0x3570 |
| `T4_F3576` | 0x3576 |
| `T4_F3598` | 0x3598 |
| `T4_MDLEN` | 0x35a2 |
| `T4_MPTBL` | 0xaa0c |
| `T4_MPRUN` | 0xaa26 |
| `T4_MPIDX` | 0xaa2a |
| `T4_MPACC` | 0xaa30 |
| `T4_MPBITS` | 0xaa34 |
| `T4_MPCAPS` | 0xaa3c |
| `T4_FAA80` | 0xaa80 |
| `T4_RXCARRDESC` | 0xaab0 |
| `T4_RTSCALE` | 0xaacc |
| `T72_F358C` | 0x358c |
| `T72_F359C` | 0x359c |
| `T72_FSKGATE` | 0xa8a0 |
| `T72_BLK_A9DC` | 0xa9dc |
| `T72_PTR_AA70` | 0xaa70 |
| `T72_NL_NOISE` | 0xaab4 |
| `T72_NL_SIGNAL` | 0xaab8 |
| `T72_PB_NOISE` | 0xaabc |
| `T72_PB_SIGNAL` | 0xaac0 |
| `T72_NL_RATIO` | 0xaac4 |
| `T72_PB_RATIO` | 0xaac8 |
| `T72_FAACC` | 0xaacc |
| `T72_RX_SAMPS` | 0x10c |
| `T72_RX_F238` | 0x238 |

