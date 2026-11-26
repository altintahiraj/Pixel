"""Orchestrator: runs the product agents for one case, in a fixed order, and builds the case view.

Order (config/agents.yaml): extractor -> validator -> readiness -> reconciler -> forecaster -> planner
-> writer -> curator. No agent calls another; this module passes outputs along and records the trace.
Saved user decisions (added evidence, action decisions, technical-owner validations, target adjustments)
come from app.state. See docs/AGENT_SPEC.md.
"""
from datetime import date
from functools import lru_cache

import yaml

from app import data, state
from app.agents import curator, extractor, forecast, next_action, readiness, reconciler, validator, writer

SEVERITY_SCORE = {"high": 3, "medium": 2, "low": 1}
_FACTS: dict[tuple, list[dict]] = {}


@lru_cache
def registry() -> dict:
    return yaml.safe_load((data.ROOT / "config" / "agents.yaml").read_text(encoding="utf-8"))


def skills_of(agent_id: str) -> list[str]:
    return next((a["skills"] for a in registry()["agents"] if a["id"] == agent_id), [])


def facts_for(ev: dict) -> list[dict]:
    """Extractor output, cached per evidence id and text (the LLM is asked once per message)."""
    key = (ev["evidence_id"], ev.get("text", ""), ev.get("date"))
    if key not in _FACTS:
        _FACTS[key] = extractor.extract(ev)
    return _FACTS[key]


def case_evidence(case_id: str, st: dict) -> list[dict]:
    return sorted(data.evidence_for(case_id) + st["evidence"].get(case_id, []), key=lambda e: e["date"])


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


def _access(facts: list[dict], evidence: list[dict], rules: dict) -> list[dict]:
    role = {e["evidence_id"]: e["from_role"] for e in evidence}
    text = {e["evidence_id"]: e.get("text", "") for e in evidence}
    requests = [f for f in facts if f["type"] == "request_open"]
    every = [f for f in facts if f["type"] == "access_state"]
    markers = rules["planner"]["blocked_owner_unknown_markers"]
    out = []
    for f in [f for f in validator.current_facts(facts, evidence) if f["type"] == "access_state"]:
        req = next((r for r in requests if f["subject"] in text.get(r["source_id"], "")), None)
        owner = role.get(f["source_id"])
        if owner in rules["forecast"]["self_reported_roles"] or any(m in f["quote"].lower() for m in markers):
            owner = None
        ids = [r["source_id"] for r in ([req] if req else [])] + [g["source_id"] for g in every if g["subject"] == f["subject"]]
        out.append(dict(system=f["subject"], state=f["value"], requested_date=req["date"] if req else None,
                        owner=owner, next_follow_up=None, source_ids=list(dict.fromkeys(ids))))
    return out


def _contacts(case: dict, evidence: list[dict]) -> dict:
    roles = {e["from_role"] for e in evidence}
    named = lambda r: f"{r} (name not recorded)" if r in roles else None  # noqa: E731
    return dict(line_manager=case.get("manager"), technical_lead=named("Technical Lead") or named("Technical Manager"),
                kt_owner=named("KT Owner"))


def run_case(case_id: str, as_of: str | None = None, st: dict | None = None) -> dict:
    rules = data.rules()
    st = st if st is not None else state.load()
    case = data.tracker()[case_id]
    all_ev = case_evidence(case_id, st)
    as_of = as_of or default_as_of(all_ev, rules)
    ev = [e for e in all_ev if e["type"] == "tracker" or e["date"] <= as_of]   # nothing from after the as-of date
    r = {**rules, "reference_date": as_of}
    trace = []

    def step(agent, llm_used, summary):
        name = next((a["name"] for a in registry()["agents"] if a["id"] == agent), agent)
        trace.append(dict(agent=agent, name=name, skills=skills_of(agent), llm_used=llm_used, summary=summary))

    messages = [e for e in ev if e["type"] != "tracker"]
    facts = [f for e in ev for f in facts_for(e)]
    step("extractor", bool(messages), f"{len(facts)} facts from {len(messages)} messages")

    flags, checklist = validator.validate(case, ev, facts, r)
    step("validator", False, f"{len(flags)} flags: " + (", ".join(sorted({f['type'] for f in flags})) or "none"))

    sugg = readiness.assess(facts, flags, ev, r)
    vals = [x for x in (_validation(v, ev, facts) for v in st["validations"].get(case_id, [])) if x]
    ready = _apply_validation(sugg, vals[-1] if vals else None)
    step("readiness", False, f"{ready['suggested_level']} ({ready['tl_decision']['state']})" if ready else "no suggestion")

    for_status = ready
    if ready and ready.get("validated"):
        for_status = {**ready, "suggested_level": ready["validated"]["level"], "self_reported": False,
                      "authority": ready["validated"]["by"]}
    status = reconciler.reconcile(case, flags, for_status, r)
    step("reconciler", status.get("explanation_source") == "llm",
         f"{status['evidence_status']} ({status['confidence']}), rule {status.get('rule')}")

    adjustments = st["targets"].get(case_id, [])
    fc = forecast.forecast(case, ev, facts, flags, vals, adjustments, as_of, r)
    step("forecaster", False, f"{fc['pace']}" + (f" {fc['pace_days']}d" if fc["pace_days"] else "")
         + f", {fc['progress']['reached']}/{fc['progress']['total']} milestones")

    actions = next_action.propose(case, flags, ready, r, ev, facts)
    step("planner", False, f"{len(actions)} proposed actions")
    actions = writer.write(actions, case)
    step("writer", False, f"{len(actions)} drafts (template)")
    for a in actions:
        d = st["action_decisions"].get(a["action_id"])
        if d:
            a["state"] = d["state"]
            a["decided_at"] = d["at"]
            if d.get("edited_text"):
                a["draft_text"] = d["edited_text"]

    doc_links = curator.curate(facts, ev)
    step("curator", False, f"{len(doc_links)} document references")

    last_update = max(e["date"] for e in ev)
    severity = max((SEVERITY_SCORE.get(f["severity"], 0) for f in flags), default=0)
    return {**case, "last_update": last_update,
            "days_since_update": (date.fromisoformat(as_of) - date.fromisoformat(last_update)).days,
            **{k: status[k] for k in ("evidence_status", "confidence", "status_explanation")},
            "status_rule": status.get("rule"), "explanation_source": status.get("explanation_source"),
            "facts": facts, "access": _access(facts, ev, rules), "flags": flags, "readiness": ready,
            "contacts": _contacts(case, ev), "doc_links": doc_links, "checklist": checklist,
            "actions": actions, "evidence": ev, "severity": severity, **fc, "trace": trace}


SUMMARY_KEYS = ("case_id", "employee", "project", "manager", "start_date", "movement", "tracker_status",
                "evidence_status", "confidence", "flags", "days_since_update", "severity",
                "as_of", "target_date", "target_source", "progress", "pace", "pace_days", "pace_severity",
                "pace_self_reported", "projected_ready_date", "suggested_adjustment", "ready_validated")


def summary(c: dict) -> dict:
    return {**{k: c.get(k) for k in SUMMARY_KEYS},
            "open_actions": sum(1 for a in c["actions"] if a["state"] == "proposed")}


def run_all(as_of: str | None = None, st: dict | None = None) -> list[dict]:
    st = st if st is not None else state.load()
    return [run_case(cid, as_of, st) for cid in data.tracker()]


def changes(before: dict, after: dict) -> list[str]:
    """What differs after new evidence, in the shape of the mock's `changed` list."""
    out = []
    old = {a["system"]: a["state"] for a in before["access"]}
    for a in after["access"]:
        if old.get(a["system"]) != a["state"]:
            out.append(f"access.{a['system']}")
    sig = lambda fs: sorted((f["type"], f["reason"]) for f in fs)  # noqa: E731
    if sig(before["flags"]) != sig(after["flags"]):
        out.append("flags")
    if [(a["action"], a["reason"]) for a in before["actions"]] != [(a["action"], a["reason"]) for a in after["actions"]]:
        out.append("actions")
    for k in ("evidence_status", "confidence", "status_explanation", "pace", "pace_days", "projected_ready_date"):
        if before.get(k) != after.get(k):
            out.append(k)
    old_items = {i["item_id"]: i["state"] for i in before["checklist"]}
    out += [f"checklist.{i['item_id']}" for i in after["checklist"] if old_items.get(i["item_id"]) != i["state"]]
    old_ms = {m["id"]: m["status"] for m in before["milestones"]}
    out += [f"milestones.{m['id']}" for m in after["milestones"] if old_ms.get(m["id"]) != m["status"]]
    return out
