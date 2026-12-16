"""Durability, retry accounting and explicit gaps, using temporary SQLite only."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from factory.runner import metrics
from factory.runner.runner import app
from factory.runner import runner, agent


class MetricsTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {'FACTORY_METRICS_DB': temp.name + '/metrics.sqlite3',
                                     'RUNNER_API_KEY': 'fixture-only'})
        env.start()
        self.addCleanup(env.stop)
        self.task = dict(task_id='first', issue_number=9001, status='completed',
                         attempt_kind='initial', request_id='request-1',
                         started_at='2026-01-01T10:00:00+00:00', finished_at='2026-01-01T10:01:00+00:00')

    def test_concurrent_replays_and_new_process(self):
        metrics.record_task(self.task)
        event = dict(event_id='delivered', kind='done', issue_number=9001)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: metrics.record_event(event), range(30)))
        metrics.record_task(self.task)
        metrics.record_event({**event, 'event_id': 'another-delivery'})
        data = json.loads(subprocess.check_output([sys.executable, '-m', 'factory.runner.metrics', '--json']))
        self.assertEqual(data['tasks_done'], 1)
        self.assertEqual(data['done_first_run'], 1)
        self.assertEqual(data['totals']['runtime_seconds']['known'], 60)
        self.assertEqual(data['totals']['attempts']['known'], 1)
        self.assertTrue(metrics.has_request('request-1'))

    def test_questions_retry_and_qa_are_distinct(self):
        for i, (kind, status) in enumerate([('initial', 'waiting_for_you'), ('answer', 'failed'),
                                          ('retry', 'completed'), ('qa', 'completed')]):
            task = {**self.task, 'task_id': str(i), 'request_id': str(i), 'status': status, 'attempt_kind': kind}
            metrics.record_task(task)
            metrics.record_task(task)
        for _ in range(2):
            metrics.record_event(dict(event_id='stuck:runner:1', issue_number=9001, kind='stuck'))
            metrics.record_event(dict(event_id='done', issue_number=9001, kind='done'))
        data = metrics.report()
        for key in ('questions', 'stuck', 'retries', 'qa_iterations'):
            self.assertEqual(data['totals'][key]['known'], 1, key)
        self.assertEqual(data['done_first_run'], 0)
        self.assertEqual(data['first_run_unknown'], [])
        self.assertEqual(data['totals']['attempts']['known'], 3)
        self.assertEqual(data['totals']['answers']['known'], 1)
        self.assertEqual(data['totals']['runtime_seconds']['known'], 240)

    def test_answer_to_question_keeps_first_run(self):
        for i, (kind, status) in enumerate([('initial', 'waiting_for_you'), ('answer', 'completed')]):
            metrics.record_task({**self.task, 'task_id': str(i), 'request_id': str(i),
                                 'status': status, 'attempt_kind': kind})
        metrics.record_event(dict(event_id='done', issue_number=9001, kind='done'))
        data = metrics.report()
        self.assertEqual(data['done_first_run'], 1)
        self.assertEqual(data['tasks'][0]['known']['attempts'], 1)
        self.assertEqual(data['tasks'][0]['known']['answers'], 1)
        self.assertEqual(data['tasks'][0]['known']['questions'], 1)

    def test_history_import_is_repeatable_and_keeps_unknowns(self):
        history = json.loads((Path(__file__).parents[1] / 'metrics-history.json').read_text())
        metrics.import_history(history)
        first = metrics.report()
        metrics.import_history(history)
        self.assertEqual(metrics.report(), first)
        self.assertEqual(first['tasks_done'], 5)
        self.assertEqual(first['done_first_run'], 1)
        # #7: the answer no longer counts as a second try, and its attempt history is incomplete.
        self.assertEqual(first['first_run_unknown'], [2, 3, 7])
        self.assertEqual(first['totals']['answers']['known'], 1)
        self.assertEqual(first['totals']['questions']['known'], 1)
        self.assertEqual(first['totals']['stuck']['known'], 5)
        self.assertEqual(first['totals']['runtime_seconds']['missing_issues'], [2, 3, 7])

    def test_incomplete_worker_does_not_invent_runtime(self):
        metrics.record_task({**self.task, 'status': 'queued', 'started_at': None, 'finished_at': None})
        self.assertEqual(metrics.report()['totals']['runtime_seconds']['missing_issues'], [9001])
        self.assertEqual(metrics.report()['tasks_done'], 0)

    def test_metrics_api_requires_key_and_valid_identity(self):
        client = app.test_client()
        self.assertEqual(client.get('/metrics', headers={'X-API-Key': 'wrong'}).status_code, 401)
        headers = {'X-API-Key': 'fixture-only'}
        self.assertEqual(client.post('/metrics/events', json={'kind': 'approve'}, headers=headers).status_code, 400)
        event = dict(event_id='same', issue_number=9001, kind='stuck')
        self.assertEqual(client.post('/metrics/events', json=event, headers=headers).status_code, 200)
        self.assertEqual(client.post('/metrics/events', json={**event, 'issue_number': 9002}, headers=headers).status_code, 400)
        self.assertEqual(client.get('/metrics', headers=headers).json['totals']['stuck']['known'], 1)

    def test_real_acceptance_and_worker_hooks_record_question(self):
        runner.tasks.clear()
        self.addCleanup(runner.tasks.clear)
        payload = dict(issue_number=9001, title='Fixture', specification='Synthetic scope', request_id='request-1')
        with patch.object(runner, 'prepare_workspace', return_value='/tmp/fixture'), patch.object(runner, 'Thread'):
            response = app.test_client().post('/tasks', json=payload, headers={'X-API-Key': 'fixture-only'})
        self.assertEqual(response.status_code, 202)
        tid = response.json['task_id']
        self.assertEqual(metrics.report()['totals']['attempts']['known'], 1)
        with patch.object(agent, 'execute_codex', return_value=({'outcome': 'question', 'message': 'Which category?'}, None)):
            agent.run_task(tid, runner.tasks, runner.tasks_lock)
        data = metrics.report()
        self.assertEqual(data['totals']['questions']['known'], 1)
        self.assertEqual(data['totals']['runtime_seconds']['missing_issues'], [])
        runner.tasks.clear()  # Simulate lost in-memory history after restart.
        with patch.object(runner, 'prepare_workspace') as prepare, patch.object(runner, 'Thread') as thread:
            response = app.test_client().post('/tasks', json=payload, headers={'X-API-Key': 'fixture-only'})
        self.assertEqual(response.status_code, 409)
        prepare.assert_not_called()
        thread.assert_not_called()
        self.assertEqual(metrics.report()['totals']['attempts']['known'], 1)
