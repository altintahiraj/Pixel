"""E4 (extractor retry, then manual review) and V4 (owner / next follow-up for a delayed account)."""
import pytest
from fastapi.testclient import TestClient

from app import data, db, llm
from app.agents import next_action, validator
from app.agents.extractor import extract_with_report
from app.main import app

client = TestClient(app)
LEO_EV = {"evidence_id": "EV-002", "case_id": "ONB-002", "type": "email", "from_role": "Access Support",
          "to_role": "Project Manager", "date": "2026-10-14", "subject": "Delayed account",
          "text": "Nova VPN is active. Orion Portal is still awaiting application-owner approval. "
                  "Helix Service Desk has not yet been provisioned."}


# ---------- E4 ----------

@pytest.mark.parametrize("bad", [{"oops": 1}, {"facts": "not a list"}, ValueError("invalid JSON"), "plain text"])
def test_e4_invalid_output_twice_means_manual_review_and_no_facts(monkeypatch, bad):
    calls = []

    def fake(prompt, *a, **k):
        calls.append(prompt)
        if isinstance(bad, Exception):
            raise bad
        return bad

    monkeypatch.setattr(llm, "complete_json", fake)
    r = extract_with_report(LEO_EV)
    assert len(calls) == 2, "retried exactly once"
    assert r["needs_review"] is True and r["facts"] == [] and r["error"]


def test_e4_second_try_succeeds(monkeypatch):
    answers = iter([{"oops": 1}, {"facts": [{"type": "access_state", "subject": "Nova VPN", "value": "usable",
                                             "quote": "Nova VPN is active."}]}])
    monkeypatch.setattr(llm, "complete_json", lambda prompt, *a, **k: next(answers))
    r = extract_with_report(LEO_EV)
    assert [f["subject"] for f in r["facts"]] == ["Nova VPN"] and "error" not in r


def test_e4_stored_evidence_is_marked_for_review(monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda prompt, *a, **k: {"oops": 1})
    r = client.post("/api/cases/ONB-007/evidence",
                    json=dict(text="Iris has project access now.", from_role="Line Manager", date="2026-10-14"))
    assert r.status_code == 200
    ev = next(e for e in r.json()["evidence"] if e["evidence_id"] == "EV-009")
    assert ev["needs_review"] == 1
    assert not [f for f in r.json()["facts"] if f["source_id"] == "EV-009"]


# ---------- V4 ----------

def run_v4(text, facts):
    """Leo's case plus one new Access Support message (EV-009) with the given access facts."""
    case = data.tracker()["ONB-002"]
    msg = dict(evidence_id="EV-009", case_id="ONB-002", type="email", from_role="Access Support", to_role=None,
               date="2026-10-15", subject="Access update", text=text)
    ev = data.evidence_for("ONB-002") + [msg]
    base = [dict(fact_id="F-1", source_id="EV-001", type="request_open", subject="Access request", value="requested",
                 quote="Please create Leo's Nova VPN", date="2026-10-07"),
            dict(fact_id="F-2", source_id="EV-002", type="access_state", subject="Nova VPN", value="usable",
                 quote="Nova VPN is active.", date="2026-10-14")]
    new = [dict(fact_id=f"F-9-{i}", source_id="EV-009", type="access_state", subject=s, value=v, quote=q,
                date="2026-10-15") for i, (s, v, q) in enumerate(facts)]
    rules = {**data.rules(), "reference_date": "2026-10-15"}
    flags, checklist = validator.validate(case, ev, base + new, rules)
    return flags, checklist, validator.access_followups(base + new, ev, rules), ev, base + new, rules


def v4(flags):
    return [f for f in flags if f.get("rule") == "V4"]


def test_v4_raised_when_nothing_names_an_owner():
    flags, checklist, follow, *_ = run_v4("Orion Portal is still pending. Helix still pending, ticket HX-221.",
                                          [("Orion Portal", "requested", "Orion Portal is still pending."),
                                           ("Helix Service Desk", "requested", "Helix still pending, ticket HX-221.")])
    assert v4(flags) and v4(flags)[0]["reason"] == "No owner or next follow-up date recorded for the delayed accounts"
    assert follow["Helix Service Desk"] == dict(owner=None, next_follow_up=None, source_id="EV-009")
    assert next(i for i in checklist if i["item_id"] == "blockers_owned")["state"] == "missing"


def test_v4_not_raised_when_the_message_names_owner_and_date():
    text = ("Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221. "
            "Owner: Access Support, next follow-up on 17 Oct 2026.")
    flags, checklist, follow, *_ = run_v4(text, [("Orion Portal", "usable", "Leo logged in successfully today."),
                                                 ("Helix Service Desk", "requested", "Helix still pending, ticket HX-221.")])
    assert not v4(flags) and [f["type"] for f in flags if f["type"] == "BLOCKED"] == ["BLOCKED"]
    assert follow["Helix Service Desk"]["owner"] == "Access Support"
    assert follow["Helix Service Desk"]["next_follow_up"] == "2026-10-17"
    assert next(i for i in checklist if i["item_id"] == "blockers_owned")["state"] == "blocked"


def test_v4_a_follow_up_date_alone_is_enough():
    flags, _, follow, *_ = run_v4("Helix still pending. We will chase it by 2026-10-19.",
                                  [("Helix Service Desk", "requested", "Helix still pending.")])
    assert not v4(flags) and follow["Helix Service Desk"] == dict(owner=None, next_follow_up="2026-10-19", source_id="EV-009")


def test_v4_names_only_the_systems_without_owner():
    text = "Helix Service Desk is pending; Mara Lind will follow up. Orion Portal is still awaiting application-owner approval."
    flags, *_ = run_v4(text, [("Helix Service Desk", "requested", "Helix Service Desk is pending; Mara Lind will follow up."),
                              ("Orion Portal", "requested", "Orion Portal is still awaiting application-owner approval.")])
    assert [f["reason"] for f in v4(flags)] == ["No owner or next follow-up date recorded for Orion Portal"]


def test_v4_application_owner_approval_names_no_owner():
    _, _, follow, *_ = run_v4("Orion Portal is still awaiting application-owner approval.",
                              [("Orion Portal", "requested", "Orion Portal is still awaiting application-owner approval.")])
    assert follow["Orion Portal"]["owner"] is None


def test_v4_named_owner_drives_the_planner_and_the_access_list():
    text = "Helix Service Desk is pending; Mara Lind will follow up on 19 Oct 2026."
    flags, _, _, ev, facts, rules = run_v4(text, [("Helix Service Desk", "requested", "Helix Service Desk is pending; Mara Lind will follow up on 19 Oct 2026.")])
    acts = next_action.propose(data.tracker()["ONB-002"], flags, None, rules, ev, facts)
    helix = next(a for a in acts if "Helix" in a["action"])
    assert helix["owner_role"] == "Mara Lind" and "with Mara Lind" in helix["action"]
    assert not any(f.get("rule") == "V4" for f in flags)


def test_v4_owner_from_evidence_in_the_case_view():
    with db.session() as conn:
        db.add_evidence(conn, dict(evidence_id="EV-009", case_id="ONB-002", type="email", from_role="Access Support",
                                   date="2026-10-15", subject="Access update",
                                   text="Helix still pending, ticket HX-221. Owner: Access Support, next follow-up on 17 Oct 2026."),
                        facts=[dict(fact_id="F-EV-009-1", type="access_state", subject="Helix Service Desk", value="requested",
                                    quote="Helix still pending, ticket HX-221.", date="2026-10-15")])
    c = client.get("/api/cases/ONB-002").json()
    helix = next(a for a in c["access"] if a["system"] == "Helix Service Desk")
    assert (helix["owner"], helix["next_follow_up"]) == ("Access Support", "2026-10-17")
    assert [f["reason"] for f in c["flags"] if f.get("rule") == "V4"] == \
        ["No owner or next follow-up date recorded for Orion Portal"]
