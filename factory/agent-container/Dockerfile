# Coding-agent image: Codex CLI only, no Git credentials, no gh, no network
# beyond the egress proxy that the runner attaches it to.
# Build from the repository root (see docker-compose.yml / README).
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070

ARG CODEX_VERSION=0.170.0

# git is only for local `git diff/status` by the agent; .git is mounted read-only
# and no credential helper, SSH client or token is present. python3 runs project tests.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git python3 python3-venv \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g --no-fund --no-audit "@openai/codex@${CODEX_VERSION}" \
 && npm cache clean --force \
 && codex --version | grep -qx "codex-cli ${CODEX_VERSION}"

# SmartBudget test dependencies, so the agent can run pytest without network.
COPY smartbudget/requirements.txt smartbudget/requirements-dev.txt /opt/requirements/
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r /opt/requirements/requirements-dev.txt \
 && rm -rf /opt/requirements

COPY factory/agent-container/entrypoint.sh /usr/local/bin/agent-entrypoint
RUN chmod 0755 /usr/local/bin/agent-entrypoint \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /home/agent --shell /usr/sbin/nologin agent \
 && mkdir -p /work /home/agent && chown agent:agent /work /home/agent && chmod 0700 /home/agent

ENV PATH=/opt/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    HOME=/home/agent \
    CODEX_HOME=/home/agent/.codex \
    GIT_CONFIG_NOSYSTEM=1 \
    GIT_TERMINAL_PROMPT=0 \
    PYTHONDONTWRITEBYTECODE=1

USER agent
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/agent-entrypoint"]
CMD ["--version"]
