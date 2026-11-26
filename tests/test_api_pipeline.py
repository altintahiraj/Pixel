"""Live pipeline through the API (DATA_SOURCE=pipeline): forecast fields, target, validation, decisions."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
DEMO = dict(text="Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.",
            from_role="Access Support", date="2026-10-15")
FORECAST_FIELDS = {"as_of", "target_date", "target_source", "progress", "pace", "pace_days", "pace_severity",
                   "pace_self_reported", "projected_ready_date", "suggested_adjustment"}


def case(cid, **params):
    r = client.get(f"/api/cases/{cid}", params=params)
    assert r.status_code == 200
    return r.json()


def test_summary_and_case_include_forecast_fields():
    rows = client.get("/api/cases").json()
    assert len(rows) == 10 and all(FORECAST_FIELDS <= set(r) for r in rows)
    c = case("ONB-002")
    assert FORECAST_FIELDS | {"milestones", "reasons", "trace"} <= set(c)
    assert {m["status"] for m in c["milestones"]} <= {"reached", "no_evidence", "pending"}


def test_as_of_parameter():
    rows = {r["case_id"]: r for r in client.get("/api/cases", params={"as_of": "2026-10-20"}).json()}
    assert rows["ONB-002"]["as_of"] == "2026-10-20" and rows["ONB-002"]["pace_days"] == 7
    assert client.get("/api/cases", params={"as_of": "26/10/2026"}).status_code == 400


def test_trace_lists_every_agent_with_skills():
    trace = case("ONB-005")["trace"]
    assert [t["agent"] for t in trace] == ["extractor", "validator", "readiness", "reconciler", "forecaster",
                                           "planner", "writer", "curator"]
    assert all(t["skills"] and t["summary"] for t in trace)


# ---------- target ----------

def test_target_needs_a_reason_and_a_valid_date():
    assert client.post("/api/cases/ONB-002/target", json={"new_date": "2026-12-18"}).status_code == 400
    assert client.post("/api/cases/ONB-002/target", json={"new_date": "2026-12-18", "reason": "  "}).status_code == 400
    assert client.post("/api/cases/ONB-002/target", json={"new_date": "18 Dec", "reason": "x"}).status_code == 400
    assert client.post("/api/cases/ONB-999/target", json={"new_date": "2026-12-18", "reason": "x"}).status_code == 404


def test_target_is_stored_and_audited():
    r = client.post("/api/cases/ONB-002/target", json={"new_date": "2026-12-18", "reason": "Access delay accepted"})
    assert r.status_code == 200 and r.json()["target_date"] == "2026-12-18"
    c = case("ONB-002")
    assert c["target_source"] == "adjusted" and c["target_date"] == "2026-12-18"
    audit = client.get("/api/cases/ONB-002/audit").json()
    assert audit[-1]["event"] == "target_adjusted" and "Access delay accepted" in audit[-1]["detail"]
    assert audit[-1]["actor"] == "Business Owner"


# ---------- technical-owner validation ----------

def test_validation_needs_a_technical_owner_source():
    url = "/api/cases/ONB-005/validation"
    assert client.post(url, json={"level": "Ready"}).status_code == 400                         # no source
    assert client.post(url, json={"level": "Ready", "source_id": "EV-004"}).status_code == 400  # Line Manager
    assert client.post(url, json={"level": "Ready", "source_id": "EV-006"}).status_code == 400  # other case
    assert client.post(url, json={"level": "Done", "source_id": "EV-003"}).status_code == 400   # unknown level
    assert client.post("/api/cases/ONB-010/validation",
                       json={"level": "Ready", "source_id": "EV-006"}).status_code == 400        # self-reported


def test_validation_reaches_final_milestone_and_is_audited():
    before = case("ONB-005")
    assert any(a["kind"] == "confirm_readiness" for a in before["actions"])
    r = client.post("/api/cases/ONB-005/validation",
                    json={"level": "Ready with Support", "source_id": "EV-003", "note": "Confirmed in the weekly KT review"})
    assert r.status_code == 200
    c = r.json()
    m5 = next(m for m in c["milestones"] if m["id"] == "M5")
    assert m5["status"] == "reached" and m5["source_ids"] == ["EV-003"]
    assert c["readiness"]["validated"]["by"] == "Technical Lead"
    assert c["readiness"]["tl_decision"]["state"] == "confirmed"
    ask = [a for a in c["actions"] if a["kind"] == "confirm_readiness"]
    assert ask and all(a["state"] == "proposed" and not a["still_needed"] for a in ask), \
        "nothing left to ask the Technical Lead; the action stays listed as it was"
    assert client.get("/api/cases/ONB-005/audit").json()[-1]["event"] == "validation_recorded"


# ---------- action decisions ----------

def test_action_decision_is_saved_never_sent():
    r = client.post("/api/actions/AC-002-1/decision", json={"decision": "approve", "edited_text": "Hi, edited."})
    assert r.status_code == 200 and r.json()["sent"] is False
    a = next(a for a in case("ONB-002")["actions"] if a["action_id"] == "AC-002-1")
    assert a["state"] == "approved" and a["draft_text"] == "Hi, edited."
    assert next(c for c in client.get("/api/cases").json() if c["case_id"] == "ONB-002")["open_actions"] == 1
    assert client.post("/api/actions/AC-002-1/decision", json={"decision": "send"}).status_code == 400
    assert client.post("/api/actions/AC-002-9/decision", json={"decision": "approve"}).status_code == 404


def test_writer_drafts_use_case_facts_only():
    for a in case("ONB-002")["actions"]:
        assert "Leo Marin" in a["draft_text"] and a["draft_text"].endswith("Thanks")
        assert a["draft_source"] == "template" and a["state"] == "proposed"


# ---------- evidence and the demo flow ----------

def test_demo_email_through_the_api():
    before = case("ONB-002")
    preview = client.post("/api/cases/ONB-002/evidence/preview", json=DEMO).json()
    assert preview["evidence"]["evidence_id"] == "EV-009" and preview["facts"]
    assert case("ONB-002")["evidence"] == before["evidence"], "preview saves nothing"
    after = client.post("/api/cases/ONB-002/evidence", json=DEMO).json()
    access = {a["system"]: a["state"] for a in after["access"]}
    assert access["Orion Portal"] == "usable" and access["Nova VPN"] == "usable"
    assert [f["reason"].split(" not")[0] for f in after["flags"] if f["type"] == "BLOCKED"] == ["Helix Service Desk"]
    assert "access.Orion Portal" in after["changed"]
    assert after["as_of"] == "2026-10-15" and after["pace"] == "behind"
    assert client.get("/api/cases/ONB-002/audit").json()[-1]["event"] == "evidence_added"


def test_second_added_evidence_gets_a_new_id():
    client.post("/api/cases/ONB-002/evidence", json=DEMO)
    r = client.post("/api/cases/ONB-007/evidence/preview",
                    json=dict(text="Iris now has project access.", from_role="Line Manager", date="2026-10-14"))
    assert r.json()["evidence"]["evidence_id"] == "EV-010"


# ---------- registry and knowledge ----------

def test_agents_registry_served():
    ids = [a["id"] for a in client.get("/api/agents").json()["agents"]]
    assert "forecaster" in ids and "writer" in ids and "curator" in ids


def test_knowledge_index_keeps_folder_reference_only():
    idx = client.get("/api/knowledge").json()
    atlas = next(k for k in idx if k["path"] == "/Team/Operations/Onboarding")
    assert atlas["note"].startswith("Project-owned") and atlas["case_ids"] == ["ONB-006"]


def test_registry_matches_the_code():
    """config/agents.yaml lists the agents in the order the orchestrator runs them, with defined skills."""
    reg = client.get("/api/agents").json()
    agents = [a for a in reg["agents"] if a["id"] != "orchestrator" and a.get("pipeline", True)]
    trace = case("ONB-002")["trace"]
    assert [a["id"] for a in agents] == [t["agent"] for t in trace]
    assert all(t["skills"] == a["skills"] for a, t in zip(agents, trace))
    assert {s for a in reg["agents"] for s in a["skills"]} <= set(reg["skills"])
    kinds = {a["id"]: a["kind"] for a in reg["agents"]}
    assert kinds["extractor"] == "llm" and kinds["reconciler"] == "hybrid" and kinds["brief"] == "llm"
    assert all(k == "rules" for i, k in kinds.items() if i not in ("extractor", "reconciler", "brief"))
