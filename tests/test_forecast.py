"""Progress Forecaster, rules F1-F8 (config/agents.yaml). Offline: cached extractor answers."""
import copy

import pytest

from app import data, pipeline, state
from app.agents import forecast
from app.agents.forecast import shift_working_days
from datetime import date


def run(cid, as_of=None, st=None):
    return pipeline.run_case(cid, as_of, st or state.load())


def ms(c):
    return {m["id"]: m for m in c["milestones"]}


def rules_with(**forecast_overrides):
    r = copy.deepcopy(data.rules())
    r["forecast"].update(forecast_overrides)
    return r


def fact(src, ftype, subject, value, d="2026-10-13", quote="q"):
    return dict(fact_id=f"F-{src}-{subject}", source_id=src, type=ftype, subject=subject, value=value, quote=quote, date=d)


EV = [dict(evidence_id="TR-X", type="tracker", from_role="Tracker", date="2026-10-01", text="t"),
      dict(evidence_id="EV-A", type="email", from_role="Technical Lead", date="2026-10-13", text="a"),
      dict(evidence_id="EV-E", type="check_in", from_role="Employee", date="2026-10-13", text="e")]
CASE = dict(case_id="ONB-900", employee="Test Person", start_date="2026-10-01", movement="New Hire",
            project="Orion", manager="Jon Vale")


def fc(facts, flags=(), validations=(), adjustments=(), as_of="2026-10-14", rules=None, case=CASE):
    return forecast.forecast(case, EV, list(facts), list(flags), list(validations), list(adjustments),
                             as_of, rules or data.rules())


# ---------- F1 receipts, no implied milestones ----------

def test_f1_eva_access_has_no_evidence_and_nothing_is_implied():
    m = ms(run("ONB-005"))
    assert m["M3"]["status"] == "reached" and m["M3"]["source_ids"] == ["EV-003"]
    assert m["M1"]["status"] == "no_evidence" and m["M1"]["reached_date"] is None and not m["M1"]["source_ids"]
    assert m["M2"]["status"] == "no_evidence", "a later milestone never implies an earlier one"
    assert run("ONB-005")["progress"] == {"reached": 1, "total": 5}


def test_f1_fact_without_quote_does_not_reach_a_milestone():
    out = fc([fact("EV-A", "kt_progress", "Standard requests", "supported execution", quote="")])
    assert {m["id"]: m["status"] for m in out["milestones"]}["M3"] != "reached"


def test_f1_not_yet_due_is_pending():
    m = {x["id"]: x for x in fc([])["milestones"]}
    assert m["M1"]["status"] == "no_evidence"          # due 05 Oct, as of 14 Oct
    assert m["M5"]["status"] == "pending"


# ---------- F2 access and technical-owner validation ----------

def test_f2_access_needs_every_system_usable():
    part = fc([fact("EV-A", "access_state", "VPN", "usable"), fact("EV-A", "access_state", "Portal", "approved")])
    full = fc([fact("EV-A", "access_state", "VPN", "usable"), fact("EV-A", "access_state", "Portal", "usable")])
    assert part["milestones"][0]["status"] == "no_evidence"
    assert full["milestones"][0]["status"] == "reached"


def test_f2_technical_lead_claim_alone_does_not_reach_m5():
    assert ms(run("ONB-005"))["M5"]["status"] != "reached"


def test_f2_recorded_validation_reaches_m5_with_its_receipt():
    st = state.load()
    st["validations"]["ONB-005"] = [dict(level="Ready with Support", source_id="EV-003", note=None, at="x", by="Business Owner")]
    c = run("ONB-005", st=st)
    m5 = ms(c)["M5"]
    assert m5["status"] == "reached" and m5["source_ids"] == ["EV-003"] and m5["level"] == "Ready with Support"
    assert m5["quote"] in next(e["text"] for e in c["evidence"] if e["evidence_id"] == "EV-003")
    assert c["readiness"]["tl_decision"]["state"] == "confirmed"


# ---------- F3 target date and plan ----------

def test_f3_plan_by_movement():
    assert run("ONB-005")["plan_working_days"] == 60          # New Hire: default
    assert run("ONB-002")["plan_working_days"] == 40          # Reallocation
    assert run("ONB-002")["target_date"] == shift_working_days(date(2026, 10, 7), 40).isoformat()


def test_f3_project_and_role_overrides_most_specific_wins():
    r = rules_with(plan_overrides=[dict(project="Orion", working_days=30), dict(role="Analyst", working_days=50),
                                   dict(project="Orion", role="Analyst", working_days=20)])
    assert forecast.plan_for(CASE, [], r) == (30, "plan for Orion")
    assert forecast.plan_for(CASE, [fact("EV-A", "role_info", "Role", "analyst")], r)[0] == 20
    assert forecast.plan_for({**CASE, "project": "Vega"}, [fact("EV-A", "role_info", "Role", "Analyst")], r)[0] == 50


def test_f3_user_adjustment_wins_then_recorded_date():
    recorded = fc([fact("EV-A", "readiness_date", "Final readiness", "2026-12-01")])
    assert recorded["target_date"] == "2026-12-01" and recorded["target_source"] == "evidence"
    adjusted = fc([fact("EV-A", "readiness_date", "Final readiness", "2026-12-01")],
                  adjustments=[dict(new_date="2026-12-18", reason="r")])
    assert adjusted["target_date"] == "2026-12-18" and adjusted["target_source"] == "adjusted"
    assert fc([])["target_source"] == "default"


# ---------- F4 expected dates ----------

def test_f4_expected_dates_from_start_and_plan():
    m = ms(run("ONB-002"))                                   # start Wed 07 Oct, plan 40
    assert m["M1"]["expected_date"] == "2026-10-09"
    assert m["M3"]["expected_date"] == shift_working_days(date(2026, 10, 7), 16).isoformat()
    assert m["M5"]["expected_date"] == run("ONB-002")["target_date"]


# ---------- F5, F6 pace ----------

def test_f6_leo_blocked_is_clearly_behind_and_projection_moves():
    c = run("ONB-002")
    assert (c["pace"], c["pace_severity"], c["pace_days"]) == ("behind", "clearly", 3)
    assert c["projected_ready_date"] == shift_working_days(date.fromisoformat(c["target_date"]), 3).isoformat()


def test_f6_owen_self_reported_is_capped_at_on_track():
    c = run("ONB-010")
    assert c["pace"] == "on_track" and c["pace_self_reported"] is True
    assert ms(c)["M3"]["self_reported"] and ms(c)["M3"]["status"] == "reached"
    assert c["projected_ready_date"] == c["target_date"]
    assert any("Self-reported" in r["text"] for r in c["reasons"])


def test_f6_same_progress_from_technical_lead_is_ahead():
    tl = fc([fact("EV-A", "kt_progress", "Standard requests", "supported execution")])
    emp = fc([fact("EV-E", "kt_progress", "Standard requests", "supported execution")])
    assert tl["pace"] == "ahead" and not tl["pace_self_reported"]
    assert emp["pace"] == "on_track" and emp["pace_self_reported"]


def test_f6_eva_ahead_from_technical_lead_evidence():
    c = run("ONB-005")
    assert c["pace"] == "ahead" and c["pace_days"] == 8 and not c["pace_self_reported"]
    assert c["projected_ready_date"] < c["target_date"]


@pytest.mark.parametrize("cid", ["ONB-007", "ONB-009", "ONB-003", "ONB-001", "ONB-004", "ONB-008"])
def test_f6_cant_tell_when_stale_project_missing_or_tracker_only(cid):
    c = run(cid)
    assert c["pace"] == "cant_tell" and c["projected_ready_date"] is None and c["reasons"]


def test_f6_slightly_vs_clearly_behind():
    # nothing reached: next milestone M1 due 05 Oct (start 01 Oct + 2 working days)
    slight = fc([], as_of="2026-10-09")                      # 4 working days late
    clear = fc([], as_of="2026-10-14")                       # 7 working days late
    assert (slight["pace"], slight["pace_severity"]) == ("behind", "slightly")
    assert (clear["pace"], clear["pace_severity"]) == ("behind", "clearly")
    assert fc([], as_of="2026-10-06")["pace"] == "on_track"  # 1 day late is within the tolerance


def test_f5_as_of_moves_pace():
    c = run("ONB-002", "2026-10-20")
    assert c["as_of"] == "2026-10-20" and c["pace_days"] == 7


def test_f6_later_as_of_without_news_becomes_stale():
    c = run("ONB-002", "2026-10-26")                         # 12 days after the last message
    assert "STALE" in {f["type"] for f in c["flags"]} and c["pace"] == "cant_tell"


# ---------- F7 reasons ----------

@pytest.mark.parametrize("cid", [f"ONB-{i:03d}" for i in range(1, 11)])
def test_f7_every_flag_is_a_reason(cid):
    c = run(cid)
    assert {f["flag_id"] for f in c["flags"]} <= {r.get("flag_id") for r in c["reasons"]}


# ---------- F8 suggestion is never applied ----------

def test_f8_suggestion_is_proposed_and_target_unchanged():
    c = run("ONB-002")
    s = c["suggested_adjustment"]
    assert s["state"] == "proposed" and s["new_date"] == c["projected_ready_date"] and s["reason"]
    assert c["target_source"] == "default" and c["target_date"] != s["new_date"]


def test_f8_accepting_the_suggestion_rebaselines_the_plan():
    suggested = run("ONB-002")["suggested_adjustment"]["new_date"]
    st = state.load()
    st["targets"]["ONB-002"] = [dict(new_date=suggested, reason="Access delay accepted")]
    c = run("ONB-002", st=st)
    assert c["target_date"] == suggested and c["target_source"] == "adjusted"
    assert c["suggested_adjustment"] is None and c["projected_ready_date"] == suggested
    assert ms(c)["M1"]["expected_date"] == "2026-10-14", "expected dates move with the target (3 working days)"
    assert c["pace"] == "behind" and c["pace_days"] == 0, "still blocked, but no longer late against the new plan"


def test_f2_validation_below_ready_marks_m5_but_does_not_drive_pace():
    st = state.load()
    st["validations"]["ONB-005"] = [dict(level="Partially Ready", source_id="EV-003", note=None, at="x", by="Business Owner")]
    c = run("ONB-005", st=st)
    assert ms(c)["M5"]["status"] == "reached" and not c["ready_validated"]
    plain = run("ONB-005")
    assert (c["pace"], c["pace_days"], c["projected_ready_date"]) == (plain["pace"], plain["pace_days"], plain["projected_ready_date"])


def test_f2_validation_at_a_ready_level_ends_the_forecast():
    st = state.load()
    st["validations"]["ONB-005"] = [dict(level="Ready with Support", source_id="EV-003", note=None, at="x", by="Business Owner")]
    c = run("ONB-005", st=st)
    assert c["ready_validated"] and c["projected_ready_date"] == "2026-10-13"
    assert any(r["text"].startswith("Readiness validated: Ready with Support") for r in c["reasons"])


def test_f3_target_reason_is_exposed():
    st = state.load()
    st["targets"]["ONB-002"] = [dict(new_date="2026-12-18", reason="Access delay accepted")]
    assert run("ONB-002", st=st)["target_reason"] == "Access delay accepted"
