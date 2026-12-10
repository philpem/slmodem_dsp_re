#!/usr/bin/env python3
"""Bounded RTL value-origin controls; all failures survive Python -O."""
from pathlib import Path
import sys
TOOLS = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != TOOLS]
import unittest
sys.path.insert(0, str(TOOLS))
from gcc3_reload_trace import instructions
from gcc3_stage_divergence import (instruction_contexts, bounded_def_use,
                                   def_use_correspondence, structural_alignment)


def statement(uid, destination, source, bb=0, kind='insn'):
    return '(%s %d 0 0 %d (set %s %s))\n' % (kind, uid, bb, destination, source)


def define(uid, value, reg=60, bb=0):
    return statement(uid, '(reg:SI %d)' % reg, '(const_int %d)' % value, bb)


def use(uid=2, source='(reg:SI 60)', reg=61, bb=0):
    return statement(uid, '(reg:SI %d)' % reg, '(neg:SI %s)' % source, bb)


def trace(text):
    return bounded_def_use(instructions(text), instruction_contexts(text))


class DefUseTests(unittest.TestCase):
    def test_simple_definition_and_use(self):
        report = trace(define(1, 7) + use())
        self.assertEqual(report['denominator']['local_definition_uses'], 1)
        self.assertEqual(report['instructions'][2]['uses'][0]['definition']['uid'], 1)

    def test_redefinition_has_correct_value_age(self):
        report = trace(define(1, 7) + define(2, 8) + use(3))
        self.assertEqual(report['instructions'][3]['uses'][0]['definition']['uid'], 2)
        self.assertEqual(report['instructions'][3]['uses'][0]['definition']['value'], ['const_int', '8'])

    def test_read_before_write(self):
        report = trace(define(1, 7) + use(2, reg=60))
        self.assertEqual(report['instructions'][2]['uses'][0]['definition']['uid'], 1)

    def test_labels_join_and_loop_headers_clear_definition(self):
        for label in ('(code_label 10 0 0 0 9)', '(barrier 10 0 0)',
                      '(note 10 0 0 3 [bb 3] NOTE_INSN_BASIC_BLOCK)'):
            with self.subTest(label=label):
                report = trace(define(1, 7) + label + '\n' + use())
                self.assertEqual(report['denominator']['local_definition_uses'], 0)

    def test_printed_basic_block_change_clears(self):
        report = trace(define(1, 7) + use(bb=4))
        self.assertEqual(report['denominator']['local_definition_uses'], 0)

    def test_branch_and_call_clear(self):
        for boundary in ('(jump_insn 8 0 0 0 (set (pc) (label_ref 11)))',
                         '(call_insn 8 0 0 0 (call (symbol_ref:SI ("external")) (const_int 0)))'):
            with self.subTest(boundary=boundary):
                report = trace(define(1, 7) + boundary + '\n' + use())
                self.assertEqual(report['instructions'][2]['uses'][0]['status'], 'unknown')

    def test_opaque_and_parallel_effects_clear(self):
        for effect in ('(unspec_volatile [(reg:SI 0)] 9)',
                       '(parallel [(set (reg:SI 62) (const_int 8)) (clobber (reg:SI 60))])',
                       '(clobber (reg:SI 60))'):
            with self.subTest(effect=effect):
                report = trace(define(1, 7) + '(insn 8 0 0 0 ' + effect + ')\n' + use())
                self.assertEqual(report['instructions'][2]['uses'][0]['status'], 'unknown')

    def test_memory_value_is_not_paired(self):
        report = trace(statement(1, '(reg:SI 60)', '(mem:SI (reg:SI 62))') + use())
        self.assertEqual(report['denominator']['local_definition_uses'], 0)

    def test_auto_increment_load_and_store_refuse(self):
        for body in (statement(8, '(reg:SI 62)', '(mem:SI (post_inc:SI (reg:SI 60)))'),
                     statement(8, '(mem:SI (post_inc:SI (reg:SI 60)))', '(const_int 4)')):
            with self.subTest(body=body):
                report = trace(define(1, 7) + body + use())
                self.assertEqual(report['instructions'][2]['uses'][0]['status'], 'unknown')

    def test_partial_write_does_not_preserve_full_definition(self):
        report = trace(define(1, 7) + statement(8, '(subreg:HI (reg:SI 60) 0)', '(const_int 2)') + use())
        self.assertEqual(report['instructions'][2]['uses'][0]['status'], 'unknown')

    def test_mode_and_subregister_offsets_are_preserved(self):
        for source in ('(reg:HI 60)', '(subreg:HI (reg:SI 60) 2)'):
            with self.subTest(source=source):
                report = trace(define(1, 7) + use(source=source))
                record = report['instructions'][2]['uses'][0]
                if source.startswith('(reg:HI'):
                    self.assertEqual(record['status'], 'unknown')
                else:
                    self.assertEqual(report['instructions'][2]['pattern'][2][1][-1], '2')
                    self.assertEqual(record['path'], [2, 1, 1])

    def test_hardware_alias_and_multiword_views_not_propagated(self):
        report = trace(define(1, 7, reg=0) + use(source='(reg:SI 0)'))
        self.assertEqual(report['denominator']['local_definition_uses'], 0)

    def test_entry_register_is_unknown(self):
        report = trace(use())
        self.assertEqual(report['denominator']['unknown_uses'], 1)

    def test_missing_instruction_metadata_refuses_propagation(self):
        rows = instructions(define(1, 7) + use())
        self.assertEqual(bounded_def_use(rows, {})['denominator']['local_definition_uses'], 0)

    def test_store_address_use_is_explicit(self):
        report = trace(define(1, 7) + statement(2, '(mem:SI (reg:SI 60))', '(const_int 1)'))
        self.assertEqual(report['instructions'][2]['uses'][0]['path'], [1, 1])

    def test_correspondence_retains_different_source_values(self):
        a, b = define(1, 7) + use(2), define(101, 8) + use(102)
        x, y = instructions(a), instructions(b)
        alignment = {'examples': [{'left_uid': 2, 'right_uid': 102, 'basis': 'control'}]}
        report = def_use_correspondence(x, y, instruction_contexts(a), instruction_contexts(b), alignment)
        self.assertEqual(report['operand_pairs'][0]['status'], 'different-explicit-definition-pattern')
        self.assertFalse(report['semantic_proof'])

    def test_correspondence_does_not_rename_pseudos(self):
        a, b = define(1, 7) + use(2), define(101, 7, reg=63) + use(102, source='(reg:SI 63)')
        report = def_use_correspondence(instructions(a), instructions(b), instruction_contexts(a), instruction_contexts(b),
                                       {'examples': [{'left_uid': 2, 'right_uid': 102, 'basis': 'control'}]})
        self.assertEqual(report['operand_pairs'][0]['status'], 'different-explicit-register-or-view')

    def test_actual_dump_header_formats_and_source_locations(self):
        for text in (define(1, 7) + use(),
                     (define(1, 7) + use()).replace(' 0 (set', ' (set'),
                     (define(1, 7) + use()).replace(' 0 (set', ' 0 /src/example.cpp:312 (set')):
            with self.subTest(text=text):
                self.assertEqual(trace(text)['denominator']['local_definition_uses'], 1)

    def test_single_parallel_set_tracks_explicit_clobbers(self):
        parallel = '(insn 2 0 0 0 (parallel [(set (reg:SI 61) (neg:SI (reg:SI 60))) (clobber (reg:CC 17 flags))]))\n'
        report = trace(define(1, 7) + parallel + use(3, source='(reg:SI 61)'))
        self.assertEqual(report['instructions'][2]['uses'][0]['definition']['uid'], 1)
        self.assertEqual(report['instructions'][3]['uses'][0]['definition']['uid'], 2)
        self.assertEqual(report['instructions'][2]['uses'][0]['path'], [2, 2, 1])

    def test_multiple_sets_are_unclassified(self):
        parallel = '(insn 2 0 0 0 (parallel [(set (reg:SI 61) (const_int 1)) (set (reg:SI 62) (const_int 2))]))\n'
        report = trace(define(1, 7) + parallel + use(3))
        self.assertEqual(report['instructions'][3]['uses'][0]['status'], 'unknown')
        self.assertEqual(report['denominator']['unclassified_occurrences'], 2)
        self.assertEqual(report['denominator']['classified_uses'], 1)

    def test_same_pattern_does_not_prove_equal_input_values(self):
        a, b = define(1, 7) + use(2, reg=61) + use(3, source='(reg:SI 61)'), define(101, 8) + use(102, reg=61) + use(103, source='(reg:SI 61)')
        report = def_use_correspondence(instructions(a), instructions(b), instruction_contexts(a), instruction_contexts(b),
                                       {'examples': [{'left_uid': 3, 'right_uid': 103, 'basis': 'control'}]})
        self.assertEqual(report['operand_pairs'][0]['status'], 'same-explicit-definition-pattern')
        self.assertFalse(report['semantic_proof'])
        self.assertFalse(report['operand_pairs'][0]['input_values_proved_equal'])
        self.assertIn('prior input values unproved', report['operand_pairs'][0]['interpretation'])
        self.assertEqual(report['operand_pairs'][0]['left']['definition']['input_origins'][0]['definition_uid'], 1)
        self.assertEqual(report['operand_pairs'][0]['right']['definition']['input_origins'][0]['definition_uid'], 101)

    def test_unanchored_difference_has_no_correspondence(self):
        a = define(1, 7)
        report = def_use_correspondence(instructions(a), instructions(a), instruction_contexts(a), instruction_contexts(a), {'examples': []})
        self.assertEqual(report['status'], 'no-anchored-changed-pair')
        self.assertEqual(report['operand_pairs'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
