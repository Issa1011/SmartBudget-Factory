# Basic B – QA and operating guide

Final review: 16 December 2026. All five functional issues are now `Done` and
merged. Earlier notes about pending approval/implementation of issues #9 and
#11 are historical and superseded by this guide and the
[final technical audit](final-technical-check.md).

## Owner operations

The configured owner is `Issa1011`. Start Task requires both the issue author
and the command author to match that account. The coding agent cannot approve
specifications, change GitHub labels or merge PRs.

| Current state | Owner action | Result |
|---|---|---|
| Ready for approval | Review specification and set Approved | Factory starts implementation |
| Stuck | `/factory retry <current-task-id>`; optional guidance | New attempt, Building |
| Your QA | `/factory qa <current-task-id>` followed by nonempty feedback | Approved, then Building at next poll |
| Stuck / Your QA | `/factory drop <current-task-id>` | Dropped; files/history preserved |
| Waiting for you | Reply after the current FACTORY-QUESTION | New attempt with answer |
| Your QA | Merge current tested PR | Done |
| Your QA | Close PR without merge | Stuck |

A QA command is the owner's explicit approval of reimplementation; no model
makes this decision and no extra manual approval is required. Feedback must
refer to the latest task and remain within the approved scope. A new task ID
links to the previous attempt, and the same open PR is updated. Stale commands,
blank feedback and commands from other accounts cannot approve a revision.

Task IDs are present in FACTORY-STATUS/FACTORY-ERROR comments and the runner API.
Drop does not delete work, close the issue/PR or cancel active execution. The
runner rejects dropping running or superseded attempts and rejects resuming a
dropped attempt. A later owner retry after a closed PR needs concrete feedback
when the underlying runner attempt is completed.

## Automated tests

From the repository root:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider
# Alternatively, runner unit/integration tests only:
.venv/bin/python -m unittest discover -s factory/runner -v
```

The final Python run passed **129 tests and 53 subtests**: 89 runner tests plus
40 SmartBudget tests (after the Flagged change; previously 116 and 44). Local Git fixture commits/pushes target temporary local
repositories, not GitHub. Application tests use temporary SQLite databases.

The isolated drop test uses Flask's real test client and a real temporary file.
It checks authentication, repeat-drop idempotency, preserved file bytes/history,
rejected retry, and absence of worker/workspace-resume calls. Other tests reject
dropping active or superseded attempts.

Deadline tests prove that preparation and worker receive the same absolute
monotonic deadline: 120 seconds spent preparing leaves 1,680 seconds, not a new
30 minutes. Tests also cover expiration, no agent/publication after expiration,
and subprocess-group termination. This uses a controlled clock and a short
real Git-process timeout, not a 30-minute wall-clock wait.

## Reproduce the n8n integration tests

Use a disposable container, never the production n8n database. The harness
replaces GitHub, Ollama and runner network boundaries with HTTP fixtures and
removes all credential references. The exported workflow logic executes in
real n8n. The tested version is 2.44.5; its image is pinned below.

In one terminal, from the repository root:

```sh
.venv/bin/python factory/tests/workflow_harness.py
```

In another terminal:

```sh
qa_dir=$(mktemp -d)
.venv/bin/python factory/tests/workflow_harness.py export "$qa_dir"
docker run -d --name smartbudget-basic-b-qa --entrypoint sleep \
  -e N8N_DIAGNOSTICS_ENABLED=false -e N8N_VERSION_NOTIFICATIONS_ENABLED=false \
  docker.n8n.io/n8nio/n8n@sha256:bcb4e4917141f4a5249c8eadf2776d347f4c2ede75adfbbc82064826af9a8ead 3600
docker cp "$qa_dir/." smartbudget-basic-b-qa:/tmp/workflows
docker exec smartbudget-basic-b-qa n8n import:workflow --separate --input=/tmp/workflows
.venv/bin/python factory/tests/run_workflow_tests.py
.venv/bin/python factory/tests/run_workflow_chain.py
docker rm -f smartbudget-basic-b-qa
rm -r "$qa_dir"
```

Stop the fixture server with Ctrl-C. It listens on port 8818 so the Docker
container can reach it through `host.docker.internal`; it contains synthetic
data only. Do not mount production n8n data or credentials into the test
container. Do not import `qa-*` fixture workflows into production.

**28 independent scenarios passed**, including owner rejection, stale/empty QA,
Done exclusion, dropped/superseded attempts, PR matching, failure, drop,
specification refinement and public-log omission. Three of them cover `Flagged`:
a new and an updated PR with flags get the label on issue and PR, a warning section
and the real return code, without a state-label edit; Track keeps `Flagged`
beside `Your QA`. Unflagged scenarios assert that no label call is made.

On Linux Docker without Docker Desktop, add
`--add-host=host.docker.internal:host-gateway` to `docker run`.

**13 sequential workflow executions passed** in the full lifecycle:

`Ideas → Ready for approval → simulated owner Approved → Building → failed →
Stuck → owner retry → Building → PR → Your QA → owner QA feedback → Approved →
Building → updated PR → Your QA → simulated human merge → Done`.

The sequence asserts that QA approval creates no new runner attempt. A separate
PR-tracking run leaves `Approved` unchanged, and another tracking run cannot
move a running revision back to `Your QA` using the previous PR. These are
isolated integration results, not a claim that the five completed real tasks
were reopened or rerun.

## Historical real acceptance evidence

Issue #9 exercised controlled failure, retry, real Codex implementation and an
owner-requested QA revision. The revision passed 31 application tests and
updated PR #10 at commit `29566b02c3bbff5c1350381bdf5df8cf63a7e627`.
The original live QA loop skipped `Approved`; the final workflow correction
is verified by the isolated tests above. Historical events are not rewritten.

Issue #11 delivered one savings goal; the runner passed 40 application tests,
and subsequent manual QA verified persistence after an actual app restart.
PR #12 was merged at `9f160589d4ac1090c60326f8bfe4a14bc0492548` as its head
commit. See GitHub for the merge commit and final state. The final main baseline
is `aae3213`.

## Recovery and remaining limitations

- Runner history, idempotency keys and checkpoints live only in memory. Restart
  loses them, while workspaces remain. Never restart during work. Recovery must
  be manual when history/checkpoints are missing; do not delete work blindly.
- GitHub and runner actions are not transactional. A timeout after task
  acceptance or a failure between label/comment writes may require checking
  authenticated task history before retrying.
- The 30-minute budget bounds work and subprocess waits, not a hard-real-time
  total including cleanup. Each explicit attempt receives a fresh budget.
- Start and PR tracking stop safely at 100 comments. Unlimited comment history
  is not supported. The refinement workflow also reads only the first 100;
  long-lived issues require manual review/pagination work.
- Tests and Codex are not a fully read-isolated untrusted-code environment.
  The test sandbox permits host file reads; network and writes are restricted.
- Secret marker checks are conservative heuristics, not proof that arbitrary
  output is safe. Keep secrets out of task text/code and review public summaries.
- The shared GitHub account prevents independent human/service attribution.
- Savings progress may exceed 100%; remaining money is clamped at zero.
  Decimal rounding can show 25.025% as 25.02%. These were not specified more
  tightly and are intentionally unchanged.
- Dependencies use version ranges; macOS sandboxing and the local service setup
  limit portability. No load or multiuser acceptance claim is made.
