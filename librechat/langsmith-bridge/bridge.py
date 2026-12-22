"""LibreChat -> LangSmith bridge (standard library only).

LibreChat talks to "Langfuse" at LANGFUSE_BASE_URL. Pointing that at this service sends:

* traces  POST /api/public/otel/v1/traces -> forwarded unchanged to the OpenTelemetry
  collector, which renames attributes and exports to LangSmith (otel-collector.yaml);
* ratings POST /api/public/scores -> LangSmith feedback (`user_thumbs`) on the root run of
  the rated trace, or on the conversation's thread if that trace can't be found.

A rating carries the OTel trace ID; LangSmith keeps that in run metadata (OTEL_TRACE_ID),
which is how the bridge finds the rated root run.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COLLECTOR = os.environ.get("COLLECTOR_URL", "http://otel-collector:4318").rstrip("/")
LS_API = (os.environ.get("LANGSMITH_ENDPOINT") or "https://api.smith.langchain.com").rstrip("/")
LS_KEY = os.environ["LANGSMITH_API_KEY"]
LS_WORKSPACE = os.environ.get("LANGSMITH_WORKSPACE_ID", "")
AGENT_ID = os.environ.get("LANGSMITH_AGENT_ID", "fraud-ops-librechat")
AGENT_ENV = os.environ.get("LANGSMITH_AGENT_ENVIRONMENT", "local")
ADDRESS = f"lrn:agents/{AGENT_ID}/environments/{AGENT_ENV}"

logging.basicConfig(level=logging.INFO, format="%(asctime)s bridge %(message)s")
log = logging.getLogger()


def ls_request(method: str, path: str, body: dict | None = None) -> dict | list:
    headers = {"x-api-key": LS_KEY, "content-type": "application/json"}
    if LS_WORKSPACE:
        headers["x-tenant-id"] = LS_WORKSPACE
    req = urllib.request.Request(
        f"{LS_API}{path}", method=method, headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


_session_id: str | None = None


def session_id() -> str:
    """The tracing project (session) behind the agent's environment."""
    global _session_id
    if _session_id is None:
        query = f"kind=AGENT&id={AGENT_ID}&environment={AGENT_ENV.upper()}"
        _session_id = ls_request("GET", f"/api/v1/sessions/resolutions?{query}")["session_id"]
    return _session_id


def root_run(otel_trace_id: str) -> dict | None:
    """Find the root run for an OTel trace ID; spans can take a few seconds to be queryable.

    LangSmith keeps the OTel trace ID in run metadata (OTEL_TRACE_ID); its own trace ID is
    derived from the root span, so look the run up by metadata.
    """
    flt = f'and(eq(metadata_key, "OTEL_TRACE_ID"), eq(metadata_value, "{otel_trace_id}"))'
    for attempt in range(6):
        try:
            found = ls_request("POST", "/api/v1/runs/query",
                               {"session": [session_id()], "filter": flt, "is_root": True, "limit": 1,
                                "select": ["id", "trace_id"]})
            runs = found.get("runs", []) if isinstance(found, dict) else []
            if runs:
                return runs[0]
        except urllib.error.HTTPError as exc:
            log.warning("run lookup failed: %s", exc.code)
        time.sleep(2 * (attempt + 1))
    return None


def forward_rating(score: dict) -> None:
    otel_trace = (score.get("traceId") or "").replace("-", "").lower()
    metadata = score.get("metadata") or {}
    conversation = metadata.get("conversationId") or metadata.get("sessionId")
    feedback = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"librechat-score:{score.get('id')}")),
        "key": "user_thumbs",
        "score": score.get("value"),
        "comment": score.get("comment") or None,
        "feedback_source": {"type": "app", "metadata": {"source": "librechat", **{k: v for k, v in metadata.items() if k in ("messageId", "conversationId")}}},
    }
    run = root_run(otel_trace) if len(otel_trace) == 32 else None
    run_id = run["id"] if run else None
    if run:
        feedback.update(run_id=run["id"], trace_id=run.get("trace_id"), session_id=session_id())
    elif conversation:
        feedback.update(address=ADDRESS, feedback_thread_id=conversation)
    else:
        log.warning("rating %s has no trace or conversation to attach to", score.get("id"))
        return
    ls_request("POST", "/api/v1/feedback", feedback)
    log.info("rating %s -> %s %s", score.get("id"), "run" if run_id else "thread", run_id or conversation)


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, body: dict | None = None) -> None:
        data = json.dumps(body or {}).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        if "chunked" in (self.headers.get("transfer-encoding") or "").lower():  # OTLP exporters stream
            chunks = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    self.rfile.readline()  # trailing CRLF
                    return b"".join(chunks)
                chunks.append(self.rfile.read(size))
                self.rfile.readline()  # CRLF after each chunk
        return self.rfile.read(int(self.headers.get("content-length") or 0))

    def do_POST(self):  # noqa: N802
        if self.path.startswith("/api/public/otel/"):
            body = self._body()
            headers = {"content-type": self.headers.get("content-type", "application/x-protobuf")}
            if self.headers.get("content-encoding"):  # OTLP exporters often gzip
                headers["content-encoding"] = self.headers["content-encoding"]
            req = urllib.request.Request(f"{COLLECTOR}{self.path}", data=body, method="POST", headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return self._reply(resp.status)
            except urllib.error.HTTPError as exc:
                log.warning("trace forward failed: %s %s", exc.code, exc.read()[:200])
                return self._reply(exc.code)
            except OSError as exc:
                log.warning("trace forward failed: %s", exc)
                return self._reply(502)
        if self.path == "/api/public/scores":
            try:
                score = json.loads(self._body() or b"{}")
                self._reply(200, {"id": score.get("id")})
                forward_rating(score)  # after replying: LibreChat doesn't wait on LangSmith
            except Exception as exc:  # never break LibreChat's feedback button
                log.exception("rating failed: %s", exc)
            return
        self._reply(404)

    def do_GET(self):  # noqa: N802
        # LibreChat resolves its "Langfuse project" before it records where ratings go.
        if self.path.startswith("/api/public/projects"):
            return self._reply(200, {"data": [{"id": os.environ.get("LANGFUSE_PROJECT_ID", "langsmith"), "name": "LangSmith"}]})
        self._reply(404)

    def do_DELETE(self):  # noqa: N802  (rating removed in LibreChat; nothing to undo for now)
        self._reply(200)

    def log_message(self, fmt, *args):  # quiet default access log
        pass


if __name__ == "__main__":
    log.info("listening on :4318, traces -> %s, ratings -> LangSmith %s", COLLECTOR, ADDRESS)
    ThreadingHTTPServer(("0.0.0.0", 4318), Handler).serve_forever()
