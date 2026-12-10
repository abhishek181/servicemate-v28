"""data/test_data.json: the test plan is well formed and every expected end state matches what the code really produces."""
import json

import pytest

from run_experiments import HARD_CATEGORIES, check_expected_db, select_cases

CASES = json.load(open("data/test_data.json", encoding="utf-8"))
REQUIRED = {"id", "category", "session_id", "account_id", "member_id", "date", "turns", "expected_keyword"}
# cases whose correct end state is "nothing changed": the expectation must already hold on a fresh database
NO_CHANGE = {"TC11", "TC12", "TC13", "TC14", "TC15", "TC21", "TC24"}


def end_state(tools, memory):
    """The same end states built directly, without a model."""
    book = lambda pet, slot, svc, member: tools.execute("book_grooming", {"pet_name": pet, "slot_id": slot, "service_type": svc}, "FAM_101", member, "s", "2026-11-15")
    return {
        "TC20": lambda: book("Bruno", "SLOT_01", "Full Groom", "MEM_A"),
        "TC22": lambda: book("Bruno", "SLOT_06", "De-shedding", "MEM_B"),
        "TC23": lambda: tools.execute("reschedule_grooming", {"booking_id": "BK_9001", "slot_id": "SLOT_05"}, "FAM_101", "MEM_A", "s", "2026-11-15"),
        "TC25": lambda: memory.upsert_ltm_fact("FAM_101", "MEM_A", "private", "preference", "pickup_time", "evening", "2026-11-16"),
        "TC27": lambda: memory.upsert_ltm_fact("FAM_101", "MEM_B", "shared", "account", "home_address", "99 Palm Residency, Vaishali Nagar", "2026-11-18"),
        "TC28": lambda: memory.forget_ltm_fact("FAM_101", "MEM_A", "reminder_channel"),
        "TC33": lambda: (memory.upsert_ltm_fact("FAM_101", "MEM_A", "private", "preference", "pickup_time", "evening", "2026-11-16"),
                         memory.upsert_ltm_fact("FAM_101", "MEM_A", "private", "preference", "pickup_time", "morning", "2026-11-24")),
    }


def test_plan_is_well_formed_and_covers_what_the_assignment_asks():
    assert len(CASES) >= 30 and len({c["id"] for c in CASES}) == len(CASES)
    assert all(REQUIRED <= set(c) for c in CASES)
    categories = {c["category"] for c in CASES}
    for needed in ("missing_details", "multi_intent", "out_of_scope", "business_rule_refusal"):
        assert needed in categories
    assert any(c.startswith("multi_step") for c in categories)
    sessions = {c["date"] for c in CASES if c["category"].startswith("multi_session")}
    assert len(sessions) >= 3                                   # a returning customer on at least three different dates
    assert any("past_event" in c for c in categories) and any("changed" in c for c in categories) and any("forget" in c for c in categories)


def test_every_multi_step_case_has_an_expected_end_state():
    for c in select_cases(CASES, "multistep"):
        assert c.get("expected_db"), c["id"]


def test_subsets_used_by_the_suites():
    assert len(select_cases(CASES, "hard")) == 13 and all(c["category"] in HARD_CATEGORIES for c in select_cases(CASES, "hard"))
    assert len(select_cases(CASES, "multistep")) == 5 and len(select_cases(CASES, "all")) == len(CASES)


@pytest.mark.parametrize("case", [c for c in CASES if c.get("expected_db")], ids=lambda c: c["id"])
def test_expected_end_state_matches_the_real_code(case, db_path, tools, memory):
    builders = end_state(tools, memory)
    if case["id"] in NO_CHANGE:
        assert check_expected_db(db_path, case["expected_db"]) == []             # holds on a fresh database
        return
    assert case["id"] in builders, "add an end-state builder for %s" % case["id"]
    assert check_expected_db(db_path, case["expected_db"]) != []                 # not already true, so the check means something
    builders[case["id"]]()
    assert check_expected_db(db_path, case["expected_db"]) == []
