---
name: write-trap-test
description: Pattern for writing a pytest test in Pixel that proves one rule or data trap (Eva conflict, Leo access, Iris stale, Lina unanswered, etc.), without network access.
---

# Write a trap test

Put tests in `tests/test_traps.py` (or a new `tests/test_<agent>.py`).

Rules:
- **One behaviour per test.** Name it after the person or rule: `test_iris_stale_cannot_be_judged`, `test_v13_...`.
- **No network.** Replace the LLM with a fake:
  ```python
  def test_something(monkeypatch):
      from app import llm
      monkeypatch.setattr(llm, "complete_json", lambda prompt: {"facts": [...]})
  ```
  or set `LLM_PROVIDER=mock` to use the saved answers in `data/llm_cache/`.
- **Use real data** through `app.data`: `data.tracker()[case_id]`, `data.evidence_for(case_id)`, `data.rules()`.
- **Assert on meaning, not wording:** flag types, statuses, states, ids. Not on full sentences that may be reworded.
- **Every flag and fact must have a receipt:** assert `source_ids` / `source_id` is present when relevant.
- **Test the negative case too:** the rule must not fire when the evidence is fine.
- Keep each test under ~15 lines. Run `pytest -q` and make sure it passes for the right reason
  (temporarily break the rule once to see the test fail).
