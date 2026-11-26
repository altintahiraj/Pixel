"""Saved decisions: added evidence, action decisions, technical-owner validations, target adjustments, audit.

Kept in data/state.json for now (git-ignored; SQLite comes later). PIXEL_STATE overrides the path (tests).
"""
import json
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS = ("evidence", "action_decisions", "validations", "targets", "audit")
USER = "Business Owner"


def path() -> Path:
    return Path(os.getenv("PIXEL_STATE") or ROOT / "data" / "state.json")


def load() -> dict:
    p = path()
    s = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {k: s.get(k, {}) for k in KEYS}


def save(s: dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
    tmp.replace(p)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def audit(s: dict, case_id: str, actor: str, event: str, detail: str, source_ids=()) -> dict:
    entry = dict(at=now(), actor=actor, event=event, detail=detail, source_ids=list(source_ids))
    s["audit"].setdefault(case_id, []).append(entry)
    return entry


def added_evidence_count(s: dict) -> int:
    return sum(len(v) for v in s["evidence"].values())
