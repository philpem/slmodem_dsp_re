#!/usr/bin/env python3
"""Inventory final-object debt using the strict partial comparator.

Name/extent inventories are diagnostic only: duplicate names are never paired.
The existing partialcmp comparator remains the authority for identity. Both
ELFs are captured once; all hashes and analysis refer to those captured bytes.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != TOOLS]
sys.path.insert(0, str(TOOLS / 'toolchain'))
import partialcmp


def multiset_delta(left, right):
    a, b = Counter(left), Counter(right)
    return {'reference_only': list((a - b).elements()),
            'candidate_only': list((b - a).elements())}


def inventory(reference, candidate):
    """Use already parsed snapshots; retain positional records independently."""
    result = {'scope': 'diagnostic inventories; no new identity acceptance',
              'strict': partialcmp.compare(reference, candidate)}
    defined = lambda rows: [r for r in rows if r[0] != 'FILE' and r[3] != 'UND']
    a, b = defined(reference['symbols']), defined(candidate['symbols'])
    result['defined_names'] = multiset_delta([r[6] for r in a], [r[6] for r in b])
    result['defined_names']['reference_records'] = len(a)
    result['defined_names']['candidate_records'] = len(b)
    result['defined_names']['note'] = 'name multiplicities only; ordered typed records remain in strict comparator'
    files_a = [r[6] for r in reference['symbols'] if r[0] == 'FILE']
    files_b = [r[6] for r in candidate['symbols'] if r[0] == 'FILE']
    result['file_order'] = dict(multiset_delta(files_a, files_b),
                              reference_records=len(files_a), candidate_records=len(files_b),
                              first_difference=partialcmp.first_difference(files_a, files_b))
    groups = []
    for rows in (a, b):
        by_name = defaultdict(list)
        for row in rows:
            if row[0] == 'OBJECT':
                by_name[row[6]].append(row)
        groups.append(by_name)
    objects_a, objects_b = groups
    common = sorted(objects_a.keys() & objects_b.keys())
    extent_changes, ambiguous = [], []
    paired = 0
    for name in common:
        aa, bb = objects_a[name], objects_b[name]
        if len(aa) != 1 or len(bb) != 1:
            ambiguous.append({'name': name, 'reference': aa, 'candidate': bb})
            continue
        paired += 1
        x, y = aa[0], bb[0]
        if x[5] != y[5] or x[1:4] != y[1:4]:
            extent_changes.append({'name': name, 'reference': x, 'candidate': y,
                                   'size_delta': y[5] - x[5]})
    result['object_extents'] = {'common_names': len(common), 'paired_unique_names': paired,
                               'ambiguous_names': len(ambiguous),
                               'changes': extent_changes, 'ambiguous': ambiguous,
                               'note': 'equal extents do not establish equal contents or original ownership'}
    sections_a = {s['name']: s for s in reference['sections']}
    sections_b = {s['name']: s for s in candidate['sections']}
    result['section_debt'] = {'reference_only': sorted(sections_a.keys() - sections_b.keys()),
                              'candidate_only': sorted(sections_b.keys() - sections_a.keys()),
                              'changed_metadata': []}
    fields = ('type', 'flags', 'size', 'align', 'entsize', 'link', 'info')
    for name in sorted(sections_a.keys() & sections_b.keys()):
        changes = {f: [sections_a[name][f], sections_b[name][f]] for f in fields
                   if sections_a[name][f] != sections_b[name][f]}
        if changes:
            result['section_debt']['changed_metadata'].append({'name': name, 'changes': changes})
    return result


def analyze(reference, candidate):
    paths = [Path(reference), Path(candidate)]
    captured = [p.read_bytes() for p in paths]
    with tempfile.TemporaryDirectory(prefix='object-debt-') as folder:
        snapshots = [Path(folder) / name for name in ('reference.o', 'candidate.o')]
        for snapshot, content in zip(snapshots, captured):
            snapshot.write_bytes(content)
        parsed = [partialcmp.load(str(p)) for p in snapshots]
        result = inventory(*parsed)
        result['captured_inputs'] = [
            {'path': str(p.resolve()), 'sha256': hashlib.sha256(content).hexdigest(),
             'bytes': len(content)} for p, content in zip(paths, captured)]
        for key, item in zip(('reference', 'candidate'), result['captured_inputs']):
            result['strict'][key]['path'] = item['path']
        result['analysis_sha256'] = {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (Path(__file__).resolve(), Path(partialcmp.__file__).resolve())}
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--json', type=Path, required=True)
    args = parser.parse_args()
    result = analyze(args.reference, args.candidate)
    with args.json.open('x') as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write('\n')
    extents, strict = result['object_extents'], result['strict']
    print('object debt: %d common OBJECT names, %d unique pairs, %d ambiguous, %d extent/attribute changes' %
          (extents['common_names'], extents['paired_unique_names'], extents['ambiguous_names'], len(extents['changes'])))
    print('strict semantic %s; literal raw %s' %
          ('EXACT' if strict['exact'] else 'DIFFERENT', 'EXACT' if strict['raw_exact'] else 'DIFFERENT'))


if __name__ == '__main__':
    main()
