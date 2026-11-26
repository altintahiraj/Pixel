---
name: add-product-agent
description: Step-by-step recipe for implementing one product agent of Pixel (Readiness Assessor, Reconciler, Planner, Writer, Curator, Orchestrator) so it matches config/agents.yaml, is tested, and appears in the agent trace.
---

# Add a product agent

1. **Read the contract.** Open `config/agents.yaml` and find the agent by id. Note its kind, inputs, outputs,
   rules (with ids such as R1, S2, P3) and human check. Read the matching item in CLAUDE.md "Backend: remaining work".
2. **Create the module** `app/agents/<id>.py` with a docstring that lists the rules by id, then one public function:
   - pure inputs in, plain dicts out (no globals, no file I/O, no network except through `app.llm`);
   - each rule implemented as a clearly commented block starting with its id, e.g. `# S1 blocked access`.
3. **LLM use (only for kind llm or hybrid).** Call `app.llm.complete_json(prompt)`. Wrap it in `try/except Exception`
   and fall back to a deterministic template. Return which path was used (`"llm"` or `"template"`) so the trace can show it.
   The LLM output may only fill text fields. It never sets status, flags, levels, owners or dates.
4. **Register in the orchestrator** (`app/pipeline.py`): call it in the order given in CLAUDE.md and append a trace entry:
   `{"agent": "<id>", "skills": <skills from agents.yaml>, "llm_used": bool, "summary": "<one line of what it produced>"}`.
5. **Test it** with the skill `write-trap-test`: at least one test per rule id, plus a comparison with
   `data/mock_api.json` for all 10 cases where that file has the expected value.
6. **Run** `pytest -q`. Fix until green.
7. **Update** the status table in CLAUDE.md and tell spec-writer which rules changed.
