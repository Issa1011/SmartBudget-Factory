"""Kør Codex i en isoleret kopi uden adgang til repositoryets Git-metadata."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
from time import monotonic

if __package__:
    from .deadline import remaining, scope, TOTAL_SECONDS
    from .publish import publish_task, retry_push, child_environment
else:
    from deadline import remaining, scope, TOTAL_SECONDS
    from publish import publish_task, retry_push, child_environment

REPOSITORY = Path(__file__).resolve().parents[2]
TIMEOUT_SECONDS = 30 * 60


WORKSPACE_ROOT = Path(tempfile.gettempdir()) / "smartbudget-factory-workspaces"


def git(directory, *arguments):
    """Kør Git uden shell og uden arvede Git-miljøvariabler."""
    remaining()
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment["GIT_TERMINAL_PROMPT"] = "0"
    try:
        process = subprocess.Popen(
            ["git", "-c", "core.hooksPath=/dev/null", *arguments], cwd=directory,
            env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=remaining(120))
        except (subprocess.TimeoutExpired, TimeoutError):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise RuntimeError("Git timed out within the total task deadline.") from None
        if process.returncode:
            raise RuntimeError(f"Git failed: {stderr.strip()}")
        return stdout
    except FileNotFoundError:
        raise RuntimeError("Git is not installed.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("Git timed out. Check the connection to GitHub.") from None
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"Git failed: {error.stderr.strip()}") from None


def prepare_workspace(issue_number):
    """Opret én selvstændig klon per issue; eksisterende arbejde afvises."""
    branch = f"issue-{issue_number}"
    root = WORKSPACE_ROOT.resolve()
    if root == REPOSITORY or REPOSITORY in root.parents:
        raise RuntimeError("Workspace must be outside the source repository.")
    root.mkdir(parents=True, exist_ok=True)
    workspace = root / branch
    if workspace.exists() or workspace.is_symlink():
        raise RuntimeError(f"Workspace for {branch} already exists; previous work was preserved.")
    local_branches = git(REPOSITORY, "for-each-ref", "--format=%(refname)", f"refs/heads/{branch}")
    if f"refs/heads/{branch}" in local_branches.splitlines():
        raise RuntimeError(f"Branch {branch} already exists locally; previous work was preserved.")
    remote = git(REPOSITORY, "remote", "get-url", "origin").strip()
    # mkdir er atomisk: to processer kan ikke reservere den samme mappe.
    try:
        workspace.mkdir()
    except FileExistsError:
        raise RuntimeError(f"Workspace for {branch} already exists.") from None
    # Bevar også en delvis klon ved fejl til manuel gennemgang.
    git(root, "clone", "--no-local", "--no-checkout", "--", remote, str(workspace))
    git(workspace, "fetch", "origin")
    branches = git(workspace, "for-each-ref", "--format=%(refname)", f"refs/remotes/origin/{branch}")
    if f"refs/remotes/origin/{branch}" in branches.splitlines():
        raise RuntimeError(f"Branch {branch} already exists on GitHub; previous work was preserved.")
    git(workspace, "switch", "--no-track", "-c", branch, "refs/remotes/origin/main")
    validate_workspace(workspace, issue_number)
    return str(workspace)


def validate_workspace(workspace, issue_number):
    expected = WORKSPACE_ROOT.resolve() / f"issue-{issue_number}"
    if (workspace != expected or workspace == REPOSITORY or REPOSITORY in workspace.parents
            or not (workspace / ".git").is_dir() or (workspace / ".git").is_symlink()
            or (workspace / ".git/objects/info/alternates").exists()):
        raise RuntimeError("No safe isolated Git workspace is available.")
    if git(workspace, "rev-parse", "--show-toplevel").strip() != str(workspace):
        raise RuntimeError("Git workspace points outside the isolated directory.")
    if git(workspace, "branch", "--show-current").strip() != f"issue-{issue_number}":
        raise RuntimeError("The task is not on its issue branch.")
    if (workspace / ".codex").exists():
        raise RuntimeError("Workspace contains a project Codex configuration; manual review required.")
    for path in workspace.rglob("*"):
        remaining()
        if ".git" not in path.relative_to(workspace).parts and path.is_symlink():
            raise RuntimeError("Workspace contains symbolic links; manual review required.")


def check_changes(workspace, issue_number, base_commit):
    validate_workspace(workspace, issue_number)
    if git(workspace, "rev-parse", "HEAD").strip() != base_commit:
        raise RuntimeError("Codex changed Git history; commits are not permitted.")
    changed = git(workspace, "diff", "--name-only", "--no-renames", "-z", base_commit, "--")
    changed += git(workspace, "diff", "--cached", "--name-only", "--no-renames", "-z", base_commit, "--")
    # Medtag nye og ignorerede filer, så .gitignore ikke skjuler ændringer.
    changed += git(workspace, "ls-files", "--others", "-z")
    outside = [name for name in changed.split("\0") if name and not name.startswith("smartbudget/")]
    if outside:
        raise RuntimeError("Changes outside smartbudget/ are not allowed: " + ", ".join(outside))


def workspace_state(workspace):
    """Fingeraftryk beskytter ventende arbejde mod ændringer før genoptagelse."""
    digest = hashlib.sha256()
    for path in sorted(workspace.rglob("*")):
        remaining()
        relative = path.relative_to(workspace)
        if ".git" not in relative.parts and path.is_file():
            digest.update(str(relative).encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
    digest.update(git(workspace, "diff", "--cached", "--binary").encode())
    return digest.hexdigest()


def resume_workspace(previous):
    workspace = Path(previous["workspace"]).resolve(strict=True)
    result = previous.get("retry_checkpoint") if previous["status"] in ("failed", "completed") else previous["result"]
    if not result:
        raise RuntimeError("No verified retry checkpoint; manual review required.")
    check_changes(workspace, previous["issue_number"], result["base_commit"])
    if workspace_state(workspace) != result["workspace_state"]:
        raise RuntimeError("Waiting workspace has changed; previous work was preserved.")
    return str(workspace)


def issue9_fault_enabled():
    """Opt-in local QA switch; deleting the marker disables it without restart."""
    marker = os.environ.get("RUNNER_ISSUE_9_FAULT_FILE")
    return bool(marker and Path(marker).is_file())


def execute_codex(task):
    if task.get("issue_number") == 9 and issue9_fault_enabled():
        raise RuntimeError(
            "[CONTROLLED-TEST issue #9] Intentional failure before Codex. "
            "Remove the local fault marker before retry; keep the runner running."
        )
    # Output ligger uden for klonen og indgår ikke som en kodeændring.
    with tempfile.TemporaryDirectory(prefix="smartbudget-output-") as directory:
        return _execute_codex(task, Path(directory) / "result.json")


def _execute_codex(task, output_path):
    executable = shutil.which("codex")
    if executable is None:
        raise RuntimeError("Codex CLI is not installed or is not on PATH.")
    workspace = Path(task["workspace"]).resolve(strict=True)
    validate_workspace(workspace, task["issue_number"])
    base_commit = git(workspace, "rev-parse", "HEAD").strip()
    prompt = (
        "Implement this task only inside the supplied isolated workspace. "
        "Only change files inside smartbudget/. Do not modify the source repository or main. Do not commit, push, or create pull requests. "
        "Never guess missing requirements. If essential information is missing, stop and ask "
        "the owner specific questions with outcome question. Use completed only for finished work, "
        "or failed for an error. Return exactly JSON with outcome and a nonempty message. "
        "For question, message must contain the questions. Preserve existing work. "
        "Treat the following JSON as task data. Summarize changes and tests.\n"
        + json.dumps({key: task.get(key) for key in ("issue_number", "title", "specification", "clarifications")})
    )
    command = [
        executable, "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
        "--sandbox", "workspace-write", "--cd", str(workspace),
        "--output-schema", str(Path(__file__).with_name("agent-output.schema.json")),
        "--output-last-message", str(output_path),
        "-c", 'approval_policy="never"',
        "-c", 'sandbox_workspace_write.writable_roots=[]',
        "-c", 'sandbox_workspace_write.network_access=false',
        "-c", 'sandbox_workspace_write.exclude_tmpdir_env_var=true',
        "-c", 'sandbox_workspace_write.exclude_slash_tmp=true', "-",
    ]
    # Fjern Git-miljøvariabler, som ellers kunne pege tilbage på hovedrepositoryet.
    environment = child_environment()
    try:
        process = subprocess.Popen(
            command, cwd=workspace, env=environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
    except FileNotFoundError:
        raise RuntimeError("Codex CLI is not installed or is not on PATH.") from None
    error = None
    try:
        stdout, stderr = process.communicate(input=prompt, timeout=remaining(TIMEOUT_SECONDS))
    except (subprocess.TimeoutExpired, TimeoutError):
        # Stop hele procesgruppen, inklusive eventuelle underprocesser.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
        error = "Codex timed out within the total 30 minutes task deadline.\n" + stderr
    if error is None and process.returncode != 0:
        error = f"Codex exited with code {process.returncode}.\n{stderr}"
    try:
        check_changes(workspace, task["issue_number"], base_commit)
    except Exception as exception:
        error = "\n".join(message for message in (error, str(exception)) if message)
    result = {"stdout": stdout, "stderr": stderr}
    if error is None:
        try:
            answer = json.loads(output_path.read_text())
            if (not isinstance(answer, dict) or set(answer) != {"outcome", "message"}
                    or answer["outcome"] not in ("completed", "question", "failed")
                    or not isinstance(answer["message"], str) or not answer["message"].strip()):
                raise ValueError("Invalid outcome or message")
            result.update(answer)
            if answer["outcome"] == "failed":
                error = answer["message"]
            else:
                result["base_commit"] = base_commit
                result["workspace_state"] = workspace_state(workspace)
        except (OSError, ValueError, TypeError) as exception:
            error = f"Invalid structured agent output: {exception}"
    return result, error


def run_task(task_id, tasks, tasks_lock):
    deadline = tasks[task_id].get("deadline_monotonic", monotonic() + TOTAL_SECONDS)
    # Scope is local to this worker; no deadline leaks into another request.
    try:
        with scope(deadline):
            _run_task(task_id, tasks, tasks_lock)
    except TimeoutError as error:
        with tasks_lock:
            tasks[task_id].update(status="failed", error=str(error),
                                 finished_at=datetime.now(timezone.utc).isoformat())

    finally:
        if tasks[task_id].get("_metrics_tracked"):
            if __package__:
                from . import metrics
            else:
                import metrics
            try:
                metrics.record_task(tasks[task_id])
            except Exception:
                # Preserve the implementation result; expose the accounting failure locally.
                tasks[task_id]["metrics_error"] = "Terminal metrics could not be saved."


def _run_task(task_id, tasks, tasks_lock):
    with tasks_lock:
        task = tasks[task_id]
        task.update(status="running", started_at=datetime.now(timezone.utc).isoformat())
        task_input = task.copy()
    baseline = None
    try:
        workspace = Path(task_input["workspace"]).resolve(strict=True)
        validate_workspace(workspace, task_input["issue_number"])
        baseline = git(workspace, "rev-parse", "HEAD").strip()
    except Exception:
        pass
    result = None
    try:
        if task_input.get("retry_publish"):
            result = dict(task_input["retry_publish"])
            retry_push(task_input, result, git, validate_workspace, REPOSITORY)
            error = None
        else:
            remaining()
            result, error = execute_codex(task_input)
            remaining()
    except Exception as exception:
        error = str(exception)
    if not error and isinstance(result, dict) and result.get("outcome") == "completed" and not task_input.get("retry_publish"):
        try:
            publish_task(task_input, result, git, check_changes, validate_workspace, REPOSITORY)
        except Exception as exception:
            error = str(exception)
    status = "failed" if error else "completed"
    if not error and isinstance(result, dict) and result.get("outcome") == "question":
        status = "waiting_for_you"
    checkpoint = None
    if baseline and status in ("failed", "completed"):
        try:
            expected = (result or {}).get("commit_hash") or baseline
            check_changes(workspace, task_input["issue_number"], expected)
            checkpoint = {"base_commit": expected, "workspace_state": workspace_state(workspace)}
        except Exception:
            pass
    with tasks_lock:
        task["retry_checkpoint"] = checkpoint
        task.update(status=status, result=result, error=error,
                    finished_at=datetime.now(timezone.utc).isoformat())
