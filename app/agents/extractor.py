"""Evidence Extractor (AI).

Input:  one evidence item (email, check-in, tracker note).
Output: facts, each with source_id and an exact quote from the source.

Rules (see docs/AGENT_SPEC.md, section 2):
  E1 The LLM only reads text and returns candidate facts as JSON. It decides nothing.
  E2 Every fact must quote the source word for word. A quote not found in the text is rejected.
  E3 Unknown fact types or values are rejected (schema check).
  E4 Invalid JSON is retried once; if it fails again the evidence is marked "needs manual review".
  E5 Tracker rows are already structured and are never sent to the LLM.
"""
import re

from app import llm

FACT_TYPES = {
    "access_state": "state of one system or account. value: requested | approved | usable | expected",
    "kt_progress": "what the person can do or what training is done/open. value: shadowing | supported | independent | done | open",
    "readiness_claim": "someone's judgement of readiness. value: the level as stated, e.g. 'Ready with Support', 'Closed / independent'",
    "readiness_date": "a date for readiness or the readiness review. value: the date",
    "role_info": "the person's role, KT owner or contacts. value: the information",
    "request_open": "a request or question still waiting. value: requested | unanswered | missing",
    "doc_location": "where documents live. value: the folder path or link (never the document content)",
    "blocker": "something preventing progress. value: short description",
}

PROMPT = """You extract facts from one onboarding message. Return JSON only.

Message
- from: {from_role}
- to: {to_role}
- date: {date}
- subject: {subject}
- text: \"\"\"{text}\"\"\"

Fact types (use only these):
{types}

Return: {{"facts": [{{"type": "...", "subject": "...", "value": "...", "quote": "..."}}]}}

Rules:
- "quote" must be copied EXACTLY from the text, character for character, and be the shortest span that proves the fact.
- One fact per system, topic or request. Do not merge.
- Do not guess. If the text does not say it, do not output it.
- Do not judge readiness yourself; only record what the sender states.
- If nothing relevant is stated, return {{"facts": []}}."""

ALLOWED_VALUES = {
    "access_state": {"requested", "approved", "usable", "expected"},
    "request_open": {"requested", "unanswered", "missing"},
}


def build_prompt(evidence: dict) -> str:
    types = "\n".join(f"- {k}: {v}" for k, v in FACT_TYPES.items())
    return PROMPT.format(types=types, from_role=evidence.get("from_role"), to_role=evidence.get("to_role") or "-",
                         date=evidence.get("date"), subject=evidence.get("subject", ""), text=evidence["text"])


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def quote_is_valid(fact: dict, source_text: str) -> bool:
    q = fact.get("quote")
    return bool(q) and _norm(q) in _norm(source_text)


def check_fact(raw: dict, evidence: dict) -> str | None:
    """Returns a rejection reason, or None if the fact is acceptable."""
    if raw.get("type") not in FACT_TYPES:
        return f"unknown type {raw.get('type')!r}"                      # E3
    if not raw.get("subject") or not raw.get("value"):
        return "missing subject or value"                               # E3
    allowed = ALLOWED_VALUES.get(raw["type"])
    if allowed and raw["value"] not in allowed:
        return f"value {raw['value']!r} not allowed for {raw['type']}"  # E3
    if not quote_is_valid(raw, evidence["text"]):
        return "quote not found in source"                              # E2
    return None


def extract_with_report(evidence: dict, start_id: int = 1) -> dict:
    """Full result for the preview screen: accepted facts, rejected facts with reasons, review flag."""
    if evidence.get("type") == "tracker":                               # E5
        return {"facts": [], "rejected_facts": [], "needs_review": False}

    prompt = build_prompt(evidence)
    result = None
    for _ in range(2):                                                  # E4
        try:
            result = llm.complete_json(prompt)
            if isinstance(result, dict) and isinstance(result.get("facts"), list):
                break
        except Exception:   # invalid JSON, provider error, or no cached answer offline -> manual review
            result = None
    if not isinstance(result, dict) or not isinstance(result.get("facts"), list):
        return {"facts": [], "rejected_facts": [], "needs_review": True,
                "error": "LLM returned invalid output twice"}

    facts, rejected = [], []
    for raw in result["facts"]:
        reason = check_fact(raw, evidence)
        if reason:
            rejected.append({**raw, "reason": reason})
            continue
        facts.append(dict(fact_id=f"F-{evidence['evidence_id']}-{start_id + len(facts)}",
                          source_id=evidence["evidence_id"], type=raw["type"], subject=raw["subject"],
                          value=raw["value"], quote=raw["quote"], date=evidence["date"]))
    return {"facts": facts, "rejected_facts": rejected, "needs_review": True}


def extract(evidence: dict) -> list[dict]:
    return extract_with_report(evidence)["facts"]
