"""Readiness Assessor (rules only, no AI).

Input:  extracted facts, validator flags, the case evidence (for each source's from_role), rules.yaml.
Output: a readiness suggestion, or None when the evidence does not support one.

Rules (config/agents.yaml, id "readiness"):
  R1 Readiness claims are ranked by rules.readiness_authority (Technical Lead > Technical Manager >
     Line Manager > Employee > Tracker). The highest-ranked claim that names a known readiness level wins.
  R2 Without a claim, kt_progress decides: independent on part of the scope and supported on the rest
     = "Partially Ready". Supported only = "Supported"; independent only = "Ready with Support"
     (evidence alone never suggests full "Ready"; that is for the Technical Lead).
  R3 No suggestion from shadowing alone or from training counts (done/open topics) -> None.
  R4 A suggestion is never final: tl_decision.state is always "pending" here.
  R5 Only the technical owner (rules forecast.technical_owner_roles: Technical Lead, Technical Manager) can
     suggest a ready level (forecast.ready_levels: Ready, Ready with Support). From anyone else such a level
     is capped at "Partially Ready", and the basis says so.

Output shape (data/mock_api.json "readiness"; extra fields are additions only):
  {suggested_level, basis, source_ids, tl_decision: {state, level, reason, by, date},
   authority, rule, fact_ids, self_reported, flag_ids}
"""

SELF_REPORTED = ("Employee", "Tracker")


def _execution_kind(fact: dict) -> str | None:
    """Classify one kt_progress fact as observed execution, or None for training counts / unknown."""
    text = f"{fact['value']} {fact['subject']}".lower()
    if "independent" in fact["value"].lower():
        return "independent"
    if "support" in fact["value"].lower():
        return "supported"
    if "shadow" in text:
        return "shadowing"
    return None  # e.g. "done", "open", "2 complex scenarios open": training counts (R3)


def _pending() -> dict:
    return dict(state="pending", level=None, reason=None, by=None, date=None)  # R4


def assess(facts: list[dict], flags: list[dict], evidence: list[dict], rules: dict) -> dict | None:
    authority = rules["readiness_authority"]
    levels = {lvl.lower(): lvl for lvl in rules["readiness_levels"]}
    role_of = {e["evidence_id"]: e.get("from_role") for e in evidence}
    conflict_ids = [f["flag_id"] for f in flags if f["type"] == "CONFLICT"]
    kt = [f for f in facts if f["type"] == "kt_progress"]

    def rank(fact):
        role = role_of.get(fact["source_id"])
        return authority.index(role) if role in authority else None

    # R1 readiness claims: highest authority wins; ties broken by the latest date.
    # Claims from roles outside readiness_authority, or with a value that is not a readiness level
    # (e.g. "Closed / independent"), never become the suggestion; the Validator still flags the conflict (V9).
    claims = [c for c in facts if c["type"] == "readiness_claim"
              and rank(c) is not None and c["value"].strip().lower() in levels]
    if claims:
        claims.sort(key=lambda c: c.get("date") or "", reverse=True)  # latest first
        best = min(claims, key=rank)                                   # min keeps the first of equal rank
        role = role_of[best["source_id"]]
        level = levels[best["value"].strip().lower()]
        support = [f for f in kt if f["source_id"] == best["source_id"]]
        basis = f"{role} classifies as {level}."
        if support:
            basis += " " + "; ".join(f"{f['subject']}: {f['value']}" for f in support) + "."
        used = [best] + support
        level, basis = _cap(level, basis, role, rules)
        return _suggestion(level, basis, used, role, "R1", conflict_ids)

    # R2 / R3 execution evidence from kt_progress
    kinds: dict[str, list[dict]] = {}
    for f in kt:
        k = _execution_kind(f)
        if k:
            kinds.setdefault(k, []).append(f)
    indep, supp = kinds.get("independent", []), kinds.get("supported", [])
    if not indep and not supp:
        return None  # R3 shadowing alone, training counts or no execution evidence

    if indep and supp:
        level = "Partially Ready"  # R2
    elif supp:
        level = "Supported"
    else:
        level = "Ready with Support"
    used = indep + supp
    roles = [role_of.get(f["source_id"]) for f in used]
    ranked = [r for r in roles if r in authority]
    role = min(ranked, key=authority.index) if ranked else "Tracker"
    parts = [f"Independent on {f['subject'][0].lower() + f['subject'][1:]}" for f in indep] + \
            [f"supported on {f['subject'][0].lower() + f['subject'][1:]}" for f in supp]
    basis = "; ".join(parts) + "."
    basis = basis[0].upper() + basis[1:]
    if role in SELF_REPORTED:
        basis += " Self-reported, needs technical-owner validation."
    level, basis = _cap(level, basis, role, rules)
    return _suggestion(level, basis, used, role, "R2", conflict_ids)


CAPPED_LEVEL = "Partially Ready"


def _cap(level: str, basis: str, role: str, rules: dict) -> tuple[str, str]:
    """R5 a ready level only from the technical owner."""
    fc = rules["forecast"]
    if level in fc["ready_levels"] and role not in fc["technical_owner_roles"]:
        return CAPPED_LEVEL, (f"{basis} {role} reports {level}; capped at {CAPPED_LEVEL} because only the "
                              f"technical owner can set {' or '.join(fc['ready_levels'])}.")
    return level, basis


def _suggestion(level, basis, used, role, rule, conflict_ids) -> dict:
    return dict(
        suggested_level=level,
        basis=basis,
        source_ids=sorted({f["source_id"] for f in used}),
        tl_decision=_pending(),
        authority=role,
        rule=rule,
        fact_ids=[f["fact_id"] for f in used],
        self_reported=role in SELF_REPORTED,
        flag_ids=conflict_ids,
    )
