"""SQLite store, synthetic data, the paged case list, stable actions and the validation fixes."""
import json
import time
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app import db, llm, pipeline, synthetic
from app.main import app

client = TestClient(app)
DEMO = dict(text="Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.",
            from_role="Access Support", date="2026-10-15")


def validate_eva():
    r = client.post("/api/cases/ONB-005/validation", json={"level": "Ready with Support", "source_id": "EV-003"})
    assert r.status_code == 200
    return r.json()


def seed(n, seed=7):
    with db.session() as conn:
        synthetic.load(conn, synthetic.generate(n, seed))
        pipeline.refresh_all(conn)


# ---------- fixes ----------

def test_validation_resolves_the_conflict_and_keeps_it():
    c = validate_eva()
    conflict = next(f for f in c["flags"] if f["type"] == "CONFLICT")
    assert conflict["status"] == "resolved"
    assert conflict["resolution"] == "Resolved by technical-owner validation (EV-003)"
    assert c["confidence"] == "high", "a resolved conflict no longer lowers confidence"
    tell = next(a for a in c["actions"] if conflict["flag_id"] in a["flag_ids"])
    assert tell["state"] == "proposed" and tell["still_needed"], "the follow-up stays proposed"
    assert any(r.get("resolved") and "Resolved by" in r["text"] for r in c["reasons"])


def test_validated_level_and_date_are_exposed():
    validate_eva()
    row = next(r for r in client.get("/api/cases").json() if r["case_id"] == "ONB-005")
    assert (row["validated_level"], row["validated_date"], row["ready_validated"]) == ("Ready with Support", "2026-10-13", True)


def test_action_ids_stay_stable_and_decisions_stick():
    before = {a["action_id"]: a["action"] for a in client.get("/api/cases/ONB-005").json()["actions"]}
    assert client.post("/api/actions/AC-005-2/decision", json={"decision": "approve"}).status_code == 200
    c = validate_eva()
    acts = {a["action_id"]: a for a in c["actions"]}
    assert acts["AC-005-2"]["action"] == before["AC-005-2"] and acts["AC-005-2"]["state"] == "approved"
    assert acts["AC-005-2"]["still_needed"] is False, "the readiness request is done, kept as it was"
    assert acts["AC-005-1"]["state"] == "proposed"
    assert all(a not in before for a in acts if acts[a]["still_needed"] and acts[a]["action"] not in before.values())


def test_demo_email_keeps_the_orion_action_as_it_was():
    c = client.post("/api/cases/ONB-002/evidence", json=DEMO).json()
    orion = next(a for a in c["actions"] if "Orion" in a["action"])
    assert orion["action_id"] == "AC-002-1" and orion["state"] == "proposed" and orion["still_needed"] is False
    assert next(r for r in client.get("/api/cases").json() if r["case_id"] == "ONB-002")["open_actions"] == 1


def test_mock_contract_actions_unchanged_on_a_fresh_database():
    ids = [a["action_id"] for a in client.get("/api/cases/ONB-002").json()["actions"]]
    assert ids == ["AC-002-1", "AC-002-2"]


# ---------- database ----------

def test_database_is_created_with_the_real_cases(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXEL_DB", str(tmp_path / "new.db"))
    with db.session() as conn:
        assert len(db.case_ids(conn, synthetic=False)) == 10
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        n_facts = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    assert {"cases", "evidence", "facts", "milestones", "target_adjustments", "validations", "actions",
            "audit_log"} <= tables
    assert n_facts > 0 and (tmp_path / "new.db").exists()


def test_every_stored_fact_quote_is_in_its_evidence():
    seed(40)
    with db.session() as conn:
        rows = conn.execute("SELECT f.quote, e.text FROM facts f JOIN evidence e USING (evidence_id)").fetchall()
    assert rows and all(q in t for q, t in rows)


def test_upload_keeps_the_file_out_of_the_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "UPLOADS", tmp_path / "uploads")
    params = dict(filename="leo update.txt", from_role="Access Support", date="2026-10-15")
    r = client.post("/api/cases/ONB-002/evidence/upload", params=params, content=DEMO["text"].encode())
    assert r.status_code == 200
    ev = next(e for e in r.json()["evidence"] if e["evidence_id"] == "EV-009")
    assert ev["text"] == DEMO["text"] and ev["file_path"].endswith("EV-009.txt")
    assert (tmp_path / "uploads" / "EV-009.txt").read_text() == DEMO["text"]
    bad = client.post("/api/cases/ONB-002/evidence/upload", params={**params, "filename": "x.pdf"}, content=b"%PDF")
    assert bad.status_code == 415


# ---------- synthetic data ----------

def test_synthetic_is_deterministic_and_marked():
    a, b = synthetic.generate(30, 5), synthetic.generate(30, 5)
    assert a == b and synthetic.generate(30, 6) != a
    seed(30)
    rows = client.get("/api/cases", params={"synthetic": "true"}).json()
    assert len(rows) == 30 and all(r["synthetic"] for r in rows)
    assert all(r["case_id"].startswith("SYN-") for r in rows)


def test_synthetic_needs_no_llm(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the LLM was called for synthetic data")
    monkeypatch.setattr(llm, "complete_json", boom)
    seed(50)
    client.get("/api/cases", params={"synthetic": "true", "limit": 50})
    client.get("/api/cases/SYN-0001")


def test_synthetic_spread_covers_every_pace():
    seed(300)
    pace = Counter(r["pace"] for r in client.get("/api/cases", params={"synthetic": "true"}).json())
    assert all(pace[p] >= 15 for p in ("ahead", "on_track", "behind", "cant_tell")), pace
    projects = {r["project"] for r in client.get("/api/cases", params={"synthetic": "true"}).json()}
    assert len(projects) >= 8


# ---------- the paged list ----------

def test_list_paging_filters_and_totals():
    seed(60)
    r = client.get("/api/cases", params={"limit": 20, "offset": 0})
    assert r.status_code == 200 and len(r.json()) == 20 and r.headers["x-total-count"] == "70"
    totals = json.loads(r.headers["x-totals"])
    assert sum(totals["by_pace"][k] for k in ("ahead", "on_track", "behind", "cant_tell")) == 70
    assert totals["by_pace"]["slightly"] + totals["by_pace"]["clearly"] == totals["by_pace"]["behind"]
    assert sum(p["count"] for p in totals["by_project"]) == 70
    clearly = client.get("/api/cases", params={"pace": "clearly"}).json()
    assert len(clearly) == totals["by_pace"]["clearly"] and all(x["pace_severity"] == "clearly" for x in clearly)
    page2 = client.get("/api/cases", params={"limit": 20, "offset": 20}).json()
    assert not {x["case_id"] for x in page2} & {x["case_id"] for x in r.json()}
    first = r.json()[0]
    assert first["pace"] == "behind", "most behind first by default"
    none = client.get("/api/cases", params={"project": "-", "synthetic": "false"}).json()
    assert {x["case_id"] for x in none} == {"ONB-003", "ONB-009"}
    leo = client.get("/api/cases", params={"manager": "Sara Neri", "synthetic": "false"}).json()
    assert [x["case_id"] for x in leo] == ["ONB-002"]
    behind = client.get("/api/cases", params={"pace": "behind"})
    assert all(x["pace"] == "behind" for x in behind.json())
    assert json.loads(behind.headers["x-totals"])["by_pace"] == totals["by_pace"], "pace totals ignore the pace filter"
    names = [x["employee"] for x in client.get("/api/cases", params={"sort": "name", "synthetic": "false"}).json()]
    assert names == sorted(names, key=str.lower)
    assert client.get("/api/cases", params={"pace": "late"}).status_code == 400
    assert client.get("/api/cases", params={"sort": "age"}).status_code == 400


def test_list_without_paging_is_the_old_contract():
    rows = client.get("/api/cases").json()
    assert isinstance(rows, list) and len(rows) == 10


def test_list_answers_in_under_a_second_for_1000_people():
    seed(1000, seed=42)
    client.get("/api/cases", params={"limit": 25})                       # warm up
    t = time.perf_counter()
    r = client.get("/api/cases", params={"limit": 25, "pace": "behind", "sort": "most_behind"})
    elapsed = time.perf_counter() - t
    assert r.status_code == 200 and int(r.headers["x-total-count"]) > 100
    assert elapsed < 1.0, f"{elapsed:.2f}s"
