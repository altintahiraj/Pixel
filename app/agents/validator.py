"""Validator (rules only, no AI).

Input:  case record, evidence, facts, rules.yaml.
Output: (flags, checklist).
Checks: required fields -> MISSING; last update older than stale_after_days -> STALE;
        access not usable past start date -> BLOCKED; request with no reply -> UNANSWERED;
        tracker "Blocked" with no blocker fact -> MISSING (reason unknown).
"""


def validate(case: dict, evidence: list[dict], facts: list[dict], rules: dict) -> tuple[list[dict], list[dict]]:
    # TODO
    raise NotImplementedError
