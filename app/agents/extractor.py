"""Evidence Extractor (AI).

Input:  one evidence item (email, check-in, tracker note).
Output: list of facts, each with source_id and an exact quote.
Rule:   a fact whose quote is not found word for word in the source is rejected (anti-hallucination).
"""


def quote_is_valid(fact: dict, source_text: str) -> bool:
    return bool(fact.get("quote")) and fact["quote"] in source_text


def extract(evidence: dict) -> list[dict]:
    if evidence.get("type") == "tracker":
        return []  # tracker rows are already structured
    # TODO: build prompt, call app.llm.complete_json, validate schema, keep only facts where quote_is_valid
    raise NotImplementedError
