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


# ---------- offline answers from the forecast and milestones (B6a, B6b) ----------

def test_offline_why_is_leo_behind_uses_the_forecast_reasons():
    a = ask("ONB-002", "Why is Leo behind?")
    assert a["generated_by"] == "template" and "EV-002" in a["source_ids"]
    first = a["answer"].splitlines()[0]
    assert first.startswith("Pace: behind (clearly), 3 working days") and "projected ready 07 Dec 2026" in first
    orion = next(line for line in a["answer"].splitlines() if "Orion Portal" in line)
    helix = next(line for line in a["answer"].splitlines() if "Helix Service Desk" in line)
    assert "[EV-002]" in orion and "[EV-002]" in helix


def test_offline_is_eva_ready_uses_the_milestones():
    a = ask("ONB-005", "Is Eva ready?")
    lines = a["answer"].splitlines()
    assert lines[0] == "Progress: 1 of 5 milestones reached."
    assert "Readiness: suggested Ready with Support by the Technical Lead, pending technical-owner validation [EV-003]." in lines
    assert "- Supported execution: reached 13 Oct 2026 [EV-003]" in lines
    assert "- Access usable: no evidence (expected by 23 Sep 2026)" in lines
    assert a["source_ids"] == ["EV-003"]


def test_offline_ready_after_validation_names_the_validated_level():
    client.post("/api/cases/ONB-005/validation", json={"level": "Ready with Support", "source_id": "EV-003"})
    a = ask("ONB-005", "Is Eva ready?")
    assert "Readiness: Ready with Support, validated by the Technical Lead on 13 Oct 2026 [EV-003]." in a["answer"]


def test_offline_other_questions_still_say_no_evidence():
    assert ask("ONB-002", "What is his favourite food?")["answer"] == NONE
