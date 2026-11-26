# Pixel: project rules for every AI agent

Pixel is an onboarding evidence assistant built for the Engineering Albania hackathon.
It shows a PMO Coordinator the real onboarding status of each employee (based on evidence, not on what the
tracker claims), what is missing or blocked, the evidence behind each claim, and the next actions.
AI reads messages and drafts text. Rules make decisions. Humans approve anything that leaves the system.

## Run

```bash
source .venv/Scripts/activate      # Windows Git Bash; Mac/Linux: source .venv/bin/activate
uvicorn app.main:app --reload      # http://localhost:8000 (UI), /docs (API)
pytest -q                          # must stay green
```

## Structure

| Path | Owner agent | What |
| --- | --- | --- |
| `app/agents/` | backend-dev | Product agents (see `config/agents.yaml`) |
| `app/main.py`, `app/data.py`, `app/llm.py` | backend-dev | API, data loading, LLM wrapper |
| `config/rules.yaml` | backend-dev | Thresholds and rules: the executable spec |
| `config/agents.yaml` | backend-dev + spec-writer | Registry of product agents and their skills |
| `frontend/` | frontend-dev | HTML + Tailwind + Alpine.js, no build step |
| `docs/AGENT_SPEC.md` | spec-writer | Working specification (judged: 25%) |
| `tests/` | qa-tester (+ backend-dev) | One test per data trap |
| `data/mock_api.json` | nobody | Frozen reference output. Do not edit. |

## Hard rules

1. Never commit secrets. API keys live only in `.env` (git-ignored).
2. Never store passwords or credentials anywhere, and never copy project documents (store folder paths only).
3. Every fact must carry `source_id` and a `quote` that appears word for word in its source. Never weaken this check.
4. The LLM never decides a status, a flag or a readiness level. It only extracts facts and writes text.
5. Anything that would be sent or changed (messages, status, readiness) is `proposed` until a human approves it.
6. `pytest -q` must pass before every commit. Add a test for every new rule.
7. Keep the API response shapes in `data/mock_api.json`; the frontend depends on them. Adding fields is fine; renaming or removing is not.
8. Work on a branch (`backend/<topic>`, `frontend/<screen>`, `docs/<topic>`), merge into `main` when tests pass.
9. Plain, specific code. No new frameworks. Python 3.11, FastAPI, Pydantic, PyYAML.

## Reference data

- Scenario "today": `reference_date` in `config/rules.yaml` (2026-10-14). For a case with newer evidence, use the latest evidence date.
- 10 cases in `data/tracker.csv`; 8 messages in `data/evidence.json`; expected results in `data/mock_api.json`.
- Demo email (case ONB-002, from_role "Access Support", date 2026-10-15):
  "Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221."

## Product agents: status

| Agent | File | Status |
| --- | --- | --- |
| Evidence Extractor | `app/agents/extractor.py` | Done, tested |
| Validator | `app/agents/validator.py` | Done, tested (rules V1-V12) |
| Readiness Assessor | `app/agents/readiness.py` | Done, tested (rules R1-R4) |
| Status Reconciler | `app/agents/reconciler.py` | Done, tested (rules S1-S4) |
| Next-Action Planner | `app/agents/next_action.py` | Done, tested (rules P1-P3) |
| Follow-up Writer | `app/agents/writer.py` | To do |
| Knowledge Curator | `app/agents/curator.py` | To do |
| Orchestrator | `app/pipeline.py` | To do |

Rules for each agent are in `config/agents.yaml`. Build order: Readiness → Reconciler → Planner → Writer → Curator → Orchestrator → API wiring.

## Backend: remaining work (detailed)

1. **Readiness Assessor** `assess(facts, flags, evidence, rules) -> dict | None`
   - Readiness claims: pick the one from the highest authority in `rules.readiness_authority`.
   - Else from `kt_progress`: independent on part + supported on the rest -> "Partially Ready" (rule R2).
   - Only shadowing or no execution evidence -> `None` (rule R3).
   - Output: `{suggested_level, basis, source_ids, authority, tl_decision: {state: "pending", ...}}`.
   - Expected: Eva -> Ready with Support (Technical Lead); Owen -> Partially Ready (Employee); all others -> None.
2. **Status Reconciler** `reconcile(case, flags, readiness, rules) -> {evidence_status, confidence, status_explanation}`
   - S1 any BLOCKED flag or rule V8 -> "Blocked" (confidence high if from evidence, low if only tracker).
   - S2 V1, STALE, UNANSWERED or V12 -> "Can't judge yet" (low if STALE/UNANSWERED/project missing, else medium).
   - S3 readiness suggestion -> its level (medium if CONFLICT or self-reported, else high); else tracker stage, low.
   - Explanation: LLM via `app.llm.complete_json`; on any error use a template built from flag reasons.
   - Must match `evidence_status` and `confidence` in `data/mock_api.json` for all 10 cases.
3. **Next-Action Planner** -> action cards `{action_id, action, owner_role, owner_name, due_date, reason, flag_ids, draft_text, state: "proposed"}`
   - One action per blocked system; unanswered request -> escalate to its `to_role` (group related MISSING flags);
     conflict -> inform the lower authority; readiness pending -> ask Technical Lead to confirm and set a date;
     remaining flags -> one "request update" to the line manager, or PMO Coordinator if no manager.
   - Due: 1 working day for high severity, else 2. Action ids stable: `AC-<case>-<n>`.
4. **Follow-up Writer**: draft per action via LLM; template fallback ("Hi <name>, ... Thanks, PMO Coordinator"). Only facts from the case.
5. **Knowledge Curator**: `doc_location` facts -> `doc_links` `{label, path, source_id, note}`; note "Project-owned: reference only" when the source forbids copying. Also `GET /api/knowledge`.
6. **Orchestrator** (`app/pipeline.py`): run agents in order, cache facts per evidence id, build `trace` (one entry per agent: agent id, skills from `agents.yaml`, llm_used, summary), write audit entries.
   State (added evidence, action decisions, Technical Lead decisions, audit) in `data/state.json` (git-ignored).
7. **API wiring** (`app/main.py`): when `DATA_SOURCE=pipeline`, all endpoints use the orchestrator; saving evidence returns the updated case plus `changed` (what differs from before). Add `GET /api/agents` serving `config/agents.yaml`.
8. Test: pipeline status and flag types match `data/mock_api.json` for all 10 cases; the demo email makes Orion usable and leaves only the Helix blocker.
