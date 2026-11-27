"""Append-only audit trail (JSON Lines). Every tool call and decision is logged."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config


class AuditLog:
    def __init__(self, path: Path | None = None, run_id: str | None = None, actor: str = "rules"):
        self.path = path or config.OUTPUT_DIR / "audit_log.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.actor = actor

    def log(self, event: str, invoice: str | None = None, **payload) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "run_id": self.run_id,
            "actor": self.actor,
            "event": event,
            "invoice": invoice,
            **payload,
        }
        with self.path.open("a") as f:
            f.write(json.dumps(record, default=str) + "\n")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
