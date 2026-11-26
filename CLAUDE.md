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
| `frontend/` | frontend-dev | HTML + plain CSS + Alpine.js (served locally), no build step |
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
| Evidence Extractor | `app/agents/extractor.py` | Done, tested (E1-E5) |
| Validator | `app/agents/validator.py` | Done, tested (V1-V12; latest access state per system) |
| Readiness Assessor | `app/agents/readiness.py` | Done, tested (R1-R5) |
| Status Reconciler | `app/agents/reconciler.py` | Done, tested (S1-S4) |
| Progress Forecaster | `app/agents/forecast.py` | Done, tested (F1-F8) |
| Next-Action Planner | `app/agents/next_action.py` | Done, tested (P1-P3) |
| Follow-up Writer | `app/agents/writer.py` | Done, template only (W1-W3) |
| Knowledge Curator | `app/agents/curator.py` | Done, tested (K1-K2) |
| Orchestrator | `app/pipeline.py` | Done, tested (trace, saved state) |

Rules for each agent are in `config/agents.yaml`; numbers in `config/rules.yaml`.
Pipeline order: Extractor → Validator → Readiness → Reconciler → Forecaster → Planner → Writer → Curator.

## Data source and state

- `DATA_SOURCE=pipeline` (default): every endpoint runs the agents. `DATA_SOURCE=mock` serves the frozen
  `data/mock_api.json`. A `.env` value wins over the default, so set `DATA_SOURCE=pipeline` there too.
- Store: SQLite via `app/db.py` (standard library `sqlite3`), file `data/pixel.db` (git-ignored; `PIXEL_DB`
  overrides). Tables: cases, evidence, facts, milestones, target_adjustments, validations, actions, audit_log.
  Created on first use with the 10 real cases (facts extracted once and stored). `python scripts/seed.py` adds
  1000 synthetic people (`--synthetic N`, `--seed`, `--reset`); they have `synthetic = 1`, no LLM is ever called
  for them, and every fact quote is a sentence of its message text.
- Uploaded message files go to `data/uploads/` (git-ignored); only the text and metadata are in the database.
  Project documents are stored as folder references only.
- Actions keep stable ids: the same proposed action keeps its id and decision; an action that is no longer
  generated stays listed as it was (`still_needed: false`). Nothing is deleted.
- After a technical-owner validation the related CONFLICT flag gets `status: "resolved"` and
  `resolution: "Resolved by technical-owner validation (<source_id>)"`; it stays in the case. Follow-ups stay proposed.
- Tests run offline (`tests/conftest.py`: `LLM_PROVIDER=mock`, a fresh copy of a template database per test).

## Progress Forecaster (`app/agents/forecast.py`, rules only)

`forecast(case, evidence, facts, flags, validations, adjustments, as_of, rules)` adds to each case and summary row:
`as_of, target_date, target_source (default | evidence | adjusted), plan_working_days, plan_basis, progress {reached, total},
pace (ahead | on_track | behind | cant_tell), pace_days (working days), pace_severity (slightly | clearly),
pace_self_reported, projected_ready_date, milestones, reasons, suggested_adjustment`.

- Milestones: `{id, name, expected_date, reached_date, source_ids, quote, status: reached | no_evidence | pending, self_reported}`.
  `reached` needs a receipt. No implied milestones: without a receipt a milestone is `no_evidence` once due, else `pending`.
- Plan: 60 working days (New Hire default), Reallocation 40, overridable per project and role (`forecast.plan_overrides`).
  A recorded expected readiness date replaces the plan. A user adjustment moves every expected date by the same working days.
- Pace uses only evidenced milestones: behind = working days past the expected date of the next milestone after the
  furthest reached one; ahead = how early the furthest one was reached. Blocked access is always behind (clearly).
  Self-reported progress (Employee) never makes pace "ahead": it is capped at `on_track` with `pace_self_reported: true`.
- `cant_tell` when stale, project or start date missing, or only the tracker speaks.
- The final milestone (M5) is reached only by a recorded technical-owner validation. Only a validation at a ready level
  (`forecast.ready_levels`: Ready, Ready with Support) drives pace; it ends the forecast (`ready_validated`, projected = validation date).
  The target-change reason is in `target_reason`. `suggested_adjustment
  {new_date, reason, state: "proposed"}` is never applied.

## API (pipeline mode)

- `GET /api/cases?as_of=YYYY-MM-DD`, `GET /api/cases/{id}?as_of=`: default as-of is the scenario date, or the
  latest evidence date when newer. Evidence after the as-of date is ignored.
- `GET /api/cases` also takes `limit, offset, project, manager` (`-` = not recorded), `pace` (ahead, on_track,
  behind, cant_tell, slightly, clearly), `q`, `synthetic` (true/false), `sort` (most_behind default, name, project,
  target, projected, progress) and `order`. The body stays a list (contract); `X-Total-Count` and `X-Totals`
  (JSON: total, all, by_pace, by_project) are response headers. Under 1 second for 1,000 people (tested).
- `POST /api/cases/{id}/evidence/upload?filename=&from_role=&date=` with the raw file as the body
  (.txt, .eml, .md or .pdf, up to 1 MB; a PDF without a text layer is refused with 422).
- `GET /api/cases/{id}/brief`: Progress Brief (agent `brief`, rules B1-B4): cited paragraphs from this person's
  evidence only, `generated_by` llm or template; cached in the `briefs` table, regenerated when evidence changes.
- `POST /api/cases/{id}/ask {question}` -> `{answer, source_ids, generated_by}` (same agent, rules B5-B6): cited,
  read-only, "No evidence about this yet." when the evidence does not answer; offline it lists matching facts.
- `POST /api/cases/{id}/target {new_date, reason}`: 400 without a reason; stored and audited.
- `POST /api/cases/{id}/validation {level, source_id, note}`: `source_id` must be evidence of that case from a
  Technical Lead or Technical Manager; marks M5 reached with that receipt and settles readiness; audited.
- `POST /api/cases/{id}/evidence[/preview]`, `POST /api/actions/{id}/decision` (logged, never sent),
  `GET /api/cases/{id}/audit`, `GET /api/knowledge`, `GET /api/agents`, `GET /api/meta`.
- `POST /api/cases/{id}/readiness` is kept for the mock contract only; use `/validation`.

## Next

- Follow-up Writer with the LLM (template stays as the fallback). Update `docs/AGENT_SPEC.md` (SQLite, R5,
  conflict resolution, stable actions, synthetic data). An upload control in the UI.
