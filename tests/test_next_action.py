"""Next-Action Planner (rules P1-P3). Offline: facts from the seeded extractor cache (LLM_PROVIDER=mock)."""
import json
from datetime import date
from pathlib import Path

import pytest

from app import data
from app.agents.extractor import extract
from app.agents.next_action import add_working_days, propose
from app.agents.readiness import assess
from app.agents.validator import validate

ROOT = Path(__file__).resolve().parent.parent
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text())["GET /api/cases/{id}"]
CASES = [f"ONB-{i:03d}" for i in range(1, 11)]

# Documented differences from data/mock_api.json (see the planner report / AGENT_SPEC):
# P3 is applied strictly (high -> 1 working day, else 2); the mock does not always follow it.
DUE_DIFFERS = {
    "ONB-002": "mock gives 2 days to BLOCKED (high) flags; P3 says 1",
    "ONB-003": "our V1 'project missing' flag is high (validator), the mock's is medium",
    "ONB-004": "mock gives 1 day to a medium flag (no manager); P3 says 2",
}


def inputs(cid, monkeypatch, extra=()):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    case = data.tracker()[cid]
    ev = data.evidence_for(cid) + list(extra)
    facts = [f for e in ev if e["type"] != "tracker" for f in extract(e)]
    flags, _ = validate(case, ev, facts, data.rules())
    return case, flags, assess(facts, flags, ev, data.rules()), ev, facts


def run(cid, monkeypatch):
    case, flags, readiness, ev, facts = inputs(cid, monkeypatch)
    return propose(case, flags, readiness, data.rules(), ev, facts)


def types(cid, monkeypatch, action):
    _, flags, *_ = inputs(cid, monkeypatch)
    return sorted(f["type"] for f in flags if f["flag_id"] in action["flag_ids"])


# --- P1 grouping -------------------------------------------------------------------------------

def test_p1_leo_one_action_per_blocked_system(monkeypatch):
    acts = run("ONB-002", monkeypatch)
    assert [a["kind"] for a in acts] == ["chase_blocker_owner"] * 2
    assert ["Orion" in acts[0]["action"], "Helix" in acts[1]["action"]] == [True, True]
    assert "FL-002-3" in acts[0]["flag_ids"]  # V4 (no owner) joins the action with the unknown owner


def test_p1_same_system_blocked_twice_gives_one_action(monkeypatch):
    case, flags, readiness, ev, facts = inputs("ONB-002", monkeypatch)
    dup = {**flags[1], "flag_id": "FL-002-9"}
    acts = propose(case, flags + [dup], readiness, data.rules(), ev, facts)
    helix = [a for a in acts if "Helix" in a["action"]]
    assert len(helix) == 1 and {"FL-002-2", "FL-002-9"} <= set(helix[0]["flag_ids"])


def test_p1_lina_unanswered_escalates_to_its_to_role(monkeypatch):
    (a,) = run("ONB-009", monkeypatch)
    assert (a["owner_role"], a["kind"]) == ("Technical Manager", "escalate_request")
    assert types("ONB-009", monkeypatch, a) == ["MISSING", "MISSING", "UNANSWERED"]  # asked-for items grouped


def test_p1_eva_conflict_informs_lower_authority(monkeypatch):
    a = run("ONB-005", monkeypatch)[0]
    assert (a["kind"], a["owner_role"], a["owner_name"]) == ("align_with_authority", "Line Manager", "Luca Gray")
    assert types("ONB-005", monkeypatch, a) == ["CONFLICT"]


def test_p1_eva_pending_readiness_asks_technical_lead(monkeypatch):
    a = run("ONB-005", monkeypatch)[1]
    assert (a["kind"], a["owner_role"]) == ("confirm_readiness", "Technical Lead")
    assert a["flag_ids"] == ["FL-005-2"]  # V10: no readiness date


def test_p1_owen_no_technical_lead_in_evidence_asks_manager_to_name_one(monkeypatch):
    (a,) = run("ONB-010", monkeypatch)
    assert (a["kind"], a["owner_role"], a["owner_name"]) == ("confirm_readiness", "Line Manager", "Alex North")


def test_p1_readiness_without_any_flag_makes_no_card(monkeypatch):
    case, _, readiness, ev, facts = inputs("ONB-005", monkeypatch)
    assert propose(case, [], {**readiness, "flag_ids": []}, data.rules(), ev, facts) == []


def test_p1_remaining_flags_one_request_to_line_manager(monkeypatch):
    (a,) = run("ONB-007", monkeypatch)  # STALE + MISSING
    assert (a["kind"], a["owner_name"]) == ("request_update", "Rita Cole")
    assert types("ONB-007", monkeypatch, a) == ["MISSING", "STALE"]


def test_no_flags_no_actions(monkeypatch):
    case, _, _, ev, facts = inputs("ONB-001", monkeypatch)
    assert propose(case, [], None, data.rules(), ev, facts) == []


# --- P2 owner fallback -------------------------------------------------------------------------

def test_p2_aron_without_manager_goes_to_pmo(monkeypatch):
    (a,) = run("ONB-004", monkeypatch)
    assert (a["owner_role"], a["owner_name"]) == ("PMO Coordinator", None)


def test_p2_leo_unnamed_approver_goes_to_pmo_named_reporter_keeps_it(monkeypatch):
    orion, helix = run("ONB-002", monkeypatch)
    assert orion["owner_role"] == "PMO Coordinator"  # "awaiting application-owner approval": approver unknown
    assert helix["owner_role"] == "Access Support"   # the provisioning team reported the delay


# --- P3 due dates ------------------------------------------------------------------------------

def test_p3_add_working_days_skips_weekends():
    assert add_working_days(date(2026, 10, 14), 1) == date(2026, 10, 15)  # Wed -> Thu
    assert add_working_days(date(2026, 10, 16), 1) == date(2026, 10, 19)  # Fri -> Mon
    assert add_working_days(date(2026, 10, 15), 2) == date(2026, 10, 19)  # Thu -> Mon
    assert add_working_days(date(2026, 10, 17), 1) == date(2026, 10, 19)  # Sat -> Mon


def test_p3_high_is_one_working_day_else_two(monkeypatch):
    assert run("ONB-008", monkeypatch)[0]["due_date"] == "2026-10-15"  # V8 high
    assert run("ONB-006", monkeypatch)[0]["due_date"] == "2026-10-16"  # V12 low


def test_p3_counts_from_newer_evidence_date(monkeypatch):
    ev = data.new_evidence("ONB-008", "Theo update.", "Line Manager", "2026-10-16")  # a Friday
    case, flags, readiness, evs, facts = inputs("ONB-008", monkeypatch)
    acts = propose(case, flags, readiness, data.rules(), evs + [ev], facts)
    assert acts[0]["due_date"] == "2026-10-19"


# --- invariants and reference data -------------------------------------------------------------

@pytest.mark.parametrize("cid", CASES)
def test_invariants(cid, monkeypatch):
    case, flags, *_ = inputs(cid, monkeypatch)
    acts = run(cid, monkeypatch)
    ids = {f["flag_id"] for f in flags}
    assert [a["action_id"] for a in acts] == [f"AC-{cid[-3:]}-{n}" for n in range(1, len(acts) + 1)]
    for a in acts:
        assert a["state"] == "proposed" and a["owner_role"] and a["action"] and a["reason"] and a["draft_text"]
        assert a["flag_ids"] and set(a["flag_ids"]) <= ids
        assert date.fromisoformat(a["due_date"]).weekday() < 5
        if a["owner_role"] == "Line Manager":
            assert a["owner_name"] == case["manager"]
    assert ids == {i for a in acts for i in a["flag_ids"]}  # every flag is covered
    assert run(cid, monkeypatch) == acts                    # stable across runs


@pytest.mark.parametrize("cid", CASES)
def test_matches_mock_actions(cid, monkeypatch):
    acts, mock = run(cid, monkeypatch), MOCK[cid]["actions"]
    mock_types = {f["flag_id"]: f["type"] for f in MOCK[cid]["flags"]}
    assert [a["action_id"] for a in acts] == [m["action_id"] for m in mock]
    assert [(a["owner_role"], a["owner_name"]) for a in acts] == [(m["owner_role"], m["owner_name"]) for m in mock]
    assert [set(types(cid, monkeypatch, a)) for a in acts] == [{mock_types[i] for i in m["flag_ids"]} for m in mock]
    if cid not in DUE_DIFFERS:
        assert [a["due_date"] for a in acts] == [m["due_date"] for m in mock]
