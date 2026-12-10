#!/usr/bin/env python3
"""Mine the reference corpus for the idioms our failing bodies are missing.

`ref/slmodemd/dsplibs.o` is a corpus of (assembly) -> (the original source that
produced it).  For a symbol already EXACT we KNOW the source and the bytes
agree, so every instruction window in it is a SOLVED idiom.  When a NONMATCH
body lacks a window, the cheapest way to learn that idiom is not to re-derive
it from the compiler source -- it is to find an EXACT symbol that already
contains it and go read that function's source.

Windows are keyed with the project's own canonicaliser (`fidelity.canonical`,
which keeps opcode/width/immediate/displacement and strips register identity),
so "the same idiom" means the same emitted SHAPE.

Modes
-----
  whoelse.py <census.json> <symbol> [K]
      One failing symbol: the reference windows with fewer copies in our build,
      and the EXACT symbols that contain them (ranked -- go read their source).

  whoelse.py <census.json> --rank [K] [--min-have N] [--top N]
      Corpus-wide catalogue: every missing window ranked by (#NON-EXACT bodies
      that lack it, #EXACT symbols that contain it).  The head of this list is
      the highest-value unresolved idiom in the corpus, by frequency.

Caches: the blob index (keyed by the blob's size+mtime) and each candidate
object's parsed disassembly (keyed by that file's size+mtime), so repeated runs
are cheap.
"""
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "toolchain"))

BLOB = os.environ.get("BLOB", "ref/slmodemd/dsplibs.o")
IDX_CACHE = "/tmp/opencode/whoelse-index.json"
INSN = re.compile(r"^\s*([0-9a-f]+):\t([0-9a-f]{2}(?: [0-9a-f]{2})*)\s*\t(.*)$")
FUNC = re.compile(r"^[0-9a-f]{8} <([^>]+)>:$")

_FILE_CACHE = {}


def functions(path):
    """{symbol: [canonical_row, ...]} for one object, memoised per file."""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key in _FILE_CACHE:
        return _FILE_CACHE[key]
    import fidelity
    out = subprocess.run(["objdump", "-d", path], capture_output=True,
                         text=True, check=True).stdout
    fns, cur, name = {}, None, None
    for line in out.splitlines():
        m = FUNC.match(line)
        if m:
            if name is not None:
                fns[name] = cur
            name, cur = m.group(1), []
            continue
        if cur is None:
            continue
        m = INSN.match(line)
        if m:
            text = m.group(3).strip()
            text = re.sub(r"^([a-z][a-z0-9.]*)\s*", r"\1 ", text, count=1)
            parts = text.split(None, 1)
            mnem, ops = parts[0], (parts[1] if len(parts) > 1 else "")
            import byteident as _B
            if _B._padding(mnem, ops):
                continue          # alignment nops are not idioms
            cur.append(fidelity.canonical((mnem, ops)))
    if name is not None:
        fns[name] = cur
    _FILE_CACHE[key] = fns
    return fns


def _row(r):
    """One canonical row, with the BRANCH TARGET normalised away.

    `fidelity.canonical` keeps branch targets (function-relative offsets and
    symbol names), which makes a window unique to the function that contains
    it.  Across functions only the SHAPE is comparable, so a jump's operand
    becomes `<T>`; a `call` keeps its callee (that is a real idiom -- the same
    helper is called in many functions) and drops only the +offset.
    """
    if isinstance(r, str):
        parts = r.split(None, 1)
        m, o = parts[0], (parts[1] if len(parts) > 1 else "")
    else:
        m = str(r[0]) if len(r) > 0 else ""
        o = str(r[1]) if len(r) > 1 else ""
    if re.match(r"^j[a-z]+$", m):
        o = "<T>"
    elif m.startswith("call"):
        o = re.sub(r"\+0x[0-9a-f]+", "", o)
    return m + " " + o


def windows(rows, k):
    rows = [_row(r) for r in rows]
    return [" | ".join(rows[i:i + k]) for i in range(len(rows) - k + 1)]


def load_index(k, symbols):
    """{window: [symbol]} over the named blob symbols at width k."""
    st = os.stat(BLOB)
    key = "%s:%d:%d:%d" % (os.path.abspath(BLOB), st.st_size,
                           int(st.st_mtime_ns), k)
    if os.path.exists(IDX_CACHE):
        try:
            blob = json.load(open(IDX_CACHE))
            if blob.get("key") == key:
                return {w: set(v) for w, v in blob["index"].items()}
        except (ValueError, KeyError):
            pass
    fns = functions(BLOB)
    index = defaultdict(set)
    for sym in symbols:
        rows = fns.get(sym)
        if not rows:
            continue
        for w in windows(rows, k):
            index[w].add(sym)
    json.dump({"key": key, "index": {w: sorted(v) for w, v in index.items()}},
              open(IDX_CACHE, "w"))
    return dict(index)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    census = json.load(open(sys.argv[1]))
    args = sys.argv[2:]
    rank = "--rank" in args
    args = [a for a in args if a != "--rank"]

    def take(flag, default):
        if flag in args:
            i = args.index(flag)
            v = int(args[i + 1])
            del args[i:i + 2]
            return v
        return default

    min_have = take("--min-have", 1)
    top = take("--top", 60)
    k = int(args[-1]) if args and args[-1].isdigit() else 4
    if args and args[-1].isdigit():
        args = args[:-1]

    fid = census["function_fidelity"]
    exact = [s for s in fid if fid[s]["fidelity"] == "EXACT"]
    fns = functions(BLOB)
    index = load_index(k, [s for s in fid if s in fns])

    def our_rows(sym, info):
        obj = os.path.join(census.get("TC_OUT", "build/tc_out"), info["object"])
        if not os.path.exists(obj):
            return None
        return functions(obj).get(sym)

    if rank:
        missing_of = defaultdict(int)
        for sym, info in fid.items():
            if info["fidelity"] == "EXACT" or sym not in fns:
                continue
            ours = our_rows(sym, info)
            if ours is None:
                continue
            ours_c = Counter(windows(ours, k))
            refc = Counter(windows(fns[sym], k))
            for w in refc:
                if ours_c[w] < refc[w]:
                    missing_of[w] += 1
        rows = [(n, len([s for s in index.get(w, ())
                         if fid.get(s, {}).get("fidelity") == "EXACT"]), w)
                for w, n in missing_of.items()]
        rows = [r for r in rows if r[1] >= min_have]
        rows.sort(key=lambda r: (-r[0], -r[1]))
        print(f"k={k}  idioms missing from non-EXACT bodies, ranked by "
              f"(#bodies lacking, #EXACT symbols containing)  [min-have={min_have}]")
        print(f"{'lack':>5} {'have':>5}  window")
        for n, h, w in rows[:top]:
            print(f"{n:>5} {h:>5}  {w}")
        print(f"\n-- {len(rows)} idioms qualifying; {len(missing_of)} distinct "
              f"windows missing somewhere")
        return 0

    if not args:
        print(__doc__)
        return 2
    sym = args[0]
    info = fid.get(sym)
    if info is None:
        sys.exit(f"whoelse: {sym} is not in the census")
    if sym not in fns:
        sys.exit(f"whoelse: {sym} is not a function in the blob")
    ours = our_rows(sym, info)
    if ours is None:
        sys.exit(f"whoelse: no object {info['object']} in TC_OUT")
    refc, ours_c = Counter(windows(fns[sym], k)), Counter(windows(ours, k))
    miss = [w for w in refc if ours_c[w] < refc[w]]

    print(f"{sym}: {info['fidelity']} delta {info['byte_delta']:+d} "
          f"({info['object']})  k={k}")
    print(f"  {len(refc)} reference windows; {len(miss)} have fewer copies in ours\n")
    tally = Counter()
    for w in miss:
        for s in index.get(w, ()):
            if s != sym and fid.get(s, {}).get("fidelity") == "EXACT":
                tally[s] += 1
    print("  EXACT symbols sharing those windows (read their source):")
    for s, n in tally.most_common(12):
        print(f"    {n:>4}  {s}")
    if not tally:
        print("    (none -- these windows are unique to this function)")
    print(f"\n  the missing windows themselves (rarest first, {min(20, len(miss))} of {len(miss)}):")
    for w in sorted(miss, key=lambda w: len(index.get(w, ())))[:20]:
        who = [s for s in sorted(index.get(w, ()))
               if fid.get(s, {}).get("fidelity") == "EXACT"][:4]
        print(f"    {w}")
        if who:
            print(f"        EXACT in: {', '.join(who)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
