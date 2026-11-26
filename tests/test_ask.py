"""Ask about this person (Progress Brief agent, rules B5-B6)."""
from fastapi.testclient import TestClient

from app import db, llm
from app.main import app

client = TestClient(app)
NONE = "No evidence about this yet."


def ask(cid, q):
    r = client.post(f"/api/cases/{cid}/ask", json={"question": q})
    assert r.status_code == 200, r.text
    return r.json()


def fake_llm(monkeypatch, answer):
    monkeypatch.setattr(llm, "complete_json", lambda prompt, *a, **k: {"answer": answer})


def test_unanswerable_question_offline():
    assert ask("ONB-002", "Has he finished the security training?") == \
        {"answer": NONE, "source_ids": [], "generated_by": "template"}


def test_unanswerable_question_from_the_llm(monkeypatch):
    fake_llm(monkeypatch, NONE)
    assert ask("ONB-002", "What does Leo think of the team?")["answer"] == NONE


def test_invented_ids_are_removed(monkeypatch):
    fake_llm(monkeypatch, "Nova VPN is active [EV-002]. Orion was approved yesterday [EV-404]. Eva is ready [EV-003].")
    a = ask("ONB-002", "Which systems work?")
    assert a["generated_by"] == "llm" and a["answer"] == "Nova VPN is active."
    assert a["source_ids"] == ["EV-002"]


def test_only_invented_ids_means_no_evidence(monkeypatch):
    fake_llm(monkeypatch, "Leo is ahead of plan [EV-999].")
    assert ask("ONB-002", "Is Leo ahead?") == {"answer": NONE, "source_ids": [], "generated_by": "llm"}


def test_no_pace_or_status_beyond_the_facts(monkeypatch):
    fake_llm(monkeypatch, "Leo is behind schedule [EV-002]. Nova VPN is active [EV-002].")
    assert ask("ONB-002", "How is Leo doing?")["answer"] == "Nova VPN is active."


def test_offline_answer_lists_matching_facts():
    a = ask("ONB-002", "What about Helix?")
    assert a["generated_by"] == "template" and a["source_ids"] == ["EV-001", "EV-002"]
    assert "Helix Service Desk: requested" in a["answer"] and "[EV-002]" in a["answer"]


def test_project_documents_are_never_used(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "complete_json", lambda p, *a, **k: seen.append(p) or {"answer": NONE})
    a = ask("ONB-006", "Where is the runbook?")
    assert a["answer"] == NONE and not seen, "only a document reference: nothing to ask the LLM about"


def test_asking_is_read_only(monkeypatch):
    fake_llm(monkeypatch, "Nova VPN is active [EV-002].")
    with db.session() as conn:
        before = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("evidence", "facts", "audit_log", "actions", "validations", "target_adjustments")]
    ask("ONB-002", "Which systems work?")
    with db.session() as conn:
        after = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("evidence", "facts", "audit_log", "actions", "validations", "target_adjustments")]
    assert before == after


def test_question_is_required():
    assert client.post("/api/cases/ONB-002/ask", json={"question": "  "}).status_code == 400
    assert client.post("/api/cases/ONB-002/ask", json={"question": "x" * 501}).status_code == 400
    assert client.post("/api/cases/ONB-999/ask", json={"question": "Hi?"}).status_code == 404
