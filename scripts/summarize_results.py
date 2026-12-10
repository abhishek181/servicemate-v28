"""Turn logs/servicemate_run.jsonl and results/experiments.json into the tables for the report (markdown).

  python3 scripts/summarize_results.py
  python3 scripts/summarize_results.py --prices config/prices.json --conversations-per-day 200 --messages-per-conversation 6 --out results/summary.md

Every number is computed from those two files. Prices are never guessed: without a price for a model the cost columns say so.
Output tokens include thinking tokens (the agent adds them to completion tokens), because they are billed as output.
"""
import argparse
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

DEFAULT_LOG = os.path.join("logs", "servicemate_run.jsonl")
DEFAULT_RESULTS = os.path.join("results", "experiments.json")


def load_log(path: str) -> List[Dict[str, Any]]:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def suite_of(test_case_id: Optional[str]) -> Optional[str]:
    if not test_case_id:
        return None
    return test_case_id.split("@")[0].split(":")[0]


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p / 100.0 * (len(ordered) - 1))))]


def load_prices(path: Optional[str]) -> Dict[str, Dict[str, Any]]:
    if not path or not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f).get("models", {})


def price_for(prices: Dict[str, Dict[str, Any]], model: str) -> Optional[Dict[str, float]]:
    p = prices.get(model)
    if p and p.get("input_per_1m") is not None and p.get("output_per_1m") is not None:
        return p
    return None


def pass_stats(results: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Per suite: pass rate over the repeats, and the pass rate of each category."""
    by_suite: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for run in results["runs"]:
        by_suite[run["label"]].append(run)
    out: Dict[str, Dict[str, Any]] = {}
    for suite, runs in by_suite.items():
        rates = [sum(c["passed"] for c in r["cases"]) / len(r["cases"]) for r in runs]
        keyword_rates = [sum(c["keyword_ok"] for c in r["cases"]) / len(r["cases"]) for r in runs]
        cats: Dict[str, List[float]] = defaultdict(list)
        for r in runs:
            per_cat: Dict[str, List[bool]] = defaultdict(list)
            for c in r["cases"]:
                per_cat[c["category"]].append(c["passed"])
            for cat, flags in per_cat.items():
                cats[cat].append(sum(flags) / len(flags))
        out[suite] = {
            "repeats": len(runs), "cases": len(runs[0]["cases"]), "mean": statistics.mean(rates), "min": min(rates), "max": max(rates),
            "keyword_mean": statistics.mean(keyword_rates), "categories": {k: statistics.mean(v) for k, v in cats.items()},
            "messages": sum(c["messages"] for r in runs for c in r["cases"]), "config": runs[0]["config"],
        }
    return out


def call_stats(log: List[Dict[str, Any]], suite_models: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, Any]]:
    by_suite: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in log:
        if rec["event_type"] == "llm_call" and suite_of(rec.get("test_case_id")):
            by_suite[suite_of(rec["test_case_id"])].append(rec["payload"])
    out: Dict[str, Dict[str, Any]] = {}
    for suite, calls in by_suite.items():
        wanted = (suite_models or {}).get(suite)
        skipped = sum(1 for c in calls if wanted and c["model"] != wanted)
        if wanted:
            calls = [c for c in calls if c["model"] == wanted]
        ok = [c for c in calls if c["status"] == "SUCCESS"]
        first_failed = [c for c in calls if c["status"] != "SUCCESS" and c.get("attempt", 0) == 0]
        recovered = [c for c in ok if c.get("attempt", 0) > 0]
        out[suite] = {
            "skipped_other_model": skipped, "calls": len(calls), "success": len(ok), "statuses": Counter(c["status"] for c in calls),
            "error_kinds": Counter(c.get("error_kind", "n/a") for c in calls if c["status"] == "PARSE_ERROR"),
            "first_attempt_failures": len(first_failed), "recovered": len(recovered),
            "prompt_tokens": sum(c["prompt_tokens"] for c in calls), "completion_tokens": sum(c["completion_tokens"] for c in calls),
            "thinking_tokens": sum(c.get("thinking_tokens", 0) for c in calls),
            "mean_prompt_per_call": statistics.mean(c["prompt_tokens"] for c in ok) if ok else 0.0,
            "mean_completion_per_call": statistics.mean(c["completion_tokens"] for c in ok) if ok else 0.0,
            "latency_p50": percentile([c["latency_ms"] for c in ok], 50), "latency_p95": percentile([c["latency_ms"] for c in ok], 95),
            "models": sorted({c["model"] for c in calls}),
            "by_model": {m: {"calls": sum(1 for c in calls if c["model"] == m),
                             "prompt_tokens": sum(c["prompt_tokens"] for c in calls if c["model"] == m),
                             "completion_tokens": sum(c["completion_tokens"] for c in calls if c["model"] == m)}
                         for m in {c["model"] for c in calls}},
        }
    return out


def budget_stats(log: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in log:
        if rec["event_type"] == "prompt_budget" and suite_of(rec.get("test_case_id")):
            grouped[suite_of(rec["test_case_id"])].append(rec["payload"])
    for suite, items in grouped.items():
        parts = ("system", "state", "long_term_memory", "short_term_memory", "user_message")
        out[suite] = {
            "turns": len(items), "mean_after": statistics.mean(i["tokens_after"] for i in items),
            "mean_parts": {p: statistics.mean(i["tokens_before"][p] for i in items) for p in parts},
            "turns_with_cuts": sum(1 for i in items if i["cut"]),
        }
    return out


def cost_per_message(messages: int, calls: Dict[str, Any], price: Dict[str, float]) -> float:
    """USD for one customer message: (prompt tokens x input price + completion tokens x output price) / 1M, per message."""
    if not messages:
        return 0.0
    return (calls["prompt_tokens"] * price["input_per_1m"] + calls["completion_tokens"] * price["output_per_1m"]) / 1e6 / messages


def pct(x: float) -> str:
    return "%.0f%%" % (100 * x)


def render(log: List[Dict[str, Any]], results: Dict[str, Any], prices: Dict[str, Dict[str, Any]],
           per_day: int, per_conv: int, days: int) -> str:
    passes = pass_stats(results)
    calls = call_stats(log, {k: v["config"]["model"] for k, v in passes.items()})
    budgets = budget_stats(log)
    lines: List[str] = ["# Experiment summary", ""]
    env = results["environments"][-1] if results.get("environments") else {}
    if env:
        lines += ["## Environment", "", "| Item | Value |", "|---|---|"]
        lines += ["| %s | %s |" % (k, v) for k, v in env.items()] + [""]

    lines += ["## 1. Pass rate by suite (case passes when keyword AND database checks hold)", "",
              "| Suite | Model | Prompt / mode / agent | Temp | Cases | Repeats | Pass rate mean (min to max) | Keyword only |", "|---|---|---|---|---|---|---|---|"]
    for suite, s in passes.items():
        c = s["config"]
        lines.append("| %s | %s | %s / %s / %s | %s | %d | %d | %s (%s to %s) | %s |" % (
            suite, c["model"], c["prompt_version"], c["prompting_mode"], c["mode"], c["temperature"], s["cases"], s["repeats"],
            pct(s["mean"]), pct(s["min"]), pct(s["max"]), pct(s["keyword_mean"])))
    lines += ["", "## 2. Pass rate by case category (mean over repeats)", ""]
    cats = sorted({cat for s in passes.values() for cat in s["categories"]})
    names = list(passes)
    lines += ["| Category | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for cat in cats:
        lines.append("| %s | %s |" % (cat, " | ".join(pct(passes[n]["categories"][cat]) if cat in passes[n]["categories"] else "-" for n in names)))

    lines += ["", "## 3. Model calls, failures and recovery", "",
              "| Suite | Calls | Success | Rule failed | Parse/API errors (kind) | Recovered after retry | Latency p50 / p95 (ms, successful calls) |", "|---|---|---|---|---|---|---|"]
    for suite, c in calls.items():
        kinds = ", ".join("%s %d" % kv for kv in sorted(c["error_kinds"].items())) or "none"
        rate = pct(c["recovered"] / c["first_attempt_failures"]) if c["first_attempt_failures"] else "n/a"
        lines.append("| %s | %d | %d | %d | %d (%s) | %d of %d first-attempt failures (%s) | %.0f / %.0f |" % (
            suite, c["calls"], c["success"], c["statuses"].get("RULE_FAILED", 0), c["statuses"].get("PARSE_ERROR", 0), kinds,
            c["recovered"], c["first_attempt_failures"], rate, c["latency_p50"], c["latency_p95"]))

    skipped = {k: v["skipped_other_model"] for k, v in calls.items() if v["skipped_other_model"]}
    if skipped:
        lines += ["", "Note: log calls made by a model other than the suite's configured model are left out of these tables: " +
                  ", ".join("%s %d" % kv for kv in skipped.items()) + " calls (the log itself is not changed)."]
    lines += ["", "## 4. Tokens (output tokens include thinking tokens)", "",
              "| Suite | Messages | Prompt tokens / call | Output tokens / call | Thinking tokens (total) | Calls / message | Prompt / message | Output / message |", "|---|---|---|---|---|---|---|---|"]
    for suite, c in calls.items():
        m = passes.get(suite, {}).get("messages", 0) or 1
        lines.append("| %s | %d | %.0f | %.0f | %d | %.2f | %.0f | %.0f |" % (
            suite, m, c["mean_prompt_per_call"], c["mean_completion_per_call"], c["thinking_tokens"], c["calls"] / m,
            c["prompt_tokens"] / m, c["completion_tokens"] / m))

    if budgets:
        lines += ["", "## 5. How the prompt is shared between its parts (estimated tokens per turn, before any cutting)", "",
                  "| Suite | Turns | System | State | Long-term memory | Short-term memory | User message | After budget | Turns with cuts |", "|---|---|---|---|---|---|---|---|---|"]
        for suite, b in budgets.items():
            p = b["mean_parts"]
            lines.append("| %s | %d | %.0f | %.0f | %.0f | %.0f | %.0f | %.0f | %d |" % (
                suite, b["turns"], p["system"], p["state"], p["long_term_memory"], p["short_term_memory"], p["user_message"], b["mean_after"], b["turns_with_cuts"]))

    lines += ["", "## 6. Cost (price file: config/prices.json)", ""]
    month = per_day * per_conv * days
    lines += ["Assumed workload: %d conversations a day x %d messages x %d days = %d messages a month." % (per_day, per_conv, days, month), "",
              "| Suite | Model | USD per 1,000 messages | USD per month |", "|---|---|---|---|"]
    for suite, c in calls.items():
        messages = passes.get(suite, {}).get("messages", 0)
        cfg_model = passes.get(suite, {}).get("config", {}).get("model")
        models = sorted(c["by_model"], key=lambda m: -c["by_model"][m]["calls"])
        missing = [m for m in models if price_for(prices, m) is None]
        label = " + ".join("%s (%d calls)" % (m, c["by_model"][m]["calls"]) for m in models) if len(models) > 1 else (models[0] if models else "?")
        if missing or not models:
            lines.append("| %s | %s | price not set | price not set |" % (suite, label))
            continue
        per_msg = sum(cost_per_message(messages, c["by_model"][m], price_for(prices, m)) for m in models)
        note = "" if len(models) == 1 else " (MIXED MODELS: log has calls from more than one model; configured model is %s)" % cfg_model
        lines.append("| %s | %s%s | %.4f | %.2f |" % (suite, label, note, per_msg * 1000, per_msg * month))
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Summarise experiment results for the report")
    parser.add_argument("--log", default=DEFAULT_LOG)
    parser.add_argument("--results", default=DEFAULT_RESULTS)
    parser.add_argument("--prices", default=os.path.join("config", "prices.json"))
    parser.add_argument("--conversations-per-day", type=int, default=200)
    parser.add_argument("--messages-per-conversation", type=int, default=6)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--out", help="also write the markdown to this file")
    args = parser.parse_args(argv)
    for path in (args.log, args.results):
        if not os.path.exists(path):
            print("Missing %s. Run python3 run_experiments.py first." % path, file=sys.stderr)
            return 2
    with open(args.results, "r", encoding="utf-8") as f:
        results = json.load(f)
    text = render(load_log(args.log), results, load_prices(args.prices), args.conversations_per_day, args.messages_per_conversation, args.days)
    print(text)
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
