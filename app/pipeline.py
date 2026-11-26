"""Orchestrator: runs the product agents for one case, in a fixed order, and builds the case view.

Order (config/agents.yaml): extractor -> validator -> readiness -> reconciler -> forecaster -> planner
-> writer -> curator. No agent calls another; this module passes outputs along and records the trace.
Inputs come from the SQLite store (app/db.py) as a "bundle" per case: the case row, its messages, the stored
facts (the extractor ran once per message), validations, target adjustments and stored actions.
`compute` is a pure function of a bundle; `run_case` / `run_all` load bundles; `refresh` also saves the
stable action ids and the milestones after a change. See docs/AGENT_SPEC.md.
"""
from datetime import date
from functools import lru_cache

import yaml

from app import data, db
from app.agents import curator, forecast, next_action, readiness, reconciler, validator, writer

SEVERITY_SCORE = {"high": 3, "medium": 2, "low": 1}


@lru_cache
def registry() -> dict:
    return yaml.safe_load((data.ROOT / "config" / "agents.yaml").read_text(encoding="utf-8"))


def skills_of(agent_id: str) -> list[str]:
    return next((a["skills"] for a in registry()["agents"] if a["id"] == agent_id), [])


def default_as_of(evidence: list[dict], rules: dict) -> str:
    """Scenario today; for a case with newer evidence, the latest evidence date (CLAUDE.md)."""
    return max([rules["reference_date"]] + [e["date"] for e in evidence])


def _validation(v: dict, evidence: list[dict], facts: list[dict]) -> dict | None:
    ev = next((e for e in evidence if e["evidence_id"] == v["source_id"]), None)
    if ev is None:
        return None
    claim = next((f for f in facts if f["source_id"] == ev["evidence_id"] and f["type"] == "readiness_claim"), None)
    return {**v, "date": ev["date"], "by": ev["from_role"], "quote": claim["quote"] if claim else ev["text"]}


def _apply_validation(sugg: dict | None, v: dict | None) -> dict | None:
    """A recorded technical-owner validation settles readiness (R4, R5)."""
    if not v:
        return sugg
    base = sugg or dict(suggested_level=v["level"], basis=v.get("note") or f"Validated by the {v['by']}",
                        source_ids=[v["source_id"]], authority=v["by"], rule="validation", fact_ids=[],
                        self_reported=False, flag_ids=[])
    st = "confirmed" if base["suggested_level"] == v["level"] else "overridden"
    decision = dict(state=st, level=v["level"], reason=v.get("note"), by=v["by"], date=v["date"],
                    source_id=v["source_id"])
    validated = dict(level=v["level"], source_id=v["source_id"], quote=v["quote"], note=v.get("note"),
                     by=v["by"], date=v["date"], recorded_at=v.get("at"))
    return {**base, "tl_decision": decision, "validated": validated}


def _resolve_conflicts(flags: list[dict], sugg: dict | None, v: dict | None) -> None:
    """Fix: after a technical-owner validation the readiness CONFLICT is resolved (kept, never deleted)."""
    related = set((sugg or {}).get("flag_ids") or [])
    for f in flags:
        f["status"] = "open"
        if v and f["type"] == "CONFLICT" and (v["source_id"] in f["source_ids"] or f["flag_id"] in related):
            f["status"] = "resolved"
            f["resolution"] = f"Resolved by technical-owner validation ({v['source_id']})"


def _access(facts: list[dict], evidence: list[dict], rules: dict) -> list[dict]:
    role = {e["evidence_id"]: e["from_role"] for e in evidence}
    text = {e["evidence_id"]: e.get("text", "") for e in evidence}
    requests = [f for f in facts if f["type"] == "request_open"]
    every = [f for f in facts if f["type"] == "access_state"]
    markers = rules["planner"]["blocked_owner_unknown_markers"]
    follow = validator.access_followups(facts, evidence, rules)
    out = []
    for f in [f for f in validator.current_facts(facts, evidence) if f["type"] == "access_state"]:
        req = next((r for r in requests if f["subject"] in text.get(r["source_id"], "")), None)
        owner = role.get(f["source_id"])
        if owner in rules["forecast"]["self_reported_roles"] or any(m in f["quote"].lower() for m in markers):
            owner = None
        named = follow.get(f["subject"], {})
        owner = named.get("owner") or owner                  # V4: an owner named in the evidence wins
        ids = [r["source_id"] for r in ([req] if req else [])] + [g["source_id"] for g in every if g["subject"] == f["subject"]]
        out.append(dict(system=f["subject"], state=f["value"], requested_date=req["date"] if req else None,
                        owner=owner, next_follow_up=named.get("next_follow_up"), source_ids=list(dict.fromkeys(ids))))
    return out


def _contacts(case: dict, evidence: list[dict]) -> dict:
    roles = {e["from_role"] for e in evidence}
    named = lambda r: f"{r} (name not recorded)" if r in roles else None  # noqa: E731
    return dict(line_manager=case.get("manager"), technical_lead=named("Technical Lead") or named("Technical Manager"),
                kt_owner=named("KT Owner"))


def _merge_actions(case_id: str, generated: list[dict], stored: list[dict]) -> list[dict]:
    """Stable action ids: an action keeps its id (and decision) while the same action is proposed again.
    Actions no longer generated stay listed as they were (still_needed False); nothing is deleted."""
    by_sig = {s["signature"]: s for s in stored}
    seq = max((s["seq"] for s in stored), default=0)
    out, seen = [], set()
    for a in generated:
        sig = f"{a['kind']}|{a['action']}"
        s = by_sig.get(sig)
        a = {**a, "signature": sig, "still_needed": True, "generated_draft": a["draft_text"]}
        if s and sig not in seen:
            a.update(action_id=s["action_id"], seq=s["seq"], due_date=s["due_date"] or a["due_date"], state=s["state"],
                     draft_text=s["edited_text"] or a["draft_text"], decided_at=s["decided_at"])
        else:
            seq += 1
            a.update(action_id=f"AC-{data.case_suffix(case_id)}-{seq}", seq=seq)
        seen.add(sig)
        out.append(a)
    for s in stored:
        if s["signature"] not in seen:
            out.append(dict(action_id=s["action_id"], seq=s["seq"], signature=s["signature"], kind=s["kind"],
                            action=s["action"], owner_role=s["owner_role"], owner_name=s["owner_name"],
                            due_date=s["due_date"], reason=s["reason"], flag_ids=s["flag_ids"],
                            draft_text=s["edited_text"] or s["draft_text"], generated_draft=s["draft_text"],
                            state=s["state"], decided_at=s["decided_at"], still_needed=False,
                            draft_source="template"))
    return sorted(out, key=lambda a: a["seq"])


def compute(b: dict, as_of: str | None = None, explain: bool | None = None) -> dict:
    rules = data.rules()
    case = dict(b["case"])
    synthetic = bool(case.pop("synthetic", 0))
    explain = (not synthetic) if explain is None else explain
    all_ev = sorted([data.tracker_evidence(case)] + b["evidence"], key=lambda e: e["date"])
    as_of = as_of or default_as_of(all_ev, rules)
    ev = [e for e in all_ev if e["type"] == "tracker" or e["date"] <= as_of]   # nothing from after the as-of date
    r = {**rules, "reference_date": as_of}
    trace = []

    def step(agent, llm_used, summary):
        name = next((a["name"] for a in registry()["agents"] if a["id"] == agent), agent)
        trace.append(dict(agent=agent, name=name, skills=skills_of(agent), llm_used=llm_used, summary=summary))

    messages = [e for e in ev if e["type"] != "tracker"]
    facts = [f for e in messages for f in b["facts"].get(e["evidence_id"], [])]
    step("extractor", bool(messages) and not synthetic,
         f"{len(facts)} facts from {len(messages)} messages" + (" (synthetic, no LLM)" if synthetic else ""))

    flags, checklist = validator.validate(case, ev, facts, r)
    sugg = readiness.assess(facts, flags, ev, r)
    vals = [x for x in (_validation(v, ev, facts) for v in b["validations"]) if x]
    latest = vals[-1] if vals else None
    _resolve_conflicts(flags, sugg, latest)
    open_flags = [f for f in flags if f["status"] == "open"]
    resolved = len(flags) - len(open_flags)
    step("validator", False, f"{len(open_flags)} open flags: " + (", ".join(sorted({f['type'] for f in open_flags})) or "none")
         + (f"; {resolved} resolved" if resolved else ""))

    ready = _apply_validation(sugg, latest)
    step("readiness", False, f"{ready['suggested_level']} ({ready['tl_decision']['state']})" if ready else "no suggestion")

    for_status = ready
    if ready and ready.get("validated"):
        for_status = {**ready, "suggested_level": ready["validated"]["level"], "self_reported": False,
                      "authority": ready["validated"]["by"], "flag_ids": []}
    if explain:
        status = reconciler.reconcile(case, open_flags, for_status, r)
    else:   # lists and synthetic people: template only, the LLM is never asked
        st_, conf, rule = reconciler.decide(case, open_flags, for_status, r)
        status = dict(evidence_status=st_, confidence=conf, rule=rule, explanation_source="template",
                      status_explanation=reconciler.template_explanation(case, open_flags, for_status, st_, rule))
    step("reconciler", status.get("explanation_source") == "llm",
         f"{status['evidence_status']} ({status['confidence']}), rule {status.get('rule')}")

    fc = forecast.forecast(case, ev, facts, flags, vals, b["targets"], as_of, r)
    step("forecaster", False, f"{fc['pace']}" + (f" {fc['pace_days']}d" if fc["pace_days"] else "")
         + f", {fc['progress']['reached']}/{fc['progress']['total']} milestones")

    generated = writer.write(next_action.propose(case, flags, ready, r, ev, facts), case)
    actions = _merge_actions(case["case_id"], generated, b["actions"])
    step("planner", False, f"{sum(1 for a in actions if a['still_needed'])} actions needed")
    step("writer", False, f"{len(generated)} drafts (template)")

    doc_links = curator.curate(facts, ev)
    step("curator", False, f"{len(doc_links)} document references")

    last_update = max(e["date"] for e in ev)
    severity = max((SEVERITY_SCORE.get(f["severity"], 0) for f in open_flags), default=0)
    evidence_out = [{k: e.get(k) for k in ("evidence_id", "case_id", "type", "from_role", "to_role", "date", "subject",
                                           "text", "file_path", "needs_review")} for e in ev]
    return {**case, "synthetic": synthetic, "last_update": last_update,
            "days_since_update": (date.fromisoformat(as_of) - date.fromisoformat(last_update)).days,
            **{k: status[k] for k in ("evidence_status", "confidence", "status_explanation")},
            "status_rule": status.get("rule"), "explanation_source": status.get("explanation_source"),
            "facts": facts, "access": _access(facts, ev, rules), "flags": flags, "readiness": ready,
            "contacts": _contacts(case, ev), "doc_links": doc_links, "checklist": checklist,
            "actions": actions, "evidence": evidence_out, "severity": severity, **fc, "trace": trace}


def run_case(case_id: str, as_of: str | None = None, conn=None, explain: bool | None = None) -> dict:
    if conn is None:
        with db.session() as c:
            return run_case(case_id, as_of, c, explain)
    return compute(db.bundles(conn, [case_id])[case_id], as_of, explain)


def run_all(as_of: str | None = None, conn=None, ids: list[str] | None = None, explain: bool = False) -> list[dict]:
    if conn is None:
        with db.session() as c:
            return run_all(as_of, c, ids, explain)
    return [compute(b, as_of, explain) for b in db.bundles(conn, ids).values()]


def refresh(conn, case_id: str) -> dict:
    """Recompute after a change and save what must stay stable: action ids and the current milestones."""
    c = run_case(case_id, None, conn)
    db.save_actions(conn, case_id, c["actions"])
    db.save_milestones(conn, case_id, c["milestones"], c["as_of"])
    return c


def refresh_all(conn, ids: list[str] | None = None) -> None:
    for c in run_all(None, conn, ids):
        db.save_actions(conn, c["case_id"], c["actions"])
        db.save_milestones(conn, c["case_id"], c["milestones"], c["as_of"])


SUMMARY_KEYS = ("case_id", "employee", "project", "manager", "role", "synthetic", "start_date", "movement",
                "tracker_status", "evidence_status", "confidence", "flags", "days_since_update", "severity",
                "as_of", "target_date", "target_source", "progress", "pace", "pace_days", "pace_severity",
                "pace_self_reported", "projected_ready_date", "suggested_adjustment", "ready_validated",
                "validated_level", "validated_date")


def summary(c: dict) -> dict:
    return {**{k: c.get(k) for k in SUMMARY_KEYS},
            "open_actions": sum(1 for a in c["actions"] if a["state"] == "proposed" and a["still_needed"])}


def changes(before: dict, after: dict) -> list[str]:
    """What differs after new evidence, in the shape of the mock's `changed` list."""
    out = []
    old = {a["system"]: a["state"] for a in before["access"]}
    for a in after["access"]:
        if old.get(a["system"]) != a["state"]:
            out.append(f"access.{a['system']}")
    sig = lambda fs: sorted((f["type"], f["reason"], f["status"]) for f in fs)  # noqa: E731
    if sig(before["flags"]) != sig(after["flags"]):
        out.append("flags")
    act = lambda c: [(a["action"], a["reason"], a["still_needed"]) for a in c["actions"]]  # noqa: E731
    if act(before) != act(after):
        out.append("actions")
    for k in ("evidence_status", "confidence", "status_explanation", "pace", "pace_days", "projected_ready_date"):
        if before.get(k) != after.get(k):
            out.append(k)
    old_items = {i["item_id"]: i["state"] for i in before["checklist"]}
    out += [f"checklist.{i['item_id']}" for i in after["checklist"] if old_items.get(i["item_id"]) != i["state"]]
    old_ms = {m["id"]: m["status"] for m in before["milestones"]}
    out += [f"milestones.{m['id']}" for m in after["milestones"] if old_ms.get(m["id"]) != m["status"]]
    return out
