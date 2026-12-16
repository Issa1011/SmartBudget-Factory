"""Issue-9 fault switch tests use temporary local repositories only."""
from pathlib import Path
from threading import Lock
from unittest import TestCase
from unittest.mock import patch
import tempfile

from factory.runner import agent, runner
import test_git


class ControlledFailureTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.marker=Path(self.temp.name)/'issue-9.enabled'
        self.marker.touch()
        self.env=patch.dict('os.environ',{'RUNNER_ISSUE_9_FAULT_FILE':str(self.marker)})
        self.env.start();self.addCleanup(self.env.stop)

    def test_only_issue_9_fails_before_agent_launch(self):
        with patch.object(agent,'_execute_codex') as execute:
            with self.assertRaisesRegex(RuntimeError,'CONTROLLED-TEST issue #9'):
                agent.execute_codex({'issue_number':9})
            execute.assert_not_called()
            for issue in (2,3,7,10):agent.execute_codex({'issue_number':issue})
            self.assertEqual(execute.call_count,4)

    def test_removal_disables_fault_without_restart(self):
        self.marker.unlink()
        self.assertFalse(agent.issue9_fault_enabled())
        with patch.object(agent,'_execute_codex') as execute:
            agent.execute_codex({'issue_number':9})
            execute.assert_called_once()

    def test_unconfigured_runner_is_unaffected(self):
        with patch.dict('os.environ',{'RUNNER_ISSUE_9_FAULT_FILE':''}):
            self.assertFalse(agent.issue9_fault_enabled())
            with patch.object(agent,'_execute_codex') as execute:
                agent.execute_codex({'issue_number':9})
                execute.assert_called_once()

    def test_health_shows_armed_issue_but_not_private_path(self):
        with patch.dict('os.environ',{'RUNNER_API_KEY':'qa-key'}):
            client=runner.app.test_client()
            response=client.get('/health',headers={'X-API-Key':'qa-key'})
            self.assertEqual(response.json,{'status':'ok','controlled_test':{'issue_number':9,'enabled':True}})
            self.marker.unlink()
            self.assertEqual(client.get('/health',headers={'X-API-Key':'qa-key'}).json,{'status':'ok'})


class ControlledCheckpointTests(TestCase):
    setUp=test_git.GitTests.setUp
    git=test_git.GitTests.git
    commit=test_git.GitTests.commit

    def test_real_local_git_checkpoint_survives_fault_and_can_resume(self):
        workspace=Path(agent.prepare_workspace(9))
        before=self.git(workspace,'rev-parse','HEAD')
        marker=self.root/'issue-9.enabled';marker.touch()
        task={'task_id':'fixture-only','issue_number':9,'workspace':str(workspace)}
        with patch.dict('os.environ',{'RUNNER_ISSUE_9_FAULT_FILE':str(marker)}),patch.object(agent,'_execute_codex') as execute,patch.object(agent,'publish_task') as publish:
            agent.run_task('fixture-only',{'fixture-only':task},Lock())
            self.assertEqual(task['status'],'failed')
            self.assertIn('CONTROLLED-TEST issue #9',task['error'])
            self.assertIsNotNone(task['retry_checkpoint'])
            execute.assert_not_called();publish.assert_not_called()
            self.assertEqual(self.git(workspace,'status','--porcelain'),'')
            self.assertEqual(self.git(workspace,'rev-parse','HEAD'),before)
            marker.unlink()
            self.assertEqual(agent.resume_workspace(task),str(workspace))
            self.assertFalse(agent.issue9_fault_enabled())
