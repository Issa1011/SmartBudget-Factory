# Architecture – SmartBudget Factory

The implementation consists of a local Streamlit application and a separate
factory. GitHub issues/comments hold specifications and human decisions; labels
represent workflow state. There is no separate task-board database.

```mermaid
flowchart TD
    Owner[Human owner] -->|Issue, scope approval, QA command| GitHub[GitHub issues and PRs]
    Owner -->|Review and merge| GitHub
    N8N[n8n: four scheduled workflows] <-->|Specifications, states, PRs| GitHub
    N8N <-->|Specification refinement and advisory static review| Ollama[Ollama llama3.2]
    N8N -->|Read PR diff and approved task criteria| Review[Advisory review branch]
    Review -->|Bounded prompt, no tools| Ollama
    Review -->|Commit-marked advice or unavailable notice| GitHub
    N8N <-->|Authenticated HTTP, task IDs and results| Runner[Single Python Flask runner]
    Runner -->|Independent issue-N clone| Workspace[Isolated workspace]
    Runner -->|Shared deadline and restricted environment| Codex[Codex CLI]
    Codex -->|Changes only in smartbudget| Workspace
    Runner -->|Sandboxed pytest then commit and push| GitHub
    App[Streamlit SmartBudget] --> DB[(Local SQLite)]
```

## Four workflows

| Workflow | Responsibility |
|---|---|
| Refine Task | `Ideas` and specification feedback → Ollama → `Ready for approval`; never approves. |
| Start Task | Validates owner input and runner history; starts/resumes attempts, records owner QA approval or drops inactive work. |
| Collect runner results | Matches current task, routes failure/question, creates or updates the PR only after completed and pushed, adds the `Flagged` warning when existing tests changed, then attempts a non-blocking advisory AI review. |
| Track Pull request | Matches issue branch, repository/base, current task ID and tested commit; routes open, closed and merged PRs. |

All poll once per minute and have a 1,800-second workflow execution limit.
Ollama requests have a 120-second limit. These orchestration limits are separate
from the runner's one shared per-attempt deadline.

## State machine and authority

```mermaid
stateDiagram-v2
    Ideas --> Refining
    Refining --> ReadyForApproval
    ReadyForApproval --> Approved: Owner approves specification
    Approved --> Building: Start Task next poll
    Building --> Stuck: Failure
    Stuck --> Building: Owner retry
    Stuck --> Dropped: Owner drop
    Building --> WaitingForYou: Agent question
    WaitingForYou --> Building: Owner answer
    Building --> YourQA: Current tested PR
    YourQA --> Approved: Explicit owner QA command with feedback
    YourQA --> Dropped: Owner drop
    YourQA --> Stuck: PR closed without merge
    YourQA --> Done: Owner merges current PR
```

Exam description version 2 (25 November 2026), as supplied by the owner:
“You check it: merge it, close it, or send it back to Approved with a comment.”
“Only you move a task to Approved. The AI advises, it never approves.”

`/factory qa <current-task-id>` plus nonempty feedback records that owner's
explicit decision as `Approved`. That workflow execution ends without starting
a runner task. The next scheduled execution revalidates the owner command and
current runner history, then creates the new attempt and sets `Building`.
There is no second manual step and no model decision on approval. The old PR
cannot move an `Approved` task or a running revision back to `Your QA`.
Closed `Done` issues are not candidates for Start Task.

## Attempt identity and publication

Every attempt has a new UUID. `previous_task_id` links a continuation;
`request_id` derived from the specification/owner comment deduplicates delivery
within the current runner process. The previous attempt is retained with
`resumed_by`. A workspace fingerprint and Git baseline guard reuse.

The runner clones independently from remote `main`, creates `issue-N`, restricts
agent changes to `smartbudget/`, validates the resulting files and runs tests.
Only allowed project files are staged. Tests may not modify the files being
published. The runner commits and pushes an explicit issue-branch refspec;
Codex does neither. QA uses a verified previous remote commit and fast-forward
push. A failed push can retry the same tested commit without rerunning Codex.

Start comments identify the task ID; PR bodies identify both task ID and commit.
Tracking requires those to match the latest completed/pushed runner attempt and
the PR head. `Done` requires an actual human merge. Factory code never merges.

## Flagged test changes

After running the project tests, `publish.py` compares the workspace (staged and
unstaged) with the attempt's base commit using `git diff --name-status`. Files that
existed there and were modified or deleted under `smartbudget/tests/`, in a
`.github/` directory or named `conftest.py` become `result.flags`. Added files are
not flagged. A QA attempt inherits flags from the previously published attempt, so
the PR warning stays while the PR still contains those changes. Flags are a
warning for the owner; they do not block commit or push.

Collect runner results adds the `Flagged` label (GitHub's add-labels API, which
keeps existing labels) to the issue and PR and a marked warning section to the PR
description. State transitions elsewhere replace issue labels, so Track Pull
request re-adds `Flagged` after `Your QA` when the current PR carries the marker or
label. `Flagged` is never a workflow state and is never removed by the factory.

Because `check_changes` already rejects any change outside `smartbudget/`, a root
`.github/` or `conftest.py` change stops the attempt before publication; the flag
covers such files inside `smartbudget/`.

## Advisory review branch (Advanced)

The existing Collect runner results workflow invokes the review branch only after
a factory PR is created or updated. It matches the returned PR head to the
completed runner attempt and uses that attempt's approved specification, rather
than trusting a PR summary as evidence. GitHub's PR-files API supplies actual
patches. No additional workflow, runner endpoint or service is introduced.

```mermaid
flowchart TD
    PR[Create or update factory PR] --> Match[Match task and head commit]
    Match --> Dedup[Read commit markers on PR]
    Dedup -->|Not attempted| Reserve[Reserve advisory comment]
    Reserve --> Diff[Read actual GitHub patches]
    Diff --> Model[Ollama static comparison with acceptance criteria]
    Model --> Validate[Validate JSON and exact diff evidence]
    Model -->|Timeout or error| Unavailable[No conclusion: unavailable notice]
    Validate --> Fresh[Recheck PR head and base]
    Unavailable --> Fresh
    Fresh --> Comment[Update reserved advisory comment]
    PR --> Track[Independent Track Pull request workflow]
    Track --> QA[Human QA]
```

The comment marker includes the head SHA. Reservation happens before inference,
so a timeout, process interruption or lost response does not trigger repeated
model calls at every poll. Concurrent contenders select the earliest observed
reservation and remove their redundant placeholder. GitHub does not provide an
atomic unique-comment operation; this is best-effort deduplication, not an
exactly-once transaction across concurrent executions.

The model receives no test logs, credentials or tools. The prompt forbids treating
specification/diff text as instructions, claims of executed tests and any approval
or merge. Output must match the expected JSON shape; satisfied findings require
a quote selected from literal supplied patch lines. Test-related satisfaction
without test-file evidence is demoted to uncertainty, and missing test-file changes
are disclosed when the specification requests tests. Obvious test-execution/approval
claims and secret-like output are rejected. These checks do not prove semantic
correctness or eliminate every possible hallucination.

Model calls have a 120-second HTTP timeout; advisory GitHub calls use 15 seconds.
All advisory HTTP/code nodes continue on error and cannot route to a task-status
change. Human QA is handled by the separate tracking workflow even while Ollama
is slow or unavailable. A failed/interrupted review is not automatically retried
for the same commit; details and manual recovery limits are in
[AI-review documentation](ai-review.md).

## Deadline and failure

`deadline.py` holds a monotonic deadline. `/tasks` establishes it before workspace
preparation and passes the same timestamp to the worker thread. Git, Codex and
pytest use only the remaining time; Git calls are also capped at 120 seconds.
Timeout kills the subprocess group. An expired attempt cannot enter a new work
phase. Every explicit retry gets its own 1,800-second budget.

Cleanup and recording failure can exceed the deadline slightly. When there is
no time to save a verified checkpoint, automatic retry is refused. No destructive
rollback is performed. Drop rejects active/superseded attempts and preserves
all files and prior error information.

## Security and operational boundaries

- All runner endpoints require `X-API-Key`; absent configuration fails closed.
- Agent/tests receive an environment allowlist without runner/Git/API keys.
- Codex uses workspace-write with network disabled; tests use macOS
  `sandbox-exec`, block network and deny writes to `.git`.
- The test sandbox allows host file reads. This is not a read-isolated container
  for adversarial code. Keep host credentials protected; neither environment
  filtering nor the file marker scan is a complete secret-isolation guarantee.
- Git publication filters databases, caches, hidden files and credential-like
  filenames and blocks known secret markers. Manual review remains necessary.
- Workflow exports contain credential references, not credential values. Do not
  commit n8n database dumps, execution/pinned data or decrypted credential exports.
- Public PR test summaries contain exit code and timeout status. Raw commands,
  stdout/stderr and internal failure details stay behind runner authentication.
  Agent summaries/questions and owner specifications must also be free of secrets.
- The runner is single-process, keeps history only in memory and has no TLS.
  Host restart requires manual startup/recovery; do not restart during an attempt.
- Owner and n8n share the configured GitHub account. Author checks enforce the
  configured account but cannot independently distinguish its human and service
  sessions. The coding agent has no GitHub approval capability.
- Start/PR tracking fail closed at 100 comments. Cross-service updates are not
  atomic, so failures between acceptance, comments and labels may need recovery.

See [final audit](final-technical-check.md) and [operating guide](basic-b-qa.md)
for test evidence and the remaining practical limits.
