"""FastAPI entry point. Serves the API and the frontend.

DATA_SOURCE=pipeline (default) -> the real agents over the SQLite store (app/db.py, data/pixel.db)
DATA_SOURCE=mock               -> data/mock_api.json (frozen reference output); changes are not stored

Nothing leaves the system: approving an action logs it, it is never sent. Target dates change only through
POST /api/cases/{id}/target (reason required); readiness is validated only with a technical-owner source.
"""
import json
import os
import re
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import data, db, pipeline
from app.agents import brief, curator, extractor

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_SOURCE = os.getenv("DATA_SOURCE", "pipeline")
MOCK = json.loads((ROOT / "data" / "mock_api.json").read_text(encoding="utf-8"))
USER = db.USER
PACES = ["ahead", "on_track", "behind", "cant_tell"]
PACE_FILTERS = PACES + ["slightly", "clearly"]          # slightly / clearly = behind, by severity
SORTS = ["most_behind", "name", "project", "target", "projected", "progress"]
UPLOAD_TYPES = {".txt", ".eml", ".md", ".pdf"}
UPLOAD_MAX_BYTES = 1_000_000

app = FastAPI(title="Pixel: Onboarding progress", version="0.3.0")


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


class AskIn(BaseModel):
    question: str | None = None


class TargetIn(BaseModel):
    new_date: str | None = None
    reason: str | None = None


class ValidationIn(BaseModel):
    level: str | None = None
    source_id: str | None = None
    note: str | None = None


def pipeline_mode() -> bool:
    return DATA_SOURCE == "pipeline"


def _needs_pipeline() -> None:
    if not pipeline_mode():
        raise HTTPException(409, "Changes are stored only with DATA_SOURCE=pipeline")


def _iso(value: str | None, what: str) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(400, f"{what} must be a date as YYYY-MM-DD")


def _known(conn, case_id: str) -> None:
    if not db.exists(conn, case_id):
        raise HTTPException(404, f"Unknown case {case_id}")


def _mock_case(case_id: str) -> dict:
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
    with db.session() as conn:
        cases = pipeline.run_all(None, conn)
    counters = {t: sum(1 for c in cases for f in c["flags"] if f["type"] == t and f["status"] == "open")
                for t in base["flag_types"]}
    return {**base, "mock_mode": os.getenv("LLM_PROVIDER", "mock") == "mock",
            "provider": os.getenv("LLM_PROVIDER", "mock"), "reference_date": rules["reference_date"],
            "counters": counters, "paces": PACES, "sorts": SORTS,
            "milestones": [{"id": i, "name": n} for i, n in pipeline.forecast.MILESTONES],
            "technical_owner_roles": rules["forecast"]["technical_owner_roles"],
            "readiness_levels": rules["readiness_levels"],
            "total_cases": len(cases), "detailed_cases": sum(1 for c in cases if not c["synthetic"]),
            "projects": sorted({c["project"] for c in cases if c["project"]}),
            "managers": sorted({c["manager"] for c in cases if c["manager"]})}


def _most_behind(r: dict) -> tuple:
    """Most behind first: clearly behind (most days first), slightly behind, can't tell, on track, ahead."""
    days, name = r["pace_days"] or 0, r["employee"]
    if r["pace"] == "behind":
        return (0 if r["pace_severity"] == "clearly" else 1, -days, name)
    return ({"cant_tell": 2, "on_track": 3, "ahead": 4}.get(r["pace"], 5), days, name)


def _sort(rows: list[dict], sort: str, order: str) -> list[dict]:
    keys = {
        "most_behind": _most_behind,
        "name": lambda r: r["employee"].lower(),
        "project": lambda r: ((r["project"] or "~").lower(), r["employee"].lower()),
        "target": lambda r: (r["target_date"] or "9999", r["employee"]),
        "projected": lambda r: (r["projected_ready_date"] or "9999", r["employee"]),
        "progress": lambda r: ((r["progress"] or {}).get("reached", 0), r["employee"]),
    }
    return sorted(rows, key=keys[sort], reverse=(order == "desc"))


def _match(value: str | None, wanted: str | None) -> bool:
    """Filter value "-" means "not recorded"."""
    if wanted is None or wanted == "":
        return True
    return (value is None) if wanted == "-" else value == wanted


@app.get("/api/cases")
def list_cases(as_of: str | None = None, limit: int | None = Query(None, ge=1, le=500),
               offset: int = Query(0, ge=0), project: str | None = None, manager: str | None = None,
               pace: str | None = None, q: str | None = None, synthetic: bool | None = None,
               sort: str = "most_behind", order: str = "asc"):
    """Summary rows. The body stays a list (API contract); paging and totals are in the headers:
    X-Total-Count (rows after all filters) and X-Totals (JSON: by_pace without the pace filter,
    by_project without the project filter, each project with its own counts by pace)."""
    if not pipeline_mode():
        return MOCK["GET /api/cases"]
    if pace and pace not in PACE_FILTERS:
        raise HTTPException(400, f"pace must be one of {PACE_FILTERS}")
    if sort not in SORTS or order not in ("asc", "desc"):
        raise HTTPException(400, f"sort must be one of {SORTS}; order asc or desc")
    with db.session() as conn:
        rows = [pipeline.summary(c) for c in pipeline.run_all(_iso(as_of, "as_of"), conn, db.case_ids(conn, synthetic))]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r["employee"].lower() or needle in r["case_id"].lower()]
    rows = [r for r in rows if _match(r["manager"], manager)]
    def pace_ok(r):
        return not pace or r["pace"] == pace or (r["pace"] == "behind" and r["pace_severity"] == pace)

    no_pace = [r for r in rows if _match(r["project"], project)]
    no_project = [r for r in rows if pace_ok(r)]
    rows = [r for r in no_pace if pace_ok(r)]

    by_pace = {p: sum(1 for r in no_pace if r["pace"] == p) for p in PACES}
    by_pace |= {sev: sum(1 for r in no_pace if r["pace"] == "behind" and r["pace_severity"] == sev)
                for sev in ("slightly", "clearly")}
    projects: dict[str, dict] = {}
    for r in no_project:
        p = projects.setdefault(r["project"] or "-", dict(project=r["project"], count=0, by_pace={k: 0 for k in PACES}))
        p["count"] += 1
        p["by_pace"][r["pace"]] += 1
    totals = dict(total=len(rows), all=len(no_pace), by_pace=by_pace,
                  by_project=sorted(projects.values(), key=lambda p: (-p["count"], p["project"] or "~")))

    rows = _sort(rows, sort, order)
    page = rows[offset:offset + limit] if limit else rows[offset:]
    return JSONResponse(page, headers={"X-Total-Count": str(len(rows)), "X-Totals": json.dumps(totals),
                                       "Access-Control-Expose-Headers": "X-Total-Count, X-Totals"})


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, as_of: str | None = None):
    if not pipeline_mode():
        return _mock_case(case_id)
    with db.session() as conn:
        _known(conn, case_id)
        return pipeline.run_case(case_id, _iso(as_of, "as_of"), conn)


@app.get("/api/cases/{case_id}/audit")
def get_audit(case_id: str):
    if not pipeline_mode():
        _mock_case(case_id)
        return MOCK["GET /api/cases/{id}/audit"].get(case_id, [])
    with db.session() as conn:
        _known(conn, case_id)
        return db.audit_for(conn, case_id)


def _new_evidence(conn, case_id: str, text: str, from_role: str, ev_date: str, to_role: str | None) -> dict:
    ev = data.new_evidence(case_id, text, from_role, _iso(ev_date, "date"), to_role)
    ev["evidence_id"] = db.next_evidence_id(conn)
    return ev


@app.post("/api/cases/{case_id}/evidence/preview")
def preview_evidence(case_id: str, body: EvidenceIn):
    if not pipeline_mode():
        _mock_case(case_id)
        canned = MOCK["POST /api/cases/{id}/evidence/preview"].get(case_id)
        if canned is None:
            return {"evidence": body.model_dump(), "facts": [], "rejected_facts": [], "needs_review": True}
        return canned["response"]
    with db.session() as conn:
        _known(conn, case_id)
        ev = _new_evidence(conn, case_id, body.text, body.from_role, body.date, body.to_role)
    return {"evidence": ev, **extractor.extract_with_report(ev)}


def _store_evidence(conn, case_id: str, ev: dict, file_path: str | None = None) -> dict:
    before = pipeline.refresh(conn, case_id)          # save today's actions first, so none is lost
    db.add_evidence(conn, ev, added_by=USER, file_path=file_path)
    db.extract_pending(conn)
    after = pipeline.refresh(conn, case_id)
    n = sum(1 for f in after["facts"] if f["source_id"] == ev["evidence_id"])
    db.audit(conn, case_id, USER, "evidence_added",
             f"{ev['evidence_id']} from {ev['from_role']}: {n} facts" + (f" (file {file_path})" if file_path else ""),
             [ev["evidence_id"]])
    return {**after, "changed": pipeline.changes(before, after)}


@app.post("/api/cases/{case_id}/evidence")
def save_evidence(case_id: str, body: EvidenceIn):
    if not pipeline_mode():
        _mock_case(case_id)
        return MOCK["POST /api/cases/{id}/evidence"].get(case_id) or _mock_case(case_id)
    if not body.text.strip():
        raise HTTPException(400, "Evidence text is empty")
    with db.session() as conn:
        _known(conn, case_id)
        ev = _new_evidence(conn, case_id, body.text, body.from_role, body.date, body.to_role)
        return _store_evidence(conn, case_id, ev)


@app.post("/api/cases/{case_id}/evidence/upload")
async def upload_evidence(case_id: str, request: Request, filename: str, from_role: str, date: str,
                          to_role: str | None = None):
    """Upload a message file (.txt, .eml, .md or .pdf) as the raw request body. The file is kept in
    data/uploads/ (git-ignored); only its text and metadata go into the database. A PDF without a text
    layer (a scan) is rejected."""
    _needs_pipeline()
    ext = Path(filename).suffix.lower()
    if ext not in UPLOAD_TYPES:
        raise HTTPException(415, f"Only {', '.join(sorted(UPLOAD_TYPES))} files are accepted")
    raw = await request.body()
    if not raw or len(raw) > UPLOAD_MAX_BYTES:
        raise HTTPException(400, f"The file must be between 1 byte and {UPLOAD_MAX_BYTES} bytes")
    if ext == ".pdf":
        text = _pdf_text(raw)
    else:
        try:
            text = raw.decode("utf-8-sig").strip()
        except UnicodeDecodeError:
            raise HTTPException(400, "The file must be UTF-8 text")
    if not text:
        raise HTTPException(400, "The file has no text")
    with db.session() as conn:
        _known(conn, case_id)
        ev = _new_evidence(conn, case_id, text, from_role, date, to_role)
        ev["subject"] = "Uploaded: " + re.sub(r"[^\w .-]", "_", Path(filename).name)[:80]
        db.UPLOADS.mkdir(parents=True, exist_ok=True)
        stored = db.UPLOADS / f"{ev['evidence_id']}{ext}"           # never the user's file name as a path
        stored.write_bytes(raw)
        shown = stored.relative_to(ROOT).as_posix() if stored.is_relative_to(ROOT) else stored.as_posix()
        return _store_evidence(conn, case_id, ev, file_path=shown)


def _pdf_text(raw: bytes) -> str:
    import io

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(io.BytesIO(raw))
        text = " ".join((page.extract_text() or "") for page in reader.pages)
    except (PdfReadError, ValueError, KeyError, OSError):
        raise HTTPException(400, "This PDF could not be read. Upload the message as a text file instead.")
    text = " ".join(text.split())
    if not text:
        raise HTTPException(422, "This PDF has no text layer (it looks scanned). Paste the message text or "
                                 "upload a text file instead.")
    return text


@app.get("/api/cases/{case_id}/brief")
def progress_brief(case_id: str):
    """Progress Brief: a cited summary of this person's evidence (LLM, checked; template offline). Cached and
    regenerated when the person's evidence changes. It decides nothing."""
    _needs_pipeline()
    with db.session() as conn:
        _known(conn, case_id)
        c = pipeline.run_case(case_id, None, conn, explain=False)
        sig = brief.signature(c["evidence"])
        cached = db.get_brief(conn, case_id, sig)
        if cached:
            return cached
        out = brief.build(c, c["evidence"], c["facts"], c["as_of"])
        db.save_brief(conn, case_id, sig, out)
        return out


@app.post("/api/cases/{case_id}/ask")
def ask_about_person(case_id: str, body: AskIn):
    """Ask about this person: a cited answer from this person's evidence only (same agent as the brief).
    Read-only: nothing is stored or changed."""
    _needs_pipeline()
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(400, "Ask a question")
    if len(question) > 500:
        raise HTTPException(400, "Keep the question under 500 characters")
    with db.session() as conn:
        _known(conn, case_id)
        c = pipeline.run_case(case_id, None, conn, explain=False)
    return brief.ask(c, c["evidence"], c["facts"], question)


def _case_of_action(conn, action_id: str) -> str | None:
    found = db.action_case(conn, action_id)
    if found:
        return found
    m = re.fullmatch(r"AC-(.+)-(\d+)", action_id)
    if not m:
        return None
    case_id = next((c for c in db.case_ids(conn) if data.case_suffix(c) == m.group(1)), None)
    if case_id:
        pipeline.refresh(conn, case_id)        # stores the current actions with their ids
        return db.action_case(conn, action_id)
    return None


@app.post("/api/actions/{action_id}/decision")
def decide_action(action_id: str, body: ActionDecision):
    if body.decision not in ("approve", "reject"):
        raise HTTPException(400, "decision must be approve or reject")
    result_state = "approved" if body.decision == "approve" else "rejected"
    result = {"action_id": action_id, "state": result_state, "sent": False,
              "edited_text": body.edited_text, "note": "Simulated: logged, not sent"}
    if not pipeline_mode():
        return result
    with db.session() as conn:
        case_id = _case_of_action(conn, action_id)
        if case_id is None:
            raise HTTPException(404, f"Unknown action {action_id}")
        case = pipeline.run_case(case_id, None, conn, explain=False)
        action = next(a for a in case["actions"] if a["action_id"] == action_id)
        sources = sorted({s for f in case["flags"] if f["flag_id"] in action["flag_ids"] for s in f["source_ids"]})
        db.decide_action(conn, action_id, result_state, body.edited_text)
        db.audit(conn, case_id, USER, f"action_{result_state}",
                 f"{action_id}: {action['action']}" + (" (draft edited)" if body.edited_text else "") + "; not sent",
                 sources)
    return {**result, "case_id": case_id}


@app.post("/api/cases/{case_id}/readiness")
def decide_readiness(case_id: str, body: ReadinessDecision):
    """Kept for the mock contract only. New work uses POST /api/cases/{id}/validation (needs a source)."""
    case = _mock_case(case_id)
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
    _needs_pipeline()
    if not body.new_date:
        raise HTTPException(400, "new_date is required")
    new_date = _iso(body.new_date, "new_date")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(400, "A target change needs a reason")
    with db.session() as conn:
        _known(conn, case_id)
        old = pipeline.refresh(conn, case_id)["target_date"]
        db.add_target(conn, case_id, new_date, old, reason)
        db.audit(conn, case_id, USER, "target_adjusted", f"Target {old or '-'} -> {new_date}: {reason}", [])
        return pipeline.refresh(conn, case_id)


@app.post("/api/cases/{case_id}/validation")
def record_validation(case_id: str, body: ValidationIn):
    """Record a technical-owner validation: the final milestone, with its receipt (F2, R5)."""
    _needs_pipeline()
    rules = data.rules()
    if body.level not in rules["readiness_levels"]:
        raise HTTPException(400, f"level must be one of {rules['readiness_levels']}")
    if not body.source_id:
        raise HTTPException(400, "A validation needs a source: the Technical Lead or Technical Manager message")
    with db.session() as conn:
        _known(conn, case_id)
        case = pipeline.refresh(conn, case_id)
        ev = next((e for e in case["evidence"] if e["evidence_id"] == body.source_id), None)
        if ev is None:
            raise HTTPException(400, f"{body.source_id} is not evidence of {case_id}")
        owners = rules["forecast"]["technical_owner_roles"]
        if ev["from_role"] not in owners:
            raise HTTPException(400, f"{body.source_id} is from the {ev['from_role']}; only {' or '.join(owners)} can validate")
        note = (body.note or "").strip() or None
        db.add_validation(conn, case_id, body.level, body.source_id, note)
        db.audit(conn, case_id, USER, "validation_recorded",
                 f"{body.level}, validated by the {ev['from_role']} ({body.source_id})" + (f": {note}" if note else ""),
                 [body.source_id])
        return pipeline.refresh(conn, case_id)


@app.get("/api/knowledge")
def knowledge():
    if not pipeline_mode():
        return curator.knowledge_index(list(MOCK["GET /api/cases/{id}"].values()))
    with db.session() as conn:
        ids = [r[0] for r in conn.execute("SELECT DISTINCT case_id FROM facts WHERE type = 'doc_location'")]
        return curator.knowledge_index(pipeline.run_all(None, conn, ids))


@app.get("/api/agents")
def agents():
    return yaml.safe_load((ROOT / "config" / "agents.yaml").read_text(encoding="utf-8"))


# Frontend (mounted last so /api routes win)
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
