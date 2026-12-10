#!/usr/bin/env python3
"""Report reconstructed block/branch coverage, joined to unique blob symbols.

This measures the instrumented modern compiler's graph, NOT blob block
coverage or equivalence. Inlining and optimisation prevent that inference.
Unmatched/ambiguous names and missing runtime data remain explicit.

  python3 tools/debugcov.py --summary --branches
  python3 tools/branchcov.py --build build-cov --json build-cov/branches.json
  python3 tools/branchcov.py --self-test

The standalone command consumes existing counters without rerunning tests;
only debugcov knows the associated differential verdict. JSON retains each
translation-unit instance (header instantiations may occur in several TUs).
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def input_fingerprint():
    paths = [Path('Makefile'), Path('tools/debugcov.py')]
    for base in ('src', 'include', 'test/unit', 'test/harness'):
        paths.extend(p for p in Path(base).rglob('*') if p.is_file())
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        digest.update(str(path).encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()


def gcov_data(notes):
    p = subprocess.run(['gcov', '-j', '-t', '-b', '-c', str(notes)],
                       capture_output=True, text=True)
    if p.returncode:
        raise ValueError('gcov failed for %s: %s' % (notes, p.stderr.strip()))
    doc = json.loads(p.stdout)
    if 'files' not in doc:
        raise ValueError('gcov returned no file inventory: %s' % notes)
    return doc


def instances(doc, unit, measured):
    rows = []
    for file in doc['files']:
        for fn in file.get('functions', []):
            branches = []
            for line in file.get('lines', []):
                if line.get('function_name') != fn['name']:
                    continue
                for index, branch in enumerate(line.get('branches', [])):
                    branches.append(dict(line=line['line_number'], index=index,
                                         count=branch['count'],
                                         throw=branch.get('throw', False)))
            rows.append(dict(symbol=fn['name'],
                             name=fn.get('demangled_name', fn['name']),
                             source=file['file'], unit=str(unit),
                             line=fn['start_line'], measured=measured,
                             blocks=fn['blocks'],
                             blocks_executed=fn['blocks_executed'] if measured else None,
                             calls=fn['execution_count'] if measured else None,
                             branches=branches if measured else None,
                             branch_count=len(branches)))
    return rows


def blob_symbols(blob):
    p = subprocess.run(['nm', '-S', '--defined-only', str(blob)],
                       capture_output=True, text=True, check=True)
    names = Counter()
    for line in p.stdout.splitlines():
        cols = line.split()
        if len(cols) == 4 and cols[2] in ('t', 'T', 'W'):
            names[cols[3]] += 1
    if not names:
        raise ValueError('zero blob function symbols: ' + str(blob))
    return names


def report(build, blob, output=None, limit=30):
    build = Path(build)
    run = build / 'run.json'
    if not run.is_file():
        raise ValueError('no run provenance; run tools/debugcov.py --summary --branches')
    run_data = json.loads(run.read_text())
    if run_data.get('input_fingerprint') != input_fingerprint():
        raise ValueError('coverage inputs changed since execution; rebuild/rerun debugcov')
    # Never mix the fixed shipping tree and the reproduction tree.
    tree = build / 'repro'
    sources = sorted(list(Path('src').rglob('*.c')) + list(Path('src').rglob('*.cpp')))
    expected = [(s, (tree / s.relative_to('src')).with_suffix('.gcno')) for s in sources]
    missing = [str(n) for _, n in expected if not n.is_file()]
    if missing:
        raise ValueError('incomplete instrumentation: %d/%d expected TUs missing; first: %s'
                         % (len(missing), len(expected), missing[0]))
    if not expected:
        raise ValueError('zero source TUs; run from repository root')
    names = blob_symbols(blob)
    rows, nodata, versions = [], [], set()
    for source, notes in expected:
        if notes.stat().st_mtime < source.stat().st_mtime:
            raise ValueError('stale instrumentation: ' + str(notes))
        data = notes.with_suffix('.gcda')
        measured = data.is_file()
        if measured and data.stat().st_mtime < notes.stat().st_mtime:
            raise ValueError('stale runtime counters: ' + str(data))
        if not measured:
            nodata.append(str(notes))
        doc = gcov_data(notes)
        versions.add(doc['gcc_version'])
        rows.extend(instances(doc, notes, measured))
    if not any(r['measured'] for r in rows):
        raise ValueError('zero runtime coverage data across %d instrumented TUs' % len(expected))
    for row in rows:
        n = names[row['symbol']]
        row['mapping'] = 'unique-name' if n == 1 else ('ambiguous-name' if n else 'unmatched')
    mapped = [r for r in rows if r['mapping'] == 'unique-name' and r['measured']]
    if not mapped:
        raise ValueError('zero measured function instances map to unique blob symbols')
    seen = {r['symbol'] for r in mapped}
    branches = sum(r['branch_count'] for r in mapped)
    taken = sum(b['count'] > 0 for r in mapped for b in r['branches'])
    blocks = sum(r['blocks'] for r in mapped)
    executed = sum(r['blocks_executed'] for r in mapped)
    if not blocks or not branches:
        raise ValueError('zero mapped block/branch denominator: %d/%d' % (blocks, branches))
    summary = dict(compiler=sorted(versions), translation_units=len(expected),
                   units_with_data=len(expected)-len(nodata),
                   blob_symbols=sum(names.values()), measured_blob_names=len(seen),
                   mapped_instances=len(mapped), total_instances=len(rows),
                   blocks=blocks, blocks_executed=executed,
                   branches=branches, branches_taken=taken,
                   unmatched_instances=sum(r['mapping'] == 'unmatched' for r in rows),
                   ambiguous_instances=sum(r['mapping'] == 'ambiguous-name' for r in rows))
    result = dict(scope='modern reconstructed CFG; unique symbol-name correspondence only; '
                        'not blob block coverage or an equivalence verdict',
                  summary=summary, units_without_data=nodata,
                  blob_names_without_measurement=sorted(set(names)-seen), functions=rows)
    result['differential_run'] = run_data
    if output:
        Path(output).write_text(json.dumps(result, indent=2) + '\n')
    print('branch coverage: source CFG only; GCC %s; differential verdict reported separately'
          % ', '.join(sorted(versions)))
    print('  runtime data: %d/%d TUs; unique measured blob names: %d/%d symbols'
          % (summary['units_with_data'], len(expected), len(seen), sum(names.values())))
    print('  source instances: %d/%d mapped and measured; %d unmatched, %d ambiguous'
          % (len(mapped), len(rows), summary['unmatched_instances'], summary['ambiguous_instances']))
    print('  mapped source blocks: %d/%d executed; branch arms: %d/%d taken'
          % (executed, blocks, taken, branches))
    ranked = sorted(mapped, key=lambda r: (sum(b['count'] == 0 for b in r['branches']),
                                           r['blocks'] - r['blocks_executed']), reverse=True)
    for r in ranked[:limit]:
        dead = sum(b['count'] == 0 for b in r['branches'])
        print('  %4d/%-4d untaken arms; %4d/%-4d unexecuted blocks  %s:%d  %s'
              % (dead, r['branch_count'], r['blocks']-r['blocks_executed'], r['blocks'],
                 r['source'], r['line'], r['name']))
    if output:
        print('  full report: ' + str(output))
    return result


def self_test():
    # Compile a real branch. First execute only one arm, then both, using
    # accumulating counters. This detects a parser that silently loses arcs.
    with tempfile.TemporaryDirectory(prefix='branchcov-control-') as d:
        d = Path(d)
        src = d / 'control.c'
        src.write_text('int branch(int x) { if (x) return 7; else return 9; }\n'
                       'int main(int argc, char **argv) { return branch(argc > 1) == 0; }\n')
        exe = d / 'control'
        subprocess.run(['gcc', '-O0', '--coverage', str(src), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        notes = d / 'control.gcno'
        first = next(r for r in instances(gcov_data(notes), notes, True) if r['symbol'] == 'branch')
        subprocess.run([str(exe), 'other-arm'], check=True)
        second = next(r for r in instances(gcov_data(notes), notes, True) if r['symbol'] == 'branch')
        a = sum(b['count'] > 0 for b in first['branches'])
        b = sum(b['count'] > 0 for b in second['branches'])
        assert first['branch_count'] == second['branch_count'] == 2
        assert (a, b) == (1, 2), (first, second)
        assert first['blocks_executed'] < first['blocks']
        assert second['blocks_executed'] == second['blocks']
        unknown = instances(gcov_data(notes), notes, False)[0]
        assert unknown['branches'] is None and unknown['blocks_executed'] is None
        print('branchcov control: 1/2 then 2/2 branch arms; missing data stays unknown; 5/5 assertions passed')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--build', default='build-cov')
    ap.add_argument('--obj', default='ref/slmodemd/dsplibs.o')
    ap.add_argument('--json')
    ap.add_argument('--limit', type=int, default=30)
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        self_test()
    else:
        report(args.build, args.obj, args.json, args.limit)


if __name__ == '__main__':
    main()
