import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

LOG_DIR = "logs"
DEFAULT_LOG_FILE = os.path.join(LOG_DIR, "servicemate_run.jsonl")

PII_PATTERNS = [
    (re.compile(r"\b\d{10}\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (
        re.compile(
            r"\b\d{1,5}\s+[A-Za-z0-9\s.,-]+(?:Street|St|Road|Rd|Avenue|Ave|Nagar|Colony|Lane|Ln)\b",
            re.I,
        ),
        "[REDACTED_ADDRESS]",
    ),
]


def scrub_pii(value: Any) -> Any:
    if isinstance(value, str):
        cleaned = value
        for pattern, replacement in PII_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned
    if isinstance(value, dict):
        sensitive_keys = {"address", "phone", "email", "private_note", "member_name"}
        return {
            k: ("[REDACTED]" if k.lower() in sensitive_keys else scrub_pii(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [scrub_pii(item) for item in value]
    return value


class TelemetryLogger:
    def __init__(self, log_path: str = DEFAULT_LOG_FILE):
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        self.log_path = log_path

    def log_event(
        self,
        event_type: str,
        session_id: str,
        account_id: str,
        member_id: str,
        payload: Dict[str, Any],
        test_case_id: Optional[str] = None,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "test_case_id": test_case_id,
            "session_id": session_id,
            "account_id": account_id,
            "member_id": member_id,
            "payload": scrub_pii(payload),
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def log_llm_call(
        self,
        session_id: str,
        account_id: str,
        member_id: str,
        stage: str,
        model: str,
        temperature: float,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        status: str,
        extra: Optional[Dict[str, Any]] = None,
        test_case_id: Optional[str] = None,
    ) -> None:
        payload = {
            "stage": stage,
            "model": model,
            "temperature": temperature,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "latency_ms": round(latency_ms, 2),
            "status": status,
        }
        if extra:
            payload.update(extra)
        self.log_event("llm_call", session_id, account_id, member_id, payload, test_case_id)

    def log_tool_call(
        self,
        session_id: str,
        account_id: str,
        member_id: str,
        tool_name: str,
        args: Dict[str, Any],
        result: Dict[str, Any],
        latency_ms: float,
        test_case_id: Optional[str] = None,
    ) -> None:
        payload = {
            "tool_name": tool_name,
            "args": args,
            "result_status": result.get("status", "unknown"),
            "result_message": result.get("message", ""),
            "latency_ms": round(latency_ms, 2),
        }
        self.log_event("tool_call", session_id, account_id, member_id, payload, test_case_id)


# Send the SDK's thought_signature warnings to a file instead of the console.
def _route_sdk_warnings_to_file() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    handler = logging.FileHandler(os.path.join(LOG_DIR, "sdk_warnings.log"), encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    sdk_logger = logging.getLogger("google_genai.types")
    if not any(isinstance(h, logging.FileHandler) for h in sdk_logger.handlers):
        sdk_logger.addHandler(handler)
    sdk_logger.propagate = False


_route_sdk_warnings_to_file()
