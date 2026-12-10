#!/usr/bin/env python3
"""Compare existing GCC3 RTL streams and observable immediate-store splits.

No compilation, register erasure, dynamic scratch-state reconstruction or
byte-exact grading is performed.
"""
import argparse
import hashlib
from collections import Counter
from difflib import SequenceMatcher
import json
import re
from pathlib import Path
from gcc3_reload_trace import instructions, register

NONSTREAM = {'00.cgraph', '08.gcse'}


def cgraph_summary(text):
    """Extract printed GCC3 callgraph records without inventing ABI clone IDs."""
    phases, current, record = {}, None, None
    decisions = []
    unparsed = []
    for number, line in enumerate(text.splitlines(), 1):
        heading = re.fullmatch(r'([A-Za-z ]+ callgraph):', line)
        function = re.fullmatch(r'(.+): ([0-9]+) insns(.*)', line)
        if heading:
            current = heading[1]
            phases.setdefault(current, [])
            record = None
        elif function and current is not None:
            record = {'printed_name': function[1], 'tree_insns': int(function[2]),
                      'attributes': function[3].strip(), 'edges': {}}
            phases[current].append(record)
        elif record is not None and re.match(r'^  (called by|calls):', line):
            key, value = line.strip().split(':', 1)
            record['edges'][key] = value.strip()
        elif line and not line[0].isspace():
            record = None
            if any(word in line.lower() for word in ('inlin', 'growth', 'reclaim')):
                decisions.append({'line': number, 'text': line})
            else:
                unparsed.append({'line': number, 'text': line})
        elif line.strip():
            unparsed.append({'line': number, 'text': line})
    return {'phases': phases, 'function_records': sum(map(len, phases.values())),
            'decision_lines': decisions, 'unparsed_lines': unparsed,
            'scope': 'whole-TU printed names and ordered records; ABI clone and RTL correspondence unproven'}


def normalize(node):
    """Normalize only explicit GCC tree-pointer annotations, never immediates."""
    if not isinstance(node, list):
        return node
    output = [normalize(child) for child in node]
    for index in range(1, len(output)):
        if (isinstance(output[index-1], str)
                and re.fullmatch(r'<[a-z_]+(?:_decl|_type|_cst)', output[index-1])
                and isinstance(output[index], str)
                and re.fullmatch(r'0x[0-9a-f]+>?', output[index])):
            output[index] = '<tree-address>' + ('>' if output[index].endswith('>') else '')
    return output


def discover(folder, stem=None):
    found = {}
    for path in folder.iterdir():
        match = re.fullmatch(r'(.+)\.([0-9]{2}\.[a-z0-9_]+)', path.name)
        if path.is_file() and match and (stem is None or match[1] == stem):
            found.setdefault(match[1], {})[match[2]] = path
    if len(found) != 1:
        raise ValueError('require one dump stem; use --stem: ' + str(sorted(found)))
    prefix, stages = next(iter(found.items()))
    excluded = sorted(set(stages) & NONSTREAM)
    stages = {stage: path for stage, path in stages.items() if stage not in NONSTREAM}
    if not stages:
        raise ValueError('no instruction-stream stages')
    return prefix, stages, excluded


def chunks(path, header, content=None):
    text = path.read_bytes().decode() if content is None else content.decode()
    blocks = re.split(r'^;; Function ', text, flags=re.M)[1:]
    selected = [block for block in blocks if block.splitlines()[0].strip() == header]
    if not selected:
        available = [block.splitlines()[0].strip() for block in blocks]
        raise ValueError('function header absent in %s: %s; available: %s'
                         % (path, header, available))
    return selected


def selected_streams(path, header, clone=None, all_clones=False, content=None):
    blocks = chunks(path, header, content)
    if all_clones:
        indexes = list(range(len(blocks)))
    elif clone is not None:
        if not 0 <= clone < len(blocks):
            raise ValueError('clone index outside matched headers')
        indexes = [clone]
    elif len(blocks) == 1:
        indexes = [0]
    else:
        raise ValueError('ambiguous function header; use --clone or --all-clones')
    return len(blocks), {index: instructions(blocks[index]) for index in indexes}


def sets(node):
    if not isinstance(node, list):
        return []
    if node and node[0] == 'set':
        return [node]
    return [found for child in node for found in sets(child)]


def fingerprint(node):
    return json.dumps(normalize(node), separators=(',', ':'))


def shape(node):
    """Alignment key only. Reports always retain complete operand evidence."""
    if not isinstance(node, list):
        return '<atom>'
    return [node[0]] + [shape(child) for child in node[1:]] if node else []


def evidence(node):
    regs, annotations = [], []
    def visit(item):
        if not isinstance(item, list):
            return
        reg = register(item)
        if reg is not None:
            regs.append({'number': reg, 'kind': 'pseudo' if reg >= 53 else 'hard',
                         'operand': normalize(item)})
        if any(isinstance(x, str) and ('[' in x or '<' in x) for x in item):
            annotations.append(normalize(item))
        for child in item:
            visit(child)
    visit(node)
    return {'register_operands': regs, 'retained_annotations': annotations}


def operand_changes(a, b, path=()):
    if a == b:
        return []
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [change for i, (x, y) in enumerate(zip(a, b))
                for change in operand_changes(x, y, path + (i,))]
    return [{'path': list(path), 'left': normalize(a), 'right': normalize(b)}]


def structural_alignment(a, b, limit):
    """Unique monotone exact anchors, then unique shapes inside each gap.

    Never guess an association of repeated shapes, even if position suggests
    one. No pseudo, label, constant, mode or subreg evidence is normalized away.
    """
    au, bu = list(a), list(b)
    ak, bk = [fingerprint(a[u]) for u in au], [fingerprint(b[u]) for u in bu]
    ac, bc = Counter(ak), Counter(bk)
    if ak == bk:
        return {'status': 'complete', 'equal': True,
                'aligned_pairs': len(au), 'changed_pair_count': 0,
                'uid_renumbered_pairs': sum(x != y for x, y in zip(au, bu)),
                'unmatched_left_uids': [], 'unmatched_right_uids': [],
                'ambiguities': [], 'examples': [],
                'scope': 'identical ordered patterns; UIDs excluded, operands retained'}
    anchors = []
    for block in SequenceMatcher(None, ak, bk, autojunk=False).get_matching_blocks():
        for i in range(block.size):
            x, y = block.a + i, block.b + i
            if ac[ak[x]] == bc[bk[y]] == 1:
                anchors.append((x, y))
    pairs, ambiguous = [], []
    last_a = last_b = -1
    for x, y in anchors + [(len(au), len(bu))]:
        aa, bb = list(range(last_a + 1, x)), list(range(last_b + 1, y))
        ash = [json.dumps(shape(a[au[i]])) for i in aa]
        bsh = [json.dumps(shape(b[bu[i]])) for i in bb]
        ca, cb = Counter(ash), Counter(bsh)
        proposed = [(i, bb[bsh.index(key)]) for i, key in zip(aa, ash)
                    if ca[key] == cb[key] == 1]
        # Crossing matches indicate reordering; preserve as unresolved evidence.
        if [j for _, j in proposed] == sorted(j for _, j in proposed):
            pairs.extend((i, j, 'unique-shape-in-gap') for i, j in proposed)
        elif proposed:
            ambiguous.append({'reason': 'crossing shape candidates',
                              'left_uids': [au[i] for i in aa],
                              'right_uids': [bu[j] for j in bb]})
        repeated = [key for key in ca.keys() & cb.keys() if ca[key] > 1 or cb[key] > 1]
        if repeated:
            ambiguous.append({'reason': 'repeated shapes in unmatched gap',
                              'left_uids': [au[i] for i in aa],
                              'right_uids': [bu[j] for j in bb]})
        if x < len(au):
            pairs.append((x, y, 'unique-exact-anchor'))
        last_a, last_b = x, y
    pairs.sort()
    aligned_a, aligned_b = {i for i, _, _ in pairs}, {j for _, j, _ in pairs}
    changed = [(i, j, why) for i, j, why in pairs if ak[i] != bk[j]]
    unmatched_a = [au[i] for i in range(len(au)) if i not in aligned_a]
    unmatched_b = [bu[j] for j in range(len(bu)) if j not in aligned_b]
    complete = not unmatched_a and not unmatched_b and not ambiguous
    return {'status': 'complete' if complete else 'ambiguous-or-unmatched',
            'equal': complete and not changed,
            'aligned_pairs': len(pairs), 'changed_pair_count': len(changed),
            'uid_renumbered_pairs': sum(au[i] != bu[j] for i, j, _ in pairs),
            'unmatched_left_uids': unmatched_a, 'unmatched_right_uids': unmatched_b,
            'ambiguities': ambiguous,
            'unmatched_examples': {
                'left': [{'uid': u, 'pattern': normalize(a[u]), 'evidence': evidence(a[u])} for u in unmatched_a[:limit]],
                'right': [{'uid': u, 'pattern': normalize(b[u]), 'evidence': evidence(b[u])} for u in unmatched_b[:limit]]},
            'examples': [{'left_uid': au[i], 'right_uid': bu[j], 'basis': why,
                          'left': normalize(a[au[i]]), 'right': normalize(b[bu[j]]),
                          'left_evidence': evidence(a[au[i]]),
                          'right_evidence': evidence(b[bu[j]]),
                          'operand_changes': operand_changes(normalize(a[au[i]]), normalize(b[bu[j]]))}
                         for i, j, why in changed[:limit]],
            'scope': 'instruction patterns only; label refs remain literal; notes/CFG not aligned'}



def instruction_contexts(block):
    """Keep boundaries that the pattern-only instruction parser omits.

    This is a bounded linear segment, not reconstructed CFG reachability.
    Labels, barriers, calls, jumps and changing printed basic blocks reset it.
    """
    contexts = {}
    segment, prior_bb, split_next = 0, None, False
    for match in re.finditer(r'^\((insn|jump_insn|call_insn|code_label|barrier|note)'
                             r'(?::[^\s]+)?\s+(\d+)([^\n]*)', block, re.M):
        kind, uid, tail = match.groups()
        if kind in ('code_label', 'barrier'):
            split_next = True
            continue
        if kind == 'note':
            if 'NOTE_INSN_BASIC_BLOCK' in tail:
                split_next = True
            continue
        # insn header: UID PREV NEXT BB PATTERN. Missing metadata refuses
        # inter-instruction propagation instead of silently assuming one block.
        header = re.match(r'\s+-?\d+\s+-?\d+(?:\s+(-?\d+))?'
                          r'(?:\s+[^\s()]+:\d+)?\s+\(', tail)
        bb = int(header[1]) if header and header[1] is not None else None
        if split_next or header is None or (prior_bb is not None and bb is not None and bb != prior_bb):
            segment += 1
        contexts[int(uid)] = {'segment': segment, 'printed_basic_block': bb,
                              'instruction_kind': kind, 'header_recognized': header is not None}
        prior_bb = bb
        split_next = kind != 'insn'
    return contexts


def register_uses(node, path=()):
    """Explicit register occurrences, including mode/subreg paths, unchanged."""
    if not isinstance(node, list):
        return []
    if register(node) is not None:
        return [{'path': list(path), 'register': register(node),
                 'operand': normalize(node)}]
    return [use for index, child in enumerate(node)
            for use in register_uses(child, path + (index,))]


PURE_VALUE_OPS = {'const_int', 'const_double', 'symbol_ref', 'label_ref',
                 'const', 'plus', 'minus', 'mult', 'div', 'udiv', 'mod', 'umod',
                 'neg', 'abs', 'not', 'and', 'ior', 'xor', 'ashift', 'ashiftrt',
                 'lshiftrt', 'rotate', 'rotatert', 'sign_extend', 'zero_extend',
                 'truncate', 'float', 'unsigned_float', 'fix', 'unsigned_fix',
                 'float_extend', 'float_truncate', 'compare', 'eq', 'ne', 'lt',
                 'le', 'gt', 'ge', 'ltu', 'leu', 'gtu', 'geu', 'if_then_else',
                 'subreg'}


def pure_value(node):
    if not isinstance(node, list):
        return True
    if not node:
        return False
    if register(node) is not None:
        return True
    op = node[0].split(':')[0]
    return op in PURE_VALUE_OPS and all(pure_value(x) for x in node[1:])


def explicit_read_expression(node):
    """Allow explicit values and ordinary memory reads, never auto-updates."""
    if not isinstance(node, list):
        return True
    if not node:
        return False
    if register(node) is not None:
        return True
    op = node[0].split(':')[0]
    return (op in PURE_VALUE_OPS or op.split('/')[0] == 'mem') and all(
        explicit_read_expression(x) for x in node[1:])


def bounded_def_use(rows, contexts):
    """Direct explicit reaching definitions in isolated straight-line segments.

    No alias, memory value, implicit-register, CFG-join or path equivalence is
    proved. Unknown effects clear the map. Hard-register alias/multiword views
    are not propagated; only exact pseudo-register operands can be paired.
    """
    definitions, records = {}, {}
    previous_segment = None
    counts = Counter({'instructions': 0, 'register_occurrences': 0,
                      'classified_uses': 0, 'unclassified_occurrences': 0,
                      'local_definition_uses': 0, 'unknown_uses': 0,
                      'unsupported_instructions': 0,
                      'control_boundaries': 0})
    for uid, pattern in rows.items():
        context = contexts.get(uid)
        if context is None or context['segment'] != previous_segment:
            definitions.clear()
            counts['control_boundaries'] += 1
        previous_segment = context['segment'] if context else None
        direct_set = isinstance(pattern, list) and len(pattern) == 3 and pattern[0] == 'set'
        assignment, prefix, clobbers = pattern if direct_set else None, (), []
        if isinstance(pattern, list) and pattern and pattern[0] == 'parallel':
            children = [(i, x) for i, x in enumerate(pattern) if isinstance(x, list)]
            assignments = [(i, x) for i, x in children if x and x[0] == 'set' and len(x) == 3]
            clobbers = [x[1] for _, x in children if len(x) == 2 and x[0] == 'clobber'
                        and register(x[1]) is not None]
            if len(assignments) == 1 and len(clobbers) + 1 == len(children):
                position, assignment = assignments[0]
                prefix = (position,)
        destination = assignment[1] if assignment is not None else None
        source = assignment[2] if assignment is not None else None
        dest_reg = register(destination)
        # A store has explicit address uses, but no memory value provenance.
        store = (assignment is not None and isinstance(destination, list) and destination
                 and destination[0].split(':')[0].split('/')[0] == 'mem')
        supported = (assignment is not None and context is not None
                     and context['header_recognized']
                     and context['instruction_kind'] == 'insn'
                     and (dest_reg is not None or store)
                     and explicit_read_expression(source)
                     and (not store or explicit_read_expression(destination)))
        if supported:
            uses = register_uses(source, prefix + (2,))
            if store:
                uses += register_uses(destination, prefix + (1,))
        else:
            uses = register_uses(pattern)
        record = {'uid': uid, 'context': context, 'pattern': normalize(pattern),
                  'supported_explicit_assignment': supported, 'uses': []}
        for use in uses:
            prior = definitions.get(use['register'])
            compatible = supported and prior is not None and prior['destination'] == use['operand']
            result = dict(use, status='local-explicit-definition' if compatible else 'unknown',
                          role='explicit-use' if supported else 'unclassified-register-occurrence')
            if compatible:
                result['definition'] = prior
            else:
                result['reason'] = ('hard-register/entry/cleared/unsupported definition or different mode/view')
            record['uses'].append(result)
            counts['register_occurrences'] += 1
            if supported:
                counts['classified_uses'] += 1
                counts['local_definition_uses' if compatible else 'unknown_uses'] += 1
            else:
                counts['unclassified_occurrences'] += 1
        # Do not carry a definition through a call, branch or opaque effect.
        if not supported:
            definitions.clear()
            counts['unsupported_instructions'] += 1
        elif dest_reg is not None:
            definitions.pop(dest_reg, None)
            # Pseudo numbers identify a whole value in these dumps. Hardware
            # register allocation and overlapping views need another analysis.
            if dest_reg >= 53 and pure_value(source):
                definitions[dest_reg] = {'uid': uid, 'destination': normalize(destination),
                                         'value': normalize(source),
                                         'input_origins': [{'path': u['path'], 'operand': u['operand'],
                                                           'status': u['status'],
                                                           'definition_uid': u.get('definition', {}).get('uid')}
                                                          for u in record['uses']]}
        if supported:
            for clobber in clobbers:
                definitions.pop(register(clobber), None)
        counts['instructions'] += 1
        records[uid] = record
    return {'denominator': dict(counts), 'instructions': records,
            'scope': 'explicit pseudo-register definitions in one straight-line segment; no memory/CFG/implicit-register proof'}


def def_use_correspondence(a, b, acontexts, bcontexts, alignment, radius=3):
    """Report value origins near the first anchored difference, never rename."""
    left, right = bounded_def_use(a, acontexts), bounded_def_use(b, bcontexts)
    pairs = alignment.get('examples', [])
    center = pairs[0] if pairs else None
    out = {'scope': left['scope'], 'left_denominator': left['denominator'],
           'right_denominator': right['denominator'], 'window_radius': radius, 'semantic_proof': False,
           'status': 'no-anchored-changed-pair', 'operand_pairs': [], 'windows': {}}
    if center is None:
        return out
    lu, ru = center['left_uid'], center['right_uid']
    out.update(status='bounded-correspondence', center={'left_uid': lu, 'right_uid': ru,
                                                        'basis': center['basis']})
    for side, rows, trace, uid in [('left', a, left, lu), ('right', b, right, ru)]:
        ids = list(rows); index = ids.index(uid)
        out['windows'][side] = [trace['instructions'][u] for u in ids[max(0, index-radius):index+radius+1]]
    x = {tuple(use['path']): use for use in left['instructions'][lu]['uses']}
    y = {tuple(use['path']): use for use in right['instructions'][ru]['uses']}
    for path in sorted(set(x) | set(y)):
        ax, by = x.get(path), y.get(path)
        status = 'unmatched-use'
        if ax and by:
            if ax['operand'] != by['operand']:
                status = 'different-explicit-register-or-view'
            elif ax['status'] != 'local-explicit-definition' or by['status'] != 'local-explicit-definition':
                status = 'unknown-reaching-definition'
            else:
                status = ('same-explicit-definition-pattern' if ax['definition']['value'] == by['definition']['value']
                          else 'different-explicit-definition-pattern')
        out['operand_pairs'].append({'path': list(path), 'status': status,
                                     'input_values_proved_equal': False,
                                     'interpretation': 'immediate definition syntax only; prior input values unproved',
                                     'left': ax, 'right': by})
    return out

def immediate(node):
    return (isinstance(node, list) and node
            and node[0] in ('const_int', 'const_double:SF', 'const_double:DF',
                           'const_double:XF'))


def store_splits(before, after):
    """Recognize observable immediate->register->same-memory transformations.

    A recognizable split is not a count of scratch searches, successful
    allocations, rejected candidates or cursor transitions.
    """
    old = {}
    new = {}
    assignments = [(uid, assignment) for uid, pattern in after.items()
                   for assignment in sets(pattern)]
    for uid, pattern in before.items():
        for assignment in sets(pattern):
            dest, value = assignment[1:3]
            if isinstance(dest, list) and str(dest[0]).startswith('mem'):
                old.setdefault(fingerprint(dest), []).append((uid, dest, value))
    for index, (uid, assignment) in enumerate(assignments):
        dest, value = assignment[1:3]
        if isinstance(dest, list) and str(dest[0]).startswith('mem'):
            new.setdefault(fingerprint(dest), []).append((index, uid, value))
    found = []
    for destination in sorted(set(old) & set(new)):
        if len(old[destination]) != 1 or len(new[destination]) != 1:
            continue
        old_uid, dest, old_value = old[destination][0]
        index, new_uid, new_value = new[destination][0]
        reg = register(new_value)
        if not immediate(old_value) or reg is None:
            continue
        defining = next(((uid, assignment) for uid, assignment
                         in reversed(assignments[:index])
                         if register(assignment[1]) == reg), None)
        if defining is None or fingerprint(defining[1][2]) != fingerprint(old_value):
            continue
        found.append({'before_store_uid': old_uid, 'after_store_uid': new_uid,
                      'materializer_uid': defining[0], 'register': reg,
                      'destination': normalize(dest), 'value': normalize(old_value)})
    return found


def compare(left, right, header, stem=None, clone=None, all_clones=False,
            limit=8, scratch_before='27.flow2', scratch_after='28.peephole2'):
    lp, ls, le = discover(left, stem)
    rp, rs, re_ = discover(right, stem)
    if set(ls) != set(rs):
        raise ValueError('stage sets differ; cannot claim earliest divergence')
    stages = []
    stored = {'left': {}, 'right': {}}
    match_counts = None
    stream_count = 0
    for stage in sorted(ls):
        # Parse and hash the same captured bytes, even if a producer rewrites
        # the pathname during analysis. This is per-file, not a build snapshot.
        left_bytes, right_bytes = ls[stage].read_bytes(), rs[stage].read_bytes()
        lc, lrows = selected_streams(ls[stage], header, clone, all_clones, left_bytes)
        lcontexts = {i: instruction_contexts(chunks(ls[stage], header, left_bytes)[i]) for i in lrows}
        rc, rrows = selected_streams(rs[stage], header, clone, all_clones, right_bytes)
        rcontexts = {i: instruction_contexts(chunks(rs[stage], header, right_bytes)[i]) for i in rrows}
        if lc != rc or set(lrows) != set(rrows):
            raise ValueError('clone sets differ')
        if match_counts is None:
            match_counts = [lc, rc]
        if match_counts != [lc, rc]:
            raise ValueError('matched clone count changes between stages')
        if stage in (scratch_before, scratch_after):
            stored['left'][stage] = lrows
            stored['right'][stage] = rrows
        row = {'stage': stage, 'left_sha256': hashlib.sha256(left_bytes).hexdigest(),
               'right_sha256': hashlib.sha256(right_bytes).hexdigest(),
               'clones': []}
        for index in lrows:
            a, b = lrows[index], rrows[index]
            alignment = structural_alignment(a, b, max(limit, 1))
            value_trace = def_use_correspondence(a, b, lcontexts[index], rcontexts[index], alignment)
            stream_count += 2
            changed = [uid for uid in sorted(set(a) | set(b))
                       if uid not in a or uid not in b
                       or fingerprint(a[uid]) != fingerprint(b[uid])]
            order_equal = list(a) == list(b)
            row['clones'].append({'index': index, 'left_instructions': len(a),
                                  'right_instructions': len(b),
                                  'equal': not changed and order_equal,
                                  'structural_alignment': structural_alignment(a, b, limit),
                                  'bounded_def_use': value_trace,
                                  'instruction_uid_order_equal': order_equal,
                                  'changed_uid_count': len(changed),
                                  'changed_uids': changed,
                                  'examples': [{'uid': uid,
                                                'left': normalize(a.get(uid)),
                                                'right': normalize(b.get(uid))}
                                               for uid in changed[:limit]]})
        stages.append(row)
    first = {str(index): next((row['stage'] for row in stages
                               if not next(c for c in row['clones']
                                           if c['index'] == index)['equal']), None)
             for index in lrows}
    structural_first = {str(index): next((row['stage'] for row in stages
        if not next(c for c in row['clones'] if c['index'] == index)['structural_alignment']['equal']), None)
        for index in lrows}
    nonstream = []
    for stage in sorted(set(le) | set(re_)):
        apath, bpath = left / (lp + '.' + stage), right / (rp + '.' + stage)
        left_bytes = apath.read_bytes() if apath.exists() else None
        right_bytes = bpath.read_bytes() if bpath.exists() else None
        nonstream.append({'stage': stage, 'scope': 'whole dump bytes, no RTL/causal claim',
            'status': 'raw-equal' if left_bytes is not None and right_bytes is not None and left_bytes == right_bytes else 'different-or-missing; unsupported structural format',
            'left_sha256': hashlib.sha256(left_bytes).hexdigest() if left_bytes is not None else None,
            'right_sha256': hashlib.sha256(right_bytes).hexdigest() if right_bytes is not None else None})
        if stage == '00.cgraph' and left_bytes is not None and right_bytes is not None:
            left_graph, right_graph = cgraph_summary(left_bytes.decode()), cgraph_summary(right_bytes.decode())
            nonstream[-1]['callgraph'] = {'left': left_graph, 'right': right_graph,
                'printed_records_equal': left_graph['phases'] == right_graph['phases'],
                'nonempty_both': bool(left_graph['function_records'] and right_graph['function_records'])}
    scratch = {}
    for label in ('left', 'right'):
        source = stored[label]
        if scratch_before in source and scratch_after in source:
            scratch[label] = {str(index): store_splits(source[scratch_before][index],
                                                      source[scratch_after][index])
                              for index in lrows}
    return {'function_header': header, 'dump_stems': [lp, rp],
            'directories': [str(left.resolve()), str(right.resolve())],
            'matched_clones_per_directory': match_counts,
            'selected_clones': list(lrows), 'instruction_streams': stream_count,
            'stage_pairs': len(stages), 'excluded_nonstream_dumps': [le, re_],
            'first_pattern_or_order_divergence': first,
            'first_observed_structural_difference_or_unresolved': structural_first,
            'interpretation': 'earliest observed dump difference is not allocator causality; original blob RTL unavailable',
            'nonstream_comparisons': nonstream, 'stages': stages,
            'store_split_window': [scratch_before, scratch_after],
            'observable_store_splits': scratch,
            'store_split_scope': 'unique destination / nearest preceding SET; no CFG or liveness proof',
            'dynamic_scratch_searches_or_cursor_values': 'not measured'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('left', type=Path)
    ap.add_argument('right', type=Path)
    ap.add_argument('--function', required=True, help='exact dump function header')
    ap.add_argument('--stem', help='dump filename prefix, e.g. V90Parameters.cpp')
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument('--clone', type=int, help='zero-based matched header index')
    selection.add_argument('--all-clones', action='store_true')
    ap.add_argument('--max-examples', type=int, default=8)
    ap.add_argument('--scratch-before', default='27.flow2')
    ap.add_argument('--scratch-after', default='28.peephole2')
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    if args.max_examples < 0:
        ap.error('--max-examples must be nonnegative')
    try:
        result = compare(args.left, args.right, args.function, args.stem,
                         args.clone, args.all_clones, args.max_examples,
                         args.scratch_before, args.scratch_after)
    except (ValueError, OSError) as error:
        ap.error(str(error))
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print('%d stage pairs / %d RTL streams / selected clones %s'
          % (result['stage_pairs'], result['instruction_streams'],
             result['selected_clones']))
    print('first UID/pattern divergence: ' + json.dumps(result['first_pattern_or_order_divergence']))
    print('first observed structural difference/unresolved: ' + json.dumps(result['first_observed_structural_difference_or_unresolved']))
    print('Earliest observed dump difference is not allocator causality.')
    print('observable store splits: ' + json.dumps(
        {side: {index: len(items) for index, items in clones.items()}
         for side, clones in result['observable_store_splits'].items()}))
    print('dynamic scratch searches/cursor values: not measured')


if __name__ == '__main__':
    main()
