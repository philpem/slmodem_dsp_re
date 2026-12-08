#!/usr/bin/env python3
"""Per-function POSITIONAL BYTE IDENTITY: did we reproduce the function exactly?

WHY THIS EXISTS, AND WHY `compare.py` IS NOT IT

`compare.py` runs `objdump -d --no-show-raw-insn` and compares MNEMONICS with
operands dropped.  That is deliberate and it answers a real question, but it
cannot answer the first one anybody actually asks: **is our function the same
bytes in the same places as the object's?**  Two functions storing different
constants to different offsets both read as `mov mov mov` to that tool.

Its other number is worse for this purpose.  The "total code: blob N bytes,
ours M (P%)" line is a SIZE RATIO over the whole tree, and a size ratio moves
when we emit more code, not when we emit more of the right code -- `-O3` took
it from 77.3% to 89.0% while the count of matching functions did not move at
all (finding F616).  It is a rough gauge of completion and nothing else, and it
has already misled once: the MP CRC work found a source form whose BYTE COUNT
was closer while its instruction sequence was further away.

The headline reports EXACT, REGALLOC and NONMATCH, with unresolved or missing
evidence separate. NONMATCH combines mismatching bytes, extents and relocation
targets: equal size is not fidelity. Low-level verdicts and legacy JSON counters
remain diagnostic/compatibility records, not independent fidelity grades.

Per-function longest contiguous instruction runs are diagnostic: see fidelity.py
for normalization. They preserve widths, condition mnemonics, constants, memory
operands and canonical targets, but do not prove register relationships or branch
destinations. A 100% reference run can still have extra candidate instructions.

The legacy grade01 ratchet membership includes UNRESOLVED and remains unchanged.
The headline matched count is EXACT + REGALLOC and excludes UNRESOLVED.
New floors also bank matched_symbols: each named function must retain an EXACT
or REGALLOC proof, independently of any reviewed EXACT displacement.

RELOCATED FIELDS ARE COMPARED BY TARGET, NOT BY VALUE, and that is not a
loosening -- it is the only correct comparison.  A four-byte field under an
`R_386_32` or `R_386_PC32` holds an inline addend that the linker combines with
the relocation destination.  Different section layouts can encode the same
destination differently, so each relocated field is compared by relocation
type and canonical destination, retaining the addend for both kinds.
A function that is byte-equal everywhere else but CALLS SOMETHING
DIFFERENT is reported separately, as `RELOC`, because that is a real
difference this tool must not hide.

Function identity here compares relocation destination identity.  Symbol
binding and visibility remain separate whole-object checks; canonicalizing a
destination does not prove the same symbol interposition or export behavior.

    tools/toolchain/byteident.py                  counts, then the misses
    tools/toolchain/byteident.py --list-exact     the exact set, for a diff
    tools/toolchain/byteident.py --link-selected  the body the recovered-order
                                                  partial link keeps, beside the
                                                  worst-copy verdict
    BLOB=/abs/path/to/dsplibs.o TC_OUT=build/tc_out tools/toolchain/byteident.py

Denominator: the symbols the blob and `TC_OUT` both define, which is
`compare.py`'s denominator exactly, so the two numbers are comparable.

`--link-selected` is a DIAGNOSTIC and changes nothing above it.  It reads the
artifacts `make partial-link` already writes (`build/tc_repro/tc_link_manifest.txt`
from `recoverorder.py`, and `build/partial/dsplibs.o` from `partiallink.sh`) and
reports the selected body with `linkedcopies.py`.  It refuses rather than
reporting a clean zero when those inputs are absent.  The report is written to
stderr so the default census on stdout is byte-identical with and without it.

THE THREE PHASES (the owner-approved metric, and what the ratchet enforces)

  1. FUNCTIONS RIGHT -- per-TU grade 0 OR grade 1 (EXACT / UNRESOLVED /
     REGALLOC).  This is the HARD FLOOR: it must never fall, because a fall
     means the function itself got worse.  No review ledger can excuse it.
  2. RIGHT FILE / RIGHT PLACE -- TU attribution, emission order, symbol
     binding, and the body the recovered-order link keeps.  The metric is
     link-selected EXACT: the per-TU EXACT set, corrected by the body the
     partial link actually selects for every multiply-defined name.
  3. REPRODUCE THE BLOB -- positional byte identity of the LINKED object.
     The end target is `make partial-compare-exact`
     (`partialcmp --require-exact --require-raw-exact`).  The per-TU census
     below is progress toward it, not the goal itself.

`--summary` prints one line per phase to stdout.  It is opt-in and
diagnostic; if the partial-link artifacts are absent it reports the
link-selected metric as unavailable rather than failing.

THE DISPLACEMENT LEDGER (`tools/ci/displaced.json`) is the only way an EXACT
or link-selected-EXACT loss can pass the ratchet.  Each reviewed entry pins
the body of the CURRENT head that the loss is about (raw bytes plus canonical
relocation identity, the same SHA-256 `tools/ci/period_metrics.py` uses), the
phase that caused it, where the evidence is, and how re-measurement should
recover it.  The two identities are separate because they are different
bodies: `body_sha256` pins the WORST per-TU copy the census scored, while
`selected_body_sha256` pins the body the recovered-order link selects.
`metric=exact` requires the former, `metric=selected` the latter, and
`metric=both` both.  A selected-body pin is read from the input copy that
`linkedcopies` proves matches the linked body, so unrelated size changes do
not move it.  A name the link defines only ONCE has no independent phase-2
identity -- the linked body is its only body -- so its selected loss is the
same event as its per-TU EXACT loss and is covered by the `exact` entry; the
selected check applies to multiply-defined names.  A loss moves metric only when an entry matches the loss, the
evidence path exists, and the relevant hash still describes the current body.
Stale entries fail: an unreviewed drift must not be inherited as permission.
"""

import argparse
import functools
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

#
# THE RATCHET, mirroring `compare.py`'s -- same reasoning, a different metric.
#
# `compare.py --ratchet` catches the reconstruction moving away from the
# original's CODE GENERATION (mnemonic sequence) with no differential test
# able to see it.  This one catches the same failure mode one grade stricter:
# a symbol that was byte-for-byte EXACT losing that status -- to a size
# change, a relocation change, or merely a different register allocation --
# while `make period` stays green throughout, because a differential test
# proves behavioural equivalence, not code-generation equivalence, and this
# tree's own history (findings F2155, F612, F616, 7796, 7800, 7770) is a
# record of exactly that gap.
#
# The floor is a SYMBOL SET, not a cardinality, and there are three of them:
#
#   grade01_symbols          HARD floor.  EXACT ∪ UNRESOLVED ∪ REGALLOC.  A
#                            fall means the function itself got worse, and no
#                            displacement review can excuse it.
#   exact_symbols            phase 0's set.  A loss may be displaced only while
#                            the symbol is still grade 1 (REGALLOC) and a
#                            reviewed ledger entry pins the current body hash.
#   selected_exact_symbols   phase 2's set: per-TU EXACT corrected by the body
#                            the recovered-order link selects.  A loss may be
#                            displaced by an entry without the grade-1 rule,
#                            because the worst per-TU copy can legitimately be
#                            BYTES while the selected body was EXACT.
#
# An aggregate count lets one function quietly fall out of a bucket while
# another enters it: the headline remains unchanged and the regression is
# certified.  That is precisely backwards for a ratchet -- every symbol it has
# banked must remain banked.  Keep the counts as redundant, human-readable
# integrity checks, but decide every phase from membership.
#
RATCHET = os.path.join(HERE, "byteident_ratchet.json")
RATCHET_EXACT_SYMBOLS = "exact_symbols"
#
# THE THREE-PHASE FLOOR.  `grade01_symbols` is the hard one: a symbol that
# falls out of EXACT ∪ UNRESOLVED ∪ REGALLOC has lost the function itself, and
# unlike an EXACT loss there is no legitimate "the code is still equivalent"
# displacement for it.  `selected_exact_symbols` is phase 2's set: the per-TU
# EXACT set corrected by the body the recovered-order link keeps.
#
RATCHET_GRADE01_SYMBOLS = "grade01_symbols"
RATCHET_SELECTED_EXACT_SYMBOLS = "selected_exact_symbols"
# Optional in historical floors; unlike grade01, this excludes UNRESOLVED.
RATCHET_MATCHED_SYMBOLS = "matched_symbols"

DISPLACED = os.path.join(ROOT, "tools", "ci", "displaced.json")
DISPLACED_METRICS = ("exact", "selected", "both", "cascade")
DISPLACED_PHASES = ("order", "tu-split", "neighbour-codegen")
DISPLACED_TARGETS = ("REGALLOC", "BYTES", "RELOC", "UNRESOLVED")
# The grades a `cascade` entry may displace FROM.  A per-TU cascade can move a
# function out of EXACT, out of grade 0/1, or out of the matched floor, so the
# entry names which it left.
DISPLACED_CASCADE_FROM = ("EXACT", "REGALLOC", "MATCHED")
SHA256 = re.compile(r"[0-9a-f]{64}")


def _evidence_path(evidence, root=ROOT):
    """Resolve a ledger evidence path, refusing anything outside the repo."""
    if not isinstance(evidence, str) or not evidence.strip():
        return None
    path = Path(evidence.split("#", 1)[0])
    if not path.is_absolute():
        path = Path(root) / path
    try:
        path = path.resolve()
        path.relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return None
    return path if path.is_file() else None


def ledger_entry_problem(entry, root=ROOT):
    """Structural and evidence checks shared by the loader and the ratchet.

    Kept here rather than in the loader because the ratchet decision must
    still reject a hand-built or stale entry when the tests call it without a
    file.  Returns a reason string, or None when the entry is well formed.
    """
    if not isinstance(entry, dict):
        return "entry is not an object"
    symbol = entry.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        return "missing symbol"
    if entry.get("metric") not in DISPLACED_METRICS:
        return "%s: metric must be one of %s" % (
            symbol, "/".join(DISPLACED_METRICS))
    metric = entry.get("metric")
    if metric == "cascade":
        if entry.get("from") not in DISPLACED_CASCADE_FROM:
            return "%s: cascade from must be one of %s" % (
                symbol, "/".join(DISPLACED_CASCADE_FROM))
        if not isinstance(entry.get("to"), str) or \
                not entry.get("to").strip():
            return "%s: cascade to must name the current grade" % symbol
        if not isinstance(entry.get("upstream"), str) or \
                not entry.get("upstream").strip():
            return "%s: cascade entry needs upstream" % symbol
        if not isinstance(entry.get("body_sha256"), str) or not \
                SHA256.fullmatch(entry.get("body_sha256", "")):
            return ("%s: cascade entry needs a full 64-hex body_sha256"
                    % symbol)
    else:
        if entry.get("from") != "EXACT":
            return "%s: from must be EXACT" % symbol
        if entry.get("to") not in DISPLACED_TARGETS:
            return "%s: to must be one of %s" % (
                symbol, "/".join(DISPLACED_TARGETS))
        if metric in ("exact", "both"):
            if not isinstance(entry.get("body_sha256"), str) or not \
                    SHA256.fullmatch(entry.get("body_sha256", "")):
                return ("%s: body_sha256 must be a full 64-hex SHA-256 for "
                        "metric=%s" % (symbol, metric))
        if metric in ("selected", "both"):
            if not isinstance(entry.get("selected_body_sha256"), str) or not \
                    SHA256.fullmatch(entry.get("selected_body_sha256", "")):
                return ("%s: selected_body_sha256 must be a full 64-hex "
                        "SHA-256 for metric=%s" % (symbol, metric))
    if entry.get("phase") not in DISPLACED_PHASES:
        return "%s: phase must be one of %s" % (
            symbol, "/".join(DISPLACED_PHASES))
    for field in ("cause", "recovery", "evidence"):
        value = entry.get(field)
        if not isinstance(value, str) or not value.strip():
            return "%s: missing %s" % (symbol, field)
    if _evidence_path(entry["evidence"], root) is None:
        return "%s: evidence path does not exist inside the repository: %s" % (
            symbol, entry["evidence"])
    return None


def validate_displaced(data, root=ROOT):
    """Validate the displacement ledger strictly; return its entries."""
    if not isinstance(data, dict) or data.get("version") != 1 or \
            not isinstance(data.get("displaced"), list):
        raise ValueError(
            "%s requires version 1 and a displaced list" % DISPLACED)
    seen = set()
    for entry in data["displaced"]:
        problem = ledger_entry_problem(entry, root)
        if problem is not None:
            raise ValueError("%s: %s" % (DISPLACED, problem))
        key = (entry["symbol"], entry["metric"])
        if key in seen:
            raise ValueError("%s: duplicate entry for %s (%s)"
                             % (DISPLACED, key[0], key[1]))
        seen.add(key)
    return data["displaced"]


def load_displaced(path=DISPLACED, root=ROOT):
    try:
        with open(path) as stream:
            data = json.load(stream)
    except OSError as error:
        raise ValueError("cannot read %s: %s" % (path, error))
    except ValueError as error:
        raise ValueError("cannot read %s: %s" % (path, error))
    return validate_displaced(data, root)


def selected_exact_set(exact_symbols, report):
    """Phase 2's symbol set from the link-selected audit.

    Start from the per-TU EXACT set, then let the body the recovered-order
    link actually keeps decide every multiply-defined name: add it when that
    body is EXACT, remove it when it is not.  Names the audit could not
    compare have no `linked` verdict and are left as the census graded them.
    """
    selected = set(exact_symbols)
    for row in report.get("duplicates", []):
        linked = row.get("linked")
        if not isinstance(linked, dict) or "grade" not in linked:
            continue
        if linked["grade"] == "EXACT":
            selected.add(row["symbol"])
        else:
            selected.discard(row["symbol"])
    return selected


def body_digest(raw, relocs):
    """Current head body identity, reusing period_metrics' exact payload.

    Imported lazily: `period_metrics` imports this module inside its own
    helper, so a top-level import here is a cycle.
    """
    sys.path.insert(0, os.path.join(ROOT, "tools", "ci"))
    import period_metrics
    return period_metrics.body_digest(raw, relocs)


def _current_body_digest(object_for_symbol, symbol):
    """Hash the body the census scored for `symbol`: the HEAD's own body.

    The worst copy is the one the metric degraded from, so it -- not a lucky
    COMDAT twin -- is the body a displacement entry must pin.
    """
    path = object_for_symbol.get(symbol)
    if path is None:
        raise ValueError("%s has no measured head object" % symbol)
    raw, relocs = body(path, symbol)
    if raw is None or relocs is None:
        raise ValueError("%s has no measurable head body" % symbol)
    return body_digest(raw, relocs)


def _selected_body_digest(report, directory):
    """Hash the body the recovered-order link SELECTS, not the worst twin.

    `linkedcopies` records, per duplicate name, the input object copies whose
    bodies are byte-identical to the linked body
    (`linked_body_matching_inputs`).  Hashing one of those input copies pins
    the selected identity without the linked ELF's layout: an unrelated
    function changing size moves the linked body's address, not the input
    object's bytes.  The selected body is refused when it matches no input
    copy, or when the matching copies do not agree on one identity -- falling
    back to the worst per-TU body would pin the wrong body and re-open the
    hole this function exists to close.
    """
    rows = {row.get("symbol"): row for row in report.get("duplicates", [])
            if isinstance(row, dict)}
    def digest(symbol):
        row = rows.get(symbol)
        if row is None:
            raise ValueError(
                "%s is not a multiply-defined name in the link-selected audit"
                % symbol)
        matches = row.get("linked_body_matching_inputs") or []
        if not matches:
            raise ValueError(
                "the recovered-order link selects no input copy for %s"
                % symbol)
        hashes = set()
        for name in matches:
            path = os.path.join(directory, name)
            raw, relocs = body(path, symbol)
            if raw is None or relocs is None:
                raise ValueError(
                    "%s has no measurable selected input body" % symbol)
            hashes.add(body_digest(raw, relocs))
        if len(hashes) != 1:
            raise ValueError(
                "%s's selected body matches %d input copies with different "
                "identities" % (symbol, len(hashes)))
        return hashes.pop()
    return digest


# The recovered-order partial link used to resolve an UNDEFINED private-frame
# callee. Explicit --linked/--link-manifest paths also apply without the
# diagnostic --link-selected report; otherwise use the `make partial-link`
# artifact beside the census object tree. A body defined in
# the supplied ELF is never looked up here.
LINK_RESOLUTION = None


def _link_resolution_paths():
    if LINK_RESOLUTION is not None:
        return LINK_RESOLUTION
    manifest, linked = _link_selected_paths(None, None)
    return linked, manifest


def _default_blob():
    d = subprocess.run(["git", "rev-parse", "--git-common-dir"],
                       capture_output=True, text=True).stdout.strip()
    if d:
        return os.path.join(os.path.dirname(os.path.abspath(d)),
                            "ref", "slmodemd", "dsplibs.o")
    return os.path.join("ref", "slmodemd", "dsplibs.o")


BLOB = os.environ.get("BLOB") or _default_blob()
OURS = os.environ.get("TC_OUT", "build/tc_out")

INSN = re.compile(r"^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)")
RELOC = re.compile(r"^\s*([0-9a-f]+):\s+(R_386_\w+)\s+(\S+)")


def sizes(path):
    """Symbol -> size for `path`.

    Batched: see `_nm_sizes`, which serves every path asked for in ONE `nm`
    spawn.  A `--why` lookup used to spawn `nm` once per object in TC_OUT
    (300 spawns, 13 s); it now spawns once.  Output is unchanged -- the same
    `nm --size-sort -S` text, the same filter, the same fallback.
    """
    return _nm_sizes([path])[path]


@functools.lru_cache(maxsize=None)
def section_symbols(path):
    """Section names and all symbol starts, retaining ambiguity, per object.

    Read SECTION records as well as ordinary symbols: equal numeric values in
    different sections do not identify the same address.  Count records, not
    just distinct names, so duplicate local names cannot create a false match.
    """
    out = subprocess.run(["readelf", "--syms", "--wide", path],
                         capture_output=True, text=True, check=True).stdout
    sections, starts, objects = {}, {}, {}
    for line in out.splitlines():
        fields = line.split()
        if len(fields) != 8 or not fields[0].endswith(":"):
            continue
        _, value, size, kind, _, _, index, name = fields
        if not index.isdigit():
            continue
        if kind == "SECTION":
            sections.setdefault(name, []).append(index)
        elif kind in ("OBJECT", "FUNC", "NOTYPE"):
            starts.setdefault((index, int(value, 16)), []).append(name)
            if kind == "OBJECT" and int(size, 0):
                objects.setdefault(index, []).append(
                    (int(value, 16), int(size, 0), name))
    return sections, starts, mergeable_entries(path), objects


def mergeable_entries(path):
    """ELF SHF_MERGE entries: (entry size, is string, bytes), by section."""
    out = subprocess.run(["readelf", "--section-headers", "--wide", path],
                         capture_output=True, text=True, check=True).stdout
    entries = {}
    with open(path, "rb") as obj:
        for line in out.splitlines():
            match = re.match(r"\s*\[\s*(\d+)\]\s+(.*)", line)
            if not match:
                continue
            fields = match.group(2).split()
            if len(fields) < 10:
                continue
            _, kind, _, offset, size, entsize, flags = fields[:7]
            if kind != "PROGBITS" or "M" not in flags:
                continue
            entry_size, is_string = int(entsize, 16), "S" in flags
            if not entry_size or (is_string and entry_size != 1):
                continue
            obj.seek(int(offset, 16))
            data = obj.read(int(size, 16))
            if len(data) != int(size, 16):
                raise ValueError("truncated ELF merge section in " + path)
            entries[match.group(1)] = (entry_size, is_string, data)
    return entries


def relocation_target(kind, target, field, symbols):
    """Canonical R_386_32 target from unique symbols or ELF merge entries.

    ELF/i386 REL stores its addend in the four relocated bytes, not in the
    relocation record.  Object interiors require a unique nonzero-sized OBJECT
    interval; nearest symbols, overlapping objects and aliases do not resolve.
    Unresolved section offsets and named-symbol addends remain in tagged,
    hashable tuples, so neither byte masking nor synthetic-looking symbol
    names can erase a distinction.  PC-relative addends are retained but
    section-relative PC32 destinations are not resolved yet.
    """
    sections, starts, entries, objects = symbols
    tag = "section" if target in sections else "symbol"
    if kind not in ("R_386_32", "R_386_PC32"):
        return (tag, target, 0)
    if len(field) != 4:
        raise ValueError(kind + " relocation needs four addend bytes")
    addend = int.from_bytes(field, "little")
    indices = sections.get(target, [])
    if kind == "R_386_32" and len(indices) == 1:
        names = starts.get((indices[0], addend), [])
        containing = [(start, size, name)
                      for start, size, name in objects.get(indices[0], [])
                      if start <= addend < start + size]
        if len(names) == 1 and (not containing or
                               len(containing) == 1 and
                               containing[0][0] == addend and
                               containing[0][2] == names[0]):
            return ("symbol", names[0], 0)
        if not names and len(containing) == 1:
            start, _, name = containing[0]
            if starts.get((indices[0], start)) == [name]:
                return ("symbol", name, addend - start)
        # Linkers may merge identical strings and suffixes at different
        # offsets.  SHF_MERGE also licenses fixed-size entries, compared in
        # full together with the offset inside the entry.  Ordinary rodata
        # never takes this path, nor do ambiguous symbol starts/intervals.
        if not names and not containing and indices[0] in entries:
            entry_size, is_string, data = entries[indices[0]]
            if is_string:
                end = data.find(b"\0", addend)
                if end >= 0:
                    return ("merge-string", data[addend:end + 1])
            elif entry_size and addend < len(data):
                start = addend - addend % entry_size
                end = start + entry_size
                if end <= len(data):
                    return ("merge-entry", entry_size, data[start:end], addend - start)
    return (tag, target, addend)


def render_relocation(target):
    """Text for grade-1 operands/diagnostics; grade 0 compares the tuples.

    Encode byte payloads as hex so a string containing register-like text
    cannot participate in register renaming.  Tuple tags keep the rendering
    distinct from real symbol names even when they resemble synthetic names.
    """
    return repr(tuple(item.hex() if isinstance(item, bytes) else item
                      for item in target)).replace("%", r"\x25")


# Grade 1 reuses the canonical grade-0 body for every non-exact candidate.
@functools.lru_cache(maxsize=None)
def function_owners(path):
    """Read sized function ownership independently of objdump's name lookup.

    Exact-extent aliases are normal C++ ABI entries. Other overlapping FUNC
    intervals cannot supply a unique body. Cache per object, not per function.
    """
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    with open(path, 'rb') as stream:
        elf = ELFFile(stream)
        tab = elf.get_section_by_name('.symtab')
        if tab is None:
            return {}, {}, {}
        functions, sections, relocations = {}, {}, {}
        for symbol in tab.iter_symbols():
            if symbol['st_info']['type'] != 'STT_FUNC' or not isinstance(symbol['st_shndx'], int):
                continue
            row = (symbol['st_shndx'], symbol['st_value'], symbol['st_size'])
            functions.setdefault(symbol.name, []).append(row)
        for index, section in enumerate(elf.iter_sections()):
            if section['sh_flags'] & 4:
                sections[index] = (section.name, section['sh_addr'], section.data())
            if isinstance(section, RelocationSection):
                relocations.setdefault(section['sh_info'], []).extend(
                    (rel['r_offset'], rel['r_info_type']) for rel in section.iter_relocations())
        return functions, sections, relocations


def owned_function(path, sym):
    """(section, address, raw bytes, relocation offsets), or unsupported.

    A symbol-name disassembly can silently begin at another function when
    symbols overlap. Validate ownership and the complete ELF byte span first;
    body() then checks that the disassembler actually returned that span.
    """
    functions, sections, relocations = function_owners(path)
    matches = functions.get(sym, [])
    if len(matches) != 1:
        return None
    index, start, size = matches[0]
    if size <= 0 or index not in sections:
        return None
    name, address, data = sections[index]
    if sum(section[0] == name for section in sections.values()) != 1:
        return None
    offset = start - address
    if offset < 0 or offset + size > len(data):
        return None
    for rows in functions.values():
        for other_index, other_start, other_size in rows:
            if other_index != index or (other_start, other_size) == (start, size):
                continue
            if start < other_start < start + size or (
                    other_size and other_start < start + size and start < other_start + other_size):
                return None
    fields = relocations.get(index, [])
    if any(kind not in (1, 2) or off < start < off + 4 or off < start + size < off + 4
           for off,kind in fields):
        return None
    inside = [off - start for off,_ in fields if start <= off < start + size]
    if len(inside) != len(set(inside)):
        return None
    return name, start, data[offset:offset + size], frozenset(inside)


@functools.lru_cache(maxsize=None)
def body(path, sym):
    """(bytes, {offset: (type, canonical target)}), offsets relative."""
    owner = owned_function(path, sym)
    if owner is None:
        return None, None
    section, base, expected, expected_relocations = owner
    out = subprocess.run(
        ["objdump", "-dr", "--section=" + section,
         "--start-address=" + str(base), "--stop-address=" + str(base + len(expected)), path],
        capture_output=True, text=True)
    if out.returncode:
        return None, None
    data, relocs = {}, {}
    for line in out.stdout.splitlines():
        m = INSN.match(line)
        if m:
            at = int(m.group(1), 16)
            for i, byte in enumerate(m.group(2).split()):
                if not base <= at + i < base + len(expected) or at - base + i in data:
                    return None, None
                data[at - base + i] = int(byte, 16)
            continue
        m = RELOC.match(line)
        if m:
            offset = int(m.group(1), 16) - base
            if offset in relocs or offset not in expected_relocations:
                return None, None
            relocs[offset] = (m.group(2), m.group(3))
    if len(data) != len(expected) or set(relocs) != expected_relocations:
        return None, None
    raw = bytes(data[i] for i in range(len(expected)))
    if raw != expected:
        return None, None
    symbols = section_symbols(path) if relocs else ({}, {}, {}, {})
    relocs = {off: (kind, relocation_target(kind, target, raw[off:off + 4],
                                           symbols))
              for off, (kind, target) in relocs.items()}
    # An anonymous table becomes a destination only after the shared bounded
    # ELF proof establishes guard extent and every ordered instruction target.
    # The opcode prefilter saves work; it never supplies proof or a grade.
    if b"\xff\x24" in raw and any(kind == "R_386_32" and target[0] == "section"
                                  for kind, target in relocs.values()):
        import jumptable
        linked, manifest = _link_resolution_paths()
        if os.path.realpath(str(path)) == os.path.realpath(str(linked)):
            # A body in the link itself has already been resolved by the link.
            linked = manifest = None
        try:
            proof = jumptable.prove(path, sym, link=linked, manifest=manifest)
        except jumptable.Refused:
            import induction_jumptable
            try:
                proof = induction_jumptable.prove(path, sym)
            except jumptable.Refused:
                proof = None
        if proof is not None:
            off = proof['relocation_offset']
            expected = ("R_386_32", ("section", proof['table_section'],
                                      proof['table_offset']))
            if relocs.get(off) == expected:
                relocs[off] = ("R_386_32", proof['identity'])
    if b"\xf3\xa5" in raw and any(kind == "R_386_32" and target[0] == "section"
                                    for kind, target in relocs.values()):
        import readonly_copy
        try:
            proof = readonly_copy.prove(path, sym)
        except readonly_copy.Refused:
            proof = None
        if proof is not None:
            off = proof['relocation_offset']
            expected = ("R_386_32", ("section", proof['table_section'], proof['table_offset']))
            if relocs.get(off) == expected:
                relocs[off] = ("R_386_32", proof['identity'])
    # Exact-only destination identity. Unlike the ABI-aware proofs above,
    # this does not establish a register-renaming domain. Keep its descriptor
    # visible to every body consumer, but explicitly prohibit grade 1 below.
    unresolved = [(off, kind, target) for off, (kind, target) in relocs.items()
                  if target[0] == 'section']
    if len(unresolved) == 1 and b'\xff\x24\x85' in raw:
        import guarded_switch
        try:
            proof = guarded_switch.prove(path, sym)
        except guarded_switch.Refused:
            proof = None
        if proof is not None:
            off = proof['relocation_offset']
            expected = ('R_386_32', ('section', proof['table_section'], proof['table_offset']))
            if relocs.get(off) == expected:
                relocs[off] = ('R_386_32', proof['identity'])
    return raw, relocs


REG32 = {"al": "eax", "ah": "eax", "ax": "eax", "eax": "eax",
         "bl": "ebx", "bh": "ebx", "bx": "ebx", "ebx": "ebx",
         "cl": "ecx", "ch": "ecx", "cx": "ecx", "ecx": "ecx",
         "dl": "edx", "dh": "edx", "dx": "edx", "edx": "edx",
         "si": "esi", "esi": "esi", "di": "edi", "edi": "edi",
         "bp": "ebp", "ebp": "ebp", "sp": "esp", "esp": "esp"}
REGTOK = re.compile(r"%(\w+)")
BARE_REG = re.compile(r"%\w+")
#
# A DEFINITION ENDS A LIVE RANGE ONLY IF IT WRITES THE WHOLE REGISTER.
# `REG32` above folds `%al` and `%ax` onto `eax` so the two sides can be
# compared at all, and that folding is what makes this necessary: without it
# `sete %al`, `movb $0,%al` and `xor %ax,%ax` all read as redefinitions of the
# full `%eax`, and the 16 or 24 bits they leave untouched -- still carrying the
# old value, still live -- would be free to rebind.  That is a FALSE ACCEPT,
# the direction a loosening tool must never fail in.
#
WIDE_REG = frozenset(("eax", "ebx", "ecx", "edx", "esi", "edi", "ebp", "esp"))
# A token's family does not specify the accessed bits. In particular AL, AH
# and AX all have two-character names but read different parts of EAX. Keep
# the shape used by both use and definition checks in one explicit table.
GP_REGISTER_SHAPE = {name: (32, 0) for name in WIDE_REG}
GP_REGISTER_SHAPE.update({name: (16, 0) for name in
                          ("ax", "bx", "cx", "dx", "si", "di", "bp", "sp")})
GP_REGISTER_SHAPE.update({name: (8, 0) for name in ("al", "bl", "cl", "dl")})
GP_REGISTER_SHAPE.update({name: (8, 8) for name in ("ah", "bh", "ch", "dh")})


def gp_register_shape(name):
    """Return (access width, family bit offset), or None for non-GP tokens."""
    return GP_REGISTER_SHAPE.get(name)


def _full_write(tok):
    """Is `%tok` a write of an entire 32-bit register?"""
    m = REGTOK.fullmatch(tok.strip())
    return bool(m) and m.group(1) in WIDE_REG
DEFS = {"mov", "movl", "movw", "movb", "movzbl", "movzwl", "movsbl",
        "movswl", "movzbw", "movsbw", "lea", "pop", "movd", "movq"}


PAD_LEA = re.compile(r"0x0\((%\w+)(?:,%eiz,1)?\),(%\w+)")


def _padding(mn, ops):
    """Is this row alignment padding rather than code?

    THE SELF-MOVE WAS MISSING AND IT MADE `--why` LIE.  GCC 3.4.2 fills two
    bytes at a loop head with `mov %esi,%esi`, which this did not recognise, so
    the padding-stripped counts it printed were the RAW counts plus a constant
    that differed between the two sides.  On `unitePhasesInfoOfUref` it printed
    "204 against 204" -- equal, therefore not lever 2 -- where the blob carries
    two self-moves and ours one and the true code counts are 202 against 203, a
    real extra instruction in ours.  Of the BYTES symbols then remaining, 13
    carried a self-move and 7 disagreed across the two sides, so the triage was
    unsafe for 7 of 67 and silently so.  `instrcount.py` already knew.
    """
    if mn.startswith("nop"):
        return True
    if mn == "mov":
        f = ops.split(",")
        if len(f) == 2 and f[0].strip() == f[1].strip() and BARE_REG.fullmatch(f[0].strip()):
            return True
    if mn != "lea":
        return False
    m = PAD_LEA.fullmatch(ops.strip())
    return bool(m) and m.group(1) == m.group(2)


def _fields(ops):
    """Top-level comma-separated operands.

    AT&T memory operands contain commas -- `0x56(%ebp,%ebx,2)` is ONE operand
    with two of them -- so a naive split puts the destination in the wrong
    place and every indexed instruction reads as a definition of `2`.
    """
    out, depth, cur = [], 0, ""
    for ch in ops:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


class InstructionSequence(list):
    """Decoded rows with function-relative instruction boundary metadata."""

    def __init__(self, rows, offsets):
        super().__init__(rows)
        self.offsets = tuple(offsets)


def insns(path, sym):
    """[(mnemonic, operand text)] with addresses and symbol comments dropped."""
    _, relocs = body(path, sym)
    out = subprocess.run(
        ["objdump", "-dr", "--disassemble=" + sym, "--no-show-raw-insn", path],
        capture_output=True, text=True).stdout
    rows, offsets, base = [], [], None
    for line in out.splitlines():
        m = re.match(r"^\s*([0-9a-f]+):\t", line)
        if not m:
            #
            # A RELOCATION LINE BELONGS TO THE INSTRUCTION ABOVE IT, and it
            # must be applied THERE.  The first version of this did it in a
            # second loop over the whole output, so `rows[-1]` was the
            # function's LAST instruction every time -- usually a `ret` with
            # no operands -- and the normaliser silently did nothing at all
            # for 210 relocated instructions across the tree while reporting
            # a clean run.  Findings F134 and F2401: a detector that cannot be
            # seen to fire has not been shown to work.
            #
            r = RELOC.match(line)
            if r and rows:
                off = int(r.group(1), 16) - base
                tag = "@%s:%s" % (relocs[off][0], render_relocation(relocs[off][1]))
                literal = r"\$?0x[0-9a-f]+"
                candidates = list(re.finditer(literal, rows[-1][1]))
                #
                # A CALL HAS NO NUMERIC LITERAL LEFT TO REPLACE -- its operand
                # is a bare address already rewritten to `.+N` above -- so a
                # substitution alone drops the target on the floor, and two
                # calls to DIFFERENT functions compare equal.  That is not
                # hypothetical: `V90PreFilter`'s destructors call
                # `FloatFIR::~FloatFIR` D2 in the blob and D1 in ours, and
                # both were being certified as "same instructions and
                # operands".  Append where nothing was replaced.  Multiple
                # hex literals can include unrelated immediates (cmpl $1,
                # address); preserve all operands and append in that case.
                # A conservative false rejection is safer than erasing $1.
                #
                if len(candidates) == 1:
                    rows[-1][1] = re.sub(literal, lambda _: tag, rows[-1][1])
                else:
                    rows[-1][1] = (rows[-1][1] + " " + tag).strip()
            continue
        at = int(m.group(1), 16)
        if base is None:
            base = at
        instruction = line.split("\t", 1)[1].strip()
        instruction = instruction.split("#", 1)[0].strip()
        instruction = re.sub(r"<[^>]*>", "", instruction).strip()
        parts = instruction.split(None, 1)
        ops = parts[1].strip() if len(parts) > 1 else ""
        #
        # A BRANCH TARGET IS AN ABSOLUTE ADDRESS AND THE TWO OBJECTS PUT THE
        # FUNCTION AT DIFFERENT OFFSETS, so `jmp 7e321` and `jmp f1` are the
        # same jump printed twice.  Comparing them literally scored 310
        # functions as different that differ in nothing at all.  Rewrite a
        # bare hex operand as an offset from the function's own first
        # instruction, which is the same number on both sides.
        #
        if re.fullmatch(r"[0-9a-f]+", ops):
            ops = ".%+d" % (int(ops, 16) - base)
        rows.append([parts[0], ops])
        offsets.append(at - base)
        continue
    #
    # A RELOCATED OPERAND'S PRINTED NUMBER IS A PLACEHOLDER, and the two
    # objects do not use the same one: the blob prints
    # `movswl 0x5740(%eax,%eax,1)` where ours prints `0x0(...)`, because the
    # blob's addend rides inline against a SECTION symbol and ours is a named
    # symbol with a zero addend (finding F604).  Comparing the printed
    # displacement scores that as a difference in code where there is none.
    # Replace a sole hex literal with the relocation's canonical TARGET.
    # Where the operands contain several literals, keep them all and append
    # the target: choosing one without decoding its byte field could erase a
    # different immediate.  Zero literals also requires appending the target.
    #
    return InstructionSequence([tuple(r) for r in rows], offsets)


# ---------------------------------------------------------------------------
# Commuted compare-branch certificates (the FindCorrelation residue).
#
# `cmp SRC,DST` computes DST-SRC; writing the operands in the opposite order
# computes the NEGATION, which sets different condition flags.  The flag a
# conditional branch tests is nevertheless preserved when the operands are
# commuted AND the branch condition is MIRRORED (`jbe`<->`jae`, `jl`<->`jg`,
# `jb`<->`ja`, ...).  GCC 3.4.2 emits the same comparison both ways depending
# on which value its allocator placed in which register, so a PURE RENAMING can
# carry this one local reordering; `test` is commutative outright and needs no
# condition change.  This is a loosening, so it is bounded to exactly that
# shape: the comparison must be written in the opposite order, the immediately
# following conditional branch must be the mirror, and the comparison's flags
# must be dead past that branch (`_commute_flags_dead`) because swapping the
# operands changes CF/SF/OF and a later reader would observe the difference.
#
# Only mnemonics objdump actually emits are listed; everything else, including
# `jo`/`jno`/`js`/`jns`/`jp`/`jnp`, falls through to the existing rejection.
# ---------------------------------------------------------------------------
_COMMUTABLE_COMPARE = frozenset((
    "cmp", "cmpl", "cmpw", "cmpb", "test", "testl", "testw", "testb"))
_TEST_FAMILY = frozenset(("test", "testl", "testw", "testb"))
_SYNONYM_JCC = {"jz": "je", "jnz": "jne", "jc": "jb", "jnc": "jae",
                "jna": "jbe", "jnae": "jb", "jnb": "jae", "jnbe": "ja",
                "jng": "jle", "jnge": "jl", "jnl": "jge", "jnle": "jg"}
_CANON_JCC = frozenset(("ja", "jae", "jb", "jbe", "je", "jne", "jg", "jge",
                        "jl", "jle", "jo", "jno", "jp", "jnp", "js", "jns"))
# Swapping `cmp`'s operands mirrors these conditions; `je`/`jne` are their own
# mirror.  OF, SF and PF are antisymmetric under negation, so their branches are
# deliberately absent: a commutation cannot certify them.
_MIRROR_CMP = {"ja": "jb", "jb": "ja", "jae": "jbe", "jbe": "jae",
               "jg": "jl", "jl": "jg", "jge": "jle", "jle": "jge",
               "je": "je", "jne": "jne"}
# Instructions that READ the condition flags.  Over-inclusion only makes the
# liveness refusal fire more often, never less; `set*`/`cmov*` cover the whole
# condition-coded families.
_FLAG_READERS = frozenset((
    "adc", "sbb", "rcl", "rcr", "pushf", "pushfd", "lahf", "cmc",
    "daa", "das", "aaa", "aas", "aam", "aad", "into", "int", "int3",
    "fcomi", "fcomip", "fucomi", "fucomip", "comiss", "comisd",
    "ucomiss", "ucomisd"))
# Instructions that overwrite EVERY condition flag, so an older comparison's
# flags are dead after them.  inc/dec, the shifts, mul/div and bt write only
# SOME flags and are deliberately absent: they must not appear to kill a flag
# the branch might still depend on.  A `call` clobbers caller flags by the ABI.
_FLAG_KILLERS = frozenset((
    "add", "sub", "and", "or", "xor", "cmp", "cmpl", "cmpw", "cmpb",
    "test", "testl", "testw", "testb", "neg", "sahf", "popf", "popfd",
    "xadd", "cmpxchg", "call", "iret", "iretd"))
_BRANCH_OFFSET = re.compile(r"\.([+-]?\d+)\Z")


def _canon_jcc(mn):
    """Conditional-jump mnemonic normalised, or None if `mn` is not a jcc."""
    if mn in _CANON_JCC:
        return mn
    return _SYNONYM_JCC.get(mn)


def _mirror_branch(mn, cond):
    """Condition the branch tests once the comparison's operands are swapped."""
    if mn in _TEST_FAMILY:
        return cond
    return _MIRROR_CMP.get(cond)


def _is_flag_reader(mn):
    return (mn in _CANON_JCC or mn in _SYNONYM_JCC or mn in _FLAG_READERS
            or mn.startswith("set") or mn.startswith("cmov"))


def _branch_offset(ops):
    """The function-relative target a branch operand encodes, or None."""
    m = _BRANCH_OFFSET.fullmatch(ops.strip())
    return int(m.group(1)) if m else None


def _normalise_targets(rows, idx_map, offsets):
    """Rewrite branch displacements as the LOGICAL ROW they target.

    A register permutation is not layout free: x86 encodes the accumulator
    forms more tightly (`or $0xc00,%ax` is 4 bytes, `or $0xc00,%dx` 5), so
    choosing a different register changes the length of an instruction and
    shifts every byte address after it.  The same branch then encodes a
    different displacement while still targeting the same statement.  Compare
    the target ROW, not the byte offset, so a renaming that alters encodings is
    still recognised.  A displacement that names no row boundary (an interior
    or out-of-function target) is left literal and still mismatches.
    """
    if offsets is None:
        return rows
    position = {offsets[j]: k for k, j in enumerate(idx_map)}
    out = []
    for mn, ops in rows:
        if mn == "jmp" or _canon_jcc(mn) is not None:
            target = _branch_offset(ops)
            if target is not None and target in position:
                ops = ".row%d" % position[target]
        out.append((mn, ops))
    return out


def _commute_flags_dead(rows, offsets, idx_map, pos):
    """True iff the compare at stripped row `pos` has no live flags past its
    branch (stripped row `pos + 1`).

    Conservative by construction: an indirect or unresolvable transfer, a
    missing offset, or a flag reader before any full overwrite all return
    False, so the commutation is refused rather than assumed safe.  `rows`
    and `offsets` are the UNSTRIPPED disassembly and its byte offsets;
    `idx_map[pos]` is the raw index of the compare.
    """
    if offsets is None or pos + 1 >= len(idx_map):
        return False
    by_offset = {}
    for j, off in enumerate(offsets):
        by_offset.setdefault(off, j)

    def successors(j):
        mn, ops = rows[j]
        if mn in ("ret", "retn", "retf", "iret", "iretd"):
            return []
        if mn == "call":
            return []                 # caller's flags are clobbered by the ABI
        if mn == "jmp":
            target = _branch_offset(ops)
            if target is None:
                return None           # indirect jump: cannot follow
            return [by_offset[target]] if target in by_offset else []
        if _canon_jcc(mn) is not None:
            target = _branch_offset(ops)
            if target is None:
                return None           # indirect conditional jump: cannot follow
            out = []
            if target in by_offset:
                out.append(by_offset[target])
            if j + 1 < len(rows):
                out.append(j + 1)
            return out
        return [j + 1] if j + 1 < len(rows) else []

    start = successors(idx_map[pos + 1])
    if start is None:
        return False
    seen, stack = set(), list(start)
    while stack:
        j = stack.pop()
        if j in seen:
            continue
        seen.add(j)
        mn, _ = rows[j]
        if _is_flag_reader(mn):
            return False
        if mn in _FLAG_KILLERS:
            continue
        nxt = successors(j)
        if nxt is None:
            return False
        stack.extend(nxt)
    return True


def _alpha_live_once(x, y, include_self=False):
    """One pass: same instructions and operands up to a renaming, PER LIVE RANGE.

    `_alpha_live_why` drives this twice (see there).  `include_self` widens the
    commuted-compare rewrite to the self-mirror conditions (`je`/`jne`), whose
    operand swap is only needed when the in-order reading conflicts.


    This is grade 1 and it is STRICTER than `compare.py`, which drops operands
    altogether -- there, `mov $1,%eax` and `mov $2,%ebx` both read as `mov`.
    Here every immediate and displacement must match exactly and only the
    register NAMES may differ (%eax<->%edx implies %al<->%dl, so tokens are
    folded to their 32-bit family; access width AND byte lane must agree). `%esp` and
    `%ebp` are pinned to themselves: the frame is not a free choice.

    THE RENAMING IS PER LIVE RANGE, NOT PER FUNCTION, because that is what a
    register allocator actually chooses.  One bijection held for the whole
    function rejected 20 pairs that differ in nothing but allocation: the blob
    puts two successive values in %eax while ours puts the second in %edx, and
    a function-wide map cannot express that.  A DESTINATION WRITTEN WITHOUT
    BEING READ ends the range that was in it and the pairing lapses there --
    `mov`, `lea`, `pop`, the `movzx`/`movsx` family, `set*` and the
    `xor r,r` idiom.  `add %eax,%ebx` reads and writes %ebx and is NOT a
    definition; a memory destination is a store, not a definition.

    THIS IS A LOOSENING, so it is the direction that risks calling different
    code equivalent, and `--self-test` exercises both accepted renamings and
    cases this must still REJECT.
    """
    #
    # A LENGTH DIFFERENCE IS A DIAGNOSIS, NOT A TOOL ARTEFACT.  This returned a
    # bare `False`, which `--why` printed verbatim and which reads exactly like
    # something the tool failed to do -- and it has already misled a reader into
    # quoting it as evidence of an absence.  Two independent passes asked for
    # this line.
    #
    # THE COUNTS ARE REPORTED BOTH WAYS ON PURPOSE.  The raw pair is ambiguous
    # between alignment padding and real code, which is the whole of finding
    # 7793: counting padding as code inverted the triage of five functions.
    # `instrcount.py` is the tool that strips, and the stripped pair is the one
    # to quote.
    #
    #
    # STRIP PADDING BEFORE THE LENGTH CHECK, NOT INSIDE THE LOOP.  The per-row
    # skip below can never run when the two sequences differ in length, because
    # this check returns first -- so two functions whose CODE matches and whose
    # alignment filler does not were rejected on length, which is a difference
    # in nothing.
    #
    if any("@R_386_32:('exact-switch-v1'," in operands for _, operands in x + y):
        return 'anonymous switch destination proved for exact bytes only'
    #
    # Keep the UNSTRIPPED rows and their byte offsets: a commuted compare's
    # flag liveness has to be followed through the real control flow, and the
    # branch targets are byte offsets into that list.
    #
    raw_x, raw_y = x, y
    xoff = getattr(raw_x, "offsets", None)
    yoff = getattr(raw_y, "offsets", None)
    x = [r for r in x if not _padding(*r)]
    y = [r for r in y if not _padding(*r)]
    xidx = [j for j, r in enumerate(raw_x) if not _padding(*r)]
    yidx = [j for j, r in enumerate(raw_y) if not _padding(*r)]
    #
    # A branch displacement is a layout artefact; compare the logical target.
    # See _normalise_targets for why a register permutation can move it.
    #
    x = _normalise_targets(x, xidx, xoff)
    y = _normalise_targets(y, yidx, yoff)

    if len(x) != len(y):
        sx = len(x)
        sy = len(y)
        return ("INSTRUCTION COUNT differs: blob %d, ours %d  (padding "
                "already stripped: %d against %d)\n"
                "        an absence or an extra, so this is lever 2 -- a "
                "missing or added statement -- and not a renaming"
                % (len(x), len(y), sx, sy))
    fwd, rev = {"esp": "esp", "ebp": "ebp"}, {"esp": "esp", "ebp": "ebp"}

    def bind(fu, fv):
        return fwd.setdefault(fu, fv) == fv and rev.setdefault(fv, fu) == fu

    def rebind(fu, fv):
        if fu in ("esp", "ebp") or fv in ("esp", "ebp"):
            return fu == fv
        # The opposite-side value survives when its mapped partner is
        # overwritten. Remember that its correspondence was destroyed;
        # a later read must not invent a fresh partner for that old value.
        old = fwd.get(fu)
        if old is not None and old != fv:
            rev[old] = None
        old = rev.get(fv)
        if old is not None and old != fu:
            fwd[old] = None
        fwd[fu], rev[fv] = fv, fu
        return True

    #
    # COMMUTED COMPARE-BRANCHES.  `cmp` is antisymmetric: writing its operands
    # in the opposite order computes the negation, which sets different flags.
    # When the candidate's following branch tests the MIRROR condition
    # (`jbe`<->`jae`, `jl`<->`jg`, `jb`<->`ja`, ...) the branch decision is
    # nevertheless the same, so `cmp A,B; jcc_mirror` and `cmp B,A; jcc` are
    # the same test.  Rewrite the candidate into the reference's operand order
    # and condition and let the ordinary renaming proof below compare them.
    #
    # This is only a RENAMING when the comparison's flags die at that branch:
    # the operand swap changes CF/SF/OF (and PF/AF), so a later reader would
    # observe a different value.  `_commute_flags_dead` proves they are dead
    # past that branch (and refuses indirect or unresolvable control flow), so
    # a candidate is accepted only when nothing later can see the swap.  The
    # rewrite is semantics-preserving whether or not the operands were already
    # in the reference's order, so it never lets a genuine difference through.
    #
    commuted = []
    for j in range(len(x) - 1):
        if x[j][0] not in _COMMUTABLE_COMPARE or x[j][0] != y[j][0]:
            continue
        cx = _canon_jcc(x[j + 1][0])
        cy = _canon_jcc(y[j + 1][0])
        if cx is None or cy is None:
            continue
        mirror = _mirror_branch(x[j][0], cx)
        if mirror is None:
            continue
        # `cy != cx` is a REQUIRED commutation: the branch mnemonics already
        # differ, so the in-order reading cannot be right.  `cy == cx ==
        # mirror` is the ambiguous self-mirror case (`je`/`jne`), where either
        # reading can be the consistent one; only the second pass rewrites it.
        if cy != cx:
            if cy == mirror:
                commuted.append(j)
        elif include_self and mirror == cx:
            commuted.append(j)
    if commuted:
        y = list(y)
        for j in commuted:
            y[j] = (y[j][0], ",".join(reversed(_fields(y[j][1]))))
            y[j + 1] = (x[j + 1][0], y[j + 1][1])
        for j in commuted:
            # `test` commutes with IDENTICAL flags; only `cmp`'s negation makes
            # flag liveness matter to the rewrite.
            if x[j][0] in _TEST_FAMILY:
                continue
            if not (_commute_flags_dead(raw_x, xoff, xidx, j) and
                    _commute_flags_dead(raw_y, yoff, yidx, j)):
                return ("row %d COMMUTED COMPARE: the comparison's flags are "
                        "still live after its branch" % j)

    for i, ((mx, ox), (my, oy)) in enumerate(zip(x, y)):
        if mx != my:
            return "row %d MNEMONIC  %s vs %s" % (i, mx, my)
        #
        # ALIGNMENT PADDING IS NOT A READ, AND IT IS NOT SPELT `nop`.  The
        # first version of this guard tested `mx.startswith("nop")` and never
        # fired once, because the form that actually appears is
        # `lea 0x0(%esi,%eiz,1),%esi` -- mnemonic `lea`.  Measured over the
        # blob the family is exactly four spellings and no others --
        # `lea 0x0(%esi,%eiz,1),%esi` 925, `lea 0x0(%esi),%esi` 827, and the
        # two `%edi` twins 538 and 82 -- plus the bare `nop`.  All four are
        # ZERO displacement, base equal to destination, and either no index or
        # `%eiz`, which is GAS printing an SIB whose index field says "none".
        #
        # THE PATTERN HAS TO BE EXACTLY THAT TIGHT.  A first survey matched any
        # self-based `lea` and swept up `lea (%edx,%edx,2),%edx` -- 63 of them,
        # real code computing `edx * 3`.  Skipping those would have discarded
        # an arithmetic operand as though it were whitespace.
        #
        # Binding those register fields rejected `_iir_filter_create`, whose
        # 58 rows are otherwise a clean `%ebx`/`%esi` swap (finding F7768).
        # BOTH sides must look like padding before the row is skipped -- a
        # real `lea` opposite a padding `lea` is a genuine difference.
        #
        if _padding(mx, ox) and _padding(my, oy):
            continue
        fx, fy = _fields(ox), _fields(oy)
        if len(fx) != len(fy):
            return ("row %d OPERAND COUNT  %s | %s" % (i, ox, oy))
        dx = fx[-1].strip() if fx else ""
        dy = fy[-1].strip() if fy else ""
        #
        # A ZEROING IDIOM READS NOTHING, and treating its source as a use was
        # a real defect (finding F7762).  `xor %eax,%eax` does not depend on
        # %eax; nor does `sub r,r`; nor does `sbb r,r`, which materialises the
        # carry as 0 or -1 and was missing from the set entirely.  Stripping
        # only the DESTINATION left the identical source operand to be bound
        # against the stale map -- so the idiom failed precisely when a
        # register had been renamed, which is the only case it exists for.
        #
        idiom = (mx in ("xor", "sub", "sbb") and len(fx) == 2
                 and fx[0].strip() == dx and fy[0].strip() == dy
                 and _full_write(dx) and _full_write(dy))
        isdef = bool(fx) and _full_write(dx) and _full_write(dy) and (
            mx in DEFS or mx.startswith("set") or idiom)
        # CMOV preserves its old destination when the condition is false.
        ux = ([] if idiom else fx[:-1]) if isdef else fx
        uy = ([] if idiom else fy[:-1]) if isdef else fy
        rx = REGTOK.findall(" ".join(ux))
        ry = REGTOK.findall(" ".join(uy))
        if len(rx) != len(ry):
            return ("row %d REGISTER COUNT  %s | %s" % (i, ox, oy))
        for u, v in zip(rx, ry):
            fu, fv = REG32.get(u), REG32.get(v)
            if fu is None or fv is None:
                if u != v:
                    return ("row %d NON-REGISTER  %s vs %s  | %s | %s"
                            % (i, u, v, ox, oy))
                continue
            if gp_register_shape(u) is None or gp_register_shape(u) != gp_register_shape(v):
                return ("row %d REGISTER SHAPE (width, bit offset)  %s=%s vs %s=%s  | %s | %s"
                        % (i, u, gp_register_shape(u), v, gp_register_shape(v), ox, oy))
            if not bind(fu, fv):
                return ("row %d USE CONFLICT  %s wants %s, already bound to %s\n"
                        "        blob %s\n        ours %s"
                        % (i, fu, fv, fwd.get(fu, rev.get(fv)), ox, oy))
        if isdef:
            u, v = dx[1:], dy[1:]
            fu, fv = REG32.get(u), REG32.get(v)
            if fu is None or fv is None:
                if u != v:
                    return ("row %d DEST NON-REGISTER  %s vs %s" % (i, u, v))
            elif gp_register_shape(u) is None or gp_register_shape(u) != gp_register_shape(v) or not rebind(fu, fv):
                return ("row %d DEST SHAPE/BINDING  %s=%s vs %s=%s"
                        % (i, u, gp_register_shape(u), v, gp_register_shape(v)))
        if REGTOK.sub("%r", ox) != REGTOK.sub("%r", oy):
            return ("row %d NON-REGISTER OPERAND  %s | %s" % (i, ox, oy))
    return None


def _alpha_live_why(x, y):
    """Grade-1 verdict under the renaming proof, with commuted compares.

    Two bounded passes.  The first rewrites only the comparisons whose branch
    is the REQUIRED mirror (`cy != cx`); the second additionally rewrites the
    ambiguous self-mirror comparisons (`je`/`jne`, `cy == cx`) that the
    in-order reading can conflict with.  The second is tried only when the
    first fails, so a pair the ordinary proof already accepts is judged exactly
    as before, and a pair accepted by either pass is a renaming (the rewrite is
    semantics-preserving, and the flag liveness gate keeps the comparison's
    changed flags unobservable).
    """
    reason = _alpha_live_once(x, y)
    if reason is None:
        return None
    if _alpha_live_once(x, y, include_self=True) is None:
        return None
    return reason


def framefree_certificate(x, y):
    from framefree import certificate
    return certificate(x, y, fields=_fields, regtok=REGTOK, reg32=REG32,
                       padding=_padding)


def alpha_why(x, y):
    reason = _alpha_live_why(x, y)
    if reason is not None and framefree_certificate(x, y) is not None:
        return None
    return reason


def alpha_equal(x, y):
    """Grade 1: same instructions and operands under a register bijection.

    ONE implementation, wrapped.  The rejection-row explainer began life as a
    separate script with its own copy of this loop, and within an hour it had
    gone stale -- it still tested `mx.startswith("nop")` after the padding rule
    moved on, and reported a rejection the real function no longer made.  A
    second copy of a comparison is a second answer to the same question.
    """
    return alpha_why(x, y) is None


def verdict(a, ra, b, rb):
    if a is None or b is None:
        return "NODATA", 0
    if len(a) != len(b):
        return "SIZE", abs(len(a) - len(b))
    masked = set()
    for off in set(ra) | set(rb):
        masked.update(range(off, min(off + 4, len(a))))
    diff = sum(1 for i in range(len(a)) if i not in masked and a[i] != b[i])
    if diff:
        return "BYTES", diff
    # A section tag means destination identity was not proved.  Equal section
    # names and offsets in separate objects do not supply that missing proof,
    # so inspect these even when the relocation dictionaries compare equal.
    hard = soft = 0
    for k in set(ra) | set(rb):
        x, y = ra.get(k), rb.get(k)
        if x is None or y is None or x[0] != y[0]:
            hard += 1
        elif x[1][0] == "section" or y[1][0] == "section":
            soft += 1
        elif x != y:
            hard += 1
    if hard:
        return "RELOC", hard
    if soft:
        return "UNRESOLVED", soft
    return "EXACT", 0


SELF_TESTS = [
    ('positive_cmov_live_destination', True, ['mov $0xb,%eax', 'mov $0x16,%edx', 'cmp $0x0,%edx', 'cmove %edx,%eax', "mov %eax,@R_386_32:('symbol', 'out', 0)", 'ret'], ['mov $0xb,%ecx', 'mov $0x16,%edx', 'cmp $0x0,%edx', 'cmove %edx,%ecx', "mov %ecx,@R_386_32:('symbol', 'out', 0)", 'ret']),
    ('negative_conditional_definition', False, ['mov $0xb,%eax', 'mov $0x16,%edx', 'xor %ecx,%ecx', 'cmp %ecx,%ecx', 'cmovne %ecx,%eax', "mov %eax,@R_386_32:('symbol', 'out', 0)", 'ret'], ['mov $0xb,%eax', 'mov $0x16,%edx', 'xor %ecx,%ecx', 'cmp %ecx,%ecx', 'cmovne %ecx,%edx', "mov %edx,@R_386_32:('symbol', 'out', 0)", 'ret']),
    ('negative_orphaned_mapping', False, ['mov $0x1,%eax', 'mov $0x2,%ecx', 'mov $0x5,%edx', 'mov $0x3,%eax', 'mov $0x4,%edx', "mov %ecx,@R_386_32:('symbol', 'out', 0)", 'ret'], ['mov $0x1,%eax', 'mov $0x2,%ecx', 'mov $0x5,%edx', 'mov $0x3,%ecx', 'mov $0x4,%eax', "mov %edx,@R_386_32:('symbol', 'out', 0)", 'ret']),

    ("low-byte renaming preserves its lane", True,
     ["mov (%esi),%eax", "mov %al,(%edi)"],
     ["mov (%esi),%edx", "mov %dl,(%edi)"]),
    ("high-byte renaming preserves its lane", True,
     ["mov (%esi),%eax", "mov %ah,(%edi)"],
     ["mov (%esi),%edx", "mov %dh,(%edi)"]),
    ("word renaming preserves width", True,
     ["mov (%esi),%eax", "mov %ax,(%edi)"],
     ["mov (%esi),%edx", "mov %dx,(%edi)"]),
    ("byte use cannot become a word use", False,
     ["mov %al,(%esi)"], ["mov %dx,(%esi)"]),
    ("word use cannot become a byte use", False,
     ["mov %ax,(%esi)"], ["mov %dl,(%esi)"]),
    ("low-byte use cannot become a high-byte use", False,
     ["mov %al,(%esi)"], ["mov %dh,(%esi)"]),
    ("high-byte use cannot become a low-byte use", False,
     ["mov %ah,(%esi)"], ["mov %dl,(%esi)"]),
    ("partial destination cannot change width", False,
     ["mov $0x1,%al"], ["mov $0x1,%dx"]),
    ("partial destination cannot change lane", False,
     ["mov $0x1,%ah"], ["mov $0x1,%dl"]),
    ("low-byte destination renaming is valid", True,
     ["mov $0x1,%al", "mov %al,(%esi)"],
     ["mov $0x1,%dl", "mov %dl,(%esi)"]),
    ("high-byte destination renaming is valid", True,
     ["mov $0x1,%ah", "mov %ah,(%esi)"],
     ["mov $0x1,%dh", "mov %dh,(%esi)"]),
    ("word destination renaming is valid", True,
     ["mov $0x1,%ax", "mov %ax,(%esi)"],
     ["mov $0x1,%dx", "mov %dx,(%esi)"]),
    ("high-byte write leaves the full family binding live", False,
     ["mov (%esi),%eax", "mov $0x1,%ah", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "mov $0x1,%dh", "mov %edx,(%edi)"]),
    ("word write leaves the full family binding live", False,
     ["mov (%esi),%eax", "mov $0x1,%ax", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "mov $0x1,%dx", "mov %edx,(%edi)"]),
    ("valid partial write retains its existing family binding", True,
     ["mov (%esi),%eax", "mov $0x1,%ah", "mov %eax,(%edi)"],
     ["mov (%esi),%edx", "mov $0x1,%dh", "mov %edx,(%edi)"]),
    ("pure renaming accepted", True,
     ["mov 0x4(%esp),%eax", "add $0x1,%eax", "mov %eax,(%edx)"],
     ["mov 0x4(%esp),%ecx", "add $0x1,%ecx", "mov %ecx,(%edx)"]),
    ("reuse after a redefinition accepted -- the whole point", True,
     ["mov (%esi),%eax", "mov %eax,(%edi)",
      "mov 0x4(%esi),%eax", "mov %eax,0x4(%edi)"],
     ["mov (%esi),%eax", "mov %eax,(%edi)",
      "mov 0x4(%esi),%edx", "mov %edx,0x4(%edi)"]),
    ("read-modify-write is NOT a redefinition", False,
     ["mov (%esi),%eax", "add $0x1,%eax", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "add $0x1,%edx", "mov %edx,(%edi)"]),
    ("different immediate rejected", False,
     ["mov $0x1,%eax"], ["mov $0x2,%eax"]),
    ("different displacement rejected", False,
     ["mov 0x4(%edx),%eax"], ["mov 0x8(%edx),%eax"]),
    ("crossed live ranges rejected", False,
     ["mov (%esi),%eax", "mov 0x4(%esi),%ecx", "add %eax,%ecx"],
     ["mov (%esi),%eax", "mov 0x4(%esi),%ecx", "add %ecx,%eax"]),
    ("%esp is pinned", False, ["mov %esp,%eax"], ["mov %ebx,%eax"]),
    ("xor r,r kills, so it survives a rename (7762)", True,
     ["mov (%esi),%eax", "xor %eax,%eax", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "xor %ecx,%ecx", "mov %ecx,(%edi)"]),
    ("sbb r,r kills too, and was missing entirely (7762)", True,
     ["mov (%esi),%eax", "sbb %eax,%eax", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "sbb %ecx,%ecx", "mov %ecx,(%edi)"]),
    #
    # THE SOURCE OF A NON-IDIOM `xor` IS READ, so it must bind.  The first
    # spelling of this case was wrong and the self-test said so: with the
    # source register bound to nothing else, `xor %ebx,%eax` against
    # `xor %ecx,%eax` IS a valid renaming and returning True was right.  The
    # case only tests anything once the source carries a live binding.
    #
    ("xor of DIFFERENT registers reads its source, which must bind", False,
     ["mov (%esi),%ebx", "xor %ebx,%eax", "mov %eax,(%edi)"],
     ["mov (%esi),%ecx", "xor %edx,%eax", "mov %eax,(%edi)"]),
    #
    # PARTIAL WRITES DO NOT END A LIVE RANGE.  REG32 folds %al and %ax onto
    # eax so the two sides can be compared; the cost is that an 8- or 16-bit
    # write looks like a redefinition of all 32.  These three would each be a
    # FALSE ACCEPT -- the dangerous direction for a loosening tool.
    #
    ("xor %ax,%ax leaves the top half of %eax live", False,
     ["mov (%esi),%eax", "xor %ax,%ax", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "xor %bx,%bx", "mov %ebx,(%edi)"]),
    ("sete %al does not redefine %eax", False,
     ["mov (%esi),%eax", "sete %al", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "sete %bl", "mov %ebx,(%edi)"]),
    ("movb into %al does not redefine %eax", False,
     ["mov (%esi),%eax", "movb $0x1,%al", "mov %eax,(%edi)"],
     ["mov (%esi),%eax", "movb $0x1,%bl", "mov %ebx,(%edi)"]),
    ("the padding `lea` is padding, not a use (7768)", True,
     ["mov (%ebx),%eax", "lea 0x0(%esi,%eiz,1),%esi", "mov %ebx,(%eax)"],
     ["mov (%esi),%eax", "lea 0x0(%edi,%eiz,1),%edi", "mov %esi,(%eax)"]),
    #
    # A MUST-REJECT CASE MUST BIND THE REGISTER FIRST.  Twice now the first
    # draft of a rejection case used registers bound to nothing else, where
    # any renaming is legal and True is the RIGHT answer -- the self-test
    # caught both.  The trap is that such a case looks like it tests the
    # operand and actually tests nothing.  Here row 0 pins the blob's `%edx`
    # to our `%ecx`, so row 1's index operand has something to contradict.
    #
    ("a self-based lea with an index is arithmetic, not padding", False,
     ["mov (%esi),%edx", "lea (%edx,%edx,2),%edx", "mov %edx,(%eax)"],
     ["mov (%esi),%ecx", "lea (%eax,%eax,2),%edx", "mov %edx,(%eax)"]),
    ("a self-move is two-byte loop-head padding, not code", True,
     ["mov (%esi),%eax", "mov %esi,%esi", "mov %eax,(%edi)"],
     ["mov (%esi),%eax",                  "mov %eax,(%edi)"]),
    ("a real move between DIFFERENT registers is not padding", False,
     ["mov (%esi),%ebx", "mov %ebx,%eax", "mov %eax,(%edi)"],
     ["mov (%esi),%ebx", "mov %ecx,%eax", "mov %eax,(%edi)"]),
    ("the 3-byte `lea 0x0(%R),%R` padding counts too", True,
     ["mov (%ebx),%eax", "lea 0x0(%esi),%esi", "mov %ebx,(%eax)"],
     ["mov (%esi),%eax", "lea 0x0(%edi),%edi", "mov %esi,(%eax)"]),
    ("a REAL lea opposite a padding lea is still a difference", False,
     ["mov (%ebx),%eax", "lea 0x0(%esi,%eiz,1),%esi", "mov %esi,(%eax)"],
     ["mov (%ebx),%eax", "lea 0x4(%esi),%edi",        "mov %edi,(%eax)"]),
    ("indexed memory is one operand, not a definition of the scale", False,
     ["movswl 0x56(%ebp,%ebx,2),%eax"], ["movswl 0x56(%ebp,%ebx,4),%eax"]),
    #
    # COMMUTED COMPARE-BRANCHES (the FindCorrelation residue).  `cmp` operands
    # in the opposite order with the MIRRORED branch condition are the same
    # test; the comparison's flags must die at that branch or the swap would be
    # visible to a later reader.  `test` is commutative outright.
    #
    ("commuted cmp/branch is one test (jb<->ja)", True,
     ["cmp %edx,%ebp", "jb .3", "mov %edx,%ebp", "xor %eax,%eax", "ret"],
     ["cmp %ebp,%eax", "ja .3", "mov %eax,%ebp", "xor %eax,%eax", "ret"]),
    ("commuted cmp/branch is one test (jae<->jbe)", True,
     ["cmp %ebp,%edx", "jae .3", "xor %eax,%eax", "ret"],
     ["cmp %edx,%ebp", "jbe .3", "xor %eax,%eax", "ret"]),
    ("commuted cmp/branch signed (jge<->jle)", True,
     ["cmp %ebp,%edx", "jge .3", "xor %eax,%eax", "ret"],
     ["cmp %edx,%ebp", "jle .3", "xor %eax,%eax", "ret"]),
    ("commuted cmp with a self-mirror branch still binds", True,
     ["cmp %edx,%ebp", "jne .3", "xor %eax,%eax", "ret"],
     ["cmp %ebp,%eax", "jne .3", "xor %eax,%eax", "ret"]),
    ("commuted cmp with LIVE flags is refused", False,
     ["cmp %edx,%ebp", "jb .2", "mov %edx,%ebp", "sbb %eax,%eax", "ret"],
     ["cmp %ebp,%eax", "ja .2", "mov %eax,%ebp", "sbb %eax,%eax", "ret"]),
    ("a non-mirror branch is not a commutation", False,
     ["cmp %edx,%ebp", "jb .3", "mov %edx,%ebp", "xor %eax,%eax", "ret"],
     ["cmp %ebp,%eax", "jl .3", "mov %eax,%ebp", "xor %eax,%eax", "ret"]),
    ("a commutation cannot hide a different immediate", False,
     ["cmp $0x1,%ebp", "jb .3", "xor %eax,%eax", "ret"],
     ["cmp %ebp,$0x2", "ja .3", "xor %eax,%eax", "ret"]),
    ("a commutation cannot change an operand width", False,
     ["cmp %edx,%ebp", "jb .3", "xor %eax,%eax", "ret"],
     ["cmp %bp,%ax", "ja .3", "xor %eax,%eax", "ret"]),
    ("a commuted mapping must still be bijective", False,
     ["cmp %edx,%ebp", "jb .3", "mov %edx,%eax", "xor %ecx,%ecx", "ret"],
     ["cmp %ebp,%eax", "ja .3", "mov %ecx,%eax", "xor %ecx,%ecx", "ret"]),
    ("a genuine operation difference is not a commutation", False,
     ["imul %edx,%eax", "xor %ecx,%ecx", "ret"],
     ["mul %edx", "xor %ecx,%ecx", "ret"]),
]

#
# Layout-shifted branch targets.  A register permutation changes instruction
# encodings (the accumulator forms are shorter), moving every later byte
# address, so the same branch encodes a different displacement.  These use
# explicit per-side offsets; the shared SELF_TESTS harness cannot express them.
#
TARGET_TESTS = [
    ("same logical target from a shifted layout is a renaming", True,
     [("cmp", "%eax,%ebx"), ("jb", ".6"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 4, 6],
     [("cmp", "%eax,%ebx"), ("jb", ".7"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 5, 7]),
    ("a branch to a DIFFERENT row is not a renaming", False,
     [("cmp", "%eax,%ebx"), ("jb", ".6"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 4, 6],
     [("cmp", "%eax,%ebx"), ("jb", ".4"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 4, 6]),
    ("a branch to an interior address is not a renaming", False,
     [("cmp", "%eax,%ebx"), ("jb", ".6"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 4, 6],
     [("cmp", "%eax,%ebx"), ("jb", ".5"), ("xor", "%ecx,%ecx"), ("ret", "")], [0, 2, 4, 6]),
]


def self_test():
    """Half of these must FAIL to match.  A looser check needs both halves."""
    def rows(src):
        # Carry byte offsets so the commutation and target-rewrite paths (which
        # need the control flow) are actually exercised; offsets 0..n-1 make a
        # `.k` branch operand name row k.
        out = [tuple(s.split(None, 1)) if " " in s else (s, "") for s in src]
        return InstructionSequence(out, list(range(len(out))))
    bad = 0
    for name, want, a, b in SELF_TESTS:
        got = alpha_equal(rows(a), rows(b))
        if got != want:
            bad += 1
        print("  %s  %-56s want=%-5s got=%s"
              % ("ok  " if got == want else "FAIL", name, want, got))
    print("\n  %d case(s), %d accept, %d reject, %d failure(s)"
          % (len(SELF_TESTS), sum(1 for c in SELF_TESTS if c[1]),
             sum(1 for c in SELF_TESTS if not c[1]), bad))
    tbad = 0
    for name, want, lrows, loff, rrows, roff in TARGET_TESTS:
        got = alpha_equal(InstructionSequence(lrows, loff),
                          InstructionSequence(rrows, roff))
        if got != want:
            tbad += 1
        print("  %s  %-56s want=%-5s got=%s"
              % ("ok  " if got == want else "FAIL", name, want, got))
    print("\n  %d target case(s), %d failure(s)"
          % (len(TARGET_TESTS), tbad))
    return 1 if relocation_self_test() or bad or tbad else 0


def relocation_self_test():
    """Proven symbol/merge identities must fire, and near misses must refuse."""
    from io import BytesIO
    from types import SimpleNamespace
    from unittest.mock import patch

    symbols = ({".data": ["1"], ".bss": ["2"], ".rodata.str1.1": ["3"]}, {
        ("1", 0x30): ["vpcm_op"],
        ("1", 0x3a0): ["v92TxPreFilter"],
        ("2", 0x8ec): ["bInternalBeepInProgress"],
        ("1", 0x100): ["first", "alias"],
        ("1", 0x200): ["duplicate", "duplicate"],
    }, {"3": (1, True, b"same\0different\0same\0unterminated")}, {})
    cases = [
        ("operation table resolves", "R_386_32", ".data", 0x30, ("symbol", "vpcm_op", 0)),
        ("filter resolves", "R_386_32", ".data", 0x3a0, ("symbol", "v92TxPreFilter", 0)),
        ("beep flag resolves", "R_386_32", ".bss", 0x8ec,
         ("symbol", "bInternalBeepInProgress", 0)),
        ("inside unsized symbol refused", "R_386_32", ".data", 0x31, ("section", ".data", 0x31)),
        ("wrong section refused", "R_386_32", ".bss", 0x30, ("section", ".bss", 0x30)),
        ("two names refused", "R_386_32", ".data", 0x100, ("section", ".data", 0x100)),
        ("duplicate names refused", "R_386_32", ".data", 0x200, ("section", ".data", 0x200)),
        ("named addend retained", "R_386_32", "vpcm_op", 4, ("symbol", "vpcm_op", 4)),
        ("full unsigned addend retained", "R_386_32", "vpcm_op", 0xffffffff,
         ("symbol", "vpcm_op", 0xffffffff)),
        ("PC-relative resolution excluded", "R_386_PC32", ".data", 0x30,
         ("section", ".data", 0x30)),
        ("PC-relative addend retained", "R_386_PC32", "callee", 0xfffffffc,
         ("symbol", "callee", 0xfffffffc)),
        ("mergeable string resolves by bytes", "R_386_32", ".rodata.str1.1", 0,
         ("merge-string", b"same\0")),
        ("unterminated string refused", "R_386_32", ".rodata.str1.1", 20,
         ("section", ".rodata.str1.1", 20)),
        ("out-of-section string offset refused", "R_386_32", ".rodata.str1.1", 99,
         ("section", ".rodata.str1.1", 99)),
    ]
    checks = []
    for label, kind, target, addend, want in cases:
        got = relocation_target(kind, target, addend.to_bytes(4, "little"), symbols)
        checks.append((label, got == want))
    ambiguous_sections = ({".data": ["1", "3"]}, *symbols[1:])
    checks.append(("duplicate section names refused", relocation_target(
        "R_386_32", ".data", (0x30).to_bytes(4, "little"), ambiguous_sections)
        == ("section", ".data", 0x30)))
    for kind in ("R_386_32", "R_386_PC32"):
        try:
            relocation_target(kind, ".data", b"\x30\x00\x00", symbols)
        except ValueError:
            checks.append(("truncated " + kind + " addend refused", True))
        else:
            checks.append(("truncated " + kind + " addend refused", False))

    def sample(target, addend, kind="R_386_32"):
        raw = b"\xa1" + addend.to_bytes(4, "little") + b"\xc3"
        canonical = relocation_target(kind, target, raw[1:5], symbols)
        return raw, {1: (kind, canonical)}

    for label, left, right, want in [
            ("resolved section is EXACT", (".data", 0x30), ("vpcm_op", 0), "EXACT"),
            ("wrong section addend is UNRESOLVED", (".data", 0x31),
             ("vpcm_op", 0), "UNRESOLVED"),
            ("ambiguous start is UNRESOLVED", (".data", 0x100),
             ("first", 0), "UNRESOLVED"),
            ("equal ambiguous starts remain UNRESOLVED", (".data", 0x100),
             (".data", 0x100), "UNRESOLVED"),
            ("equal unproved section offsets remain UNRESOLVED", (".data", 0x31),
             (".data", 0x31), "UNRESOLVED"),
            ("named addend difference is RELOC", ("vpcm_op", 0),
             ("vpcm_op", 4), "RELOC"),
            ("section addend difference is UNRESOLVED", (".data", 0x31),
             (".data", 0x32), "UNRESOLVED"),
            ("equal strings at different offsets are EXACT", (".rodata.str1.1", 0),
             (".rodata.str1.1", 15), "EXACT"),
            ("different string bytes are RELOC", (".rodata.str1.1", 0),
             (".rodata.str1.1", 5), "RELOC"),
            ("PC32 addend -4 versus zero is RELOC", ("callee", 0xfffffffc, "R_386_PC32"),
             ("callee", 0, "R_386_PC32"), "RELOC"),
            ("equal PC32 addends are EXACT", ("callee", 0xfffffffc, "R_386_PC32"),
             ("callee", 0xfffffffc, "R_386_PC32"), "EXACT"),
            ("differing relocation kinds are RELOC", ("callee", 0, "R_386_32"),
             ("callee", 0, "R_386_PC32"), "RELOC"),
            ("section-looking symbol names are RELOC", (".data_fake", 0),
             ("other", 0), "RELOC"),
            ("symbol and merged-string names cannot collide", ("string:73616d6500", 0),
             (".rodata.str1.1", 0), "RELOC"),
            ("symbol addend and literal name cannot collide", ("vpcm_op+0x4", 0),
             ("vpcm_op", 4), "RELOC")]:
        checks.append((label, verdict(*sample(*left), *sample(*right))[0] == want))

    def merge_target(data, entry_size, offset):
        metadata = ({".rodata.cst": ["1"]}, {},
                    {"1": (entry_size, False, data)}, {})
        return relocation_target("R_386_32", ".rodata.cst",
                                 offset.to_bytes(4, "little"), metadata)

    for label, left, right, equal in [
            ("identical full merge entries resolve", (b"abcdabcd", 4, 1),
             (b"abcdabcd", 4, 5), True),
            ("differing full merge entries refuse", (b"abcd", 4, 1),
             (b"zbcd", 4, 1), False),
            ("merge entry sizes must match", (b"abcd", 4, 1),
             (b"abcd", 2, 1), False),
            ("merge intra-entry offsets must match", (b"abcd", 4, 1),
             (b"abcd", 4, 2), False)]:
        checks.append((label, (merge_target(*left) == merge_target(*right)) == equal))
    for label, data, entry_size, offset in [
            ("truncated merge entry refused", b"abcdef", 4, 5),
            ("merge section end refused", b"abcd", 4, 4),
            ("merge offset out of range refused", b"abcd", 4, 10),
            ("zero merge entry size refused", b"abcd", 0, 1)]:
        checks.append((label, merge_target(data, entry_size, offset) ==
                       ("section", ".rodata.cst", offset)))

    object_symbols = ({".data": ["1"]}, {
        ("1", 0x10): ["FIFO_CFG"], ("1", 0x30): ["fixedRc_UpFact"],
        ("1", 0x50): ["FrameNames"], ("1", 0x70): ["wide"],
        ("1", 0x78): ["overlap"], ("1", 0x90): ["alias_a", "alias_b"],
    }, {}, {"1": [(0x10, 8, "FIFO_CFG"), (0x30, 16, "fixedRc_UpFact"),
                  (0x50, 8, "FrameNames"), (0x70, 16, "wide"),
                  (0x78, 8, "overlap"), (0x90, 8, "alias_a"),
                  (0x90, 8, "alias_b")]})
    for label, offset, want in [
            ("FIFO_CFG interior resolves", 0x14, ("symbol", "FIFO_CFG", 4)),
            ("fixedRc_UpFact interior resolves", 0x38, ("symbol", "fixedRc_UpFact", 8)),
            ("FrameNames interior resolves", 0x54, ("symbol", "FrameNames", 4)),
            ("sized object exact start resolves", 0x10, ("symbol", "FIFO_CFG", 0)),
            ("object boundary end refused", 0x18, ("section", ".data", 0x18)),
            ("overlapping object interiors refused", 0x7c, ("section", ".data", 0x7c)),
            ("overlapping object start refused", 0x78, ("section", ".data", 0x78)),
            ("aliased object interior refused", 0x94, ("section", ".data", 0x94))]:
        checks.append((label, relocation_target("R_386_32", ".data",
                       offset.to_bytes(4, "little"), object_symbols) == want))

    collision_targets = [
        ("symbol", "string:73616d6500", 0), ("merge-string", b"same\0"),
        ("symbol", "merge:4:73616d65+0x1", 0), ("merge-entry", 4, b"same", 1),
        ("symbol", "x+0x4", 0), ("symbol", "x", 4), ("section", "x", 4),
    ]
    checks.append(("tagged destinations are hashable and collision-free",
                   len(set(collision_targets)) == len(collision_targets)))
    checks.append(("diagnostic rendering keeps destination kinds distinct",
                   len({render_relocation(t) for t in collision_targets}) ==
                   len(collision_targets)))

    # Exercise both objdump consumers and the ELF metadata reader together.
    # The fixture has identical bytes in mergeable and ordinary rodata; only
    # the former may be interpreted as a string.
    fixture_symbol = ['fixture']
    def fixture_run(command, **kwargs):
        if command[0] == 'objdump' and not any(arg.startswith('--disassemble=') for arg in command):
            command = command + ['--disassemble=' + fixture_symbol[0]]
        if "--syms" in command:
            output = ("1: 00000000 0 SECTION LOCAL DEFAULT 1 .data\n"
                      "2: 00000030 24 OBJECT LOCAL DEFAULT 1 vpcm_op\n"
                      "3: 00000000 0 SECTION LOCAL DEFAULT 3 .rodata.str1.1\n"
                      "4: 00000000 0 SECTION LOCAL DEFAULT 4 .rodata\n"
                      "5: 00000000 0 SECTION LOCAL DEFAULT 5 .rodata.cst4\n")
        elif "--section-headers" in command:
            output = ("[ 3] .rodata.str1.1 PROGBITS 00000000 000000 000005 01 AMS 0 0 1\n"
                      "[ 4] .rodata PROGBITS 00000000 000000 000005 00 A 0 0 1\n"
                      "[ 5] .rodata.cst4 PROGBITS 00000000 000000 000004 04 AM 0 0 4\n")
        elif any(arg in ("--disassemble=compare1", "--disassemble=compare2")
                 for arg in command):
            immediate = 1 if "--disassemble=compare1" in command else 2
            if "--no-show-raw-insn" in command:
                output = ("0:\tcmpl $0x%x,0x30\n 2: R_386_32 .data\n7:\tret\n"
                          % immediate)
            else:
                output = ("0:\t83 3d 30 00 00 00 %02x \tcmpl $0x%x,0x30\n"
                          " 2: R_386_32 .data\n7:\tc3 \tret\n"
                          % (immediate, immediate))
        elif "--disassemble=call" in command:
            if "--no-show-raw-insn" in command:
                output = "0:\tcall 1\n 1: R_386_PC32 callee\n5:\tret\n"
            else:
                output = "0:\te8 fc ff ff ff \tcall 1\n 1: R_386_PC32 callee\n5:\tc3 \tret\n"
        elif any(arg in ("--disassemble=absolute", "--disassemble=relative")
                 for arg in command):
            relative = "--disassemble=relative" in command
            register = "ecx" if relative else "eax"
            kind = "R_386_PC32" if relative else "R_386_32"
            if "--no-show-raw-insn" in command:
                output = ("0:\tmov 0x0,%%%s\n 2: %s vpcm_op\n6:\tret\n"
                          % (register, kind))
            else:
                output = ("0:\t8b %s 00 00 00 00 \tmov 0x0,%%%s\n"
                          " 2: %s vpcm_op\n6:\tc3 \tret\n"
                          % ("0d" if relative else "05", register, kind))
        elif "--no-show-raw-insn" in command:
            output = "0:\tmov 0x30,%eax\n 1: R_386_32 .data\n5:\tret\n"
        else:
            output = "0:\ta1 30 00 00 00 \tmov 0x30,%eax\n 1: R_386_32 .data\n5:\tc3 \tret\n"
        return SimpleNamespace(stdout=output, returncode=0)

    def fixture_owner(path, sym):
        # These tests isolate relocation canonicalization with mocked objdump.
        # Real ELF ownership/extraction has its own mutated-object regression.
        fixture_symbol[0] = sym
        output = fixture_run(['objdump', '-dr', '--disassemble=' + sym]).stdout
        data, relocations = {}, set()
        for line in output.splitlines():
            match = INSN.match(line)
            if match:
                data.update((int(match[1], 16) + i, byte) for i,byte in
                            enumerate(bytes.fromhex(match[2])))
            match = RELOC.match(line)
            if match:
                relocations.add(int(match[1], 16))
        return '.text', 0, bytes(data[i] for i in range(len(data))), frozenset(relocations)

    fixture_path = "<byteident-relocation-self-test>"
    with patch.object(subprocess, "run", side_effect=fixture_run), \
            patch(__name__ + '.owned_function', side_effect=fixture_owner), \
            patch("builtins.open", return_value=BytesIO(b"same\0")):
        raw, relocs = body(fixture_path, "fixture")
        checks.append(("body preserves bytes and resolves inline addend",
                       raw == b"\xa1\x30\0\0\0\xc3" and
                       relocs == {1: ("R_386_32", ("symbol", "vpcm_op", 0))}))
        checks.append(("instruction operands use canonical relocation",
                       insns(fixture_path, "fixture") ==
                       [("mov", "@R_386_32:('symbol', 'vpcm_op', 0),%eax"), ("ret", "")]))
        compare1 = insns(fixture_path, "compare1")
        compare2 = insns(fixture_path, "compare2")
        checks.append(("relocated compare preserves unrelated immediate",
                       compare1[0] == ("cmpl", "$0x1,0x30 @R_386_32:('symbol', 'vpcm_op', 0)")))
        checks.append(("relocated cmpl $1 versus $2 must reject grade 1",
                       not alpha_equal(compare1, compare2)))
        checks.append(("zero-literal PC32 call retains destination and addend",
                       insns(fixture_path, "call") ==
                       [("call", ".+1 @R_386_PC32:('symbol', 'callee', 4294967292)"), ("ret", "")]))
        checks.append(("register change cannot hide a relocation-kind change",
                       verdict(*body(fixture_path, "absolute"),
                               *body(fixture_path, "relative"))[0] == "BYTES" and
                       not alpha_equal(insns(fixture_path, "absolute"),
                                       insns(fixture_path, "relative"))))
        parsed = section_symbols(fixture_path)
        checks.append(("ELF symbol sizes license object interior resolution",
                       relocation_target("R_386_32", ".data", b"\x34\0\0\0",
                                         parsed) == ("symbol", "vpcm_op", 4)))
        checks.append(("ELF merge flag and entry size license fixed entries",
                       relocation_target("R_386_32", ".rodata.cst4", b"\1\0\0\0",
                                         parsed) == ("merge-entry", 4, b"same", 1)))
        checks.append(("ELF flags restrict string resolution",
                       relocation_target("R_386_32", ".rodata.str1.1", b"\0" * 4,
                                         parsed) == ("merge-string", b"same\0") and
                       relocation_target("R_386_32", ".rodata", b"\0" * 4,
                                         parsed) == ("section", ".rodata", 0)))
    section_symbols.cache_clear()
    bad = sum(not ok for _, ok in checks)
    for label, ok in checks:
        print("  %s  %s" % ("ok  " if ok else "FAIL", label))
    print("\n  %d relocation case(s), %d failure(s)" % (len(checks), bad))
    return 1 if bad else 0


def _staleness():
    """Newest source and newest period object, when the source is newer.

    A SILENT STALE MEASUREMENT IS THE FAILURE MODE THIS TOOL IS MOST PRONE TO.
    `build/tc_out` is written by `tools/toolchain/period.mk` and by nothing
    else.  `make phase` still does not build it -- it needs docker and the
    toolchain image, which not every checkout has.  `make byteident` DOES
    now, and used not to, which is why this guard was written: any change to
    `src/` left the objects behind while every count here kept rendering as a
    clean, plausible, WRONG number.  That happened: a merge's grades were
    read off objects compiled before the merge, and the figures looked
    entirely normal.  The dependency is the real fix; this stays because it
    also catches the directory being read by something that is not make.
    Findings F2400 and F2401 are the same shape -- a detector reporting on
    nothing and rendering as a pass.
    """
    newest_obj = newest_src = None
    for o in glob.glob(os.path.join(OURS, "*.o")):
        m = os.path.getmtime(o)
        if newest_obj is None or m > newest_obj[0]:
            newest_obj = (m, o)
    if newest_obj is None:
        return None, None
    for root in ("src", "include"):
        for dp, _, fns in os.walk(root):
            for fn in fns:
                if not fn.endswith((".c", ".cpp", ".h", ".hpp", ".inc")):
                    continue
                f = os.path.join(dp, fn)
                m = os.path.getmtime(f)
                if newest_src is None or m > newest_src[0]:
                    newest_src = (m, f)
    if newest_src is None or newest_src[0] <= newest_obj[0]:
        return None, None
    fmt = lambda p: "%s  (%s)" % (
        p[1], __import__("time").strftime("%Y-%m-%d %H:%M:%S",
                                         __import__("time").localtime(p[0])))
    return fmt(newest_src), fmt(newest_obj)


def _ratchet_membership(was, now):
    """Validate a membership baseline and return (lost, gained) exact symbols.

    Older ratchets stored only an aggregate `exact` count.  They cannot tell
    whether a replacement symbol concealed a regression, so accepting one
    would weaken this check exactly where it is meant to be strict.  The
    three-phase baseline adds two more symbol sets, and a baseline without
    them is exactly the same hazard one phase further on: refuse it with a
    re-blessing instruction rather than silently measuring only phase 0.
    """
    if not isinstance(was, dict):
        raise ValueError("baseline is not a JSON object")
    if RATCHET_EXACT_SYMBOLS not in was:
        raise ValueError(
            "baseline is legacy aggregate-only data (no %r); run --update "
            "to record the current exact-symbol set" % RATCHET_EXACT_SYMBOLS)
    missing = [key for key in (RATCHET_GRADE01_SYMBOLS,
                               RATCHET_SELECTED_EXACT_SYMBOLS)
               if key not in was]
    if missing:
        raise ValueError(
            "baseline is legacy data without %s; re-bless with --update to "
            "record the grade-0/1 and link-selected symbol sets"
            % ", ".join(repr(key) for key in missing))
    sets = (RATCHET_EXACT_SYMBOLS, RATCHET_GRADE01_SYMBOLS,
            RATCHET_SELECTED_EXACT_SYMBOLS)
    for label, row in (("baseline", was), ("current result", now)):
        for key in sets:
            symbols = row.get(key)
            if (not isinstance(symbols, list) or
                    any(not isinstance(k, str) for k in symbols)):
                raise ValueError("%s %r must be a list of symbol names"
                                 % (label, key))
            if len(set(symbols)) != len(symbols):
                raise ValueError("%s %r contains duplicate symbol names"
                                 % (label, key))
        for field in ("exact", "grade01", "selected_exact", "regalloc",
                      "compared"):
            value = row.get(field)
            if type(value) is not int or value < 0:
                raise ValueError("%s %r must be a non-negative integer"
                                 % (label, field))
        for count, key in (("exact", RATCHET_EXACT_SYMBOLS),
                           ("grade01", RATCHET_GRADE01_SYMBOLS),
                           ("selected_exact",
                            RATCHET_SELECTED_EXACT_SYMBOLS)):
            if row[count] != len(row[key]):
                raise ValueError("%s %s count (%d) disagrees with its %r (%d)"
                                 % (label, count, row[count], key,
                                    len(row[key])))
        if not set(row[RATCHET_EXACT_SYMBOLS]) <= set(
                row[RATCHET_GRADE01_SYMBOLS]):
            raise ValueError("%s grade-0/1 set does not contain its EXACT set"
                             % label)
        if "matched" in row or RATCHET_MATCHED_SYMBOLS in row:
            symbols = row.get(RATCHET_MATCHED_SYMBOLS)
            if (not isinstance(symbols, list) or
                    any(not isinstance(k, str) or not k.strip()
                        for k in symbols)):
                raise ValueError("%s %r must be a list of nonempty symbol names"
                                 % (label, RATCHET_MATCHED_SYMBOLS))
            if len(set(symbols)) != len(symbols):
                raise ValueError("%s %r contains duplicate symbol names"
                                 % (label, RATCHET_MATCHED_SYMBOLS))
            count = row.get("matched")
            if type(count) is not int or count < 0:
                raise ValueError("%s 'matched' must be a non-negative integer"
                                 % label)
            if count != len(symbols):
                raise ValueError("%s matched count disagrees with its %r"
                                 % (label, RATCHET_MATCHED_SYMBOLS))
            if not set(row[RATCHET_EXACT_SYMBOLS]) <= set(symbols):
                raise ValueError("%s matched set does not contain its EXACT set"
                                 % label)
            if not set(symbols) <= set(row[RATCHET_GRADE01_SYMBOLS]):
                raise ValueError("%s grade-0/1 set does not contain its matched set"
                                 % label)
    return (sorted(set(was[RATCHET_EXACT_SYMBOLS]) -
                   set(now[RATCHET_EXACT_SYMBOLS])),
            sorted(set(now[RATCHET_EXACT_SYMBOLS]) -
                   set(was[RATCHET_EXACT_SYMBOLS])))


def ratchet_displacement(was, now, displaced, digest, grade1_symbols,
                         root=ROOT, selected_digest=None,
                         multiply_defined=None):
    """The three-phase ratchet decision, as a pure function.

    Returns `(failures, allowed)`.  `failures` is a list of human-readable
    reasons the ratchet must fail; `allowed` is a list of
    `(metric, symbol)` pairs a reviewed, hash-pinned ledger entry displaced.

      * A grade-0/1 loss ALWAYS fails.  It means the function itself got
        worse, and no ledger entry can make a different function acceptable.
      * A named matched-floor loss ALWAYS fails against actual EXACT and
        REGALLOC membership, even if UNRESOLVED keeps it in grade 0/1.
        Floors predating matched_symbols retain their legacy protection.
      * A conservative EXACT loss may be displaced only while the function is
        still grade 1 (REGALLOC) and the entry's `body_sha256` still describes
        the WORST per-TU head body the census scored.
      * A link-selected EXACT loss may be displaced by an entry without the
        grade-1 requirement, because the worst per-TU copy can legitimately be
        BYTES while the selected body was EXACT.  It is checked against
        `selected_body_sha256`, the body the recovered-order link SELECTS, so
        a changed selected body cannot hide behind an unchanged worst twin.
      * When `multiply_defined` is supplied, a name absent from it has one
        definition, so its selected set membership IS its per-TU membership;
        the selected loop skips it and the exact check above carries the
        evidence.  Without the parameter every name is checked independently
        (the pure-function default, used by the self-test).
      * `metric=both` entries carry both pins and each phase checks its own.
      * An entry that matches no current loss is stale and fails.
    """
    failures, allowed = [], []
    exact_now = set(now.get(RATCHET_EXACT_SYMBOLS, []))
    grade01_now = set(now.get(RATCHET_GRADE01_SYMBOLS, []))
    selected_now = now.get(RATCHET_SELECTED_EXACT_SYMBOLS)
    selected_now = set(selected_now) if isinstance(selected_now, list) else None

    by_symbol = {}
    for entry in displaced:
        if isinstance(entry, dict):
            by_symbol.setdefault(entry.get("symbol"), []).append(entry)
    used = set()
    cascade_used = False
    cascade_cache = {}

    def allow(metric, symbol):
        if (metric, symbol) not in allowed:
            allowed.append((metric, symbol))

    def cascade_entry(symbol):
        """A reviewed per-TU cascade displacement, or a reason it is refused.

        `cascade` entries exist because the peephole2 scratch cursor is
        threaded through a translation unit in emission ORDER: a change in a
        function moves the allocations of the functions emitted after it, so
        an unchanged downstream body can leave EXACT or grade 0/1 for a
        reason that is not its own defect.  Such a loss may be displaced by a
        reviewed entry pinning the current worst per-TU body and naming the
        upstream function; it is refused, not accepted, if the aggregate
        floor drops (checked by the caller).

        Returns (True, None) when displaced, (False, None) when there is no
        cascade entry at all, and (False, reason) when one is unusable.
        """
        matches = [entry for entry in by_symbol.get(symbol, [])
                   if entry.get("metric") == "cascade"]
        if not matches:
            return False, None
        if len(matches) > 1:
            return False, ("%d cascade entries match, so the review is "
                           "ambiguous" % len(matches))
        entry = matches[0]
        problem = ledger_entry_problem(entry, root)
        if problem is not None:
            return False, problem
        try:
            actual = digest(symbol)
        except ValueError as error:
            return False, ("cannot measure the current worst per-TU body: %s"
                           % error)
        if actual != entry.get("body_sha256"):
            return False, ("cascade body hash mismatch: entry pins %s, the "
                           "current worst per-TU body is %s"
                           % (entry.get("body_sha256"), actual))
        used.add(id(entry))
        return True, None

    def cascade_for(symbol):
        if symbol not in cascade_cache:
            cascade_cache[symbol] = cascade_entry(symbol)
        return cascade_cache[symbol]

    for symbol in sorted(set(was.get(RATCHET_GRADE01_SYMBOLS, [])) -
                         grade01_now):
        ok, reason = cascade_for(symbol)
        if ok:
            allow("cascade", symbol)
            cascade_used = True
        elif reason is not None:
            failures.append("grade 0/1 lost: %s -- %s" % (symbol, reason))
        else:
            failures.append(
                "grade 0/1 lost: %s -- the function itself got worse; no "
                "reviewed cascade entry excuses this" % symbol)

    # Use the actual scored REGALLOC names, not the legacy grade01 set or
    # a claimed current matched list: UNRESOLVED is not a matching proof.
    for symbol in sorted(set(was.get(RATCHET_MATCHED_SYMBOLS, [])) -
                         (exact_now | set(grade1_symbols))):
        ok, reason = cascade_for(symbol)
        if ok:
            allow("cascade", symbol)
            cascade_used = True
        elif reason is not None:
            failures.append("matched lost: %s -- %s" % (symbol, reason))
        else:
            failures.append(
                "matched lost: %s -- no EXACT or REGALLOC proof remains; no "
                "reviewed cascade entry excuses this" % symbol)

    # The aggregate floor guards the cascade escape: a reviewed cascade may
    # explain an individual loss, but it must never let the totals fall.
    if cascade_used:
        if now.get("exact", 0) < was.get("exact", 0):
            failures.append(
                "aggregate floor: EXACT %d fell below the baseline %d"
                % (now.get("exact", 0), was.get("exact", 0)))
        if now.get("grade01", 0) < was.get("grade01", 0):
            failures.append(
                "aggregate floor: grade 0/1 %d fell below the baseline %d"
                % (now.get("grade01", 0), was.get("grade01", 0)))

    def candidates(symbol, metric):
        return [entry for entry in by_symbol.get(symbol, [])
                if entry.get("metric") in (metric, "both")]

    def mark_used(symbol, metric):
        for entry in candidates(symbol, metric):
            used.add(id(entry))

    def consume(symbol, metric, require_regalloc):
        matches = candidates(symbol, metric)
        if not matches:
            return ("no reviewed displacement entry (%s); this loss is "
                    "unexplained" % metric)
        if len(matches) > 1:
            return ("%d ledger entries match (%s), so the review is "
                    "ambiguous" % (len(matches), metric))
        entry = matches[0]
        problem = ledger_entry_problem(entry, root)
        if problem is not None:
            return problem
        if require_regalloc:
            if entry.get("to") != "REGALLOC":
                return ("entry says to=%s, but an EXACT loss is only "
                        "displaceable while the function is grade 1 "
                        "(REGALLOC)" % entry.get("to"))
            if symbol not in set(grade1_symbols):
                return ("the symbol is not grade 1 (REGALLOC) in the current "
                        "census, so this EXACT loss cannot be displaced")
        if metric == "selected":
            if selected_digest is None:
                return ("the selected-body identity is unavailable, so this "
                        "loss cannot be pinned")
            hasher, field, label = selected_digest, "selected_body_sha256", \
                "selected"
        else:
            hasher, field, label = digest, "body_sha256", "worst per-TU"
        try:
            actual = hasher(symbol)
        except ValueError as error:
            return "cannot measure the current %s body: %s" % (label, error)
        if actual != entry.get(field):
            prefix = ("selected body hash mismatch" if metric == "selected"
                      else "body hash mismatch")
            return ("%s: entry pins %s, the current %s body is %s"
                    % (prefix, entry.get(field), label, actual))
        used.add(id(entry))
        return None

    for symbol in sorted(set(was.get(RATCHET_EXACT_SYMBOLS, [])) - exact_now):
        ok, _reason = cascade_for(symbol)
        if ok:
            allow("cascade", symbol)
            cascade_used = True
            continue
        if symbol not in grade01_now:
            # Already a hard grade-0/1 failure.  The entry still describes a
            # real loss, so do not also call it stale.
            mark_used(symbol, "exact")
            continue
        problem = consume(symbol, "exact", True)
        if problem is None:
            allow("exact", symbol)
        else:
            failures.append("EXACT loss %s: %s" % (symbol, problem))

    if selected_now is not None:
        for symbol in sorted(
                set(was.get(RATCHET_SELECTED_EXACT_SYMBOLS, [])) -
                selected_now):
            ok, _reason = cascade_for(symbol)
            if ok:
                allow("cascade", symbol)
                cascade_used = True
                continue
            if multiply_defined is not None and symbol not in multiply_defined:
                # One definition: phase 2 is phase 0.  The exact check owns
                # this loss; requiring a second selected pin would demand
                # evidence about a body that does not exist separately.
                continue
            problem = consume(symbol, "selected", False)
            if problem is None:
                allow("selected", symbol)
            else:
                failures.append("link-selected EXACT loss %s: %s"
                                % (symbol, problem))

    for entry in displaced:
        if isinstance(entry, dict) and id(entry) not in used:
            failures.append(
                "stale ledger entry: %s (%s) matches no current loss; "
                "remove it" % (entry.get("symbol"), entry.get("metric")))
    return failures, allowed


def ratchet_self_test():
    """Exercise every direction: each rule must accept AND reject.

    Pure functions only: no objects, no partial link, no ledger file.  A
    detector that cannot fail is the dead-detector defect, so each new rule
    below carries a mutation that it must catch.
    """
    def digest(symbol):
        return hashlib.sha256(("body:" + symbol).encode()).hexdigest()

    def selected_digest(symbol):
        return hashlib.sha256(("selected:" + symbol).encode()).hexdigest()

    def row(exact, grade01=None, selected=None, regalloc=None):
        exact = list(exact)
        grade01 = list(exact if grade01 is None else grade01)
        selected = list(exact if selected is None else selected)
        regalloc = list(regalloc or [])
        return {"exact": len(exact), "regalloc": len(regalloc),
                "unresolved": 0, "compared": 1852,
                "grade01": len(grade01), RATCHET_GRADE01_SYMBOLS: grade01,
                "selected_exact": len(selected),
                RATCHET_SELECTED_EXACT_SYMBOLS: selected,
                RATCHET_EXACT_SYMBOLS: exact}

    def entry(symbol, metric="exact", to="REGALLOC", body=None, selected=None,
              evidence="tools/ci/displaced.json", phase="order",
              cause="reviewed", recovery="re-measure after the cause settles"):
        item = {"symbol": symbol, "metric": metric, "from": "EXACT", "to": to,
                "phase": phase, "cause": cause, "evidence": evidence,
                "recovery": recovery}
        if metric in ("exact", "both"):
            item["body_sha256"] = (body if body is not None
                                   else digest(symbol))
        if metric in ("selected", "both"):
            item["selected_body_sha256"] = (selected if selected is not None
                                            else selected_digest(symbol))
        return item

    def cascade(symbol, frm="MATCHED", to="NONMATCH", body=None,
                upstream="_ZN9dummyUpstreamEv", phase="neighbour-codegen"):
        return {"symbol": symbol, "metric": "cascade", "from": frm, "to": to,
                "upstream": upstream, "phase": phase, "cause": "reviewed",
                "recovery": "fix the upstream function in ascending order",
                "evidence": "tools/ci/displaced.json",
                "body_sha256": body if body is not None else digest(symbol)}

    checks = []

    def check(label, condition):
        checks.append((label, bool(condition)))

    # --- symbol-set membership (phase 0, the original check) ---------------
    membership = [
        ("a replacement cannot conceal an exact-symbol loss",
         row(["a", "b"]), row(["b", "c"]), (["a"], ["c"])),
        ("an exact-set gain loses nothing", row(["a", "b"]),
         row(["a", "b", "c"]), ([], ["c"])),
    ]
    for label, was, now, want in membership:
        check(label, _ratchet_membership(was, now) == want)

    try:
        _ratchet_membership({"exact": 2, "regalloc": 53, "compared": 1852},
                            row(["a", "b"]))
    except ValueError as error:
        check("legacy count-only baseline is rejected",
              "legacy aggregate-only" in str(error))
    else:
        check("legacy count-only baseline is rejected", False)

    try:
        _ratchet_membership({"exact": 1, "regalloc": 0, "compared": 1,
                             "exact_symbols": ["a"]}, row(["a"]))
    except ValueError as error:
        check("baseline without the three-phase keys is rejected",
              "re-bless with --update" in str(error))
    else:
        check("baseline without the three-phase keys is rejected", False)

    # --- optional EXACT/REGALLOC floor, excluding unresolved evidence -----
    def matched(row_, names):
        return dict(row_, matched=len(names), matched_symbols=list(names))

    matched_was = matched(row(["a"], ["a", "r"], ["a"], ["r"]),
                          ["a", "r"])
    for label, current in (
            ("UNRESOLVED", row(["a"], ["a", "r"], ["a"])),
            ("NONMATCH", row(["a"], ["a"], ["a"])),
            ("missing", row(["a"], ["a"], ["a"]))):
        failures, _ = ratchet_displacement(
            matched_was, current, [], digest, set())
        check("matched REGALLOC to %s fails" % label,
              any("matched lost: r" in f for f in failures))
    failures, _ = ratchet_displacement(
        matched_was, matched(row(["a", "r"]), ["a", "r"]),
        [], digest, set())
    check("matched REGALLOC to EXACT passes", not failures)
    failures, _ = ratchet_displacement(
        matched_was, matched_was, [], digest, {"r"})
    check("unchanged matched floor passes", not failures)
    legacy = row(["a"], ["a", "r"], ["a"], ["r"])
    unresolved = row(["a"], ["a", "r"], ["a"])
    failures, _ = ratchet_displacement(legacy, unresolved, [], digest, set())
    check("old floor retains legacy unresolved compatibility", not failures)
    failures, _ = ratchet_displacement(
        matched_was, matched(unresolved, ["a", "r"]),
        [entry("r")], digest, set())
    check("claimed matched list and ledger cannot excuse actual matched loss",
          any("matched lost: r" in f for f in failures))

    # A valid reviewed dp-style EXACT displacement stays inside matched.
    failures, allowed = ratchet_displacement(
        matched(row(["dp"]), ["dp"]),
        matched(row([], ["dp"], [], ["dp"]), ["dp"]),
        [entry("dp")], digest, {"dp"}, multiply_defined=set())
    check("matched floor preserves pinned single-definition displacement",
          not failures and allowed == [("exact", "dp")])

    invalid_matched = [
        ("missing names", {"matched": 2}),
        ("missing count", {"matched_symbols": ["a", "r"]}),
        ("wrong count", {"matched": 3, "matched_symbols": ["a", "r"]}),
        ("negative count", {"matched": -1, "matched_symbols": []}),
        ("boolean count", {"matched": True, "matched_symbols": ["a"]}),
        ("non-list names", {"matched": 1, "matched_symbols": "a"}),
        ("non-string name", {"matched": 2, "matched_symbols": ["a", 1]}),
        ("empty name", {"matched": 2, "matched_symbols": ["a", ""]}),
        ("blank name", {"matched": 2, "matched_symbols": ["a", " "]}),
        ("duplicate name", {"matched": 2, "matched_symbols": ["a", "a"]}),
        ("EXACT outside matched", {"matched": 1, "matched_symbols": ["r"]}),
        ("matched outside legacy set", {"matched": 2,
                                         "matched_symbols": ["a", "z"]}),
    ]
    for label, fields in invalid_matched:
        malformed = dict(legacy, **fields)
        for position in ("baseline", "current"):
            try:
                _ratchet_membership(
                    malformed if position == "baseline" else matched_was,
                    malformed if position == "current" else matched_was)
            except ValueError:
                rejected = True
            else:
                rejected = False
            check("%s rejects matched %s" % (position, label), rejected)
    check("legacy baseline accepts new current matched fields",
          _ratchet_membership(legacy, matched_was) == ([], []))

    # --- displacement decisions ------------------------------------------
    was = row(["a", "b"], ["a", "b"], ["a", "b"], [])
    regressed = row(["b"], ["a", "b"], ["a", "b"], ["a"])

    failures, allowed = ratchet_displacement(
        was, regressed, [], digest, {"a"})
    check("unexplained EXACT loss fails",
          any("EXACT loss a" in f for f in failures) and not allowed)

    failures, allowed = ratchet_displacement(
        was, regressed, [entry("a")], digest, {"a"})
    check("EXACT to REGALLOC with a matching entry passes",
          not failures and allowed == [("exact", "a")])

    bytewise = row(["b"], ["b"], ["b"], [])
    failures, _ = ratchet_displacement(
        was, bytewise, [entry("a", metric="both")], digest, set())
    check("EXACT to BYTES fails even with an entry",
          any("grade 0/1 lost: a" in f for f in failures))

    grade_lost = row(["a", "b"], ["a", "b"], ["a", "b"], [])
    was_c = row(["a", "b"], ["a", "b", "c"], ["a", "b"], [])
    failures, _ = ratchet_displacement(
        was_c, grade_lost, [entry("c")], digest, set())
    check("grade 0/1 loss fails even with an entry",
          any("grade 0/1 lost: c" in f for f in failures))

    failures, _ = ratchet_displacement(
        was, regressed,
        [entry("a", evidence="tools/ci/does-not-exist.json")], digest, {"a"})
    check("missing evidence fails", bool(failures))

    failures, _ = ratchet_displacement(
        was, regressed, [entry("a", phase="")], digest, {"a"})
    check("missing phase fails", bool(failures))

    failures, _ = ratchet_displacement(
        was, regressed, [entry("a", recovery="")], digest, {"a"})
    check("missing recovery fails", bool(failures))

    failures, _ = ratchet_displacement(
        was, regressed, [entry("a", body="0" * 64)], digest, {"a"})
    check("body hash mismatch fails",
          any("body hash mismatch" in f for f in failures))

    failures, _ = ratchet_displacement(
        row(["a"], ["a"], ["a"], []), row(["a"], ["a"], ["a"], []),
        [entry("z")], digest, set())
    check("stale ledger entry fails",
          any("stale ledger entry" in f for f in failures))

    selected_was = row(["a", "b"], ["a", "b"], ["a", "b"], [])
    selected_lost = row(["a", "b"], ["a", "b"], ["b"], [])
    failures, allowed = ratchet_displacement(
        selected_was, selected_lost,
        [entry("a", metric="selected", to="BYTES")], digest, set(),
        selected_digest=selected_digest)
    check("selected loss with an entry passes without the grade-1 rule",
          not failures and allowed == [("selected", "a")])

    failures, _ = ratchet_displacement(
        selected_was, selected_lost, [], digest, set(),
        selected_digest=selected_digest)
    check("selected loss without an entry fails",
          any("link-selected EXACT loss a" in f for f in failures))

    # A name with ONE definition has no independent phase-2 identity.
    single_was = row(["a"], ["a"], ["a"], [])
    single_lost = row([], ["a"], [], ["a"])
    failures, allowed = ratchet_displacement(
        single_was, single_lost, [entry("a", metric="exact")], digest, {"a"},
        selected_digest=selected_digest, multiply_defined=set())
    check("single-definition exact+selected loss displaced by one exact entry",
          not failures and ("exact", "a") in allowed)
    failures, _ = ratchet_displacement(
        single_was, single_lost, [], digest, {"a"},
        selected_digest=selected_digest, multiply_defined=set())
    check("single-definition exact loss still needs its entry",
          any("EXACT loss a" in f for f in failures)
          and not any("link-selected" in f for f in failures))
    failures, _ = ratchet_displacement(
        row(["a"], ["a"], ["a"], []), row(["a"], ["a"], [], ["a"]),
        [], digest, set(), selected_digest=selected_digest,
        multiply_defined={"a"})
    check("multiply-defined selected loss still needs its entry",
          any("link-selected EXACT loss a" in f for f in failures))

    failures, _ = ratchet_displacement(
        was, regressed, [entry("a", to="BYTES")], digest, {"a"})
    check("EXACT displacement must target REGALLOC", bool(failures))

    failures, _ = ratchet_displacement(
        was, regressed, [entry("a"), entry("a", metric="both")], digest,
        {"a"})
    check("ambiguous duplicate ledger entries fail", bool(failures))

    # --- cascade displacements (the per-TU emission-order escape) ----------
    # `a` leaves grade 0/1 and matched while `c` is gained, so the aggregate
    # floor HOLDS and a reviewed cascade entry may displace the loss.
    c_was = row(["a", "b"], ["a", "b"], ["a", "b"], [])
    c_now = row(["b", "c"], ["b", "c"], ["b", "c"], [])
    failures, allowed = ratchet_displacement(
        c_was, c_now, [cascade("a")], digest, set())
    check("cascade entry displaces a grade-0/1 loss when the floor holds",
          not failures and ("cascade", "a") in allowed)

    failures, allowed = ratchet_displacement(
        c_was, c_now,
        [cascade("a", frm="REGALLOC", to="NONMATCH")], digest, set())
    check("cascade from=REGALLOC accepted",
          not failures and ("cascade", "a") in allowed)

    failures, _ = ratchet_displacement(
        c_was, c_now, [cascade("a", upstream="")], digest, set())
    check("cascade entry without upstream fails", bool(failures))

    failures, _ = ratchet_displacement(
        c_was, c_now, [cascade("a", phase="")], digest, set())
    check("cascade entry without phase fails", bool(failures))

    failures, _ = ratchet_displacement(
        c_was, c_now, [cascade("a", body="0" * 64)], digest, set())
    check("cascade entry with a stale body hash fails",
          any("cascade body hash mismatch" in f for f in failures))

    failures, _ = ratchet_displacement(
        c_was, c_now, [], digest, set())
    check("grade-0/1 loss without any entry still fails",
          any("grade 0/1 lost: a" in f for f in failures))

    # Aggregate floor: the recorded EXACT count falls, so a cascade entry
    # cannot save it even though it pins the current body.
    agg_was = row(["a", "b", "c"], ["a", "b", "c"], ["a", "b", "c"], [])
    failures, _ = ratchet_displacement(
        agg_was, c_now, [cascade("a")], digest, set())
    check("cascade entry cannot hide an aggregate-floor drop",
          any("aggregate floor" in f for f in failures))

    failures, _ = ratchet_displacement(
        c_was, c_was, [cascade("a")], digest, set())
    check("stale cascade entry fails",
          any("stale ledger entry" in f for f in failures))

    # Structural validation of a cascade entry.
    check("well-formed cascade entry is valid",
          ledger_entry_problem(cascade("a")) is None)
    for label, mutate in (
            ("missing upstream", {"upstream": ""}),
            ("bad from", {"from": "BYTES"}),
            ("empty to", {"to": ""}),
            ("no body hash", {"body_sha256": "x"})):
        bad = dict(cascade("a"), **mutate)
        check("cascade entry rejects %s" % label,
              ledger_entry_problem(bad) is not None)

    # --- the selected pin must be the SELECTED body -----------------------
    # Worst body unchanged (digest), selected body changed (selected_digest
    # differs from the entry) MUST fail.  The old single-callback design
    # accepted this because it only ever hashed the worst twin.
    failures, allowed = ratchet_displacement(
        selected_was, selected_lost,
        [entry("a", metric="selected", to="BYTES",
               selected="0" * 64)], digest, set(),
        selected_digest=selected_digest)
    check("changed selected body with unchanged worst fails for selected",
          any("selected body hash mismatch" in f for f in failures)
          and not allowed)

    changed_selected = row(["a", "b"], ["a", "b"], ["b"], [])
    failures, allowed = ratchet_displacement(
        selected_was, changed_selected,
        [entry("a", metric="selected", to="BYTES")], digest, set(),
        selected_digest=lambda symbol: "0" * 64)
    check("unchanged worst cannot excuse a changed selected body",
          any("selected body hash mismatch" in f for f in failures)
          and not allowed)

    failures, allowed = ratchet_displacement(
        was, regressed,
        [entry("a", metric="both", body="0" * 64,
               selected=selected_digest("a"))], digest,
        {"a"}, selected_digest=selected_digest)
    check("changed worst body with unchanged selected fails for exact",
          any("body hash mismatch" in f for f in failures) and not allowed)

    failures, allowed = ratchet_displacement(
        was, regressed, [entry("a")], digest, {"a"},
        selected_digest=selected_digest)
    check("recomputed worst body still passes exact", not failures
          and allowed == [("exact", "a")])

    failures, allowed = ratchet_displacement(
        selected_was, selected_lost,
        [entry("a", metric="selected", to="BYTES")], digest, set(),
        selected_digest=selected_digest)
    check("recomputed selected body still passes selected", not failures
          and allowed == [("selected", "a")])

    failures, allowed = ratchet_displacement(
        was, regressed,
        [entry("a", metric="selected", to="BYTES")], digest, {"a"},
        selected_digest=selected_digest)
    check("selected-only entry never excuses an EXACT loss",
          any("no reviewed displacement entry (exact)" in f
              for f in failures) and not allowed)

    # `both` must carry both pins.  The structural validator is the authority
    # here; the decision calls it for every entry it actually uses.
    both = entry("a", metric="both")
    both["selected_body_sha256"] = selected_digest("a")
    check("both with both pins is structurally valid",
          ledger_entry_problem(both) is None)
    missing = entry("a", metric="both")
    del missing["body_sha256"]
    check("both without body_sha256 is rejected",
          "body_sha256" in (ledger_entry_problem(missing) or ""))
    missing = entry("a", metric="both")
    del missing["selected_body_sha256"]
    check("both without selected_body_sha256 is rejected",
          "selected_body_sha256" in (ledger_entry_problem(missing) or ""))
    check("selected-only entry does not need body_sha256",
          ledger_entry_problem(entry("a", metric="selected")) is None)

    # --- phase-2 set construction ----------------------------------------
    report = {"duplicates": [
        {"symbol": "b", "linked": {"grade": "EXACT"}},
        {"symbol": "a", "linked": {"grade": "REGALLOC"}},
        {"symbol": "c"},
    ]}
    check("selected set adds a linked-EXACT name and removes a non-EXACT one",
          selected_exact_set(["a", "c"], report) == {"b", "c"})

    bad = sum(not ok for _, ok in checks)
    for label, ok in checks:
        print("  %s  %s" % ("ok  " if ok else "FAIL", label))
    print("\n  %d case(s), %d failure(s)" % (len(checks), bad))
    return 1 if bad else 0


LINK_SELECTED_SCRIPTS = ("recoverorder.py", "partiallink.sh",
                         "partialcmp.py", "linkedcopies.py")


def _link_selected_paths(manifest, linked):
    """Default to the artifacts `make partial-link` writes beside TC_OUT."""
    build = os.path.dirname(os.path.abspath(OURS))
    return (manifest or os.path.join(build, "tc_repro", "tc_link_manifest.txt"),
            linked or os.path.join(build, "partial", "dsplibs.o"))


def _link_selected_present(manifest, linked):
    """Are the recovered-order artifacts usable?  No message, no exit."""
    manifest, linked = _link_selected_paths(manifest, linked)
    if any(not os.path.isfile(os.path.join(HERE, name))
           for name in LINK_SELECTED_SCRIPTS):
        return False
    return all(os.path.isfile(path) and os.path.getsize(path) > 0
               for path in (manifest, linked))


def _link_selected_audit(manifest, linked):
    """Audit the supplied link once; the caller decides whether to print it."""
    manifest, linked = _link_selected_inputs(manifest, linked)
    #
    # Reuse linkedcopies.audit: it is the established reader of the supplied
    # link, the ordered manifest and the conservative policy.  Imported late
    # because linkedcopies imports this module.
    #
    import linkedcopies
    try:
        return linkedcopies.audit(BLOB, manifest, linked)
    except (OSError, ValueError) as error:
        sys.exit("byteident.py --link-selected: cannot read the recovered-order\n"
                 "  inputs: %s\n"
                 "  Run `make partial-link`.  Refusing to report a clean zero."
                 % error)


def _link_selected_inputs(manifest, linked):
    """Refuse early when the recovered-order machinery is not there."""
    manifest, linked = _link_selected_paths(manifest, linked)
    missing = [name for name in LINK_SELECTED_SCRIPTS
               if not os.path.isfile(os.path.join(HERE, name))]
    if missing:
        sys.exit(
            "byteident.py --link-selected: recovered-order machinery is NOT\n"
            "  available: missing tools/toolchain/%s.\n"
            "  Refusing to report a link-selected view rather than a clean\n"
            "  zero." % ", ".join(missing))
    for path, what in ((manifest, "recovered-order manifest"),
                       (linked, "partial-link artifact")):
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            sys.exit(
                "byteident.py --link-selected: %s is missing or empty:\n"
                "    %s\n"
                "  Run `make partial-link` (needs tc-repro, attribution and\n"
                "  the binutils 2.15 image), or pass --link-manifest/--linked.\n"
                "  Refusing to report a link-selected view rather than a clean\n"
                "  zero." % (what, path))
    return manifest, linked


def link_selected_report(manifest, linked, out=None, report=None):
    """Print the body the recovered-order partial link keeps, beside the worst.

    DIAGNOSTIC ONLY.  This consumes the artifacts the existing
    `recoverorder.py` + `partiallink.sh` path writes; it does not derive a
    second link order, and it never touches the census, buckets, ratchet or
    exit status.  The report goes to stderr so the default census on stdout is
    byte-for-byte unchanged whether or not the flag is present.

    `report` is the audit when the caller already made it (`--summary`,
    `--ratchet` and `--link-selected` share one): the same run must never
    audit twice.
    """
    out = out or sys.stderr
    manifest, linked = _link_selected_inputs(manifest, linked)
    if report is None:
        report = _link_selected_audit(manifest, linked)
    import linkedcopies
    rows = report["duplicates"]
    examined = len(rows)
    records = sum(len(row["copies"]) for row in rows)
    resolved = [row for row in rows
                if "linked" in row and
                len(row["linked_definition_records"]) == 1 and
                row["linked"]["raw"] != "NODATA"]
    if examined and not resolved:
        sys.exit("byteident.py --link-selected: the supplied link resolves NONE\n"
                 "  of the %d multiply-defined name(s).  That is not a clean\n"
                 "  result; the artifact and manifest do not agree."
                 % examined)
    disagree = [row for row in rows
                if len({copy["raw"] for copy in row["copies"]}) > 1]
    order = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(manifest))), "partial", "link-order.json")
    provenance = ""
    if os.path.isfile(order):
        try:
            meta = json.load(open(order))
            provenance = ("; %d ordering candidate(s), %d retained by source "
                          "order" % (meta["anchored"], meta["unanchored"]))
        except (OSError, ValueError, KeyError):
            provenance = "; order report unreadable"
    print("\n  link-selected view -- recovered-order partial link (diagnostic "
          "only;", file=out)
    print("  census, buckets and exit status are unchanged)", file=out)
    print("    order       : %s (%d input(s)%s)"
          % (manifest, report["summary"]["input_objects"], provenance), file=out)
    print("    linked      : %s  sha256 %s"
          % (linked, linkedcopies.digest(linked)), file=out)
    print("    denominator : %d multiply-defined name(s), %d definition "
          "record(s);" % (examined, records), file=out)
    print("                  %d link-resolved, %d unresolved"
          % (len(resolved), examined - len(resolved)), file=out)
    print("    disagreements: %d name(s) whose copies get different verdicts"
          % len(disagree), file=out)
    if disagree:
        print("    %-11s %-11s %s" % ("worst-copy", "selected", "symbol"),
              file=out)
        for row in disagree:
            worst = row.get("conservative_grade", "-")
            selected = (row["linked"]["grade"] if "linked" in row
                        else "UNRESOLVED")
            worst_obj = os.path.basename(row.get("conservative_object", ""))
            detail = ""
            for copy in row["copies"]:
                if copy.get("object") == row.get("conservative_object"):
                    detail = "raw %s, %d byte(s)" % (copy["raw"],
                                                     copy["delta"])
            if worst_obj:
                detail = "%s; %s" % (worst_obj, detail) if detail else worst_obj
            print("    %-11s %-11s %s%s"
                  % (worst, selected, row["symbol"],
                     "  [worst: %s]" % detail if detail else ""),
                  file=out)
    matched = sum(bool(row["linked_body_matching_inputs"]) for row in resolved)
    print("    selected linked bodies matching an input copy: %d/%d"
          % (matched, len(resolved)), file=out)
    return report


def byte_extent(raw, declared):
    """A refused body still has a declared symbol extent, not measured bytes."""
    return declared if raw is None else len(raw)


def function_fidelity(symbol, scored, candidate_sizes, read_insns, verdict_label):
    """Diagnostic run over every defining copy; grading is unchanged."""
    import fidelity
    records = []
    for (diagnostic, _), obj in scored:
        row = {"fidelity": fidelity.category(verdict_label),
               "diagnostic": diagnostic, "object": os.path.basename(obj),
               "defining_copies": len(scored),
               "reference_bytes": candidate_sizes[None],
               "candidate_bytes": candidate_sizes[obj],
               "byte_delta": candidate_sizes[obj] - candidate_sizes[None]}
        try:
            if diagnostic == "NODATA":
                raise ValueError("missing or rejected function body; byte diagnostics use declared extent")
            reference = read_insns(BLOB, symbol)
            candidate = reference if diagnostic == "EXACT" else read_insns(obj, symbol)
            row["instructions"] = fidelity.measure(reference, candidate, _padding)
        except ValueError as error:
            row.update(instructions=None, run_unavailable=str(error))
        records.append(row)
    return fidelity.conservative(records)


def print_summary(now, link_available, displaced):
    """One diagnostic line per owner-approved phase.  Opt-in, stdout."""
    print("\nphase summary (diagnostic)")
    print("  functions right   : EXACT + REGALLOC   %d / %d"
          % (now["exact"] + now["regalloc"], now["compared"]))
    print("  legacy protected  : per-TU grade 0 or 1   %d / %d"
          % (now["grade01"], now["compared"]))
    if link_available:
        print("  right place       : link-selected EXACT   %d"
              % now["selected_exact"])
    else:
        print("  right place       : link-selected EXACT : unavailable "
              "(run make partial-link)")
    print("  per-TU bytes      : EXACT                 %d" % now["exact"])
    print("  displaced         : %d reviewed in tools/ci/displaced.json"
          % len(displaced))
    print("  end target        : make partial-compare-exact (not yet reached)")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-exact", action="store_true")
    ap.add_argument("--comdat", action="store_true",
                    help="list symbols whose defining objects disagree")
    ap.add_argument("--link-selected", action="store_true",
                    help="report the body the recovered-order partial link keeps, "
                         "beside the worst-copy verdict (diagnostic only; report "
                         "on stderr, census unchanged)")
    ap.add_argument("--summary", action="store_true",
                    help="print one diagnostic line per phase (functions right, "
                         "right place, end target) on stdout")
    ap.add_argument("--link-manifest", metavar="PATH",
                    help="ordered manifest from recoverorder.py (default: "
                         "<build>/tc_repro/tc_link_manifest.txt)")
    ap.add_argument("--linked", metavar="PATH",
                    help="partial-link artifact (default: <build>/partial/dsplibs.o)")
    ap.add_argument("--near", type=int, metavar="N", default=0,
                    help="list N NONMATCH functions by longest contiguous "
                         "instruction run / reference, padding stripped")
    ap.add_argument("--why", metavar="SYMBOL",
                    help="print the row alpha_equal rejects SYMBOL on")
    ap.add_argument("--self-test", action="store_true",
                    help="prove alpha_equal and relocation resolution accept and REJECT")
    ap.add_argument("--ratchet-self-test", action="store_true",
                    help="prove the three-phase ratchet accepts and REJECTS "
                         "every rule, purely")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--ratchet", action="store_true",
                    help="fail if any previously grade-0 EXACT symbol regresses")
    ap.add_argument("--update", action="store_true",
                    help="record the current exact-symbol set as the new floor")
    ap.add_argument("--json-out", metavar="PATH",
                    help="write counts, per-function fidelity, instruction runs "
                         "and byte diagnostics as JSON (legacy keys retained)")
    a = ap.parse_args()

    if a.self_test:
        return self_test()
    if a.ratchet_self_test:
        return ratchet_self_test()

    # Proof inputs are independent of the optional selected-body report.
    # Bind before --why too: it calls body() and needs the same callee context
    # as the census. Explicit missing inputs must not fall back silently.
    global LINK_RESOLUTION
    LINK_RESOLUTION = None
    if a.link_manifest == "" or a.linked == "":
        ap.error("--link-manifest and --linked require non-empty paths")
    if a.link_selected or a.link_manifest is not None or a.linked is not None:
        manifest, linked = _link_selected_inputs(a.link_manifest, a.linked)
        LINK_RESOLUTION = (linked, manifest)

    if a.why:
        import fidelity
        k = a.why
        _objects = sorted(glob.glob(os.path.join(OURS, "*.o")))
        _nm_sizes(_objects)
        definitions = [(obj, sizes(obj)) for obj in _objects]
        definitions = [(obj, declared[k]) for obj, declared in definitions if k in declared]
        blob = sizes(BLOB)
        if not definitions:
            sys.exit("byteident.py: %s is not defined by any object in %s" % (k, OURS))
        if k not in blob:
            sys.exit("byteident.py: the blob does not define %s" % k)
        reference_body, reference_relocs = body(BLOB, k)
        print("  %s: %d defining copies; every copy shown" % (k, len(definitions)))
        records = []
        for obj, declared in definitions:
            own, own_relocs = body(obj, k)
            verdict_label, differences = verdict(reference_body, reference_relocs, own, own_relocs)
            why = None
            if verdict_label not in ("EXACT", "UNRESOLVED", "NODATA", "RELOC"):
                why = alpha_why(insns(BLOB, k), insns(obj, k))
                if why is None:
                    verdict_label = "REGALLOC"
            scored = [((verdict_label, differences), obj)]
            row = function_fidelity(k, scored,
                    {None: byte_extent(reference_body, blob[k]), obj: byte_extent(own, declared)},
                    insns, verdict_label)
            records.append(row)
            print("  %s: fidelity %s" % (obj, row["fidelity"]))
            print("    byte diagnostic: reference %d, candidate %d, delta %+d" %
                  (row["reference_bytes"], row["candidate_bytes"], row["byte_delta"]))
            if row["instructions"] is None:
                print("    instruction run unavailable: %s" % row["run_unavailable"])
            else:
                run = row["instructions"]
                print("    longest contiguous instruction run: %d / %d (%.1f%% of reference); candidate %d instructions" %
                      (run["longest_run"], run["reference_instructions"], run["reference_percent"],
                       run["candidate_instructions"]))
            if why is not None:
                print("    register-renaming rejection: %s" % why)
        worst = fidelity.conservative(records)
        run = worst["instructions"]
        print("  Conservative run across %d copies: %s" %
              (len(records), "unavailable" if run is None else "%d / %d (%.1f%%)" %
               (run["longest_run"], run["reference_instructions"], run["reference_percent"])))
        return 0

    blob = sizes(BLOB)
    if not blob:
        sys.exit("byteident.py: NO SYMBOLS read from the blob at %s.\n"
                 "  Every count below would be computed against NOTHING and\n"
                 "  would render as a clean zero.  From a worktree, BLOB must\n"
                 "  be explicit.  Findings F2400, F2401." % BLOB)
    #
    # A COMDAT SYMBOL IS DEFINED BY EVERY TU THAT INSTANTIATES IT, and this
    # used to `setdefault` over a sorted glob -- scoring whichever copy the
    # filesystem named first and silently ignoring the rest.  **34 symbols are
    # multiply defined and 4 of them get DIFFERENT verdicts depending on which
    # copy is read**, so the grade was decided by glob order (F8146).
    #
    # Every defining object is scored and the WORST verdict wins.  The blob has
    # one copy because the linker picked one; we cannot know which, so claiming
    # the best would be claiming the luckiest.  `--comdat` lists the ones that
    # disagree.
    #
    ours = {}
    allobjs = {}
    _objects = sorted(glob.glob(os.path.join(OURS, "*.o")))
    _nm_sizes(_objects)
    for o in _objects:
        for k, v in sizes(o).items():
            ours.setdefault(k, o)
            allobjs.setdefault(k, []).append(o)
    if not ours:
        sys.exit("byteident.py: no objects in %s -- run "
                 "`make tc` first." % OURS)
    stale_src, stale_obj = _staleness()
    if stale_src:
        sys.exit(
            "byteident.py: %s IS STALE and every number below would be a\n"
            "  measurement of a tree that no longer exists.\n\n"
            "    newest source : %s\n"
            "    newest object : %s\n\n"
            "  `make phase` does NOT build %s -- it is written only by\n"
            "  tools/toolchain/period.mk, so a merge that changes src/ leaves\n"
            "  these objects behind without touching anything the gate reads.\n"
            "  This reported pre-merge grades as current once already.\n\n"
            "  Run:  make tc"
            % (OURS, stale_src, stale_obj, OURS))

    common = sorted(k for k in ours if k in blob)
    if not common:
        sys.exit("byteident.py: blob and %s share NO symbols; the denominator "
                 "is zero, which is not a score." % OURS)

    buckets = {"EXACT": [], "UNRESOLVED": [], "REGALLOC": [], "RELOC": [],
               "BYTES": [], "SIZE": [], "NODATA": []}
    #
    # Worst-first, so `max` over this key picks the copy furthest from exact.
    #
    RANK = {"EXACT": 0, "UNRESOLVED": 1, "REGALLOC": 2, "RELOC": 3,
            "BYTES": 4, "SIZE": 5, "NODATA": 6}
    import fidelity
    instruction_cache = {}

    def read_insns(path, symbol):
        key = (path, symbol)
        if key not in instruction_cache:
            instruction_cache[key] = insns(path, symbol)
        return instruction_cache[key]

    functions = {}
    comdat_split = []
    for k in common:
        ab, ar = body(BLOB, k)
        objs = allobjs.get(k, [ours[k]])
        scored = []
        candidate_sizes = {None: byte_extent(ab, blob[k])}
        for o in objs:
            bb2, br2 = body(o, k)
            candidate_sizes[o] = byte_extent(bb2, sizes(o).get(k, 0)) if bb2 is None else len(bb2)
            scored.append((verdict(ab, ar, bb2, br2), o))
        if len({s[0][0] for s in scored}) > 1:
            comdat_split.append((k, sorted({s[0][0] for s in scored})))
        (v, n), worst_obj = max(scored, key=lambda s: RANK.get(s[0][0], 9))
        ours[k] = worst_obj
        #
        # GRADE 1 IS CHECKED ONLY WHERE GRADE 0 FAILED.  A byte-identical
        # function is trivially alpha-equal and asking again costs two
        # disassemblies for no information.
        #
        #
        # RELOC IS NOT A CANDIDATE FOR GRADE 1.  A differing relocation target
        # means the function calls or reads something else, which no amount of
        # register renaming makes equivalent; letting `alpha_equal` overrule it
        # promoted two destructors that call a different symbol.
        #
        if v not in ("EXACT", "UNRESOLVED", "NODATA", "RELOC"):
            if alpha_equal(read_insns(BLOB, k), read_insns(ours[k], k)):
                v, n = "REGALLOC", 0
        buckets[v].append((n, blob[k], k))
        functions[k] = function_fidelity(k, scored, candidate_sizes, read_insns, v)

    n = len(common)
    print("  blob    : %s" % BLOB)
    print("  ours    : %s\n" % OURS)
    print("Positional byte identity over %d symbol(s) both define.\n" % n)
    ex = len(buckets["EXACT"])
    un = len(buckets["UNRESOLVED"])
    ra = len(buckets["REGALLOC"])
    if comdat_split:
        print("  NOTE: %d COMDAT symbol(s) get different verdicts from different\n"
              "        defining objects; the WORST is scored.  --comdat lists them."
              % len(comdat_split))
    if a.comdat:
        print("\n  COMDAT symbols whose defining objects DISAGREE:\n")
        for k, vs in sorted(comdat_split):
            print("    %-14s %s" % ("/".join(vs), k))
            for o in sorted(allobjs.get(k, [])):
                ab2, ar2 = body(BLOB, k)
                bb2, br2 = body(o, k)
                vv, nn = verdict(ab2, ar2, bb2, br2)
                print("        %-11s %5d  %s" % (vv, nn, os.path.basename(o)))
        print("\n  The blob has ONE copy because the linker picked one, and we\n"
              "  cannot know which.  Scoring the best would be scoring the\n"
              "  luckiest, so the worst is scored (F8146).")
    link_report = None
    if a.link_selected:
        # ONE AUDIT PER RUN: `--link-selected`, `--summary` and `--ratchet`
        # all read the same report, so the partial link is never audited twice.
        link_report = _link_selected_audit(a.link_manifest, a.linked)
        link_selected_report(a.link_manifest, a.linked, report=link_report)
    elif (a.summary or a.ratchet or a.update) and _link_selected_present(
            a.link_manifest, a.linked):
        link_report = _link_selected_audit(a.link_manifest, a.linked)
    if (a.update or a.ratchet) and link_report is None:
        sys.exit(
            "byteident.py: --update/--ratchet need the link-selected metric "
            "so the\n  three-phase floor is complete, and the partial-link "
            "artifacts are absent.\n  Run `make partial-link` (needs tc-repro, "
            "attribution and the binutils\n  2.15 image), or pass "
            "--link-manifest/--linked.\n  Refusing to ratchet a metric that "
            "cannot report its phase-2 denominator.")
    nonmatch = sum(len(buckets[name]) for name in ("BYTES", "SIZE", "RELOC"))
    print("  EXACT      same bytes and relocation targets : %4d  (%.1f%%)" % (ex, 100.0 * ex / n))
    print("  REGALLOC   instruction/operand renaming proof: %4d  (%.1f%%)" % (ra, 100.0 * ra / n))
    print("  Matched    EXACT + REGALLOC                  : %4d / %d (%.1f%%)" %
          (ex + ra, n, 100.0 * (ex + ra) / n))
    print("  NONMATCH   function does not match           : %4d" % nonmatch)
    print("  UNRESOLVED relocation evidence incomplete    : %4d" % un)
    print("  NODATA     could not be disassembled         : %4d" % len(buckets["NODATA"]))
    runs = fidelity.summary(functions)
    print("  Instruction runs measured: %d / %d functions; %d unavailable" %
          (runs["measured_functions"], n, runs["unavailable_functions"]))
    print("  Runs abstract GP register identities and local layout; widths, conditions,")
    print("  constants and canonical relocation targets remain. Diagnostic, not a proof.")

    exact_bytes = sum(blob[k] for _, _, k in buckets["EXACT"])
    compared_bytes = sum(blob[k] for k in common)
    if exact_bytes > compared_bytes:
        raise AssertionError("exact reference bytes exceed compared reference bytes")
    exact_symbols = sorted(k for _, _, k in buckets["EXACT"])
    matched_symbols = sorted(k for bucket in ("EXACT", "REGALLOC")
                             for _, _, k in buckets[bucket])
    grade01_symbols = sorted(
        k for bucket in ("EXACT", "UNRESOLVED", "REGALLOC")
        for _, _, k in buckets[bucket])
    selected = (None if link_report is None
                else selected_exact_set(exact_symbols, link_report))
    now = {"exact": ex, "regalloc": ra, "compared": n,
           "reference_functions": len(blob),
           "exact_bytes": exact_bytes, "compared_bytes": compared_bytes,
           "unresolved": len(buckets["UNRESOLVED"]),
           "reloc": len(buckets["RELOC"]),
           "bytes": len(buckets["BYTES"]),
           "size": len(buckets["SIZE"]),
           "nodata": len(buckets["NODATA"]),
           "nonmatch": nonmatch,
           "function_fidelity": functions,
           "instruction_runs": runs,
           "grade01": len(grade01_symbols),
           "matched": len(matched_symbols),
           "selected_exact": None if selected is None else len(selected),
           RATCHET_EXACT_SYMBOLS: exact_symbols,
           RATCHET_MATCHED_SYMBOLS: matched_symbols,
           RATCHET_GRADE01_SYMBOLS: grade01_symbols,
           RATCHET_SELECTED_EXACT_SYMBOLS: (None if selected is None
                                            else sorted(selected))}
    displaced = None
    if a.summary or a.ratchet:
        try:
            displaced = load_displaced()
        except ValueError as error:
            sys.exit("byteident.py: %s" % error)
    if a.summary:
        print_summary(now, link_report is not None, displaced)
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump(now, f, indent=2, sort_keys=True)
            f.write("\n")
    if a.update:
        with open(RATCHET, "w") as f:
            json.dump(now, f, indent=2, sort_keys=True)
            f.write("\n")
        print("\nratchet updated: %d exact symbol(s), %d matched, %d legacy protected, "
              "%d link-selected exact; %d compared, %d regalloc"
              % (now["exact"], now["matched"], now["grade01"], now["selected_exact"],
                 now["compared"], now["regalloc"]))
        return 0
    if a.ratchet:
        try:
            was = json.load(open(RATCHET))
        except (OSError, ValueError):
            sys.exit("no %s -- run with --update to set the floor" % RATCHET)
        try:
            lost, gained_symbols = _ratchet_membership(was, now)
        except ValueError as e:
            sys.exit("byteident.py: invalid ratchet baseline %s: %s"
                     % (RATCHET, e))
        # THE SELECTED PIN COMES FROM THE SAME AUDIT the census used, and is
        # available only because --ratchet refused above without the link
        # artifacts.  It hashes the input copy linkedcopies proves matches
        # the linked body, not the worst per-TU twin.
        manifest_path, _ = _link_selected_paths(a.link_manifest, a.linked)
        selected_body = _selected_body_digest(
            link_report, os.path.dirname(os.path.abspath(manifest_path)))
        failures, allowed = ratchet_displacement(
            was, now, displaced,
            lambda symbol: _current_body_digest(ours, symbol),
            set(k for _, _, k in buckets["REGALLOC"]),
            selected_digest=selected_body,
            multiply_defined={row.get("symbol") for row in
                              link_report.get("duplicates", [])
                              if isinstance(row, dict)})
        if failures:
            print("\nRATCHET FAILED -- a banked symbol left the three-phase "
                  "floor and the\nevidence does not justify it.  `make period` "
                  "proves BEHAVIOUR, not CODE\nGENERATION, so it cannot see this.")
            print("    exact %d -> %d, legacy protected %d -> %d, "
                  "link-selected exact %d -> %d"
                  % (was["exact"], now["exact"], was["grade01"],
                     now["grade01"], was["selected_exact"],
                     now["selected_exact"]))
            print("\n  Failure(s):")
            for failure in failures:
                print("    %s" % failure)
            print("\n  A matched or grade-0/1 loss is ALWAYS a failure: the function "
                  "itself got worse and\n  no entry can excuse it.  An EXACT or "
                  "link-selected-EXACT loss may only be\n  displaced by a "
                  "reviewed entry in tools/ci/displaced.json whose body hash\n"
                  "  still describes the current head body.  A stale entry "
                  "must be removed;\n  never re-bless a floor to silence a "
                  "regression.")
            return 1
        if allowed:
            print("\n  reviewed displacement(s) -- these losses are evidence-"
                  "pinned, not silently\n  re-blessed:")
            for metric, symbol in allowed:
                print("    %-9s %s" % (metric, symbol))
        if lost:
            print("\n  note: %d per-TU EXACT symbol(s) left the bucket; every "
                  "one is listed above as\n  a reviewed displacement.  A new "
                  "EXACT gain still counts as progress."
                  % len(lost))
        if now["regalloc"] < was["regalloc"]:
            print("\n  note: regalloc %d -> %d.  A FALL IS AMBIGUOUS -- a symbol"
                  "\n  leaves that bucket both by GRADUATING to exact and by"
                  "\n  ceasing to match at all.  exact went %d -> %d over the"
                  "\n  same period; a fall in regalloc alongside a rise in exact"
                  "\n  is progress, not regression."
                  % (was["regalloc"], now["regalloc"], was["exact"], now["exact"]))
        gained = (bool(gained_symbols) or now["regalloc"] > was["regalloc"] or
                  now["grade01"] > was["grade01"] or
                  now["selected_exact"] > was["selected_exact"])
        print("\nratchet OK%s" % ("" if not gained else
              " (exact %d -> %d, legacy protected %d -> %d, link-selected exact "
              "%d -> %d, regalloc %d -> %d)"
              % (was["exact"], now["exact"], was["grade01"], now["grade01"],
                 was["selected_exact"], now["selected_exact"],
                 was["regalloc"], now["regalloc"])))

    if a.list_exact:
        print("\nEXACT:")
        for _, sz, k in sorted(buckets["EXACT"], key=lambda r: -r[1]):
            print("  %6d  %s" % (sz, k))
        return 0

    fidelity.print_rows(functions, a.near or a.limit)

    return 0



# ---------------------------------------------------------------------------
# Batched symbol sizes.  `sizes()` used to spawn `nm` once per object, which
# made a single `--why <symbol>` lookup pay for all ~300 objects in TC_OUT
# (13 s of a 13.5 s run, measured F12197).  One `nm` invocation serves them
# all; the per-file fallback keeps the old behaviour (and the old failure
# mode) for any path the batched parse did not yield.
# ---------------------------------------------------------------------------

_SIZES = {}


def _nm_rows(text, key, into):
    """Parse `nm --size-sort -S` text into into[key][name] = size."""
    d = into.setdefault(key, {})
    for line in text.splitlines():
        p = line.split()
        if len(p) == 4 and p[2] in "TtWw":
            d[p[3]] = int(p[1], 16)


def _nm_sizes(paths):
    """{path: {name: size}} for `paths`, memoised, in one `nm` spawn."""
    todo = [p for p in paths if p not in _SIZES]
    if todo:
        text = subprocess.run(["nm", "--size-sort", "-S"] + todo,
                              capture_output=True, text=True).stdout
        if len(todo) == 1:
            # nm prints no header for a single file.
            _nm_rows(text, todo[0], _SIZES)
        else:
            cur = None
            for line in text.splitlines():
                s = line.strip()
                if not s:
                    continue
                fields = s.split()
                if len(fields) == 1 and s.endswith(":"):
                    cur = s[:-1]
                    continue
                if len(fields) == 4 and fields[2] in "TtWw" and cur is not None:
                    _SIZES.setdefault(cur, {})[fields[3]] = int(fields[1], 16)
    # Any path the batch did not yield is read ALONE, exactly as before: a
    # failed batch must never become a silent zero.
    for p in paths:
        if p not in _SIZES:
            text = subprocess.run(["nm", "--size-sort", "-S", p],
                                  capture_output=True, text=True).stdout
            _nm_rows(text, p, _SIZES)
    return {p: _SIZES[p] for p in paths}



if __name__ == "__main__":
    sys.exit(main())
