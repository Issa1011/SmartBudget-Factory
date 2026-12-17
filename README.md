# SmartBudget Factory

An AI-assisted software factory that turns small, human-approved GitHub issues
into tested SmartBudget pull requests. GitHub is the task board, n8n coordinates
the work, Ollama refines specifications and provides advisory PR reviews; a local Python
runner invokes Codex.
The owner approves scope, reviews the result and merges. AI never approves or
merges tasks.

## Delivered application

All six functional issues are closed with the `Done` label and their PRs merged:

| Feature | Issue | PR |
|---|---|---|
| Expense registration | [#2](https://github.com/Issa1011/SmartBudget-Factory/issues/2) | [#4](https://github.com/Issa1011/SmartBudget-Factory/pull/4) |
| Income registration | [#3](https://github.com/Issa1011/SmartBudget-Factory/issues/3) | [#6](https://github.com/Issa1011/SmartBudget-Factory/pull/6) |
| Monthly budget | [#7](https://github.com/Issa1011/SmartBudget-Factory/issues/7) | [#8](https://github.com/Issa1011/SmartBudget-Factory/pull/8) |
| Current-month financial overview | [#9](https://github.com/Issa1011/SmartBudget-Factory/issues/9) | [#10](https://github.com/Issa1011/SmartBudget-Factory/pull/10) |
| One savings goal | [#11](https://github.com/Issa1011/SmartBudget-Factory/issues/11) | [#12](https://github.com/Issa1011/SmartBudget-Factory/pull/12) |
| Expenses sorted by amount, largest first | [#17](https://github.com/Issa1011/SmartBudget-Factory/issues/17) | [#18](https://github.com/Issa1011/SmartBudget-Factory/pull/18) |

SmartBudget uses Streamlit and SQLite. Money is handled with `Decimal` and stored
as decimal text. The database is local and excluded from Git.

## Advanced features

The advanced part is implemented:

- **The factory's own check (`Flagged`):** the runner runs the tests itself and
  publishes only if they pass. PRs that change existing tests, `conftest.py` or
  `.github/` get the `Flagged` label and a warning. Issue #17 / PR #18 is a real example.
- **Docker isolation of the agent:** optional mode where Codex runs in a closed
  container without GitHub credentials; see the
  [agent container guide](factory/agent-container/README.md).
- **AI review:** Ollama posts an advisory comment on the PR; it never approves or merges.
- **Review comments back to the agent:** the owner writes `/factory qa` with feedback
  on the issue, and the agent revises the same PR. Reviews written directly on the
  GitHub PR are not read by the factory.
- **Metrics:** lead times, attempts, questions, Stuck and QA iterations per task in
  [docs/metrics.md](docs/metrics.md).

## Run SmartBudget

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r factory/runner/requirements-dev.txt
.venv/bin/python -m streamlit run smartbudget/app.py
```

This installs both application and runner test dependencies. To run only the app,
install `smartbudget/requirements.txt` instead. See
[application usage](smartbudget/README.md).

## Run the factory

The tested host is macOS with Git, Python, Codex CLI, Docker Desktop/n8n and
Ollama (`llama3.2:latest`). The runner's project-test sandbox requires macOS
`sandbox-exec`; it blocks publication when that sandbox is unavailable.

1. Configure GitHub access and Git identity on the host and sign in to Codex CLI.
2. Set `RUNNER_API_KEY` securely in the runner process environment, then run
   `.venv/bin/python factory/runner/runner.py`. Keep exactly one runner process.
3. Import the four files in `factory/workflows/` into n8n and bind a GitHub
   credential and a Header Auth credential (`X-API-Key`, matching the runner).
   Exported credential references are identifiers, not portable credentials.
4. Check the configured owner/repository and service addresses. This installation
   uses `Issa1011/SmartBudget-Factory`, runner port 8000 and Ollama port 11434 via
   `host.docker.internal` from Docker Desktop. Never expose the runner to the
   public internet without suitable transport/access protection.
5. Publish the four workflows. Each polls once per minute. A healthy runner alone
   does not verify Codex login, GitHub access or the project's dependencies.

No keys belong in code, workflow exports, issues, specifications or documentation.
See [runner API and startup](factory/runner/README.md) for authentication,
request schemas and recovery. Starting the runner manually is still required
after host/process restart; this project does not install a service manager.

## Human control and lifecycle

Normal flow:

`Ideas → Refining → Ready for approval → Approved → Building → Your QA → Done`

Only the owner approves a new specification by setting `Approved`. At `Your QA`,
the owner merges, closes the PR, or requests a correction on the issue:

```text
/factory qa <current-runner-task-id>
Describe the correction within the approved scope and how to verify it.
```

The explicit owner command is the human decision to reimplement. Start Task
validates the issue owner, comment author, current task ID and nonempty feedback,
then records `Approved` and stops that run. The next poll starts a new attempt:

`Your QA → Approved → Building → Your QA`

No second manual approval is required. AI-generated advice is not an approval.
The original specification and feedback are carried into the new attempt, and
the existing open PR is updated. The configured owner and factory currently
share one GitHub account; this limits independent actor attribution in the audit
trail. The coding agent has no tool for changing task approval.

Other owner commands:

- At `Stuck`: `/factory retry <current-task-id>` with optional guidance.
- At `Stuck` or `Your QA`: `/factory drop <current-task-id>`.
- At `Waiting for you`: answer the latest factory question in an issue comment.

Drop preserves the workspace and history, prevents retries, and sets `Dropped`.
It does not delete work, close PRs, or cancel a running process. A closed unmerged
PR becomes `Stuck`; only human merge of the current tested PR leads to `Done`.

## Advanced: advisory AI review

After creating or updating a factory PR, Collect runner results asks the existing
Ollama `llama3.2:latest` model to compare the approved task specification (including
acceptance criteria) with the actual GitHub PR patches. The resulting PR comment
lists potentially satisfied criteria with quoted diff evidence, possible gaps and
uncertainties. This is static analysis: the model does not run code or tests.

A durable comment marker records the head commit before calling Ollama. Repeated
collection skips that commit; a new head commit can receive a new review. An
Ollama error, timeout or unusable answer produces an unavailable notice, never
`Stuck`, approval or merge. Track Pull request continues to move a valid current
PR to `Your QA` independently. Only the owner makes the final decision.

The model has no tools or write authority. The workflow publishes a plain
advisory comment, not a GitHub approving review. It checks the PR head/base again
before publication and discards stale conclusions. Diff/context limits and
incomplete patches are disclosed in the comment. The five completed tasks are
not backfilled or reopened. See [AI-review tests and limits](docs/ai-review.md).

## Advanced: Flagged and metrics

The factory adds `Flagged` to a PR and its issue when existing tests, any
`conftest.py` or `.github/` change, with a warning comment and a warning section
listing the flagged files in the PR description: tests may pass because the agent
changed them. New tests alone do not trigger it. Status changes preserve this supplementary label;
the owner retains the final decision.

A small persistent SQLite ledger counts Done/first-run tasks, coding-agent
questions, Stuck events, retries, QA iterations and measured work time. Repeated
delivery is deduplicated. Show the overview with:

```sh
.venv/bin/python factory/runner/metrics.py
.venv/bin/python factory/runner/metrics.py --write-docs   # needs gh auth; read-only
```

`--write-docs` reads label events with `gh api` and writes [docs/metrics.md](docs/metrics.md)
and `docs/metrics.json`: per-task Approved → first Your QA and Approved → Done
times with median and mean. Answers to agent questions are shown separately and
do not count as an extra Building attempt for first-run success.

See [group-1 design, historical evidence, tests and limits](docs/advanced-group1.md)
for the one-time historical import, metric definitions and missing-data markers.
No separate dashboard is introduced.

## Advanced: agent in a closed container

Optionally, Codex runs in its own container on the internal Docker network
`factory-agent-net`, which can reach only an egress proxy that allows the OpenAI
model/login hosts (`chatgpt.com`, `auth.openai.com`, `api.openai.com`). The
container gets the workspace (`.git` read-only) and a read-only Codex login, but
no GitHub token, SSH keys, `~/.gitconfig` or `RUNNER_API_KEY`. Only the runner
commits and pushes. The default stays host mode.

```sh
docker compose -f factory/agent-container/docker-compose.yml build
docker compose -f factory/agent-container/docker-compose.yml up -d egress-proxy
factory/agent-container/verify.sh          # network, host files, real Codex run, deadline kill
FACTORY_AGENT_MODE=docker .venv/bin/python factory/runner/runner.py   # with RUNNER_API_KEY as usual
```

The Codex login remains a secret inside the container and allowed OpenAI hosts
can still carry data; see the [threat model and verification](factory/agent-container/README.md).

## Tests

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider
node --test factory/tests/test_review_output.js factory/tests/test_quality_output.js
```

The Python command runs all Python tests, including the runner's local Git fixtures and
SmartBudget's isolated database/UI tests. It does not start real Codex or write
to GitHub. The Node.js regression test checks faithful formatting of diff evidence.
Real n8n workflow logic is tested separately in a disposable container
against HTTP fixtures; see [workflow test instructions](docs/basic-b-qa.md).

## Layout and documentation

- `smartbudget/`: Streamlit application, SQLite access, validation and tests.
- `factory/runner/`: authenticated Flask API, isolated workspaces, coding agent,
  shared deadline, tested publication and runner tests.
- `factory/workflows/`: four n8n exports; no decrypted credentials or pinned data.
- `factory/agent-container/`: agent image, closed network, egress proxy and `verify.sh`.
- `factory/tests/`: isolated n8n integration fixtures and lifecycle checks.
- [Architecture](docs/architecture.md): components, state transitions and trust boundaries.
- [QA and operating guide](docs/basic-b-qa.md): reproducible workflow tests and limitations.
- [Final technical audit](docs/final-technical-check.md): results and remaining constraints.
- [Issue #9 QA evidence](docs/issue-9-qa-log.md): historical real QA iteration.

Each runner attempt has one shared 30-minute work deadline from workspace
preparation through Codex, tests and Git. Cleanup can take a short additional
period. Executable task history is in memory; do not restart the runner during work.
Metrics persist separately in SQLite.
Comment processing is limited to 100 comments, and cross-service operations are
not atomic. These are documented limits, not claims of production-grade recovery.
