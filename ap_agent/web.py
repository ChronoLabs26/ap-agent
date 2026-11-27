"""Local web dashboard for the AP agent (standard library only).

    python -m ap_agent.cli ui          # opens http://127.0.0.1:8770

Runs the same Session as the CLI: rules-only or the Claude agent. Read-only
over the inbox and master data; like everything else here, it cannot post or pay.
"""
from __future__ import annotations

import json
import os
import threading
import traceback
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import config, data
from .audit import AuditLog
from .models import Decision
from .pipeline import Session
from .report import write_reports

STATIC = Path(__file__).parent / "static"


class RunState:
    """The current (or last) run. One run at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session: Session | None = None
        self.mode = ""
        self.status = "idle"  # idle | running | done | error
        self.error = ""
        self.started = ""
        self.finished = ""
        self.claude_extract = False
        self.actions: dict[str, dict] = {}  # human decisions on this run, keyed by file

    def start(self, mode: str, claude_extract: bool) -> None:
        with self.lock:
            if self.status == "running":
                raise RuntimeError("A run is already in progress")
            actor = "rules" if mode == "offline" else f"agent:{config.MODEL}"
            data.clear_caches()
            self.session = Session(use_claude_extraction=claude_extract, audit=AuditLog(actor=actor))
            self.mode, self.claude_extract = mode, claude_extract
            self.actions = {}
            self.status, self.error, self.finished = "running", "", ""
            self.started = _now()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        s = self.session
        try:
            if self.mode == "offline":
                outcomes = s.run_all_offline()
            else:
                from .agent import run_agent
                outcomes = run_agent(s)
            write_reports(outcomes)
            self.status = "done"
        except Exception as e:  # surfaced in the UI
            traceback.print_exc()
            self.status, self.error = "error", f"{type(e).__name__}: {e}"
        self.finished = _now()


    def act(self, file: str, action: str, comment: str) -> dict:
        """Record a human decision. Approve only works on READY_FOR_APPROVAL: a person can
        no more clear a failed check from the dashboard than the agent can."""
        s = self.session
        if not s or file not in s.outcomes:
            raise ValueError("Invoice not decided in this run")
        if action not in ("approve", "reject", "request_info"):
            raise ValueError("Unknown action")
        o = s.outcomes[file]
        if file in self.actions and self.actions[file]["action"] in ("approve", "reject"):
            raise ValueError(f"Already {self.actions[file]['action']}d")
        if action == "approve" and o.decision != Decision.READY_FOR_APPROVAL:
            raise ValueError(f"Cannot approve: invoice is {o.decision.value}. Resolve the flagged checks first.")
        if action in ("reject", "request_info") and not comment.strip():
            raise ValueError("A comment is required")
        by = o.approver or "AP team"
        rec = {"action": action, "comment": comment.strip(), "by": by, "ts": _now()}
        self.actions[file] = rec
        AuditLog(run_id=s.audit.run_id, actor=f"human:{by}").log(
            "human_action", file, action=action, comment=rec["comment"], decision=o.decision.value)
        write_reports(list(s.outcomes.values()), actions=self.actions)
        return rec

    def run_results(self) -> list[dict]:
        s = self.session
        if not s:
            return []
        return [{"file": o.source_file, "decision": o.decision.value, "approver": o.approver,
                 "gross": o.gross_total, "currency": o.currency, "vendor_id": o.vendor_id,
                 "flags": [f"{c.status.value} {c.check}: {c.message}" for c in o.checks if c.status.value != "PASS"],
                 "agent_note": o.agent_summary, "human_action": self.actions.get(o.source_file)}
                for o in s.outcomes.values()]


STATE = RunState()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _scenarios() -> dict[str, str]:
    p = config.DATA_DIR / "scenarios.json"
    if not p.exists():
        return {}
    return {r["file"]: r["scenario"] for r in json.loads(p.read_text())}


def _audit_events(run_id: str) -> list[dict]:
    path = config.OUTPUT_DIR / "audit_log.jsonl"
    if not path.exists():
        return []
    out = []
    with path.open() as f:
        for line in f:
            if f'"{run_id}"' in line:
                rec = json.loads(line)
                if rec.get("run_id") == run_id:
                    rec.pop("data", None)  # extraction payload is shown elsewhere
                    rec.pop("checks", None)
                    out.append(rec)
    return out


def state_payload() -> dict:
    s = STATE.session
    scen = _scenarios()
    inbox = sorted(p.name for p in config.INBOX_DIR.glob("*.pdf"))
    outcomes = []
    if s:
        for o in list(s.outcomes.values()):
            d = o.model_dump(mode="json")
            d["scenario"] = scen.get(o.source_file, "")
            inv = s.invoices.get(o.source_file)
            d["invoice"] = inv.model_dump() if inv else None
            d["action"] = STATE.actions.get(o.source_file)
            outcomes.append(d)
    events = _audit_events(s.audit.run_id) if s else []
    last = next((e for e in reversed(events) if e["event"] in ("tool_call", "decision", "extracted")), None)
    return {
        "status": STATE.status, "mode": STATE.mode, "claude_extract": STATE.claude_extract,
        "error": STATE.error, "started": STATE.started, "finished": STATE.finished,
        "run_id": s.audit.run_id if s else None, "actor": s.audit.actor if s else None,
        "model": config.MODEL, "has_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "inbox": inbox, "scenarios": scen, "outcomes": outcomes,
        "last_event": last, "event_count": len(events),
        "ready_total": round(sum(o["gross_total"] for o in outcomes
                                 if o["decision"] == Decision.READY_FOR_APPROVAL.value), 2),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, default=str).encode(), "application/json")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/api/state":
            return self._json(state_payload())
        if url.path == "/api/audit":
            run_id = parse_qs(url.query).get("run_id", [""])[0]
            return self._json(_audit_events(run_id) if run_id else [])
        if url.path.startswith("/pdf/"):
            name = unquote(url.path[5:])
            path = (config.INBOX_DIR / name).resolve()
            if path.parent != config.INBOX_DIR.resolve() or path.suffix != ".pdf" or not path.exists():
                return self._json({"error": "not found"}, 404)
            return self._send(200, path.read_bytes(), "application/pdf")
        return self._json({"error": "not found"}, 404)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_POST(self):
        url = urlparse(self.path)
        if url.path == "/api/run":
            return self._run()
        if url.path == "/api/action":
            b = self._body()
            try:
                return self._json(STATE.act(b.get("file", ""), b.get("action", ""), b.get("comment", "")))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if url.path == "/api/chat":
            return self._chat()
        return self._json({"error": "not found"}, 404)

    def _run(self):
        body = self._body()
        mode = body.get("mode", "offline")
        if mode not in ("offline", "agent"):
            return self._json({"error": "mode must be offline or agent"}, 400)
        claude_extract = bool(body.get("claude_extract"))
        if (mode == "agent" or claude_extract) and not os.environ.get("ANTHROPIC_API_KEY"):
            return self._json({"error": "ANTHROPIC_API_KEY is not set"}, 400)
        try:
            STATE.start(mode, claude_extract)
        except RuntimeError as e:
            return self._json({"error": str(e)}, 409)
        return self._json({"ok": True})

    def _chat(self):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return self._json({"error": "ANTHROPIC_API_KEY is not set"}, 400)
        b = self._body()
        history = [m for m in b.get("messages", []) if m.get("role") in ("user", "assistant")][-20:]
        if not history or history[-1]["role"] != "user":
            return self._json({"error": "no question"}, 400)
        from .chat import answer
        session = STATE.session or Session(audit=AuditLog(actor="chat"))
        audit = AuditLog(run_id=session.audit.run_id, actor=f"chat:{config.MODEL}")
        try:
            return self._json(answer(session, history, b.get("focus_file"), STATE.run_results, audit=audit))
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)


def _load_windows_user_key() -> None:
    """A key saved with setx is invisible to processes started before it was set.
    Read it from the user's registry environment so the dashboard still finds it."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.name != "nt":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            os.environ["ANTHROPIC_API_KEY"] = winreg.QueryValueEx(k, "ANTHROPIC_API_KEY")[0]
    except OSError:
        pass


def serve(port: int = 8770, open_browser: bool = True) -> None:
    _load_windows_user_key()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"AP Agent dashboard on {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
