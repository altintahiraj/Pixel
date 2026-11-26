"""Readiness Assessor (rules R1-R4). Offline: facts come from the seeded extractor cache (LLM_PROVIDER=mock)."""
import json
from pathlib import Path

import pytest

from app import data
from app.agents.extractor import extract
from app.agents.readiness import assess
from app.agents.validator import validate

ROOT = Path(__file__).resolve().parent.parent
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text())["GET /api/cases/{id}"]
CASES = [f"ONB-{i:03d}" for i in range(1, 11)]


def run(cid, monkeypatch, facts=None):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    ev = data.evidence_for(cid)
    if facts is None:
        facts = [f for e in ev if e["type"] != "tracker" for f in extract(e)]
    flags, _ = validate(data.tracker()[cid], ev, facts, data.rules())
    return assess(facts, flags, ev, data.rules())


def fact(fid, src, ftype, subject, value):
    return dict(fact_id=fid, source_id=src, type=ftype, subject=subject, value=value, quote="x", date="2026-10-13")


def test_r1_eva_technical_lead_wins_over_line_manager(monkeypatch):
    r = run("ONB-005", monkeypatch)
    assert r["suggested_level"] == "Ready with Support" and r["authority"] == "Technical Lead"
    assert r["source_ids"] == ["EV-003"] and r["rule"] == "R1"
    assert r["flag_ids"], "the CONFLICT flag is referenced"


def test_r1_ranking_when_both_claims_are_levels(monkeypatch):
    facts = [fact("F-1", "EV-004", "readiness_claim", "Readiness (Line Manager)", "Ready"),
             fact("F-2", "EV-003", "readiness_claim", "Readiness (Technical Lead)", "Partially Ready")]
    r = run("ONB-005", monkeypatch, facts)
    assert r["suggested_level"] == "Partially Ready" and r["authority"] == "Technical Lead"


def test_r1_lower_authority_claim_used_when_alone(monkeypatch):
    facts = [fact("F-1", "EV-004", "readiness_claim", "Readiness (Line Manager)", "Supported")]
    r = run("ONB-005", monkeypatch, facts)
    assert r["suggested_level"] == "Supported" and r["authority"] == "Line Manager"


@pytest.mark.parametrize("level", ["Ready", "Ready with Support"])
def test_r5_line_manager_can_never_reach_a_ready_level(monkeypatch, level):
    facts = [fact("F-1", "EV-004", "readiness_claim", "Readiness (Line Manager)", level)]
    r = run("ONB-005", monkeypatch, facts)
    assert r["suggested_level"] == "Partially Ready" and r["authority"] == "Line Manager"
    assert "capped" in r["basis"]


def test_r5_employee_independent_only_is_capped(monkeypatch):
    facts = [fact("F-1", "EV-006", "kt_progress", "Daily standard activities", "independent")]
    r = run("ONB-010", monkeypatch, facts)
    assert r["suggested_level"] == "Partially Ready" and r["self_reported"]


@pytest.mark.parametrize("level", ["Ready", "Ready with Support"])
def test_r5_technical_lead_can_suggest_a_ready_level(monkeypatch, level):
    facts = [fact("F-1", "EV-003", "readiness_claim", "Readiness (Technical Lead)", level)]
    assert run("ONB-005", monkeypatch, facts)["suggested_level"] == level


def test_r1_claim_that_is_not_a_level_is_ignored(monkeypatch):
    facts = [fact("F-1", "EV-004", "readiness_claim", "Readiness (Line Manager)", "Closed / independent")]
    assert run("ONB-005", monkeypatch, facts) is None


def test_r2_owen_partially_ready_self_reported(monkeypatch):
    r = run("ONB-010", monkeypatch)
    assert r["suggested_level"] == "Partially Ready" and r["authority"] == "Employee"
    assert r["rule"] == "R2" and r["self_reported"] and r["source_ids"] == ["EV-006"]


def test_r2_does_not_fire_without_independent_part(monkeypatch):
    facts = [fact("F-1", "EV-006", "kt_progress", "Exceptions", "supported")]
    assert run("ONB-010", monkeypatch, facts)["suggested_level"] != "Partially Ready"


def test_r3_iris_shadowing_only_gives_no_suggestion(monkeypatch):
    assert run("ONB-007", monkeypatch) is None


def test_r3_training_counts_give_no_suggestion(monkeypatch):
    facts = [fact("F-1", "EV-003", "kt_progress", "Training topics", "done"),
             fact("F-2", "EV-003", "kt_progress", "Remaining KT", "open")]
    assert run("ONB-005", monkeypatch, facts) is None


@pytest.mark.parametrize("cid", CASES)
def test_r4_readiness_matches_mock_and_stays_pending(cid, monkeypatch):
    r, expected = run(cid, monkeypatch), MOCK[cid]["readiness"]
    if expected is None:
        assert r is None
        return
    assert r["suggested_level"] == expected["suggested_level"]
    assert r["source_ids"] == expected["source_ids"]
    assert set(expected) <= set(r) and set(expected["tl_decision"]) <= set(r["tl_decision"])
    assert r["tl_decision"]["state"] == "pending" and r["tl_decision"]["level"] is None
