"""Generate seccomp-agent.json from Docker's default seccomp profile.

Codex CLI 0.170 isolates each agent command with bubblewrap, which needs an
unprivileged user namespace. Docker's default profile only permits the
namespace/mount syscalls together with CAP_SYS_ADMIN, which the agent
container drops. This script keeps every other default rule and allows only:

    clone, clone3, unshare, setns, mount, umount2, pivot_root, chroot

Without capabilities in the initial namespace these calls only succeed inside a
new user namespace (bubblewrap's sandbox), never against the container itself.
Source: https://github.com/moby/profiles/blob/main/seccomp/default.json

    curl -fsSL -o /tmp/default.json \
      https://raw.githubusercontent.com/moby/profiles/main/seccomp/default.json
    python3 factory/agent-container/make_seccomp.py /tmp/default.json
"""

import json
from pathlib import Path
import sys

NAMESPACE_SYSCALLS = ["clone", "clone3", "unshare", "setns", "mount", "umount2", "pivot_root", "chroot"]
OUTPUT = Path(__file__).with_name("seccomp-agent.json")


def agent_profile(default):
    profile = dict(default)
    rules = []
    for rule in default["syscalls"]:
        # Drop the ENOSYS/argument-filtered variants that would conflict with the allow rule.
        if set(rule["names"]) <= {"clone", "clone3"} and not set(rule.get("includes", {}).get("arches", [])) & {"s390", "s390x"}:
            continue
        rules.append(rule)
    rules.append({"names": NAMESPACE_SYSCALLS, "action": "SCMP_ACT_ALLOW",
                  "comment": "SmartBudget factory: bubblewrap user namespace for Codex's inner sandbox"})
    profile["syscalls"] = rules
    return profile


if __name__ == "__main__":
    default = json.loads(Path(sys.argv[1]).read_text())
    OUTPUT.write_text(json.dumps(agent_profile(default), indent=1) + "\n")
    print(f"Wrote {OUTPUT.name}")
