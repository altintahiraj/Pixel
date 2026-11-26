# Pixel: agent specification

Working specification for the product agents in Pixel. Last updated 26 Nov 2026.

This document describes what the code does today. Anything not implemented is marked **Planned**.
Decisions, assumptions and the Business Owner's answers are in [DECISIONS.md](DECISIONS.md).

**Sources of truth, in order:** the code in `app/agents/`, `app/pipeline.py` and `app/db.py`, then
`config/agents.yaml`, then `config/rules.yaml`, then `tests/`. Where they disagree, section 20 lists it.

**The only user** is the Business Owner (brief section 2, "Management"). Other roles (PMO Coordinator,
Line Manager, Technical Lead, Technical Manager, Access Support, KT Owner, Employee) appear only as sources
of evidence and as owners of follow-ups.

Test references use `file::test_name`. Parametrised tests are cited by their base name.

---

## 1. Overview

```
 tracker.csv row ─┐
 evidence.json ───┤   loaded once into the SQLite store (data/pixel.db), facts extracted once
 user evidence ───┤   (pasted text, or uploaded .txt/.eml/.md/.pdf files kept in data/uploads/)
 synthetic people ┘   (scripts/seed.py: fictional, no LLM)
                  v
 ┌──────────────────────────── Orchestrator (app/pipeline.py) ────────────────────────────┐
 │                                                                                         │
 │ 1 Evidence Extractor  (LLM)    message -> facts, each with source_id + verbatim quote   │
 │ 2 Validator           (rules)  facts -> flags + 11-item checklist                       │
 │ 3 Readiness Assessor  (rules)  facts -> suggested level (always "pending"), R5 cap      │
 │ 4 Status Reconciler   (hybrid) open flags + suggestion -> status, confidence; LLM words │
 │ 5 Progress Forecaster (rules)  milestones, target, pace, projected date, reasons        │
 │ 6 Next-Action Planner (rules)  flags -> action cards (state "proposed")                 │
 │ 7 Follow-up Writer    (template) action -> draft text (never sent)                      │
 │ 8 Knowledge Curator   (rules)  doc_location facts -> folder references                  │
 │                                                                                         │
 └──────── case view + agent trace; stable actions and milestones saved ──┬────────────────┘
                                                                          v
                         Business Owner (UI / API): reads, approves or rejects actions,
                         records technical-owner validation, adjusts target dates (reason
                         required). Every one of these is written to the audit log.

 On request, outside the per-case pipeline (section 13b):
   Progress Brief (LLM, checked)  one person's messages + facts -> cited summary  GET  /api/cases/{id}/brief
                                  same evidence + a question  -> cited answer     POST /api/cases/{id}/ask
```

**AI reads, rules decide, the human approves.** The LLM does three jobs only: it reads free-text messages
into candidate facts, it words a one-sentence status explanation for a single real case, and (Progress
Brief) it rewrites one person's evidence as cited sentences or answers a question about it. Code checks
every fact against its source, and every brief or answer sentence against the messages it cites. Rules compute flags, status, confidence, readiness suggestion, milestones,
pace, dates and actions. Case lists and synthetic people never call the LLM. Nothing is sent, and no target
date or readiness level changes, unless the Business Owner does it.

---

## 2. Source-authority order for readiness

From `config/rules.yaml`:

| Key | Value | Used by |
| --- | --- | --- |
| `readiness_authority` | Technical Lead > Technical Manager > Line Manager > Employee > Tracker | Readiness Assessor (R1), Planner (P1c) |
| `forecast.technical_owner_roles` | Technical Lead, Technical Manager | `POST /api/cases/{id}/validation`, M5, Readiness Assessor (R5) |
| `forecast.ready_levels` | Ready, Ready with Support | Forecaster (a validation at these levels ends the forecast), Readiness Assessor (R5 cap) |
| `forecast.self_reported_roles` | Employee | Forecaster (pace cap), access owner (an Employee is never the owner of a delayed account) |

- The highest-ranked readiness claim wins the **suggestion** (R1). A suggestion is never final (R4).
- **R5:** a suggestion at a ready level ("Ready" or "Ready with Support") comes only from the technical owner.
  From a Line Manager, an Employee or the tracker it is capped at "Partially Ready", and the basis says so.
- **"Ready" as a final outcome** (milestone M5) comes only from a technical-owner validation the user records,
  citing a message from a Technical Lead or Technical Manager. The API refuses any other source.

---

## 3. Milestones (brief sections 7 and 8)

| Id | Name | Reached when (code: `app/agents/forecast.py`) |
| --- | --- | --- |
| M1 | Access usable | Every system's **latest** `access_state` fact is `usable` |
| M2 | Shadowing | A `kt_progress` fact whose subject or value contains "shadow" |
| M3 | Supported execution | A `kt_progress` fact whose value contains "support" |
| M4 | Independent execution | A `kt_progress` value contains "independent", and no support/open/remaining item is dated on or after it |
| M5 | Technical-owner validation | A validation recorded by the user with a Technical Lead / Technical Manager source |

Each reached milestone carries a receipt: `source_ids`, `quote`, `reached_date`. Without a receipt a milestone
is `no_evidence` once its expected date has passed, otherwise `pending`. A later milestone never implies an
earlier one. The latest computed milestones of each case are saved in the `milestones` table after every change.

---

## 4. Store, scale and synthetic data

### 4.1 SQLite store (`app/db.py`)

Standard library `sqlite3`, no ORM. File `data/pixel.db` (git-ignored); the `PIXEL_DB` environment variable
overrides the path. One connection per request (`db.session()`), committed on success, rolled back on error.

| Table | Holds |
| --- | --- |
| `cases` | One row per person: tracker fields, `role`, `synthetic` (0 = real case, 1 = fictional) |
| `evidence` | Messages: text and metadata, `file_path` for uploads, `added_by`, `added_at`, `extracted`, `needs_review` |
| `facts` | Extracted facts with their exact quotes (receipts), keyed to their evidence |
| `milestones` | Latest computed milestones per case (refreshed after every change) |
| `target_adjustments` | Target dates set by the user, with the previous date and the required reason |
| `validations` | Technical-owner validations recorded by the user: level, source message, note |
| `actions` | Proposed follow-ups with stable ids, their signature, and the user's decision |
| `audit_log` | Who did what, when, with source ids |
| `briefs` | Cached Progress Brief per case, keyed by the person's evidence ids (`evidence_sig`); regenerated when they change |

- **Created on first use.** When no real case exists, the schema is created, the 10 cases from
  `data/tracker.csv` and the 8 messages from `data/evidence.json` are loaded, and the Evidence Extractor runs
  **once per message**; its facts are stored. Later runs read the stored facts. Then the first actions (stable
  ids) and milestones are saved.
- **Uploads.** `POST /api/cases/{id}/evidence/upload?filename=&from_role=&date=[&to_role=]` with the raw file as
  the request body. Only `.txt`, `.eml`, `.md`, `.pdf` (else 415), 1 byte to 1 MB (else 400), UTF-8 text
  (else 400). A `.pdf` is read with `pypdf` (`requirements.txt`, `main._pdf_text`): the text of every page,
  whitespace collapsed, then stored and extracted like a `.txt`. A PDF without a text layer (a scan) -> 422
  "This PDF has no text layer (it looks scanned). Paste the message text or upload a text file instead."
  A PDF that cannot be parsed -> 400. Nothing is stored on either error. The UI case page has an upload form
  (`frontend/case.html`) that accepts the same four types. The file is written to `data/uploads/<evidence_id><ext>` (git-ignored; never the user's file name as a path).
  The database keeps only the text and metadata (`file_path`, subject `Uploaded: <name>`).
- **Project documents are never stored.** Only folder references (`doc_location` facts, Knowledge Curator).
- No credentials are stored anywhere.

Proved by: `tests/test_store.py::test_database_is_created_with_the_real_cases`,
`::test_upload_keeps_the_file_out_of_the_database`, `::test_every_stored_fact_quote_is_in_its_evidence`;
PDF: `tests/test_brief.py::test_pdf_upload_extracts_text`, `::test_pdf_without_text_is_rejected` (422 for a
blank PDF, 400 for an unreadable one; no evidence stored).
Tests run on a fresh copy of a template database per test (`tests/conftest.py`).

### 4.2 Synthetic people (`app/synthetic.py`, `scripts/seed.py`)

```bash
python scripts/seed.py                         # 10 real cases + 1000 synthetic people, seed 42
python scripts/seed.py --synthetic 0           # only the 10 real cases
python scripts/seed.py --seed 7 --synthetic 5000
python scripts/seed.py --reset                 # delete the database first (also removes saved decisions)
python scripts/seed.py --db <path>             # another database file
```

- Fictional names, 12 fictional projects (weighted), managers, roles, start dates, systems. Fixed random seed:
  the same seed always gives the same people (`synthetic.generate(n, seed)`).
- **No LLM call.** Messages are written so that every fact's quote is a whole sentence of its message text;
  the facts are stored as written (`db.add_evidence(..., facts=...)`).
- Each person gets a scenario (on track 40, behind 25, ahead 12, can't tell 23, as weights) that only shapes the
  evidence. The scenario is never stored; **the pipeline decides the pace**. Behind people stall before a
  milestone or have one access still awaiting approval. Can't-tell people are stale, have no project, or have
  only the tracker row. People who reach M5 get a validation recorded by "Seed script" from a Technical Lead message.
- Measured spread with the default seed 42 (1,000 people, as of 14 Oct 2026, from `scripts/seed.py` output):
  ahead 62, on track 478, behind 231 (66 slightly, 165 clearly, 3 to 25 working days), can't tell 229.
- Ids: cases `SYN-0001`..., messages `SE-<case number>-<n>` (e.g. `SE-0001-1`). All have `synthetic = 1`.
- **Replaced on each run:** synthetic cases, their facts and audit entries are deleted and regenerated. The
  10 real cases and the user's decisions on them are kept (unless `--reset`).
- The script prints the resulting pace spread (`Synthetic pace: ahead n, on_track n, behind n, cant_tell n`).

Proved by: `tests/test_store.py::test_synthetic_is_deterministic_and_marked`, `::test_synthetic_needs_no_llm`,
`::test_synthetic_spread_covers_every_pace` (300 people, seed 7: at least 15 per pace, at least 8 projects),
`::test_every_stored_fact_quote_is_in_its_evidence`.

### 4.3 Portfolio list for many people (`GET /api/cases`)

| Parameter | Values |
| --- | --- |
| `limit`, `offset` | Page size 1-500 (none = all rows), offset from 0 |
| `project`, `manager` | Exact match; `-` means "not recorded" |
| `pace` | `ahead`, `on_track`, `behind`, `cant_tell`, `slightly`, `clearly` (the last two = behind by severity); other values -> 400 |
| `q` | Text in the name or case id (case-insensitive) |
| `synthetic` | `true` / `false` |
| `sort` | `most_behind` (default: clearly behind with most days first, slightly behind, can't tell, on track, ahead), `name`, `project`, `target`, `projected`, `progress`; other values -> 400 |
| `order` | `asc` (default) or `desc` |
| `as_of` | YYYY-MM-DD |

- **The body stays a list of summary rows** (API contract, CLAUDE.md hard rule 9). Totals are in headers:
  `X-Total-Count` (rows after all filters) and `X-Totals` (JSON: `total`, `all`, `by_pace` ignoring the pace
  filter, with `slightly` and `clearly`; `by_project` ignoring the project filter, each with its own `by_pace`).
- Without parameters the response is the old contract: all rows, a list.
- Lists use template explanations only; the LLM is never called.
- Time: under 1 second for 1,000 people (tested; about 0.25 s measured on the development machine).

Proved by: `tests/test_store.py::test_list_paging_filters_and_totals`, `::test_list_without_paging_is_the_old_contract`,
`::test_list_answers_in_under_a_second_for_1000_people`.

---

## 5. Orchestrator (rules)

**Responsibility:** runs the eight product agents for one case in a fixed order, passes outputs between them,
builds the case view with an agent trace, and saves stable actions and milestones after each change.
**File:** `app/pipeline.py` (`compute`, `run_case`, `run_all`, `refresh`, `refresh_all`, `summary`, `changes`).
Audit writing is in `app/main.py` with `app/db.py`.
**Triggered by (agents.yaml):** case opened, case list requested, new evidence saved, action decided,
technical-owner validation recorded, target adjusted, as-of date changed.
**Skills:** `route_event`, `record_audit`.

**Inputs** (one "bundle" per case, loaded by `db.bundles` with one query per table)
- Case record from the `cases` table.
- The tracker row as evidence `TR-<suffix>` (weakest source), plus the stored messages.
- Stored facts per message (any message not yet extracted is extracted first, once).
- Validations, target adjustments and stored actions of the case.
- `as_of` (query parameter). Default: `reference_date` (2026-10-14), or the latest evidence date when newer.
  Messages dated after `as_of` are ignored; the tracker row is always kept.

**Outputs**
- Full case view: tracker fields, `synthetic`, `facts`, `access`, `flags`, `readiness`, `contacts`, `doc_links`,
  `checklist`, `actions`, `evidence` (with `file_path`, `needs_review`), `severity`, the forecast fields
  (section 10), and `trace`.
- Portfolio rows (`GET /api/cases`): the `SUMMARY_KEYS` in `pipeline.py` plus `open_actions` (proposed and still needed).
- After new evidence: a `changed` list (access per system, flags, actions, status fields, pace, checklist
  items, milestones).

Access entry (ONB-002). The owner is the one named in the message (V4), else the reporting role; it is `null`
when the approver is not named ("approval") or the reporter is self-reported:

```json
{"system": "Orion Portal", "state": "requested", "requested_date": "2026-10-07", "owner": null,
 "next_follow_up": null, "source_ids": ["EV-001", "EV-002"]}
```

Trace example (ONB-002, from the summaries built in `compute`):

```json
[
  {"agent": "extractor",  "name": "Evidence Extractor",  "skills": ["extract_facts", "verify_quote", "validate_fact_schema"], "llm_used": true,  "summary": "4 facts from 2 messages"},
  {"agent": "validator",  "name": "Validator",           "skills": ["check_required_fields", "check_staleness", "check_access_states", "check_open_requests", "check_readiness_claims"], "llm_used": false, "summary": "3 open flags: BLOCKED, MISSING"},
  {"agent": "readiness",  "name": "Readiness Assessor",  "skills": ["rank_authority", "map_execution_to_level"], "llm_used": false, "summary": "no suggestion"},
  {"agent": "reconciler", "name": "Status Reconciler",   "skills": ["decide_status", "explain_status"], "llm_used": false, "summary": "Blocked (high), rule S1"},
  {"agent": "forecaster", "name": "Progress Forecaster", "skills": ["map_milestones", "set_target", "compute_pace", "project_ready_date", "suggest_adjustment"], "llm_used": false, "summary": "behind 3d, 0/5 milestones"},
  {"agent": "planner",    "name": "Next-Action Planner", "skills": ["pick_action", "resolve_owner", "add_working_days"], "llm_used": false, "summary": "2 actions needed"},
  {"agent": "writer",     "name": "Follow-up Writer",    "skills": ["draft_message"], "llm_used": false, "summary": "2 drafts (template)"},
  {"agent": "curator",    "name": "Knowledge Curator",   "skills": ["index_reference"], "llm_used": false, "summary": "0 document references"}
]
```

For a synthetic person the extractor entry says `"llm_used": false` and `"... (synthetic, no LLM)"`.

Audit entry example (`audit_log`, written by `POST /api/cases/{id}/target`; `at` is the save time):

```json
{"at": "2026-11-26T10:12:05", "actor": "Business Owner", "event": "target_adjusted",
 "detail": "Target 2026-12-02 -> 2026-12-18: Access delay accepted", "source_ids": []}
```

Audit events in code: `evidence_added`, `action_approved`, `action_rejected`, `validation_recorded`, `target_adjusted`.

**Rules** (from `agents.yaml`; no rule ids)

| Rule | Where in code | Test |
| --- | --- | --- |
| Agents run in a fixed order; no agent calls another | `pipeline.compute` | `tests/test_api_pipeline.py::test_trace_lists_every_agent_with_skills`, `::test_registry_matches_the_code` |
| The as-of date defaults to the scenario date, or the latest evidence date when newer; evidence after it is ignored; it must be YYYY-MM-DD | `pipeline.default_as_of`, `compute`, `main._iso` | `tests/test_api_pipeline.py::test_as_of_parameter`, `tests/test_forecast.py::test_f5_as_of_moves_pace` |
| Facts are extracted once per message and stored; later runs read the stored facts | `db.extract_pending`, `db.bundles` | `tests/test_store.py::test_database_is_created_with_the_real_cases`, `tests/test_e4_v4.py::test_e4_stored_evidence_is_marked_for_review` |
| Actions keep stable ids: the same proposed action (same kind and text) keeps its id, due date and decision; an action no longer generated stays listed as it was with `still_needed: false`. Nothing is deleted | `pipeline._merge_actions`, `db.save_actions` | `tests/test_store.py::test_action_ids_stay_stable_and_decisions_stick`, `::test_demo_email_keeps_the_orion_action_as_it_was`, `::test_mock_contract_actions_unchanged_on_a_fresh_database`, `tests/test_api_pipeline.py::test_validation_reaches_final_milestone_and_is_audited` |
| After a technical-owner validation the related CONFLICT flag gets `status: "resolved"` and `resolution: "Resolved by technical-owner validation (<source_id>)"`. It is kept, no longer lowers confidence, and its follow-ups stay proposed. Every other flag has `status: "open"` | `pipeline._resolve_conflicts`, `compute` (only open flags go to the Reconciler) | `tests/test_store.py::test_validation_resolves_the_conflict_and_keeps_it` |
| Case lists and synthetic people never call the LLM (template explanations only) | `compute(explain=...)`, `run_all(explain=False)` | `tests/test_store.py::test_synthetic_needs_no_llm`. Real-case lists: structural (`run_all` default), no dedicated test |
| Every user change is written to the audit log with its actor and source ids | `main.py` (`_store_evidence`, `decide_action`, `adjust_target`, `record_validation`), `db.audit` | `tests/test_api_pipeline.py::test_target_is_stored_and_audited`, `::test_validation_reaches_final_milestone_and_is_audited`, `::test_demo_email_through_the_api` |
| Pipeline output matches the frozen reference for status, confidence and flag types | whole pipeline | `tests/test_traps.py::test_pipeline_matches_mock_for_all_cases` |

**Interactions:** receives API calls from `app/main.py`; reads and writes the store (`app/db.py`); calls every
agent; hands the case view back to the API.
**AI use:** none.
**Human check:** none (coordination only).
**Failure handling:** unknown case id -> 404; bad date -> 400; unknown action id -> 404. Writes in
`DATA_SOURCE=mock` -> 409 (target, validation, upload). A database error rolls back the whole request.
An extractor failure on one message gives zero facts for that message and marks it `needs_review`; the rest of
the pipeline still runs.
**Limitations:**
- No result cache: every list and `GET /api/meta` request recomputes the rules for every case (stored facts are
  read, not re-extracted). Measured under 1 second for 1,000 people; larger sets are not tested.
- `trace.llm_used` for the extractor is `true` for a real case with messages even though its facts are read from
  the store, not extracted on this request.
- An action's identity is its kind and text. If new evidence changes the text (for example the owner becomes
  known), a new card with a new id appears and the old one stays listed with `still_needed: false`.
- A stored action keeps the due date it got when first stored.

---

## 6. Evidence Extractor (LLM)

**Responsibility:** turns one unstructured message into structured facts, each with an exact quote.
**File:** `app/agents/extractor.py`.
**Triggered by:** new evidence (preview and save, pasted or uploaded). In the pipeline it runs once per stored
message (`db.extract_pending`): when the database is created, after evidence is saved, and whenever a bundle
has a message not yet extracted. Synthetic facts are stored as written and never pass through it.
**Skills:** `extract_facts`, `verify_quote`, `validate_fact_schema`.

**Inputs:** one evidence item `{evidence_id, type, from_role, to_role, date, subject, text}` from the store,
`POST /api/cases/{id}/evidence[/preview]` or `POST /api/cases/{id}/evidence/upload`.

**Allowed fact types:** `access_state` (requested | approved | usable | expected), `kt_progress`,
`readiness_claim`, `readiness_date`, `role_info`, `request_open` (requested | unanswered | missing),
`doc_location`, `blocker`. Values are checked only for `access_state` and `request_open`.

**Outputs** (`extract_with_report`, EV-002 with the cached answer):

```json
{
  "facts": [
    {"fact_id": "F-EV-002-1", "source_id": "EV-002", "type": "access_state", "subject": "Nova VPN",
     "value": "usable", "quote": "Nova VPN is active.", "date": "2026-10-14"},
    {"fact_id": "F-EV-002-2", "source_id": "EV-002", "type": "access_state", "subject": "Orion Portal",
     "value": "requested", "quote": "Orion Portal is still awaiting application-owner approval.", "date": "2026-10-14"},
    {"fact_id": "F-EV-002-3", "source_id": "EV-002", "type": "access_state", "subject": "Helix Service Desk",
     "value": "requested", "quote": "Helix Service Desk has not yet been provisioned.", "date": "2026-10-14"}
  ],
  "rejected_facts": [],
  "needs_review": true
}
```

`needs_review: true` in the preview means "the user reviews before saving". A rejected fact keeps the LLM's
fields plus `"reason"`, for example `"quote not found in source"`. On double failure:
`{"facts": [], "rejected_facts": [], "needs_review": true, "error": "LLM returned invalid output twice"}`; the
stored message then has `needs_review = 1`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| E1 | The LLM only proposes facts; it decides nothing | `extractor.py` returns facts only; flags, status and dates are computed by later rules agents | No dedicated test (structural) |
| E2 | A fact whose quote is not found word for word in the source is rejected (match after collapsing whitespace; case-sensitive) | `quote_is_valid`, `check_fact` | `tests/test_traps.py::test_extractor_rejects_invented_quote` |
| E3 | Unknown fact types, missing subject/value, and `access_state` or `request_open` values outside the allowed list are rejected | `check_fact` | `tests/test_traps.py::test_extractor_rejects_unknown_type_and_value` |
| E4 | Invalid output (an LLM error, or an answer that is not an object with a `facts` list, including plain text) is retried once; if the second answer is invalid too, no facts are kept and the message is marked `needs_review` (also in the store) | `extract_with_report` loop `range(2)`, `db.store_facts` | `tests/test_e4_v4.py::test_e4_invalid_output_twice_means_manual_review_and_no_facts` (object without facts, facts not a list, exception, plain text), `::test_e4_second_try_succeeds`, `::test_e4_stored_evidence_is_marked_for_review` |
| E5 | Tracker rows are never sent to the LLM | `extract_with_report` (`type == "tracker"`) | `tests/test_traps.py::test_extractor_never_sends_tracker_rows` |
| (no id) | Cached answers work offline | `llm.complete_json` (mock) | `tests/test_traps.py::test_extractor_cached_answers_work_offline` |

`tests/test_traps.py::test_every_quote_appears_in_its_source` checks the quotes in the frozen
`data/mock_api.json`; `tests/test_store.py::test_every_stored_fact_quote_is_in_its_evidence` checks every
quote stored in the database (real and synthetic).

**Interactions:** receives evidence from the store or the evidence endpoints. Its facts feed the Validator,
Readiness Assessor, Forecaster, Planner (access quotes) and Curator.
**AI use:** reads one message and returns candidate facts as JSON (prompt `PROMPT` in `extractor.py`). It may
not judge readiness or add facts the text does not state. Fallback: E4.
**Human check:** the preview endpoint shows accepted and rejected facts before saving. The UI asks the user to
review before saving; the save endpoint itself does not require a preview.
**Failure handling:** E4. A plain-text answer used to crash the extractor; it is now treated as invalid output.
**Limitations:**
- Value checks cover only two fact types. `kt_progress` values are free text, and later agents classify them
  by keywords ("shadow", "support", "independent").
- In mock mode, a message whose prompt has no cached answer yields no facts and `needs_review`. The cache holds
  hand-seeded answers (`"_seeded": true`) for the 8 stored messages and the demo email, so other pasted or
  uploaded text needs a live provider.

---

## 7. Validator (rules)

**Responsibility:** checks whether the case information can be trusted and what blocks progress.
**File:** `app/agents/validator.py`. **Triggered by:** after extraction.
**Skills:** `check_required_fields`, `check_staleness`, `check_access_states`, `check_open_requests`,
`check_readiness_claims`.

**Inputs:** case record, evidence (tracker row included), facts, `rules.yaml` (`reference_date` is replaced by
`as_of` in the pipeline).

**First step:** `current_facts` keeps only the latest `access_state` per system and latest `request_open` per
subject (latest date, then evidence order, then position). Older facts stay in the case as history and raise
no flags.

**Outputs:** `(flags, checklist)`, plus `access_followups` (owner and next follow-up per delayed account), used
by the Planner and the access list. Flags (ONB-002; the Orchestrator adds `status`):

```json
[
  {"flag_id": "FL-002-1", "type": "BLOCKED", "severity": "high",
   "reason": "Orion Portal not usable (requested), 7 days after request", "source_ids": ["EV-002"], "rule": "V3", "status": "open"},
  {"flag_id": "FL-002-2", "type": "BLOCKED", "severity": "high",
   "reason": "Helix Service Desk not usable (requested), 7 days after request", "source_ids": ["EV-002"], "rule": "V3", "status": "open"},
  {"flag_id": "FL-002-3", "type": "MISSING", "severity": "medium",
   "reason": "No owner or next follow-up date recorded for the delayed accounts", "source_ids": ["EV-002"], "rule": "V4", "status": "open"}
]
```

`access_followups` for a message that names them, e.g. "Helix still pending, ticket HX-221. Owner: Access
Support, next follow-up on 17 Oct 2026.":
`{"Helix Service Desk": {"owner": "Access Support", "next_follow_up": "2026-10-17", "source_id": "EV-009"}}`.

Checklist: always 11 items `{item_id, label, state: done | missing | unknown | blocked, source_ids, note}`:
`start_movement, project_role, contacts, systems_identified, access_tracked, kt_topics, execution_evidence,
readiness_date, readiness_validated, docs_location, blockers_owned`. Example:
`{"item_id": "access_tracked", "label": "Access requests submitted and status tracked", "state": "blocked", "source_ids": ["EV-002"], "note": "1 of 3 usable"}`.
`blockers_owned` is `missing` with a V4 or V8 flag, `blocked` when every blocker has an owner or date but is
not closed, else `done`.

**Rules** (severity from `flag_severity` unless the code sets it)

| Id | Rule -> flag | Severity | Test |
| --- | --- | --- | --- |
| V1 | Required field blank (`required_fields`) -> MISSING | high if project missing, else medium | `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` (ONB-004), `::test_s2_project_missing_or_unanswered_is_low` (ONB-003, ONB-009) |
| V2 | No activity for more than `stale_after_days` (calendar days) -> STALE | high if more than twice the threshold, else medium | `tests/test_traps.py::test_iris_stale_cannot_be_judged`, `tests/test_forecast.py::test_f6_later_as_of_without_news_becomes_stale` |
| V3 | Access requested/approved but not usable, after the start date -> BLOCKED (per system). Only "usable" counts as done | high | `tests/test_traps.py::test_leo_blocked_on_access`, `::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked` |
| V4 | A delayed account whose message names no owner and no next follow-up date -> MISSING, naming those systems ("the delayed accounts" when none has one). Owner and date are read from the message that reports the delay with the `access_follow_up` patterns in `rules.yaml` (first the sentences that name the system, then sentences that name no system). Case-sensitive, so "application-owner approval" names no owner. Either an owner or a date is enough | medium | `tests/test_e4_v4.py::test_v4_raised_when_nothing_names_an_owner`, `::test_v4_not_raised_when_the_message_names_owner_and_date`, `::test_v4_a_follow_up_date_alone_is_enough`, `::test_v4_names_only_the_systems_without_owner`, `::test_v4_application_owner_approval_names_no_owner`, `::test_v4_named_owner_drives_the_planner_and_the_access_list`, `::test_v4_owner_from_evidence_in_the_case_view` |
| V5 | Access state other than requested/approved/usable (e.g. "expected") -> MISSING | medium | Indirect: `tests/test_traps.py::test_validator_flags_match_expected` (ONB-007) |
| V6 | Request unanswered for `unanswered_after_working_days` or more -> UNANSWERED | high | `tests/test_traps.py::test_lina_missing_and_unanswered` |
| V7 | Item still awaited (unanswered request: high; "missing": medium) -> MISSING | high / medium | `tests/test_traps.py::test_lina_missing_and_unanswered`, `tests/test_next_action.py::test_p1_lina_unanswered_escalates_to_its_to_role` |
| V8 | Tracker says Blocked, no blocked access and no blocker fact -> MISSING | high | `tests/test_traps.py::test_theo_blocked_without_reason`, `tests/test_reconciler.py::test_s1_theo_tracker_only_blocked_is_low` |
| V9 | Readiness claims with different values -> CONFLICT | medium | `tests/test_traps.py::test_eva_conflict_technical_lead_wins` |
| V10 | Readiness claimed but no `readiness_date` fact -> MISSING | low | `tests/test_next_action.py::test_p1_eva_pending_readiness_asks_technical_lead` (FL-005-2) |
| V11 | Only the tracker row exists (and status not Pre-Onboarding/Blocked, no V1) -> MISSING | low | Indirect: `tests/test_traps.py::test_validator_flags_match_expected` (ONB-001) |
| V12 | Start date passed, status still Pre-Onboarding -> MISSING | low | `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` (ONB-006), `tests/test_next_action.py::test_p3_high_is_one_working_day_else_two` |
| (no id) | Only the latest state per system counts | `current_facts`, `access_done_state` | `tests/test_traps.py::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked`, `tests/test_api_pipeline.py::test_demo_email_through_the_api` |
| (no id) | Flag types per case match the reference; every flag has a receipt; 11 checklist items | `validate`, `build_checklist` | `tests/test_traps.py::test_validator_flags_match_expected` |

V4 patterns (`rules.yaml access_follow_up`): owner after "Owner", "owned by", "Assigned to" (optional colon),
or a capitalised name before "will follow up", "is following up", "owns this/it/the request"; next follow-up
date after "follow-up", "next check" or "chase" ... "on" / "by", as `17 Oct 2026`, `17 October 2026` or `2026-10-17`.

**Interactions:** receives facts from the Extractor. Flags go to the Readiness Assessor (CONFLICT ids),
Orchestrator (conflict resolution), Reconciler (open flags), Forecaster (reasons, STALE, BLOCKED) and Planner.
Follow-ups go to the Planner (named owner) and the access list (owner and date). Checklist goes to the case view.
**AI use:** none. V4 reads owner and date with fixed patterns, not with the LLM.
**Human check:** none; every flag carries a reason and `source_ids`.
**Failure handling:** pure function; a missing tracker row would raise (every case has one by construction).
**Limitations:**
- V4 patterns are English wording only. A capitalised phrase before "will follow up" is taken as the owner
  without checking that it is a person or a role.
- V3 links a blocked system to its request by plain substring match of the system name in the request text.
- V9 compares raw claim values; "Ready" vs "ready" would count as a conflict.
- Working days are Monday to Friday; public holidays are not modelled.
- Several severities are fixed in code (V1, V2, V7, V8, V10, V11, V12), not in `rules.yaml`.

---

## 8. Readiness Assessor (rules)

**Responsibility:** suggests a readiness level from readiness claims and observed execution evidence, using
source authority. Never final.
**File:** `app/agents/readiness.py`. **Triggered by:** after validation.
**Skills:** `rank_authority`, `map_execution_to_level`.

**Inputs:** facts, flags (for CONFLICT ids), evidence (for each source's `from_role`), `rules.yaml`
(`readiness_authority`, `readiness_levels`, `forecast.technical_owner_roles`, `forecast.ready_levels`).

**Outputs:** a suggestion or `null`. ONB-005:

```json
{
  "suggested_level": "Ready with Support",
  "basis": "Technical Lead classifies as Ready with Support. Remaining KT: 2 complex scenarios open; Standard requests: supported execution.",
  "source_ids": ["EV-003"],
  "tl_decision": {"state": "pending", "level": null, "reason": null, "by": null, "date": null},
  "authority": "Technical Lead",
  "rule": "R1",
  "fact_ids": ["F-EV-003-1", "F-EV-003-2", "F-EV-003-3"],
  "self_reported": false,
  "flag_ids": ["FL-005-1"]
}
```

R5 example: a lone Line Manager claim "Ready" gives `"suggested_level": "Partially Ready"`,
`"authority": "Line Manager"`, `"rule": "R1"` and the basis
`"Line Manager classifies as Ready. Line Manager reports Ready; capped at Partially Ready because only the technical owner can set Ready or Ready with Support."`

After the user records a validation, the Orchestrator (`_apply_validation`) sets `tl_decision.state` to
`confirmed` (same level) or `overridden`, and adds
`validated {level, source_id, quote, note, by, date, recorded_at}`. The validation date is the date of its
source message.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| R1 | A readiness claim that names a known level wins by authority (Technical Lead > Technical Manager > Line Manager > Employee > Tracker); ties go to the latest; a claim that is not a level (e.g. "Closed / independent"), or from a role outside the list, is ignored | `assess` | `tests/test_readiness.py::test_r1_eva_technical_lead_wins_over_line_manager`, `::test_r1_ranking_when_both_claims_are_levels`, `::test_r1_lower_authority_claim_used_when_alone`, `::test_r1_claim_that_is_not_a_level_is_ignored` |
| R2 | Without such a claim, execution evidence decides: independent on part and supported on the rest = Partially Ready; supported only = Supported; independent only = Ready with Support (then R5 applies) | `assess`, `_execution_kind` | `tests/test_readiness.py::test_r2_owen_partially_ready_self_reported`, `::test_r2_does_not_fire_without_independent_part` |
| R3 | No suggestion from shadowing alone or from training counts (done / open topics) | `assess`, `_execution_kind` | `tests/test_readiness.py::test_r3_iris_shadowing_only_gives_no_suggestion`, `::test_r3_training_counts_give_no_suggestion` |
| R4 | A suggestion is never final; it stays `pending` until the user records a technical-owner validation | `_pending`; `pipeline._apply_validation` | `tests/test_readiness.py::test_r4_readiness_matches_mock_and_stays_pending`, `tests/test_api_pipeline.py::test_validation_reaches_final_milestone_and_is_audited` |
| R5 | "Ready" and "Ready with Support" come only from the technical owner (Technical Lead or Technical Manager). From anyone else (Line Manager, Employee, tracker) such a level is capped at "Partially Ready" and the basis says so | `_cap` (`CAPPED_LEVEL`), applied after R1 and R2; validation side: `main.record_validation`, `forecast.py` M5 | `tests/test_readiness.py::test_r5_line_manager_can_never_reach_a_ready_level`, `::test_r5_employee_independent_only_is_capped`, `::test_r5_technical_lead_can_suggest_a_ready_level`; validation side: `tests/test_api_pipeline.py::test_validation_needs_a_technical_owner_source`, `tests/test_forecast.py::test_f2_technical_lead_claim_alone_does_not_reach_m5` |

**Interactions:** receives facts and flags from the Validator. Hands the suggestion to the Orchestrator (merges
recorded validations, resolves the CONFLICT), the Reconciler (S3) and the Planner (P1c, P1d).
**AI use:** none.
**Human check:** the user records the technical owner's confirmation or override through
`POST /api/cases/{id}/validation`, citing a Technical Lead or Technical Manager message of that case.
**Failure handling:** returns `null` when evidence does not support a level.
**Limitations:**
- `readiness.py` treats Employee **and Tracker** as self-reported (hard-coded `SELF_REPORTED`);
  `rules.yaml forecast.self_reported_roles` lists only Employee.
- The capped level ("Partially Ready") is a constant in code, not in `rules.yaml`.
- A capped suggestion keeps `rule` R1 or R2; only the basis shows the cap.
- Execution kind is keyword-based on free-text values.

---

## 9. Status Reconciler (hybrid: rules decide, LLM words)

**Responsibility:** decides the evidence-based status and confidence, and explains it in one sentence.
**File:** `app/agents/reconciler.py`. **Triggered by:** after the readiness assessment.
**Skills:** `decide_status`, `explain_status`.

**Inputs:** case record (tracker status), **open** flags (resolved conflicts excluded), the readiness suggestion
or the validated level when one is recorded, `rules.yaml status_rules`.

**Outputs** (ONB-005, offline, template explanation):

```json
{
  "evidence_status": "Ready with Support",
  "confidence": "medium",
  "status_explanation": "Tracker says Ready with Support; evidence suggests Ready with Support (Technical Lead). Technical Lead classifies as Ready with Support. Remaining KT: 2 complex scenarios open; Standard requests: supported execution. Open points: Readiness sources disagree (Technical Lead: Ready with Support, Line Manager: Closed / independent); No date recorded for remaining KT or final readiness.",
  "rule": "S3",
  "explanation_source": "template"
}
```

After the validation of ONB-005 the CONFLICT is resolved and the confidence becomes `high`.
The case view exposes these as `evidence_status`, `confidence`, `status_explanation`, `status_rule`,
`explanation_source`. Valid statuses: the 5 `readiness_levels` plus `Blocked` and `Can't judge yet`.

**Rules** (first match wins)

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| S1 | Any BLOCKED flag, or V8 -> Blocked; high when evidence shows it, low when only the tracker says so | `decide` | `tests/test_reconciler.py::test_s1_leo_blocked_access_from_evidence_is_high`, `::test_s1_theo_tracker_only_blocked_is_low`, `::test_s1_wins_over_s2` |
| S2 | V1, STALE, UNANSWERED or V12 -> Can't judge yet; low when stale, unanswered or the project is missing, else medium | `decide` | `tests/test_reconciler.py::test_s2_iris_stale_is_low`, `::test_s2_project_missing_or_unanswered_is_low`, `::test_s2_manager_missing_or_missed_start_is_medium`, `::test_s2_does_not_fire_on_other_missing_flags` |
| S3 | Otherwise the validated level or the readiness suggestion (medium with an open CONFLICT or self-reported, else high); without one, the tracker stage with low confidence if it is a valid status, else Can't judge yet (low) | `decide`, `valid_statuses`; `pipeline.compute` passes the validated level | `tests/test_reconciler.py::test_s3_eva_conflict_gives_medium`, `::test_s3_owen_self_reported_gives_medium`, `::test_s3_validated_suggestion_without_conflict_is_high`, `::test_s3_no_readiness_uses_tracker_stage_low`, `::test_s3_tracker_stage_that_is_not_a_status_cannot_be_judged`, `::test_s3_valid_tracker_stage_is_unaffected`, `::test_valid_statuses_come_from_rules_and_match_meta`, `tests/test_store.py::test_validation_resolves_the_conflict_and_keeps_it` |
| S4 | The LLM writes only the explanation; it cannot change status or confidence. Any LLM error, and every list or synthetic case, uses a template built from the flag reasons | `reconcile`, `template_explanation`, `_prompt`; `pipeline.compute` (`explain=False`) | `tests/test_reconciler.py::test_s4_llm_failure_gives_template_from_flag_reasons`, `::test_s4_llm_writes_text_but_cannot_change_status`, `::test_s3_prompt_tells_llm_only_the_tracker_reports_the_stage`, `tests/test_store.py::test_synthetic_needs_no_llm` |
| (no id) | Status and confidence match the reference for all 10 cases | `decide` | `tests/test_reconciler.py::test_status_and_confidence_match_mock` |

**Interactions:** receives open flags (Validator, via the Orchestrator) and the suggestion (Readiness Assessor,
or the validated level from the Orchestrator). Its output goes to the case view and portfolio rows.
**AI use:** words the explanation from a prompt that lists the decided status, confidence, readiness basis and
flags. Told not to change them or add facts. Only for a single real case (`GET /api/cases/{id}`). Fallback:
deterministic template.
**Human check:** the user sees tracker status and evidence status side by side.
**Failure handling:** any LLM exception or empty answer -> template; `explanation_source` shows which.
**Limitations:**
- The LLM text is not checked for invented facts; only the instruction prevents it. Status and confidence
  cannot be affected.
- In mock mode there are no cached explanation answers, so explanations are always the template.
- The template wording differs from the explanations in `data/mock_api.json`; tests compare status and
  confidence only.
- The prompt says "explain ... to a PMO Coordinator"; the user is the Business Owner.

---

## 10. Progress Forecaster (rules)

**Responsibility:** tracks each person's progress against an expected readiness date: pace, projected
readiness date, and why.
**File:** `app/agents/forecast.py`. **Triggered by:** after reconciliation.
**Skills:** `map_milestones`, `set_target`, `compute_pace`, `project_ready_date`, `suggest_adjustment`.

**Inputs:** case record, evidence, facts, flags (open and resolved), recorded validations (dated by their source
message), user target adjustments, `as_of`, `rules.yaml forecast`.

**Outputs** (ONB-002, as_of 2026-10-14; pace, severity, days, M1 date and plan length are asserted in tests):

```json
{
  "as_of": "2026-10-14",
  "target_date": "2026-12-02",
  "target_source": "default",
  "target_source_ids": [],
  "target_reason": null,
  "ready_validated": false,
  "validated_level": null,
  "validated_date": null,
  "plan_working_days": 40,
  "plan_basis": "Reallocation plan",
  "milestones": [
    {"id": "M1", "name": "Access usable", "expected_date": "2026-10-09", "reached_date": null, "source_ids": [], "quote": null, "status": "no_evidence", "self_reported": false},
    {"id": "M2", "name": "Shadowing", "expected_date": "2026-10-15", "reached_date": null, "source_ids": [], "quote": null, "status": "pending", "self_reported": false},
    {"id": "M3", "name": "Supported execution", "expected_date": "2026-10-29", "reached_date": null, "source_ids": [], "quote": null, "status": "pending", "self_reported": false},
    {"id": "M4", "name": "Independent execution", "expected_date": "2026-11-18", "reached_date": null, "source_ids": [], "quote": null, "status": "pending", "self_reported": false},
    {"id": "M5", "name": "Technical-owner validation", "expected_date": "2026-12-02", "reached_date": null, "source_ids": [], "quote": null, "status": "pending", "self_reported": false}
  ],
  "progress": {"reached": 0, "total": 5},
  "pace": "behind",
  "pace_days": 3,
  "pace_severity": "clearly",
  "pace_self_reported": false,
  "projected_ready_date": "2026-12-07",
  "reasons": [
    {"text": "Orion Portal not usable (requested), 7 days after request", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-1", "type": "BLOCKED", "resolved": false},
    {"text": "Helix Service Desk not usable (requested), 7 days after request", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-2", "type": "BLOCKED", "resolved": false},
    {"text": "Access usable was expected by 09 Oct 2026 and has no evidence yet (3 working days overdue)", "source_ids": ["EV-002"], "kind": "forecast", "milestone_id": "M1"},
    {"text": "No owner or next follow-up date recorded for the delayed accounts", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-3", "type": "MISSING", "resolved": false},
    {"text": "No expected readiness date recorded: the target is the Reallocation plan (start date + 40 working days)", "source_ids": [], "kind": "forecast"}
  ],
  "suggested_adjustment": {"new_date": "2026-12-07", "state": "proposed",
                           "reason": "Projected 3 working days after the target: Orion Portal not usable (requested), 7 days after request"}
}
```

A reached M5 also carries `"level"`. A resolved flag appears as a reason with its resolution appended and
`"resolved": true`. Portfolio rows carry the same top-level fields except `milestones`, `reasons`, `plan_*`,
`target_source_ids` and `target_reason`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| F1 | Milestones M1-M5 in order. Reached only with a receipt (`source_id` + exact quote); the tracker alone never reaches one. No implied milestones: `no_evidence` once due, `pending` before, and it does not count for pace | `forecast` (milestone loop) | `tests/test_forecast.py::test_f1_eva_access_has_no_evidence_and_nothing_is_implied`, `::test_f1_fact_without_quote_does_not_reach_a_milestone`, `::test_f1_not_yet_due_is_pending` |
| F2 | M1 counts only when every system's latest access state is usable. M5 only from a technical-owner validation recorded by the user. Only a validation at a ready level drives pace and ends the forecast (projected = validation date); a lower level marks M5 and pace keeps coming from the execution milestones | `forecast`, `main.record_validation` | `tests/test_forecast.py::test_f2_access_needs_every_system_usable`, `::test_f2_technical_lead_claim_alone_does_not_reach_m5`, `::test_f2_recorded_validation_reaches_m5_with_its_receipt`, `::test_f2_validation_below_ready_marks_m5_but_does_not_drive_pace`, `::test_f2_validation_at_a_ready_level_ends_the_forecast`, `tests/test_api_pipeline.py::test_validation_needs_a_technical_owner_source`, `tests/test_store.py::test_validated_level_and_date_are_exposed` |
| F3 | Target = the user's latest adjustment, else an expected readiness date recorded in evidence, else start + plan working days (60 default, Reallocation 40, overridable per project and role), shown as `default` | `plan_for`, `forecast` | `tests/test_forecast.py::test_f3_plan_by_movement`, `::test_f3_project_and_role_overrides_most_specific_wins`, `::test_f3_user_adjustment_wins_then_recorded_date`, `::test_f3_target_reason_is_exposed` |
| F4 | Expected dates: M1 = start + `m1_working_days`; others = start + share x plan. A user adjustment moves every expected date by the working days the target moved | `forecast` | `tests/test_forecast.py::test_f4_expected_dates_from_start_and_plan`, `::test_f8_accepting_the_suggestion_rebaselines_the_plan` |
| F5 | Pace from evidenced milestones only: behind = working days past the expected date of the next milestone after the furthest reached one; ahead = how early the furthest was reached. Projected = target +/- days | `forecast` | `tests/test_forecast.py::test_f5_as_of_moves_pace`, `::test_f6_eva_ahead_from_technical_lead_evidence`, `::test_f6_leo_blocked_is_clearly_behind_and_projection_moves` |
| F6 | `cant_tell` when stale, project or start missing, or tracker only. Blocked access is always behind, clearly. Tolerance 2 working days; slightly up to 5, clearly beyond. Self-reported progress (Employee) capped at `on_track` and marked | `forecast` | `tests/test_forecast.py::test_f6_cant_tell_when_stale_project_missing_or_tracker_only`, `::test_f6_slightly_vs_clearly_behind`, `::test_f6_owen_self_reported_is_capped_at_on_track`, `::test_f6_same_progress_from_technical_lead_is_ahead`, `::test_f6_later_as_of_without_news_becomes_stale` |
| F7 | Every pace and projection lists its reasons (every flag, resolved ones marked; overdue and missing milestones; the default target) with source ids | `forecast` (`reason`, `flag_reason`) | `tests/test_forecast.py::test_f7_every_flag_is_a_reason`, `tests/test_store.py::test_validation_resolves_the_conflict_and_keeps_it` |
| F8 | The tool never changes a target. It proposes one (`state: "proposed"`) when the projection is more than the tolerance after the target. Only the user changes it, with a required reason, audited | `forecast`, `main.adjust_target` | `tests/test_forecast.py::test_f8_suggestion_is_proposed_and_target_unchanged`, `::test_f8_accepting_the_suggestion_rebaselines_the_plan`, `tests/test_api_pipeline.py::test_target_needs_a_reason_and_a_valid_date`, `::test_target_is_stored_and_audited` |

**Interactions:** receives facts (Extractor), flags (Validator), validations and adjustments (Orchestrator,
from the store). Output goes to the case view and portfolio rows; milestones are saved by the Orchestrator.
The Planner does not use it.
**AI use:** none.
**Human check:** the user reads pace, projection and reasons, and decides whether to adjust the target
(reason required). Accepting a suggestion means posting it as a target adjustment.
**Failure handling:** no start date -> no expected dates, `cant_tell`. Unparseable readiness dates are ignored.
**Limitations:**
- Working days ignore public holidays.
- Milestone mapping is keyword-based on free-text `kt_progress` values.
- After a target adjustment the pace can still be `behind` with `pace_days: 0` while access is blocked
  (asserted in `test_f8_accepting_the_suggestion_rebaselines_the_plan`).
- The suggestion is never applied automatically; there is no "accept" endpoint other than posting the target.
- `plan_overrides` is empty in `rules.yaml`; it is edited in the file, not in the UI.

---

## 11. Next-Action Planner (rules)

**Responsibility:** turns flags into concrete follow-up actions with an owner, a due date and a reason.
**File:** `app/agents/next_action.py`. **Triggered by:** after forecasting.
**Skills:** `pick_action`, `resolve_owner`, `add_working_days`.

**Inputs:** case record, flags, readiness suggestion (with any recorded validation), `rules.yaml` (`planner`,
`thresholds`, `actions_by_flag`, `fallback_owner_role`, `readiness_authority`, `access_follow_up`), evidence, facts.

**Outputs** (ONB-002, card 1, as returned in the case view after the Writer and the Orchestrator):

```json
{
  "action_id": "AC-002-1",
  "action": "Find who must approve Orion Portal for Leo and get the access approved",
  "owner_role": "PMO Coordinator",
  "owner_name": null,
  "due_date": "2026-10-15",
  "reason": "Orion Portal not usable (requested), 7 days after request; No owner or next follow-up date recorded for the delayed accounts",
  "flag_ids": ["FL-002-1", "FL-002-3"],
  "draft_text": "Hello PMO Coordinator,\n\nRegarding Leo Marin (Nimbus): Orion Portal not usable (requested), 7 days after request; No owner or next follow-up date recorded for the delayed accounts. Could you approve Orion Portal access, or tell us who the approver is?\n\nThanks",
  "state": "proposed",
  "kind": "chase_blocker_owner",
  "severity": "high",
  "rule": "P1",
  "draft_source": "template",
  "request": "Could you approve Orion Portal access, or tell us who the approver is?",
  "seq": 1,
  "signature": "chase_blocker_owner|Find who must approve Orion Portal for Leo and get the access approved",
  "still_needed": true,
  "decided_at": null
}
```

Card kinds: `chase_blocker_owner`, `escalate_request`, `align_with_authority`, `request_status_update`,
`request_missing_info` (from `actions_by_flag`), plus `confirm_readiness` and `request_update` (from `planner`).
The Planner numbers cards `AC-<suffix>-<n>`; the Orchestrator then keeps the stored id for an action it has
seen before (section 5).

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| P1 | One action per owner and problem; related flags grouped. Order: (a) one per blocked system, V4 joins it; (b) one escalation per UNANSWERED request to its recipient, with the related MISSING flags; (c) per CONFLICT, inform the lower authority; (d) pending readiness: ask the Technical Lead to confirm and set a date, or the line manager to name one; (e) everything else: one update request to the line manager | `propose` | `tests/test_next_action.py::test_p1_leo_one_action_per_blocked_system`, `::test_p1_same_system_blocked_twice_gives_one_action`, `::test_p1_lina_unanswered_escalates_to_its_to_role`, `::test_p1_eva_conflict_informs_lower_authority`, `::test_p1_eva_pending_readiness_asks_technical_lead`, `::test_p1_owen_no_technical_lead_in_evidence_asks_manager_to_name_one`, `::test_p1_readiness_without_any_flag_makes_no_card`, `::test_p1_remaining_flags_one_request_to_line_manager`, `::test_no_flags_no_actions`, `tests/test_traps.py::test_owen_needs_review_date` |
| P2 | Owner: a person or role named in the evidence first (V4); else the role that reported the delay; else, when the owner is unknown (an unnamed approver, i.e. the quote contains a `blocked_owner_unknown_markers` word, or no line manager), the PMO Coordinator | `propose`, `validator.access_followups` | `tests/test_next_action.py::test_p2_aron_without_manager_goes_to_pmo`, `::test_p2_leo_unnamed_approver_goes_to_pmo_named_reporter_keeps_it`, `tests/test_e4_v4.py::test_v4_named_owner_drives_the_planner_and_the_access_list` |
| P3 | Due in 1 working day for high severity, otherwise 2, counted from the later of the scenario date and the latest evidence date, skipping weekends | `add`, `add_working_days`, `scenario_date` | `tests/test_next_action.py::test_p3_add_working_days_skips_weekends`, `::test_p3_high_is_one_working_day_else_two`, `::test_p3_counts_from_newer_evidence_date` |
| (no id) | Every card is `proposed`, has an owner, reason, flags and a weekday due date; every flag is covered; output is stable | `propose` | `tests/test_next_action.py::test_invariants`, `::test_matches_mock_actions` |

**Interactions:** receives flags (Validator), follow-ups (Validator `access_followups`), the suggestion
(Readiness Assessor, with any recorded validation), evidence and facts. Hands cards to the Writer; the
Orchestrator then merges them with stored actions.
**AI use:** none.
**Human check:** the user approves (optionally with edited text) or rejects every card via
`POST /api/actions/{id}/decision`. Approval is logged with `sent: false`.
**Failure handling:** owner falls back to the PMO Coordinator (P2).
**Limitations:**
- Due dates differ from `data/mock_api.json` for ONB-002, ONB-003 and ONB-004; the code applies P3 strictly
  (`DUE_DIFFERS` in `tests/test_next_action.py`).
- A person named in the evidence (e.g. "Mara Lind") is put in `owner_role`; `owner_name` stays `null`.
- The next follow-up date read by V4 is shown in the access list; it does not set the action's due date (P3 does).
- When the owner is the PMO Coordinator, the draft greets "Hello PMO Coordinator," even though that role is the
  one acting.

---

## 12. Follow-up Writer (template)

**Responsibility:** drafts a short, polite follow-up message for each proposed action.
**File:** `app/agents/writer.py`. **Triggered by:** after planning. **Skills:** `draft_message`.
**Kind:** `rules` in `agents.yaml`; template only. **No LLM is used.**

**Inputs:** action cards (Planner: owner, reason, the planner's request) and the case record (employee, project).
**Outputs:** the same cards with `draft_text` replaced and `draft_source: "template"`. Example
(ONB-002, AC-002-2):

```json
{"action_id": "AC-002-2", "owner_role": "Access Support", "owner_name": null,
 "draft_text": "Hello Access Support,\n\nRegarding Leo Marin (Nimbus): Helix Service Desk not usable (requested), 7 days after request. Could you make Helix Service Desk usable, or share a ticket number and an expected date?\n\nThanks",
 "draft_source": "template", "state": "proposed"}
```

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| W1 | Use only facts from the case: recipient, employee, project, flag reasons, the planner's request. No invented dates, names or promises | `draft` | `tests/test_api_pipeline.py::test_writer_drafts_use_case_facts_only` |
| W2 | Template only for now; an LLM version must fall back to this template | `write` (`draft_source: "template"`) | `tests/test_api_pipeline.py::test_writer_drafts_use_case_facts_only` |
| W3 | Nothing is sent; drafts wait for approval and are sent by the user | `write` keeps `state`; `main.decide_action` returns `sent: false` | `tests/test_api_pipeline.py::test_action_decision_is_saved_never_sent`, `tests/test_next_action.py::test_invariants` |

**Interactions:** receives cards from the Planner; the Orchestrator then merges them with stored actions
(stable id, state, edited text) and hands them to the case view.
**AI use:** none today. **Planned:** LLM draft with this template as fallback.
**Human check:** the user edits the draft before approving; the user sends it outside the tool.
**Failure handling:** none needed (pure template).
**Limitations:** fixed wording; reasons are pasted as written by the Validator (for example "not usable
(requested)"). The planner's own draft (signed "PMO Coordinator") is always overwritten by this one.
An edited draft is kept with the action (`edited_text`).

---

## 13. Knowledge Curator (rules)

**Responsibility:** keeps a central index of reusable KT material as folder references only.
**File:** `app/agents/curator.py`. **Triggered by:** after writing (last step). **Skills:** `index_reference`.

**Inputs:** `doc_location` facts and their messages (to detect "do not copy" wording).
**Outputs:** per case `doc_links`; across cases `GET /api/knowledge` (built from the cases that have a
`doc_location` fact). ONB-006:

```json
{"label": "Atlas training guide and runbook", "path": "/Team/Operations/Onboarding",
 "source_id": "EV-008", "note": "Project-owned: reference only, do not copy"}
```

Index entry: the same fields plus `"project": "Atlas"` and `"case_ids": ["ONB-006"]`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| K1 | Store the folder path and its source message, never a copy of the documents | `curate` | `tests/test_traps.py::test_atlas_docs_reference_only`, `tests/test_api_pipeline.py::test_knowledge_index_keeps_folder_reference_only` |
| K2 | Mark material "Project-owned - reference only, do not copy" when the source says it must not be copied | `PROJECT_OWNED` regex, `NOTE_OWNED` | `tests/test_api_pipeline.py::test_knowledge_index_keeps_folder_reference_only` |

**Interactions:** receives facts from the Extractor; output goes to the case view and the knowledge index.
**AI use:** none (the path itself comes from an extracted, quote-checked fact).
**Human check:** none.
**Failure handling:** no `doc_location` facts -> empty list.
**Limitations:** K2 detection is a fixed regex.

---

## 13b. Progress Brief (LLM, on request; not in the per-case pipeline)

**Responsibility:** writes a short, cited summary of one person's evidence, and answers the user's questions
about that person from the same evidence. It decides nothing and recommends nothing.
**File:** `app/agents/brief.py`. **Kind:** `llm` (rules check every sentence). `pipeline: false` in
`config/agents.yaml`: it is not one of the 8 pipeline agents and is not in the case trace.
**Triggered by:** the person page (`GET /api/cases/{id}/brief`) and a question (`POST /api/cases/{id}/ask`).
**Skills:** `summarize_evidence`, `answer_question`.

**Inputs:** the case after a pipeline run (`pipeline.run_case`, `explain=False`): this person's messages
(tracker rows excluded) and stored facts. `doc_location` facts are removed, and a message that only points to
project documents is not sent at all (`brief.inputs`).

**Outputs**

Brief (`brief.build`):

```json
{"paragraphs": [{"text": "Nova VPN is active.", "source_ids": ["EV-002"]}],
 "generated_by": "llm", "as_of": "2026-10-14"}
```

Template paragraphs (B4) are one per fact: `"<dd Mon yyyy>: <subject>: <value> (\"<quote>\")"` with its
`source_ids`, and `generated_by: "template"`.

Answer (`brief.ask`), request `{"question": "..."}`:

```json
{"answer": "Nova VPN is active.", "source_ids": ["EV-002"], "generated_by": "llm"}
```

Nothing answers -> `{"answer": "No evidence about this yet.", "source_ids": [], "generated_by": "llm" | "template"}`.
Question blank or over 500 characters -> 400; unknown case -> 404; `DATA_SOURCE=mock` -> 409.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| B1 | Only this person's messages and facts; `doc_location` facts (project documents) are never sent and stay links in the case view | `inputs` | `tests/test_brief.py::test_brief_never_sends_project_documents`, `tests/test_ask.py::test_project_documents_are_never_used` |
| B2 | Every sentence must cite evidence ids like `[EV-003]`; a sentence citing none, or any id that is not this person's evidence, is dropped. Ids are removed from the shown text and returned in `source_ids` | `check_sentence`, `checked` | `tests/test_brief.py::test_brief_drops_invented_source_ids`, `::test_brief_drops_uncited_sentences_and_invented_judgements`, `tests/test_ask.py::test_invented_ids_are_removed`, `::test_only_invented_ids_means_no_evidence` |
| B3 | A sentence with a date (`14 Oct 2026` or `2026-10-14`) or a pace/status word (`ahead`, `behind`, `on track`, `at risk`, `late`, `delayed`, `blocked`, `ready`, `on schedule`) that its cited messages do not contain is dropped | `DATE`, `JUDGEMENTS`, `check_sentence` | `tests/test_brief.py::test_brief_drops_uncited_sentences_and_invented_judgements`, `tests/test_ask.py::test_no_pace_or_status_beyond_the_facts` |
| B4 | Offline, on any LLM error, or when no sentence survives B2-B3: the template lists the facts by date with their quotes and sources | `template`, `build` | `tests/test_brief.py::test_brief_template_when_offline` |
| B5 | Answers follow B1-B3. When the evidence does not answer (the LLM says so, or nothing survives the checks) the answer is "No evidence about this yet." Asking is read-only: nothing is stored, audited or changed | `ask`, `main.ask_about_person` | `tests/test_ask.py::test_unanswerable_question_from_the_llm`, `::test_only_invented_ids_means_no_evidence`, `::test_asking_is_read_only`, `::test_question_is_required` |
| B6 | Offline or on an LLM error, the answer lists the facts whose subject, value or quote shares a word (3+ letters, stop words removed) with the question, with sources; none -> "No evidence about this yet." | `offline_answer`, `_words`, `STOP` | `tests/test_ask.py::test_offline_answer_lists_matching_facts`, `::test_unanswerable_question_offline` |
| (no id) | The brief is cached in the `briefs` table keyed by the person's non-tracker evidence ids and rebuilt when they change | `brief.signature`, `db.get_brief`, `db.save_brief`, `main.progress_brief` | `tests/test_brief.py::test_brief_is_cached_and_regenerated_on_new_evidence` |

**Interactions:** reads what the pipeline produced (stored messages and facts from the Extractor). Its output
goes only to the person page; no other agent reads it.
**Human check:** the user reads the brief and answers as summaries; every sentence lists its source ids,
and the status, pace and actions shown beside it come from the rules agents, not from the brief.
**Failure handling:** LLM error or invalid shape -> template (brief) or keyword answer (ask); a person with
no messages -> template brief with no LLM call, or "No evidence about this yet." with no LLM call.
**Limitations:** B3 is a fixed word list and two date formats; a judgement worded differently (for example
"slow progress") passes. The checks do not compare the sentence's other content with the message. Offline
(`LLM_PROVIDER=mock`) a brief or answer has a cached LLM answer only if one was seeded, so the brief is usually
the template. The cache key is the evidence ids only: the stored `as_of` is the one at creation.

---

## 14. Purposeful AI use

**Where the LLM adds value.** Onboarding evidence arrives as free text (emails, check-ins, uploaded files).
Reading "Orion Portal is still awaiting application-owner approval" into
`access_state = requested` is a language task. Writing a readable one-line explanation of a decided status
is also a language task, and so is turning a dozen dated messages into a short readable summary or a direct
answer to "Which systems work?". Everything else is rules, including the V4 owner and follow-up date, which are read
with fixed patterns.

| Use | Agent | LLM input | LLM output | Checked by code |
| --- | --- | --- | --- | --- |
| Read a message into facts | Evidence Extractor | One message: from/to role, date, subject, text, the list of fact types | `{"facts": [{type, subject, value, quote}]}` | Object with a `facts` list (E4, retried once); type, value set, non-empty subject/value, quote found in the source (E2, E3). Tracker rows are never sent (E5). Each message is extracted once and stored |
| Word the status explanation | Status Reconciler | Employee, project, start date, tracker status, decided status and confidence, readiness basis, flag reasons | `{"explanation": "..."}` | Only the `explanation` key is read; status and confidence are fixed before the call (S4). Single real case only |
| Summarise one person | Progress Brief (`summarize_evidence`) | Employee name; this person's messages (id, date, sender role, text) and facts, without project documents (B1) | `{"paragraphs": [{"text": "..."}]}` | Each sentence must cite only this person's ids (B2) and add no date or pace/status word absent from the cited messages (B3); else dropped. Nothing left -> template (B4). Cached per evidence set |
| Answer a question about one person | Progress Brief (`answer_question`) | Employee name, the question (max 500 characters), the same messages | `{"answer": "..."}` | Same B2-B3 checks; nothing left -> "No evidence about this yet." (B5). Error -> keyword match over facts (B6). Read-only |

**What the LLM may not do.** It never decides a status, flag, readiness level, pace, milestone or date.
Every fact must carry `source_id` and a quote that appears in the source; code rejects the rest. The
milestone receipts, flags, pace and projections are computed only from accepted facts.

**Where the LLM is never called:** tracker rows, case lists (`GET /api/cases`, `GET /api/meta`,
`GET /api/knowledge`), synthetic people, the Follow-up Writer.

**Human checks.** The user previews extracted and rejected facts before saving new evidence; sees tracker
status beside evidence status; approves or rejects every action; records technical-owner validation; is the
only one who changes a target date. Brief and answers are read as summaries with their source ids; they
change nothing.

**Provider and offline fallback** (`app/llm.py`, `.env`):

| Setting | Effect |
| --- | --- |
| `LLM_PROVIDER=mock` (code default; `.env.example`; forced in `tests/conftest.py`) | Reads `data/llm_cache/<sha256(prompt)[:16]>.json`. No cached answer -> error -> E4 (no facts, `needs_review`); reconciler uses the template |
| `LLM_PROVIDER=gemini` | Google GenAI, model `GEMINI_MODEL` (default `gemini-2.5-flash`), JSON response, temperature 0. Live answers are written to the cache; on a live error the cached answer is used if present |
| `LLM_PROVIDER=groq` | Raises `NotImplementedError` (handled as an LLM error). **Planned** |
| `DATA_SOURCE=pipeline` (code default and `.env.example`) | Every endpoint runs the agents over the SQLite store |
| `DATA_SOURCE=mock` | API serves the frozen `data/mock_api.json`; no agents run; nothing is stored (target, validation and upload return 409) |
| Follow-up Writer | Template only; no LLM call at all |
| Progress Brief, no cached answer | Brief = template (B4); answer = keyword match over facts (B6) |

**Limitations.** The cache is hand-seeded for the 8 stored messages and the demo email, so offline runs
reproduce those only. The explanation text is not checked for invented content. Brief and answer sentences
are checked only for citations, dates and a fixed list of pace/status words (B2-B3), not for every claim. `schema_hint` in
`complete_json` is accepted but unused.

---

## 15. Human checks: what stays proposed

| Item | State until the user acts | User action | Enforced in |
| --- | --- | --- | --- |
| Action card and draft | `proposed` | Approve (optionally edit) or reject; logged, `sent: false`. The decision stays with the stable action id | `main.decide_action`, `db.decide_action` |
| Target adjustment suggestion | `suggested_adjustment.state = "proposed"` | `POST /target` with `new_date` and a non-blank `reason` | `forecast.py` (F8), `main.adjust_target` |
| Readiness suggestion | `tl_decision.state = "pending"` | `POST /validation` with level and a Technical Lead / Technical Manager `source_id` | `readiness._pending` (R4), `main.record_validation` |
| Readiness CONFLICT | `status: "open"` | Resolved only by a recorded technical-owner validation; the flag is kept and its follow-ups stay proposed | `pipeline._resolve_conflicts` |
| New evidence (pasted) | Preview only | `POST /evidence` saves and audits | `main.preview_evidence`, `main.save_evidence` |
| New evidence (file, including `.pdf`) | - | `POST /evidence/upload` saves and audits (no separate preview). A scanned PDF is refused (422) so nothing unread is stored | `main.upload_evidence`, `main._pdf_text` |
| Progress Brief and answers | Read-only text with source ids | Read; open the cited messages. Nothing to approve: they change nothing and are not audited | `brief.py` (B2-B5), `main.progress_brief`, `main.ask_about_person` |

`POST /api/cases/{id}/readiness` is kept for the mock contract only; it stores nothing.

---

## 16. Data traps

| Case | Problem | Rule ids | Test |
| --- | --- | --- | --- |
| ONB-005 Eva | Line Manager says closed; Technical Lead says Ready with Support | V9, V10, R1, S3, P1 | `tests/test_traps.py::test_eva_conflict_technical_lead_wins`, `tests/test_readiness.py::test_r1_eva_technical_lead_wins_over_line_manager` |
| ONB-005 Eva, after validation | The conflict is settled by the Technical Lead but must stay visible | V9, S3, F7 | `tests/test_store.py::test_validation_resolves_the_conflict_and_keeps_it` |
| ONB-002 Leo | Access requested/approved is not usable; no owner or follow-up date | V3, V4, S1, F6, P1, P2 | `tests/test_traps.py::test_leo_blocked_on_access`, `tests/test_forecast.py::test_f6_leo_blocked_is_clearly_behind_and_projection_moves`, `tests/test_e4_v4.py::test_v4_application_owner_approval_names_no_owner` |
| ONB-002 demo email | Newer message supersedes old access state; the Orion action stays listed as it was | V3 (latest state), V4 | `tests/test_traps.py::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked`, `tests/test_api_pipeline.py::test_demo_email_through_the_api`, `tests/test_store.py::test_demo_email_keeps_the_orion_action_as_it_was` |
| ONB-007 Iris | Tracker "On Track", no update since 20 Sep | V2, V5, S2, R3, F6 | `tests/test_traps.py::test_iris_stale_cannot_be_judged`, `tests/test_readiness.py::test_r3_iris_shadowing_only_gives_no_suggestion` |
| ONB-009 Lina | Request unanswered; project missing | V1, V6, V7, S2, P1 | `tests/test_traps.py::test_lina_missing_and_unanswered`, `tests/test_next_action.py::test_p1_lina_unanswered_escalates_to_its_to_role` |
| ONB-008 Theo | Tracker "Blocked" with no reason | V8, S1 | `tests/test_traps.py::test_theo_blocked_without_reason`, `tests/test_reconciler.py::test_s1_theo_tracker_only_blocked_is_low` |
| ONB-010 Owen | Self-reported partial progress, no review date | V7, R2, R5, S3, F6, P1 | `tests/test_traps.py::test_owen_needs_review_date`, `tests/test_forecast.py::test_f6_owen_self_reported_is_capped_at_on_track`, `tests/test_readiness.py::test_r5_employee_independent_only_is_capped` |
| ONB-006 Noah / Atlas | Docs must not be copied; start passed, still Pre-Onboarding | K1, K2, V12 | `tests/test_traps.py::test_atlas_docs_reference_only`, `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` |
| ONB-003 Nora | Project missing and stale | V1, V2, S2 | `tests/test_reconciler.py::test_s2_project_missing_or_unanswered_is_low` |
| ONB-004 Aron | No manager | V1, P2 | `tests/test_next_action.py::test_p2_aron_without_manager_goes_to_pmo` |
| ONB-001 Mila | Only the tracker speaks | V11, S3, F6 | `tests/test_reconciler.py::test_s3_no_readiness_uses_tracker_stage_low`, `tests/test_forecast.py::test_f6_cant_tell_when_stale_project_missing_or_tracker_only` |
| Any | A Line Manager says "Ready" | R5 | `tests/test_readiness.py::test_r5_line_manager_can_never_reach_a_ready_level` |
| Any | LLM invents a quote | E2 | `tests/test_traps.py::test_extractor_rejects_invented_quote` |
| Any | LLM answers plain text or invalid JSON | E4 | `tests/test_e4_v4.py::test_e4_invalid_output_twice_means_manual_review_and_no_facts` |

---

## 17. What is real vs simulated

| Area | Real (implemented and tested) | Simulated or not built |
| --- | --- | --- |
| Rules engine | Validator, Readiness, Reconciler decisions, Forecaster, Planner, Curator; values from `config/rules.yaml` | - |
| Pipeline | `app/pipeline.py` runs all 8 agents per case, with trace | - |
| API | FastAPI in `app/main.py`, pipeline mode by default (`DATA_SOURCE=pipeline`, also in `.env.example`) | `DATA_SOURCE=mock` serves frozen `data/mock_api.json` |
| Store | SQLite `data/pixel.db` (9 tables, section 4.1); uploads in `data/uploads/` | - |
| Evidence | 10 cases from `data/tracker.csv`, 8 messages from `data/evidence.json`; pasted text and uploaded `.txt`/`.eml`/`.md`/`.pdf` files (PDF text via `pypdf`) are extracted and saved | No email, Teams or tracker integration. No OCR: scanned PDFs are refused (422) |
| Progress Brief | Cited brief and "Ask about this person" answers, checked by B2-B3, brief cached in `briefs` | Offline (mock LLM) the brief is the template and answers are keyword matches unless a cached answer exists |
| Scale | 1,000 synthetic people (`scripts/seed.py`), paged list under 1 s | The people are fictional and generated by rules, not real data |
| Sending | Decisions are logged | Nothing is ever sent (`sent: false`, "Simulated: logged, not sent") |
| LLM | Gemini provider wired in `app/llm.py` | Tests and default runs use hand-seeded cached answers (`LLM_PROVIDER=mock`). Groq: **Planned** |
| Writer | Template drafts | LLM drafting: **Planned** |
| Users | One user; audit actor is the constant "Business Owner" (`app/db.py USER`) | No login or roles |
| Frontend | `frontend/` (HTML, CSS, Alpine.js served locally) on the live API, paged portfolio with header totals; case page with upload form (`.pdf`, `.txt`, `.eml`, `.md`), Progress Brief and "Ask about this person" | The upload form offers a fixed list of sender roles and no `to_role`. Falls back to `frontend/mock/mock_api.json` when there is no backend |

---

## 18. Assumptions and Business Owner answers

Full list with config keys: [DECISIONS.md](DECISIONS.md). Summary:

- **Confirmed 26 Nov 2026:** the tool must not decide; he is the only user and tracks many (thousands of)
  people; target duration varies by project and role (e.g. 3 months); he checks progress during onboarding
  (e.g. after one month) and may adjust the duration.
- **Decided 26 Nov 2026:** strict receipts; no implied milestones; self-reported progress capped at on track;
  "Ready with Support" counts as ready (`ready_levels`); a Line Manager cannot make anyone Ready, neither as
  final outcome nor as suggestion (R5, capped at Partially Ready); SQLite store; list body plus headers;
  synthetic data without the LLM; stable action ids; a resolved conflict is kept; V4 patterns are rules only.
- **Still open:** staleness (7 days), unanswered (3 working days), plan lengths (60 / 40), milestone shares,
  tolerances (2 / 5 working days), authority order, holidays, action due dates.

---

## 19. Planned (not implemented)

- Follow-up Writer with the LLM, template as fallback (W2).
- Groq backup provider.
- OCR for scanned PDFs (today they are refused with 422).

---

## 20. Limitations and inconsistencies found

1. **Writer is template-only.** `agents.yaml` says so (W2); no LLM drafting.
2. **UI upload form has fixed sender roles** (Access Support, Technical Lead, Technical Manager, Line Manager,
   KT Owner, PMO Coordinator, Employee) and sends no `to_role`; the API accepts any role and a `to_role`.
3. **Explanations differ from the mock wording.** Template explanations are not the text in
   `data/mock_api.json`; tests compare status and confidence only.
4. **Due dates follow P3 strictly** and differ from the mock for ONB-002, ONB-003 and ONB-004.
5. **Self-reported roles defined twice:** `readiness.py SELF_REPORTED = ("Employee", "Tracker")` vs
   `rules.yaml forecast.self_reported_roles: [Employee]`.
6. **Unused config:** `access_states` and `storage_rules` in `rules.yaml` are not read by code
   (`access_done_state` is). `app/data.py requirements()` loads `data/requirements.json` but nothing calls it.
7. **Docstring drift:** `next_action.py` says the Follow-up Writer "replaces it with an LLM draft"; the Writer is
   template only. `extractor.py` says E4 covers "invalid JSON" and points to "section 2" of this document (E4
   covers any invalid output; the Extractor is section 6). The reconciler prompt addresses a "PMO Coordinator",
   not the Business Owner. The yaml comment on `forecast.ready_levels` still says "assumption" (decided D4).
8. **Scale:** each list request recomputes the rules for every case (no result cache). Tested for 1,000 people
   (under 1 s); `GET /api/meta` also recomputes every case; larger sets are not tested.
9. **Offline extraction:** in mock mode, new pasted or uploaded text (including PDF text) has no cached
   answer, so it gets no facts and is marked `needs_review` (E4).
10. **Trace:** `llm_used` is `true` for the extractor of a real case even when its facts come from the store.
11. **Action identity** is kind plus text; a changed owner gives a new card (the old one stays with
    `still_needed: false`). A stored action keeps its first due date.
12. **Planner owner fields:** a person named in the evidence goes into `owner_role`; `owner_name` stays `null`.
13. **Synthetic data** covers the pace spread (ahead, on track, behind, can't tell), not every data trap: it has
    no readiness conflicts and no unanswered requests. Synthetic facts bypass the extractor's checks; the
    generator writes each quote as a sentence of its message (tested).
14. **Working days** ignore public holidays everywhere.
15. **Progress Brief checks are narrow.** B3 is a fixed word list (`brief.JUDGEMENTS`) and two date formats;
    other wording of pace or status passes, and the rest of a sentence is not compared with its message.
    Offline the brief is the template and answers are keyword matches (B4, B6).
16. **Brief cache key** is the person's evidence ids only. The cached `as_of` is the date at creation, and a
    change in facts for the same messages (for example a re-extraction) does not rebuild the brief.
17. **PDF text** is the page text joined with whitespace collapsed; layout, tables and attachments are lost.
    Scanned PDFs are refused (no OCR).
