"""scripts/summarize_results.py: numbers in the tables come only from the log and the results file."""
import json
import sys

import pytest

sys.path.insert(0, "scripts")
import summarize_results as sr  # noqa: E402


def call(status, attempt=0, prompt=1000, completion=200, thinking=0, latency=100.0, kind=None, tcid="S1@r1:TC01", model="model-a"):
    payload = {"status": status, "attempt": attempt, "prompt_tokens": prompt, "completion_tokens": completion, "thinking_tokens": thinking,
               "latency_ms": latency, "model": model}
    if kind:
        payload["error_kind"] = kind
    return {"event_type": "llm_call", "test_case_id": tcid, "payload": payload}


def case(cid, category, passed, keyword_ok=True, messages=1):
    return {"case_id": cid, "category": category, "passed": passed, "keyword_ok": keyword_ok, "db_ok": passed or not keyword_ok, "messages": messages}


CONFIG = {"model": "model-a", "prompt_version": "v2", "prompting_mode": "few_shot", "mode": "react", "temperature": 0.0}
RESULTS = {"environments": [{"python": "3.9", "git_commit": "abc"}], "runs": [
    {"label": "S1", "repeat": 1, "subset": "hard", "config": CONFIG, "cases": [case("TC01", "missing_details", True), case("TC02", "multi_intent", False)]},
    {"label": "S1", "repeat": 2, "subset": "hard", "config": CONFIG, "cases": [case("TC01", "missing_details", True), case("TC02", "multi_intent", True)]},
]}
LOG = [call("SUCCESS"), call("PARSE_ERROR", prompt=0, completion=0, kind="http_503", latency=50.0), call("SUCCESS", attempt=1, latency=300.0),
       call("SUCCESS", tcid="S1@r2:TC01"), {"event_type": "tool_call", "test_case_id": "S1@r1:TC01", "payload": {}}]


def test_pass_rates_overall_and_by_category():
    s = sr.pass_stats(RESULTS)["S1"]
    assert s["repeats"] == 2 and s["cases"] == 2 and s["messages"] == 4
    assert (s["mean"], s["min"], s["max"]) == (0.75, 0.5, 1.0)
    assert s["categories"] == {"missing_details": 1.0, "multi_intent": 0.5}


def test_call_stats_count_failures_recovery_and_latency():
    c = sr.call_stats(LOG)["S1"]
    assert c["calls"] == 4 and c["success"] == 3 and c["statuses"]["PARSE_ERROR"] == 1 and c["error_kinds"]["http_503"] == 1
    assert (c["first_attempt_failures"], c["recovered"]) == (1, 1)
    assert c["mean_prompt_per_call"] == 1000 and c["latency_p50"] == 100.0 and c["models"] == ["model-a"]


def test_cost_uses_measured_tokens_and_the_given_prices():
    calls = sr.call_stats(LOG)["S1"]
    price = {"input_per_1m": 1.0, "output_per_1m": 2.0}
    per_message = sr.cost_per_message(4, calls, price)           # 3000 prompt and 600 output tokens over 4 messages
    assert per_message == pytest.approx((3000 * 1.0 + 600 * 2.0) / 1e6 / 4)
    assert sr.cost_per_message(0, calls, price) == 0.0


def test_missing_price_is_reported_not_guessed(tmp_path):
    text = sr.render(LOG, RESULTS, {}, 200, 6, 30)
    assert "price not set" in text
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"models": {"model-a": {"input_per_1m": None, "output_per_1m": 2.0}}}))
    assert sr.price_for(sr.load_prices(str(prices)), "model-a") is None
    assert "price not set" in sr.render(LOG, RESULTS, sr.load_prices(str(prices)), 200, 6, 30)


def test_report_text_contains_the_tables_and_a_monthly_cost_when_priced():
    prices = {"model-a": {"input_per_1m": 1.0, "output_per_1m": 2.0}}
    text = sr.render(LOG, RESULTS, prices, 200, 6, 30)
    assert "## 1. Pass rate by suite" in text and "75% (50% to 100%)" in text
    assert "1 of 1 first-attempt failures (100%)" in text and "http_503 1" in text
    assert "200 conversations a day x 6 messages x 30 days = 36000 messages" in text
    per_message = (3000 * 1.0 + 600 * 2.0) / 1e6 / 4
    assert "%.2f" % (per_message * 36000) in text


def test_prompt_budget_events_become_a_parts_table():
    log = LOG + [{"event_type": "prompt_budget", "test_case_id": "S1@r1:TC01", "payload": {
        "tokens_before": {"system": 1200, "state": 50, "long_term_memory": 700, "short_term_memory": 200, "user_message": 10},
        "tokens_after": 1900, "cut": {"ltm_fact": 2}}}]
    text = sr.render(log, RESULTS, {}, 200, 6, 30)
    assert "How the prompt is shared" in text and "| S1 | 1 | 1200 | 50 | 700 | 200 | 10 | 1900 | 1 |" in text


def test_main_needs_the_log_and_results_files(tmp_path, capsys):
    assert sr.main(["--log", str(tmp_path / "none.jsonl"), "--results", str(tmp_path / "none.json")]) == 2
    log, res, out = tmp_path / "l.jsonl", tmp_path / "r.json", tmp_path / "summary.md"
    log.write_text("\n".join(json.dumps(x) for x in LOG))
    res.write_text(json.dumps(RESULTS))
    assert sr.main(["--log", str(log), "--results", str(res), "--prices", str(tmp_path / "none.json"), "--out", str(out)]) == 0
    assert "Experiment summary" in out.read_text()
