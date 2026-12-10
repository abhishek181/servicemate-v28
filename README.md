# ServiceMate — PawCare Pet Grooming Appointment & Memory Assistant (Group 135, Variant V28)

## Project Overview
ServiceMate is a domain-grounded, memory-aware conversational agent built for **PawCare Grooming Centre** to automate appointment scheduling, rescheduling, cancellations, and customer preference management. Rather than relying solely on unconstrained language generation, ServiceMate combines deterministic routing with a bounded **ReAct (Reason + Act)** reasoning loop, structured schema validation, and persistent relational storage to deliver accurate, policy-compliant customer assistance.

## System Architecture
ServiceMate follows a hybrid workflow design that balances low latency for routine inquiries with multi-step reasoning for transactional requests:
* **Hybrid Workflow Routing:** Frequently asked questions (such as store operating hours, service pricing, and PawPlus membership benefits) are served through a deterministic fast path without invoking an LLM, reducing token consumption and response latency.
* **Bounded ReAct Reasoning Loop:** Complex requests—such as checking slot eligibility, validating pet vaccination status, or modifying existing appointments—execute within a multi-step ReAct cycle (*Thought → Tool Call → Observation → Response*) capped at four iterations to prevent infinite loops.
* **Two-Stage Guardrails:** Every model turn is constrained by a typed Pydantic output schema (**Stage 1**) and verified against deterministic domain rules (**Stage 2**) that block past-date bookings, prevent out-of-scope medical advice from triggering tools, and enforce explicit user confirmation before any state-mutating action.

## Memory & Family Isolation Design (Variant V28)
To support multi-turn interactions and shared household accounts without compromising individual privacy, ServiceMate implements a four-part memory architecture:
* **External Conversation State:** Active intent, extracted booking slots, and pending confirmation flags are persisted externally in SQLite, enabling seamless session recovery across process restarts.
* **Short-Term Memory (STM):** Recent dialogue turns are managed through configurable sliding-window and rolling-summary strategies to preserve immediate conversational context.
* **Long-Term Memory (LTM) with Variant V28 Isolation:** Household records are partitioned into **shared** facts (registered pets, home address, membership perks) accessible across the family account and **private** facts scoped strictly to an individual member ID. Memory updates require explicit user consent, and users can inspect or permanently erase their stored data at any time.
* **Token Budget Management:** A priority-based context assembler allocates prompt space across system instructions, external state, LTM, and STM so critical business rules and current user intent are never truncated.

## Setup and run

**macOS / Linux**
```bash
python3 -m venv venv && source venv/bin/activate
python3 -m pip install -r requirements.txt
cp .env.example .env          # then put your real key in GEMINI_API_KEY (never commit .env)
python3 main.py --session S1 --account FAM_101 --member MEM_A --date 2026-11-15
```

**Windows (PowerShell)**
```powershell
py -3 -m venv venv; .\venv\Scripts\Activate.ps1
py -3 -m pip install -r requirements.txt
copy .env.example .env        # then put your real key in GEMINI_API_KEY
py -3 main.py --session S1 --account FAM_101 --member MEM_A --date 2026-11-15
```
Run everything from the repository root (paths such as `data/servicemate.db` and `prompts/` are relative).
Reuse the same `--session` to resume after a restart. `--reset-db` recreates the synthetic database. The database is created on first run and is not committed.

Seed data: accounts `FAM_101` (members `MEM_A` Riya, `MEM_B` Aarav; pets Bruno, Milo) and `FAM_202` (`MEM_C` Kabir; pet Coco). Slots exist for 15 Nov to 31 Dec 2026 except Mondays (the centre is closed);
`SLOT_01` to `SLOT_06` on 20-22 Nov are the fixed slots the test cases refer to.

## Tests
```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest -q          # offline: temporary database, scripted model, no API key or network
python3 run_experiments.py    # live experiment suite against the configured Gemini models (needs the key)
```

## How changes to data are made safe
* A booking, reschedule or cancellation is never run straight from the model's output. The agent asks the tool for a **dry run** (`GroomingTools.preview`), which checks pet ownership,
  vaccination, slot availability and duration, past and closed (Monday) dates, and booking status. If a rule fails the customer is told at once; otherwise the exact details are shown and
  the customer must reply Yes. Only then does the tool run, with a per-request id so a repeated Yes cannot book twice. The confirmation text and the result text come from the tool, not the model.
* A pending confirmation lives for one turn: any other message drops it.
* "Forget" needs forget wording, matches the exact saved key, removes own private facts at once and shared household facts only after an explicit Yes, and scrubs saved chats (stored and live).

## Logs
`logs/servicemate_run.jsonl` holds every LLM call (tokens including thinking tokens, latency, status) and tool call; PII is scrubbed. `logs/sdk_warnings.log` holds the Gemini SDK's own warnings
(`thought_signature` notices) so they do not clutter the console; it is not part of the run telemetry.

## Running the experiments (for the report)
```bash
python3 run_experiments.py --list                                   # the suites and their settings
python3 run_experiments.py --suites FINAL_V2_REACT --repeat 2 --pause 3                      # first command: no --append, it starts a new log
python3 run_experiments.py --suites V1_FEW_HARD,V1_ZERO_HARD,V2_FEW_HARD,V2_ZERO_HARD --repeat 2 --pause 3 --append
python3 run_experiments.py --suites REACT_MULTISTEP,LINEAR_MULTISTEP --repeat 3 --pause 3 --append
python3 run_experiments.py --suites TEMP_0_3_HARD,TEMP_0_7_HARD --repeat 1 --pause 3 --append
python3 run_experiments.py --suites SECONDARY_MODEL_HARD --repeat 1 --pause 5 --append
python3 scripts/summarize_results.py --out results/summary.md       # the tables used in the report
python3 scripts/stm_compare.py                                      # Task 4(b): short-term memory strategies (offline, no model calls)
python3 scripts/budget_compare.py                                   # Task 4(e): token-budget overflow strategies (offline, no model calls)
```
* `config/prices.json` holds the Google list prices used for the cost tables (source page and date are inside the file). Update it if you use other models.
* On `429` or `503` errors raise `--pause` and rerun that suite later with `--append`. A call that gives up counts as a failed case.
* `scripts/stm_compare.py` and `scripts/budget_compare.py` make no model calls, so they write nothing to the log. Run them from the repository root.
* Compared suites use the same cases: the four prompt suites (v1/v2 x few-shot/zero-shot) and `V2_FEW_HARD` / `SECONDARY_MODEL_HARD` / `TEMP_*` run the 13 hard cases; the two multi-step suites run the same 5 cases.
  `SECONDARY_MODEL_HARD` needs `SECONDARY_MODEL` in `.env` to be a different model from `PRIMARY_MODEL` (otherwise it is skipped).
* A case passes when the expected keyword is in the reply and every `expected_db` check holds (`keyword_scope: "any"` accepts the keyword in any reply).
* `--append` keeps the log and results file, so a long session can be split over several runs (rate limits). Without it both files are replaced.
* The log (`logs/servicemate_run.jsonl`) has one line per model call (model, temperature, prompt version and mode, attempt, tokens including thinking tokens, latency, status and error kind),
  tool call, prompt budget (token share of each prompt part and what was cut), memory event (scope and key, never the value), and one `run_config` line per run.
  `results/experiments.json` has the per-case outcome and the environment (library versions, git commit, time).
* The committed log and results file are not edited. They cover several sessions (the suites above were run in separate sessions with `--append`); the commit used is in the environment block of `results/summary.md`.
