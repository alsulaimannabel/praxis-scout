"""SpitalVerse Praxis-Scout server. Standard library only.

Run: /opt/homebrew/opt/python@3.14/bin/python3.14 server.py   (port 8765)

Endpoints:
  GET  /                      UI
  GET  /api/status            key presence (never values), model roles, prices
  POST /api/run               start a run, returns {run_id}
  GET  /api/stream/<run_id>   server-sent events for that run
  GET  /api/run/<run_id>      snapshot
  POST /api/draft/<run_id>    {idx, action: edit|approve|reject|redraft, subject, body, lang}
  POST /api/compare/<run_id>  {kind: write|sort, idx, model_a, model_b, lang}
  GET  /api/export/<run_id>.json|.csv
  GET  /api/eml/<run_id>/<idx>
There is no send function anywhere.
"""
import json
import os
import queue
import threading
import uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

from scout import config, models, pipeline, compare, export, nebius

ROOT = Path(__file__).resolve().parent
FIXTURE_ALLOWED = os.environ.get("SCOUT_FIXTURE") == "1"
RUNS = {}
LOCK = threading.Lock()


class RunState:
    def __init__(self, run):
        self.run = run
        self.events = []
        self.subscribers = []
        self.finished = False

    def emit(self, event, data):
        item = {"event": event, "data": data}
        with LOCK:
            self.events.append(item)
            subs = list(self.subscribers)
        for q in subs:
            q.put(item)
        if event in ("done", "error"):
            self.finished = True


def start_run(params):
    run_id = uuid.uuid4().hex[:10]
    state = RunState(None)
    run = pipeline.Run(params, state.emit)
    state.run = run
    RUNS[run_id] = state
    threading.Thread(target=run.run, daemon=True).start()
    return run_id


class Handler(BaseHTTPRequestHandler):
    server_version = "PraxisScout/0.1"

    def log_message(self, fmt, *args):  # quieter log, never prints bodies
        if "/api/stream" not in (args[0] if args else ""):
            super().log_message(fmt, *args)

    # ----- helpers -----
    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text, ctype, filename=None):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _state(self, run_id):
        st = RUNS.get(run_id)
        if not st:
            self._json({"error": "unknown run"}, 404)
        return st

    # ----- GET -----
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
            return self._text(html, "text/html")
        if path == "/api/status":
            return self._json({"keys": config.key_status(), "roles": models.registry(),
                               "models": models.all_model_ids(), "no_send": True,
                               "fixture_allowed": FIXTURE_ALLOWED})
        if path.startswith("/api/stream/"):
            return self._stream(path.rsplit("/", 1)[-1])
        if path.startswith("/api/run/"):
            st = self._state(path.rsplit("/", 1)[-1])
            if st:
                return self._json(st.run.snapshot())
            return
        if path.startswith("/api/export/"):
            name = path.rsplit("/", 1)[-1]
            run_id, _, ext = name.partition(".")
            st = self._state(run_id)
            if not st:
                return
            snap = st.run.snapshot()
            if ext == "csv":
                return self._text(export.to_csv(snap), "text/csv", f"praxis-scout-{run_id}.csv")
            return self._text(export.to_json(snap), "application/json", f"praxis-scout-{run_id}.json")
        if path.startswith("/api/eml/"):
            _, _, _, run_id, idx = path.split("/")
            st = self._state(run_id)
            if not st:
                return
            p = next((x for x in st.run.practices if str(x.get("idx")) == idx), None)
            if not p or not p.get("draft"):
                return self._json({"error": "no draft"}, 404)
            return self._text(export.to_eml(p), "message/rfc822", f"draft-{export.slug(p['name'])}.eml")
        self._json({"error": "not found"}, 404)

    def _stream(self, run_id):
        st = RUNS.get(run_id)
        if not st:
            return self._json({"error": "unknown run"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        q = queue.Queue()
        with LOCK:
            backlog = list(st.events)
            st.subscribers.append(q)
        try:
            for item in backlog:
                self._send_event(item)
            if st.finished:
                return
            while True:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._send_event(item)
                if item["event"] in ("done", "error"):
                    return
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            with LOCK:
                if q in st.subscribers:
                    st.subscribers.remove(q)

    def _send_event(self, item):
        payload = json.dumps(item["data"], ensure_ascii=False)
        self.wfile.write(f"event: {item['event']}\ndata: {payload}\n\n".encode("utf-8"))
        self.wfile.flush()

    # ----- POST -----
    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/run":
            clean = {k: v for k, v in body.items() if not str(k).startswith("_")}
            if clean.get("fixture") and FIXTURE_ALLOWED:
                # Offline demo on a hand written FIXTURE page, clearly labelled. Never a real website.
                from tests.fixtures import FIXTURE_PAGES, FIXTURE_URL
                clean.update({"_fixture_pages": FIXTURE_PAGES, "_fixture_url": FIXTURE_URL,
                              "_fixture_name": "FIXTURE Privatpraxis Dr. Beispiel (not a real website)"})
            return self._json({"run_id": start_run(clean)})
        if path.startswith("/api/draft/"):
            st = self._state(path.rsplit("/", 1)[-1])
            if not st:
                return
            return self._draft_action(st, body)
        if path.startswith("/api/compare/"):
            st = self._state(path.rsplit("/", 1)[-1])
            if not st:
                return
            return self._compare(st, body)
        self._json({"error": "not found"}, 404)

    def _draft_action(self, st, body):
        run = st.run
        idx = body.get("idx")
        p = next((x for x in run.practices if x.get("idx") == idx), None)
        if not p:
            return self._json({"error": "unknown practice"}, 404)
        action = body.get("action")
        from scout import rules
        if action == "edit":
            d = p.setdefault("draft", {})
            d["subject"] = body.get("subject", d.get("subject", ""))
            d["body"] = body.get("body", d.get("body", ""))
            d["rules"] = rules.check_draft(d["subject"], d["body"], [c["url"] for c in p.get("claims", [])],
                                           lang=d.get("lang", "de"))
            d["status"] = "edited"
        elif action in ("approve", "reject"):
            if not p.get("draft"):
                return self._json({"error": "no draft"}, 400)
            p["draft"]["status"] = "approved" if action == "approve" else "rejected"
        elif action == "redraft":
            lang = body.get("lang") or run.lang
            run._draft_one(p, lang=lang)
        else:
            return self._json({"error": "unknown action"}, 400)
        return self._json({"practice": run._public(p), "totals": run.totals(), "sent": False})

    def _compare(self, st, body):
        run = st.run
        kind = body.get("kind", "write")
        a, b = body.get("model_a"), body.get("model_b")
        if not a or not b:
            return self._json({"error": "two models required"}, 400)
        if kind == "write":
            p = next((x for x in run.practices if x.get("idx") == body.get("idx")), None)
            if not p or not p.get("claims"):
                return self._json({"error": "practice with verified claims required"}, 400)
            result = compare.compare_write(run, p, a, b, lang=body.get("lang") or run.lang)
        else:
            result = compare.compare_sort(run, a, b)
        result["totals"] = run.totals()
        return self._json(result)


def main(port=8765):
    nebius.load_pricing()
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Praxis-Scout on http://localhost:{port}  keys: {config.key_status()}  (no send function exists)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    import sys
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
