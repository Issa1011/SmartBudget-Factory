#!/bin/sh
# Root filesystem is read-only; the runner mounts tmpfs on /tmp and on HOME
# (/home/agent). Codex refuses to place its sandbox helpers under /tmp.
# The Codex login is mounted read-only and copied so Codex can refresh it in
# memory/tmpfs; the host file is never written from the container.
set -eu
umask 077
mkdir -p "$HOME" "$CODEX_HOME"
if [ -f /run/codex-auth/auth.json ]; then
    cp /run/codex-auth/auth.json "$CODEX_HOME/auth.json"
fi
exec codex "$@"
