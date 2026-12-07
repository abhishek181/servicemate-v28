import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from src.db import DB_PATH, get_connection


@dataclass
class ConversationState:
    session_id: str
    account_id: str
    member_id: str
    session_date: str
    active_intent: Optional[str] = None
    slots: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    pending_memory_consent: Optional[Dict[str, Any]] = None
    step_count: int = 0

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "ConversationState":
        return cls(**json.loads(raw))


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


class MemoryManager:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    # --- External Conversation State & Session Persistence (Task 3d & 4a) ---
    def load_or_create_session(
        self, session_id: str, account_id: str, member_id: str, session_date: str
    ) -> Tuple[ConversationState, List[Dict[str, str]], str]:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT * FROM conversation_sessions WHERE session_id = ?", (session_id,))
        row = cur.fetchone()
        if row:
            state = ConversationState.from_json(row["state_json"])
            history = json.loads(row["history_json"])
            summary = row["summary_text"] or ""
            conn.close()
            return state, history, summary

        state = ConversationState(
            session_id=session_id,
            account_id=account_id,
            member_id=member_id,
            session_date=session_date,
        )
        cur.execute(
            """
            INSERT INTO conversation_sessions (session_id, account_id, member_id, session_date, state_json, history_json, summary_text)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, account_id, member_id, session_date, state.to_json(), "[]", ""),
        )
        conn.commit()
        conn.close()
        return state, [], ""

    def save_session(
        self, state: ConversationState, history: List[Dict[str, str]], summary_text: str = ""
    ) -> None:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE conversation_sessions
            SET state_json = ?, history_json = ?, summary_text = ?
            WHERE session_id = ?
            """,
            (state.to_json(), json.dumps(history), summary_text, state.session_id),
        )
        conn.commit()
        conn.close()

    # --- Short-Term Memory Strategies (Task 4b) ---
    def format_stm(
        self,
        history: List[Dict[str, str]],
        strategy: str = "sliding_window",
        window_k: int = 6,
        existing_summary: str = "",
    ) -> Tuple[str, str, int]:
        if not history:
            return "No prior turns in this session.", existing_summary, 0

        if strategy == "sliding_window":
            dropped = max(0, len(history) - window_k)
            kept = history[-window_k:]
            lines = [f"{m['role'].upper()}: {m['content']}" for m in kept]
            return "\n".join(lines), existing_summary, dropped

        keep_recent = max(2, window_k - 2)
        if len(history) <= keep_recent:
            lines = [f"{m['role'].upper()}: {m['content']}" for m in history]
            return "\n".join(lines), existing_summary, 0

        older = history[:-keep_recent]
        recent = history[-keep_recent:]
        summary_bullets = []
        for turn in older:
            snippet = turn["content"].replace("\n", " ")[:90]
            summary_bullets.append(f"- {turn['role']}: {snippet}")
        updated_summary = "Earlier session summary:\n" + "\n".join(summary_bullets[-4:])
        recent_lines = [f"{m['role'].upper()}: {m['content']}" for m in recent]
        combined = f"{updated_summary}\nRecent turns:\n" + "\n".join(recent_lines)
        return combined, updated_summary, len(older)

    # --- Long-Term Memory + Variant V28 Shared/Private Isolation (Task 4c, 4d, 6) ---
    def get_member_info(self, account_id: str, member_id: str) -> Dict[str, Any]:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT * FROM family_accounts WHERE account_id = ?", (account_id,))
        acc = cur.fetchone()
        cur.execute(
            "SELECT * FROM family_members WHERE account_id = ? AND member_id = ?",
            (account_id, member_id),
        )
        mem = cur.fetchone()
        cur.execute(
            "SELECT name, breed, size_category, weight_kg, coat_type, vaccination_valid_until, allergies FROM pets WHERE account_id = ?",
            (account_id,),
        )
        pets = [dict(r) for r in cur.fetchall()]
        conn.close()
        return {
            "account": dict(acc) if acc else {},
            "member": dict(mem) if mem else {},
            "shared_pets": pets,
        }

    def retrieve_ltm(
        self,
        account_id: str,
        member_id: str,
        query_text: str = "",
        ranking_mode: str = "scope_keyword_recency",
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT fact_id, scope, category, fact_key, fact_value, updated_date
            FROM ltm_facts
            WHERE account_id = ?
              AND (scope = 'shared' OR (scope = 'private' AND member_id = ?))
            ORDER BY updated_date DESC, fact_id DESC
            """,
            (account_id, member_id),
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()

        if ranking_mode == "recency_only":
            return rows[:top_k]

        q_tokens = set(query_text.lower().split())
        scored = []
        for idx, row in enumerate(rows):
            text_blob = f"{row['category']} {row['fact_key']} {row['fact_value']}".lower()
            overlap = sum(1 for tok in q_tokens if tok in text_blob)
            recency_score = max(0.0, 1.0 - (idx * 0.1))
            scope_bonus = 0.2 if row["scope"] == "private" else 0.1
            score = (overlap * 2.0) + recency_score + scope_bonus
            scored.append((score, row))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:top_k]]

    def upsert_ltm_fact(
        self,
        account_id: str,
        member_id: Optional[str],
        scope: str,
        category: str,
        fact_key: str,
        fact_value: str,
        session_date: str,
    ) -> str:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        target_member = None if scope == "shared" else member_id

        if scope == "shared" and fact_key == "home_address":
            cur.execute(
                "UPDATE family_accounts SET shared_address = ? WHERE account_id = ?",
                (fact_value, account_id),
            )

        cur.execute(
            """
            SELECT fact_id FROM ltm_facts
            WHERE account_id = ? AND scope = ? AND fact_key = ?
              AND (member_id IS ? OR member_id = ?)
            """,
            (account_id, scope, fact_key, target_member, target_member),
        )
        existing = cur.fetchone()
        if existing:
            cur.execute(
                "UPDATE ltm_facts SET fact_value = ?, updated_date = ? WHERE fact_id = ?",
                (fact_value, session_date, existing["fact_id"]),
            )
        else:
            cur.execute(
                """
                INSERT INTO ltm_facts (account_id, member_id, scope, category, fact_key, fact_value, updated_date)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (account_id, target_member, scope, category, fact_key, fact_value, session_date),
            )
        conn.commit()
        conn.close()
        return f"Saved ({scope}) {fact_key} = '{fact_value}'."

    def forget_ltm_fact(self, account_id: str, member_id: str, keyword: str) -> int:
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        like_pat = f"%{keyword.lower()}%"
        cur.execute(
            """
            DELETE FROM ltm_facts
            WHERE account_id = ?
              AND (scope = 'shared' OR (scope = 'private' AND member_id = ?))
              AND (LOWER(fact_key) LIKE ? OR LOWER(fact_value) LIKE ?)
            """,
            (account_id, member_id, like_pat, like_pat),
        )
        deleted_count = cur.rowcount

        cur.execute(
            "SELECT session_id, history_json, summary_text FROM conversation_sessions WHERE account_id = ? AND member_id = ?",
            (account_id, member_id),
        )
        for row in cur.fetchall():
            hist = json.loads(row["history_json"])
            cleaned_hist = [
                turn for turn in hist if keyword.lower() not in turn.get("content", "").lower()
            ]
            cleaned_summary = (
                "" if keyword.lower() in (row["summary_text"] or "").lower() else (row["summary_text"] or "")
            )
            cur.execute(
                "UPDATE conversation_sessions SET history_json = ?, summary_text = ? WHERE session_id = ?",
                (json.dumps(cleaned_hist), cleaned_summary, row["session_id"]),
            )

        conn.commit()
        conn.close()
        return deleted_count

    def describe_memory_for_member(self, account_id: str, member_id: str) -> str:
        facts = self.retrieve_ltm(account_id, member_id, top_k=20)
        info = self.get_member_info(account_id, member_id)
        shared_lines = [f"- [Shared] {f['fact_key']}: {f['fact_value']}" for f in facts if f["scope"] == "shared"]
        private_lines = [f"- [Private] {f['fact_key']}: {f['fact_value']}" for f in facts if f["scope"] == "private"]
        pet_lines = [
            f"- [Shared Pet] {p['name']} ({p['breed']}, {p['size_category']}, Allergy: {p['allergies']})"
            for p in info["shared_pets"]
        ]
        return (
            "Here is what I remember for your profile:\n"
            + ("\n".join(shared_lines + pet_lines) if (shared_lines or pet_lines) else "- No shared facts.")
            + "\n"
            + ("\n".join(private_lines) if private_lines else "- No private preferences saved.")
        )

    # --- Token Budget Manager (Task 4e) ---
    def build_budgeted_context(
        self,
        system_prompt: str,
        ltm_text: str,
        stm_text: str,
        state_text: str,
        user_message: str,
        total_budget: int = 4000,
        reply_reserve: int = 500,
        overflow_strategy: str = "priority_trim_stm",
    ) -> Tuple[str, Dict[str, Any]]:
        available = total_budget - reply_reserve
        trimmed_items: List[str] = []

        if overflow_strategy == "fifo_top_truncation":
            full = f"{system_prompt}\n\n[STATE]\n{state_text}\n\n[LTM]\n{ltm_text}\n\n[STM]\n{stm_text}\n\n[USER]\n{user_message}"
            if estimate_tokens(full) > available:
                max_chars = available * 4
                cut_chars = len(full) - max_chars
                full = full[cut_chars:]
                trimmed_items.append(f"fifo_top_chars:{cut_chars}")
            return full, {
                "strategy": overflow_strategy,
                "trimmed": trimmed_items,
                "prompt_tokens_est": estimate_tokens(full),
            }

        fixed_tokens = estimate_tokens(system_prompt + state_text + user_message)
        rem_for_mem = max(100, available - fixed_tokens)

        ltm_budget = int(rem_for_mem * 0.35)
        if estimate_tokens(ltm_text) > ltm_budget:
            ltm_lines = ltm_text.splitlines()
            while ltm_lines and estimate_tokens("\n".join(ltm_lines)) > ltm_budget:
                removed = ltm_lines.pop()
                trimmed_items.append(f"ltm_tail:{removed[:30]}")
            ltm_text = "\n".join(ltm_lines)

        stm_budget = max(80, rem_for_mem - estimate_tokens(ltm_text))
        if estimate_tokens(stm_text) > stm_budget:
            stm_lines = stm_text.splitlines()
            while len(stm_lines) > 1 and estimate_tokens("\n".join(stm_lines)) > stm_budget:
                removed = stm_lines.pop(0)
                trimmed_items.append(f"stm_oldest:{removed[:30]}")
            stm_text = "\n".join(stm_lines)

        assembled = (
            f"{system_prompt}\n\n"
            f"[EXTERNAL_STATE]\n{state_text}\n\n"
            f"[LONG_TERM_MEMORY]\n{ltm_text}\n\n"
            f"[SHORT_TERM_MEMORY]\n{stm_text}\n\n"
            f"[CURRENT_USER_TURN]\n{user_message}"
        )
        return assembled, {
            "strategy": overflow_strategy,
            "trimmed": trimmed_items,
            "prompt_tokens_est": estimate_tokens(assembled),
        }