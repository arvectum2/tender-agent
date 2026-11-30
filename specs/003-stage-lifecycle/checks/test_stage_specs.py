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

    def test_duplicate_receipt(self):
        self.data['criteria'].append(self.data['criteria'][0].copy())
        self.assertTrue(gate.validate_package(self.spec, self.tasks, 'closed', self.data))

    def test_invalid_digest(self):
        self.data['criteria'][0]['artifact_sha256'] = 'missing'
        self.assertTrue(gate.validate_package(self.spec, self.tasks, 'closed', self.data))


class IndexGate(unittest.TestCase):
    row = '| Core | [004](004-core/spec.md) | candidate | existing scope |\n'

    def test_valid(self):
        self.assertFalse(gate.validate_index(self.row, {'004-core'})[1])

    def test_omitted_package(self):
        self.assertTrue(gate.validate_index(self.row, {'004-core', '005-other'})[1])

    def test_bad_identity(self):
        self.assertTrue(gate.validate_index(self.row.replace('[004]', '[005]'), {'004-core'})[1])

    def test_duplicate_track(self):
        other = self.row.replace('004', '005').replace('005-core', '005-other')
        self.assertTrue(gate.validate_index(self.row + other, {'004-core', '005-other'})[1])

    def test_successor_after_closed(self):
        other = self.row.replace('004', '005').replace('005-core', '005-other')
        self.assertFalse(gate.validate_index(self.row.replace('candidate', 'closed') + other, {'004-core', '005-other'})[1])
