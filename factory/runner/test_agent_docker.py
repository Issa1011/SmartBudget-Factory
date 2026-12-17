"""Docker-tilstand for agenten: kun den genererede kommando testes; Docker startes ikke."""

import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from factory.runner import agent

SECRET_VALUES = ("runner-api-secret", "github-token-secret", "ssh-agent-secret")


def option_values(command, option):
    return [command[index + 1] for index, value in enumerate(command) if value == option]


def host_path_for(command, target):
    for mount in option_values(command, "--mount"):
        fields = dict(field.split("=", 1) for field in mount.split(",") if "=" in field)
        if fields["dst"] == target:
            return Path(fields["src"])
    raise AssertionError(f"No mount for {target}")


class AgentModeTests(unittest.TestCase):
    def test_default_is_host(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(agent.agent_mode(), "host")
        with patch.dict(os.environ, {"FACTORY_AGENT_MODE": " Docker "}):
            self.assertEqual(agent.agent_mode(), "docker")

    def test_unknown_mode_fails_closed(self):
        with patch.dict(os.environ, {"FACTORY_AGENT_MODE": "podman"}):
            with self.assertRaisesRegex(RuntimeError, "host' or 'docker"):
                agent.agent_mode()

    def test_mount_rejects_option_injection(self):
        for source in ("/tmp/a,readonly=false", "relative/path", "/tmp/a\nb", '/tmp/"a'):
            with self.subTest(source=source), self.assertRaisesRegex(RuntimeError, "Unsafe path"):
                agent._mount(source, "/work")


class DockerCommandTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path("/srv/factory-test/smartbudget-factory-workspaces/issue-5")
        self.command = agent.docker_command(
            "/usr/local/bin/docker", self.workspace, Path("/srv/factory-test/out"),
            Path("/srv/owner-home/.codex/auth.json"), "smartbudget-agent-issue-5-abc",
            seccomp_profile=Path("/repo/factory/agent-container/seccomp-agent.json"))

    def test_isolation_options(self):
        command = self.command
        self.assertEqual(command[:4], ["/usr/local/bin/docker", "run", "--rm", "--interactive"])
        self.assertEqual(option_values(command, "--network"), ["factory-agent-net"])
        self.assertEqual(option_values(command, "--cap-drop"), ["ALL"])
        self.assertEqual(option_values(command, "--user"), ["10001:10001"])
        security = option_values(command, "--security-opt")
        self.assertIn("no-new-privileges", security)
        self.assertIn("seccomp=/repo/factory/agent-container/seccomp-agent.json", security)
        self.assertNotIn("seccomp=unconfined", security)
        self.assertIn("--read-only", command)
        tmpfs = option_values(command, "--tmpfs")
        self.assertTrue(any(value.startswith("/tmp:") for value in tmpfs))
        self.assertTrue(all("nosuid" in value and "noexec" in value for value in tmpfs))
        self.assertEqual(option_values(command, "--memory"), ["2g"])
        self.assertEqual(option_values(command, "--memory-swap"), ["2g"])
        self.assertEqual(option_values(command, "--cpus"), ["2"])
        self.assertEqual(option_values(command, "--pids-limit"), ["512"])
        self.assertEqual(option_values(command, "--name"), ["smartbudget-agent-issue-5-abc"])
        for forbidden in ("--privileged", "--cap-add", "--network=host", "host", "--pid",
                          "--ipc", "--volumes-from", "-v", "--volume", "--env-file", "-t", "--tty"):
            self.assertNotIn(forbidden, command)

    def test_only_expected_mounts(self):
        mounts = option_values(self.command, "--mount")
        self.assertEqual(mounts, [
            f"type=bind,src={self.workspace},dst=/work",
            f"type=bind,src={self.workspace}/.git,dst=/work/.git,readonly",
            "type=bind,src=/srv/owner-home/.codex/auth.json,dst=/run/codex-auth/auth.json,readonly",
            f"type=bind,src={agent.SCHEMA_PATH},dst=/run/factory/agent-output.schema.json,readonly",
            "type=bind,src=/srv/factory-test/out,dst=/out",
        ])
        joined = " ".join(self.command)
        for forbidden in (".ssh", ".gitconfig", ".config/gh", "docker.sock", ".git-credentials"):
            self.assertNotIn(forbidden, joined)

    def test_only_proxy_environment_is_passed(self):
        self.assertEqual(option_values(self.command, "--env"), [
            "HTTPS_PROXY=http://factory-agent-proxy:8888",
            "https_proxy=http://factory-agent-proxy:8888",
        ])
        self.assertNotIn("-e", self.command)

    def test_codex_runs_with_same_sandbox_policy_inside_container(self):
        image = self.command.index(agent.DEFAULT_AGENT_IMAGE)
        inner = self.command[image + 1:]
        self.assertEqual(inner, agent.codex_arguments(
            "/work", "/run/factory/agent-output.schema.json", "/out/result.json"))
        self.assertIn("workspace-write", inner)
        self.assertIn("sandbox_workspace_write.network_access=false", inner)
        self.assertIn('approval_policy="never"', inner)
        self.assertNotIn("danger-full-access", inner)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", inner)


class DockerExecutionTests(unittest.TestCase):
    """execute_codex in docker mode with Popen and docker cleanup mocked."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name).resolve()
        (root / "issue-5").mkdir()
        self.auth = root / "auth.json"
        self.auth.write_text("{}")
        self.task = {"workspace": str(root / "issue-5"), "issue_number": 5,
                     "title": "Validation", "specification": "Validate input"}
        environment = {"FACTORY_AGENT_MODE": "docker", "FACTORY_CODEX_AUTH_FILE": str(self.auth),
                       "PATH": "/usr/bin:/usr/local/bin", "HOME": str(root),
                       "RUNNER_API_KEY": SECRET_VALUES[0], "GH_TOKEN": SECRET_VALUES[1],
                       "GITHUB_TOKEN": SECRET_VALUES[1], "SSH_AUTH_SOCK": SECRET_VALUES[2]}
        patch.dict(os.environ, environment, clear=True).start()
        patch.object(agent, "validate_workspace").start()
        patch.object(agent, "git", return_value="base-commit").start()
        patch.object(agent, "check_changes").start()
        patch.object(agent, "workspace_state", return_value="fingerprint").start()
        patch.object(agent.shutil, "which", side_effect=lambda name: f"/usr/local/bin/{name}").start()
        self.cleanup = patch.object(agent.subprocess, "run").start()
        self.process = Mock(pid=4321, returncode=0)
        self.process.communicate.return_value = ("Done", "")
        self.answer = {"outcome": "completed", "message": "Implemented"}

        def launch(command, **kwargs):
            host_path_for(command, "/out").joinpath("result.json").write_text(json.dumps(self.answer))
            return self.process
        self.popen = patch.object(agent.subprocess, "Popen", side_effect=launch).start()
        self.addCleanup(patch.stopall)

    def launched(self):
        args, kwargs = self.popen.call_args
        return args[0], kwargs

    def test_completed_question_failed_keep_output_schema(self):
        for outcome in ("completed", "question", "failed"):
            with self.subTest(outcome=outcome):
                self.answer = {"outcome": outcome, "message": f"{outcome} message"}
                result, error = agent.execute_codex(self.task)
                self.assertEqual(result["outcome"], outcome)
                self.assertEqual(result["message"], f"{outcome} message")
                self.assertEqual(error, f"{outcome} message" if outcome == "failed" else None)
                if outcome != "failed":
                    self.assertEqual(result["base_commit"], "base-commit")

    def test_docker_command_and_no_secrets_reach_container(self):
        agent.execute_codex(self.task)
        command, kwargs = self.launched()
        self.assertEqual(command[:2], ["/usr/local/bin/docker", "run"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("shell", kwargs)
        self.assertEqual(host_path_for(command, "/run/codex-auth/auth.json"), self.auth)
        self.assertEqual(host_path_for(command, "/work"), Path(self.task["workspace"]))
        joined = " ".join(command)
        for secret in SECRET_VALUES + ("RUNNER_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK"):
            self.assertNotIn(secret, joined)
        # The docker CLI's own environment is the allowlist as well.
        self.assertEqual(set(kwargs["env"]), {"PATH", "HOME"})
        self.assertEqual(self.process.communicate.call_args.kwargs["timeout"], 1800)
        self.assertIn("Validate input", self.process.communicate.call_args.kwargs["input"])

    def test_container_names_are_unique(self):
        agent.execute_codex(self.task)
        first = option_values(self.launched()[0], "--name")[0]
        agent.execute_codex(self.task)
        second = option_values(self.launched()[0], "--name")[0]
        self.assertTrue(first.startswith("smartbudget-agent-issue-5-"))
        self.assertNotEqual(first, second)

    def test_timeout_kills_and_removes_container(self):
        self.process.communicate.side_effect = [subprocess.TimeoutExpired("docker", 1800), ("Partial", "Stopped")]
        with patch.object(agent.os, "killpg") as kill:
            result, error = agent.execute_codex(self.task)
        name = option_values(self.launched()[0], "--name")[0]
        kill.assert_called_once_with(4321, signal.SIGKILL)
        self.assertEqual([c.args[0] for c in self.cleanup.call_args_list], [
            ["/usr/local/bin/docker", "kill", name],
            ["/usr/local/bin/docker", "rm", "--force", name],
        ])
        for cleanup_call in self.cleanup.call_args_list:
            self.assertEqual(cleanup_call.kwargs["timeout"], agent.CONTAINER_CLEANUP_SECONDS)
        self.assertEqual(result["stdout"], "Partial")
        self.assertIn("30 minutes", error)

    def test_expired_shared_deadline_also_removes_container(self):
        with patch.object(agent, "remaining", side_effect=[TimeoutError("expired")] + [0] * 10), \
                patch.object(agent.os, "killpg"):
            self.process.communicate.side_effect = None
            _, error = agent.execute_codex(self.task)
        self.assertIn("30 minutes", error)
        self.assertEqual(self.cleanup.call_count, 2)

    def test_container_start_failure_is_reported(self):
        self.process.returncode = 125
        self.process.communicate.return_value = ("", "network factory-agent-net not found")
        _, error = agent.execute_codex(self.task)
        self.assertIn("could not start the agent container", error)
        self.assertIn("factory-agent-net not found", error)
        self.cleanup.assert_not_called()

    def test_missing_login_or_docker_fails_before_start(self):
        self.auth.unlink()
        with self.assertRaisesRegex(RuntimeError, "Codex login file"):
            agent.execute_codex(self.task)
        self.auth.write_text("{}")
        with patch.object(agent.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "docker CLI"):
                agent.execute_codex(self.task)
        self.popen.assert_not_called()

    def test_symlinked_login_is_refused(self):
        link = self.auth.with_name("link.json")
        link.symlink_to(self.auth)
        os.environ["FACTORY_CODEX_AUTH_FILE"] = str(link)
        with self.assertRaisesRegex(RuntimeError, "Codex login file"):
            agent.execute_codex(self.task)
        self.popen.assert_not_called()

    def test_custom_image_only_changes_image(self):
        os.environ["FACTORY_AGENT_IMAGE"] = "smartbudget-factory-agent:test"
        agent.execute_codex(self.task)
        command = self.launched()[0]
        self.assertIn("smartbudget-factory-agent:test", command)
        self.assertEqual(option_values(command, "--network"), ["factory-agent-net"])

    def test_image_cannot_inject_docker_options(self):
        for image in ("--privileged", "-v/:/host", "image name", "Image:Latest"):
            with self.subTest(image=image):
                os.environ["FACTORY_AGENT_IMAGE"] = image
                with self.assertRaisesRegex(RuntimeError, "valid image"):
                    agent.execute_codex(self.task)
        self.popen.assert_not_called()

    def test_host_mode_is_unchanged(self):
        os.environ["FACTORY_AGENT_MODE"] = "host"

        def launch(command, **kwargs):
            Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(self.answer))
            return self.process
        self.popen.side_effect = launch
        result, error = agent.execute_codex(self.task)
        self.assertIsNone(error)
        command = self.launched()[0]
        self.assertEqual(command[:2], ["/usr/local/bin/codex", "exec"])
        for docker_only in ("run", "--network", "--mount", "--cap-drop"):
            self.assertNotIn(docker_only, command)
        self.assertEqual(command[1:-4], agent.codex_arguments(
            Path(self.task["workspace"]), agent.SCHEMA_PATH, Path(command[command.index("--output-last-message") + 1]))[:-4])


if __name__ == "__main__":
    unittest.main()
