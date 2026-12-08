"""Git-tests bruger kun midlertidige lokale repositories, aldrig GitHub."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from factory.runner import agent


class GitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.remote = self.root / "remote"
        self.remote.mkdir()
        self.git(self.remote, "init", "-b", "main")
        self.git(self.remote, "config", "user.name", "Test")
        self.git(self.remote, "config", "user.email", "test@example.invalid")
        (self.remote / "smartbudget").mkdir()
        (self.remote / "smartbudget/app.py").write_text("original")
        (self.remote / "README.md").write_text("original")
        (self.remote / ".gitignore").write_text("*.log\n")
        self.commit("Initial")
        self.source = self.root / "source"
        self.git(self.root, "clone", str(self.remote), str(self.source))
        self.workspaces = self.root / "workspaces"
        patch.object(agent, "REPOSITORY", self.source).start()
        patch.object(agent, "WORKSPACE_ROOT", self.workspaces).start()
        self.addCleanup(patch.stopall)

    def git(self, directory, *args):
        return subprocess.run(["git", *args], cwd=directory, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git(self.remote, "add", ".")
        self.git(self.remote, "commit", "-m", message)

    def prepare(self):
        workspace = Path(agent.prepare_workspace(2))
        return workspace, self.git(workspace, "rev-parse", "HEAD")

    def test_latest_main_and_independent_issue_branch(self):
        source_head = self.git(self.source, "rev-parse", "HEAD")
        (self.remote / "smartbudget/new.py").write_text("latest")
        self.commit("Latest")
        workspace, base = self.prepare()
        self.assertEqual(base, self.git(self.remote, "rev-parse", "main"))
        self.assertEqual(self.git(workspace, "branch", "--show-current"), "issue-2")
        self.assertTrue((workspace / ".git").is_dir())
        self.assertFalse((workspace / ".git/objects/info/alternates").exists())
        self.assertEqual(self.git(self.source, "rev-parse", "HEAD"), source_head)
        self.assertEqual(self.git(self.source, "branch", "--show-current"), "main")

    def test_existing_workspace_is_preserved(self):
        workspace, _ = self.prepare()
        (workspace / "smartbudget/app.py").write_text("unfinished")
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            agent.prepare_workspace(2)
        self.assertEqual((workspace / "smartbudget/app.py").read_text(), "unfinished")

    def test_existing_local_branch_is_rejected(self):
        self.git(self.source, "branch", "issue-2")
        with self.assertRaisesRegex(RuntimeError, "exists locally"):
            agent.prepare_workspace(2)

    def test_existing_remote_branch_is_rejected(self):
        self.git(self.remote, "branch", "issue-2")
        with self.assertRaisesRegex(RuntimeError, "exists on GitHub"):
            agent.prepare_workspace(2)

    def test_allowed_changes(self):
        workspace, base = self.prepare()
        (workspace / "smartbudget/app.py").write_text("updated")
        (workspace / "smartbudget/new.py").write_text("new")
        self.git(workspace, "add", "smartbudget")
        agent.check_changes(workspace, 2, base)

    def test_outside_changes_including_ignored_and_staged(self):
        workspace, base = self.prepare()
        for name in ("README.md", "new.txt", "hidden.log"):
            with self.subTest(name=name):
                path = workspace / name
                old = path.read_text() if path.exists() else None
                path.write_text("changed")
                with self.assertRaisesRegex(RuntimeError, "outside smartbudget"):
                    agent.check_changes(workspace, 2, base)
                if old is None:
                    path.unlink()
                else:
                    path.write_text(old)
        (workspace / "README.md").unlink()
        self.git(workspace, "add", "README.md")
        with self.assertRaisesRegex(RuntimeError, "outside smartbudget"):
            agent.check_changes(workspace, 2, base)

    def test_staged_outside_change_with_restored_working_file(self):
        workspace, base = self.prepare()
        path = workspace / "README.md"
        path.write_text("staged change")
        self.git(workspace, "add", "README.md")
        path.write_text("original")
        with self.assertRaisesRegex(RuntimeError, "outside smartbudget"):
            agent.check_changes(workspace, 2, base)

    def test_safe_resume_preserves_work_and_rejects_later_changes(self):
        workspace, base = self.prepare()
        path = workspace / "smartbudget/app.py"
        path.write_text("unfinished work")
        previous = {"status": "waiting_for_you", "workspace": str(workspace), "issue_number": 2,
                    "result": {"base_commit": base, "workspace_state": agent.workspace_state(workspace)}}
        self.assertEqual(agent.resume_workspace(previous), str(workspace))
        self.assertEqual(path.read_text(), "unfinished work")
        path.write_text("owner edits")
        with self.assertRaisesRegex(RuntimeError, "has changed"):
            agent.resume_workspace(previous)
        self.assertEqual(path.read_text(), "owner edits")

    def test_failed_retry_requires_unchanged_verified_workspace(self):
        workspace, base = self.prepare()
        previous = {"status": "failed", "workspace": str(workspace), "issue_number": 2,
                    "result": {}, "retry_checkpoint": {"base_commit": base,
                    "workspace_state": agent.workspace_state(workspace)}}
        self.assertEqual(agent.resume_workspace(previous), str(workspace))
        (workspace / "smartbudget/app.py").write_text("manual change")
        with self.assertRaisesRegex(RuntimeError, "has changed"):
            agent.resume_workspace(previous)
        previous["retry_checkpoint"] = None
        with self.assertRaisesRegex(RuntimeError, "checkpoint"):
            agent.resume_workspace(previous)

    def test_wrong_branch_is_rejected(self):
        workspace, base = self.prepare()
        self.git(workspace, "switch", "main")
        with self.assertRaisesRegex(RuntimeError, "issue branch"):
            agent.check_changes(workspace, 2, base)

    def test_symlink_is_rejected(self):
        workspace, base = self.prepare()
        (workspace / "smartbudget/link").symlink_to(self.source)
        with self.assertRaisesRegex(RuntimeError, "symbolic links"):
            agent.check_changes(workspace, 2, base)

    def test_unreachable_remote_has_readable_error(self):
        self.git(self.source, "remote", "set-url", "origin", str(self.root / "missing"))
        with self.assertRaisesRegex(RuntimeError, "Git failed"):
            agent.prepare_workspace(2)


if __name__ == "__main__":
    unittest.main()
