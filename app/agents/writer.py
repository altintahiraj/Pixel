"""Follow-up Writer (template; rules W1-W3 in config/agents.yaml).

W1 Uses only facts from the case: the recipient, the employee, the project, the flag reasons behind the
   action and the planner's request. No invented dates, names or promises.
W2 Template only for now (an LLM version would fall back to this template).
W3 Nothing is sent: drafts stay with the action, which is "proposed" until the user approves it.
"""


def _first(name: str | None) -> str | None:
    return name.split()[0] if name else None


def draft(action: dict, case: dict) -> str:
    name = _first(action.get("owner_name"))
    greeting = f"Hi {name}," if name else f"Hello {action['owner_role']},"
    project = f" ({case['project']})" if case.get("project") else ""
    ask = action.get("request") or "Could you send a current update?"
    return f"{greeting}\n\nRegarding {case['employee']}{project}: {action['reason']}. {ask}\n\nThanks"


def write(actions: list[dict], case: dict) -> list[dict]:
    return [{**a, "draft_text": draft(a, case), "draft_source": "template"} for a in actions]
