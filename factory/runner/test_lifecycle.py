"""Failure recovery, QA and shared timeout regressions; no external services."""
from pathlib import Path
from threading import Lock
from time import monotonic
from unittest import TestCase
from unittest.mock import patch
import subprocess
import tempfile
import sys

from factory.runner import runner, agent, publish, deadline
import test_publish


class LifecycleTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.env=patch.dict('os.environ',{'RUNNER_API_KEY':'qa-key', 'FACTORY_METRICS_DB':temp.name+'/metrics.sqlite3'}); self.env.start()
        self.addCleanup(self.env.stop)
        runner.tasks.clear(); self.addCleanup(runner.tasks.clear)
        self.client=runner.app.test_client()
        self.headers={'X-API-Key':'qa-key'}
        self.payload={'issue_number':9,'title':'Overview','specification':'Approved specification'}
        self.previous={**self.payload,'task_id':'old','status':'completed','workspace':'/tmp/example',
                       'result':{'commit_hash':'abc','pushed':True},'clarifications':[]}
        runner.tasks['old']=self.previous

    def post(self,path,payload):return self.client.post(path,json=payload,headers=self.headers)

    def test_completed_requires_feedback(self):
        response=self.post('/tasks',{**self.payload,'previous_task_id':'old'})
        self.assertEqual(response.status_code,400)

    def test_qa_creates_new_attempt_with_remote_guard_and_idempotency(self):
        payload={**self.payload,'previous_task_id':'old','owner_answer':'Correct empty data','request_id':'comment:17'}
        with patch.object(runner,'resume_workspace',return_value='/tmp/example'),patch.object(runner,'Thread'):
            first=self.post('/tasks',payload)
            second=self.post('/tasks',payload)
            changed=self.post('/tasks',{**payload,'owner_answer':'Different'})
        self.assertEqual(first.status_code,202);self.assertEqual(second.status_code,200)
        self.assertEqual(first.json['task_id'],second.json['task_id'])
        self.assertEqual(first.json['expected_remote_commit'],'abc')
        self.assertEqual(first.json['clarifications'][-1]['answer'],'Correct empty data')
        self.assertEqual(changed.status_code,409)
        self.assertEqual(len(runner.tasks),2)

    def test_drop_preserves_history_and_prevents_retry(self):
        self.previous['status']='failed';self.previous['error']='failure'
        with tempfile.TemporaryDirectory() as directory:
            artifact=Path(directory)/'unfinished.py'
            artifact.write_text('preserve unfinished work\n')
            self.previous['workspace']=directory
            before=artifact.read_bytes()
            self.assertEqual(self.client.post('/tasks/old/drop',json={}).status_code,401)
            self.assertEqual(self.previous['status'],'failed')
            self.assertEqual(self.post('/tasks/old/drop',{}).status_code,200)
            self.assertEqual(self.post('/tasks/old/drop',{}).status_code,200)
            self.assertEqual(self.previous['workspace'],directory)
            self.assertEqual(self.previous['error'],'failure')
            with patch.object(runner,'resume_workspace') as resume, patch.object(runner,'Thread') as thread:
                self.assertEqual(self.post('/tasks',{**self.payload,'previous_task_id':'old'}).status_code,409)
                resume.assert_not_called();thread.assert_not_called()
            self.assertEqual(artifact.read_bytes(),before)
            self.assertEqual(len(runner.tasks),1)

    def test_preparation_and_worker_use_the_same_deadline(self):
        runner.tasks.clear()
        clock=[100.0]
        def prepare(_):
            self.assertEqual(deadline.remaining(),1800)
            clock[0]+=120
            return '/tmp/example'
        with patch.object(runner,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(deadline,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(runner,'prepare_workspace',side_effect=prepare), \
             patch.object(runner,'Thread'):
            response=self.post('/tasks',self.payload)
            self.assertEqual(response.status_code,202)
            task=runner.tasks[response.json['task_id']]
            self.assertEqual(task['deadline_monotonic'],1900)
            def work(*_):
                self.assertEqual(deadline.remaining(),1680)
                clock[0]=1900
                with self.assertRaises(TimeoutError):deadline.remaining()
            with patch.object(agent,'_run_task',side_effect=work):
                agent.run_task(task['task_id'],runner.tasks,runner.tasks_lock)

    def test_active_or_superseded_attempt_cannot_be_dropped(self):
        for fields in [{'status':'running'},{'status':'failed','resumed_by':'new'}]:
            self.previous.update(fields)
            self.assertEqual(self.post('/tasks/old/drop',{}).status_code,409)

    def test_budget_is_shared_across_phases(self):
        with patch.object(deadline,'monotonic',return_value=100):
            with deadline.scope(110):
                self.assertEqual(deadline.remaining(1800),10)
                with patch.object(deadline,'monotonic',return_value=107):
                    self.assertEqual(deadline.remaining(1800),3)
                with patch.object(deadline,'monotonic',return_value=110):
                    with self.assertRaises(TimeoutError):deadline.remaining()
        self.assertEqual(deadline.remaining(),1800)

    def test_expired_task_never_runs_agent_or_publishes(self):
        task={'task_id':'id','deadline_monotonic':monotonic()-1}
        with patch.object(agent,'execute_codex') as codex,patch.object(agent,'publish_task') as pub:
            agent.run_task('id',{'id':task},Lock())
        self.assertEqual(task['status'],'failed');codex.assert_not_called();pub.assert_not_called()

    def test_git_process_timeout_uses_remaining_budget(self):
        with tempfile.TemporaryDirectory() as d:
            executable=Path(d)/'git'
            executable.write_text('#!/bin/sh\nsleep 30\n');executable.chmod(0o700)
            with patch.dict('os.environ',{'PATH':d+':/bin:/usr/bin'}):
                start=monotonic()
                with deadline.scope(start+0.15):
                    with self.assertRaisesRegex(RuntimeError,'timed out'):agent.git(d,'status')
                self.assertLess(monotonic()-start,2)


class QAIntegrationTests(TestCase):
    setUp = test_publish.PublishTests.setUp
    git = test_publish.PublishTests.git
    commit = test_publish.PublishTests.commit
    prepare = test_publish.PublishTests.prepare
    perform = test_publish.PublishTests.perform
    # Inherits publication safeguards and exercises actual local Git fast-forward.
    def test_qa_round_trip_and_push_retry(self):
        self.perform()
        previous_commit=self.result['commit_hash']
        previous={'workspace':str(self.workspace),'issue_number':2,'status':'completed',
                  'retry_checkpoint':{'base_commit':previous_commit,'workspace_state':agent.workspace_state(self.workspace)}}
        self.assertEqual(agent.resume_workspace(previous),str(self.workspace))
        (self.workspace/'smartbudget/app.py').write_text('QA revision')
        self.task['expected_remote_commit']=previous_commit
        self.result={'outcome':'completed','base_commit':previous_commit}
        original=agent.git
        def fail_push(directory,*args):
            if 'push' in args:raise RuntimeError('Temporary network error')
            return original(directory,*args)
        with patch.object(agent,'git',side_effect=fail_push):
            with self.assertRaisesRegex(RuntimeError,'Push failed'):self.perform()
        publish.retry_push(self.task,self.result,agent.git,agent.validate_workspace,self.source)
        self.assertTrue(self.result['pushed'])
        self.assertNotEqual(previous_commit,self.result['commit_hash'])
        self.assertEqual(self.git(self.remote,'rev-parse','issue-2'),self.result['commit_hash'])
        self.assertEqual(self.git(self.remote,'rev-parse','main'),self.base)
