"""Flagged: ændrede eller slettede eksisterende tests advarer ejeren uden at blokere.

Alle Git-kald går til midlertidige lokale repositories; ingen GitHub eller Codex.
"""

from threading import Lock
import unittest
from unittest.mock import patch

from factory.runner import agent, publish, runner
import test_git


class FlagTests(unittest.TestCase):
    git = test_git.GitTests.git
    commit = test_git.GitTests.commit
    prepare = test_git.GitTests.prepare

    def setUp(self):
        test_git.GitTests.setUp(self)
        tests = self.remote / "smartbudget/tests"
        tests.mkdir()
        (tests / "test_existing.py").write_text("def test_existing():\n    assert 1 + 1 == 2\n")
        (tests / "test_other.py").write_text("def test_other():\n    assert True\n")
        (self.remote / "smartbudget/conftest.py").write_text("# shared fixtures\n")
        self.commit("Existing tests")
        self.workspace, self.base = self.prepare()
        self.git(self.workspace, "config", "user.name", "Runner Test")
        self.git(self.workspace, "config", "user.email", "runner@example.invalid")
        self.task = {"workspace": str(self.workspace), "issue_number": 2, "title": "Register expenses"}
        self.result = {"outcome": "completed", "base_commit": self.base}
        (self.workspace / "smartbudget/app.py").write_text("new implementation")
        self.tests = patch.object(publish, "run_tests", return_value={
            "returncode": 0, "stdout": "passed", "stderr": "", "timed_out": False}).start()

    def perform(self):
        publish.publish_task(self.task, self.result, agent.git, agent.check_changes,
                             agent.validate_workspace, self.source)

    def assert_published(self):
        self.assertTrue(self.result["pushed"])
        self.assertEqual(self.git(self.remote, "rev-parse", "issue-2"), self.result["commit_hash"])

    def test_modified_existing_test_is_flagged_but_published(self):
        (self.workspace / "smartbudget/tests/test_existing.py").write_text("def test_existing():\n    assert True\n")
        self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/tests/test_existing.py"])
        self.assert_published()

    def test_new_test_file_is_not_flagged(self):
        (self.workspace / "smartbudget/tests/test_new.py").write_text("def test_new():\n    assert True\n")
        self.git(self.workspace, "add", "smartbudget/tests/test_new.py")
        self.perform()
        self.assertEqual(self.result["flags"], [])
        self.assert_published()

    def test_deleted_existing_test_is_flagged_but_published(self):
        (self.workspace / "smartbudget/tests/test_existing.py").unlink()
        self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/tests/test_existing.py"])
        self.assert_published()
        committed = self.git(self.workspace, "diff-tree", "--no-commit-id", "--name-status", "-r", "HEAD")
        self.assertIn("D\tsmartbudget/tests/test_existing.py", committed)

    def test_modified_new_and_deleted_together(self):
        (self.workspace / "smartbudget/tests/test_existing.py").write_text("def test_existing():\n    pass\n")
        (self.workspace / "smartbudget/tests/test_new.py").write_text("def test_new():\n    assert True\n")
        (self.workspace / "smartbudget/tests/test_other.py").unlink()
        self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/tests/test_existing.py",
                                                "smartbudget/tests/test_other.py"])
        self.assert_published()

    def test_staged_only_deletion_is_flagged(self):
        # Filen findes stadig på disk, men agentens index sletter den: kun --cached ser ændringen.
        self.git(self.workspace, "rm", "--cached", "-q", "smartbudget/tests/test_existing.py")
        flags = publish.flagged_files(self.workspace, self.base, agent.git)
        self.assertEqual(flags, ["smartbudget/tests/test_existing.py"])

    def test_staged_and_unstaged_changes_are_both_seen(self):
        (self.workspace / "smartbudget/tests/test_existing.py").write_text("staged\n")
        self.git(self.workspace, "add", "smartbudget/tests/test_existing.py")
        (self.workspace / "smartbudget/tests/test_existing.py").write_text("def test_existing():\n    assert 1 + 1 == 2\n")
        # Arbejdsfilen svarer igen til base, men index indeholder stadig en ændring.
        self.assertEqual(publish.flagged_files(self.workspace, self.base, agent.git),
                         ["smartbudget/tests/test_existing.py"])

    def test_conftest_change_is_flagged(self):
        (self.workspace / "smartbudget/conftest.py").write_text("import pytest\n")
        self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/conftest.py"])

    def test_inherited_flags_are_kept_for_qa_revision(self):
        self.task["inherited_flags"] = ["smartbudget/tests/test_other.py"]
        self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/tests/test_other.py"])

    def test_flags_are_computed_even_when_tests_fail(self):
        self.tests.return_value = {"returncode": 1, "stdout": "1 failed", "stderr": "", "timed_out": False}
        (self.workspace / "smartbudget/tests/test_existing.py").unlink()
        with self.assertRaisesRegex(RuntimeError, "tests failed"):
            self.perform()
        self.assertEqual(self.result["flags"], ["smartbudget/tests/test_existing.py"])
        self.assertFalse(self.result["pushed"])

    def test_flags_reach_get_tasks_after_real_publication(self):
        def codex(task):
            (self.workspace / "smartbudget/tests/test_existing.py").write_text("def test_existing():\n    pass\n")
            return {"outcome": "completed", "message": "Done", "base_commit": self.base}, None
        runner.tasks.clear()
        self.addCleanup(runner.tasks.clear)
        runner.tasks["id"] = {**self.task, "task_id": "id", "status": "queued", "result": None, "error": None}
        with patch.object(agent, "execute_codex", side_effect=codex):
            agent.run_task("id", runner.tasks, Lock())
        with patch.dict("os.environ", {"RUNNER_API_KEY": "qa-key"}):
            response = runner.app.test_client().get("/tasks", headers={"X-API-Key": "qa-key"})
        task = response.json[0]
        self.assertEqual(task["status"], "completed")
        self.assertTrue(task["result"]["pushed"])
        self.assertEqual(task["result"]["flags"], ["smartbudget/tests/test_existing.py"])


class GuardedPathTests(unittest.TestCase):
    def test_paths(self):
        for name, expected in [
                ("smartbudget/tests/test_app.py", True),
                ("smartbudget/tests/data/fixture.json", True),
                ("smartbudget/conftest.py", True),
                ("conftest.py", True),
                (".github/workflows/ci.yml", True),
                ("smartbudget/.github/settings.yml", True),
                ("smartbudget/app.py", False),
                ("smartbudget/test_helpers.py", False),
                ("smartbudget/github_notes.md", False)]:
            with self.subTest(name=name):
                self.assertEqual(publish.guarded_path(name), expected)


class InheritedFlagTests(unittest.TestCase):
    def test_only_published_flags_are_inherited(self):
        self.assertEqual(runner.inherited_flags(None), [])
        completed = {"status": "completed", "inherited_flags": ["a"], "result": {"pushed": True, "flags": ["b"]}}
        self.assertEqual(runner.inherited_flags(completed), ["a", "b"])
        unpublished = {"status": "failed", "inherited_flags": ["a"], "result": {"pushed": False, "flags": ["c"]}}
        self.assertEqual(runner.inherited_flags(unpublished), ["a"])

    def test_qa_attempt_exposes_inherited_flags(self):
        runner.tasks.clear()
        self.addCleanup(runner.tasks.clear)
        payload = {"issue_number": 9, "title": "Overview", "specification": "Approved specification"}
        runner.tasks["old"] = {**payload, "task_id": "old", "status": "completed", "workspace": "/tmp/example",
                               "clarifications": [], "inherited_flags": [],
                               "result": {"commit_hash": "abc", "pushed": True,
                                          "flags": ["smartbudget/tests/test_app.py"]}}
        with patch.dict("os.environ", {"RUNNER_API_KEY": "qa-key"}), \
                patch.object(runner, "resume_workspace", return_value="/tmp/example"), \
                patch.object(runner, "Thread"):
            response = runner.app.test_client().post(
                "/tasks", headers={"X-API-Key": "qa-key"},
                json={**payload, "previous_task_id": "old", "owner_answer": "Fix empty data"})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json["inherited_flags"], ["smartbudget/tests/test_app.py"])


if __name__ == "__main__":
    unittest.main()
