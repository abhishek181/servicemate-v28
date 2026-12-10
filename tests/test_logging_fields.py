"""What the log records: retry attempts, error kinds, token parts, memory events, run configuration."""
import json
from types import SimpleNamespace

from conftest import decision
from src.agent import ServiceMateAgent
from src.logger import TelemetryLogger, environment_snapshot
from src.memory import MemoryManager
from src.schemas import AgentTurnOutput
from src.tools import GroomingTools


def events(path):
    return [json.loads(line) for line in open(path)]


def real_agent(db_path, tmp_path, **kw):
    return ServiceMateAgent(logger=TelemetryLogger(str(tmp_path / "log.jsonl")), memory=MemoryManager(db_path=db_path),
                            tools=GroomingTools(db_path=db_path), **kw)


def fake_response(text, prompt=50, cand=10, thoughts=5):
    return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(prompt_token_count=prompt, candidates_token_count=cand, thoughts_token_count=thoughts))


def state_for(agent):
    return agent.memory.load_or_create_session("S1", "FAM_101", "MEM_A", "2026-11-15")[0]


def test_retry_after_an_overloaded_service_is_logged_with_attempt_kind_and_recovery(db_path, tmp_path, monkeypatch):
    agent = real_agent(db_path, tmp_path, api_backoff_s=7.0)
    good = decision(customer_reply="ok").model_dump_json()
    calls = iter([RuntimeError("503 UNAVAILABLE. high demand"), fake_response(good)])
    def generate(**kwargs):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item
    monkeypatch.setattr(agent.client.models, "generate_content", generate)
    waits = []
    monkeypatch.setattr("src.agent.time.sleep", waits.append)
    result = agent._call_structured_llm("prompt", state_for(agent), "react_step_1", test_case_id="S:T1")
    assert isinstance(result, AgentTurnOutput) and waits == [7.0]
    first, second = [e["payload"] for e in events(agent.logger.log_path) if e["event_type"] == "llm_call"]
    assert (first["status"], first["attempt"], first["error_kind"]) == ("PARSE_ERROR", 0, "http_503")
    assert (second["status"], second["attempt"], second["recovered"]) == ("SUCCESS", 1, True)
    assert second["prompt_tokens"] == 50 and second["completion_tokens"] == 15 and second["thinking_tokens"] == 5
    assert second["prompt_version"] == "v2" and second["prompting_mode"] == "few_shot" and second["mode"] == "react"


def test_bad_json_is_a_schema_error_and_the_error_goes_back_into_the_prompt(db_path, tmp_path, monkeypatch):
    agent = real_agent(db_path, tmp_path)
    prompts = []
    answers = iter([fake_response("this is not json"), fake_response(decision(customer_reply="ok").model_dump_json())])
    def generate(**kwargs):
        prompts.append(kwargs["contents"])
        return next(answers)
    monkeypatch.setattr(agent.client.models, "generate_content", generate)
    monkeypatch.setattr("src.agent.time.sleep", lambda s: None)
    agent._call_structured_llm("prompt", state_for(agent), "react_step_1")
    first = [e["payload"] for e in events(agent.logger.log_path) if e["event_type"] == "llm_call"][0]
    assert first["error_kind"] == "schema" and "[SCHEMA_ERROR]" in prompts[1] and "[SCHEMA_ERROR]" not in prompts[0]


def test_temperature_setting_reaches_the_model_call(agent):
    seen = {}
    def fake(prompt_text, state, stage, temperature=0.0, test_case_id=None):
        seen["temperature"] = temperature
        return decision(customer_reply="ok")
    agent._call_structured_llm = fake
    agent.temperature = 0.3
    agent.handle_turn("S9", "FAM_101", "MEM_A", "2026-11-15", "Hello there")
    assert seen["temperature"] == 0.3
    assert agent.config_snapshot()["temperature"] == 0.3


def test_prompt_budget_event_gives_the_parts_and_only_counts_of_what_was_cut(agent, say):
    agent.total_budget = 1200                     # small enough to force cutting
    agent.script.add(decision(customer_reply="ok"))
    say("What time do you open on Saturday")
    budget = [e["payload"] for e in events(agent.logger.log_path) if e["event_type"] == "prompt_budget"][0]
    assert set(budget["tokens_before"]) == {"system", "state", "long_term_memory", "short_term_memory", "user_message"}
    assert budget["strategy"] == "priority_trim_stm" and budget["total_budget"] == 1200
    assert all(isinstance(n, int) for n in budget["cut"].values())
    text = open(agent.logger.log_path).read()
    assert "Lotus Enclave" not in text and "WhatsApp" not in text


def test_memory_events_record_scope_and_key_but_never_the_value(agent, say):
    agent.script.add(decision(intent="memory_update", memory_key="pickup_time", memory_value="morning-secret", customer_reply="x"))
    say("I prefer morning-secret pickup")
    say("Yes")
    ev = events(agent.logger.log_path)
    requested = [e["payload"] for e in ev if e["event_type"] == "memory_consent_requested"]
    resolved = [e["payload"] for e in ev if e["event_type"] == "memory_consent_resolved"]
    assert requested == [{"scope": "private", "key": "pickup_time"}]
    assert resolved == [{"accepted": True, "scope": "private", "key": "pickup_time"}]
    assert "morning-secret" not in open(agent.logger.log_path).read()


def test_declined_consent_is_logged(agent, say):
    agent.script.add(decision(intent="memory_update", memory_key="pickup_time", memory_value="morning", customer_reply="x"))
    say("I prefer morning pickup")
    say("No")
    resolved = [e["payload"] for e in events(agent.logger.log_path) if e["event_type"] == "memory_consent_resolved"]
    assert resolved[0]["accepted"] is False


def test_environment_snapshot_and_run_config_line(tmp_path):
    env = environment_snapshot()
    for key in ("utc_time", "python", "platform", "google_genai", "pydantic", "git_commit"):
        assert env[key]
    logger = TelemetryLogger(str(tmp_path / "log.jsonl"))
    logger.log_run_config("V2_FEW_HARD@r1", {"model": "m", "temperature": 0.0})
    line = events(logger.log_path)[0]
    assert line["event_type"] == "run_config" and line["payload"]["label"] == "V2_FEW_HARD@r1" and line["payload"]["model"] == "m"
