"""One test per data trap. API and data tests run now; agent tests are skipped until the agents exist."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text())
AGENTS_READY = True  # the live pipeline is implemented (DATA_SOURCE=pipeline in tests/conftest.py)
needs_agents = pytest.mark.skipif(not AGENTS_READY, reason="agents not implemented yet")


def case(cid):
    return client.get(f"/api/cases/{cid}").json()


def flag_types(c):
    return [f["type"] for f in c["flags"]]


# ---------- runs now: API contract and receipts ----------

def test_portfolio_lists_all_cases():
    assert len(client.get("/api/cases").json()) == 10


def test_every_quote_appears_in_its_source():
    for c in MOCK["GET /api/cases/{id}"].values():
        texts = {e["evidence_id"]: e["text"] for e in c["evidence"]}
        for f in c["facts"]:
            assert f["quote"] in texts[f["source_id"]], f["fact_id"]


def test_override_requires_reason():
    r = client.post("/api/cases/ONB-005/readiness", json={"decision": "override", "level": "Ready"})
    assert r.status_code == 400


# ---------- data traps (checked against the live pipeline through the API) ----------

def test_eva_conflict_technical_lead_wins():
    c = case("ONB-005")
    assert "CONFLICT" in flag_types(c)
    assert c["evidence_status"] == "Ready with Support"


def test_leo_blocked_on_access():
    c = case("ONB-002")
    states = {a["system"]: a["state"] for a in c["access"]}
    assert c["evidence_status"] == "Blocked"
    assert states["Nova VPN"] == "usable" and states["Orion Portal"] != "usable"


def test_iris_stale_cannot_be_judged():
    c = case("ONB-007")
    assert "STALE" in flag_types(c) and c["evidence_status"] == "Can't judge yet"


def test_lina_missing_and_unanswered():
    assert {"MISSING", "UNANSWERED"} <= set(flag_types(case("ONB-009")))


def test_theo_blocked_without_reason():
    assert "MISSING" in flag_types(case("ONB-008"))


def test_owen_needs_review_date():
    assert any("review" in a["action"].lower() for a in case("ONB-010")["actions"])


def test_atlas_docs_reference_only():
    links = case("ONB-006")["doc_links"]
    assert links and links[0]["path"] == "/Team/Operations/Onboarding"


# ---------- agent tests ----------

@needs_agents
@pytest.mark.parametrize("cid", [f"ONB-{i:03d}" for i in range(1, 11)])
def test_pipeline_matches_mock_for_all_cases(cid):
    from app import pipeline
    expected = MOCK["GET /api/cases/{id}"][cid]
    got = pipeline.run_case(cid)
    assert (got["evidence_status"], got["confidence"]) == (expected["evidence_status"], expected["confidence"])
    assert {f["type"] for f in got["flags"]} == {f["type"] for f in expected["flags"]}


# ---------- Validator (rules only): runs now, using the cached facts as input ----------

@pytest.mark.parametrize("cid", [f"ONB-{i:03d}" for i in range(1, 11)])
def test_validator_flags_match_expected(cid):
    from app import data
    from app.agents.validator import validate
    expected = MOCK["GET /api/cases/{id}"][cid]
    flags, checklist = validate(data.tracker()[cid], data.evidence_for(cid), expected["facts"], data.rules())
    assert {f["type"] for f in flags} == {f["type"] for f in expected["flags"]}
    assert len(checklist) == 11
    assert all(f["source_ids"] for f in flags), "every flag needs a receipt"


# ---------- Evidence Extractor (AI): LLM replaced by a fake so tests never need the network ----------

def _fake_llm(monkeypatch, facts):
    from app import llm
    monkeypatch.setattr(llm, "complete_json", lambda prompt: {"facts": facts})


LEO_EV = {"evidence_id": "EV-002", "type": "email", "from_role": "Access Support", "to_role": "Project Manager",
          "date": "2026-10-14", "subject": "Delayed account",
          "text": "Nova VPN is active. Orion Portal is still awaiting application-owner approval. "
                  "Helix Service Desk has not yet been provisioned."}


def test_extractor_rejects_invented_quote(monkeypatch):
    from app.agents.extractor import extract_with_report
    _fake_llm(monkeypatch, [
        {"type": "access_state", "subject": "Nova VPN", "value": "usable", "quote": "Nova VPN is active."},
        {"type": "access_state", "subject": "Helix", "value": "usable", "quote": "Helix is ready to use."},
    ])
    r = extract_with_report(LEO_EV)
    assert [f["subject"] for f in r["facts"]] == ["Nova VPN"]
    assert r["rejected_facts"][0]["reason"] == "quote not found in source"


def test_extractor_rejects_unknown_type_and_value(monkeypatch):
    from app.agents.extractor import extract_with_report
    _fake_llm(monkeypatch, [
        {"type": "salary", "subject": "x", "value": "y", "quote": "Nova VPN is active."},
        {"type": "access_state", "subject": "Nova VPN", "value": "great", "quote": "Nova VPN is active."},
    ])
    r = extract_with_report(LEO_EV)
    assert r["facts"] == [] and len(r["rejected_facts"]) == 2


def test_extractor_never_sends_tracker_rows(monkeypatch):
    from app.agents.extractor import extract_with_report
    _fake_llm(monkeypatch, [{"type": "blocker", "subject": "x", "value": "y", "quote": "x"}])
    assert extract_with_report({"evidence_id": "TR-001", "type": "tracker", "text": "x"})["facts"] == []


def test_extractor_cached_answers_work_offline(monkeypatch):
    from app import data
    from app.agents.extractor import extract
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    leo = [e for e in data.evidence_for("ONB-002") if e["evidence_id"] == "EV-002"][0]
    assert {f["subject"] for f in extract(leo)} == {"Nova VPN", "Orion Portal", "Helix Service Desk"}


def test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked(monkeypatch):
    """CLAUDE.md demo: only the latest access_state per system counts; older ones raise no flags."""
    from app import data
    from app.agents.extractor import extract
    from app.agents.validator import current_facts, validate
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    cid = "ONB-002"
    demo = data.new_evidence(cid, "Orion Portal access approved. Leo logged in successfully today. "
                                  "Helix still pending, ticket HX-221.", "Access Support", "2026-10-15")
    ev = data.evidence_for(cid) + [demo]
    facts = [f for e in ev if e["type"] != "tracker" for f in extract(e)]
    assert any(f["source_id"] == demo["evidence_id"] for f in facts), "demo email must be extracted"

    access = {f["subject"]: f["value"] for f in current_facts(facts, ev) if f["type"] == "access_state"}
    assert access["Orion Portal"] == "usable"
    assert access["Nova VPN"] == "usable"

    flags, _ = validate(data.tracker()[cid], ev, facts, data.rules())
    blocked = [f for f in flags if f["type"] == "BLOCKED"]
    assert len(blocked) == 1 and blocked[0]["reason"].startswith("Helix Service Desk")
    assert blocked[0]["source_ids"] == [demo["evidence_id"]]
    assert not any("Orion" in f["reason"] for f in flags)
    assert len(facts) > len(current_facts(facts, ev)), "older facts are kept as history, not deleted"
