import importlib.util
import unittest
from pathlib import Path

p = Path(__file__).resolve().parents[3] / 'scripts/check_stage_specs.py'
s = importlib.util.spec_from_file_location('stage_gate', p)
gate = importlib.util.module_from_spec(s)
s.loader.exec_module(gate)


class StageGate(unittest.TestCase):
    spec = '- TA-004-AC01: proof\n'
    tasks = '- [x] TA-004-T01 (TA-004-AC01) prove\n'

    def setUp(self):
        self.data = {'decision': 'PASS', 'review_ref': 'review', 'next_need': 'stop', 'criteria': [
            {'criterion': 'TA-004-AC01', 'result': 'PASS', 'source_commit': 'a'*40,
             'artifact_sha256': 'b'*64, 'receipt_ref': 'receipt', 'verifier': 'reviewer', 'review_ref': 'review'}]}

    def test_valid(self):
        self.assertEqual([], gate.validate_package(self.spec, self.tasks, 'closed', self.data))

    def test_missing_receipt(self):
        self.assertTrue(gate.validate_package(self.spec, self.tasks, 'closed'))

    def test_unknown(self):
        self.data['criteria'][0]['result'] = 'UNKNOWN'
        self.assertTrue(gate.validate_package(self.spec, self.tasks, 'closed', self.data))

    def test_wrong_criterion(self):
        self.data['criteria'][0]['criterion'] = 'TA-004-AC99'
        self.assertTrue(gate.validate_package(self.spec, self.tasks, 'closed', self.data))

    def test_open_task(self):
        self.assertTrue(gate.validate_package(self.spec, self.tasks.replace('[x]', '[ ]'), 'closed', self.data))

    def test_missing_task_link(self):
        self.assertTrue(gate.validate_package(self.spec, '- [ ] T1', 'candidate'))
