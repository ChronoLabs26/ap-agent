import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def pytest_sessionstart(session):
    if not any((ROOT / "data" / "inbox").glob("*.pdf")):
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_data.py")], check=True)


@pytest.fixture
def session(tmp_path):
    from ap_agent.audit import AuditLog
    from ap_agent.pipeline import Session
    return Session(audit=AuditLog(path=tmp_path / "audit.jsonl"))
