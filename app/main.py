"""FastAPI entry point. Serves the API and the frontend.

DATA_SOURCE=mock     -> responses come from data/mock_api.json (frontend can build now)
DATA_SOURCE=pipeline -> responses come from the real agents (app/pipeline.py)
"""
import copy
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_SOURCE = os.getenv("DATA_SOURCE", "mock")
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text(encoding="utf-8"))

app = FastAPI(title="Pixel: Onboarding Evidence Assistant", version="0.1.0")


class EvidenceIn(BaseModel):
    text: str
    from_role: str
    date: str


class ActionDecision(BaseModel):
    decision: str  # approve | reject
    edited_text: str | None = None


class ReadinessDecision(BaseModel):
    decision: str  # confirm | override
    level: str | None = None
    reason: str | None = None


def _case(case_id: str) -> dict:
    case = MOCK["GET /api/cases/{id}"].get(case_id)
    if case is None:
        raise HTTPException(404, f"Unknown case {case_id}")
    return case


@app.get("/api/meta")
def meta():
    return {**MOCK["GET /api/meta"], "data_source": DATA_SOURCE}


@app.get("/api/cases")
def list_cases():
    return MOCK["GET /api/cases"]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    return _case(case_id)


@app.get("/api/cases/{case_id}/audit")
def get_audit(case_id: str):
    _case(case_id)
    return MOCK["GET /api/cases/{id}/audit"].get(case_id, [])


@app.post("/api/cases/{case_id}/evidence/preview")
def preview_evidence(case_id: str, body: EvidenceIn):
    _case(case_id)
    canned = MOCK["POST /api/cases/{id}/evidence/preview"].get(case_id)
    if canned is None:
        # TODO(pipeline): run the Evidence Extractor on body.text
        return {"evidence": body.model_dump(), "facts": [], "rejected_facts": [], "needs_review": True}
    return canned["response"]


@app.post("/api/cases/{case_id}/evidence")
def save_evidence(case_id: str, body: EvidenceIn):
    _case(case_id)
    updated = MOCK["POST /api/cases/{id}/evidence"].get(case_id)
    if updated is None:
        # TODO(pipeline): store evidence, rerun pipeline
        return _case(case_id)
    return updated


@app.post("/api/actions/{action_id}/decision")
def decide_action(action_id: str, body: ActionDecision):
    state = "approved" if body.decision == "approve" else "rejected"
    return {"action_id": action_id, "state": state, "sent": False,
            "edited_text": body.edited_text, "note": "Simulated: logged, not sent"}


@app.post("/api/cases/{case_id}/readiness")
def decide_readiness(case_id: str, body: ReadinessDecision):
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


# Frontend (mounted last so /api routes win)
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
