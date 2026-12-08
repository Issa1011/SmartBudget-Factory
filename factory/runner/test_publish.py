"""Commit og push testes mod lokale repositories; ingen GitHub-kald."""

from pathlib import Path
import subprocess
from threading import Lock
import unittest
from unittest.mock import Mock, patch

from factory.runner import agent, publish
import test_git


class PublishTests(unittest.TestCase):
    git = test_git.GitTests.git
    commit = test_git.GitTests.commit
    prepare = test_git.GitTests.prepare

    def setUp(self):
        test_git.GitTests.setUp(self)
        self.workspace, self.base = self.prepare()
        self.git(self.workspace, "config", "user.name", "Runner Test")
        self.git(self.workspace, "config", "user.email", "runner@example.invalid")
        self.task = {"workspace": str(self.workspace), "issue_number": 2, "title": "Register expenses"}
        self.result = {"outcome": "completed", "base_commit": self.base}
        (self.workspace / "smartbudget/app.py").write_text("new implementation")
        self.tests = patch.object(publish, "run_tests", return_value={
            "returncode": 0, "stdout": "24 passed", "stderr": "", "timed_out": False}).start()

    def perform(self):
        publish.publish_task(self.task, self.result, agent.git, agent.check_changes,
                             agent.validate_workspace, self.source)

    def assert_not_committed(self):
        self.assertEqual(self.git(self.workspace, "rev-parse", "HEAD"), self.base)
        self.assertEqual(self.git(self.remote, "branch", "--list", "issue-2"), "")

    def test_completed_commits_and_pushes_only_issue_branch(self):
        main = self.git(self.remote, "rev-parse", "main")
        self.perform()
        self.assertEqual(self.result["branch"], "issue-2")
        self.assertTrue(self.result["pushed"])
        self.assertEqual(self.git(self.remote, "rev-parse", "issue-2"), self.result["commit_hash"])
        self.assertEqual(self.git(self.remote, "rev-parse", "main"), main)
        self.assertEqual(self.result["tests"]["stdout"], "24 passed")
        self.assertIn("Register expenses", self.git(self.workspace, "log", "-1", "--format=%s"))

    def test_artifacts_and_credentials_are_not_committed_even_if_staged(self):
        for name in ("db.sqlite3", "credentials.json", ".env", ".venv/lib.py", "__pycache__/cache.pyc"):
            path = self.workspace / "smartbudget" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("local data")
            self.git(self.workspace, "add", "-f", str(path))
        self.perform()
        committed = self.git(self.workspace, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD")
        self.assertEqual(committed, "smartbudget/app.py")
        self.assertTrue((self.workspace / "smartbudget/db.sqlite3").exists())

    def test_no_project_changes_does_not_create_empty_commit(self):
        (self.workspace / "smartbudget/app.py").write_text("original")
        with self.assertRaisesRegex(RuntimeError, "No relevant"):
            self.perform()
        self.assert_not_committed()

    def test_unusually_named_virtual_environment_is_excluded(self):
        directory = self.workspace / "smartbudget/python-env"
        directory.mkdir()
        (directory / "pyvenv.cfg").write_text("home = /python")
        (directory / "library.py").write_text("not project code")
        self.perform()
        names = self.git(self.workspace, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD")
        self.assertEqual(names, "smartbudget/app.py")

    def test_test_failure_prevents_commit_and_push(self):
        self.tests.return_value = {"returncode": 1, "stdout": "1 failed", "stderr": "failure", "timed_out": False}
        with self.assertRaisesRegex(RuntimeError, "tests failed"):
            self.perform()
        self.assertEqual(self.result["tests"]["stdout"], "1 failed")
        self.assert_not_committed()

    def test_timeout_prevents_commit(self):
        self.tests.return_value = {"returncode": -9, "stdout": "partial", "stderr": "", "timed_out": True}
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.perform()
        self.assert_not_committed()

    def test_wrong_branch_prevents_commit(self):
        self.git(self.workspace, "switch", "main")
        with self.assertRaisesRegex(RuntimeError, "issue branch"):
            self.perform()
        self.tests.assert_not_called()
        self.assert_not_committed()

    def test_outside_change_prevents_commit(self):
        (self.workspace / "README.md").write_text("outside change")
        with self.assertRaisesRegex(RuntimeError, "outside smartbudget"):
            self.perform()
        self.assert_not_committed()

    def test_existing_remote_branch_is_not_overwritten(self):
        self.git(self.remote, "branch", "issue-2")
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            self.perform()
        self.assertEqual(self.git(self.remote, "rev-parse", "issue-2"), self.base)

    def test_commit_failure_does_not_push(self):
        original = agent.git
        def fail_commit(directory, *args):
            if "commit" in args:
                raise RuntimeError("Identity missing")
            return original(directory, *args)
        with patch.object(agent, "git", side_effect=fail_commit):
            with self.assertRaisesRegex(RuntimeError, "Commit failed"):
                self.perform()
        self.assert_not_committed()

    def test_push_failure_preserves_commit_and_tests(self):
        original = agent.git
        def fail_push(directory, *args):
            if "push" in args:
                raise RuntimeError("Remote rejected")
            return original(directory, *args)
        with patch.object(agent, "git", side_effect=fail_push):
            with self.assertRaisesRegex(RuntimeError, "Push failed"):
                self.perform()
        self.assertIsNotNone(self.result["commit_hash"])
        self.assertFalse(self.result["pushed"])
        self.assertEqual(self.result["tests"]["returncode"], 0)
        self.assertEqual(self.git(self.remote, "branch", "--list", "issue-2"), "")

    def test_test_modifications_are_not_committed(self):
        def modify(workspace):
            (workspace / "smartbudget/app.py").write_text("changed during tests")
            return {"returncode": 0, "timed_out": False}
        self.tests.side_effect = modify
        with self.assertRaisesRegex(RuntimeError, "Tests modified"):
            self.perform()
        self.assert_not_committed()

    def test_retry_push_preserves_tested_commit_and_is_idempotent(self):
        original = agent.git
        def fail_push(directory, *args):
            if "push" in args:
                raise RuntimeError("Network unavailable")
            return original(directory, *args)
        with patch.object(agent, "git", side_effect=fail_push):
            with self.assertRaises(RuntimeError):
                self.perform()
        commit = self.result["commit_hash"]
        for _ in range(2):
            publish.retry_push(self.task, self.result, agent.git, agent.validate_workspace, self.source)
        self.assertTrue(self.result["pushed"])
        self.assertEqual(self.git(self.remote, "rev-parse", "issue-2"), commit)
        self.tests.assert_called_once()

    def test_secret_content_is_blocked(self):
        (self.workspace / "smartbudget/app.py").write_text('key = "ghp_example"')
        with self.assertRaisesRegex(RuntimeError, "credential"):
            self.perform()
        self.assert_not_committed()


class PublishDispatchTests(unittest.TestCase):
    def test_only_completed_publishes_and_errors_preserve_metadata(self):
        for outcome in ("completed", "question", "failed"):
            with self.subTest(outcome=outcome):
                task = {"task_id": "id"}
                result = {"outcome": outcome, "message": "Agent message"}
                error = "Agent failed" if outcome == "failed" else None
                with patch.object(agent, "execute_codex", return_value=(result, error)), patch.object(agent, "publish_task") as publish_mock:
                    agent.run_task("id", {"id": task}, Lock())
                self.assertEqual(publish_mock.call_count, int(outcome == "completed"))
                self.assertEqual(task["status"], {"completed": "completed", "question": "waiting_for_you", "failed": "failed"}[outcome])
        def publish_error(task, result, *args):
            result["tests"] = {"stdout": "1 failed"}
            raise RuntimeError("Tests failed")
        task = {"task_id": "id"}
        with patch.object(agent, "execute_codex", return_value=({"outcome": "completed"}, None)), patch.object(agent, "publish_task", side_effect=publish_error):
            agent.run_task("id", {"id": task}, Lock())
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["result"]["tests"]["stdout"], "1 failed")

    def test_retry_publication_does_not_run_codex_or_create_new_commit(self):
        previous_result = {"outcome": "completed", "commit_hash": "abc", "tests": {"returncode": 0}}
        task = {"retry_publish": previous_result}
        with patch.object(agent, "execute_codex") as codex, patch.object(agent, "retry_push") as retry, patch.object(agent, "publish_task") as new_commit:
            agent.run_task("id", {"id": task}, Lock())
        codex.assert_not_called()
        new_commit.assert_not_called()
        retry.assert_called_once()
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"]["commit_hash"], "abc")

    def test_credentials_not_in_child_environment(self):
        with patch.dict(publish.os.environ, {"RUNNER_API_KEY": "secret", "GH_TOKEN": "secret", "OPENAI_API_KEY": "secret"}):
            environment = publish.child_environment()
        self.assertNotIn("RUNNER_API_KEY", environment)
        self.assertNotIn("GH_TOKEN", environment)
        self.assertNotIn("OPENAI_API_KEY", environment)

    def test_missing_test_sandbox_blocks_execution(self):
        with patch.object(publish.shutil, "which", return_value=None), patch.object(publish.subprocess, "Popen") as process:
            with self.assertRaisesRegex(OSError, "sandbox-exec"):
                publish.run_tests(Path("/tmp"))
        process.assert_not_called()

    def test_test_process_timeout_kills_group(self):
        process = Mock(pid=12345, returncode=-9)
        process.communicate.side_effect = [subprocess.TimeoutExpired("pytest", 1800), ("partial", "")]
        with patch.object(publish.shutil, "which", return_value="/usr/bin/sandbox-exec"), patch.object(publish.subprocess, "Popen", return_value=process), patch.object(publish.os, "killpg") as kill:
            result = publish.run_tests(Path("/tmp"))
        self.assertTrue(result["timed_out"])
        kill.assert_called_once()


if __name__ == "__main__":
    unittest.main()
