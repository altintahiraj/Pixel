# Pixel: agent specification

Working specification for the product agents in Pixel. Last updated 26 Nov 2026.

This document describes what the code does today. Anything not implemented is marked **Planned**.
Decisions, assumptions and the Business Owner's answers are in [DECISIONS.md](DECISIONS.md).

**Sources of truth, in order:** the code in `app/agents/` and `app/pipeline.py`, then `config/agents.yaml`,
then `config/rules.yaml`, then `tests/`. Where they disagree, section 18 lists it.

**The only user** is the Business Owner (brief section 2, "Management"). Other roles (PMO Coordinator,
Line Manager, Technical Lead, Technical Manager, Access Support, KT Owner, Employee) appear only as sources
of evidence and as owners of follow-ups.

Test references use `file::test_name`. Parametrised tests are cited by their base name.

---

## 1. Overview

```
 tracker.csv row ─┐
 evidence.json ───┤   (+ evidence added by the user, saved in data/state.json)
                  v
 ┌──────────────────────────── Orchestrator (app/pipeline.py) ────────────────────────────┐
 │                                                                                         │
 │ 1 Evidence Extractor  (LLM)    message -> facts, each with source_id + verbatim quote   │
 │ 2 Validator           (rules)  facts -> flags + 11-item checklist                       │
 │ 3 Readiness Assessor  (rules)  facts -> suggested level (always "pending")              │
 │ 4 Status Reconciler   (hybrid) flags + suggestion -> status, confidence; LLM words it   │
 │ 5 Progress Forecaster (rules)  milestones, target, pace, projected date, reasons        │
 │ 6 Next-Action Planner (rules)  flags -> action cards (state "proposed")                 │
 │ 7 Follow-up Writer    (template) action -> draft text (never sent)                      │
 │ 8 Knowledge Curator   (rules)  doc_location facts -> folder references                  │
 │                                                                                         │
 └──────────────── case view + agent trace ──────────────┬──────────────────────────────────┘
                                                         v
                         Business Owner (UI / API): reads, approves or rejects actions,
                         records technical-owner validation, adjusts target dates (reason
                         required). Every one of these is written to the audit log.
```

**AI reads, rules decide, the human approves.** The LLM does two jobs only: it reads free-text messages
into candidate facts, and it words a one-sentence status explanation. Code checks every fact against its
source. Rules compute flags, status, confidence, readiness suggestion, milestones, pace, dates and actions.
Nothing is sent, and no target date or readiness level changes, unless the Business Owner does it.

---

## 2. Source-authority order for readiness

From `config/rules.yaml`:

| Key | Value | Used by |
| --- | --- | --- |
| `readiness_authority` | Technical Lead > Technical Manager > Line Manager > Employee > Tracker | Readiness Assessor (R1), Planner (P1c) |
| `forecast.technical_owner_roles` | Technical Lead, Technical Manager | `POST /api/cases/{id}/validation`, M5 |
| `forecast.self_reported_roles` | Employee | Forecaster (pace cap) |
| `forecast.ready_levels` | Ready, Ready with Support | Forecaster (a validation at these levels ends the forecast) |

- The highest-ranked readiness claim wins the **suggestion** (R1). A suggestion is never final (R4).
- **"Ready" as a final outcome** (milestone M5) comes only from a technical-owner validation the user records,
  citing a message from a Technical Lead or Technical Manager. The API refuses any other source.
- Known gap (R5, see section 18): the **suggestion** side is not capped. A lone Line Manager "Ready" claim
  is still suggested as "Ready", and the Status Reconciler then shows it as the evidence status.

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
earlier one.

---

## 4. Orchestrator (rules)

**Responsibility:** runs the eight product agents for one case in a fixed order, passes outputs between them,
and builds the case view with an agent trace.
**File:** `app/pipeline.py` (`run_case`, `run_all`, `summary`, `changes`). Audit writing is in `app/main.py`
and `app/state.py`.
**Triggered by (agents.yaml):** case opened, new evidence saved, action decided, readiness validation recorded,
target adjusted, as-of date changed. In practice every API call in pipeline mode re-runs the pipeline.
**Skills:** `route_event`, `record_audit`.

**Inputs**
- Case record from `data/tracker.csv` (`app/data.py`, blank or `-` becomes `null`).
- The tracker row as evidence `TR-<nnn>` (weakest source), plus messages from `data/evidence.json`.
- Saved state from `data/state.json` (`PIXEL_STATE` overrides): added evidence, action decisions,
  validations, target adjustments, audit.
- `as_of` (query parameter). Default: `reference_date` (2026-10-14), or the latest evidence date when newer.
  Messages dated after `as_of` are ignored; the tracker row is always kept.

**Outputs**
- Full case view: tracker fields, `facts`, `access`, `flags`, `readiness`, `contacts`, `doc_links`,
  `checklist`, `actions`, `evidence`, `severity`, the forecast fields (section 8), and `trace`.
- Portfolio rows (`GET /api/cases`): the `SUMMARY_KEYS` in `pipeline.py` plus `open_actions`.
- After new evidence: a `changed` list (access per system, flags, actions, status fields, pace, checklist
  items, milestones).

Trace example (ONB-002, from the summaries built in `run_case`):

```json
[
  {"agent": "extractor",  "name": "Evidence Extractor",  "skills": ["extract_facts", "verify_quote", "validate_fact_schema"], "llm_used": true,  "summary": "4 facts from 2 messages"},
  {"agent": "validator",  "name": "Validator",           "skills": ["check_required_fields", "check_staleness", "check_access_states", "check_open_requests", "check_readiness_claims"], "llm_used": false, "summary": "3 flags: BLOCKED, MISSING"},
  {"agent": "readiness",  "name": "Readiness Assessor",  "skills": ["rank_authority", "map_execution_to_level"], "llm_used": false, "summary": "no suggestion"},
  {"agent": "reconciler", "name": "Status Reconciler",   "skills": ["decide_status", "explain_status"], "llm_used": false, "summary": "Blocked (high), rule S1"},
  {"agent": "forecaster", "name": "Progress Forecaster", "skills": ["map_milestones", "set_target", "compute_pace", "project_ready_date", "suggest_adjustment"], "llm_used": false, "summary": "behind 3d, 0/5 milestones"},
  {"agent": "planner",    "name": "Next-Action Planner", "skills": ["pick_action", "resolve_owner", "add_working_days"], "llm_used": false, "summary": "2 proposed actions"},
  {"agent": "writer",     "name": "Follow-up Writer",    "skills": ["draft_message"], "llm_used": false, "summary": "2 drafts (template)"},
  {"agent": "curator",    "name": "Knowledge Curator",   "skills": ["index_reference"], "llm_used": false, "summary": "0 document references"}
]
```

Audit entry example (`app/state.py`, written by `POST /api/cases/{id}/target`; `at` is the save time):

```json
{"at": "2026-11-26T10:12:05", "actor": "Business Owner", "event": "target_adjusted",
 "detail": "Target 2026-12-02 -> 2026-12-18: Access delay accepted", "source_ids": []}
```

Audit events in code: `evidence_added`, `action_approved`, `action_rejected`, `validation_recorded`, `target_adjusted`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| (no id) | Agents run in a fixed order; no agent calls another | `pipeline.run_case` | `tests/test_api_pipeline.py::test_trace_lists_every_agent_with_skills` |
| (no id) | Every state change is written to the audit log with its evidence and actor | `main.py` (`save_evidence`, `decide_action`, `adjust_target`, `record_validation`), `state.audit` | `tests/test_api_pipeline.py::test_target_is_stored_and_audited`, `::test_validation_reaches_final_milestone_and_is_audited`, `::test_demo_email_through_the_api` |
| (no id) | Evidence after `as_of` is ignored; `as_of` must be YYYY-MM-DD | `pipeline.run_case`, `main._iso` | `tests/test_api_pipeline.py::test_as_of_parameter`, `tests/test_forecast.py::test_f5_as_of_moves_pace` |
| (no id) | Pipeline output matches the frozen reference for status, confidence and flag types | whole pipeline | `tests/test_traps.py::test_pipeline_matches_mock_for_all_cases` |

**Interactions:** receives API calls from `app/main.py`; calls every agent; hands the case view back to the API.
**AI use:** none.
**Human check:** none (coordination only).
**Failure handling:** unknown case id -> 404; bad date -> 400. An extractor failure on one message gives zero
facts for that message; the rest of the pipeline still runs.
**Limitations:**
- No caching beyond extractor facts: `GET /api/cases` and `GET /api/meta` run the whole pipeline for every case
  on every call. Tested with 10 cases only.
- `trace.llm_used` for the extractor is `true` whenever the case has messages, even when the answer came from
  the offline cache.
- Saved action decisions are keyed by `action_id` (`AC-<case>-<n>`). If new evidence changes the action list,
  a stored decision can attach to a different card with the same id.

---

## 5. Evidence Extractor (LLM)

**Responsibility:** turns one unstructured message into structured facts, each with an exact quote.
**File:** `app/agents/extractor.py`.
**Triggered by:** new evidence (preview and save), and on first pipeline run for each stored message
(results cached per evidence id, text and date in `pipeline._FACTS`).
**Skills:** `extract_facts`, `verify_quote`, `validate_fact_schema`.

**Inputs:** one evidence item `{evidence_id, type, from_role, to_role, date, subject, text}` from
`data/evidence.json` or `POST /api/cases/{id}/evidence[/preview]`.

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

A rejected fact keeps the LLM's fields plus `"reason"`, for example `"quote not found in source"`.
On double failure: `{"facts": [], "rejected_facts": [], "needs_review": true, "error": "LLM returned invalid output twice"}`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| E1 | The LLM only proposes facts; it decides nothing | `extractor.py` returns facts only; flags, status and dates are computed by later rules agents | No dedicated test (structural) |
| E2 | A fact whose quote is not in the source is rejected (match after collapsing whitespace; case-sensitive) | `quote_is_valid`, `check_fact` | `tests/test_traps.py::test_extractor_rejects_invented_quote` |
| E3 | Unknown fact types, missing subject/value, or values outside the allowed set are rejected | `check_fact` | `tests/test_traps.py::test_extractor_rejects_unknown_type_and_value` |
| E4 | Invalid output is retried once, then marked for manual review | `extract_with_report` loop `range(2)` | **No test** |
| E5 | Tracker rows are never sent to the LLM | `extract_with_report` (`type == "tracker"`) | `tests/test_traps.py::test_extractor_never_sends_tracker_rows` |
| (no id) | Cached answers work offline | `llm.complete_json` (mock) | `tests/test_traps.py::test_extractor_cached_answers_work_offline` |

`tests/test_traps.py::test_every_quote_appears_in_its_source` checks the quotes in the frozen
`data/mock_api.json`, not the live extractor.

**Interactions:** receives evidence from the Orchestrator or the evidence endpoints. Its facts feed the
Validator, Readiness Assessor, Forecaster, Planner (access quotes) and Curator.
**AI use:** reads one message and returns candidate facts as JSON (prompt `PROMPT` in `extractor.py`). It may
not judge readiness or add facts the text does not state. Fallback: on error or invalid JSON it retries once,
then returns no facts and `needs_review: true`.
**Human check:** the preview endpoint shows accepted and rejected facts before saving. The UI asks the user to
review before saving; the save endpoint itself does not require a preview.
**Failure handling:** see E4. In the pipeline, `extract()` keeps only `facts`, so a failed message silently
contributes nothing; only the preview shows the error.
**Limitations:**
- Value checks cover only two fact types. `kt_progress` values are free text, and later agents classify them
  by keywords ("shadow", "support", "independent").
- In mock mode, a message whose prompt has no cached answer yields no facts. The cache holds hand-seeded
  answers (`"_seeded": true`) for the 8 stored messages and the demo email.
- The extractor never sets an `owner` on access facts, which matters for V4 (section 6).

---

## 6. Validator (rules)

**Responsibility:** checks whether the case information can be trusted and what blocks progress.
**File:** `app/agents/validator.py`. **Triggered by:** after extraction.
**Skills:** `check_required_fields`, `check_staleness`, `check_access_states`, `check_open_requests`,
`check_readiness_claims`.

**Inputs:** case record, evidence (tracker row included), facts, `rules.yaml` (`reference_date` is replaced by
`as_of` in the pipeline).

**First step:** `current_facts` keeps only the latest `access_state` per system and latest `request_open` per
subject (latest date, then evidence order, then position). Older facts stay in the case as history and raise
no flags.

**Outputs:** `(flags, checklist)`. Flags (ONB-002):

```json
[
  {"flag_id": "FL-002-1", "type": "BLOCKED", "severity": "high",
   "reason": "Orion Portal not usable (requested), 7 days after request", "source_ids": ["EV-002"], "rule": "V3"},
  {"flag_id": "FL-002-2", "type": "BLOCKED", "severity": "high",
   "reason": "Helix Service Desk not usable (requested), 7 days after request", "source_ids": ["EV-002"], "rule": "V3"},
  {"flag_id": "FL-002-3", "type": "MISSING", "severity": "medium",
   "reason": "No owner or next follow-up date recorded for the delayed accounts", "source_ids": ["EV-002"], "rule": "V4"}
]
```

Checklist: always 11 items `{item_id, label, state: done | missing | unknown | blocked, source_ids, note}`:
`start_movement, project_role, contacts, systems_identified, access_tracked, kt_topics, execution_evidence,
readiness_date, readiness_validated, docs_location, blockers_owned`. Example:
`{"item_id": "access_tracked", "label": "Access requests submitted and status tracked", "state": "blocked", "source_ids": ["EV-002"], "note": "1 of 3 usable"}`.

**Rules** (severity from `flag_severity` unless the code sets it)

| Id | Rule -> flag | Severity | Test |
| --- | --- | --- | --- |
| V1 | Required field blank (`required_fields`) -> MISSING | high if project missing, else medium | `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` (ONB-004), `::test_s2_project_missing_or_unanswered_is_low` (ONB-003, ONB-009) |
| V2 | No activity for more than `stale_after_days` (calendar days) -> STALE | high if more than twice the threshold, else medium | `tests/test_traps.py::test_iris_stale_cannot_be_judged`, `tests/test_forecast.py::test_f6_later_as_of_without_news_becomes_stale` |
| V3 | Access requested/approved but not usable, after the start date -> BLOCKED (per system) | high | `tests/test_traps.py::test_leo_blocked_on_access`, `::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked` |
| V4 | Blocked access with no owner recorded -> MISSING | medium | Indirect: `tests/test_next_action.py::test_p1_leo_one_action_per_blocked_system` (asserts FL-002-3) |
| V5 | Access state other than requested/approved/usable (e.g. "expected") -> MISSING | medium | Indirect: `tests/test_traps.py::test_validator_flags_match_expected` (ONB-007) |
| V6 | Request unanswered for `unanswered_after_working_days` or more -> UNANSWERED | high | `tests/test_traps.py::test_lina_missing_and_unanswered` |
| V7 | Item still awaited (unanswered request: high; "missing": medium) -> MISSING | high / medium | `tests/test_traps.py::test_lina_missing_and_unanswered`, `tests/test_next_action.py::test_p1_lina_unanswered_escalates_to_its_to_role` |
| V8 | Tracker says Blocked, no blocked access and no blocker fact -> MISSING | high | `tests/test_traps.py::test_theo_blocked_without_reason`, `tests/test_reconciler.py::test_s1_theo_tracker_only_blocked_is_low` |
| V9 | Readiness claims with different values -> CONFLICT | medium | `tests/test_traps.py::test_eva_conflict_technical_lead_wins` |
| V10 | Readiness claimed but no `readiness_date` fact -> MISSING | low | `tests/test_next_action.py::test_p1_eva_pending_readiness_asks_technical_lead` (FL-005-2) |
| V11 | Only the tracker row exists (and status not Pre-Onboarding/Blocked, no V1) -> MISSING | low | Indirect: `tests/test_traps.py::test_validator_flags_match_expected` (ONB-001) |
| V12 | Start date passed, status still Pre-Onboarding -> MISSING | low | `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` (ONB-006), `tests/test_next_action.py::test_p3_high_is_one_working_day_else_two` |
| (no id) | Only "usable" access counts as done; only the latest state per system counts | `current_facts`, `access_done_state` | `tests/test_traps.py::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked`, `tests/test_api_pipeline.py::test_demo_email_through_the_api` |
| (no id) | Flag types per case match the reference; every flag has a receipt; 11 checklist items | `validate`, `build_checklist` | `tests/test_traps.py::test_validator_flags_match_expected` |

**Interactions:** receives facts from the Extractor. Flags go to the Readiness Assessor (CONFLICT ids),
Reconciler, Forecaster (reasons, STALE, BLOCKED) and Planner. Checklist goes to the case view.
**AI use:** none.
**Human check:** none; every flag carries a reason and `source_ids`.
**Failure handling:** pure function; a missing tracker row would raise (every case has one by construction).
**Limitations:**
- V4 checks an `owner` field on access facts that the extractor never produces, so V4 fires whenever any
  access is blocked.
- V3 links a blocked system to its request by plain substring match of the system name in the request text.
- V9 compares raw claim values; "Ready" vs "ready" would count as a conflict.
- Working days are Monday to Friday; public holidays are not modelled.
- Several severities are fixed in code (V1, V2, V7, V8, V10, V11, V12), not in `rules.yaml`.

---

## 7. Readiness Assessor (rules)

**Responsibility:** suggests a readiness level from evidence, using source authority. Never final.
**File:** `app/agents/readiness.py`. **Triggered by:** after validation.
**Skills:** `rank_authority`, `map_execution_to_level`.

**Inputs:** facts, flags (for CONFLICT ids), evidence (for each source's `from_role`), `rules.yaml`
(`readiness_authority`, `readiness_levels`).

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

After the user records a validation, the Orchestrator (`_apply_validation`) sets `tl_decision.state` to
`confirmed` (same level) or `overridden`, and adds
`validated {level, source_id, quote, note, by, date, recorded_at}`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| R1 | Claims ranked by `readiness_authority`; highest wins, ties by latest date. Claims that are not a known level, or from roles outside the list, are ignored | `assess` | `tests/test_readiness.py::test_r1_eva_technical_lead_wins_over_line_manager`, `::test_r1_ranking_when_both_claims_are_levels`, `::test_r1_lower_authority_claim_used_when_alone`, `::test_r1_claim_that_is_not_a_level_is_ignored` |
| R2 | Without a claim: independent + supported = Partially Ready; supported only = Supported; independent only = Ready with Support (never "Ready") | `assess`, `_execution_kind` | `tests/test_readiness.py::test_r2_owen_partially_ready_self_reported`, `::test_r2_does_not_fire_without_independent_part` |
| R3 | No suggestion from shadowing alone or from training counts | `assess`, `_execution_kind` | `tests/test_readiness.py::test_r3_iris_shadowing_only_gives_no_suggestion`, `::test_r3_training_counts_give_no_suggestion` |
| R4 | A suggestion is never final: `tl_decision.state` is always `pending` here | `_pending` | `tests/test_readiness.py::test_r4_readiness_matches_mock_and_stays_pending` |
| R5 | "Ready" only from technical-owner validation; lower-authority or self-reported evidence capped below "Ready" | **Partly.** Validation side: `main.record_validation`, `forecast.py` M5. Suggestion side: **not implemented** | Validation side: `tests/test_api_pipeline.py::test_validation_needs_a_technical_owner_source`, `tests/test_forecast.py::test_f2_technical_lead_claim_alone_does_not_reach_m5`. Suggestion side: none; `test_r1_lower_authority_claim_used_when_alone` asserts the current (uncapped) behaviour |

**Interactions:** receives facts and flags from the Validator. Hands the suggestion to the Reconciler (S3) and
the Planner (P1c, P1d). The Orchestrator merges recorded validations into it.
**AI use:** none.
**Human check:** the user records the technical owner's confirmation or override through
`POST /api/cases/{id}/validation`, citing a Technical Lead or Technical Manager message of that case.
**Failure handling:** returns `null` when evidence does not support a level.
**Limitations:**
- **R5 gap:** a lone Line Manager "Ready" claim is suggested as "Ready" (authority "Line Manager",
  `self_reported: false`), and the Reconciler shows "Ready" with high confidence. Planned: cap it below "Ready".
- `readiness.py` treats Employee **and Tracker** as self-reported (hard-coded `SELF_REPORTED`);
  `rules.yaml forecast.self_reported_roles` lists only Employee.
- Execution kind is keyword-based on free-text values.

---

## 8. Status Reconciler (hybrid: rules decide, LLM words)

**Responsibility:** decides the evidence-based status and confidence, and explains it in one or two sentences.
**File:** `app/agents/reconciler.py`. **Triggered by:** after the readiness assessment.
**Skills:** `decide_status`, `explain_status`.

**Inputs:** case record, flags, readiness suggestion (or the validated level when one is recorded),
`rules.yaml status_rules`.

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

The case view exposes these as `evidence_status`, `confidence`, `status_explanation`, `status_rule`,
`explanation_source`. Valid statuses: the 5 `readiness_levels` plus `Blocked` and `Can't judge yet`.

**Rules** (first match wins)

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| S1 | Any BLOCKED flag or V8 -> Blocked; high if a blocker comes from evidence, low if only the tracker | `decide` | `tests/test_reconciler.py::test_s1_leo_blocked_access_from_evidence_is_high`, `::test_s1_theo_tracker_only_blocked_is_low`, `::test_s1_wins_over_s2` |
| S2 | V1, STALE, UNANSWERED or V12 -> Can't judge yet; low if STALE, UNANSWERED or project missing, else medium | `decide` | `tests/test_reconciler.py::test_s2_iris_stale_is_low`, `::test_s2_project_missing_or_unanswered_is_low`, `::test_s2_manager_missing_or_missed_start_is_medium`, `::test_s2_does_not_fire_on_other_missing_flags` |
| S3 | Readiness suggestion (medium with CONFLICT or self-reported, else high); else tracker stage with low, only if it is a valid status; otherwise Can't judge yet (low) | `decide`, `valid_statuses` | `tests/test_reconciler.py::test_s3_eva_conflict_gives_medium`, `::test_s3_owen_self_reported_gives_medium`, `::test_s3_validated_suggestion_without_conflict_is_high`, `::test_s3_no_readiness_uses_tracker_stage_low`, `::test_s3_tracker_stage_that_is_not_a_status_cannot_be_judged`, `::test_s3_valid_tracker_stage_is_unaffected`, `::test_valid_statuses_come_from_rules_and_match_meta` |
| S4 | The LLM writes only the explanation; status and confidence are fixed before the call and never read back. Any error -> template from flag reasons | `reconcile`, `template_explanation`, `_prompt` | `tests/test_reconciler.py::test_s4_llm_failure_gives_template_from_flag_reasons`, `::test_s4_llm_writes_text_but_cannot_change_status`, `::test_s3_prompt_tells_llm_only_the_tracker_reports_the_stage` |
| (no id) | Status and confidence match the reference for all 10 cases | `decide` | `tests/test_reconciler.py::test_status_and_confidence_match_mock` |

**Interactions:** receives flags (Validator) and the suggestion (Readiness Assessor, or the validated level
from the Orchestrator). Its output goes to the case view and portfolio rows.
**AI use:** words the explanation from a prompt that lists the decided status, confidence, readiness basis and
flags. Told not to change them or add facts. Fallback: deterministic template.
**Human check:** the user sees tracker status and evidence status side by side.
**Failure handling:** any LLM exception or empty answer -> template; `explanation_source` shows which.
**Limitations:**
- The LLM text is not checked for invented facts; only the instruction prevents it. Status and confidence
  cannot be affected.
- In mock mode there are no cached explanation answers, so explanations are always the template.
- The prompt says "explain ... to a PMO Coordinator"; the user is the Business Owner.
- Inherits the R5 gap (a lone Line Manager "Ready" shows as "Ready", high).

---

## 9. Progress Forecaster (rules)

**Responsibility:** tracks each person's progress against an expected readiness date: pace, projected
readiness date, and why.
**File:** `app/agents/forecast.py`. **Triggered by:** after reconciliation, target adjusted, as-of changed.
**Skills:** `map_milestones`, `set_target`, `compute_pace`, `project_ready_date`, `suggest_adjustment`.

**Inputs:** case record, evidence, facts, flags, recorded validations (from state, dated by their source
message), user target adjustments (from state), `as_of`, `rules.yaml forecast`.
It does not read the readiness suggestion, although `agents.yaml` lists it as an input.

**Outputs** (ONB-002, as_of 2026-10-14; pace, severity, days, M1 date and plan length are asserted in tests):

```json
{
  "as_of": "2026-10-14",
  "target_date": "2026-12-02",
  "target_source": "default",
  "target_source_ids": [],
  "target_reason": null,
  "ready_validated": false,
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
    {"text": "Orion Portal not usable (requested), 7 days after request", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-1", "type": "BLOCKED"},
    {"text": "Helix Service Desk not usable (requested), 7 days after request", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-2", "type": "BLOCKED"},
    {"text": "Access usable was expected by 09 Oct 2026 and has no evidence yet (3 working days overdue)", "source_ids": ["EV-002"], "kind": "forecast", "milestone_id": "M1"},
    {"text": "No owner or next follow-up date recorded for the delayed accounts", "source_ids": ["EV-002"], "kind": "flag", "flag_id": "FL-002-3", "type": "MISSING"},
    {"text": "No expected readiness date recorded: the target is the Reallocation plan (start date + 40 working days)", "source_ids": [], "kind": "forecast"}
  ],
  "suggested_adjustment": {"new_date": "2026-12-07", "state": "proposed",
                           "reason": "Projected 3 working days after the target: Orion Portal not usable (requested), 7 days after request"}
}
```

A reached M5 also carries `"level"`. Portfolio rows carry the same top-level fields except `milestones`,
`reasons`, `plan_*`, `target_source_ids` and `target_reason`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| F1 | Milestones M1-M5. Reached only with a receipt (`source_id` + `quote`). No implied milestones: `no_evidence` once due, else `pending` | `forecast` (milestone loop) | `tests/test_forecast.py::test_f1_eva_access_has_no_evidence_and_nothing_is_implied`, `::test_f1_fact_without_quote_does_not_reach_a_milestone`, `::test_f1_not_yet_due_is_pending` |
| F2 | M1 needs every system's latest access usable. M5 only from a recorded technical-owner validation; only a level in `ready_levels` drives pace and ends the forecast | `forecast`, `main.record_validation` | `tests/test_forecast.py::test_f2_access_needs_every_system_usable`, `::test_f2_technical_lead_claim_alone_does_not_reach_m5`, `::test_f2_recorded_validation_reaches_m5_with_its_receipt`, `::test_f2_validation_below_ready_marks_m5_but_does_not_drive_pace`, `::test_f2_validation_at_a_ready_level_ends_the_forecast`, `tests/test_api_pipeline.py::test_validation_needs_a_technical_owner_source` |
| F3 | Target = latest user adjustment, else a recorded readiness date, else start + plan. Plan: project+role > role > project override, then movement, then default | `plan_for`, `forecast` | `tests/test_forecast.py::test_f3_plan_by_movement`, `::test_f3_project_and_role_overrides_most_specific_wins`, `::test_f3_user_adjustment_wins_then_recorded_date`, `::test_f3_target_reason_is_exposed` |
| F4 | Expected dates: M1 = start + `m1_working_days`; others = start + share x plan. An adjustment moves every expected date by the same working days | `forecast` | `tests/test_forecast.py::test_f4_expected_dates_from_start_and_plan`, `::test_f8_accepting_the_suggestion_rebaselines_the_plan` |
| F5 | Pace from evidenced milestones only: behind = working days past the next unreached milestone's expected date; ahead = how early the furthest was reached. Projected = target +/- days | `forecast` | `tests/test_forecast.py::test_f5_as_of_moves_pace`, `::test_f6_eva_ahead_from_technical_lead_evidence`, `::test_f6_leo_blocked_is_clearly_behind_and_projection_moves` |
| F6 | `cant_tell` when stale, project or start missing, or tracker only. Blocked access is always behind, clearly. Tolerance 2 wd; slightly up to 5, clearly beyond. Self-reported progress capped at `on_track` | `forecast` | `tests/test_forecast.py::test_f6_cant_tell_when_stale_project_missing_or_tracker_only`, `::test_f6_slightly_vs_clearly_behind`, `::test_f6_owen_self_reported_is_capped_at_on_track`, `::test_f6_same_progress_from_technical_lead_is_ahead`, `::test_f6_later_as_of_without_news_becomes_stale` |
| F7 | Every pace lists its reasons (every flag, overdue and missing milestones, default target) with source ids | `forecast` (`reason`, `flag_reason`) | `tests/test_forecast.py::test_f7_every_flag_is_a_reason` |
| F8 | The tool never changes a target. It may propose one (`state: "proposed"`) when the projection misses the target by more than the tolerance. Only the user changes it, with a reason, audited | `forecast`, `main.adjust_target` | `tests/test_forecast.py::test_f8_suggestion_is_proposed_and_target_unchanged`, `::test_f8_accepting_the_suggestion_rebaselines_the_plan`, `tests/test_api_pipeline.py::test_target_needs_a_reason_and_a_valid_date`, `::test_target_is_stored_and_audited` |

**Interactions:** receives facts (Extractor), flags (Validator), validations and adjustments (Orchestrator,
from state). Output goes to the case view and portfolio rows. The Planner does not use it.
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

## 10. Next-Action Planner (rules)

**Responsibility:** turns flags into concrete actions with an owner, a due date and a reason.
**File:** `app/agents/next_action.py`. **Triggered by:** after reconciliation.
**Skills:** `pick_action`, `resolve_owner`, `add_working_days`.

**Inputs:** case record, flags, readiness suggestion, `rules.yaml` (`planner`, `thresholds`, `actions_by_flag`,
`fallback_owner_role`, `readiness_authority`), evidence, facts.

**Outputs** (ONB-002, card 1; `draft_text` shown after the Writer):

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
  "request": "Could you approve Orion Portal access, or tell us who the approver is?"
}
```

Card kinds: `chase_blocker_owner`, `escalate_request`, `align_with_authority`, `request_status_update`,
`request_missing_info` (from `actions_by_flag`), plus `confirm_readiness` and `request_update` (from `planner`).

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| P1 | One action per owner and problem; related flags grouped. Order: (a) one per blocked system, V4 joins unknown-owner actions; (b) one escalation per UNANSWERED request to its `to_role`, with related MISSING flags; (c) per CONFLICT, inform the lower authority; (d) pending readiness: ask the Technical Lead to confirm and set a date, or ask the manager to name one; (e) the rest: one request to the line manager | `propose` | `tests/test_next_action.py::test_p1_leo_one_action_per_blocked_system`, `::test_p1_same_system_blocked_twice_gives_one_action`, `::test_p1_lina_unanswered_escalates_to_its_to_role`, `::test_p1_eva_conflict_informs_lower_authority`, `::test_p1_eva_pending_readiness_asks_technical_lead`, `::test_p1_owen_no_technical_lead_in_evidence_asks_manager_to_name_one`, `::test_p1_readiness_without_any_flag_makes_no_card`, `::test_p1_remaining_flags_one_request_to_line_manager`, `::test_no_flags_no_actions`, `tests/test_traps.py::test_owen_needs_review_date` |
| P2 | Unknown owner -> PMO Coordinator: no manager, or a blocked system waiting on someone the evidence does not name (quote contains a `blocked_owner_unknown_markers` word) | `propose` | `tests/test_next_action.py::test_p2_aron_without_manager_goes_to_pmo`, `::test_p2_leo_unnamed_approver_goes_to_pmo_named_reporter_keeps_it` |
| P3 | Due in 1 working day if any grouped flag is high, else 2, counted from the scenario date (reference date or latest evidence date), skipping weekends | `add`, `add_working_days`, `scenario_date` | `tests/test_next_action.py::test_p3_add_working_days_skips_weekends`, `::test_p3_high_is_one_working_day_else_two`, `::test_p3_counts_from_newer_evidence_date` |
| (no id) | Every card is `proposed`, has an owner, reason, flags and a weekday due date; every flag is covered; output is stable | `propose` | `tests/test_next_action.py::test_invariants`, `::test_matches_mock_actions` |

**Interactions:** receives flags (Validator), suggestion (Readiness Assessor, with any recorded validation),
evidence and facts. Hands cards to the Writer.
**AI use:** none.
**Human check:** the user approves (optionally with edited text) or rejects every card via
`POST /api/actions/{id}/decision`. Approval is logged with `sent: false`.
**Failure handling:** owner falls back to PMO Coordinator (P2).
**Limitations:**
- Due dates differ from `data/mock_api.json` for ONB-002, ONB-003 and ONB-004; the code applies P3 strictly
  (`DUE_DIFFERS` in `tests/test_next_action.py`).
- When the owner is the PMO Coordinator, the draft greets "Hello PMO Coordinator," even though that role is the
  one acting.
- A card disappears once its flag is resolved; a stored decision stays in state under the same id.

---

## 11. Follow-up Writer (template)

**Responsibility:** drafts a short, polite follow-up message for each proposed action.
**File:** `app/agents/writer.py`. **Triggered by:** after planning. **Skills:** `draft_message`.
**Kind:** `rules` in `agents.yaml`; template only. **No LLM is used.**

**Inputs:** action cards (Planner) and the case record.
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
| W1 | Use only facts from the case: recipient, employee, project, flag reasons, the planner's request | `draft` | `tests/test_api_pipeline.py::test_writer_drafts_use_case_facts_only` |
| W2 | Template only for now; an LLM version must fall back to this template | `write` (`draft_source: "template"`) | `tests/test_api_pipeline.py::test_writer_drafts_use_case_facts_only` |
| W3 | Nothing is sent; drafts wait for approval | `write` keeps `state`; `main.decide_action` returns `sent: false` | `tests/test_api_pipeline.py::test_action_decision_is_saved_never_sent`, `tests/test_next_action.py::test_invariants` |

**Interactions:** receives cards from the Planner; the Orchestrator then applies saved decisions
(state, edited text) and hands them to the case view.
**AI use:** none today. **Planned:** LLM draft with this template as fallback.
**Human check:** the user edits the draft before approving; the user sends it outside the tool.
**Failure handling:** none needed (pure template).
**Limitations:** fixed wording; reasons are pasted as written by the Validator (for example "not usable
(requested)"). The planner's own draft (signed "PMO Coordinator") is always overwritten by this one.

---

## 12. Knowledge Curator (rules)

**Responsibility:** keeps an index of reusable KT material as folder references only.
**File:** `app/agents/curator.py`. **Triggered by:** after extraction. **Skills:** `index_reference`.

**Inputs:** `doc_location` facts and the evidence text (to detect "do not copy" wording).
**Outputs:** per case `doc_links`; across cases `GET /api/knowledge`. ONB-006:

```json
{"label": "Atlas training guide and runbook", "path": "/Team/Operations/Onboarding",
 "source_id": "EV-008", "note": "Project-owned: reference only, do not copy"}
```

Index entry: the same fields plus `"project": "Atlas"` and `"case_ids": ["ONB-006"]`.

**Rules**

| Id | Rule | Where in code | Test |
| --- | --- | --- | --- |
| K1 | Store the folder path and its source, never a copy of the documents | `curate` | `tests/test_traps.py::test_atlas_docs_reference_only`, `tests/test_api_pipeline.py::test_knowledge_index_keeps_folder_reference_only` |
| K2 | Mark material as project-owned when the source says it must not be copied | `PROJECT_OWNED` regex | `tests/test_api_pipeline.py::test_knowledge_index_keeps_folder_reference_only` |

**Interactions:** receives facts from the Extractor; output goes to the case view and the knowledge index.
**AI use:** none (the path itself comes from an extracted, quote-checked fact).
**Human check:** none.
**Failure handling:** no `doc_location` facts -> empty list.
**Limitations:** K2 detection is a fixed regex. `agents.yaml` K1 says "path and owner"; the code stores the
source id, not an owner.

---

## 13. Purposeful AI use

**Where the LLM adds value.** Onboarding evidence arrives as free text (emails, check-ins, tracker notes).
Reading "Orion Portal is still awaiting application-owner approval" into
`access_state = requested` is a language task. Writing a readable one-line explanation of a decided status
is also a language task. Everything else is rules.

| Use | Agent | LLM input | LLM output | Checked by code |
| --- | --- | --- | --- | --- |
| Read a message into facts | Evidence Extractor | One message: from/to role, date, subject, text, the list of fact types | `{"facts": [{type, subject, value, quote}]}` | Type, value set, non-empty subject/value, quote found in the source (E2, E3). Tracker rows are never sent (E5) |
| Word the status explanation | Status Reconciler | Employee, project, start date, tracker status, decided status and confidence, readiness basis, flag reasons | `{"explanation": "..."}` | Only the `explanation` key is read; status and confidence are fixed before the call (S4) |

**What the LLM may not do.** It never decides a status, flag, readiness level, pace, milestone or date.
Every fact must carry `source_id` and a quote that appears in the source; code rejects the rest. The
milestone receipts, flags, pace and projections are computed only from accepted facts.

**Human checks.** The user previews extracted and rejected facts before saving new evidence; sees tracker
status beside evidence status; approves or rejects every action; records technical-owner validation; is the
only one who changes a target date.

**Provider and offline fallback** (`app/llm.py`, `.env`):

| Setting | Effect |
| --- | --- |
| `LLM_PROVIDER=mock` (code default; forced in `tests/conftest.py`) | Reads `data/llm_cache/<sha256(prompt)[:16]>.json`. No cached answer -> error -> extractor returns no facts with `needs_review`; reconciler uses the template |
| `LLM_PROVIDER=gemini` | Google GenAI, model `GEMINI_MODEL` (default `gemini-2.5-flash`), JSON response, temperature 0. Live answers are written to the cache; on a live error the cached answer is used if present |
| `LLM_PROVIDER=groq` | Raises `NotImplementedError`. **Planned** |
| `DATA_SOURCE=mock` | API serves the frozen `data/mock_api.json`; no agents run |
| Follow-up Writer | Template only; no LLM call at all |

**Limitations.** The cache is hand-seeded for the 8 stored messages and the demo email, so offline runs
reproduce those only. The explanation text is not checked for invented content. `schema_hint` in
`complete_json` is accepted but unused.

---

## 14. Human checks: what stays proposed

| Item | State until the user acts | User action | Enforced in |
| --- | --- | --- | --- |
| Action card and draft | `proposed` | Approve (optionally edit) or reject; logged, `sent: false` | `main.decide_action` |
| Target adjustment suggestion | `suggested_adjustment.state = "proposed"` | `POST /target` with `new_date` and a non-blank `reason` | `forecast.py` (F8), `main.adjust_target` |
| Readiness suggestion | `tl_decision.state = "pending"` | `POST /validation` with level and a Technical Lead / Technical Manager `source_id` | `readiness._pending` (R4), `main.record_validation` |
| New evidence | Preview only | `POST /evidence` saves and audits | `main.preview_evidence`, `main.save_evidence` |

`POST /api/cases/{id}/readiness` is kept for the mock contract only; it stores nothing.

---

## 15. Data traps

| Case | Problem | Rule ids | Test |
| --- | --- | --- | --- |
| ONB-005 Eva | Line Manager says closed; Technical Lead says Ready with Support | V9, V10, R1, S3, P1 | `tests/test_traps.py::test_eva_conflict_technical_lead_wins`, `tests/test_readiness.py::test_r1_eva_technical_lead_wins_over_line_manager` |
| ONB-002 Leo | Access requested/approved is not usable | V3, V4, S1, F6, P1, P2 | `tests/test_traps.py::test_leo_blocked_on_access`, `tests/test_forecast.py::test_f6_leo_blocked_is_clearly_behind_and_projection_moves` |
| ONB-002 demo email | Newer message supersedes old access state | V3 (latest state) | `tests/test_traps.py::test_demo_email_makes_orion_usable_and_leaves_only_helix_blocked`, `tests/test_api_pipeline.py::test_demo_email_through_the_api` |
| ONB-007 Iris | Tracker "On Track", no update since 20 Sep | V2, V5, S2, R3, F6 | `tests/test_traps.py::test_iris_stale_cannot_be_judged`, `tests/test_readiness.py::test_r3_iris_shadowing_only_gives_no_suggestion` |
| ONB-009 Lina | Request unanswered; project missing | V1, V6, V7, S2, P1 | `tests/test_traps.py::test_lina_missing_and_unanswered`, `tests/test_next_action.py::test_p1_lina_unanswered_escalates_to_its_to_role` |
| ONB-008 Theo | Tracker "Blocked" with no reason | V8, S1 | `tests/test_traps.py::test_theo_blocked_without_reason`, `tests/test_reconciler.py::test_s1_theo_tracker_only_blocked_is_low` |
| ONB-010 Owen | Self-reported partial progress, no review date | V7, R2, S3, F6, P1 | `tests/test_traps.py::test_owen_needs_review_date`, `tests/test_forecast.py::test_f6_owen_self_reported_is_capped_at_on_track` |
| ONB-006 Noah / Atlas | Docs must not be copied; start passed, still Pre-Onboarding | K1, K2, V12 | `tests/test_traps.py::test_atlas_docs_reference_only`, `tests/test_reconciler.py::test_s2_manager_missing_or_missed_start_is_medium` |
| ONB-003 Nora | Project missing and stale | V1, V2, S2 | `tests/test_reconciler.py::test_s2_project_missing_or_unanswered_is_low` |
| ONB-004 Aron | No manager | V1, P2 | `tests/test_next_action.py::test_p2_aron_without_manager_goes_to_pmo` |
| ONB-001 Mila | Only the tracker speaks | V11, S3, F6 | `tests/test_reconciler.py::test_s3_no_readiness_uses_tracker_stage_low`, `tests/test_forecast.py::test_f6_cant_tell_when_stale_project_missing_or_tracker_only` |
| Any | LLM invents a quote | E2 | `tests/test_traps.py::test_extractor_rejects_invented_quote` |

---

## 16. What is real vs simulated

| Area | Real (implemented and tested) | Simulated or not built |
| --- | --- | --- |
| Rules engine | Validator, Readiness, Reconciler decisions, Forecaster, Planner, Curator; values from `config/rules.yaml` | - |
| Pipeline | `app/pipeline.py` runs all 8 agents per case, with trace | - |
| API | FastAPI in `app/main.py`, pipeline mode by default (`DATA_SOURCE=pipeline`) | `DATA_SOURCE=mock` serves frozen `data/mock_api.json`. `.env.example` still sets `DATA_SOURCE=mock` |
| State | `data/state.json`: added evidence, action decisions, validations, targets, audit (single JSON file) | SQLite: **Planned** |
| Evidence | Pasted evidence is extracted and saved | Stored evidence is 8 mock messages in `data/evidence.json`; cases are 10 rows in `data/tracker.csv`. No email, Teams or tracker integration |
| Sending | Decisions are logged | Nothing is ever sent (`sent: false`, "Simulated: logged, not sent") |
| LLM | Gemini provider wired in `app/llm.py` | Tests and default runs use hand-seeded cached answers (`LLM_PROVIDER=mock`). Groq: **Planned** |
| Writer | Template drafts | LLM drafting: **Planned** |
| Users | One user; audit actor is the constant "Business Owner" (`app/state.py`) | No login or roles |
| Frontend | `frontend/` (HTML, CSS, Alpine.js served locally) on the live API | Falls back to `frontend/mock/mock_api.json` when there is no backend |

---

## 17. Assumptions and Business Owner answers

Full list with config keys: [DECISIONS.md](DECISIONS.md). Summary:

- **Confirmed 26 Nov 2026:** the tool must not decide; he is the only user and tracks many (thousands of)
  people; target duration varies by project and role (e.g. 3 months); he checks progress during onboarding
  (e.g. after one month) and may adjust the duration.
- **Decided 26 Nov 2026:** strict receipts; no implied milestones; self-reported progress capped at on track;
  "Ready with Support" counts as ready; a Line Manager cannot make anyone Ready.
- **Still open:** staleness (7 days), unanswered (3 working days), plan lengths (60 / 40), milestone shares,
  tolerances (2 / 5 working days), authority order, holidays.

---

## 18. Limitations and inconsistencies found

1. **R5 not implemented on the suggestion side.** `agents.yaml` lists R5; `readiness.py` implements R1-R4.
   A lone Line Manager "Ready" claim is suggested as "Ready" and shown as evidence status "Ready" (high).
   `tests/test_readiness.py::test_r1_lower_authority_claim_used_when_alone` asserts this behaviour and must
   change when R5 is built. The validation side of R5 works (API refuses non-technical-owner sources; M5 only
   from validation).
2. **E4 has no test.** The retry-then-review path is untested.
3. **V4 always fires with blocked access:** it checks an `owner` field the extractor never sets.
4. **Self-reported roles defined twice:** `readiness.py SELF_REPORTED = ("Employee", "Tracker")` vs
   `rules.yaml forecast.self_reported_roles: [Employee]`.
5. **Unused config:** `access_states` and `storage_rules` in `rules.yaml` are not read by code
   (`access_done_state` is). `app/data.py requirements()` loads `data/requirements.json` but nothing calls it.
6. **agents.yaml vs code:** forecaster inputs list "readiness suggestion" (not used); curator K1 says "owner"
   (code stores `source_id`); the file header says it is rendered into `docs/AGENTS.md`, which does not exist.
7. **Docstring drift:** `next_action.py` says the Follow-up Writer "replaces it with an LLM draft"; the Writer is
   template only. The reconciler prompt addresses a "PMO Coordinator", not the Business Owner.
8. **Scale:** the Business Owner tracks thousands of people; the pipeline recomputes every case on each
   portfolio request and stores state in one JSON file. Only 10 cases are tested.
9. **Working days** ignore public holidays everywhere.
10. **`.env.example`** sets `DATA_SOURCE=mock`; CLAUDE.md says to set `DATA_SOURCE=pipeline` in `.env`.

---

## 19. Planned (not implemented)

- Readiness R5 on the suggestion side: cap lower-authority and self-reported claims below "Ready".
- Follow-up Writer with the LLM, template as fallback (W2).
- SQLite for state.
- Groq backup provider.
- Frontend: show "self-reported" and "No evidence"; drop client-side placeholders (tracked in CLAUDE.md).
