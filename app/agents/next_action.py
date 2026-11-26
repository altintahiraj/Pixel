"""Next-Action Planner (rules only, no AI).

Input:  case record, validator flags, readiness suggestion (app.agents.readiness.assess, may be None),
        rules.yaml, the case evidence (roles, recipients, dates) and the extracted facts (access quotes).
Output: action cards (data/mock_api.json "actions"; extra fields are additions only):
  {action_id, action, owner_role, owner_name, due_date, reason, flag_ids, draft_text, state="proposed",
   kind, severity, rule, draft_source}

Rules (config/agents.yaml, id "planner"; values in rules.yaml "planner", "thresholds", "actions_by_flag"):
  P1 One action per owner and problem; related flags are grouped. Flags are taken in this order, each
     step only from the flags not yet planned:
       a. one action per BLOCKED system (several BLOCKED flags for the same system share it); the V4 flag (no owner for the delayed accounts) joins the
          actions whose owner is unknown, or all blocked actions when every owner is known;
       b. one escalation per UNANSWERED request, to its evidence's to_role; MISSING flags from the same
          evidence, and V1 flags whose missing field the request already asks for, are grouped with it;
       c. one action per CONFLICT: inform the lower authority (every role below the highest in
          rules.readiness_authority) that the higher authority's assessment stands;
       d. a pending readiness suggestion: ask the Technical Lead to confirm it and set a date. The action
          resolves the readiness-date flags (V10, MISSING flags about readiness); without one it references
          the suggestion's CONFLICT flag; without any flag no card is made (the pending Technical Lead
          decision is already shown on the readiness card). No Technical Lead in the case evidence ->
          the line manager is asked to name one and schedule it;
       e. everything else: one "request update" to the line manager.
  P2 Unknown owner -> rules.fallback_owner_role (PMO Coordinator): no manager recorded, or a blocked
     system waiting on someone the evidence does not name (planner.blocked_owner_unknown_markers).
  P3 Due in 1 working day when any grouped flag is high severity, otherwise 2, counted from the scenario
     date (rules.reference_date, or the latest evidence date when newer), skipping weekends.

Every card is "proposed": nothing is sent or changed until a human approves it. draft_text is a fixed
template here; the Follow-up Writer replaces it with an LLM draft.
"""
from app.agents import validator
from app.data import case_suffix
from datetime import date, timedelta


def add_working_days(start: date, n: int) -> date:
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def scenario_date(rules: dict, evidence: list[dict]) -> date:
    dates = [rules["reference_date"]] + [e["date"] for e in evidence if e.get("date")]
    return date.fromisoformat(max(dates))


def _first(name: str | None) -> str | None:
    return name.split()[0] if name else None


def _draft(owner_name: str | None, owner_role: str, case: dict, reason: str, ask: str) -> str:
    greeting = f"Hi {_first(owner_name)}," if owner_name else \
        ("Hello," if owner_role == "PMO Coordinator" else f"Hello {owner_role},")
    project = f" ({case['project']})" if case.get("project") else ""
    return (f"{greeting}\n\nRegarding {case['employee']}{project}: {reason}. {ask}\n\n"
            f"Thanks,\nPMO Coordinator")


def propose(case: dict, flags: list[dict], readiness: dict | None, rules: dict,
            evidence: list[dict] = (), facts: list[dict] = ()) -> list[dict]:
    pl = rules["planner"]
    kinds = rules["actions_by_flag"]
    fallback = rules["fallback_owner_role"]
    authority = rules["readiness_authority"]
    sev_rank = {s: i for i, s in enumerate(pl["severity_order"])}
    by_id = {e["evidence_id"]: e for e in evidence}
    manager = case.get("manager")
    emp = _first(case["employee"])
    start = scenario_date(rules, evidence)
    left = list(flags)          # flags not yet planned, in validator order
    actions: list[dict] = []

    def take(selected):
        for f in selected:
            if f in left:
                left.remove(f)
        return selected

    def name_for(role: str) -> str | None:
        return manager if role == pl["manager_role"] else None

    def add(kind, rule, action, owner_role, owner_name, group, ask):
        severity = max((f["severity"] for f in group), key=lambda s: sev_rank.get(s, 0))
        # P3 due date on working days
        days = rules["thresholds"]["high_severity_action_due_working_days"] if severity == "high" \
            else rules["thresholds"]["default_action_due_working_days"]
        reason = "; ".join(f["reason"].rstrip(".") for f in group)
        actions.append(dict(
            action_id=f"AC-{case_suffix(case['case_id'])}-{len(actions) + 1}", action=action,
            owner_role=owner_role, owner_name=owner_name,
            due_date=add_working_days(start, days).isoformat(), reason=reason,
            flag_ids=[f["flag_id"] for f in group],
            draft_text=_draft(owner_name, owner_role, case, reason, ask), state="proposed",
            kind=kind, severity=severity, rule=rule, draft_source="template", request=ask))

    # P1a one action per blocked system; P2 approver not named -> PMO Coordinator
    blocked = [f for f in left if f["type"] == "BLOCKED"]
    v4 = [f for f in left if f.get("rule") == "V4"]
    take(blocked + v4)
    follow = validator.access_followups(facts, evidence, rules)
    plans = []
    for f in blocked:
        fact = next((x for x in facts if x["type"] == "access_state" and x["source_id"] in f["source_ids"]
                     and f["reason"].startswith(x["subject"] + " ")), None)
        system = fact["subject"] if fact else f["reason"].split(" not usable")[0]
        quote = (fact or {}).get("quote", "").lower()
        named = follow.get(system, {}).get("owner")
        if named:                # V4: the message names the owner
            owner, known = named, True
        elif any(m in quote for m in pl["blocked_owner_unknown_markers"]):
            owner, known = fallback, False
        else:
            reporter = by_id.get(f["source_ids"][0], {}).get("from_role")
            owner, known = (reporter, True) if reporter else (fallback, False)
        same = next((p for p in plans if p[1] == system), None)
        if same:                 # several BLOCKED flags for one system -> one action (P1)
            same[0].append(f)
            continue
        plans.append(([f], system, owner, known))
    unknown_any = any(not known for *_, known in plans)
    for fs, system, owner, known in plans:
        group = fs + [g for g in v4 if not known or not unknown_any]
        if known:
            action = f"Chase {system} access for {emp} with {owner}"
            ask = f"Could you make {system} usable, or share a ticket number and an expected date?"
        else:
            action = f"Find who must approve {system} for {emp} and get the access approved"
            ask = f"Could you approve {system} access, or tell us who the approver is?"
        add(kinds["BLOCKED"], "P1", action, owner, name_for(owner), group, ask)
    if v4 and not plans:
        left.extend(v4)  # cannot happen with the current validator; keep the flag for P1e

    # P1b escalate each unanswered request to its recipient, with the missing items it asked for
    for f in [f for f in left if f["type"] == "UNANSWERED"]:
        src = by_id.get(f["source_ids"][0], {})
        role = src.get("to_role") or fallback
        text = src.get("text", "").lower()
        related = [g for g in left if g["type"] == "MISSING" and (
            set(g["source_ids"]) & set(f["source_ids"]) or
            (g.get("rule") == "V1" and any(r in text for r in rules["required_fields"] if not case.get(r))))]
        group = take([g for g in left if g in related or g is f])
        cc = f", copying {manager}" if manager and role != pl["manager_role"] else ""
        add(kinds["UNANSWERED"], "P1", f"Escalate the unanswered request about {emp} to the {role}{cc}",
            role, name_for(role), group, "Could you reply to the earlier request?")

    # P1c inform the lower authority that the higher authority's assessment stands
    for f in [f for f in left if f["type"] == "CONFLICT"]:
        roles = [by_id[s]["from_role"] for s in f["source_ids"] if s in by_id]
        ranked = sorted({r for r in roles if r in authority}, key=authority.index)
        top = ranked[0] if ranked else None
        lower = [r for r in dict.fromkeys(roles) if r != top] or [fallback]
        take([f])
        level = f" ({readiness['suggested_level']})" if readiness and readiness.get("authority") == top else ""
        for role in lower:
            owner = role if role in authority and role != "Tracker" else fallback
            who = name_for(owner) or f"the {owner}"
            add(kinds["CONFLICT"], "P1", f"Tell {who} that the {top} assessment{level} stands and onboarding stays open",
                owner, name_for(owner), [f], "Nothing is needed from you for now; this is for your information.")

    # P1d pending readiness: ask the Technical Lead to confirm and set a date
    if readiness and (readiness.get("tl_decision") or {}).get("state", "pending") == "pending":
        group = take([g for g in left if g["type"] == "MISSING" and
                      (g.get("rule") == "V10" or "readiness" in g["reason"].lower())])
        if not group:
            group = [g for g in flags if g["flag_id"] in (readiness.get("flag_ids") or [])]
        if group:
            level = readiness["suggested_level"]
            tl = pl["technical_lead_role"]
            if any(e.get("from_role") == tl for e in evidence):
                add(pl["readiness_action"], "P1", f"Ask the {tl} to confirm {emp}'s readiness ({level}) and set a date",
                    tl, None, group, f"Could you confirm {level} or override it, and give a target date?")
            else:
                owner = pl["manager_role"] if manager else fallback
                who = manager or "the project"
                add(pl["readiness_action"], "P1",
                    f"Ask {who} to name {emp}'s {tl} and schedule the final readiness review",
                    owner, name_for(owner) if manager else None, group,
                    f"Could you tell us the {tl} and schedule the readiness review?")

    # P1e everything else: one request update to the line manager; P2 no manager -> PMO Coordinator
    if left:
        group = take(list(left))
        if manager:
            add(pl["remaining_action"], "P1", f"Ask {manager} for a current update on {emp}",
                pl["manager_role"], manager, group, "Could you send a current update?")
        else:
            add(pl["remaining_action"], "P2", f"Identify {emp}'s line manager and get a current update",
                fallback, None, group, "Who is the line manager, and what is the current status?")

    return actions
