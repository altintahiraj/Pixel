# Pixel frontend

Plain HTML + plain CSS (`css/app.css`) + Alpine.js (vendored: `js/vendor/alpine-3.14.1.min.js`). No build step, no CDN.
Calm, light design: white background, dark grey text, one blue accent. Colour only for meaning, always with a word:
green = ahead / on track, amber = slightly behind, red = clearly behind or blocked, grey = can't tell.

| Screen | File | Logic |
|---|---|---|
| People (portfolio): pace summary, as-of date, search, filters, sortable table | `index.html` | `js/portfolio.js` |
| Person: top line, target + adjust (with reason), why, milestones with receipts, tabs Evidence / Suggested follow-ups / History | `case.html?id=ONB-002` | `js/case.js` |
| Onboarding overview (legacy employee view) | `employee.html?id=ONB-002` | `js/employee.js` |

Shared: `js/common.js` (the one date formatter "14 Oct 2026", working days, pace labels, quote highlighting) and
`js/client.js` (all data access, backend shape translation, and the Progress Forecaster placeholder).
Load order on every page: `common.js`, `client.js`, page script, Alpine.

## Placeholders (until the backend ships them)
- `client.js` `addForecast`: computes `pace, pace_severity, pace_days, progress, target_date, target_source,
  projected_ready_date, milestones, why, suggested_adjustment` only when the API response lacks them, so real values win.
  Default plan: start date + 40 working days. Rules are documented in the comment above `addForecast`.
- `POST /api/cases/{id}/target` does not exist yet: on 404/405 the new target is kept in localStorage and labelled
  "saved in this browser only (prototype)". Action decisions are also remembered there because the mock backend does not persist them.
- `?as_of=YYYY-MM-DD` is sent to `/api/cases` and `/api/cases/{id}`; the backend may ignore it for now.

## Run without the backend
The pages load `mock/mock_api.json` automatically when `/api/...` is not available.
They must be served over HTTP (opening the file directly will not load data):

```bash
cd frontend
python -m http.server 5500
# open http://localhost:5500
```

To reset the demo data (approvals, target changes, saved evidence), run `PixelClient.resetMock()` in the browser console.

## Run with the backend
`uvicorn app.main:app --reload` and open http://localhost:8000. `client.js` calls the real endpoints first and only
falls back to the mock when an endpoint does not exist (404).

When the backend team wants `js/api.js` used, expose it as `window.api` and add `<script src="js/api.js"></script>`
**before** `js/client.js` in the 3 HTML files. `client.js` then delegates to `window.api.<function>` for: `getMeta, getCases, getCase, getAudit,
previewEvidence, saveEvidence, decideAction, decideReadiness`. If their function names differ, only `client.js` changes.

## Data contract the screens expect (please confirm, backend team)
Built from the Team Design Doc. Example values: `mock/mock_api.json`.

- `GET /api/meta` → `{reference_date, mock_mode, provider}`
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
- `POST /api/actions/{action_id}/decision` body `{decision: approve|reject, edited_text?}` → updated case
- `POST /api/cases/{id}/readiness` body `{decision: confirm|override, level?, reason?}` → updated case
- `GET /api/cases/{id}/audit` → `[{at, actor, event, detail}]`
