#!/usr/bin/env bash
# The built frontend proxies /api and /media to the backend (src/hooks.server.ts):
# runs `node build` against a stdlib fake backend and checks what the local
# profile relies on: status and Set-Cookie pass through, a 2 MB upload arrives
# whole, an SSE answer streams (first event before the last is sent), Range
# requests work, X-Forwarded-For is set, pages are still served by SvelteKit.
# Needs a build (npm run build). Loopback only, random free ports.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ -f build/index.js ]] || { echo "proxy-check: no build/ (run npm run build)"; exit 1; }

free_port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
BE=$(free_port); FE=$(free_port)
tmp="$(mktemp -d)"; pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true; rm -rf "$tmp"' EXIT

cat > "$tmp/fake.py" <<'PY'
import sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def send(self, code, body, ctype="text/plain", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/api/ping":
            xff = self.headers.get("X-Forwarded-For", "")
            self.send(200, f"pong xff={xff}".encode(), extra=[("Set-Cookie", "a=1; Path=/"), ("Set-Cookie", "b=2; Path=/")])
        elif self.path == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for i in range(3):
                chunk = f"data: {i} {time.time():.3f}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk)); self.wfile.flush()
                time.sleep(1)
            self.wfile.write(b"0\r\n\r\n")
        elif self.path == "/media/x.bin":
            data = bytes(range(256)) * 4
            r = self.headers.get("Range")
            if r:
                a, b = r.split("=")[1].split("-")
                part = data[int(a):int(b) + 1]
                self.send(206, part, "application/octet-stream", [("Content-Range", f"bytes {a}-{b}/{len(data)}")])
            else:
                self.send(200, data, "application/octet-stream")
        else:
            self.send(404, b"nope")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        if not n and self.headers.get("Transfer-Encoding") == "chunked":
            while True:
                size = int(self.rfile.readline().strip(), 16)
                if size == 0: self.rfile.readline(); break
                body += self.rfile.read(size); self.rfile.readline()
        self.send(201, f"got {len(body)}".encode())

ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
python3 "$tmp/fake.py" "$BE" & pids+=($!)
HOST=127.0.0.1 PORT=$FE API_PROXY_TARGET="http://127.0.0.1:$BE" BODY_SIZE_LIMIT=Infinity node build >"$tmp/node.log" 2>&1 & pids+=($!)
for _ in $(seq 1 50); do curl -s -o /dev/null "http://127.0.0.1:$FE/" && break; sleep 0.2; done

fails=0
check() { if "${@:2}"; then echo "  ok  $1"; else echo "  FAIL $1"; fails=$((fails + 1)); fi; }
U="http://127.0.0.1:$FE"

out="$(curl -s -D "$tmp/h" "$U/api/ping")"
check "GET /api passes through with X-Forwarded-For" bash -c '[[ $0 == "pong xff=127.0.0.1" || $0 == "pong xff=::ffff:127.0.0.1" ]]' "$out"
check "both Set-Cookie headers pass through" test "$(grep -ci '^set-cookie' "$tmp/h")" = 2
head -c 2097152 /dev/urandom > "$tmp/up"
# A browser sends Origin on POST; on plain http it never matches the https origin
# adapter-node assumes, which is why svelte.config.js turns SvelteKit's form check off.
out="$(curl -s -X POST -H "Origin: $U" -H 'Content-Type: multipart/form-data; boundary=x' --data-binary @"$tmp/up" "$U/api/upload")"
check "2 MB POST arrives whole" test "$out" = "got 2097152"
first="$(curl -sN "$U/api/stream" 2>/dev/null | head -1 | awk '{print $3}' || true)"
now="$(date +%s.%N)"
# The pipeline ends about a second after the first event (curl's next write hits
# the closed pipe); a buffered stream would deliver the first event 2+ s late.
check "SSE streams (first event early)" python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) - float(sys.argv[2]) < 1.5 else 1)' "$now" "${first:-0}"
out="$(curl -s -H 'Range: bytes=10-19' -o "$tmp/r" -w '%{http_code} %{size_download}' "$U/media/x.bin")"
check "Range request on /media gives 206 with 10 bytes" test "$out" = "206 10"
code="$(curl -s -o /dev/null -w '%{http_code}' "$U/api/nothing")"
check "backend status codes pass through (404)" test "$code" = 404
code="$(curl -s -o "$tmp/page" -w '%{http_code}' "$U/login")"
check "pages are served by SvelteKit, not proxied" bash -c '[[ $0 == 200 ]] && grep -q "<html" "$1"' "$code" "$tmp/page"
kill "${pids[0]}"; sleep 0.3
code="$(curl -s -o /dev/null -w '%{http_code}' "$U/api/ping")"
check "backend down gives 502" test "$code" = 502

(( fails == 0 )) && echo "proxy-check: all passed" || { echo "proxy-check: $fails failed"; cat "$tmp/node.log"; exit 1; }
