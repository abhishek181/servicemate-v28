"""Task 4(e): compare the repo's two overflow strategies on the same over-full prompt (offline, no API calls)."""
import json, os, sys, tempfile
os.environ["GEMINI_API_KEY"] = "placeholder"
sys.path.insert(0, ".")
from src.db import init_db
from src.memory import MemoryManager, estimate_tokens
from src.agent import ServiceMateAgent

tmp = tempfile.mkdtemp(); db = os.path.join(tmp, "t.db"); init_db(db_path=db, reset=True)
mm = MemoryManager(db_path=db)
for i, (k, v) in enumerate([("shampoo_preference", "oatmeal only for Bruno"), ("allergy_note", "Milo is sensitive to fragrance"), ("pickup_time", "morning"),
                            ("preferred_groomer", "Vikram"), ("reminder_channel", "WhatsApp 2 hours before"), ("coat_note", "Bruno sheds heavily in spring"),
                            ("nail_note", "Milo dislikes nail clippers"), ("payment_note", "pays at the desk"), ("visit_note", "usually Saturday"),
                            ("brush_note", "use the soft brush for Milo"), ("towel_note", "bring own towel"), ("bandana_note", "blue bandana for Bruno")]):
    mm.upsert_ltm_fact("FAM_101", "MEM_A", "private", "preference", k, v, "2026-11-%02d" % (10 + i))
agent = ServiceMateAgent(memory=mm)
system = agent._load_system_prompt("2026-11-15", "FAM_101", "MEM_A", "Riya")
info = mm.get_member_info("FAM_101", "MEM_A")
ltm = json.dumps({"account_info": info, "ltm_facts": mm.retrieve_ltm("FAM_101", "MEM_A", "book Bruno", top_k=50)}, ensure_ascii=False)
hist = []
for u, b in [("What are your hours?", "Open Tuesday to Sunday, 9:30 AM to 7:00 PM."), ("Check slots for Bruno on 2026-11-20", "Found 2 eligible open slots: SLOT_01 10:00, SLOT_03 14:00."),
             ("What about the 21st?", "SLOT_05 at 15:00 is open."), ("Which groomer is on the 20th?", "Ananya on both slots."), ("Does Bruno need an add-on?", "Undercoat De-shedding Brush-out is suggested."),
             ("How long is a Full Groom?", "Large dogs need a 120 minute slot."), ("Book Bruno for the 20th at 10:00", "Please confirm: Full Groom for Bruno on 2026-11-20 at 10:00. Shall I go ahead?"),
             ("Yes", "Confirmed booking for Bruno."), ("Show my bookings", "BK_9001 on 2026-11-21 and the new booking on 2026-11-20.")]:
    hist += [{"role": "user", "content": u}, {"role": "assistant", "content": b}]
stm, _, _ = mm.format_stm(hist, strategy="sliding_window", window_k=18)
state = json.dumps({"session_id": "S1", "slots": {"pet_name": "Bruno"}}); user = "Please book Milo a Bath & Nail Trim next Friday."
print("parts (estimated tokens): system+state+user=%d  LTM=%d  STM=%d  total=%d" % (estimate_tokens(system + state + user), estimate_tokens(ltm), estimate_tokens(stm), estimate_tokens(system + state + user + ltm + stm)))
print("%-8s %-20s %-8s %-8s %-10s %-9s %-11s %s" % ("budget", "strategy", "before", "after", "fits", "system ok", "user msg ok", "what was cut"))
for budget in (4000, 2400, 1800):
    for strat in ("priority_trim_stm", "fifo_top_truncation"):
        asm, meta = mm.build_budgeted_context(system, ltm, stm, state, user, total_budget=budget, overflow_strategy=strat)
        before = estimate_tokens(system + state + user + ltm + stm)
        cut = meta["trimmed"]
        kinds = {}
        for c in cut: kinds[c.split(":")[0]] = kinds.get(c.split(":")[0], 0) + 1
        print("%-8d %-20s %-8d %-8d %-10s %-9s %-11s %s" % (budget, strat, before, meta["prompt_tokens_est"], meta["prompt_tokens_est"] <= budget - 500,
              "CORE RULES" in asm, user in asm, kinds or "nothing"))
