"""Validator (rules only, no AI).

Input:  case record, its evidence, extracted facts, rules.yaml.
Output: (flags, checklist).

Each rule below is one numbered check; the rule number appears in docs/AGENT_SPEC.md.
  V1 required field blank                              -> MISSING
  V2 no activity for more than stale_after_days         -> STALE
  V3 access requested/approved but not usable           -> BLOCKED (per system)
  V4 blocked access whose message names no owner and no next follow-up date -> MISSING (per system;
     owner and date are read from the message with the rules.yaml access_follow_up patterns)
  V5 access mentioned but state unconfirmed             -> MISSING
  V6 request with no reply                              -> UNANSWERED
  V7 open item the employee or PMO is waiting for       -> MISSING
  V8 tracker says Blocked but no blocker evidence       -> MISSING
  V9 readiness claims disagree between sources          -> CONFLICT
  V10 readiness claimed but no readiness date            -> MISSING
  V11 progress claimed only by the tracker               -> MISSING
  V12 start date passed but still pre-onboarding         -> MISSING

Before any check, only the most recent access_state per system and request_open per subject
count (see current_facts); older ones are history and raise no flags.
"""
from app.data import case_suffix
import re
from datetime import date, datetime, timedelta


def _d(s: str) -> date:
    return date.fromisoformat(s)


def working_days_between(a: date, b: date) -> int:
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


LATEST_ONLY = ("access_state", "request_open")   # one current fact per subject; older ones are history


def current_facts(facts: list[dict], evidence: list[dict]) -> list[dict]:
    """Drop superseded access_state / request_open facts.

    For each (type, subject) only the most recent fact counts: latest date, then latest evidence
    (in evidence order), then latest position within that evidence. Older facts stay in the case
    history but raise no flags. Other fact types are returned unchanged, in their original order.
    """
    order = {e["evidence_id"]: i for i, e in enumerate(evidence)}
    ev_date = {e["evidence_id"]: e["date"] for e in evidence}
    latest: dict[tuple, tuple] = {}
    for i, f in enumerate(facts):
        if f["type"] not in LATEST_ONLY:
            continue
        key = (f["type"], f["subject"].strip().lower())
        rank = (f.get("date") or ev_date.get(f["source_id"], ""), order.get(f["source_id"], -1), i)
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, i)
    keep = {i for _, i in latest.values()}
    return [f for i, f in enumerate(facts) if f["type"] not in LATEST_ONLY or i in keep]


def _iso_date(text: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def access_followups(facts: list[dict], evidence: list[dict], rules: dict) -> dict[str, dict]:
    """V4 helper (rules only): for each system whose latest access state is not usable, the owner and the next
    follow-up date written in the message that reports it. {system: {owner, next_follow_up, source_id}}."""
    cfg = rules.get("access_follow_up") or {}
    owners = [re.compile(p) for p in cfg.get("owner_patterns", [])]
    dates = [re.compile(p) for p in cfg.get("follow_up_patterns", [])]
    text = {e["evidence_id"]: e.get("text", "") for e in evidence}
    systems = {f["subject"] for f in facts if f["type"] == "access_state"}
    out = {}
    for f in current_facts(facts, evidence):
        if f["type"] != "access_state" or f["value"] == rules["access_done_state"]:
            continue
        parts = re.split(r"(?<=[.!?])\s+", text.get(f["source_id"], ""))
        own = " ".join(s for s in parts if f["subject"] in s)
        generic = " ".join(s for s in parts if not any(name in s for name in systems))
        owner = follow = None
        for scope in (own, generic):      # the system's own sentences, then sentences that name no system
            owner = owner or next((m.group("owner") for r in owners for m in [r.search(scope)] if m), None)
            follow = follow or next((d for r in dates for m in [r.search(scope)] if m
                                     for d in [_iso_date(m.group("date"))] if d), None)
        out[f["subject"]] = dict(owner=owner, next_follow_up=follow, source_id=f["source_id"])
    return out


def validate(case: dict, evidence: list[dict], facts: list[dict], rules: dict) -> tuple[list[dict], list[dict]]:
    facts = current_facts(facts, evidence)
    today = _d(rules["reference_date"])
    th = rules["thresholds"]
    sev = rules["flag_severity"]
    by_id = {e["evidence_id"]: e for e in evidence}
    tr_id = next(e["evidence_id"] for e in evidence if e["type"] == "tracker")
    status_code = rules["tracker_status_map"].get(case["tracker_status"], "UNKNOWN")
    flags: list[dict] = []

    def add(ftype, reason, sources, severity=None, rule=""):
        flags.append(dict(flag_id=f"FL-{case_suffix(case['case_id'])}-{len(flags) + 1}", type=ftype,
                          severity=severity or sev[ftype], reason=reason, source_ids=sources, rule=rule))

    def of(ftype):
        return [f for f in facts if f["type"] == ftype]

    # V1 required fields
    missing = [f for f in rules["required_fields"] if not case.get(f)]
    if missing:
        add("MISSING", f"{', '.join(m.replace('_', ' ').capitalize() for m in missing)} not recorded",
            [tr_id], "high" if "project" in missing else "medium", "V1")

    # V2 staleness: last activity from tracker or any evidence
    last = max(_d(e["date"]) for e in evidence)
    idle = (today - last).days
    if idle > th["stale_after_days"]:
        add("STALE", f"No update for {idle} days; tracker status cannot be trusted",
            [tr_id] + [e["evidence_id"] for e in evidence if _d(e["date"]) == last and e["evidence_id"] != tr_id],
            "high" if idle > 2 * th["stale_after_days"] else "medium", "V2")

    # V3-V5 access
    started = _d(case["start_date"]) <= today
    blocked_access = []
    for f in of("access_state"):
        if f["value"] in ("requested", "approved") and started:
            requested = next((g for g in of("request_open") if f["subject"] in by_id[g["source_id"]]["text"]), None)
            since = (today - _d(requested["date"])).days if requested else None
            add("BLOCKED", f"{f['subject']} not usable ({f['value']})" + (f", {since} days after request" if since else ""),
                [f["source_id"]], rule="V3")
            blocked_access.append(f)
        elif f["value"] not in ("usable", "requested", "approved"):
            add("MISSING", f"{f['subject']}: state '{f['value']}' never confirmed as usable", [f["source_id"]], rule="V5")
    follow = access_followups(facts, evidence, rules)
    unowned = [f for f in blocked_access if not (follow.get(f["subject"], {}).get("owner")
                                                  or follow.get(f["subject"], {}).get("next_follow_up"))]
    if unowned:
        which = "the delayed accounts" if len(unowned) == len(blocked_access) else             ", ".join(dict.fromkeys(f["subject"] for f in unowned))
        add("MISSING", f"No owner or next follow-up date recorded for {which}",
            sorted({f["source_id"] for f in unowned}), rule="V4")

    # V6-V7 open requests
    for f in of("request_open"):
        src = by_id[f["source_id"]]
        if f["value"] == "unanswered":
            waited = working_days_between(_d(src["date"]), today)
            if waited >= th["unanswered_after_working_days"]:
                add("UNANSWERED", f"Request to {src.get('to_role') or 'recipient'} unanswered for "
                                  f"{(today - _d(src['date'])).days} days", [src["evidence_id"]], rule="V6")
            add("MISSING", f"Waiting for: {f['subject']}", [src["evidence_id"]], "high", "V7")
        elif f["value"] == "missing":
            add("MISSING", f"Not yet provided: {f['subject']}", [src["evidence_id"]], rule="V7")

    # V8 blocked without a reason
    if status_code == "BLOCKED" and not blocked_access and not of("blocker"):
        add("MISSING", "Tracker says Blocked but no reason or owner is recorded", [tr_id], "high", "V8")

    # V9-V10 readiness
    claims = of("readiness_claim")
    if len({c["value"] for c in claims}) > 1:
        who = ", ".join(f"{by_id[c['source_id']]['from_role']}: {c['value']}" for c in claims)
        add("CONFLICT", f"Readiness sources disagree ({who})", [c["source_id"] for c in claims], rule="V9")
    if claims and not of("readiness_date"):
        add("MISSING", "No date recorded for remaining KT or final readiness",
            sorted({c["source_id"] for c in claims}), "low", "V10")

    # V11 only the tracker speaks
    if len(evidence) == 1 and status_code not in ("PRE_ONBOARDING", "BLOCKED") and not missing:
        add("MISSING", "Only the tracker supports this status: no email or check-in confirms it", [tr_id], "low", "V11")

    # V12 started but still pre-onboarding
    if status_code == "PRE_ONBOARDING" and started:
        add("MISSING", "Start date passed but status is still Pre-Onboarding", [tr_id], "low", "V12")

    return flags, build_checklist(case, evidence, facts, flags, blocked_access)


def build_checklist(case, evidence, facts, flags, blocked_access) -> list[dict]:
    def of(t):
        return [f for f in facts if f["type"] == t]

    def src(fs):
        return sorted({f["source_id"] for f in fs})

    tr = [e["evidence_id"] for e in evidence if e["type"] == "tracker"]
    roles = {e["from_role"] for e in evidence}
    access = of("access_state")
    kt = of("kt_progress")
    claims = of("readiness_claim")
    items = []

    def item(iid, label, state, sources, note):
        items.append(dict(item_id=iid, label=label, state=state, source_ids=sources, note=note))

    item("start_movement", "Start date and movement type confirmed",
         "done" if case["start_date"] and case["movement"] else "missing", tr, f"{case['start_date']}, {case['movement']}")
    role = of("role_info")
    item("project_role", "Project and exact role confirmed",
         "done" if case["project"] and role else "missing", tr + src(role),
         f"Project {case['project']}" + ("" if role else "; exact role not recorded") if case["project"] else "Project not recorded")
    tl = "Technical Lead" in roles or "Technical Manager" in roles
    item("contacts", "Line Manager / Technical Lead / KT Owner identified",
         "done" if case["manager"] and tl else "missing", tr,
         ("Manager known" if case["manager"] else "No manager") + ("" if tl else "; Technical Lead missing"))
    item("systems_identified", "Required applications, accounts and permissions identified",
         "done" if access else "unknown", src(access), ", ".join(f["subject"] for f in access) or "No systems recorded")
    usable = [f for f in access if f["value"] == "usable"]
    item("access_tracked", "Access requests submitted and status tracked",
         "blocked" if blocked_access else ("done" if access and len(usable) == len(access) else "unknown"),
         src(access), f"{len(usable)} of {len(access)} usable" if access else "No access evidence")
    item("kt_topics", "KT topics and learning activities agreed",
         "done" if kt else "unknown", src(kt), "KT progress reported" if kt else "No KT evidence")
    item("execution_evidence", "Shadowing / supported / independent execution evidence captured",
         "done" if kt else "unknown", src(kt), "; ".join(f"{f['subject']}: {f['value']}" for f in kt) or "No observed evidence")
    dates = of("readiness_date")
    item("readiness_date", "Expected readiness date recorded",
         "done" if dates else ("missing" if claims or kt else "unknown"), src(dates), "Recorded" if dates else "No date")
    item("readiness_validated", "Final readiness status validated by the technical owner",
         "missing" if claims or kt else "unknown", src(claims), "Pending Technical Lead confirmation" if claims or kt else "Not started")
    docs = of("doc_location")
    item("docs_location", "Reusable KT documents or approved project-folder location recorded",
         "done" if docs else "unknown", src(docs), docs[0]["value"] if docs else "No location recorded")
    unowned = [f for f in flags if f["rule"] in ("V4", "V8")]
    blocked = [f for f in flags if f["type"] == "BLOCKED"]
    state, note = ("missing", "Blocker without owner or follow-up date") if unowned else         (("blocked", "Owner or follow-up date recorded; not closed yet") if blocked else ("done", "No open blockers"))
    item("blockers_owned", "Open blockers assigned to an owner and followed to closure", state,
         sorted({s for f in unowned + blocked for s in f["source_ids"]}), note)
    return items
