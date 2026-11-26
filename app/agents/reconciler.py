"""Status Reconciler (hybrid: rules decide, the LLM only words the explanation).

Input:  case record, validator flags, readiness suggestion (app.agents.readiness.assess, may be None), rules.yaml.
Output: {evidence_status, confidence, status_explanation, rule, explanation_source}.

Rules (config/agents.yaml, id "reconciler"; values in rules.yaml "status_rules"), first match wins:
  S1 Any BLOCKED flag, or V8 (tracker says Blocked with no reason) -> "Blocked".
     Confidence high when a blocker comes from evidence, low when only the tracker says so.
  S2 V1 (required field blank), STALE, UNANSWERED or V12 (missed start) -> "Can't judge yet".
     Confidence low when STALE, UNANSWERED or the project is missing; otherwise medium.
  S3 Readiness suggestion -> its level (medium if a CONFLICT exists or the suggestion is self-reported,
     else high). Without a suggestion, the tracker stage with low confidence, but only if that stage is
     one of the valid statuses (rules.readiness_levels + rules.special_statuses, the 7 statuses of
     /api/meta). Any other stage (e.g. "On Track") -> "Can't judge yet", low: only the tracker reports it.
  S4 The LLM writes only status_explanation. Status and confidence are fixed before it is called and
     are never read back from its answer. Any LLM error -> template built from the flag reasons.
"""
from app.data import case_suffix
from app import llm


def _tracker_id(case: dict) -> str:
    return f"TR-{case_suffix(case['case_id'])}"


def valid_statuses(rules: dict) -> list[str]:
    """The statuses the product may show: readiness levels plus the special statuses (Blocked, Can't judge yet)."""
    return list(rules["readiness_levels"]) + list(rules["special_statuses"].values())


def _tracker_only_stage(case: dict, readiness: dict | None, status: str, rule: str) -> bool:
    """True when S3 replaced a tracker stage that is not a valid status."""
    return rule == "S3" and not readiness and status != case["tracker_status"]


def decide(case: dict, flags: list[dict], readiness: dict | None, rules: dict) -> tuple[str, str, str]:
    """Return (evidence_status, confidence, rule id). Pure rules, no LLM."""
    sr = rules["status_rules"]
    tracker_id = _tracker_id(case)

    # S1 blocked access, or tracker "Blocked" with no reason (V8)
    blocked = [f for f in flags if f["type"] == "BLOCKED"]
    v8 = [f for f in flags if f.get("rule") == "V8"]
    if blocked or v8:
        from_evidence = any(s != tracker_id for f in blocked for s in f["source_ids"])
        conf = sr["S1"]["confidence_from_evidence"] if from_evidence else sr["S1"]["confidence_tracker_only"]
        return sr["S1"]["status"], conf, "S1"

    # S2 missing core fields, stale, unanswered or missed start
    s2 = sr["S2"]
    hits = [f for f in flags if f["type"] in s2["flag_types"] or f.get("rule") in s2["flag_rules"]]
    if hits:
        low_when = set(s2["confidence_low_when"])
        low = any(f["type"] in low_when for f in hits) or ("project_missing" in low_when and not case.get("project"))
        return s2["status"], "low" if low else s2["confidence"], "S2"

    # S3 readiness suggestion, else the tracker stage
    s3 = sr["S3"]
    if readiness:
        conflict = bool(readiness.get("flag_ids")) or any(f["type"] == "CONFLICT" for f in flags)
        conf = s3["confidence_conflict_or_self_reported"] if conflict or readiness.get("self_reported") \
            else s3["confidence_readiness"]
        return readiness["suggested_level"], conf, "S3"
    if case["tracker_status"] in valid_statuses(rules):
        return case["tracker_status"], s3["confidence_tracker_stage"], "S3"
    return s3["unknown_stage_status"], s3["unknown_stage_confidence"], "S3"


def template_explanation(case: dict, flags: list[dict], readiness: dict | None, status: str, rule: str) -> str:
    """Deterministic one-to-two sentence explanation, using only case fields and flag reasons."""
    reasons = [f["reason"].rstrip(".") for f in flags if f["reason"].strip()]
    tracker = f"Tracker says {case['tracker_status']}"
    if rule == "S3" and readiness:
        text = f"{tracker}; evidence suggests {status} ({readiness['authority']}). {readiness['basis']}"
        if reasons:
            text += " Open points: " + "; ".join(reasons) + "."
        return text
    if _tracker_only_stage(case, readiness, status, rule):
        text = f"Only the tracker reports '{case['tracker_status']}'; no evidence confirms it."
        if reasons:
            text += " " + "; ".join(reasons) + "."
        return text
    if rule == "S3":
        text = f"{tracker}; no execution evidence confirms a readiness level, so the tracker stage is shown."
        if reasons:
            text += " " + "; ".join(reasons) + "."
        return text
    lead = f"Status is {status}" if case["tracker_status"] == status else f"{tracker}, but evidence shows {status}"
    return f"{lead}. " + ". ".join(r[0].upper() + r[1:] for r in reasons) + "."


def _prompt(case: dict, flags: list[dict], readiness: dict | None, status: str, confidence: str,
            rule: str = "") -> str:
    lines = [
        "You explain an onboarding status to a PMO Coordinator. The status and confidence are already decided;",
        "do not change them, do not add any fact, name, date or promise that is not listed below.",
        'Write ONE or TWO short plain sentences. Answer JSON only: {"explanation": "..."}',
        "",
        f"Employee: {case['employee']}",
        f"Project: {case.get('project') or 'not recorded'}",
        f"Start date: {case['start_date']}",
        f"Tracker status: {case['tracker_status']} (last update {case['last_update']})",
        f"Evidence status: {status} (confidence {confidence})",
    ]
    if readiness:
        lines.append(f"Readiness suggestion: {readiness['suggested_level']} from {readiness['authority']}. "
                     f"Basis: {readiness['basis']}")
    if _tracker_only_stage(case, readiness, status, rule):
        lines.append(f"Note: only the tracker reports '{case['tracker_status']}'; no evidence confirms it, "
                     "so the case cannot be judged yet. Say this.")
    lines.append("Flags:")
    lines += [f"- {f['type']}: {f['reason']}" for f in flags] or ["- none"]
    return "\n".join(lines)


def reconcile(case: dict, flags: list[dict], readiness: dict | None, rules: dict) -> dict:
    status, confidence, rule = decide(case, flags, readiness, rules)

    # S4 the LLM only writes the explanation; anything unusable falls back to the template
    source = "template"
    explanation = template_explanation(case, flags, readiness, status, rule)
    try:
        answer = llm.complete_json(_prompt(case, flags, readiness, status, confidence, rule), '{"explanation": str}')
        text = answer.get("explanation") if isinstance(answer, dict) else None
        if isinstance(text, str) and text.strip():
            explanation, source = text.strip(), "llm"
    except Exception:
        pass

    return dict(evidence_status=status, confidence=confidence, status_explanation=explanation,
                rule=rule, explanation_source=source)
