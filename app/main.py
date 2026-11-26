"""FastAPI entry point. Serves the API and the frontend.

DATA_SOURCE=pipeline (default) -> responses come from the real agents (app/pipeline.py) and saved state
DATA_SOURCE=mock               -> responses come from data/mock_api.json (frozen reference output)

Nothing leaves the system: approving an action logs it, it is never sent. Target dates change only through
POST /api/cases/{id}/target (reason required); readiness is validated only with a technical-owner source.
"""
import copy
import json
import os
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import data, pipeline, state
from app.agents import curator, extractor

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_SOURCE = os.getenv("DATA_SOURCE", "pipeline")
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text(encoding="utf-8"))
USER = state.USER

app = FastAPI(title="Pixel: Onboarding progress", version="0.2.0")


class EvidenceIn(BaseModel):
    text: str
    from_role: str
    date: str
    to_role: str | None = None


class ActionDecision(BaseModel):
    decision: str  # approve | reject
    edited_text: str | None = None


class ReadinessDecision(BaseModel):
    decision: str  # confirm | override
    level: str | None = None
    reason: str | None = None


class TargetIn(BaseModel):
    new_date: str | None = None
    reason: str | None = None


class ValidationIn(BaseModel):
    level: str | None = None
    source_id: str | None = None
    note: str | None = None


def pipeline_mode() -> bool:
    return DATA_SOURCE == "pipeline"


def _iso(value: str | None, what: str) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(400, f"{what} must be a date as YYYY-MM-DD")


def _known(case_id: str) -> None:
    if case_id not in data.tracker():
        raise HTTPException(404, f"Unknown case {case_id}")


def _case(case_id: str, as_of: str | None = None) -> dict:
    if pipeline_mode():
        _known(case_id)
        return pipeline.run_case(case_id, _iso(as_of, "as_of"))
    case = MOCK["GET /api/cases/{id}"].get(case_id)
    if case is None:
        raise HTTPException(404, f"Unknown case {case_id}")
    return case


@app.get("/api/meta")
def meta():
    base = {**MOCK["GET /api/meta"], "data_source": DATA_SOURCE}
    if not pipeline_mode():
        return base
    rules = data.rules()
    cases = pipeline.run_all()
    counters = {t: sum(1 for c in cases for f in c["flags"] if f["type"] == t) for t in base["flag_types"]}
    return {**base, "mock_mode": os.getenv("LLM_PROVIDER", "mock") == "mock",
            "provider": os.getenv("LLM_PROVIDER", "mock"), "reference_date": rules["reference_date"],
            "counters": counters, "paces": ["ahead", "on_track", "behind", "cant_tell"],
            "milestones": [{"id": i, "name": n} for i, n in pipeline.forecast.MILESTONES],
            "technical_owner_roles": rules["forecast"]["technical_owner_roles"],
            "readiness_levels": rules["readiness_levels"]}


@app.get("/api/cases")
def list_cases(as_of: str | None = None):
    if not pipeline_mode():
        return MOCK["GET /api/cases"]
    return [pipeline.summary(c) for c in pipeline.run_all(_iso(as_of, "as_of"))]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, as_of: str | None = None):
    return _case(case_id, as_of)


@app.get("/api/cases/{case_id}/audit")
def get_audit(case_id: str):
    if not pipeline_mode():
        _case(case_id)
        return MOCK["GET /api/cases/{id}/audit"].get(case_id, [])
    _known(case_id)
    return state.load()["audit"].get(case_id, [])


def _new_evidence(case_id: str, body: EvidenceIn, st: dict) -> dict:
    return data.new_evidence(case_id, body.text, body.from_role, _iso(body.date, "date"), body.to_role,
                             already_added=state.added_evidence_count(st))


@app.post("/api/cases/{case_id}/evidence/preview")
def preview_evidence(case_id: str, body: EvidenceIn):
    if not pipeline_mode():
        _case(case_id)
        canned = MOCK["POST /api/cases/{id}/evidence/preview"].get(case_id)
        if canned is None:
            return {"evidence": body.model_dump(), "facts": [], "rejected_facts": [], "needs_review": True}
        return canned["response"]
    _known(case_id)
    ev = _new_evidence(case_id, body, state.load())
    return {"evidence": ev, **extractor.extract_with_report(ev)}


@app.post("/api/cases/{case_id}/evidence")
def save_evidence(case_id: str, body: EvidenceIn):
    if not pipeline_mode():
        _case(case_id)
        return MOCK["POST /api/cases/{id}/evidence"].get(case_id) or _case(case_id)
    _known(case_id)
    if not body.text.strip():
        raise HTTPException(400, "Evidence text is empty")
    st = state.load()
    before = pipeline.run_case(case_id, None, st)
    ev = _new_evidence(case_id, body, st)
    st["evidence"].setdefault(case_id, []).append(ev)
    after = pipeline.run_case(case_id, None, st)
    new_facts = [f for f in after["facts"] if f["source_id"] == ev["evidence_id"]]
    state.audit(st, case_id, USER, "evidence_added",
                f"{ev['evidence_id']} from {ev['from_role']}: {len(new_facts)} facts", [ev["evidence_id"]])
    state.save(st)
    return {**after, "changed": pipeline.changes(before, after)}


@app.post("/api/actions/{action_id}/decision")
def decide_action(action_id: str, body: ActionDecision):
    if body.decision not in ("approve", "reject"):
        raise HTTPException(400, "decision must be approve or reject")
    result_state = "approved" if body.decision == "approve" else "rejected"
    result = {"action_id": action_id, "state": result_state, "sent": False,
              "edited_text": body.edited_text, "note": "Simulated: logged, not sent"}
    if not pipeline_mode():
        return result
    case_id = f"ONB-{action_id.split('-')[1]}" if action_id.count("-") == 2 else None
    if case_id not in data.tracker():
        raise HTTPException(404, f"Unknown action {action_id}")
    st = state.load()
    case = pipeline.run_case(case_id, None, st)
    action = next((a for a in case["actions"] if a["action_id"] == action_id), None)
    if action is None:
        raise HTTPException(404, f"Unknown action {action_id}")
    sources = sorted({s for f in case["flags"] if f["flag_id"] in action["flag_ids"] for s in f["source_ids"]})
    st["action_decisions"][action_id] = dict(state=result_state, edited_text=body.edited_text, at=state.now(), by=USER)
    state.audit(st, case_id, USER, f"action_{result_state}",
                f"{action_id}: {action['action']}" + (" (draft edited)" if body.edited_text else "") + "; not sent",
                sources)
    state.save(st)
    return result


@app.post("/api/cases/{case_id}/readiness")
def decide_readiness(case_id: str, body: ReadinessDecision):
    """Kept for the mock contract. New work uses POST /api/cases/{id}/validation (needs a source)."""
    case = copy.deepcopy(_case(case_id))
    readiness = case.get("readiness")
    if not readiness:
        raise HTTPException(400, "No readiness suggestion for this case yet")
    if body.decision == "override" and not body.reason:
        raise HTTPException(400, "An override needs a reason")
    level = readiness["suggested_level"] if body.decision == "confirm" else body.level
    return {"case_id": case_id,
            "tl_decision": {"state": "confirmed" if body.decision == "confirm" else "overridden",
                            "level": level, "reason": body.reason, "by": "Technical Lead",
                            "date": MOCK["GET /api/meta"]["reference_date"]}}


@app.post("/api/cases/{case_id}/target")
def adjust_target(case_id: str, body: TargetIn):
    """The user changes the target readiness date. The tool never does (F8). Reason required."""
    _known(case_id)
    if not body.new_date:
        raise HTTPException(400, "new_date is required")
    new_date = _iso(body.new_date, "new_date")
    if not (body.reason or "").strip():
        raise HTTPException(400, "A target change needs a reason")
    st = state.load()
    old = pipeline.run_case(case_id, None, st)["target_date"] if pipeline_mode() else None
    st["targets"].setdefault(case_id, []).append(
        dict(new_date=new_date, reason=body.reason.strip(), previous_date=old, at=state.now(), by=USER))
    state.audit(st, case_id, USER, "target_adjusted",
                f"Target {old or '-'} -> {new_date}: {body.reason.strip()}", [])
    state.save(st)
    return _case(case_id)


@app.post("/api/cases/{case_id}/validation")
def record_validation(case_id: str, body: ValidationIn):
    """Record a technical-owner validation: the final milestone, with its receipt (F2, R5)."""
    _known(case_id)
    rules = data.rules()
    if body.level not in rules["readiness_levels"]:
        raise HTTPException(400, f"level must be one of {rules['readiness_levels']}")
    if not body.source_id:
        raise HTTPException(400, "A validation needs a source: the Technical Lead or Technical Manager message")
    st = state.load()
    ev = next((e for e in pipeline.case_evidence(case_id, st) if e["evidence_id"] == body.source_id), None)
    if ev is None:
        raise HTTPException(400, f"{body.source_id} is not evidence of {case_id}")
    owners = rules["forecast"]["technical_owner_roles"]
    if ev["from_role"] not in owners:
        raise HTTPException(400, f"{body.source_id} is from the {ev['from_role']}; only {' or '.join(owners)} can validate")
    st["validations"].setdefault(case_id, []).append(
        dict(level=body.level, source_id=body.source_id, note=(body.note or "").strip() or None, at=state.now(), by=USER))
    state.audit(st, case_id, USER, "validation_recorded",
                f"{body.level}, validated by the {ev['from_role']} ({body.source_id})"
                + (f": {body.note.strip()}" if (body.note or "").strip() else ""), [body.source_id])
    state.save(st)
    return _case(case_id)


@app.get("/api/knowledge")
def knowledge():
    if pipeline_mode():
        return curator.knowledge_index(pipeline.run_all())
    return curator.knowledge_index(list(MOCK["GET /api/cases/{id}"].values()))


@app.get("/api/agents")
def agents():
    return yaml.safe_load((ROOT / "config" / "agents.yaml").read_text(encoding="utf-8"))


# Frontend (mounted last so /api routes win)
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
