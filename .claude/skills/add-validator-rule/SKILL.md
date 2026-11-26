---
name: add-validator-rule
description: How to add or change a Validator rule (V-numbered check that raises MISSING, STALE, BLOCKED, UNANSWERED or CONFLICT flags) in Pixel, including config, test and spec.
---

# Add a validator rule

1. **Choose the next id** (V13, V14, ...). Never reuse or renumber an existing id: tests and the spec refer to them.
2. **Put any threshold in `config/rules.yaml`**, never as a number in code.
3. **Add the check** in `validate()` in `app/agents/validator.py`:
   - a comment `# V13 <what it catches>`;
   - call `add(type, reason, source_ids, severity, "V13")`;
   - `reason` is one plain sentence a coordinator understands, with the concrete number or name;
   - `source_ids` must not be empty: every flag needs a receipt.
4. **Add it to the rule list** in the module docstring.
5. **If it affects the checklist**, update `build_checklist()`.
6. **Write a test** (skill `write-trap-test`) that builds the smallest case that triggers the rule, and one that does not.
7. **Run** `pytest -q`. The test `test_validator_flags_match_expected` must still pass for all 10 cases;
   if the new rule changes an expected flag on purpose, explain why in the commit message.
8. **Tell spec-writer** the new id, its trigger and its flag.
