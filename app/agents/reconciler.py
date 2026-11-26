"""Status Reconciler (rules decide, AI explains).

Input:  case, facts, flags, rules.yaml.
Output: evidence_status, confidence, readiness suggestion, status_explanation.
Rules:  conflicts resolved by readiness_authority order; missing project/role or stale -> "Can't judge yet";
        any BLOCKED -> "Blocked". The LLM only writes status_explanation; it cannot change the status.
"""


def reconcile(case: dict, facts: list[dict], flags: list[dict], rules: dict) -> dict:
    # TODO
    raise NotImplementedError
