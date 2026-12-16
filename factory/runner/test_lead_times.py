"""Lead times and the generated metrics documents, using saved GitHub events only (no network)."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from factory.runner import lead_times, metrics

FIXTURES = Path(__file__).with_name('fixtures')
ROOT = Path(__file__).resolve().parents[2]
SAVED = {int(k): v for k, v in json.loads((FIXTURES / 'github-label-events.json').read_text())['issues'].items()}
GENERATED = '2026-12-17T12:00:00+01:00'


def saved_events(issue):
    return lead_times.parse_gh_lines('\n'.join(json.dumps(e) for e in SAVED.get(issue, [])))


class LeadTimeTests(TestCase):
    def test_fetch_uses_read_only_gh_api_and_parses_lines(self):
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            text = '\n'.join(json.dumps(e) for e in SAVED[11]) + '\n'
            return subprocess.CompletedProcess(args, 0, stdout=text, stderr='')

        events = lead_times.fetch_label_events('owner/repo', 11, run=fake_run)
        self.assertEqual(calls[0][:4], ['gh', 'api', '--paginate', 'repos/owner/repo/issues/11/events?per_page=100'])
        self.assertNotIn('--method', calls[0])
        self.assertEqual({e['label'] for e in events}, set(lead_times.STATUS_LABELS))
        self.assertEqual(events, sorted(events, key=lambda e: e['created_at']))

    def test_fetch_failure_is_reported(self):
        def failing(args, **kwargs):
            return subprocess.CompletedProcess(args, 1, stdout='', stderr='HTTP 404')
        with self.assertRaisesRegex(RuntimeError, 'issue #5'):
            lead_times.fetch_label_events('owner/repo', 5, run=failing)

    def test_saved_issue_9_counts_from_first_approved_and_first_your_qa(self):
        lt = lead_times.issue_lead_times(saved_events(9))
        self.assertEqual(lt['first_approved_at'], '2026-12-15T10:57:14Z')
        self.assertEqual(lt['first_your_qa_at'], '2026-12-15T11:02:54Z')
        self.assertEqual(lt['approved_to_first_your_qa_seconds'], 340)
        self.assertEqual(lt['approved_to_done_seconds'], 28840)
        self.assertEqual(lt['building_labels'], 3)

    def test_missing_approved_or_done_is_none_not_zero(self):
        events = [{'event': 'labeled', 'label': 'Your QA', 'created_at': '2026-01-01T10:00:00Z'},
                  {'event': 'labeled', 'label': 'Approved', 'created_at': '2026-01-01T11:00:00Z'}]
        lt = lead_times.issue_lead_times(events)
        self.assertIsNone(lt['approved_to_first_your_qa_seconds'])  # Your QA before approval is ignored.
        self.assertIsNone(lt['approved_to_done_seconds'])
        self.assertIsNone(lead_times.issue_lead_times([])['first_approved_at'])

    def test_summary_median_mean_and_missing(self):
        rows = {1: {'approved_to_first_your_qa_seconds': 60, 'approved_to_done_seconds': None},
                2: {'approved_to_first_your_qa_seconds': 180, 'approved_to_done_seconds': 600},
                3: {'approved_to_first_your_qa_seconds': 600, 'approved_to_done_seconds': 900}}
        s = lead_times.summary(rows)
        self.assertEqual(s['approved_to_first_your_qa_seconds'], {'count': 3, 'missing_issues': [], 'median': 180, 'mean': 280})
        self.assertEqual(s['approved_to_done_seconds'], {'count': 2, 'missing_issues': [1], 'median': 750, 'mean': 750})

    def test_duration_format(self):
        self.assertEqual(lead_times.format_duration(None), '–')
        self.assertEqual(lead_times.format_duration(340), '0:06')
        self.assertEqual(lead_times.format_duration(2 * 86400 + 3 * 3600 + 15 * 60), '2 d 3:15')


class MetricsDocumentTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        env = patch.dict(os.environ, {'FACTORY_METRICS_DB': temp.name + '/metrics.sqlite3'})
        env.start()
        self.addCleanup(env.stop)
        metrics.import_history(json.loads((ROOT / 'factory' / 'metrics-history.json').read_text()))

    def test_documents_match_saved_report_format(self):
        events = {issue: saved_events(issue) for issue in SAVED}
        doc = metrics.write_docs(self.dir, events, GENERATED)
        markdown = (self.dir / 'metrics.md').read_text()
        self.assertEqual(markdown, (FIXTURES / 'metrics-expected.md').read_text())
        data = json.loads((self.dir / 'metrics.json').read_text())
        self.assertEqual(data, json.loads(json.dumps(doc)))
        self.assertEqual(data['generated_at'], GENERATED)
        self.assertEqual(data['tasks_done'], 5)
        task9 = next(t for t in data['tasks'] if t['issue_number'] == 9)
        self.assertEqual(task9['lead_times']['approved_to_first_your_qa_seconds'], 340)
        self.assertEqual(data['lead_time_summary']['approved_to_done_seconds']['count'], 5)

    def test_missing_events_are_disclosed(self):
        metrics.write_docs(self.dir, {}, GENERATED)
        markdown = (self.dir / 'metrics.md').read_text()
        self.assertIn('Approved → Done: ingen målinger', markdown)
        self.assertIn('| #11 | ja | ja | 1 | 0 | 0 | 0 | 0 | 0 | 135.758 | – | – |', markdown)
