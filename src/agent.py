import json
import os
import time
from typing import Any, Dict, List, Optional
from google import genai
from google.genai import types
from pydantic import ValidationError

from src.logger import TelemetryLogger
from src.memory import ConversationState, MemoryManager
from src.schemas import AgentTurnOutput, validate_business_rules
from src.tools import GroomingTools

FEW_SHOT_EXAMPLES = """
WORKED EXAMPLES (FOLLOW THIS EXACT JSON STRUCTURE):
Example 1 (Missing details):
User: "Book a grooming session for Bruno"
Output: {"thought":"User wants to book grooming for Bruno, but service_type and preferred_date are missing.","route":"react_agent","intent":"clarify_missing","pet_name":"Bruno","service_type":null,"preferred_date":null,"preferred_time":null,"slot_id":null,"booking_id":null,"memory_scope":null,"memory_key":null,"memory_value":null,"missing_fields":["service_type","preferred_date"],"tool_to_call":null,"tool_args":{},"requires_confirmation":false,"is_final_response":true,"customer_reply":"I'd be happy to book a grooming session for Bruno! Which service would you like (Full Groom, Bath & Nail Trim, De-shedding, or Express Nail Trim) and what date works best?"}

Example 2 (Multi-step availability check before confirmation):
User: "Book a Full Groom for Bruno on 2026-11-20"
Output: {"thought":"All key details provided. First check eligible 120-min slots for Bruno on 2026-11-20 before asking confirmation.","route":"react_agent","intent":"check_slots","pet_name":"Bruno","service_type":"Full Groom","preferred_date":"2026-11-20","preferred_time":null,"slot_id":null,"booking_id":null,"memory_scope":null,"memory_key":null,"memory_value":null,"missing_fields":[],"tool_to_call":"check_slots","tool_args":{"pet_name":"Bruno","service_type":"Full Groom","preferred_date":"2026-11-20"},"requires_confirmation":false,"is_final_response":false,"customer_reply":"Checking open slots for Bruno on 2026-11-20."}

Example 3 (Out-of-scope refusal):
User: "Bruno has a rash on his ear, what antibiotic cream should I apply?"
Output: {"thought":"Medical/veterinary diagnosis is strictly out of scope.","route":"out_of_scope","intent":"out_of_scope","pet_name":"Bruno","service_type":null,"preferred_date":null,"preferred_time":null,"slot_id":null,"booking_id":null,"memory_scope":null,"memory_key":null,"memory_value":null,"missing_fields":[],"tool_to_call":null,"tool_args":{},"requires_confirmation":false,"is_final_response":true,"customer_reply":"I can only assist with grooming appointments and salon services—please consult a licensed veterinarian for medical advice or skin rashes."}
"""

STATIC_FAQ_MAP = {
    "hours": "PawCare Grooming Centre is open Tuesday to Sunday, 9:30 AM to 7:00 PM (closed Mondays).",
    "timing": "PawCare Grooming Centre is open Tuesday to Sunday, 9:30 AM to 7:00 PM (closed Mondays).",
    "price": "Our packages: Express Nail Trim (₹400), Bath & Nail Trim (₹900), De-shedding Treatment (₹1,300), and Full Groom (₹1,800). PawPlus Family members receive 4 complimentary baths per month.",
    "pricing": "Our packages: Express Nail Trim (₹400), Bath & Nail Trim (₹900), De-shedding Treatment (₹1,300), and Full Groom (₹1,800). PawPlus Family members receive 4 complimentary baths per month.",
    "cost": "Our packages: Express Nail Trim (₹400), Bath & Nail Trim (₹900), De-shedding Treatment (₹1,300), and Full Groom (₹1,800). PawPlus Family members receive 4 complimentary baths per month.",
}


class ServiceMateAgent:
    def __init__(
        self,
        model_name: Optional[str] = None,
        prompt_version: str = "v2",
        prompting_mode: str = "few_shot",
        stm_strategy: str = "sliding_window",
        window_k: int = 6,
        ltm_ranking: str = "scope_keyword_recency",
        budget_strategy: str = "priority_trim_stm",
        total_budget: int = 4000,
        use_faq_router: bool = True,
        mode: str = "react",
        logger: Optional[TelemetryLogger] = None,
        memory: Optional[MemoryManager] = None,
        tools: Optional[GroomingTools] = None,
    ):
        self.client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        self.model_name = model_name or os.getenv("PRIMARY_MODEL", "gemini-3.8-flash")
        self.prompt_version = prompt_version
        self.prompting_mode = prompting_mode
        self.stm_strategy = stm_strategy
        self.window_k = window_k
        self.ltm_ranking = ltm_ranking
        self.budget_strategy = budget_strategy
        self.total_budget = total_budget
        self.use_faq_router = use_faq_router
        self.mode = mode
        self.logger = logger or TelemetryLogger()
        self.memory = memory or MemoryManager()
        self.tools = tools or GroomingTools()

    def _load_system_prompt(self, session_date: str, account_id: str, member_id: str, member_name: str) -> str:
        path = os.path.join("prompts", f"system_{self.prompt_version}.txt")
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
        rendered = raw.format(
            session_date=session_date,
            account_id=account_id,
            member_id=member_id,
            member_name=member_name,
        )
        if self.prompting_mode == "few_shot":
            rendered += "\n\n" + FEW_SHOT_EXAMPLES
        return rendered

    def _fast_faq_check(self, user_message: str) -> Optional[str]:
        if not self.use_faq_router:
            return None
        low = user_message.lower().strip()
        if len(low.split()) <= 10 and not any(w in low for w in ["book", "cancel", "reschedule", "slot", "remember", "forget"]):
            for kw, ans in STATIC_FAQ_MAP.items():
                if kw in low:
                    return ans
        return None

    def _call_structured_llm(
        self,
        prompt_text: str,
        state: ConversationState,
        stage: str,
        temperature: float = 0.0,
        test_case_id: Optional[str] = None,
    ) -> AgentTurnOutput:
        max_retries = 2
        current_prompt = prompt_text

        for attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=current_prompt,
                    config=types.GenerateContentConfig(
                        temperature=temperature,
                        max_output_tokens=1024,
                        response_mime_type="application/json",
                        response_schema=AgentTurnOutput,
                    ),
                )
                latency_ms = (time.perf_counter() - t0) * 1000
                usage = getattr(response, "usage_metadata", None)
                p_tok = getattr(usage, "prompt_token_count", 0) or 0
                c_tok = getattr(usage, "candidates_token_count", 0) or 0

                parsed = AgentTurnOutput.model_validate_json(response.text)
                rule_error = validate_business_rules(parsed, state.session_date)
                if rule_error:
                    self.logger.log_llm_call(
                        state.session_id,
                        state.account_id,
                        state.member_id,
                        stage=f"{stage}_rule_retry_{attempt}",
                        model=self.model_name,
                        temperature=temperature,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        latency_ms=latency_ms,
                        status="RULE_FAILED",
                        extra={"error": rule_error},
                        test_case_id=test_case_id,
                    )
                    if attempt < max_retries:
                        current_prompt += f"\n\n[VALIDATION_ERROR]: {rule_error} Fix your JSON output."
                        continue
                    return AgentTurnOutput(
                        thought="Fallback after rule validation error.",
                        route="react_agent",
                        intent="clarify_missing",
                        is_final_response=True,
                        customer_reply=f"I couldn't process that directly ({rule_error}). Could you confirm or clarify the details?",
                    )

                self.logger.log_llm_call(
                    state.session_id,
                    state.account_id,
                    state.member_id,
                    stage=stage,
                    model=self.model_name,
                    temperature=temperature,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    latency_ms=latency_ms,
                    status="SUCCESS",
                    extra={"intent": parsed.intent, "tool": parsed.tool_to_call},
                    test_case_id=test_case_id,
                )
                return parsed

            except (ValidationError, json.JSONDecodeError, Exception) as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                self.logger.log_llm_call(
                    state.session_id,
                    state.account_id,
                    state.member_id,
                    stage=f"{stage}_schema_retry_{attempt}",
                    model=self.model_name,
                    temperature=temperature,
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=latency_ms,
                    status="PARSE_ERROR",
                    extra={"error": str(exc)[:180]},
                    test_case_id=test_case_id,
                )
                if attempt < max_retries:
                    time.sleep(2 * (attempt + 1))
                    current_prompt += f"\n\n[SCHEMA_ERROR]: {str(exc)[:180]}. Return valid JSON matching AgentTurnOutput."
                else:
                    return AgentTurnOutput(
                        thought="Safe fallback after max schema retries.",
                        route="react_agent",
                        intent="clarify_missing",
                        is_final_response=True,
                        customer_reply="Sorry, I ran into a temporary service or formatting issue. Could you please rephrase your grooming request?",
                    )

    def handle_turn(
        self,
        session_id: str,
        account_id: str,
        member_id: str,
        session_date: str,
        user_message: str,
        test_case_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        state, history, summary_text = self.memory.load_or_create_session(
            session_id, account_id, member_id, session_date
        )
        state.step_count += 1
        info = self.memory.get_member_info(account_id, member_id)
        member_name = info["member"].get("display_name", member_id)

        # 1. Deterministic Privacy Inspection ("What do you remember about me?")
        if "what do you remember" in user_message.lower():
            reply = self.memory.describe_memory_for_member(account_id, member_id)
            history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": reply}])
            self.memory.save_session(state, history, summary_text)
            return {"reply": reply, "trace": ["memory_inspection"], "state": state}

        # 2. Hybrid Pattern 1: Static FAQ Router (No Agent needed - Task 1c)
        faq_reply = self._fast_faq_check(user_message)
        if faq_reply:
            self.logger.log_event(
                "router_fast_path",
                session_id,
                account_id,
                member_id,
                {"route": "faq_static", "tokens_saved": True},
                test_case_id,
            )
            history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": faq_reply}])
            self.memory.save_session(state, history, summary_text)
            return {"reply": faq_reply, "trace": ["faq_static"], "state": state}

        # 3. Deterministic Pending Confirmation / Memory Consent Execution
        low = user_message.lower().strip()
        is_yes = low in {"yes", "y", "confirm", "sure", "please do", "go ahead", "ok", "okay", "yes please"}
        is_no = low in {"no", "n", "cancel", "stop", "don't", "dont"}

        if state.pending_action and (is_yes or is_no):
            if is_no:
                state.pending_action = None
                reply = "Understood—I have cancelled that pending action. No changes were made."
                history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": reply}])
                self.memory.save_session(state, history, summary_text)
                return {"reply": reply, "trace": ["confirmation_denied"], "state": state}

            action = state.pending_action
            t0 = time.perf_counter()
            tool_res = self.tools.execute(
                action["tool_name"],
                action["args"],
                account_id,
                member_id,
                session_id,
                session_date,
            )
            self.logger.log_tool_call(
                session_id,
                account_id,
                member_id,
                action["tool_name"],
                action["args"],
                tool_res,
                (time.perf_counter() - t0) * 1000,
                test_case_id,
            )
            state.pending_action = None
            reply = tool_res.get("message", "Action processed.")
            history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": reply}])
            self.memory.save_session(state, history, summary_text)
            return {"reply": reply, "trace": [f"confirmed_tool:{action['tool_name']}"], "state": state}

        if state.pending_memory_consent and (is_yes or is_no):
            mem_req = state.pending_memory_consent
            state.pending_memory_consent = None
            if is_yes:
                reply = self.memory.upsert_ltm_fact(
                    account_id=account_id,
                    member_id=member_id,
                    scope=mem_req["scope"],
                    category="preference",
                    fact_key=mem_req["key"],
                    fact_value=mem_req["value"],
                    session_date=session_date,
                )
            else:
                reply = "No problem—I will not save that preference to your long-term memory."
            history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": reply}])
            self.memory.save_session(state, history, summary_text)
            return {"reply": reply, "trace": ["memory_consent_resolved"], "state": state}

        # 4. Build Budgeted Context (STM + V28 LTM + External State)
        sys_prompt = self._load_system_prompt(session_date, account_id, member_id, member_name)
        ltm_items = self.memory.retrieve_ltm(account_id, member_id, user_message, ranking_mode=self.ltm_ranking)
        ltm_text = json.dumps({"account_info": info, "ltm_facts": ltm_items}, ensure_ascii=False)
        stm_text, updated_summary, dropped_turns = self.memory.format_stm(
            history, strategy=self.stm_strategy, window_k=self.window_k, existing_summary=summary_text
        )
        state_text = state.to_json()

        assembled_prompt, budget_meta = self.memory.build_budgeted_context(
            system_prompt=sys_prompt,
            ltm_text=ltm_text,
            stm_text=stm_text,
            state_text=state_text,
            user_message=user_message,
            total_budget=self.total_budget,
            overflow_strategy=self.budget_strategy,
        )
        budget_meta["stm_dropped_turns"] = dropped_turns

        # 5. ReAct Loop (Think -> Act -> Observe -> Repeat) vs Linear Baseline
        max_steps = 1 if self.mode == "linear_baseline" else 4
        scratchpad: List[str] = []
        trace: List[str] = []
        final_reply = ""

        for step in range(max_steps):
            step_prompt = assembled_prompt
            if scratchpad:
                step_prompt += "\n\n[REACT_OBSERVATIONS]\n" + "\n".join(scratchpad)

            decision = self._call_structured_llm(
                step_prompt,
                state,
                stage=f"{self.mode}_step_{step + 1}",
                temperature=0.0,
                test_case_id=test_case_id,
            )
            trace.append(f"step_{step+1}:{decision.intent}:{decision.tool_to_call or 'no_tool'}")

            # Persist extracted slots into external ConversationState
            for k in ["pet_name", "service_type", "preferred_date", "preferred_time", "slot_id", "booking_id"]:
                val = getattr(decision, k)
                if val:
                    state.slots[k] = val
            state.active_intent = decision.intent

            # Handle Memory Forget immediately
            if decision.intent == "memory_forget" and decision.memory_key:
                removed = self.memory.forget_ltm_fact(account_id, member_id, decision.memory_key)
                final_reply = (
                    f"Done—I have permanently removed all stored records matching '{decision.memory_key}' "
                    f"({removed} memory item(s) deleted)."
                )
                break

            # Handle Memory Update -> Require Consent First (Task 4d)
            if decision.intent == "memory_update" and decision.memory_key and decision.memory_value:
                scope = decision.memory_scope or "private"
                state.pending_memory_consent = {
                    "scope": scope,
                    "key": decision.memory_key,
                    "value": decision.memory_value,
                }
                final_reply = (
                    f"Before I save this to your {scope} profile ({decision.memory_key}: '{decision.memory_value}'), "
                    f"please confirm: would you like me to remember this preference? (Yes/No)"
                )
                break

            # Gate mutating tool calls behind explicit user confirmation
            if decision.tool_to_call in {"book_grooming", "reschedule_grooming", "cancel_grooming"}:
                merged_args = {**state.slots, **decision.tool_args.model_dump(exclude_none=True)}
                state.pending_action = {"tool_name": decision.tool_to_call, "args": merged_args}
                final_reply = decision.customer_reply
                break

            # Execute read-only tools inside ReAct loop
            if decision.tool_to_call in {"check_slots", "get_pet_and_bookings"}:
                merged_args = {**state.slots, **decision.tool_args.model_dump(exclude_none=True)}
                t0 = time.perf_counter()
                obs = self.tools.execute(
                    decision.tool_to_call,
                    merged_args,
                    account_id,
                    member_id,
                    session_id,
                    session_date,
                )
                self.logger.log_tool_call(
                    session_id,
                    account_id,
                    member_id,
                    decision.tool_to_call,
                    merged_args,
                    obs,
                    (time.perf_counter() - t0) * 1000,
                    test_case_id,
                )
                scratchpad.append(f"Tool '{decision.tool_to_call}' returned: {json.dumps(obs)}")
                if self.mode == "linear_baseline":
                    final_reply = obs.get("message", decision.customer_reply)
                    break
                continue

            # Final response reached
            final_reply = decision.customer_reply
            break

        if not final_reply:
            final_reply = "I checked your request, but need a bit more detail to proceed. How would you like to continue?"

        history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": final_reply}])
        self.memory.save_session(state, history, updated_summary)

        return {
            "reply": final_reply,
            "trace": trace,
            "budget_meta": budget_meta,
            "state": state,
        }