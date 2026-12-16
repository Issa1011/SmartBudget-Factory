"""Runnerens test-, commit- og push-trin. Codex udfører aldrig disse Git-trin."""

import json
import os
import shutil
import tempfile
from pathlib import Path
import signal
import subprocess
import sys

if __package__:
    from .deadline import remaining
else:
    from deadline import remaining

# Brug et miljø med projektets testafhængigheder installeret.
TEST_PYTHON = sys.executable
TEST_TIMEOUT = 30 * 60
ALLOWED_SUFFIXES = {".py", ".md", ".txt", ".toml", ".json", ".yaml", ".yml", ".css", ".html", ".js"}
BLOCKED_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git",
                 ".venv", "venv", "env", "node_modules", ".aws", ".ssh", ".streamlit"}


def project_file(name):
    """Konservativ filliste: ukendte filer kræver manuel gennemgang."""
    path = Path(name)
    lower = name.lower()
    return (len(path.parts) > 1 and path.parts[0] == "smartbudget"
            and not any(part.lower() in BLOCKED_PARTS or part.startswith(".") for part in path.parts[1:])
            and not any(word in lower for word in ("credential", "secret", "token", "password", "private_key"))
            and path.suffix.lower() in ALLOWED_SUFFIXES)


def guarded_path(name):
    """Eksisterende tests, CI-konfiguration og pytest-fixtures kan få tests til at bestå."""
    path = Path(name)
    return (name.startswith("smartbudget/tests/") or ".github" in path.parts[:-1]
            or path.name == "conftest.py")


def flagged_files(workspace, base, git):
    """Filer fra base_commit som er ændret eller slettet (staged eller ej). Nye filer giver ikke flag."""
    flags = set()
    for cached in ((), ("--cached",)):
        fields = git(workspace, "diff", *cached, "--name-status", "--no-renames", "-z", base, "--").split("\0")
        for status, name in zip(fields[0::2], fields[1::2]):
            # A = ny fil; alle andre statusser (M, D, T ...) ændrer noget, der fandtes i base.
            if status and name and not status.startswith("A") and guarded_path(name):
                flags.add(name)
    return sorted(flags)


def child_environment():
    # API-nøgler og Git-tokens gives aldrig videre til agent eller projekttests.
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT"}
    return {key: value for key, value in os.environ.items() if key in allowed}


def run_tests(workspace):
    # Projektets tests er genereret kode og skal også være sandbox-beskyttet.
    sandbox = shutil.which("sandbox-exec")
    if sandbox is None:
        raise OSError("Sandboxed project tests require macOS sandbox-exec; publication is blocked.")
    with tempfile.TemporaryDirectory(prefix="smartbudget-tests-") as temporary:
        profile = ("(version 1)(deny default)(allow process*)(allow file-read*)"
                   "(allow sysctl-read)(allow mach-lookup)"
                   f"(allow file-write* (subpath {json.dumps(str(workspace))})"
                   f" (subpath {json.dumps(str(Path(temporary).resolve()))}) (literal \"/dev/null\"))"
                   f"(deny file-write* (subpath {json.dumps(str(workspace / '.git'))}))")
        return _run_tests(workspace, sandbox, profile, temporary)


def _run_tests(workspace, sandbox, profile, temporary):
    command = [TEST_PYTHON, "-m", "pytest", "smartbudget/tests", "-q", "-p", "no:cacheprovider"]
    command = [sandbox, "-p", profile, *command]
    environment = child_environment()
    environment["TMPDIR"] = temporary
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    remaining()
    process = subprocess.Popen(command, cwd=workspace, env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=remaining(TEST_TIMEOUT))
    except (subprocess.TimeoutExpired, TimeoutError):
        timed_out = True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
    return {"command": command, "returncode": process.returncode,
            "stdout": stdout, "stderr": stderr, "timed_out": timed_out}


def publish_task(task, result, git, check_changes, validate_workspace, repository):
    """Opdatér resultatet løbende, så også fejl bevarer test- og commitoplysninger."""
    if result.get("outcome") != "completed":
        raise RuntimeError("Only completed implementations can be published.")
    issue = task["issue_number"]
    if type(issue) is not int or issue <= 0:
        raise RuntimeError("Invalid issue number.")
    workspace = Path(task["workspace"]).resolve(strict=True)
    branch = f"issue-{issue}"
    base = result["base_commit"]
    result.update(branch=branch, commit_hash=None, pushed=False)
    check_changes(workspace, issue, base)
    # Brug kilde-repositoryets origin, aldrig en remote ændret af agenten.
    remote = git(repository, "remote", "get-url", "origin").strip()
    existing = git(workspace, "ls-remote", "--heads", remote, f"refs/heads/{branch}").strip()
    expected_remote = task.get("expected_remote_commit")
    if existing and (not expected_remote or existing.split()[0] != expected_remote or base != expected_remote):
        raise RuntimeError(f"Remote branch {branch} already exists or changed; refusing to overwrite previous work.")
    if expected_remote and not existing:
        raise RuntimeError("QA branch disappeared; manual review required.")
    names = (git(workspace, "diff", "--name-only", "--no-renames", "-z", base, "--")
             + git(workspace, "diff", "--cached", "--name-only", "--no-renames", "-z", base, "--")
             + git(workspace, "ls-files", "--others", "--exclude-standard", "-z"))
    changed = sorted(set(filter(None, names.split("\0"))))
    files = [name for name in changed if project_file(name)
             and not any((parent / "pyvenv.cfg").is_file()
                         for parent in (workspace / name).parents if parent != workspace.parent)]
    result["excluded_files"] = [name for name in changed if name not in files]
    if not files:
        raise RuntimeError("No relevant project changes to commit.")
    before = {}
    for name in files:
        path = workspace / name
        before[name] = path.read_bytes() if path.exists() else None
        content = before[name] or b""
        if any(marker in content for marker in (b"PRIVATE KEY-----", b"ghp_", b"github_pat_", b"AKIA", b"sk-proj-", b"sk-ant-")):
            raise RuntimeError(f"Possible credential in {name}; manual review required.")
    try:
        result["tests"] = run_tests(workspace)
    except OSError as error:
        result["tests"] = {"returncode": None, "stdout": "", "stderr": str(error), "timed_out": False}
        raise RuntimeError(f"Could not start tests: {error}") from error
    # Advarsel til ejeren, ikke en blokering. QA-forsøg arver tidligere publicerede flag,
    # så PR'ens advarsel ikke forsvinder, når en senere revision ikke rører testene igen.
    result["flags"] = sorted(set(flagged_files(workspace, base, git)) | set(task.get("inherited_flags") or []))
    if result["tests"]["timed_out"] or result["tests"]["returncode"] != 0:
        raise RuntimeError("Project tests failed or timed out; no commit or push was performed.")
    check_changes(workspace, issue, base)
    for name, content in before.items():
        path = workspace / name
        if (path.read_bytes() if path.exists() else None) != content:
            raise RuntimeError("Tests modified project files; refusing to commit untested changes.")
    # Fjern agentens staging, men bevar alle arbejdsfiler. Stage kun den godkendte liste.
    git(workspace, "restore", "--staged", "--", ".")
    git(workspace, "--literal-pathspecs", "add", "--", *files)
    staged = set(filter(None, git(workspace, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0")))
    if not staged or not staged.issubset(set(files)):
        raise RuntimeError("Unexpected staged files; commit was blocked.")
    validate_workspace(workspace, issue)
    title = " ".join(task["title"].split())
    try:
        git(workspace, "-c", "commit.gpgsign=false", "commit", "-m", f"Implement issue #{issue}: {title}")
    except RuntimeError as error:
        raise RuntimeError(f"Commit failed: {error}") from error
    result["commit_hash"] = git(workspace, "rev-parse", "HEAD").strip()
    validate_workspace(workspace, issue)
    try:
        # Eksplicit refspec: aldrig main, aldrig force, aldrig automatisk merge.
        git(workspace, "push", "--porcelain", remote, f"refs/heads/{branch}:refs/heads/{branch}")
    except RuntimeError as error:
        raise RuntimeError(f"Push failed; local commit was preserved: {error}") from error
    result["pushed"] = True
    result["base_branch"] = "main"


def retry_push(task, result, git, validate_workspace, repository):
    """Genforsøg kun publicering af den allerede testede commit; kør ikke Codex igen."""
    workspace = Path(task["workspace"]).resolve(strict=True)
    branch = f"issue-{task['issue_number']}"
    validate_workspace(workspace, task["issue_number"])
    if (result.get("outcome") != "completed" or result.get("branch") != branch
            or not result.get("commit_hash") or result.get("tests", {}).get("returncode") != 0
            or result.get("tests", {}).get("timed_out")
            or git(workspace, "rev-parse", "HEAD").strip() != result["commit_hash"]):
        raise RuntimeError("Stored commit cannot be safely republished; manual review required.")
    remote = git(repository, "remote", "get-url", "origin").strip()
    existing = git(workspace, "ls-remote", "--heads", remote, f"refs/heads/{branch}").strip()
    if existing:
        if existing.split()[0] != result["commit_hash"]:
            if existing.split()[0] != task.get("expected_remote_commit") or result.get("base_commit") != task.get("expected_remote_commit"):
                raise RuntimeError("Remote branch differs; previous work was preserved.")
            git(workspace, "merge-base", "--is-ancestor", existing.split()[0], result["commit_hash"])
            git(workspace, "push", "--porcelain", remote, f"refs/heads/{branch}:refs/heads/{branch}")
    else:
        git(workspace, "push", "--porcelain", remote, f"refs/heads/{branch}:refs/heads/{branch}")
    result.update(pushed=True, base_branch="main")
