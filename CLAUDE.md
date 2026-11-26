# Pixel: project rules for every AI agent

Pixel is an onboarding progress tracker built for the Engineering Albania hackathon.

**User:** the Business Owner, in the "Management" role of the brief (section 2): understand readiness, risks,
delays and areas requiring intervention. There is no other user of the tool. Other roles (PMO Coordinator,
Line Manager, Technical Lead, Employee) appear only as sources of evidence and as owners of follow-ups.

**What it shows:** for each person, progress against an expected readiness date (brief section 6):
pace (ahead / on track / behind / can't tell), the projected readiness date, and why, with a receipt
(source and exact quote) behind every milestone and readiness claim. It also shows what is missing or
blocked and suggested follow-ups.

**The tool never decides.** Rules compute pace and projections; the AI only reads messages and drafts text.
Target dates change only when the user adjusts them and gives a reason. Anything that would be sent or
changed stays `proposed` until the user approves it. "Ready" comes only from technical-owner validation.

**Milestones** (brief section 8, plus section 7 for access), in order:
1. Access usable: every required system is usable, not just requested or approved.
2. Shadowing: the employee observes an experienced colleague.
3. Supported execution: the employee performs the work while a colleague guides or reviews it.
4. Independent execution: the employee performs the agreed activity without step-by-step support.
5. Technical-owner validation: the Technical Lead or Technical Manager confirms readiness.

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
4. The LLM never decides a status, a flag, a readiness level, a pace or a date. It only extracts facts and writes text.
5. Anything that would be sent or changed (messages, status, readiness, target dates) is `proposed` until the user approves it.
   The tool never changes a target date: only the user does, with a required reason, and it is written to the audit log.
6. A milestone counts as reached only with a receipt (`source_id` + exact `quote`). The tracker alone never reaches a milestone.
7. "Ready" (milestone 5) comes only from technical-owner validation (Technical Lead or Technical Manager). Line Manager
    or self-reported claims never reach it.
8. `pytest -q` must pass before every commit. Add a test for every new rule.
9. Keep the API response shapes in `data/mock_api.json`; the frontend depends on them. Adding fields is fine; renaming or removing is not.
10. Work on a branch (`backend/<topic>`, `frontend/<screen>`, `docs/<topic>`), merge into `main` when tests pass.
11. Plain, specific code. No new frameworks. Python 3.11, FastAPI, Pydantic, PyYAML.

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
| Progress Forecaster | `app/agents/forecaster.py` | To do (rules F1-F8) |
| Follow-up Writer | `app/agents/writer.py` | To do |
| Knowledge Curator | `app/agents/curator.py` | To do |
| Orchestrator | `app/pipeline.py` | To do |

Rules for each agent are in `config/agents.yaml`. Build order: Forecaster → Writer → Curator → Orchestrator → API wiring.
Pipeline order: Extractor → Validator → Readiness → Reconciler → Forecaster → Planner → Writer → Curator.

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
4. **Progress Forecaster** (rules only, no LLM) `forecast(case, facts, flags, readiness, adjustments, as_of, rules) -> dict`
   - Milestones M1-M5 as listed at the top. Each: `{milestone_id, name, expected_date, reached_date, source_ids, quote}`;
     `reached_date` is null without a receipt (F1). M1 uses only the latest `access_state` per system.
   - Target date (F3): the user's latest adjustment, else a recorded expected readiness date (fact with receipt), else
     a default plan of `start_date + default_plan_working_days` marked `target_source: "default"` plus a MISSING flag.
   - Expected milestone dates (F4): start date plus a share of the plan, from `rules.yaml` (assumptions to confirm with
     the Business Owner): M1 2 working days, M2 15%, M3 40%, M4 75%, M5 100%.
   - Pace days (F5): working days between `as_of` and the expected date of the earliest overdue, unreached milestone
     (behind); or how early the latest milestone was reached (ahead). `projected_ready_date = target ± pace days`.
   - Pace (F6): `cant_tell` if STALE, project or start date missing, or no evidence beyond the tracker; `behind` if any
     BLOCKED flag or pace days > tolerance (`slightly` up to 5 working days, `clearly` beyond, or always `clearly` when blocked);
     `ahead` if ahead by more than the tolerance (2 working days); else `on_track`.
   - `why`: the flag reasons and the overdue milestone that drive the pace, each with source ids.
   - `suggested_adjustment` (F8): `{date, reason, state: "proposed"}` when the projection misses the target by more than the
     tolerance. It is only a suggestion; the target changes only through `POST /api/cases/{id}/target` (date + required reason).
   - Output adds `pace, pace_severity, pace_days, progress {reached, total}, target_date, target_source,
     projected_ready_date, milestones, why, suggested_adjustment` to the case. Test every rule, and all 10 cases.
5. **Follow-up Writer**: draft per action via LLM; template fallback ("Hi <name>, ... Thanks"). Only facts from the case.
   Drafts are sent by the user (the Business Owner); nothing is sent automatically.
6. **Knowledge Curator**: `doc_location` facts -> `doc_links` `{label, path, source_id, note}`; note "Project-owned: reference only" when the source forbids copying. Also `GET /api/knowledge`.
7. **Orchestrator** (`app/pipeline.py`): run agents in order, cache facts per evidence id, build `trace` (one entry per agent: agent id, skills from `agents.yaml`, llm_used, summary), write audit entries.
   State (added evidence, action decisions, technical-owner validations, target adjustments, audit) in `data/state.json` (git-ignored).
8. **API wiring** (`app/main.py`): when `DATA_SOURCE=pipeline`, all endpoints use the orchestrator; saving evidence returns the updated case plus `changed` (what differs from before). Add `GET /api/agents` serving `config/agents.yaml`.
   Case and portfolio endpoints accept `?as_of=YYYY-MM-DD` (default: the scenario date). Add `POST /api/cases/{id}/target`
   `{date, reason}`: 400 without a reason; writes an audit entry.
9. Test: pipeline status and flag types match `data/mock_api.json` for all 10 cases; the demo email makes Orion usable and leaves only the Helix blocker.
   Forecaster: no milestone without a receipt; "Ready" only from technical-owner validation; target unchanged unless the user adjusts it.
