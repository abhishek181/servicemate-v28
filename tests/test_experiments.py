"""The experiment runner: scoring, saved results, per-case usage, append mode. A scripted model stands in for Gemini."""
import json
import os
import sys

import pytest

import run_experiments as rx
from conftest import decision
from src.agent import ServiceMateAgent
from src.db import init_db
from src.logger import TelemetryLogger


@pytest.fixture
def fake_model(monkeypatch):
    """Every model call logs one successful call (100 prompt, 20 output, 3 thinking tokens) and answers 'hello keyword'."""
    def fake(self, prompt_text, state, stage, temperature=0.0, test_case_id=None):
        self.logger.log_llm_call(state.session_id, state.account_id, state.member_id, stage=stage, model=self.model_name,
                                 temperature=temperature, prompt_tokens=100, completion_tokens=20, latency_ms=5.0, status="SUCCESS",
                                 extra={"intent": "clarify_missing", "tool": None, "thinking_tokens": 3, "recovered": False, **self._common_fields(0)},
                                 test_case_id=test_case_id)
        return decision(customer_reply="hello keyword")
    monkeypatch.setattr(ServiceMateAgent, "_call_structured_llm", fake)


def case(case_id="X1", **kw):
    base = {"id": case_id, "category": "missing_details", "session_id": "S_" + case_id, "account_id": "FAM_101", "member_id": "MEM_A",
            "date": "2026-11-15", "turns": ["Hi there"], "expected_keyword": "keyword"}
    base.update(kw)
    return base


def test_check_expected_db_reports_wrong_values_and_sql_errors(db_path):
    ok = {"sql": "SELECT COUNT(*) FROM bookings", "equals": 2}
    bad = {"sql": "SELECT COUNT(*) FROM bookings", "equals": 5}
    broken = {"sql": "SELECT nothing FROM nowhere", "equals": 1}
    assert rx.check_expected_db(db_path, [ok]) == []
    assert len(rx.check_expected_db(db_path, [bad])) == 1 and "expected 5" in rx.check_expected_db(db_path, [bad])[0]
    assert "SQL error" in rx.check_expected_db(db_path, [broken])[0]
    assert rx.check_expected_db(db_path, None) == []


def test_case_passes_only_when_keyword_and_database_checks_hold(fake_model, db_path, tmp_path):
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    kwargs = {"prompt_version": "v2"}
    good = rx.run_case(case(expected_db=[{"sql": "SELECT COUNT(*) FROM bookings", "equals": 2}]), "S", 1, kwargs, db_path, logger)
    wrong_db = rx.run_case(case(expected_db=[{"sql": "SELECT COUNT(*) FROM bookings", "equals": 3}]), "S", 1, kwargs, db_path, logger)
    wrong_word = rx.run_case(case(expected_keyword="missing word"), "S", 1, kwargs, db_path, logger)
    assert good["passed"] and good["keyword_ok"] and good["db_ok"]
    assert not wrong_db["passed"] and wrong_db["keyword_ok"] and not wrong_db["db_ok"] and wrong_db["db_failures"]
    assert not wrong_word["passed"] and not wrong_word["keyword_ok"] and wrong_word["db_ok"]


def test_keyword_scope_any_looks_at_every_reply(fake_model, db_path, tmp_path, monkeypatch):
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    replies = iter(["first has the word keyword", "second does not"])
    def fake(self, prompt_text, state, stage, temperature=0.0, test_case_id=None):
        return decision(customer_reply=next(replies))
    monkeypatch.setattr(ServiceMateAgent, "_call_structured_llm", fake)
    last_only = rx.run_case(case(turns=["Hello", "Anything else"]), "S", 1, {}, db_path, logger)
    replies = iter(["first has the word keyword", "second does not"])
    any_reply = rx.run_case(case(turns=["Hello", "Anything else"], keyword_scope="any"), "S", 1, {}, db_path, logger)
    assert not last_only["keyword_ok"] and any_reply["keyword_ok"]


def test_case_record_counts_calls_tokens_and_messages_from_the_log(fake_model, db_path, tmp_path):
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    rec = rx.run_case(case(turns=["Hi there", "__SIMULATE_RESTART__", "Hello again"]), "S", 2, {}, db_path, logger)
    assert rec["messages"] == 2 and rec["llm_calls"] == 2 and rec["llm_failed_calls"] == 0
    assert (rec["prompt_tokens"], rec["completion_tokens"], rec["thinking_tokens"]) == (200, 40, 6)
    other = rx.run_case(case("X2"), "S", 2, {}, db_path, logger)           # a second case must not inherit the first one's usage
    assert other["llm_calls"] == 1 and other["prompt_tokens"] == 100


def test_run_suite_logs_the_full_configuration_and_resets_between_cases(fake_model, db_path, tmp_path):
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    run = rx.run_suite("V2_ZERO_HARD", "hard", [case("A"), case("B")], {"prompting_mode": "zero_shot", "temperature": 0.3}, 2, logger, db_path)
    assert run["label"] == "V2_ZERO_HARD" and run["repeat"] == 2 and len(run["cases"]) == 2
    assert run["config"]["prompting_mode"] == "zero_shot" and run["config"]["temperature"] == 0.3
    events = [json.loads(l) for l in open(logger.log_path)]
    cfg = [e for e in events if e["event_type"] == "run_config"]
    assert len(cfg) == 1 and cfg[0]["payload"]["suite"] == "V2_ZERO_HARD" and cfg[0]["payload"]["prompting_mode"] == "zero_shot"
    assert all(e["test_case_id"].startswith("V2_ZERO_HARD@r2:") for e in events if e["event_type"] == "llm_call")


def test_multi_session_cases_keep_the_database_of_the_previous_case(fake_model, db_path, tmp_path, monkeypatch):
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    resets = []
    real = rx.init_db
    monkeypatch.setattr(rx, "init_db", lambda **kw: (resets.append(1), real(**kw))[1])
    rx.run_suite("S", "all", [case("A", category="multi_session_day1"), case("B", category="multi_session_day2"), case("C")], {}, 1, logger, db_path)
    assert len(resets) == 2        # once at the start of the suite and once before the normal case C


def run_main(args, tmp_path):
    return rx.main(["--db", str(tmp_path / "t.db"), "--log", str(tmp_path / "run.jsonl"), "--results", str(tmp_path / "res.json")] + args)


def test_list_names_every_suite(capsys, tmp_path):
    assert rx.main(["--list"]) == 0
    out = capsys.readouterr().out
    for name in ("FINAL_V2_REACT", "V1_FEW_HARD", "V1_ZERO_HARD", "V2_FEW_HARD", "V2_ZERO_HARD", "REACT_MULTISTEP", "LINEAR_MULTISTEP",
                 "SECONDARY_MODEL_HARD", "TEMP_0_3_HARD", "TEMP_0_7_HARD"):
        assert name in out


def test_main_rejects_an_unknown_suite(tmp_path, capsys):
    assert run_main(["--suites", "NOPE"], tmp_path) == 2


def test_main_saves_results_then_append_adds_and_a_fresh_run_replaces(fake_model, tmp_path, monkeypatch):
    monkeypatch.setenv("PRIMARY_MODEL", "model-a")
    assert run_main(["--suites", "REACT_MULTISTEP", "--repeat", "2"], tmp_path) == 0
    data = json.load(open(tmp_path / "res.json"))
    assert [r["repeat"] for r in data["runs"]] == [1, 2] and len(data["runs"][0]["cases"]) == 5
    assert data["environments"][0]["primary_model"] == "model-a" and "python" in data["environments"][0]
    assert run_main(["--suites", "LINEAR_MULTISTEP", "--append"], tmp_path) == 0
    data = json.load(open(tmp_path / "res.json"))
    assert [r["label"] for r in data["runs"]] == ["REACT_MULTISTEP", "REACT_MULTISTEP", "LINEAR_MULTISTEP"] and len(data["environments"]) == 2
    log = [json.loads(l) for l in open(tmp_path / "run.jsonl")]
    assert sum(1 for e in log if e["event_type"] == "run_start") == 2
    assert run_main(["--suites", "LINEAR_MULTISTEP"], tmp_path) == 0           # no --append: replaced
    assert [r["label"] for r in json.load(open(tmp_path / "res.json"))["runs"]] == ["LINEAR_MULTISTEP"]


def test_second_model_suite_is_skipped_when_it_is_the_same_model(fake_model, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PRIMARY_MODEL", "same-model")
    monkeypatch.setenv("SECONDARY_MODEL", "same-model")
    assert run_main(["--suites", "SECONDARY_MODEL_HARD"], tmp_path) == 0
    assert "skipping SECONDARY_MODEL_HARD" in capsys.readouterr().out
    assert json.load(open(tmp_path / "res.json"))["runs"] == []
    monkeypatch.setenv("SECONDARY_MODEL", "other-model")
    assert run_main(["--suites", "SECONDARY_MODEL_HARD"], tmp_path) == 0
    run = json.load(open(tmp_path / "res.json"))["runs"][0]
    assert run["config"]["model"] == "other-model" and len(run["cases"]) == 13
