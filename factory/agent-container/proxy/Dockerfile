# Egress proxy for factory-agent-net: CONNECT only to allowlisted hosts on 443.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
RUN apk add --no-cache tinyproxy=1.11.2-r0 coreutils
COPY tinyproxy.conf allowlist /etc/tinyproxy/
USER tinyproxy
EXPOSE 8888
# Line-buffered log so `docker logs factory-agent-proxy` shows requests immediately.
ENTRYPOINT ["stdbuf", "-oL", "-eL", "tinyproxy", "-d", "-c", "/etc/tinyproxy/tinyproxy.conf"]
