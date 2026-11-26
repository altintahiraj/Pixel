"""Loads tracker, evidence, requirements and rules from disk (the mocked integrations)."""
import csv
import json
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


@lru_cache
def rules() -> dict:
    return yaml.safe_load((ROOT / "config" / "rules.yaml").read_text(encoding="utf-8"))


def _clean(v: str):
    v = (v or "").strip()
    return None if v in ("", "-") else v


@lru_cache
def tracker() -> dict[str, dict]:
    """case_id -> case record. Blank or '-' becomes None."""
    with open(DATA / "tracker.csv", encoding="utf-8") as fh:
        return {r["case_id"]: {k: _clean(v) for k, v in r.items()} for r in csv.DictReader(fh)}


@lru_cache
def evidence_all() -> list[dict]:
    return json.loads((DATA / "evidence.json").read_text(encoding="utf-8"))


@lru_cache
def requirements() -> dict:
    return json.loads((DATA / "requirements.json").read_text(encoding="utf-8"))


def case_suffix(case_id: str) -> str:
    """Id suffix for tracker, flag and action ids: ONB-002 -> 002, SYN-0002 -> 0002 (never collide)."""
    return case_id.split("-", 1)[-1]


def tracker_evidence(case: dict) -> dict:
    """The tracker row itself, as an evidence item (the weakest source)."""
    return dict(evidence_id=f"TR-{case_suffix(case['case_id'])}", case_id=case["case_id"], type="tracker",
                from_role="Tracker", to_role=None, date=case["last_update"], subject="Tracker row",
                text=f"Status: {case['tracker_status']}. Project: {case['project'] or '-'}. "
                     f"Manager: {case['manager'] or '-'}. Start: {case['start_date']}. Movement: {case['movement']}.")


def evidence_for(case_id: str) -> list[dict]:
    case = tracker()[case_id]
    items = [tracker_evidence(case)] + [e for e in evidence_all() if e["case_id"] == case_id]
    return sorted(items, key=lambda e: e["date"])


def new_evidence(case_id: str, text: str, from_role: str, ev_date: str, to_role: str | None = None,
                 already_added: int = 0) -> dict:
    """Evidence pasted in the UI. Ids continue after the stored evidence and any evidence added before."""
    n = len(evidence_all()) + already_added + 1
    return dict(evidence_id=f"EV-{n:03d}", case_id=case_id, type="email", from_role=from_role,
                to_role=to_role, date=ev_date, subject="New evidence", text=text)
