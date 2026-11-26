# Agent specification

Working specification for the agents in Pixel. Thresholds and rules live in `config/rules.yaml`;
this document explains them. Owner: spec + demo workstream.

## 1. Overview

- Pipeline: Evidence Extractor → Validator → Status Reconciler → Next-Action Agent → human approval.
- AI handles language (reading, explaining, drafting). Rules make decisions. Humans approve anything that leaves the system.

## 2. Evidence Extractor (AI)

- **Responsibility:**
- **Inputs:**
- **Outputs:** (schema)
- **Rules:** every fact carries `source_id` + exact `quote`; facts with a quote not found in the source are rejected.
- **Prompt:** (paste final prompt)
- **Failure handling:**
- **Human check:**
- **Limitations:**

## 3. Validator (rules)

- **Responsibility:**
- **Inputs / outputs:**
- **Rules:** (one line per rule, referencing `rules.yaml` keys)

## 4. Status Reconciler (rules + AI explanation)

- **Responsibility:**
- **Source authority order:**
- **Status decision table:**
- **What the LLM may and may not do:**

## 5. Next-Action Agent (rules + AI drafting)

- **Responsibility:**
- **Action per flag:**
- **Owner and due-date rules:**
- **Human check:**

## 6. Interactions and data flow

(diagram from the team doc)

## 7. Assumptions to confirm with the Business Owner

## 8. Tests that prove the spec

| Trap | Test |
| --- | --- |
| Eva conflict | `test_eva_conflict_technical_lead_wins` |
| Leo access | `test_leo_blocked_on_access` |
| Iris stale | `test_iris_stale_cannot_be_judged` |
| Lina unanswered | `test_lina_missing_and_unanswered` |
| Theo no reason | `test_theo_blocked_without_reason` |
| Owen review date | `test_owen_needs_review_date` |
| Atlas docs | `test_atlas_docs_reference_only` |
| Invented quote | `test_extractor_rejects_invented_quote` |

## 9. Limitations
