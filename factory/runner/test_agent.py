"""Ingen test starter en rigtig Codex-proces."""

import json
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from factory.runner import agent


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.task = {"workspace": self.directory.name, "issue_number": 2,
                     "title": "Expense registration", "specification": "Validate input"}
        self.process = Mock(pid=12345, returncode=0)
        self.process.communicate.return_value = ("Done", "Diagnostic")
        # Disse tests dækker host-tilstand; docker-tilstand testes i test_agent_docker.py.
        patch.dict(agent.os.environ, {"FACTORY_AGENT_MODE": "host"}).start()
        self.validation = patch.object(agent, "validate_workspace").start()
        patch.object(agent, "git", return_value="base-commit").start()
        self.change_check = patch.object(agent, "check_changes").start()
        patch.object(agent, "workspace_state", return_value="fingerprint").start()
        self.answer = {"outcome": "completed", "message": "Implemented and tested"}
        def launch(command, **kwargs):
            Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(self.answer))
            return self.process
        self.popen = patch.object(agent.subprocess, "Popen", side_effect=launch).start()
        patch.object(agent.shutil, "which", return_value="/usr/bin/codex").start()
        self.addCleanup(patch.stopall)

    def test_command_prompt_and_output(self):
        result, error = agent.execute_codex(self.task)
        self.assertIsNone(error)
        self.assertEqual(result["outcome"], "completed")
        self.assertEqual(result["message"], "Implemented and tested")
        args, kwargs = self.popen.call_args
        command = args[0]
        self.assertEqual(command[1], "exec")
        self.assertIn("workspace-write", command)
        self.assertIn('approval_policy="never"', command)
        self.assertIn("--ignore-user-config", command)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", command)
        self.assertEqual(kwargs["cwd"], Path(self.directory.name).resolve())
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("shell", kwargs)
        call = self.process.communicate.call_args.kwargs
        self.assertEqual(call["timeout"], 1800)
        for value in ("Expense registration", "Validate input", '"issue_number": 2'):
            self.assertIn(value, call["input"])

    def test_question_and_owner_answer_in_prompt(self):
        self.answer = {"outcome": "question", "message": "Which categories are required?"}
        self.task["clarifications"] = [{"question": "Currency?", "answer": "DKK"}]
        result, error = agent.execute_codex(self.task)
        self.assertIsNone(error)
        self.assertEqual(result["outcome"], "question")
        self.assertEqual(result["workspace_state"], "fingerprint")
        prompt = self.process.communicate.call_args.kwargs["input"]
        self.assertIn("DKK", prompt)
        self.assertIn("Never guess", prompt)

    def test_structured_failure(self):
        self.answer = {"outcome": "failed", "message": "Cannot implement"}
        result, error = agent.execute_codex(self.task)
        self.assertEqual(error, "Cannot implement")

    def test_invalid_structured_output_fails(self):
        for answer in ({}, [], {"outcome": "unknown", "message": "text"},
                       {"outcome": "question", "message": " "}):
            with self.subTest(answer=answer):
                self.answer = answer
                _, error = agent.execute_codex(self.task)
                self.assertIn("Invalid structured", error)

    def test_nonzero_exit_preserves_output(self):
        self.process.returncode = 1
        result, error = agent.execute_codex(self.task)
        self.assertEqual(result["stdout"], "Done")
        self.assertIn("code 1", error)
        self.assertIn("Diagnostic", error)

    def test_timeout_kills_process_group_and_collects_output(self):
        self.process.communicate.side_effect = [subprocess.TimeoutExpired("codex", 1800),
                                                ("Partial", "Stopped")]
        with patch.object(agent.os, "killpg") as kill:
            result, error = agent.execute_codex(self.task)
        kill.assert_called_once_with(12345, signal.SIGKILL)
        self.assertEqual(self.process.communicate.call_count, 2)
        self.assertEqual(result["stdout"], "Partial")
        self.assertIn("30 minutes", error)

    def test_missing_codex(self):
        with patch.object(agent.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "not installed"):
                agent.execute_codex(self.task)
        self.popen.assert_not_called()

    def test_codex_disappears_before_start(self):
        self.popen.side_effect = FileNotFoundError()
        with self.assertRaisesRegex(RuntimeError, "not installed"):
            agent.execute_codex(self.task)

    def test_unsafe_workspace_does_not_start_codex(self):
        self.validation.side_effect = RuntimeError("Unsafe workspace")
        with self.assertRaisesRegex(RuntimeError, "Unsafe workspace"):
            agent.execute_codex(self.task)
        self.popen.assert_not_called()

    def test_outside_changes_fail_and_preserve_output(self):
        self.change_check.side_effect = RuntimeError("Changes outside smartbudget/")
        result, error = agent.execute_codex(self.task)
        self.assertIn("outside smartbudget", error)
        self.assertEqual(result["stdout"], "Done")


if __name__ == "__main__":
    unittest.main()
