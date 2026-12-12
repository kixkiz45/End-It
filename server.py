"""Local web server for End It: serves the map and runs the EndIt assistant.

    python3 server.py                 -> public map on http://localhost:8765
    python3 server.py --trusted       -> trusted map (private/trusted_app) on http://localhost:8766

    python3 server.py --lan           -> also reachable from phones on the same Wi-Fi (public map only)

By default it only listens on this computer (127.0.0.1). Standard library only.
"""
import argparse
import socket
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))
import community  # noqa: E402
from alerts import alerts  # noqa: E402
import time  # noqa: E402
from collections import defaultdict, deque  # noqa: E402
from endit import providers  # noqa: E402
from endit.knowledge import Knowledge  # noqa: E402

LOCK = threading.Lock()
RECENT = defaultdict(deque)     # client address -> times of recent community reports (kept in memory only)
MAX_REPORTS_PER_HOUR = 10


class Handler(SimpleHTTPRequestHandler):
    kb = None

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("EndIt: %s\n" % (args[0].split(" ")[1] if args else ""))

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _local_reviewer(self):
        """Review actions only from this computer, and only from our own page (blocks other websites)."""
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        if self.headers.get("X-BB-Review") != "1":
            return False
        origin = self.headers.get("Origin")
        return not origin or origin.split("://")[-1].split(":")[0] in ("localhost", "127.0.0.1")

    def _read_json(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(min(n, 200_000)) or b"{}")

    def do_GET(self):
        if self.path.startswith("/api/reports"):
            if not self._local_reviewer():
                return self._json({"error": "review is only possible on the computer running End It"}, 403)
            return self._json({"reports": community.listing()})
        if self.path.startswith("/review.html") and self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._json({"error": "review is only possible on the computer running End It"}, 403)
        if self.path.startswith("/api/models"):
            names = providers.ollama_models()
            ok, why = providers.claude_ready()
            return self._json({"pending_reports": len(community.listing("pending")) if self.client_address[0] in ("127.0.0.1", "::1") else None,
                               "ollama_running": names is not None, "ollama_models": names or [],
                               "ollama_default": providers.default_ollama_model(names or []),
                               "claude_package": "pip3 install anthropic" not in why,
                               "claude_env_key": ok, "claude_model": providers.CLAUDE_MODEL,
                               "trusted": self.kb.trusted})
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/report"):
            if self.path.startswith("/api/reports/"):          # /api/reports/<id>/approve|reject
                if not self._local_reviewer():
                    return self._json({"error": "review is only possible on the computer running End It"}, 403)
                parts = self.path.strip("/").split("/")
                if len(parts) != 4 or parts[3] not in ("approve", "reject"):
                    return self._json({"error": "not found"}, 404)
                try:
                    edits = self._read_json()
                except ValueError:
                    edits = {}
                ok, msg = community.decide(parts[2], parts[3] == "approve", edits)
                note = None
                if ok and parts[3] == "approve" and edits.get("alert"):   # the reviewer chose "approve and alert"
                    try:
                        note = alerts.alert_community_report(community.get(parts[2]), send=True)
                    except Exception as e:
                        note = f"Approved, but the alert failed: {e}"
                return self._json({"ok": ok, "status": msg, "alert": note}, 200 if ok else 404)
            q = RECENT[self.client_address[0]]
            now = time.time()
            while q and now - q[0] > 3600:
                q.popleft()
            if len(q) >= MAX_REPORTS_PER_HOUR:
                return self._json({"ok": False, "message": "Too many reports from this phone in the last hour."}, 429)
            try:
                data = self._read_json()
            except ValueError:
                return self._json({"ok": False, "message": "bad request"}, 400)
            ok, msg = community.submit(data)
            if ok:
                q.append(now)
            return self._json({"ok": ok, "id": msg if ok else None, "message": None if ok else msg}, 200 if ok else 400)
        if not self.path.startswith("/api/chat"):
            return self._json({"error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(min(n, 200_000)) or b"{}")
        except ValueError:
            return self._json({"error": "bad request"}, 400)
        try:
            with LOCK:     # one answer at a time: local models are heavy
                out = providers.answer(self.kb, req.get("messages", []), req.get("provider", "auto"),
                                       req.get("model"), req.get("api_key") or None)
        except Exception as e:
            out = {"reply": f"Sorry, something went wrong: {e}", "provider": "error"}
        return self._json(out)


def lan_ip():
    """This computer's address on the local network (no data is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trusted", action="store_true", help="serve the trusted map with help locations")
    ap.add_argument("--port", type=int)
    ap.add_argument("--lan", action="store_true", help="let phones on the same Wi-Fi open the map")
    ap.add_argument("--allow-trusted-lan", action="store_true", help="(not recommended) share the TRUSTED map on Wi-Fi")
    a = ap.parse_args()
    site = ROOT / ("private/trusted_app" if a.trusted else "app")
    port = a.port or (8766 if a.trusted else 8765)
    Handler.kb = Knowledge(trusted=a.trusted)
    names = providers.ollama_models()
    print(f"EndIt: {'local models: ' + ', '.join(names) if names else 'Ollama not found; answers come straight from the data (install Ollama for a smarter EndIt)'}")
    if a.lan and a.trusted and not a.allow_trusted_lan:
        sys.exit("The trusted map (police, safe places) is not shared on Wi-Fi. Use the public map with --lan.")
    srv = ThreadingHTTPServer(("0.0.0.0" if a.lan else "127.0.0.1", port), partial(Handler, directory=str(site)))
    print(f"Serving {site.name} on http://localhost:{port}  (Ctrl+C to stop)")
    if a.lan:
        print(f"Phones on the same Wi-Fi can open:  http://{lan_ip()}:{port}")
        print("(Anyone on this Wi-Fi can open it. Only share on networks you trust.)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
