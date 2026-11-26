"""Knowledge Curator (rules only; K1-K2 in config/agents.yaml).

K1 Store the folder path and its source, never a copy of the documents.
K2 Mark material as project-owned when the source says it must not be copied.
"""
import re

PROJECT_OWNED = re.compile(r"not be copied|do not copy|must not be copied|project-owned", re.I)
NOTE_OWNED = "Project-owned: reference only, do not copy"
NOTE_REFERENCE = "Reference"


def curate(facts: list[dict], evidence: list[dict]) -> list[dict]:
    text = {e["evidence_id"]: e.get("text", "") for e in evidence}
    links = []
    for f in facts:
        if f["type"] != "doc_location":
            continue
        owned = bool(PROJECT_OWNED.search(text.get(f["source_id"], "")))
        links.append(dict(label=f["subject"], path=f["value"], source_id=f["source_id"],
                          note=NOTE_OWNED if owned else NOTE_REFERENCE))
    return links


def knowledge_index(cases: list[dict]) -> list[dict]:
    """One entry per (project, path) across cases, listing the cases that point to it."""
    index: dict[tuple, dict] = {}
    for c in cases:
        for link in c.get("doc_links") or []:
            key = (c.get("project"), link["path"])
            entry = index.setdefault(key, dict(project=c.get("project"), **link, case_ids=[]))
            entry["case_ids"].append(c["case_id"])
    return sorted(index.values(), key=lambda e: (e["project"] or "", e["path"]))
