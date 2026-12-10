"""Quick snapshot of which models answer right now with the agent's own settings (JSON schema included). Not committed."""
import logging
import os
import statistics
import sys
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types

from src.schemas import AgentTurnOutput

logging.getLogger("google_genai.types").setLevel(logging.ERROR)     # hide the SDK's thought_signature warnings
load_dotenv(".env")
N, PAUSE = int(sys.argv[1]), float(sys.argv[2])          # calls per model, seconds between calls
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
config = types.GenerateContentConfig(temperature=0.0, max_output_tokens=2048, response_mime_type="application/json",
                                     response_schema=AgentTurnOutput, http_options=types.HttpOptions(timeout=60000))
prompt = 'Customer says: "Check slots for Bruno on 2026-11-20". Fill the JSON.'


def kind_of(exc):
    s = str(exc)
    if type(exc).__name__ == "ValidationError":
        return "bad_json"
    for code in ("429", "503", "404", "400", "403"):
        if code in s:
            return code
    return "timeout" if "timed out" in s.lower() or "timeout" in s.lower() else "other"


rows = []
for model in sys.argv[3:]:
    counts, latencies = {}, []
    for _ in range(N):
        started = time.time()
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
            AgentTurnOutput.model_validate_json(response.text)
            kind = "ok"
            latencies.append(time.time() - started)
        except Exception as exc:
            kind = kind_of(exc)
        counts[kind] = counts.get(kind, 0) + 1
        time.sleep(PAUSE)
    median = statistics.median(latencies) if latencies else None
    rows.append((counts.get("ok", 0), -(median or 999), model, counts, median))
    print("%-26s %-34s median latency of ok calls: %s" % (model, counts, "%.1fs" % median if median else "-"), flush=True)

print("\nRanked (most successful calls first, then fastest):")
for ok, _, model, counts, median in sorted(rows, reverse=True):
    print("  %d/%d ok  %-26s %s" % (ok, N, model, "%.1fs" % median if median else "-"))
