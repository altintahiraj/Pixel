"""Progress Forecaster (rules only, no LLM).

Compares evidenced progress with an expected readiness date. Rules F1-F8 are in config/agents.yaml;
all numbers come from rules.yaml `forecast`.

  F1 Milestones M1-M5. A milestone is reached only with a receipt (source_id + quote). No implied
     milestones: one without a receipt is "no_evidence" (due) or "pending" (not due yet).
  F2 M1 needs every system's latest access state to be usable. M5 is reached only by a recorded
     technical-owner validation (Technical Lead or Technical Manager source). Only a validation at a ready
     level (rules.yaml forecast.ready_levels) drives pace; it ends the forecast (projected = validation date).
  F3 Target date: the user's latest adjustment, else a recorded expected readiness date, else the plan
     (start date + plan working days; plan by project/role override, movement, or default).
  F4 Expected date of each milestone: M1 start + m1_working_days, others start + share of the plan.
     A user adjustment re-baselines: all expected dates move by the working days the target moved.
  F5 Pace uses only evidenced milestones: behind = working days past the expected date of the next
     milestone after the furthest reached one; ahead = how early the furthest reached one came.
     Projected readiness date = target date -/+ those working days.
  F6 cant_tell when stale, project or start date missing, or only the tracker speaks. Blocked access is
     always behind (clearly). Self-reported progress can never make pace "ahead" (capped at on_track).
  F7 Every pace comes with reasons (flag reasons and milestone reasons) and their source ids.
  F8 suggested_adjustment is only ever proposed; the target changes only when the user adjusts it.
"""
from datetime import date, datetime, timedelta

from app.agents.validator import current_facts, working_days_between

MILESTONES = [
    ("M1", "Access usable"),
    ("M2", "Shadowing"),
    ("M3", "Supported execution"),
    ("M4", "Independent execution"),
    ("M5", "Technical-owner validation"),
]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def shift_working_days(start: date, n: int) -> date:
    """Move n working days forward (n > 0) or back (n < 0), skipping weekends."""
    step = 1 if n >= 0 else -1
    d, left = start, abs(n)
    while left:
        d += timedelta(days=step)
        if d.weekday() < 5:
            left -= 1
    return d


def signed_working_days(a: date, b: date) -> int:
    """Working days from a to b; negative when b is before a."""
    return working_days_between(a, b) if b >= a else -working_days_between(b, a)


def fmt(iso: str | None) -> str:
    return _d(iso).strftime("%d %b %Y") if iso else "-"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def plan_for(case: dict, facts: list[dict], rules: dict) -> tuple[int, str]:
    """F3 plan length in working days and where it comes from."""
    fc = rules["forecast"]
    project = (case.get("project") or "").strip().lower()
    roles = {f["value"].strip().lower() for f in facts if f["type"] == "role_info"}
    best = None
    for o in fc.get("plan_overrides") or []:
        p, r = (o.get("project") or "").strip().lower(), (o.get("role") or "").strip().lower()
        if not (p or r) or (p and p != project) or (r and r not in roles):
            continue
        score = (2 if r else 0) + (1 if p else 0)
        if best is None or score > best[0]:
            best = (score, o)
    if best:
        o = best[1]
        label = " / ".join(x for x in (o.get("project"), o.get("role")) if x)
        return int(o["working_days"]), f"plan for {label}"
    movement = case.get("movement")
    if movement in (fc.get("plan_by_movement") or {}):
        return int(fc["plan_by_movement"][movement]), f"{movement} plan"
    return int(fc["default_plan_working_days"]), "default plan"


def _parse_date(value: str) -> str | None:
    for f in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d-%b-%y"):
        try:
            return datetime.strptime(value.strip(), f).date().isoformat()
        except ValueError:
            pass
    return None


def forecast(case: dict, evidence: list[dict], facts: list[dict], flags: list[dict],
             validations: list[dict], adjustments: list[dict], as_of: str, rules: dict) -> dict:
    fc = rules["forecast"]
    tol, slight_max = fc["on_track_tolerance_working_days"], fc["slightly_behind_max_working_days"]
    role_of = {e["evidence_id"]: e.get("from_role") for e in evidence}
    tracker_ids = [e["evidence_id"] for e in evidence if e["type"] == "tracker"]
    start = case.get("start_date")
    plan_days, plan_basis = plan_for(case, facts, rules)

    # ---------- F3 target date ----------
    # Baseline: a recorded expected readiness date (the plan then spans start -> that date), else the plan.
    # A user adjustment re-baselines: every expected milestone date moves by the same working days.
    target, target_source, target_ids, moved = None, None, [], 0
    date_facts = [(f, _parse_date(f["value"])) for f in facts if f["type"] == "readiness_date"]
    date_facts = [(f, d) for f, d in date_facts if d]
    if date_facts:
        f, target = date_facts[-1]
        target_source, target_ids = "evidence", [f["source_id"]]
        if start and target > start:
            plan_days, plan_basis = working_days_between(_d(start), _d(target)), "recorded readiness date"
    elif start:
        target, target_source = shift_working_days(_d(start), plan_days).isoformat(), "default"
    if adjustments:
        new = adjustments[-1]["new_date"]
        if target:
            moved = signed_working_days(_d(target), _d(new))
        target, target_source = new, "adjusted"

    # ---------- F1, F2, F4 milestones ----------
    known = [f for f in current_facts(facts, evidence)
             if f.get("source_id") and f.get("quote") and (f.get("date") or "") <= as_of]

    def receipt(fs: list[dict]) -> dict:
        return dict(reached_date=max(f["date"] for f in fs), source_ids=sorted({f["source_id"] for f in fs}),
                    quote=fs[-1]["quote"],
                    self_reported=all(role_of.get(f["source_id"]) in fc["self_reported_roles"] for f in fs))

    kt = [f for f in known if f["type"] == "kt_progress"]
    access = [f for f in known if f["type"] == "access_state"]
    shadow = [f for f in kt if "shadow" in f"{f['subject']} {f['value']}".lower()]
    supported = [f for f in kt if "support" in f["value"].lower()]
    independent = [f for f in kt if "independent" in f["value"].lower()]
    open_items = [f for f in kt if any(w in f["value"].lower() for w in ("support", "open", "remaining"))]
    got: dict[str, dict] = {}
    if access and all(f["value"] == rules["access_done_state"] for f in access):
        got["M1"] = receipt(access)
    if shadow:
        got["M2"] = receipt(shadow)
    if supported:
        got["M3"] = receipt(supported)
    if independent:
        last_ind = max(f["date"] for f in independent)
        if not any(f["date"] >= last_ind for f in open_items):      # still supported on part -> not M4
            got["M4"] = receipt(independent)
    valid = [v for v in validations if v.get("date", "") <= as_of]
    if valid:
        v = valid[-1]
        got["M5"] = dict(reached_date=v["date"], source_ids=[v["source_id"]], quote=v["quote"],
                         self_reported=False, level=v["level"], by=v.get("by"))

    milestones = []
    for i, (mid, name) in enumerate(MILESTONES):
        expected = None
        if start:
            n = fc["m1_working_days"] if mid == "M1" else round(plan_days * fc["milestone_shares"][mid])
            expected = shift_working_days(shift_working_days(_d(start), n), moved).isoformat()
        r = got.get(mid)
        status = "reached" if r else ("no_evidence" if expected and expected <= as_of else "pending")
        milestones.append(dict(id=mid, name=name, expected_date=expected,
                               reached_date=r["reached_date"] if r else None,
                               source_ids=r["source_ids"] if r else [], quote=r["quote"] if r else None,
                               status=status, self_reported=bool(r and r["self_reported"]),
                               **({"level": r["level"]} if r and "level" in r else {})))
    reached = [m for m in milestones if m["status"] == "reached"]
    # A validation at a ready level ends the forecast; a lower level marks M5 but does not drive pace.
    ready_validated = bool(got.get("M5") and got["M5"]["level"] in fc["ready_levels"])
    for_pace = [m for m in reached if m["id"] != "M5" or ready_validated]

    # ---------- F6, F5 pace ----------
    reasons: list[dict] = []

    def reason(text, source_ids=(), kind="forecast", **extra):
        reasons.append(dict(text=text, source_ids=list(source_ids), kind=kind, **extra))

    def flag_reason(f):
        resolved = f.get("status") == "resolved"
        text = f"{f['reason']} ({f['resolution']})" if resolved and f.get("resolution") else f["reason"]
        reason(text, f.get("source_ids") or [], "flag", flag_id=f["flag_id"], type=f["type"], resolved=resolved)

    cant = [f for f in flags if f["type"] == "STALE"]
    for f in cant:
        flag_reason(f)
    v1 = next((f for f in flags if f.get("rule") == "V1"), None)
    if not case.get("project") or not start:
        if v1:
            flag_reason(v1)
        else:
            reason("Project or start date not recorded, so there is no plan to measure against", tracker_ids)
        cant.append(v1 or {})
    if all(e["type"] == "tracker" for e in evidence):
        reason("Only the tracker reports progress; no email or check-in confirms it", tracker_ids)
        cant.append({})

    pace, severity, days, shift, self_reported = "cant_tell", None, None, 0, False
    if not cant:
        furthest = for_pace[-1] if for_pace else None
        after = milestones[milestones.index(furthest) + 1:] if furthest else milestones
        nxt = next((m for m in after if m["status"] != "reached"), None)
        behind = working_days_between(_d(nxt["expected_date"]), _d(as_of)) \
            if nxt and nxt["expected_date"] and nxt["expected_date"] < as_of else 0
        blocked = [f for f in flags if f["type"] == "BLOCKED"]
        early = working_days_between(_d(furthest["reached_date"]), _d(furthest["expected_date"])) \
            if furthest and furthest["expected_date"] and furthest["reached_date"] < furthest["expected_date"] else 0
        self_reported = bool(furthest and furthest["self_reported"])
        for f in blocked:
            flag_reason(f)
        if nxt and behind:
            about = sorted({f["source_id"] for f in access}) if nxt["id"] == "M1" else []
            reason(f"{nxt['name']} was expected by {fmt(nxt['expected_date'])} and has no evidence yet "
                   f"({_plural(behind, 'working day')} overdue)", about, milestone_id=nxt["id"])
        if blocked or behind > tol:
            pace, days, shift = "behind", behind, behind
            severity = "clearly" if blocked or behind > slight_max else "slightly"
        elif early > tol and not self_reported:
            pace, days, shift = "ahead", early, -early
            reason(f"{furthest['name']} reached {fmt(furthest['reached_date'])}, "
                   f"{_plural(early, 'working day')} before the plan ({fmt(furthest['expected_date'])})",
                   furthest["source_ids"], milestone_id=furthest["id"])
        else:
            pace, days = "on_track", 0
            if furthest:
                reason(f"{furthest['name']} reached {fmt(furthest['reached_date'])} "
                       f"(plan: {fmt(furthest['expected_date'])})", furthest["source_ids"], milestone_id=furthest["id"])
            else:
                reason("No milestone is overdue yet")
        if self_reported:
            reason("Self-reported by the employee: cannot count as ahead until the technical owner validates it",
                   furthest["source_ids"], milestone_id=furthest["id"])

    # F7 context: missing milestones and the remaining flags
    for m in milestones:
        if m["status"] == "no_evidence" and not any(r.get("milestone_id") == m["id"] for r in reasons):
            reason(f"{m['name']}: no evidence (expected by {fmt(m['expected_date'])})", [], milestone_id=m["id"])
    for f in flags:
        if not any(r.get("flag_id") == f["flag_id"] for r in reasons):
            flag_reason(f)
    if target_source == "default":
        reason(f"No expected readiness date recorded: the target is the {plan_basis} "
               f"(start date + {plan_days} working days)", [])

    projected = shift_working_days(_d(target), shift).isoformat() if target and pace != "cant_tell" else None
    if ready_validated:
        m5 = got["M5"]
        projected = m5["reached_date"]
        reason(f"Readiness validated: {m5['level']}, by the {m5['by'] or 'technical owner'} on {fmt(m5['reached_date'])}",
               m5["source_ids"], milestone_id="M5")

    # ---------- F8 suggestion, never applied ----------
    suggestion = None
    if pace == "behind" and projected and target and projected > target:
        late = working_days_between(_d(target), _d(projected))
        if late > tol:
            drivers = [r["text"] for r in reasons if r["kind"] == "flag" or r.get("milestone_id")]
            suggestion = dict(new_date=projected, state="proposed",
                              reason=f"Projected {_plural(late, 'working day')} after the target"
                                     + (f": {drivers[0]}" if drivers else ""))

    return dict(as_of=as_of, target_date=target, target_source=target_source, target_source_ids=target_ids,
                target_reason=adjustments[-1].get("reason") if adjustments else None, ready_validated=ready_validated,
                validated_level=got["M5"]["level"] if "M5" in got else None,
                validated_date=got["M5"]["reached_date"] if "M5" in got else None,
                plan_working_days=plan_days, plan_basis=plan_basis, milestones=milestones,
                progress=dict(reached=len(reached), total=len(milestones)),
                pace=pace, pace_days=days, pace_severity=severity, pace_self_reported=self_reported,
                projected_ready_date=projected, reasons=reasons, suggested_adjustment=suggestion)
