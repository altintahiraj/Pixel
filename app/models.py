"""Shared data models. Field names match data/mock_api.json and the API contract in the team doc."""
from typing import Literal

from pydantic import BaseModel

AccessState = Literal["requested", "approved", "usable"]
FlagType = Literal["BLOCKED", "UNANSWERED", "CONFLICT", "STALE", "MISSING"]
Severity = Literal["high", "medium", "low"]
ChecklistState = Literal["done", "missing", "blocked", "unknown"]
ActionState = Literal["proposed", "approved", "rejected"]


class Case(BaseModel):
    case_id: str
    employee: str
    start_date: str
    movement: str
    project: str | None
    manager: str | None
    tracker_status: str
    last_update: str


class Evidence(BaseModel):
    evidence_id: str
    case_id: str
    type: str  # tracker | email | check_in | tracker_note
    from_role: str
    to_role: str | None = None
    date: str
    subject: str
    text: str


class Fact(BaseModel):
    fact_id: str
    source_id: str
    type: str  # access_state | kt_progress | readiness_claim | role_info | request_open | doc_location | blocker
    subject: str
    value: str
    quote: str  # must appear word for word in the source text
    date: str | None = None


class Flag(BaseModel):
    flag_id: str
    type: FlagType
    severity: Severity
    reason: str
    source_ids: list[str]


class Action(BaseModel):
    action_id: str
    action: str
    owner_role: str
    owner_name: str | None = None
    due_date: str
    reason: str
    flag_ids: list[str]
    draft_text: str | None = None
    state: ActionState = "proposed"
