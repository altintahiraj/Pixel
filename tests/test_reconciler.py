"""Status Reconciler (rules S1-S4). Offline: facts from the seeded extractor cache (LLM_PROVIDER=mock)."""
import json
from pathlib import Path

import pytest

from app import data, llm
from app.agents.extractor import extract
from app.agents.readiness import assess
from app.agents.reconciler import reconcile
from app.agents.validator import validate

ROOT = Path(__file__).resolve().parent.parent
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text())["GET /api/cases/{id}"]
CASES = [f"ONB-{i:03d}" for i in range(1, 11)]


def inputs(cid, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    ev = data.evidence_for(cid)
    facts = [f for e in ev if e["type"] != "tracker" for f in extract(e)]
    flags, _ = validate(data.tracker()[cid], ev, facts, data.rules())
    return data.tracker()[cid], flags, assess(facts, flags, ev, data.rules())


def run(cid, monkeypatch):
    return reconcile(*inputs(cid, monkeypatch), data.rules())


def flag(ftype, rule, src="EV-002"):
    return dict(flag_id="FL-X-1", type=ftype, severity="high", reason=f"{ftype} reason", source_ids=[src], rule=rule)


@pytest.mark.parametrize("cid", CASES)
def test_status_and_confidence_match_mock(cid, monkeypatch):
    r = run(cid, monkeypatch)
    assert (r["evidence_status"], r["confidence"]) == (MOCK[cid]["evidence_status"], MOCK[cid]["confidence"])
    assert r["status_explanation"].strip()


def test_s1_leo_blocked_access_from_evidence_is_high(monkeypatch):
    r = run("ONB-002", monkeypatch)
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Blocked", "high", "S1")


def test_s1_theo_tracker_only_blocked_is_low(monkeypatch):
    r = run("ONB-008", monkeypatch)
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Blocked", "low", "S1")


def test_s1_wins_over_s2(monkeypatch):
    case = data.tracker()["ONB-003"]  # project missing
    r = reconcile(case, [flag("BLOCKED", "V3"), flag("STALE", "V2", "TR-003")], None, data.rules())
    assert r["evidence_status"] == "Blocked" and r["confidence"] == "high"


def test_s2_iris_stale_is_low(monkeypatch):
    r = run("ONB-007", monkeypatch)
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Can't judge yet", "low", "S2")


def test_s2_project_missing_or_unanswered_is_low(monkeypatch):
    assert run("ONB-003", monkeypatch)["confidence"] == "low"   # project missing + stale
    assert run("ONB-009", monkeypatch)["confidence"] == "low"   # project missing + unanswered


def test_s2_manager_missing_or_missed_start_is_medium(monkeypatch):
    for cid in ("ONB-004", "ONB-006"):  # V1 manager blank; V12 missed start
        r = run(cid, monkeypatch)
        assert (r["evidence_status"], r["confidence"]) == ("Can't judge yet", "medium")


def test_s2_does_not_fire_on_other_missing_flags(monkeypatch):
    case = data.tracker()["ONB-001"]
    r = reconcile(case, [flag("MISSING", "V11", "TR-001")], None, data.rules())
    assert r["rule"] == "S3"


def test_s3_eva_conflict_gives_medium(monkeypatch):
    r = run("ONB-005", monkeypatch)
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Ready with Support", "medium", "S3")


def test_s3_owen_self_reported_gives_medium(monkeypatch):
    r = run("ONB-010", monkeypatch)
    assert (r["evidence_status"], r["confidence"]) == ("Partially Ready", "medium")


def test_s3_validated_suggestion_without_conflict_is_high(monkeypatch):
    case, _, readiness = inputs("ONB-005", monkeypatch)
    r = reconcile(case, [], {**readiness, "flag_ids": []}, data.rules())
    assert (r["evidence_status"], r["confidence"]) == ("Ready with Support", "high")


def test_s3_no_readiness_uses_tracker_stage_low(monkeypatch):
    r = run("ONB-001", monkeypatch)
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Shadowing", "low", "S3")


def test_s4_llm_failure_gives_template_from_flag_reasons(monkeypatch):
    def boom(prompt, schema_hint=""):
        raise RuntimeError("offline")
    case, flags, readiness = inputs("ONB-002", monkeypatch)
    monkeypatch.setattr(llm, "complete_json", boom)
    r = reconcile(case, flags, readiness, data.rules())
    assert r["explanation_source"] == "template" and r["status_explanation"].strip()
    assert flags[0]["reason"] in r["status_explanation"]


def test_s4_llm_writes_text_but_cannot_change_status(monkeypatch):
    case, flags, readiness = inputs("ONB-002", monkeypatch)
    monkeypatch.setattr(llm, "complete_json",
                        lambda p, s="": {"explanation": "Leo is blocked.", "evidence_status": "Ready", "confidence": "high"})
    r = reconcile(case, flags, readiness, data.rules())
    assert r["status_explanation"] == "Leo is blocked." and r["explanation_source"] == "llm"
    assert (r["evidence_status"], r["confidence"]) == ("Blocked", "high")


def test_valid_statuses_come_from_rules_and_match_meta():
    from app.agents.reconciler import valid_statuses
    meta = json.loads((ROOT / "data" / "mock_api.json").read_text())["GET /api/meta"]["statuses"]
    assert sorted(valid_statuses(data.rules())) == sorted(meta)


def test_s3_tracker_stage_that_is_not_a_status_cannot_be_judged(monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda p, s="": (_ for _ in ()).throw(RuntimeError("offline")))
    case = {**data.tracker()["ONB-001"], "tracker_status": "On Track"}
    r = reconcile(case, [], None, data.rules())
    assert (r["evidence_status"], r["confidence"], r["rule"]) == ("Can't judge yet", "low", "S3")
    assert "Only the tracker reports 'On Track'" in r["status_explanation"]


def test_s3_valid_tracker_stage_is_unaffected(monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda p, s="": (_ for _ in ()).throw(RuntimeError("offline")))
    r = reconcile(data.tracker()["ONB-001"], [], None, data.rules())  # tracker stage "Shadowing"
    assert (r["evidence_status"], r["confidence"]) == ("Shadowing", "low")
    assert "Only the tracker reports" not in r["status_explanation"]


def test_s3_prompt_tells_llm_only_the_tracker_reports_the_stage(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "complete_json", lambda p, s="": seen.setdefault("p", p) and {"explanation": "x"})
    reconcile({**data.tracker()["ONB-001"], "tracker_status": "On Track"}, [], None, data.rules())
    assert "only the tracker reports 'On Track'" in seen["p"]
