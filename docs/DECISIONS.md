# Pixel: decisions and assumptions

Last updated 26 Nov 2026. The agent specification is in [AGENT_SPEC.md](AGENT_SPEC.md).

## 1. Who we prioritised

**The Business Owner**, in the "Management" role of the brief (section 2): he needs to understand readiness,
risks, delays and areas requiring intervention.

Why:
- He is the only user of the tool (confirmed at the 26 Nov 2026 checkpoint).
- The other roles (PMO Coordinator, Line Manager, Technical Lead, Technical Manager, Access Support,
  KT Owner, Employee) appear only as **sources of evidence** (their messages) and as **owners of follow-ups**
  (who an action card is addressed to). None of them logs in.
- In code the audit actor is the constant `USER = "Business Owner"` (`app/db.py`).

## 2. Business Owner answers (checkpoint, 26 Nov 2026)

| # | What he said | How the product responds | Where |
| --- | --- | --- | --- |
| A1 | The tool must not decide anything; it supports his tracking. | Rules compute flags, status, pace and dates; the LLM only extracts facts and words an explanation. Everything that would be sent or changed stays `proposed` or `pending`: action cards (`state: "proposed"`, approval logged with `sent: false`), target suggestions (`suggested_adjustment.state: "proposed"`), readiness (`tl_decision.state: "pending"` until he records a technical-owner validation). | `app/agents/next_action.py`, `app/agents/forecast.py` (F8), `app/agents/readiness.py` (R4), `app/main.py` (`decide_action`). Tests: `tests/test_api_pipeline.py::test_action_decision_is_saved_never_sent`, `tests/test_forecast.py::test_f8_suggestion_is_proposed_and_target_unchanged`, `tests/test_readiness.py::test_r4_readiness_matches_mock_and_stays_pending` |
| A2 | He tracks many (thousands of) people and is the only user. | Portfolio view: `GET /api/cases` returns one summary row per person with evidence status, pace, projected date, progress, severity and open actions, with paging, filters (project, manager, pace, name), sorting (most behind first by default) and totals per pace and project in the `X-Total-Count` and `X-Totals` headers. State is in SQLite (`app/db.py`). Tested with 1,000 synthetic people: under 1 second per list request. No logins or roles; one audit actor. | `app/db.py`, `app/pipeline.py` (`summary`, `run_all`), `app/main.py` (`list_cases`), `app/synthetic.py`, `scripts/seed.py`. Tests: `tests/test_traps.py::test_portfolio_lists_all_cases`, `tests/test_api_pipeline.py::test_summary_and_case_include_forecast_fields`, `tests/test_store.py::test_list_paging_filters_and_totals`, `::test_list_answers_in_under_a_second_for_1000_people` |
| A3 | Target onboarding duration varies by project and role (e.g. 3 months). | Plan length per case, most specific first: project + role > role > project (`forecast.plan_overrides`), then movement (`forecast.plan_by_movement`), then the default. The default of 60 working days is about 12 weeks, close to his "3 months". A readiness date recorded in evidence replaces the plan. Role matches a `role_info` fact. `plan_overrides` is empty today; it is edited in `config/rules.yaml`, not in the UI. | `app/agents/forecast.py` (`plan_for`). Tests: `tests/test_forecast.py::test_f3_plan_by_movement`, `::test_f3_project_and_role_overrides_most_specific_wins` |
| A4 | He checks progress during onboarding (e.g. after 1 month) to see if each person is ahead, on track or behind, and may adjust the duration. | `as_of` on `GET /api/cases` and `GET /api/cases/{id}` shows the state at any date (later evidence ignored). Pace is `ahead`, `on_track`, `behind` or `cant_tell`, with days, severity and reasons. He adjusts by setting a new target date (`POST /api/cases/{id}/target`); a reason is required, the change is audited, and every milestone's expected date moves with it. | `app/pipeline.py` (`compute`), `app/agents/forecast.py` (F3-F8), `app/main.py` (`adjust_target`). Tests: `tests/test_api_pipeline.py::test_as_of_parameter`, `::test_target_needs_a_reason_and_a_valid_date`, `::test_target_is_stored_and_audited`, `tests/test_forecast.py::test_f8_accepting_the_suggestion_rebaselines_the_plan` |

Note on A4: he adjusts a target **date**, not a duration in days. The effect is the same: the plan is
re-baselined by the working days the target moved.

## 3. Decisions taken on 26 Nov 2026

### 3.1 Product rules

| # | Decision | Reason | Enforced in code | Proved by |
| --- | --- | --- | --- | --- |
| D1 | **Strict receipts.** Every fact needs `source_id` and a quote found in its source. A milestone counts only with a receipt. | The Business Owner must be able to check every claim; the LLM can misread or invent. | `app/agents/extractor.py` (`quote_is_valid`, `check_fact`, E2); `app/agents/forecast.py` (only facts with `source_id` and `quote` count, F1); every flag carries `source_ids` | `tests/test_traps.py::test_extractor_rejects_invented_quote`, `tests/test_forecast.py::test_f1_fact_without_quote_does_not_reach_a_milestone`, `tests/test_traps.py::test_validator_flags_match_expected`, `tests/test_store.py::test_every_stored_fact_quote_is_in_its_evidence` |
| D2 | **No implied milestones.** Without a receipt a milestone is `no_evidence` once its expected date has passed, otherwise `pending`. A later milestone does not imply an earlier one. | Implied progress hides gaps (e.g. access never confirmed usable). | `app/agents/forecast.py` (milestone status) | `tests/test_forecast.py::test_f1_eva_access_has_no_evidence_and_nothing_is_implied`, `::test_f1_not_yet_due_is_pending` |
| D3 | **Self-reported progress is capped at on track.** Progress whose receipts all come from the Employee never makes pace "ahead"; the case shows `pace_self_reported: true`. | A person's own report is weaker evidence than an observer's. | `app/agents/forecast.py`; config `forecast.self_reported_roles` | `tests/test_forecast.py::test_f6_owen_self_reported_is_capped_at_on_track`, `::test_f6_same_progress_from_technical_lead_is_ahead` |
| D4 | **"Ready with Support" counts as ready.** A validation at Ready or Ready with Support ends the forecast (projected date = validation date). Lower validated levels mark M5 but pace still comes from execution milestones. | Brief section 8: operational for the agreed scope. | `app/agents/forecast.py` (`ready_validated`); config `forecast.ready_levels` | `tests/test_forecast.py::test_f2_validation_at_a_ready_level_ends_the_forecast`, `::test_f2_validation_below_ready_marks_m5_but_does_not_drive_pace` |
| D5 | **A Line Manager cannot make anyone Ready.** Only a technical-owner validation (Technical Lead or Technical Manager source, recorded by the user) reaches M5. The suggestion side follows the same rule (R5, see D12). | Readiness is a technical judgement (brief section 8). | `app/main.py` (`record_validation` checks `forecast.technical_owner_roles`); `app/agents/forecast.py` (M5 only from validations); `app/agents/readiness.py` (`_cap`) | `tests/test_api_pipeline.py::test_validation_needs_a_technical_owner_source`, `tests/test_forecast.py::test_f2_technical_lead_claim_alone_does_not_reach_m5`, `tests/test_readiness.py::test_r5_line_manager_can_never_reach_a_ready_level` |

### 3.2 Store, scale and validation fixes (26 Nov 2026)

| # | Decision | Reason | Alternative considered | Enforced in code | Proved by |
| --- | --- | --- | --- | --- | --- |
| D6 | **SQLite store with the standard library `sqlite3`** (`data/pixel.db`, `PIXEL_DB` override) replaces `data/state.json`. Eight tables: cases, evidence, facts, milestones, target_adjustments, validations, actions, audit_log. Created on first use with the 10 real cases; facts extracted once and stored. Uploaded files go to `data/uploads/`; only text and metadata are in the database. | Thousands of people need one store that loads many cases in one query per table and keeps decisions safely (transaction per request). The standard library adds no framework (CLAUDE.md hard rule 11). | Keep one JSON file (rewritten whole on every change, no queries); an ORM such as SQLAlchemy (a new framework). | `app/db.py`, `app/main.py` (`upload_evidence`) | `tests/test_store.py::test_database_is_created_with_the_real_cases`, `::test_upload_keeps_the_file_out_of_the_database` |
| D7 | **List body plus headers.** `GET /api/cases` still returns a plain list; paging uses `limit`/`offset`; totals are in `X-Total-Count` and `X-Totals`. | The response shapes in `data/mock_api.json` must not change (CLAUDE.md hard rule 9); the frontend and its offline sample read a list. | An envelope `{items, total, totals}`: clearer, but it renames the body and breaks the contract. | `app/main.py` (`list_cases`) | `tests/test_store.py::test_list_without_paging_is_the_old_contract`, `::test_list_paging_filters_and_totals` |
| D8 | **Synthetic people are generated without the LLM.** Fixed seed (default 42), fictional names and projects, each fact quote a sentence of its message, `synthetic = 1`, replaced on each run while real-case decisions are kept. The scenario only shapes the evidence; the pipeline decides the pace. | Deterministic, free, offline and fast; receipts are guaranteed by construction; nothing about real people is used. | Ask the LLM to write 1,000 sets of messages: slow, costs quota, not reproducible, and quotes could fail E2. | `app/synthetic.py`, `scripts/seed.py`, `app/pipeline.py` (no LLM for synthetic cases and lists) | `tests/test_store.py::test_synthetic_is_deterministic_and_marked`, `::test_synthetic_needs_no_llm`, `::test_synthetic_spread_covers_every_pace` |
| D9 | **Stable action ids.** An action is identified by its kind and text; the same action keeps its id, due date and the user's decision. An action no longer generated stays listed as it was with `still_needed: false`. Nothing is deleted. | Decisions must stay attached to the action they were taken on, and the history must stay visible. Before, ids were renumbered on each run, so a stored decision could attach to a different card. | Renumber on every run (wrong attachment); delete actions that are no longer generated (loses what the user approved). | `app/pipeline.py` (`_merge_actions`), `app/db.py` (`save_actions`) | `tests/test_store.py::test_action_ids_stay_stable_and_decisions_stick`, `::test_demo_email_keeps_the_orion_action_as_it_was`, `::test_mock_contract_actions_unchanged_on_a_fresh_database` |
| D10 | **A conflict resolution keeps the flag.** After a technical-owner validation the related CONFLICT flag gets `status: "resolved"` and `resolution: "Resolved by technical-owner validation (<source_id>)"`. It stays in the case and in the reasons, no longer lowers confidence, and its follow-ups stay proposed. | The disagreement happened and is evidence; the user should see how it was settled. The technical owner's validation settles it, so confidence should not stay medium. | Delete the flag (loses the history and its receipts); leave it open (confidence stays medium after the question is settled). | `app/pipeline.py` (`_resolve_conflicts`; only open flags reach the Reconciler) | `tests/test_store.py::test_validation_resolves_the_conflict_and_keeps_it` |
| D11 | **V4 owner and follow-up date are read by rules only**, with the case-sensitive `access_follow_up` patterns in `rules.yaml`, from the message that reports the delay. Either an owner or a date clears V4 for that system; the flag names the systems still without one. | Deterministic and testable. Case-sensitive on purpose: "application-owner approval" names no owner. Changing the extractor prompt would change every cache key and invalidate the hand-checked cached answers. | A new LLM fact type for owner and date (more LLM surface, cache invalidated); an `owner` field on access facts (the extractor never produced it, so V4 never cleared). | `app/agents/validator.py` (`access_followups`, V4), `app/agents/next_action.py` (P2), `app/pipeline.py` (`_access`) | `tests/test_e4_v4.py::test_v4_raised_when_nothing_names_an_owner`, `::test_v4_not_raised_when_the_message_names_owner_and_date`, `::test_v4_a_follow_up_date_alone_is_enough`, `::test_v4_names_only_the_systems_without_owner`, `::test_v4_application_owner_approval_names_no_owner`, `::test_v4_named_owner_drives_the_planner_and_the_access_list`, `::test_v4_owner_from_evidence_in_the_case_view` |
| D12 | **R5 cap level is "Partially Ready".** A "Ready" or "Ready with Support" suggestion from anyone other than the technical owner is capped at "Partially Ready", and the basis says so. | It is the highest level below the ready levels: the claim is evidence of real progress, but not a technical validation. | Ignore the claim (loses evidence of progress); cap at "Supported" (understates a manager's report). | `app/agents/readiness.py` (`_cap`, `CAPPED_LEVEL`) | `tests/test_readiness.py::test_r5_line_manager_can_never_reach_a_ready_level`, `::test_r5_employee_independent_only_is_capped`, `::test_r5_technical_lead_can_suggest_a_ready_level` |
| D13 | **One list of ready levels: `forecast.ready_levels` = Ready, Ready with Support.** The same list decides which validations end the forecast (D4) and which suggestions R5 caps. | One definition of "ready" for the whole product. | Only "Ready" counts as ready (then a Line Manager could still suggest "Ready with Support" as the evidence status). | `config/rules.yaml`, `app/agents/forecast.py`, `app/agents/readiness.py` | `tests/test_forecast.py::test_f2_validation_at_a_ready_level_ends_the_forecast`, `tests/test_readiness.py::test_r5_line_manager_can_never_reach_a_ready_level` |
| D14 | **E4: invalid extractor output is retried once, then marked for review.** Any LLM error or answer that is not an object with a `facts` list (including plain text) counts as invalid. After two invalid answers: no facts, `needs_review`, and the stored message is marked `needs_review`. | One retry covers a transient failure; after that a human must look. A plain-text answer used to crash the extractor. | Retry more times (slower, same failure); keep partial output (unchecked shape). | `app/agents/extractor.py` (`extract_with_report`), `app/db.py` (`store_facts`) | `tests/test_e4_v4.py::test_e4_invalid_output_twice_means_manual_review_and_no_facts`, `::test_e4_second_try_succeeds`, `::test_e4_stored_evidence_is_marked_for_review` |
| D15 | **Progress Brief and "Ask about this person" run on request, outside the pipeline, and are checked sentence by sentence** (26 Nov 2026). Only this person's messages and facts are sent, never project documents. Every sentence must cite this person's evidence ids and add no date or pace/status word its messages lack; otherwise it is dropped. Offline: a template brief and a keyword answer. The brief is cached per evidence set; asking is read-only. PDF uploads are read with `pypdf`; scans without a text layer are refused (422). | The Business Owner tracks many people and needs a quick readable picture of one person without the tool deciding anything. Checks keep the LLM to what the evidence says. | Put the brief in the pipeline (an LLM call for every case and list, slow and costly); an unchecked LLM summary (could invent pace or dates); OCR for scans (new dependency, unreliable quotes). | `app/agents/brief.py` (B1-B6), `app/main.py` (`progress_brief`, `ask_about_person`, `_pdf_text`), `app/db.py` (`briefs`) | `tests/test_brief.py::test_brief_drops_invented_source_ids`, `::test_brief_drops_uncited_sentences_and_invented_judgements`, `::test_brief_never_sends_project_documents`, `::test_brief_template_when_offline`, `::test_brief_is_cached_and_regenerated_on_new_evidence`, `::test_pdf_upload_extracts_text`, `::test_pdf_without_text_is_rejected`, `tests/test_ask.py::test_asking_is_read_only`, `::test_no_pace_or_status_beyond_the_facts` |

## 4. Assumptions and their values

### 4.1 In `config/rules.yaml`

"Open" means still to confirm with the Business Owner. "Decided" means settled on 26 Nov 2026.

| Key path | Value | Meaning | Status |
| --- | --- | --- | --- |
| `reference_date` | `"2026-10-14"` | Scenario "today"; the latest evidence date wins when newer | Fixed by the data |
| `thresholds.stale_after_days` | `7` | No activity for more than 7 calendar days -> STALE (V2) | Open |
| `thresholds.unanswered_after_working_days` | `3` | Request unanswered for 3+ working days -> UNANSWERED (V6) | Open |
| `thresholds.default_action_due_working_days` | `2` | Action due date, normal severity (P3) | Open |
| `thresholds.high_severity_action_due_working_days` | `1` | Action due date, high severity (P3) | Open |
| `required_fields` | `[project, manager, start_date, movement]` | Blank -> MISSING (V1) | Open |
| `access_states` | `[requested, approved, usable]` | Documented states. Not read by code | - |
| `access_done_state` | `usable` | Only usable access counts (V3, V4, M1, checklist) | Decided (brief section 7) |
| `readiness_authority` | `[Technical Lead, Technical Manager, Line Manager, Employee, Tracker]` | Authority order for readiness claims (R1, P1c) | Open (Technical Lead wins) |
| `readiness_levels` | `[Shadowing, Supported, Partially Ready, Ready with Support, Ready]` | Valid levels and statuses | Fixed by the brief |
| `special_statuses.blocked` | `Blocked` | Status | Fixed |
| `special_statuses.insufficient` | `"Can't judge yet"` | Status | Fixed |
| `status_rules.S1.status` | `Blocked` | S1 result | Fixed |
| `status_rules.S1.confidence_from_evidence` | `high` | S1 confidence, blocker from a message | Open |
| `status_rules.S1.confidence_tracker_only` | `low` | S1 confidence, tracker only | Open |
| `status_rules.S2.status` | `"Can't judge yet"` | S2 result | Fixed |
| `status_rules.S2.flag_types` | `[STALE, UNANSWERED]` | S2 triggers | Open |
| `status_rules.S2.flag_rules` | `[V1, V12]` | S2 triggers | Open |
| `status_rules.S2.confidence_low_when` | `[STALE, UNANSWERED, project_missing]` | S2 low confidence | Open |
| `status_rules.S2.confidence` | `medium` | S2 otherwise | Open |
| `status_rules.S3.confidence_readiness` | `high` | S3 with a clean suggestion or a validated level | Open |
| `status_rules.S3.confidence_conflict_or_self_reported` | `medium` | S3 with an open conflict or self-report | Open |
| `status_rules.S3.confidence_tracker_stage` | `low` | S3 from the tracker stage | Open |
| `status_rules.S3.unknown_stage_status` | `"Can't judge yet"` | Tracker stage that is not a valid status | Decided |
| `status_rules.S3.unknown_stage_confidence` | `low` | Same | Decided |
| `tracker_status_map` | Pre-Onboarding, Shadowing, KT Started, Access Pending, On Track, Blocked, Partially Ready, Ready with Support -> codes | Tracker vocabulary | Fixed by the data |
| `flag_severity` | `BLOCKED: high, UNANSWERED: high, CONFLICT: medium, STALE: medium, MISSING: medium` | Default severities (code overrides some, see 4.2) | Open |
| `actions_by_flag` | `BLOCKED: chase_blocker_owner, UNANSWERED: escalate_request, CONFLICT: align_with_authority, STALE: request_status_update, MISSING: request_missing_info` | Action kinds | Open |
| `fallback_owner_role` | `PMO Coordinator` | Owner when unknown (P2) | Open |
| `planner.severity_order` | `[low, medium, high]` | An action takes its highest flag severity | - |
| `planner.readiness_action` | `confirm_readiness` | Card kind | - |
| `planner.remaining_action` | `request_update` | Card kind | - |
| `planner.manager_role` | `Line Manager` | The tracker "manager" column is this role | Open |
| `planner.technical_lead_role` | `Technical Lead` | Who confirms readiness (P1d) | Open |
| `planner.blocked_owner_unknown_markers` | `[approval]` | Quote word meaning "approver not named" -> PMO (P2) | Open |
| `access_follow_up.owner_patterns` | "Owner", "owned by", "Assigned to" + a capitalised name; or a capitalised name + "will follow up", "is following up", "owns this/it/the request" | V4 owner of a delayed account (case-sensitive) | Decided (D11); wording to extend as real messages show |
| `access_follow_up.follow_up_patterns` | "follow-up", "next check", "chase" ... "on" / "by" + `17 Oct 2026` or `2026-10-17` | V4 next follow-up date | Decided (D11) |
| `forecast.default_plan_working_days` | `60` | Plan for New Hire / default (about 12 weeks) | Open (consistent with "e.g. 3 months", A3) |
| `forecast.plan_by_movement.Reallocation` | `40` | Plan for Reallocation (about 8 weeks) | Open |
| `forecast.plan_overrides` | `[]` | Per project and/or role plans; most specific wins | Mechanism decided (A3); values to be supplied |
| `forecast.m1_working_days` | `2` | Access usable expected 2 working days after start | Open |
| `forecast.milestone_shares.M2` | `0.15` | Shadowing expected at 15% of the plan | Open |
| `forecast.milestone_shares.M3` | `0.40` | Supported execution at 40% | Open |
| `forecast.milestone_shares.M4` | `0.75` | Independent execution at 75% | Open |
| `forecast.milestone_shares.M5` | `1.0` | Validation at the target date | Open |
| `forecast.on_track_tolerance_working_days` | `2` | Within 2 working days either way = on track | Open |
| `forecast.slightly_behind_max_working_days` | `5` | Behind up to 5 = slightly; beyond = clearly | Open |
| `forecast.technical_owner_roles` | `[Technical Lead, Technical Manager]` | Only these can validate (M5) or suggest a ready level (R5) | Decided (D5) |
| `forecast.ready_levels` | `[Ready, Ready with Support]` | Validation levels that mean ready; levels R5 caps | Decided (D4, D13); the yaml comment still says "assumption" |
| `forecast.self_reported_roles` | `[Employee]` | Progress from these never makes pace "ahead"; never the owner of a delayed account | Decided (D3) |
| `storage_rules.store_credentials` | `false` | Policy. Not read by code | Decided (CLAUDE.md hard rule 2) |
| `storage_rules.copy_project_documents` | `false` | Policy. Not read by code; enforced by the Curator storing paths only (K1) | Decided |

### 4.2 Assumptions fixed in code (not in config)

| Assumption | Where |
| --- | --- |
| Working days are Monday to Friday; no public holidays | `validator.working_days_between`, `forecast.shift_working_days`, `next_action.add_working_days` |
| Staleness counts calendar days; unanswered counts working days | `validator.py` V2, V6 |
| STALE is high when idle more than twice `stale_after_days` | `validator.py` V2 |
| V1 is high when the project is missing; V7 waiting item high; V8 high; V10, V11, V12 low | `validator.py` |
| Employee and Tracker are self-reported for the readiness suggestion | `readiness.py SELF_REPORTED` (differs from `forecast.self_reported_roles`) |
| The R5 capped level is "Partially Ready" | `readiness.py CAPPED_LEVEL` (D12) |
| Execution evidence by keywords: "shadow", "support", "independent"; open items: "support", "open", "remaining" | `readiness._execution_kind`, `forecast.py` |
| Default as-of: `reference_date`, or the latest evidence date when newer | `pipeline.default_as_of` |
| An action is the same action when its kind and text are the same | `pipeline._merge_actions` (D9) |
| Project-owned wording: "not be copied", "do not copy", "must not be copied", "project-owned" | `curator.PROJECT_OWNED` |
| Uploads: `.txt`, `.eml`, `.md`, UTF-8, up to 1 MB | `main.UPLOAD_TYPES`, `main.UPLOAD_MAX_BYTES` |
| Page size up to 500 rows | `main.list_cases` (`limit`) |
| Synthetic data: 1,000 people, seed 42, 12 fictional projects, scenario weights on track 40 / behind 25 / ahead 12 / can't tell 23 | `scripts/seed.py`, `app/synthetic.py` |
| LLM: Gemini `gemini-2.5-flash`, temperature 0, JSON output | `app/llm.py`, `GEMINI_MODEL` |

## 5. Still to confirm with the Business Owner

1. Staleness threshold (7 days) and unanswered threshold (3 working days).
2. Plan lengths: 60 working days default, 40 for Reallocation, and the actual per-project and per-role values
   for `forecast.plan_overrides`.
3. Milestone shares (15% / 40% / 75% / 100%) and access within 2 working days of start.
4. Pace tolerance (2 working days) and the slightly/clearly boundary (5 working days).
5. Authority order between Technical Lead and Technical Manager.
6. Whether public holidays must be counted.
7. Action due dates (1 working day high, 2 otherwise).
