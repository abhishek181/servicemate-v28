"""Offline fixtures: temporary database and log, scripted model (no API key or network)."""
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("GEMINI_API_KEY", "test-key-not-used")   # placeholder; no request is sent

from src.agent import ServiceMateAgent          # noqa: E402
from src.db import init_db                       # noqa: E402
from src.logger import TelemetryLogger           # noqa: E402
from src.memory import MemoryManager             # noqa: E402
from src.schemas import AgentTurnOutput         # noqa: E402
from src.tools import GroomingTools             # noqa: E402


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch):
    monkeypatch.chdir(ROOT)        # prompts/ is read relative to the repo root


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    init_db(db_path=path, reset=True)
    return path


@pytest.fixture
def tools(db_path):
    return GroomingTools(db_path=db_path)


@pytest.fixture
def memory(db_path):
    return MemoryManager(db_path=db_path)


def decision(**kw):
    """Model output with plain-reply defaults."""
    base = dict(thought="t", route="react_agent", intent="clarify_missing", customer_reply="ok", is_final_response=True, tool_args={})
    base.update(kw)
    return AgentTurnOutput(**base)


class Script:
    """Model outputs returned in order; fails if the agent makes an unscripted call."""
    def __init__(self):
        self.queue, self.calls = [], 0

    def add(self, *outputs):
        self.queue.extend(outputs)

    def __call__(self, *args, **kwargs):
        self.calls += 1
        assert self.queue, "agent made an unscripted LLM call"
        return self.queue.pop(0)


@pytest.fixture
def agent(db_path, tmp_path, monkeypatch):
    a = ServiceMateAgent(logger=TelemetryLogger(str(tmp_path / "log.jsonl")), memory=MemoryManager(db_path=db_path), tools=GroomingTools(db_path=db_path))
    a.script = Script()
    monkeypatch.setattr(a, "_call_structured_llm", a.script)
    return a


@pytest.fixture
def say(agent):
    def _say(msg, member="MEM_A", account="FAM_101", date="2026-11-15", session="S1"):
        return agent.handle_turn(session, account, member, date, msg)
    return _say


@pytest.fixture
def sql(db_path):
    def _q(query, *args):
        c = sqlite3.connect(db_path)
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute(query, args).fetchall()]
        c.close()
        return rows
    return _q


def book_decision(pet="Bruno", slot="SLOT_01", service="Full Groom", **kw):
    """Model output requesting a booking, without confirming anything itself."""
    return decision(intent="book_grooming", pet_name=pet, service_type=service, slot_id=slot, tool_to_call="book_grooming",
                    tool_args=dict(pet_name=pet, service_type=service, slot_id=slot), customer_reply="Booked!", **kw)
