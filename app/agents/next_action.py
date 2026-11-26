"""Next-Action Agent (rules pick the action, AI drafts the message).

Input:  case, flags, status, rules.yaml.
Output: action cards {action, owner_role, owner_name, due_date, reason, flag_ids, draft_text, state="proposed"}.
Rules:  action per flag from actions_by_flag; unknown owner -> fallback_owner_role; nothing is sent without approval.
"""


def propose(case: dict, flags: list[dict], status: dict, rules: dict) -> list[dict]:
    # TODO
    raise NotImplementedError
