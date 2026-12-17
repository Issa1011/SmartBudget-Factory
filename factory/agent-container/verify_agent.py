"""Helper for verify.sh: uses the runner's own agent.py to build and run the container.

  flags <workspace> <output-dir>   print the runner's docker isolation flags (NUL separated)
  codex <root>                     run a real small Codex task in <root>/issue-1 via docker mode
  timeout <root>                   start the same task with a 3 s deadline; container must be removed
"""

import json
import os
from pathlib import Path
import sys
from time import monotonic

os.environ["FACTORY_AGENT_MODE"] = "docker"  # always the container path, never host Codex
REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY))
from factory.runner import agent  # noqa: E402
from factory.runner.deadline import scope  # noqa: E402

TASK = {"issue_number": 1, "title": "Container verification",
        "specification": "Create smartbudget/hello_container.py with a function hello() that "
                         "returns the string 'hello from container'. Do not change other files. "
                         "Run python3 -c to check it. Do not ask questions.",
        "clarifications": []}


def flags(workspace, output):
    command = agent.docker_command("docker", Path(workspace), Path(output), agent.codex_auth_file(),
                                   "smartbudget-agent-verify")
    image = command.index(agent.DEFAULT_AGENT_IMAGE)
    # Drop "docker run" and the image/Codex arguments; keep every isolation flag.
    sys.stdout.write("\0".join(command[2:image]) + "\0")


def run(root, seconds):
    agent.WORKSPACE_ROOT = Path(root)
    task = dict(TASK, workspace=str(Path(root) / "issue-1"))
    with scope(monotonic() + seconds):
        result, error = agent.execute_codex(task)
    output = (result or {}).get("stdout", "") + (result or {}).get("stderr", "")
    workdir = next((line for line in output.splitlines() if line.startswith("workdir:")), "workdir: ?")
    print(json.dumps({"mode": agent.agent_mode(), "codex": workdir, "outcome": result.get("outcome"),
                      "message": result.get("message"), "error": (error or "").splitlines()[0] if error else None},
                     indent=1))
    return result, error


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "flags":
        flags(sys.argv[2], sys.argv[3])
    elif mode == "codex":
        result, error = run(sys.argv[2], agent.TIMEOUT_SECONDS)
        inside = "workdir: /work" in result.get("stdout", "") + result.get("stderr", "")
        sys.exit(0 if inside and not error and result.get("outcome") == "completed" else 1)
    elif mode == "timeout":
        import subprocess
        original = agent.remove_container
        seen = []

        def observed_remove(docker, name, environment):
            state = subprocess.run([docker, "inspect", "-f", "{{.State.Running}}", name], env=environment,
                                   capture_output=True, text=True).stdout.strip()
            seen.append(state)
            print(f"container {name} running at deadline: {state or 'not found'}")
            original(docker, name, environment)
        agent.remove_container = observed_remove
        _, error = run(sys.argv[2], 3)
        sys.exit(0 if error and "timed out" in error and seen == ["true"] else 1)
