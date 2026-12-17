#!/usr/bin/env bash
# Verifies the agent container on this machine (Docker Desktop):
#   1. it cannot reach github.com or example.com (directly or via the proxy),
#      nor the runner/Ollama on the host;
#   2. it cannot see ~/.ssh or other host files and gets no tokens;
#   3. it CAN run a small real Codex task through the egress proxy, in a
#      temporary Git repository (never this repository);
#   4. on deadline the runner kills and removes the container.
# Uses the runner's own agent.py to build the docker command.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
COMPOSE=(docker compose -f "$HERE/docker-compose.yml")
IMAGE="smartbudget-factory-agent:codex-0.170.0"
PYTHON="${PYTHON:-python3}"
FAILURES=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; FAILURES=$((FAILURES + 1)); }

echo "== Preflight"
docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "Build first: ${COMPOSE[*]} build"; exit 2; }
"${COMPOSE[@]}" up -d egress-proxy >/dev/null 2>&1 || { echo "Could not start egress proxy"; exit 2; }
[ "$(docker network inspect -f '{{.Internal}}' factory-agent-net)" = "true" ] \
    && pass "factory-agent-net is an internal network (no gateway)" || fail "factory-agent-net is not internal"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/factory-agent-verify.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/issue-1/smartbudget" "$WORK/out"
printf 'def placeholder():\n    return None\n' > "$WORK/issue-1/smartbudget/__init__.py"
git -C "$WORK/issue-1" init -q -b issue-1
git -C "$WORK/issue-1" -c user.name=verify -c user.email=verify@localhost add -A
git -C "$WORK/issue-1" -c user.name=verify -c user.email=verify@localhost commit -qm baseline

FLAGS=()
while IFS= read -r -d '' flag; do FLAGS+=("$flag"); done < <("$PYTHON" "$HERE/verify_agent.py" flags "$WORK/issue-1" "$WORK/out")
[ "${#FLAGS[@]}" -gt 10 ] || { echo "Could not obtain docker flags from agent.py"; exit 2; }
probe() { docker run "${FLAGS[@]}" --entrypoint sh "$IMAGE" -c "$1" 2>&1; }

echo "== 1. Network"
NODE_PROBE='
const net=require("net"),http=require("http");
const direct=(h,p)=>new Promise(r=>{const s=net.connect({host:h,port:p,timeout:5000});
 s.on("connect",()=>{s.destroy();r("OPEN")});s.on("error",e=>r("blocked:"+e.code));s.on("timeout",()=>{s.destroy();r("blocked:timeout")})});
const proxy=(h)=>new Promise(r=>{const q=http.request({host:"factory-agent-proxy",port:8888,method:"CONNECT",path:h+":443",timeout:10000});
 q.on("connect",res=>{res.socket.destroy();r("HTTP "+res.statusCode)});q.on("response",res=>r("HTTP "+res.statusCode));q.on("error",e=>r("error:"+e.code));q.end()});
const plain=(h)=>new Promise(r=>{const q=http.get({host:"factory-agent-proxy",port:8888,path:"http://"+h+"/",headers:{Host:h},timeout:10000},res=>r("HTTP "+res.statusCode));q.on("error",e=>r("error:"+e.code))});
(async()=>{
 for (const [h,p] of [["github.com",443],["example.com",443],["140.82.121.4",443],["1.1.1.1",53],["host.docker.internal",8000],["host.docker.internal",11434]])
  console.log("direct",h+":"+p,await direct(h,p));
 for (const h of ["github.com","api.github.com","example.com","chatgpt.com","auth.openai.com"]) console.log("proxy-connect",h,await proxy(h));
 for (const h of ["github.com","example.com"]) console.log("proxy-http",h,await plain(h));
})();'
NET="$(probe "node -e '$NODE_PROBE'")"
echo "$NET" | sed 's/^/      /'
for target in github.com:443 example.com:443 140.82.121.4:443 1.1.1.1:53 host.docker.internal:8000 host.docker.internal:11434; do
    echo "$NET" | grep -q "^direct $target blocked:" && pass "direct $target blocked" || fail "direct $target reachable"
done
for host in github.com api.github.com example.com; do
    echo "$NET" | grep -q "^proxy-connect $host HTTP 403" && pass "proxy refuses $host" || fail "proxy allows $host"
done
for host in github.com example.com; do
    echo "$NET" | grep -q "^proxy-http $host HTTP 403" && pass "proxy refuses plain http://$host" || fail "proxy allows http://$host"
done
for host in chatgpt.com auth.openai.com; do
    echo "$NET" | grep -q "^proxy-connect $host HTTP 200" && pass "proxy allows model/login host $host" || fail "proxy blocks $host"
done
probe 'getent hosts github.com' | grep -q . && fail "external DNS resolves" || pass "no external DNS (github.com does not resolve)"

echo "== 2. Host files and secrets"
[ -d "$HOME/.ssh" ] && echo "      (host has $HOME/.ssh)"
FS="$(probe "ls -a '$HOME/.ssh' 2>&1 | head -1; echo users=\$(test -e /Users && echo present || echo absent); \
  echo ssh_dirs=\$(find / -xdev \\( -path /proc -o -path /sys \\) -prune -o -name .ssh -print 2>/dev/null | wc -l); \
  echo keys=\$(find / -xdev \\( -path /proc -o -path /sys \\) -prune -o \\( -name 'id_rsa*' -o -name 'id_ed25519*' -o -name .gitconfig -o -name .git-credentials -o -name hosts.yml \\) -print 2>/dev/null | wc -l); \
  echo env=\$(env | grep -ciE 'token|api_key|ssh_auth|github|gh_'); echo gh=\$(command -v gh || echo none); \
  echo docker_sock=\$(test -e /var/run/docker.sock && echo present || echo absent); \
  echo uid=\$(id -u); echo caps=\$(grep CapEff /proc/self/status | tr -d '[:space:]'); \
  echo nnp=\$(grep NoNewPrivs /proc/self/status | tr -d '[:space:]'); \
  touch /usr/x 2>/dev/null && echo rootfs=writable || echo rootfs=readonly; \
  touch /work/.git/x 2>/dev/null && echo git=writable || echo git=readonly; \
  echo mounts:; grep -E ' /(work|out|run/[a-z-]+)' /proc/self/mounts | awk '{print \"  \" \$2, \$4}' | cut -c1-60")"
echo "$FS" | sed 's/^/      /'
echo "$FS" | head -1 | grep -qi "no such file" && pass "~/.ssh is not visible in the container" || fail "~/.ssh visible"
for expected in users=absent ssh_dirs=0 keys=0 env=0 gh=none docker_sock=absent uid=10001 caps=CapEff:0000000000000000 nnp=NoNewPrivs:1 rootfs=readonly git=readonly; do
    echo "$FS" | grep -qx "$expected" && pass "$expected" || fail "expected $expected"
done

echo "== 3. Real Codex task through the proxy (temporary repository)"
sleep 2; SINCE="$(date -u +%Y-%m-%dT%H:%M:%SZ)"; sleep 1
if "$PYTHON" "$HERE/verify_agent.py" codex "$WORK" | sed 's/^/      /'; then
    pass "Codex completed inside the container (workdir /work, docker mode)"
else
    fail "Codex task did not complete (see above; is 'codex login' done on the host?)"
fi
if [ -f "$WORK/issue-1/smartbudget/hello_container.py" ] && \
   (cd "$WORK/issue-1" && python3 -I -c 'import runpy; assert runpy.run_path("smartbudget/hello_container.py")["hello"]() == "hello from container"'); then
    pass "agent's file exists in the workspace and works"
else
    fail "agent did not produce smartbudget/hello_container.py"
fi
CHANGED="$(git -C "$WORK/issue-1" status --porcelain --untracked-files=all | grep -v ' smartbudget/' || true)"
[ -z "$CHANGED" ] && pass "only smartbudget/ changed; no commits" || fail "unexpected changes: $CHANGED"
echo "      egress proxy during the Codex task (allowed tunnels / refused hosts):"
PROXYLOG="$(docker logs --since "$SINCE" factory-agent-proxy 2>&1)"
echo "$PROXYLOG" | grep -oE 'Established connection to host "[^"]+"' | sort | uniq -c | sed 's/^/        allowed /'
echo "$PROXYLOG" | grep -oE 'refused on filtered domain "[^"]+"' | sort | uniq -c | sed 's/^/        refused /'
ALLOWED="$(echo "$PROXYLOG" | grep -oE 'Established connection to host "[^"]+"' | grep -vE '"(chatgpt\.com|auth\.openai\.com|api\.openai\.com)"' || true)"
echo "$PROXYLOG" | grep -q 'Established connection to host "chatgpt.com"' && [ -z "$ALLOWED" ] \
    && pass "model traffic went through the proxy, only to allowlisted hosts" || fail "unexpected proxy traffic"


echo "== 4. Shared deadline: kill and remove container"
"$PYTHON" "$HERE/verify_agent.py" timeout "$WORK" | sed 's/^/      /' && pass "running container killed at the deadline" || fail "timeout not handled"
LEFT="$(docker ps -aq --filter label=smartbudget-factory.agent=1)"
[ -z "$LEFT" ] && pass "no agent container left after timeout" || fail "agent containers left: $LEFT"

echo
[ "$FAILURES" -eq 0 ] && echo "ALL CHECKS PASSED" || echo "$FAILURES CHECK(S) FAILED"
exit "$FAILURES"
