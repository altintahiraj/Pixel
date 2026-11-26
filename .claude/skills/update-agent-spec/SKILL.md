---
name: update-agent-spec
description: Template and checklist for writing or updating docs/AGENT_SPEC.md so every product agent has responsibilities, inputs, outputs, rules, interactions, human checks and proving tests (the 25% judging criterion).
---

# Update the agent specification

The judges score: **clear responsibilities, inputs, outputs, rules and interactions.** Every agent section must have all five.

For each agent in `config/agents.yaml`, in pipeline order, write:

```markdown
## <n>. <Agent name> (<rules | LLM | hybrid>)

**Responsibility:** one sentence.
**Triggered by:** events from agents.yaml.
**Inputs:** list, with where each comes from.
**Outputs:** list, plus a short JSON example copied from real output (run the app or a test).
**Rules:**
| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
**Skills used:** from agents.yaml, one line each.
**Interactions:** receives from <agent>, hands to <agent>.
**AI use:** what the LLM does, what it is not allowed to do, fallback when it fails. ("None" for rules agents.)
**Human check:** who checks what, and when.
**Limitations:** honest, specific.
```

Then make sure these sections exist and are current:
1. Overview: the pipeline as a short text diagram and one paragraph on "AI reads, rules decide, humans approve".
2. Source-authority order for readiness.
3. Assumptions confirmed with the Business Owner (with his answers and the date), and those still open.
4. Data traps table: case, problem, rule ids, test name.
5. What is real vs simulated.

Checks before finishing:
- every rule id in the code appears in the spec, and every rule in the spec exists in code (`grep -rn "# V" app/agents`);
- every test named in the spec exists (`pytest --collect-only -q`);
- nothing described as working is actually only planned.
