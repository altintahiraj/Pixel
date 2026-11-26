"""Runs the four agents for one case, in order. See docs/AGENT_SPEC.md."""
from app.agents import extractor, next_action, reconciler, validator


def run_case(case: dict, evidence: list[dict], rules: dict) -> dict:
    facts = [f for ev in evidence for f in extractor.extract(ev)]           # 1. AI: text -> facts
    flags, checklist = validator.validate(case, evidence, facts, rules)     # 2. rules only
    status = reconciler.reconcile(case, facts, flags, rules)                # 3. rules decide, AI explains
    actions = next_action.propose(case, flags, status, rules)               # 4. rules pick, AI drafts
    return {**case, **status, "facts": facts, "flags": flags,
            "checklist": checklist, "actions": actions, "evidence": evidence}
