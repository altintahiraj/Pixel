# Pixel frontend

Plain HTML + plain CSS (`css/app.css`) + Alpine.js (vendored: `js/vendor/alpine-3.14.1.min.js`). No build step, no CDN.
Calm, light design: white background, dark grey text, one blue accent. Colour only for meaning, always with a word:
green = ahead / on track, amber = slightly behind, red = clearly behind or blocked, grey = can't tell.

| Screen | File | Logic |
|---|---|---|
| People (portfolio): pace summary, as-of date, search, filters, sortable table | `index.html` | `js/portfolio.js` |
| Person: top line, target + adjust (with reason), readiness + record technical-owner validation, why, milestones with receipts, tabs Evidence / Suggested follow-ups / History | `case.html?id=ONB-002` | `js/case.js` |
| Onboarding overview (legacy employee view) | `employee.html?id=ONB-002` | `js/employee.js` |

Shared: `js/common.js` (the one date formatter "14 Oct 2026", working days, pace labels and badges, quote highlighting) and
`js/client.js` (all data access and the backend shape translation `normalizeCase` / `translateCase`).
Load order on every page: `common.js`, `client.js`, page script, Alpine.

## What comes from the API (nothing is computed in the browser)
- Pace and forecast (Progress Forecaster, `DATA_SOURCE=pipeline`): `as_of, target_date, target_source (default | evidence | adjusted),
  target_source_ids, plan_working_days, plan_basis, progress {reached, total}, pace, pace_days, pace_severity, pace_self_reported,
  projected_ready_date, suggested_adjustment {new_date, reason, state}, milestones, reasons`.
  Rows of `GET /api/cases` carry the same summary fields plus `manager`.
- Milestones `{id, name, expected_date, reached_date, source_ids, quote, status: reached | no_evidence | pending, self_reported, level?}`:
  Status shows "Reached <date>" with an evidence link (quote highlighted), "No evidence" or "Not due yet". M5 shows the validated level.
- Why: `reasons [{text, source_ids, kind, type?, flag_id?, milestone_id?}]`, each with its source links.
- Readiness: `readiness.validated {level, source_id, quote, note, by, date, recorded_at}` shows "Validated: ..., by the Technical Lead, <date>"
  with its receipt; without it the suggestion shows as "Suggested: ... (pending technical-owner validation)".
- Pace badge shows "self-reported" when `pace_self_reported` is true (employee-only progress is capped at on track).
- History tab: `GET /api/cases/{id}/audit` (server log: target_adjusted, validation_recorded, action_approved/rejected, evidence_added).
- `?as_of=YYYY-MM-DD` is sent only when the user picks a date other than the scenario date; otherwise the backend uses the scenario
  date, or the latest evidence date when newer.

Writes (all stored and audited by the backend; nothing is kept in the browser):
- `POST /api/cases/{id}/target {new_date, reason}` returns the updated case; a 400 `detail` (no reason, bad date) is shown under the form.
  "Use this date" on a suggestion only fills in the form.
- `POST /api/cases/{id}/validation {level, source_id, note}` returns the updated case. Level comes from `meta.readiness_levels`;
  Source lists only this person's evidence whose `from_role` is in `meta.technical_owner_roles`. Without such evidence the
  button is disabled with "No Technical Lead or Technical Manager message yet. Add one as evidence first." A 400 `detail` is shown inline.
- `POST /api/actions/{id}/decision {decision, edited_text?}`; the page then reloads the case to show the stored state.
- `POST /api/cases/{id}/evidence` returns the case plus `changed`.

## Run without the backend
The pages load `mock/mock_api.json` automatically when `/api/...` is not available. That offline sample data has no
forecast fields, so pace, progress, target, projected date, why and milestones show "Not available", and target changes and
validations say they need the live backend. They must be served over HTTP (opening the file directly will not load data):

```bash
cd frontend
python -m http.server 5500
# open http://localhost:5500
```

To reset offline changes (approvals, saved evidence), run `PixelClient.resetMock()` in the browser console.

## Run with the backend
`uvicorn app.main:app --reload` and open http://localhost:8000. `client.js` calls the real endpoints first and only
falls back to the offline sample data when the backend is not there (network error, or a 404 "Not Found" for the route).
Backend errors such as 400 details or an unknown case are shown to the user, never hidden by the fallback.

When the backend team wants `js/api.js` used, expose it as `window.api` and add `<script src="js/api.js"></script>`
**before** `js/client.js` in the 3 HTML files. `client.js` then delegates to `window.api.<function>` for: `getMeta, getCases, getCase, getAudit,
previewEvidence, saveEvidence, decideAction, setTarget, recordValidation`. If their function names differ, only `client.js` changes.

## Base data contract (from `data/mock_api.json`; forecast and validation fields are listed above)
Example values of the older shape: `mock/mock_api.json`.

- `GET /api/meta` → `{reference_date, mock_mode, provider, data_source, technical_owner_roles, readiness_levels, paces, milestones}`
- `GET /api/cases` → `[{case_id, employee, project, start_date, movement, tracker_status, evidence_status, confidence, flags[], days_since_update, open_actions}]`
- `GET /api/cases/{id}` →
  - `record {case_id, employee, start_date, movement, project, manager, tracker_status, last_update}`
  - `contacts {line_manager, technical_lead, kt_owner}`, `role`
  - `evidence[] {evidence_id, type, from_role, to_role, date, subject, text}` (the tracker row is evidence too, e.g. `TR-007`)
  - `facts[] {fact_id, source_id, type, subject, value, quote, date}` (`quote` appears word for word in the source text)
  - `flags[] {type: MISSING|STALE|CONFLICT|BLOCKED|UNANSWERED, reason, source_ids[], quote?}`
  - `checklist[] {id 1-11, item, state: done|missing|blocked|unknown, note, source_ids[]}`
  - `evidence_status`, `status_explanation`, `confidence`, `days_since_update`
  - `access[] {system, requested, approved, usable, label, source_ids[], fact_id?}`
  - `actions[] {action_id, action, owner_role, owner_name, due_date, reason, draft_text, state: proposed|approved|rejected, source_ids[]}`
  - `doc_links[] {label, path, policy, source_id}`
  - `readiness` (only Eva, Owen) `{suggested_level, basis, source_ids[], fact_ids[], still_missing[], decision|null}`
- `POST /api/cases/{id}/evidence/preview` body `{text, from_role, date}` → `{facts[], rejected[]}`
- `POST /api/cases/{id}/evidence` body `{text, from_role, date, facts[]}` → `{case, changed[]}`
  where `changed` uses keys `access:<system>`, `action:<action_id>`, `checklist:<id>`, `evidence:<id>`, `flags`, `status`
- `POST /api/actions/{action_id}/decision` body `{decision: approve|reject, edited_text?}` → `{action_id, state, sent: false, ...}`
- `POST /api/cases/{id}/readiness` is kept by the backend for the old contract only; the screens use `/validation`.
- `GET /api/cases/{id}/audit` → `[{at, actor, event, detail, source_ids}]`
