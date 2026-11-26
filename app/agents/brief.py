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


# ---------- Ask about this person (same agent, skill answer_question) ----------

NO_EVIDENCE = "No evidence about this yet."
STOP = {"the", "and", "for", "has", "have", "does", "did", "is", "are", "was", "what", "when", "who", "how", "why",
        "with", "about", "this", "that", "there", "any", "yet", "his", "her", "their", "from", "can", "will", "still",
        "been", "get", "got", "she", "he", "they", "which", "where", "status", "person"}

ASK_PROMPT = """Answer one question about one person, using ONLY the messages below. Return JSON only:
{{"answer": "..."}}
Rules:
- End EVERY sentence with the ids of the messages it uses, in brackets, e.g. "Nova VPN is active [EV-002]."
- If the messages do not answer the question, return {{"answer": "{none}"}}.
- Do not add dates, judgements, pace or status that the messages do not state. Do not decide or recommend anything.

Person: {employee}
Question: {question}
Messages:
{messages}"""


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in STOP}


WHY_WORDS = {"why", "behind", "late", "blocked", "blocker", "blockers", "delayed", "delay", "delays", "risk", "risks"}
PROGRESS_WORDS = {"progress", "milestone", "milestones", "ready", "readiness"}


def _ids(ids) -> str:
    return f" [{', '.join(ids)}]" if ids else ""


def why_answer(case: dict) -> dict | None:
    """B6a offline "why / behind / blocked" questions: the case's own forecast and its reasons, with sources."""
    reasons = case.get("reasons") or []
    if not reasons and not case.get("flags"):
        return None
    pace = case.get("pace")
    head = {"behind": f"Pace: behind ({case.get('pace_severity')}), {case.get('pace_days') or 0} working days",
            "ahead": f"Pace: ahead, {case.get('pace_days') or 0} working days", "on_track": "Pace: on track",
            "cant_tell": "Pace: can't tell yet"}.get(pace, "Pace: not available")
    if case.get("projected_ready_date"):
        head += f"; projected ready {_fmt(case['projected_ready_date'])}"
    if case.get("target_date"):
        head += f", target {_fmt(case['target_date'])}"
    lines = [head + "."]
    ids: list[str] = []
    for r in reasons:
        rid = list(dict.fromkeys(r.get("source_ids") or []))
        lines.append(f"- {r['text']}{_ids(rid)}")
        ids += [i for i in rid if i not in ids]
    return dict(answer="\n".join(lines), source_ids=ids, generated_by="template")


def progress_answer(case: dict) -> dict | None:
    """B6b offline "progress / milestones / ready" questions: the milestones with their evidence."""
    ms = case.get("milestones") or []
    if not ms:
        return None
    prog = case.get("progress") or {}
    lines = [f"Progress: {prog.get('reached', 0)} of {prog.get('total', len(ms))} milestones reached."]
    ids: list[str] = []
    ready = case.get("readiness") or {}
    if ready.get("validated"):
        v = ready["validated"]
        lines.append(f"Readiness: {v['level']}, validated by the {v['by']} on {_fmt(v['date'])}{_ids([v['source_id']])}.")
        ids.append(v["source_id"])
    elif ready:
        lines.append(f"Readiness: suggested {ready['suggested_level']} by the {ready.get('authority')}, pending "
                     f"technical-owner validation{_ids(ready.get('source_ids'))}.")
        ids += [i for i in ready.get("source_ids") or [] if i not in ids]
    for m in ms:
        if m["status"] == "reached":
            lines.append(f"- {m['name']}: reached {_fmt(m['reached_date'])}{_ids(m['source_ids'])}")
            ids += [i for i in m["source_ids"] if i not in ids]
        elif m["status"] == "no_evidence":
            lines.append(f"- {m['name']}: no evidence (expected by {_fmt(m['expected_date'])})")
        else:
            lines.append(f"- {m['name']}: not due yet (expected by {_fmt(m['expected_date'])})")
    return dict(answer="\n".join(lines), source_ids=ids, generated_by="template")


def offline_answer(question: str, evidence: list[dict], facts: list[dict], case: dict | None = None) -> dict:
    """B6 offline: "why / behind" questions are answered from the forecast reasons and flags, "progress / ready"
    questions from the milestones; anything else from the facts whose subject, value or quote share a word
    with the question, with sources."""
    asked = set(re.findall(r"[a-z]+", question.lower()))
    if case and asked & WHY_WORDS:
        out = why_answer(case)
        if out:
            return out
    if case and asked & PROGRESS_WORDS:
        out = progress_answer(case)
        if out:
            return out
    _, usable = inputs(evidence, facts)
    want = _words(question)
    hits = [f for f in usable if want & _words(f"{f['subject']} {f['value']} {f['quote']}")]
    if not hits:
        return dict(answer=NO_EVIDENCE, source_ids=[], generated_by="template")
    hits.sort(key=lambda f: (f.get("date") or "", f["fact_id"]))
    lines = [f"{_fmt(f.get('date'))}: {f['subject']}: {f['value']} (\"{f['quote']}\") [{f['source_id']}]" for f in hits]
    return dict(answer="\n".join(lines), source_ids=list(dict.fromkeys(f["source_id"] for f in hits)),
                generated_by="template")


def ask(case: dict, evidence: list[dict], facts: list[dict], question: str) -> dict:
    """B5 read-only answer from this person's evidence; every sentence cited and checked like the brief."""
    messages, _ = inputs(evidence, facts)
    if not messages:
        return dict(answer=NO_EVIDENCE, source_ids=[], generated_by="template")
    prompt = ASK_PROMPT.format(employee=case["employee"], question=question.strip(), none=NO_EVIDENCE,
                               messages="\n".join(f"[{e['evidence_id']}] {e['date']} from {e.get('from_role')}: {e['text']}"
                                                  for e in messages))
    try:
        answer = llm.complete_json(prompt, '{"answer": str}')
        text = answer.get("answer") if isinstance(answer, dict) else None
    except Exception:
        return offline_answer(question, evidence, facts, case)
    if not isinstance(text, str) or not text.strip() or text.strip().rstrip(".") == NO_EVIDENCE.rstrip("."):
        return dict(answer=NO_EVIDENCE, source_ids=[], generated_by="llm")
    kept = checked([{"text": text}], messages)
    if not kept:
        return dict(answer=NO_EVIDENCE, source_ids=[], generated_by="llm")
    return dict(answer=kept[0]["text"], source_ids=kept[0]["source_ids"], generated_by="llm")
