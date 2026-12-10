#!/usr/bin/env python3
"""Real ELF controls for object-debt inventory and strict comparator delegation."""
from pathlib import Path
import subprocess
import tempfile
import sys

TOOLS = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != TOOLS]
import unittest
from unittest import mock
sys.path.insert(0, str(TOOLS))
import recovery_object_debt as debt


class DebtTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.serial = 0

    def obj(self, body):
        self.serial += 1
        source = self.root / ('%d.s' % self.serial)
        output = source.with_suffix('.o')
        source.write_text(body)
        subprocess.run(['as', '--32', '-o', str(output), str(source)], check=True, capture_output=True)
        return output

    def test_identical_positive(self):
        obj = self.obj('.data\n.type x,@object\nx: .long 7\n.size x,.-x\n')
        report = debt.analyze(obj, obj)
        self.assertTrue(report['strict']['raw_exact'])
        self.assertTrue(report['strict']['exact'])
        self.assertEqual(report['object_extents']['paired_unique_names'], 1)
        self.assertEqual(report['object_extents']['changes'], [])

    def test_extent_and_nonbits_changes_fire(self):
        prefix = '.bss\n.type x,@object\nx: .space '
        a = self.obj(prefix + '4\n.size x,.-x\n')
        b = self.obj(prefix + '8\n.size x,.-x\n')
        report = debt.analyze(a, b)
        self.assertFalse(report['strict']['exact'])
        self.assertEqual(report['object_extents']['changes'][0]['size_delta'], 4)

    def test_equal_extent_changed_payload_stays_different(self):
        template = '.data\n.type x,@object\nx: .long %d\n.size x,.-x\n'
        report = debt.analyze(self.obj(template % 7), self.obj(template % 8))
        self.assertEqual(report['object_extents']['changes'], [])
        self.assertFalse(report['strict']['exact'])

    def test_symbol_and_file_order_controls(self):
        a = self.obj('.file "a.c"\n.text\n.globl f\nf: ret\n')
        b = self.obj('.file "b.c"\n.text\n.globl g\ng: ret\n')
        report = debt.analyze(a, b)
        self.assertEqual(report['defined_names']['reference_only'], ['f'])
        self.assertEqual(report['defined_names']['candidate_only'], ['g'])
        self.assertIsNotNone(report['file_order']['first_difference'])
        self.assertFalse(report['strict']['exact'])

    def test_duplicate_local_names_refuse_pairing(self):
        objects = [self.obj('.file "%s.c"\n.data\n.type x,@object\nx: .long %d\n.size x,.-x\n' % (name, value))
                   for name, value in [('a', 7), ('b', 8)]]
        linked = self.root / 'linked.o'
        subprocess.run(['ld', '-m', 'elf_i386', '-r', '-o', str(linked)] + list(map(str, objects)),
                       check=True, capture_output=True)
        report = debt.analyze(linked, linked)
        self.assertEqual(report['object_extents']['ambiguous_names'], 1)
        self.assertEqual(report['object_extents']['paired_unique_names'], 0)
        self.assertTrue(report['strict']['exact'])

    def test_analysis_uses_captured_bytes_after_original_rewrite(self):
        template = '.data\n.type x,@object\nx: .long %d\n.size x,.-x\n'
        a, b = self.obj(template % 7), self.obj(template % 7)
        changed = self.obj(template % 8).read_bytes()
        saved = b.read_bytes()
        original_load = debt.partialcmp.load
        def rewrite_then_load(path):
            b.write_bytes(changed)
            return original_load(path)
        with mock.patch.object(debt.partialcmp, 'load', side_effect=rewrite_then_load):
            report = debt.analyze(a, b)
        self.assertTrue(report['strict']['raw_exact'])
        self.assertEqual(report['captured_inputs'][0]['sha256'], report['captured_inputs'][1]['sha256'])
        self.assertNotEqual(b.read_bytes(), saved)
        self.assertFalse(debt.analyze(a, b)['strict']['raw_exact'])


if __name__ == '__main__':
    unittest.main()
