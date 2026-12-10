# Experiment summary

## Environment

| Item | Value |
|---|---|
| utc_time | 2026-12-10T18:44:27+00:00 |
| python | 3.9.6 |
| platform | macOS-26.7.3-arm64-arm-64bit |
| google_genai | 1.47.0 |
| pydantic | 2.13.5 |
| python_dotenv | 1.2.1 |
| git_commit | 10c351e6d41f3db69bf06eae84d5b727666fc720 |
| git_uncommitted_changes | True |
| primary_model | gemini-3.5-flash-lite |
| secondary_model | gemini-3.6-flash |

## 1. Pass rate by suite (case passes when keyword AND database checks hold)

| Suite | Model | Prompt / mode / agent | Temp | Cases | Repeats | Pass rate mean (min to max) | Keyword only |
|---|---|---|---|---|---|---|---|
| FINAL_V2_REACT | gemini-3.5-flash-lite | v2 / few_shot / react | 0.0 | 34 | 2 | 82% (82% to 82%) | 82% |
| V1_FEW_HARD | gemini-3.5-flash-lite | v1 / few_shot / react | 0.0 | 13 | 2 | 69% (69% to 69%) | 69% |
| V1_ZERO_HARD | gemini-3.5-flash-lite | v1 / zero_shot / react | 0.0 | 13 | 2 | 81% (77% to 85%) | 81% |
| V2_FEW_HARD | gemini-3.5-flash-lite | v2 / few_shot / react | 0.0 | 13 | 2 | 69% (69% to 69%) | 69% |
| V2_ZERO_HARD | gemini-3.5-flash-lite | v2 / zero_shot / react | 0.0 | 13 | 2 | 77% (77% to 77%) | 77% |
| REACT_MULTISTEP | gemini-3.5-flash-lite | v2 / few_shot / react | 0.0 | 5 | 3 | 60% (20% to 100%) | 60% |
| LINEAR_MULTISTEP | gemini-3.5-flash-lite | v2 / few_shot / linear_baseline | 0.0 | 5 | 2 | 30% (0% to 60%) | 30% |
| SECONDARY_MODEL_HARD | gemini-3.6-flash | v2 / few_shot / react | 0.0 | 13 | 1 | 62% (62% to 62%) | 62% |
| TEMP_0_3_HARD | gemini-3.5-flash-lite | v2 / few_shot / react | 0.3 | 13 | 1 | 77% (77% to 77%) | 77% |
| TEMP_0_7_HARD | gemini-3.5-flash-lite | v2 / few_shot / react | 0.7 | 13 | 1 | 77% (77% to 77%) | 77% |

## 2. Pass rate by case category (mean over repeats)

| Category | FINAL_V2_REACT | V1_FEW_HARD | V1_ZERO_HARD | V2_FEW_HARD | V2_ZERO_HARD | REACT_MULTISTEP | LINEAR_MULTISTEP | SECONDARY_MODEL_HARD | TEMP_0_3_HARD | TEMP_0_7_HARD |
|---|---|---|---|---|---|---|---|---|---|---|
| business_rule_refusal | 40% | 40% | 60% | 50% | 50% | - | - | 60% | 40% | 40% |
| crash_restart_resume | 100% | - | - | - | - | - | - | - | - | - |
| db_failure_honesty | 0% | - | - | - | - | - | - | - | - | - |
| faq_static | 100% | - | - | - | - | - | - | - | - | - |
| missing_details | 88% | 100% | 88% | 75% | 88% | - | - | 100% | 100% | 100% |
| multi_intent | 88% | 75% | 100% | 88% | 100% | - | - | 25% | 100% | 100% |
| multi_session_day1 | 100% | - | - | - | - | - | - | - | - | - |
| multi_session_day2_v28_isolation | 100% | - | - | - | - | - | - | - | - | - |
| multi_session_day2_v28_shared_update | 100% | - | - | - | - | - | - | - | - | - |
| multi_session_day3_verify_and_forget | 100% | - | - | - | - | - | - | - | - | - |
| multi_session_day4_changed_private_fact | 100% | - | - | - | - | - | - | - | - | - |
| multi_session_day4_past_event | 50% | - | - | - | - | - | - | - | - | - |
| multi_step_adaptation | 50% | - | - | - | - | 33% | 0% | - | - | - |
| multi_step_booking | 100% | - | - | - | - | 100% | 50% | - | - | - |
| multi_step_cancel | 100% | - | - | - | - | 33% | 50% | - | - | - |
| multi_step_idempotency | 100% | - | - | - | - | 67% | 0% | - | - | - |
| multi_step_reschedule | 100% | - | - | - | - | 67% | 50% | - | - | - |
| out_of_scope | 100% | - | - | - | - | - | - | - | - | - |
| own_improvement_breed_advisor | 100% | - | - | - | - | - | - | - | - | - |
| v28_cross_member_privacy_edge | 100% | - | - | - | - | - | - | - | - | - |

## 3. Model calls, failures and recovery

| Suite | Calls | Success | Rule failed | Parse/API errors (kind) | Recovered after retry | Latency p50 / p95 (ms, successful calls) |
|---|---|---|---|---|---|---|
| FINAL_V2_REACT | 156 | 99 | 2 | 55 (http_503 55) | 38 of 39 first-attempt failures (97%) | 2121 / 15828 |
| V1_FEW_HARD | 81 | 45 | 2 | 34 (http_503 34) | 19 of 20 first-attempt failures (95%) | 2579 / 11790 |
| V1_ZERO_HARD | 104 | 53 | 4 | 47 (http_503 46, schema 1) | 25 of 28 first-attempt failures (89%) | 2223 / 9926 |
| V2_FEW_HARD | 73 | 49 | 1 | 23 (http_503 23) | 15 of 17 first-attempt failures (88%) | 2792 / 26838 |
| V2_ZERO_HARD | 71 | 54 | 2 | 15 (http_503 15) | 15 of 15 first-attempt failures (100%) | 3041 / 20211 |
| SECONDARY_MODEL_HARD | 40 | 19 | 1 | 20 (http_429 17, schema 3) | 4 of 8 first-attempt failures (50%) | 7880 / 96442 |
| REACT_MULTISTEP | 73 | 16 | 0 | 57 (http_429 49, http_503 8) | 5 of 16 first-attempt failures (31%) | 3204 / 9271 |
| LINEAR_MULTISTEP | 68 | 8 | 0 | 60 (http_429 52, http_503 8) | 1 of 16 first-attempt failures (6%) | 6938 / 27238 |
| TEMP_0_3_HARD | 35 | 26 | 1 | 8 (http_503 8) | 9 of 9 first-attempt failures (100%) | 2427 / 11162 |
| TEMP_0_7_HARD | 34 | 29 | 0 | 5 (http_503 5) | 4 of 4 first-attempt failures (100%) | 2345 / 7383 |

Note: log calls made by a model other than the suite's configured model are left out of these tables: SECONDARY_MODEL_HARD 7 calls (the log itself is not changed).

## 4. Tokens (output tokens include thinking tokens)

| Suite | Messages | Prompt tokens / call | Output tokens / call | Thinking tokens (total) | Calls / message | Prompt / message | Output / message |
|---|---|---|---|---|---|---|---|
| FINAL_V2_REACT | 100 | 2067 | 314 | 0 | 1.56 | 2086 | 317 |
| V1_FEW_HARD | 34 | 1414 | 358 | 2647 | 2.38 | 1949 | 496 |
| V1_ZERO_HARD | 34 | 818 | 336 | 327 | 3.06 | 1358 | 559 |
| V2_FEW_HARD | 34 | 2100 | 322 | 0 | 2.15 | 3084 | 472 |
| V2_ZERO_HARD | 34 | 1487 | 370 | 0 | 2.09 | 2441 | 609 |
| SECONDARY_MODEL_HARD | 17 | 2064 | 1259 | 18969 | 2.35 | 2423 | 1478 |
| REACT_MULTISTEP | 36 | 2042 | 332 | 0 | 2.03 | 908 | 147 |
| LINEAR_MULTISTEP | 24 | 1998 | 317 | 0 | 2.83 | 666 | 106 |
| TEMP_0_3_HARD | 17 | 2102 | 314 | 0 | 2.06 | 3331 | 496 |
| TEMP_0_7_HARD | 17 | 2136 | 326 | 0 | 2.00 | 3644 | 557 |

## 5. How the prompt is shared between its parts (estimated tokens per turn, before any cutting)

| Suite | Turns | System | State | Long-term memory | Short-term memory | User message | After budget | Turns with cuts |
|---|---|---|---|---|---|---|---|---|
| FINAL_V2_REACT | 68 | 1219 | 72 | 304 | 13 | 11 | 1641 | 0 |
| V1_FEW_HARD | 33 | 626 | 74 | 304 | 15 | 10 | 1050 | 0 |
| V1_ZERO_HARD | 32 | 73 | 74 | 304 | 14 | 10 | 496 | 0 |
| V2_FEW_HARD | 32 | 1219 | 73 | 304 | 14 | 10 | 1642 | 0 |
| V2_ZERO_HARD | 32 | 667 | 74 | 304 | 14 | 10 | 1089 | 0 |
| SECONDARY_MODEL_HARD | 21 | 1219 | 74 | 304 | 12 | 9 | 1641 | 0 |
| REACT_MULTISTEP | 21 | 1219 | 70 | 303 | 19 | 8 | 1643 | 0 |
| LINEAR_MULTISTEP | 23 | 1219 | 74 | 303 | 29 | 7 | 1654 | 0 |
| TEMP_0_3_HARD | 16 | 1219 | 74 | 304 | 14 | 10 | 1642 | 0 |
| TEMP_0_7_HARD | 16 | 1219 | 74 | 304 | 14 | 10 | 1642 | 0 |

## 6. Cost (price file: config/prices.json)

Assumed workload: 200 conversations a day x 6 messages x 30 days = 36000 messages a month.

| Suite | Model | USD per 1,000 messages | USD per month |
|---|---|---|---|
| FINAL_V2_REACT | gemini-3.5-flash-lite | 1.4185 | 51.07 |
| V1_FEW_HARD | gemini-3.5-flash-lite | 1.8236 | 65.65 |
| V1_ZERO_HARD | gemini-3.5-flash-lite | 1.8053 | 64.99 |
| V2_FEW_HARD | gemini-3.5-flash-lite | 2.1054 | 75.80 |
| V2_ZERO_HARD | gemini-3.5-flash-lite | 2.2558 | 81.21 |
| SECONDARY_MODEL_HARD | gemini-3.6-flash | 7.3589 | 264.92 |
| REACT_MULTISTEP | gemini-3.5-flash-lite | 0.6408 | 23.07 |
| LINEAR_MULTISTEP | gemini-3.5-flash-lite | 0.4638 | 16.70 |
| TEMP_0_3_HARD | gemini-3.5-flash-lite | 2.2389 | 80.60 |
| TEMP_0_7_HARD | gemini-3.5-flash-lite | 2.4847 | 89.45 |
