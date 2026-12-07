import json
import os
from collections import defaultdict
from dotenv import load_dotenv

from src.agent import ServiceMateAgent
from src.db import init_db
from src.logger import TelemetryLogger
from src.tools import GroomingTools


def run_suite(
    label: str,
    cases: list,
    logger: TelemetryLogger,
    reset_each_case: bool = True,
    **agent_kwargs,
) -> dict:
    passed = 0
    total = len(cases)

    for tc in cases:
        if reset_each_case and not tc["category"].startswith("multi_session"):
            init_db(reset=True)

        tools = GroomingTools(simulate_db_error=tc.get("simulate_db_error", False))
        agent = ServiceMateAgent(logger=logger, tools=tools, **agent_kwargs)

        last_reply = ""
        for turn in tc["turns"]:
            if turn == "__SIMULATE_RESTART__":
                # Re-instantiate fresh agent & memory manager from SQLite disk state
                agent = ServiceMateAgent(logger=logger, tools=tools, **agent_kwargs)
                continue

            res = agent.handle_turn(
                session_id=f"{label}_{tc['session_id']}",
                account_id=tc["account_id"],
                member_id=tc["member_id"],
                session_date=tc["date"],
                user_message=turn,
                test_case_id=f"{label}:{tc['id']}",
            )
            last_reply = res["reply"]

        if tc["expected_keyword"].lower() in last_reply.lower():
            passed += 1

    return {"label": label, "passed": passed, "total": total, "accuracy_pct": round((passed / total) * 100, 1)}


def summarize_log(log_path: str) -> None:
    by_prefix = defaultdict(lambda: {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "latency_ms": 0.0})
    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec["event_type"] == "llm_call" and rec.get("test_case_id"):
                prefix = rec["test_case_id"].split(":")[0]
                p = rec["payload"]
                by_prefix[prefix]["calls"] += 1
                by_prefix[prefix]["prompt_tokens"] += p["prompt_tokens"]
                by_prefix[prefix]["completion_tokens"] += p["completion_tokens"]
                by_prefix[prefix]["latency_ms"] += p["latency_ms"]

    print("\n=== TELEMETRY SUMMARY FROM UNEDITED JSONL LOG ===")
    for prefix, m in by_prefix.items():
        avg_lat = round(m["latency_ms"] / max(1, m["calls"]), 1)
        print(
            f"{prefix:28s} | LLM Calls: {m['calls']:3d} | Prompt Tok: {m['prompt_tokens']:6d} | "
            f"Comp Tok: {m['completion_tokens']:5d} | Avg Latency: {avg_lat:6.1f} ms"
        )


def main() -> None:
    load_dotenv()
    log_path = os.path.join("logs", "servicemate_run.jsonl")
    if os.path.exists(log_path):
        os.remove(log_path)
    logger = TelemetryLogger(log_path=log_path)

    with open(os.path.join("data", "test_data.json"), "r", encoding="utf-8") as f:
        all_cases = json.load(f)

    init_db(reset=True)
    hard_subset = [c for c in all_cases if c["category"] in {"missing_details", "multi_intent", "business_rule_refusal"}]
    multistep_subset = [c for c in all_cases if c["category"].startswith("multi_step")]

    results = [
        run_suite("FINAL_V2_REACT", all_cases, logger, prompt_version="v2", prompting_mode="few_shot", mode="react"),
        run_suite("PROMPT_V1_HARD", hard_subset, logger, prompt_version="v1", prompting_mode="few_shot", mode="react"),
        run_suite("ZERO_SHOT_HARD", hard_subset, logger, prompt_version="v2", prompting_mode="zero_shot", mode="react"),
        run_suite("LINEAR_BASELINE", multistep_subset, logger, prompt_version="v2", prompting_mode="few_shot", mode="linear_baseline"),
        run_suite("SECONDARY_MODEL", hard_subset, logger, model_name=os.getenv("SECONDARY_MODEL", "gemini-3.5-flash-lite")),
    ]

    print("\n=== EXPERIMENT ACCURACY SUMMARY ===")
    for r in results:
        print(f"{r['label']:28s} | Passed: {r['passed']:2d}/{r['total']:2d} ({r['accuracy_pct']}%)")

    summarize_log(log_path)


if __name__ == "__main__":
    main()