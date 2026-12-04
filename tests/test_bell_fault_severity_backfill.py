import ast
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


class Row(dict):
    __getattr__ = dict.get


class BackfillTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / 'engineering/patches/backfill_bell_fault_severity_v1.py'
        tree = ast.parse(source.read_text())
        tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.Assign))]
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                node.decorator_list = []
        self.row = Row(name='existing', asset='IS532', pin='PIN', fault_code='5904.5',
                       occurred_at=datetime(2026, 12, 2), severity='', fault_source='')
        self.frappe = SimpleNamespace(
            enqueue=Mock(), db=Mock(), get_all=Mock(return_value=[self.row]),
            get_single=Mock(return_value=SimpleNamespace(enabled=1, fault_codes_enabled=1)),
        )
        self.frappe.db.get_value.return_value = self.row
        def parse(data):
            return dict(fault_code=data['CodeIdentifier'], severity=data.get('CodeSeverity', ''),
                        fault_source=data.get('CodeSource', ''))
        self.fetch = Mock(return_value=[self.event()])
        from collections import defaultdict
        self.ns = dict(frappe=self.frappe, get_datetime=lambda value: value,
                       timedelta=timedelta, timezone=timezone, defaultdict=defaultdict,
                       BellAdditionalError=ValueError, _credentials=Mock(return_value='secret'),
                       _fetch_events=self.fetch, _diagnostic_fault_fields=parse)
        exec(compile(tree, str(source), 'exec'), self.ns)

    def event(self, severity='Medium', controller='TCU', code='5904.5'):
        return (datetime(2026, 12, 2), dict(CodeIdentifier=code,
                CodeSeverity=severity, CodeSource=controller), '<original/>')

    def test_patch_queues_after_commit(self):
        self.ns['execute']()
        self.assertTrue(self.frappe.enqueue.call_args.kwargs['enqueue_after_commit'])

    def test_fills_only_new_fields_without_changing_originals(self):
        result = self.ns['_guarded_run']()
        self.assertEqual(result['updated'], 1)
        self.frappe.db.set_value.assert_called_once_with(
            'Bell Equipment Fault Codes', 'existing',
            {'severity': 'Medium', 'fault_source': 'TCU'}, update_modified=False)
        self.assertEqual(self.fetch.call_args.args[3:5], ('DiagnosticTroubleCode', 'FaultCode'))

    def test_preserves_existing_severity(self):
        self.row['severity'] = 'High'
        self.ns['_guarded_run']()
        self.assertEqual(self.frappe.db.set_value.call_args.args[2], {'fault_source': 'TCU'})

    def test_completed_rows_require_no_api_calls(self):
        self.row.update(severity='High', fault_source='TCU')
        self.ns['_guarded_run']()
        self.fetch.assert_not_called()

    def test_conflicting_matches_are_not_guessed(self):
        self.fetch.return_value.append(self.event(severity='High'))
        self.assertEqual(self.ns['_guarded_run']()['ambiguous'], 1)
        self.frappe.db.set_value.assert_not_called()

    def test_different_fault_is_not_matched(self):
        self.fetch.return_value = [self.event(code='different')]
        self.assertEqual(self.ns['_guarded_run']()['unmatched'], 1)
        self.frappe.db.set_value.assert_not_called()

    def test_404_is_visible_and_other_machines_still_progress(self):
        second = Row(self.row, name='second', asset='IS542', pin='OTHER')
        self.frappe.get_all.return_value.append(second)
        self.fetch.side_effect = [ValueError('Bell request failed (HTTP 404).'), [self.event()]]
        self.frappe.db.get_value.return_value = second
        result = self.ns['_guarded_run']()
        self.assertFalse(result['ok'])
        self.assertIn('404', result['failures'][0]['error'])
        self.assertEqual(result['updated'], 1)

    def test_save_failure_rolls_back(self):
        self.frappe.db.set_value.side_effect = RuntimeError('private details')
        result = self.ns['_guarded_run']()
        self.assertEqual(result['updated'], 0)
        self.assertEqual(result['failures'][0]['error'], 'RuntimeError')
        self.frappe.db.rollback.assert_called_once()

    def test_disabled_integration_does_not_call_bell(self):
        self.frappe.get_single.return_value.enabled = 0
        self.assertFalse(self.ns['_guarded_run']()['ok'])
        self.fetch.assert_not_called()

    def test_timezone_identity(self):
        local = datetime(2026, 12, 2, 2, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(self.ns['utc_naive'](local), datetime(2026, 12, 2))


if __name__ == '__main__':
    unittest.main()
