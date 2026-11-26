"""Progress Brief (LLM writes, rules check). Skill: summarize_evidence.

Input: only this person's messages and facts. doc_location facts (project-owned documents) are never sent:
they stay links in the case view. The LLM decides nothing; it only rewrites cited facts as short sentences.
Checks on every LLM sentence (B2-B3): it must cite evidence ids like [EV-003]; a sentence that cites no id,
or any id that is not this person's evidence, is dropped. A sentence with a date, or with a pace/status word,
that does not appear in its cited messages is dropped. Offline or on any LLM error: a dated bullet list of the
facts with their sources (template).
"""
import json
import re
from datetime import date

from app import llm

CITE = re.compile(r"\[((?:[A-Z]{2,3}-[\w-]+)(?:\s*,\s*[A-Z]{2,3}-[\w-]+)*)\]")
DATE = re.compile(r"\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
JUDGEMENTS = ["ahead", "behind", "on track", "at risk", "late", "delayed", "blocked", "ready", "on schedule"]

PROMPT = """Write a short progress brief about one person from the messages below. Return JSON only:
{{"paragraphs": [{{"text": "..."}}]}}
Rules:
- 1 to 3 short paragraphs, plain sentences.
- End EVERY sentence with the ids of the messages it uses, in brackets, e.g. "Nova VPN is active [EV-002]."
- Use only what the messages say. Do not add dates, judgements, pace or status that the messages do not state.
- Do not decide anything and do not recommend anything.

Person: {employee}
Messages:
{messages}
Facts already extracted:
{facts}"""


def _fmt(d: str | None) -> str:
    return date.fromisoformat(d).strftime("%d %b %Y") if d else "-"


def inputs(evidence: list[dict], facts: list[dict]) -> tuple[list[dict], list[dict]]:
    """B1 only this person's messages and facts; project-owned document references are left out."""
    messages = [e for e in evidence if e.get("type") != "tracker"]
    usable = [f for f in facts if f["type"] != "doc_location"]
    doc_sources = {f["source_id"] for f in facts if f["type"] == "doc_location"}
    # a message that only points to project documents is not summarised (its link stays in the case view)
    messages = [e for e in messages if e["evidence_id"] not in doc_sources
                or any(f["source_id"] == e["evidence_id"] for f in usable)]
    return messages, usable


def template(evidence: list[dict], facts: list[dict]) -> list[dict]:
    _, usable = inputs(evidence, facts)
    return [dict(text=f"{_fmt(f.get('date'))}: {f['subject']}: {f['value']} (\"{f['quote']}\")",
                 source_ids=[f["source_id"]]) for f in sorted(usable, key=lambda f: (f.get("date") or "", f["fact_id"]))]


def check_sentence(sentence: str, allowed: set[str], texts: dict[str, str]) -> tuple[str, list[str]] | None:
    """B2-B3 keep a sentence only if every cited id is this person's evidence and it adds no new date or judgement."""
    ids = [i.strip() for m in CITE.findall(sentence) for i in m.split(",")]
    if not ids or any(i not in allowed for i in ids):
        return None
    cited = " ".join(texts[i] for i in ids).lower()
    plain = re.sub(r"\s+([.!?,;])", r"\1", CITE.sub("", sentence)).strip()
    if any(d.lower() not in cited for d in DATE.findall(plain)):
        return None
    if any(re.search(rf"\b{w}\b", plain.lower()) and w not in cited for w in JUDGEMENTS):
        return None
    return plain, ids


def checked(paragraphs, evidence: list[dict]) -> list[dict]:
    allowed = {e["evidence_id"] for e in evidence}
    texts = {e["evidence_id"]: f"{e.get('text', '')} {_fmt(e.get('date'))} {e.get('date', '')}" for e in evidence}
    out = []
    for p in paragraphs if isinstance(paragraphs, list) else []:
        text = p.get("text") if isinstance(p, dict) else None
        if not isinstance(text, str):
            continue
        kept, ids = [], []
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])|(?<=\])\s+(?=[A-Z])", text.strip()):
            r = check_sentence(s, allowed, texts)
            if r:
                kept.append(r[0])
                ids += [i for i in r[1] if i not in ids]
        if kept:
            out.append(dict(text=" ".join(kept), source_ids=ids))
    return out


def build(case: dict, evidence: list[dict], facts: list[dict], as_of: str) -> dict:
    messages, usable = inputs(evidence, facts)
    paragraphs, by = [], "template"
    if messages:
        prompt = PROMPT.format(
            employee=case["employee"],
            messages="\n".join(f"[{e['evidence_id']}] {e['date']} from {e.get('from_role')}: {e['text']}" for e in messages),
            facts="\n".join(f"[{f['source_id']}] {f['type']}: {f['subject']} = {f['value']}" for f in usable) or "-")
        try:
            answer = llm.complete_json(prompt, '{"paragraphs": [{"text": str}]}')
            paragraphs = checked(answer.get("paragraphs") if isinstance(answer, dict) else None, messages)
            by = "llm" if paragraphs else "template"
        except Exception:
            paragraphs = []
    if not paragraphs:
        paragraphs, by = template(evidence, facts), "template"
    return dict(paragraphs=paragraphs, generated_by=by, as_of=as_of)


def signature(evidence: list[dict]) -> str:
    return json.dumps(sorted(e["evidence_id"] for e in evidence if e.get("type") != "tracker"))
