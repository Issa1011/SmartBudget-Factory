# Advanced group 1: quality warnings and metrics

## Design and authority

`Flagged` is an additional GitHub label, created with a quality-review description.
After a current factory PR is created or updated, a deterministic branch in
Collect runner results inspects the GitHub changed-file metadata. It adds
`Flagged` to both PR and linked issue when:

- an existing test is modified, removed or renamed (including a rename out of a test path);
- any path inside `.github/` is added, modified, removed or renamed;
- any `conftest.py`, in any directory, is added, modified, removed or renamed
  (it can override fixtures for every test below it).

An added or copied test alone does not trigger it. Test recognition uses `test/`,
`tests/`, `testing/`, `__tests__/`, `test_*`, `*_test` and `.test.`/`.spec.` names.
Unconventionally named tests can be missed. The existing runner prohibition on
agent changes outside `smartbudget/` remains; the quality branch is additional
inspection, not permission to change `.github/`.

The branch reads pages of 100 files, up to GitHub's 3,000-file API limit. A failed
file fetch or reaching that limit conservatively flags an incomplete inspection.
It rechecks the PR head/base and open state before writing. A PR comment explains
that the agent may have made tests pass by changing tests and that passing tests
alone are insufficient. The same warning and file list is placed in the PR
description between `FACTORY-FLAGGED-SECTION` markers; a later run replaces only
that section and keeps all other description text. A new factory PR update
rewrites the description and the quality branch then adds the current section again. No model decides this rule. Flagged never approves,
merges, blocks human QA or replaces the status label. All four workflows retain
non-status labels when changing status. Only the owner removes a warning label;
a later clean commit does not automatically erase earlier concerns.

Warning comments use a commit marker to suppress sequential duplicate delivery.
Comment lookup currently stops at 100 comments; if lookup fails or is full, the
labels remain but a new warning comment is withheld to avoid duplicate spam.
Concurrent GitHub operations are not atomic: simultaneous runs can still duplicate
a comment or race with manual label edits. GitHub write failures are visible in
n8n; the independent tracking workflow still allows human QA.

API references: [PR files and pagination](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files)
and [additive labels](https://docs.github.com/en/rest/issues/labels#add-labels-to-an-issue).

## Durable metrics and definitions

The Python runner uses standard-library SQLite at `factory/state/metrics.sqlite3`.
`FACTORY_METRICS_DB` can select another persistent path. The file is created with
owner-only permissions and excluded from Git. It contains IDs, states, timestamps,
durations and evidence references; no prompts, answers, logs or credentials.

- **Done:** distinct issues recorded after the matched, human-merged PR reaches Done.
- **First run:** a Done issue with exactly one Building attempt (initial, retry or QA)
  that completed, and a complete attempt history. Two observed Building attempts
  prove it was not first-run; insufficient history is unknown. A continuation after
  the owner answers a question resumes the same attempt: it is counted separately as
  an answer and does not make the task a non-first-run.
- **Questions:** one structured `waiting_for_you` result per runner task ID. A message
  containing multiple sentences/questions is one question event.
- **Stuck:** each distinct failure cause observed when a workflow sets Stuck. Runner
  failure, closed PR, start failure and refinement failure use stable cause IDs.
- **Retries:** accepted continuations of failed runner attempts.
- **QA iterations:** accepted continuations of completed attempts with owner feedback.
- **Runtime:** summed worker `started_at` to `finished_at` seconds, including Codex,
  tests and publication; excludes workspace preparation, queue time and human waiting.
  This is measured work time, not end-to-end calendar lead time or the deadline.

Accepted attempts and final results are upserted by task ID. Events have unique
keys; Done is additionally keyed by issue. Replaying a workflow does not increment
its event. A recorded request ID cannot start again after process restart (409);
the runner still does not restore executable workspaces/checkpoints from metrics.
An unavailable ledger prevents accepting new work. Failure to save a final result
leaves incomplete accounting and a local `metrics_error`, preserving the work
result. A crashed worker has unknown runtime, not invented elapsed time.

n8n posts authenticated metrics after the corresponding status transition with
three delivery attempts. There is no distributed transaction: prolonged runner
unavailability can leave a GitHub transition unrecorded. Such failures appear in
n8n and require replay/import from the GitHub audit trail. The local ledger must
be backed up separately; deleting it loses local accounting. Only one runner
process is supported, as before.

## Lead times and generated report

`metrics.py --write-docs` reads each ledger issue's label events with read-only
`gh api` calls and writes `docs/metrics.md` (Danish) and `docs/metrics.json`.
Lead time starts at the first `Approved` label and ends at the first later `Your QA`
or `Done` label; median and mean cover tasks with both timestamps. This is calendar
time including owner waiting and Stuck periods. Missing events are shown as missing,
not zero. `factory/runner/fixtures/` holds saved label events and the expected report
used by `test_lead_times.py` without network access.

## Historical evidence and demonstration

`factory/metrics-history.json` is a reviewed, idempotent metadata import. Sources
are complete issue-comment/event pages, merged PR metadata, and the runner's
remaining in-memory timestamps captured before restart. No old issue is edited.

```sh
.venv/bin/python factory/runner/metrics.py --import-history factory/metrics-history.json
.venv/bin/python factory/runner/metrics.py
.venv/bin/python factory/runner/metrics.py --json
```

The authenticated `GET /metrics` serves the same JSON. `POST /metrics/events` is
for n8n Done/Stuck accounting, not an approval endpoint. No dashboard is needed.
`+?` means a known lower bound with missing history; `?` means unknown.

Historical evidence establishes five Done issues, one known first-run success
(#11; #7 is now unknown because its question continuation is no longer counted as
a second attempt), one coding-agent question (#7), five Stuck events, at least one retry and
one QA iteration (#9). First-run status for #2 and #3 is unknown. #7 had a question
and continuation; #9 had a controlled failure, retry and QA correction. These are
not first-run successes. #9 includes the intentional fault demonstration, so its
failure/retry figures must not be presented as purely spontaneous agent failures.
Runtime is available for #9 and #11 only. Earlier manual work and missing runner
history are not reconstructed from comment timing. First-run rate is therefore
not presented as a complete five-task success percentage.

## Validation

Tests use temporary databases, local Git fixtures and synthetic issues 9001/9002
in a disposable n8n container. They do not modify the five finished tasks.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider
node --test factory/tests/test_review_output.js factory/tests/test_quality_output.js
# With the isolated workflow harness/container described in basic-b-qa.md:
.venv/bin/python factory/tests/run_group1_tests.py
.venv/bin/python factory/tests/run_workflow_tests.py
.venv/bin/python factory/tests/run_workflow_chain.py
.venv/bin/python factory/tests/run_review_tests.py
```

The group-1 suite exercises added/modified/deleted/renamed tests, `.github/`
changes, pagination beyond 100 files, duplicate warnings, supplementary-label
preservation through QA and Done, and durable-event delivery. SQLite tests cover
concurrent duplicate delivery, a fresh Python process reading persisted data,
repeat historical import, retry/question/QA separation, missing runtime and API
authentication. Verification on 17 December 2026:

- 131 Python tests and 44 subtests passed; nine JavaScript tests passed.
- 17 group-1 workflow scenarios passed, including a rename into a newly created
  test path without a false Flagged warning, `conftest.py` changes and the PR
  description warning.
- 25 existing workflow scenarios, 13 full-lifecycle steps and 18 advisory-review
  scenarios passed in disposable n8n against fixtures.
- The historical import yields five Done tasks, one known first-run success,
  one known question, five Stuck events, one known retry and one known QA iteration.
  Measured worker time: #9 = 161.770 s; #11 = 135.758 s.
- The real idle runner was restarted after preserving the historical evidence;
  its authenticated metrics endpoint still returned those five Done tasks.

No real Codex task, GitHub test PR or finished issue was created/changed for these
tests. The only intentional repository-side metadata addition was the `Flagged`
label. Runtime state and temporary test fixtures are excluded from publication.
