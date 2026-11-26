"""One test per data trap. API and data tests run now; agent tests are skipped until the agents exist."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text())
AGENTS_READY = False  # flip to True when the pipeline is implemented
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


# ---------- data traps (currently checked against mock data; switch to pipeline output later) ----------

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
def test_extractor_rejects_invented_quote():
    from app.agents.extractor import quote_is_valid
    assert not quote_is_valid({"quote": "Helix is ready"}, "Helix Service Desk has not yet been provisioned.")


@needs_agents
def test_pipeline_matches_mock_for_all_cases():
    ...  # TODO: run app.pipeline.run_case on each case and compare status + flag types with mock_api.json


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
