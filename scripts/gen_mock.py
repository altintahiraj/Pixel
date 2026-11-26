"""Generates mock_api.json for the frontend team.
Every fact quote is checked to appear word for word in its source ("receipts")."""
import json, copy, datetime as dt

TODAY = dt.date(2026, 10, 14)

def due(days=2):
    d, n = TODAY, 0
    while n < days:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d.isoformat()

# ---------------- raw data from the starter pack ----------------
TRACKER = [
    ("ONB-001", "Mila Rowan", "2026-10-05", "New Hire", "Aurora", "Jon Vale", "Shadowing", "2026-10-13"),
    ("ONB-002", "Leo Marin", "2026-10-07", "Reallocation", "Nimbus", "Sara Neri", "Access Pending", "2026-10-14"),
    ("ONB-003", "Nora Venn", "2026-09-28", "New Hire", None, "Tomas Reed", "On Track", "2026-09-30"),
    ("ONB-004", "Aron Bell", "2026-10-01", "Reallocation", "Helios", None, "KT Started", "2026-10-11"),
    ("ONB-005", "Eva Stone", "2026-09-21", "New Hire", "Orion", "Luca Gray", "Ready with Support", "2026-10-13"),
    ("ONB-006", "Noah Lane", "2026-10-12", "New Hire", "Atlas", "Maya Ford", "Pre-Onboarding", "2026-10-12"),
    ("ONB-007", "Iris Moon", "2026-09-15", "Reallocation", "Nova", "Rita Cole", "On Track", "2026-09-20"),
    ("ONB-008", "Theo Park", "2026-10-03", "New Hire", "Pulse", "Mark Hale", "Blocked", "2026-10-14"),
    ("ONB-009", "Lina West", "2026-10-06", "Reallocation", None, "Nina Cross", "KT Started", "2026-10-09"),
    ("ONB-010", "Owen Hart", "2026-09-29", "New Hire", "Vega", "Alex North", "Partially Ready", "2026-10-14"),
]

EVIDENCE = {
    "EV-001": dict(case_id="ONB-002", type="email", from_role="Project Manager", to_role="Access Support",
                   date="2026-10-07", subject="Access request: Leo Marin",
                   text="Please create Leo's Nova VPN, Orion Portal and Helix Service Desk accounts before his project start. Project code: NIM-482."),
    "EV-002": dict(case_id="ONB-002", type="email", from_role="Access Support", to_role="Project Manager",
                   date="2026-10-14", subject="Delayed account: Leo Marin",
                   text="Nova VPN is active. Orion Portal is still awaiting application-owner approval. Helix Service Desk has not yet been provisioned."),
    "EV-003": dict(case_id="ONB-005", type="email", from_role="Technical Lead", to_role=None,
                   date="2026-10-13", subject="Weekly KT update: Eva Stone",
                   text="Eva completed the first training topics and can handle standard requests with occasional support. Two complex scenarios still need to be covered. The Technical Lead classifies her as Ready with Support."),
    "EV-004": dict(case_id="ONB-005", type="email", from_role="Line Manager", to_role=None,
                   date="2026-10-13", subject="Conflicting progress update: Eva Stone",
                   text="From the local side everything looks complete and Eva is working independently. The Line Manager considers onboarding closed."),
    "EV-005": dict(case_id="ONB-009", type="email", from_role="PMO Coordinator", to_role="Technical Manager",
                   date="2026-10-08", subject="Unanswered request: Lina West",
                   text="Request to confirm Lina's exact project role, assigned KT owner and expected readiness date. No response recorded as of 14 Oct 2026."),
    "EV-006": dict(case_id="ONB-010", type="check_in", from_role="Employee", to_role=None,
                   date="2026-10-14", subject="Employee check-in: Owen Hart",
                   text="I can complete the daily standard activities alone, but I still need help for exceptions and production changes. All tools are available. I have not yet received a date for the final readiness review."),
    "EV-007": dict(case_id="ONB-007", type="tracker_note", from_role="PMO Coordinator", to_role=None,
                   date="2026-09-20", subject="Stale tracker note: Iris Moon",
                   text="Shadowing started; access expected next week. No later tracker update exists."),
    "EV-008": dict(case_id="ONB-006", type="email", from_role="KT Owner", to_role=None,
                   date="2026-10-11", subject="Documentation location: Project Atlas",
                   text="Training guide and runbook are available in /Team/Operations/Onboarding. The documents are project-owned and should not be copied outside that location. Keep only the folder reference in a central onboarding index."),
}

CHECKLIST = [
    ("start_movement", "Start date and movement type confirmed"),
    ("project_role", "Project and exact role confirmed"),
    ("contacts", "Line Manager / Technical Lead / KT Owner identified"),
    ("systems_identified", "Required applications, accounts and permissions identified"),
    ("access_tracked", "Access requests submitted and status tracked"),
    ("kt_topics", "KT topics and learning activities agreed"),
    ("execution_evidence", "Shadowing / supported / independent execution evidence captured"),
    ("readiness_date", "Expected readiness date recorded"),
    ("readiness_validated", "Final readiness status validated by the technical owner"),
    ("docs_location", "Reusable KT documents or approved project-folder location recorded"),
    ("blockers_owned", "Open blockers assigned to an owner and followed to closure"),
]

# ---------------- per-case analysis (what the pipeline would produce) ----------------
fact_n = [0]
def fact(src, ftype, subject, value, quote):
    fact_n[0] += 1
    text = EVIDENCE[src]["text"] if src.startswith("EV") else None
    if text is not None:
        assert quote in text, f"Quote not found in {src}: {quote}"
    return dict(fact_id=f"F-{fact_n[0]:03d}", source_id=src, type=ftype, subject=subject,
                value=value, quote=quote, date=EVIDENCE[src]["date"] if text else None)

def flag(fid, ftype, severity, reason, sources):
    return dict(flag_id=fid, type=ftype, severity=severity, reason=reason, source_ids=sources)

def action(aid, text, owner_role, owner_name, reason, flags, draft, days=2):
    return dict(action_id=aid, action=text, owner_role=owner_role, owner_name=owner_name,
                due_date=due(days), reason=reason, flag_ids=flags, draft_text=draft, state="proposed")

def checklist(states):
    """states: dict item_id -> (state, source_ids, note). Default unknown."""
    out = []
    for iid, label in CHECKLIST:
        st, src, note = states.get(iid, ("unknown", [], "No evidence yet"))
        out.append(dict(item_id=iid, label=label, state=st, source_ids=src, note=note))
    return out

A = {}  # case_id -> analysis

A["ONB-001"] = dict(
    evidence_status="Shadowing", confidence="low",
    status_explanation="Tracker reports Shadowing (updated yesterday), but no email or check-in confirms access, KT plan or contacts.",
    facts=[], access=[],
    flags=[flag("FL-001-1", "MISSING", "low", "Only the tracker supports this status: access, KT topics and Technical Lead not recorded", ["TR-001"])],
    readiness=None,
    contacts=dict(line_manager="Jon Vale", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-001"], "05 Oct 2026, New Hire"),
        "project_role": ("missing", ["TR-001"], "Project Aurora known; exact role not recorded"),
        "contacts": ("missing", ["TR-001"], "Manager known; Technical Lead and KT owner missing"),
        "execution_evidence": ("unknown", ["TR-001"], "Tracker says Shadowing; no observed evidence"),
        "blockers_owned": ("done", [], "No open blockers reported"),
    }),
    actions=[action("AC-001-1", "Ask Jon Vale to confirm Mila's role, Technical Lead, KT owner and access status",
                    "Line Manager", "Jon Vale", "Status rests on the tracker only", ["FL-001-1"],
                    "Hi Jon,\n\nMila Rowan is marked as Shadowing on Aurora. Could you confirm her exact role, her Technical Lead and KT owner, and whether all her accounts are usable?\n\nThanks,\nPMO Coordinator")],
)

f_req = fact("EV-001", "request_open", "Access request", "requested", "Please create Leo's Nova VPN, Orion Portal and Helix Service Desk accounts")
f_vpn = fact("EV-002", "access_state", "Nova VPN", "usable", "Nova VPN is active.")
f_orion = fact("EV-002", "access_state", "Orion Portal", "requested", "Orion Portal is still awaiting application-owner approval.")
f_helix = fact("EV-002", "access_state", "Helix Service Desk", "requested", "Helix Service Desk has not yet been provisioned.")
A["ONB-002"] = dict(
    evidence_status="Blocked", confidence="high",
    status_explanation="Leo started on 07 Oct but 2 of 3 required systems are not usable: Orion Portal awaits owner approval and Helix Service Desk is not provisioned.",
    facts=[f_req, f_vpn, f_orion, f_helix],
    access=[
        dict(system="Nova VPN", state="usable", requested_date="2026-10-07", owner="Access Support", next_follow_up=None, source_ids=["EV-001", "EV-002"]),
        dict(system="Orion Portal", state="requested", requested_date="2026-10-07", owner=None, next_follow_up=None, source_ids=["EV-001", "EV-002"]),
        dict(system="Helix Service Desk", state="requested", requested_date="2026-10-07", owner="Access Support", next_follow_up=None, source_ids=["EV-001", "EV-002"]),
    ],
    flags=[
        flag("FL-002-1", "BLOCKED", "high", "Orion Portal not usable: awaiting application-owner approval, 7 days after request", ["EV-002"]),
        flag("FL-002-2", "BLOCKED", "high", "Helix Service Desk not provisioned, 7 days after request", ["EV-002"]),
        flag("FL-002-3", "MISSING", "medium", "No owner or next follow-up date recorded for the delayed accounts", ["EV-002"]),
    ],
    readiness=None,
    contacts=dict(line_manager="Sara Neri", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-002"], "07 Oct 2026, Reallocation"),
        "project_role": ("done", ["TR-002", "EV-001"], "Nimbus, project code NIM-482; exact role not recorded"),
        "contacts": ("missing", ["TR-002"], "Manager known; Technical Lead and KT owner missing"),
        "systems_identified": ("done", ["EV-001"], "Nova VPN, Orion Portal, Helix Service Desk"),
        "access_tracked": ("blocked", ["EV-002"], "1 of 3 usable"),
        "blockers_owned": ("missing", ["EV-002"], "No owner or follow-up date for Orion and Helix"),
    }),
    actions=[
        action("AC-002-1", "Ask the Orion Portal application owner to approve Leo's access", "PMO Coordinator", None,
               "Orion approval pending 7 days; owner not identified", ["FL-002-1", "FL-002-3"],
               "Hello,\n\nLeo Marin (project Nimbus, code NIM-482) has been waiting for Orion Portal access since 07 Oct. Access Support reports it is awaiting application-owner approval. Could you approve it or tell us who the approver is?\n\nThanks,\nPMO Coordinator"),
        action("AC-002-2", "Escalate Helix Service Desk provisioning with Access Support", "Access Support", None,
               "Helix not provisioned 7 days after request", ["FL-002-2"],
               "Hello Access Support,\n\nHelix Service Desk for Leo Marin (NIM-482) was requested on 07 Oct and is still not provisioned. Could you share a ticket number and expected date?\n\nThanks,\nPMO Coordinator"),
    ],
)

A["ONB-003"] = dict(
    evidence_status="Can't judge yet", confidence="low",
    status_explanation="Tracker says On Track, but the project is missing and the last update was 14 days ago.",
    facts=[], access=[],
    flags=[
        flag("FL-003-1", "MISSING", "medium", "Project not recorded", ["TR-003"]),
        flag("FL-003-2", "STALE", "medium", "No update for 14 days", ["TR-003"]),
    ],
    readiness=None,
    contacts=dict(line_manager="Tomas Reed", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-003"], "28 Sep 2026, New Hire"),
        "project_role": ("missing", ["TR-003"], "Project blank in tracker"),
        "contacts": ("missing", ["TR-003"], "Manager known; Technical Lead and KT owner missing"),
    }),
    actions=[action("AC-003-1", "Ask Tomas Reed to confirm Nora's project, role and current progress", "Line Manager", "Tomas Reed",
                    "Project missing and status 14 days old", ["FL-003-1", "FL-003-2"],
                    "Hi Tomas,\n\nNora Venn's onboarding record has no project and was last updated on 30 Sep. Could you confirm her project, role and where she is in onboarding?\n\nThanks,\nPMO Coordinator")],
)

A["ONB-004"] = dict(
    evidence_status="Can't judge yet", confidence="medium",
    status_explanation="KT reportedly started on Helios, but no manager is recorded, so nobody owns blockers or follow-ups.",
    facts=[], access=[],
    flags=[flag("FL-004-1", "MISSING", "medium", "Manager not recorded: no owner for blockers or follow-ups", ["TR-004"])],
    readiness=None,
    contacts=dict(line_manager=None, technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-004"], "01 Oct 2026, Reallocation"),
        "project_role": ("missing", ["TR-004"], "Project Helios known; exact role not recorded"),
        "contacts": ("missing", ["TR-004"], "No manager, Technical Lead or KT owner"),
        "execution_evidence": ("unknown", ["TR-004"], "Tracker says KT Started; no evidence"),
    }),
    actions=[action("AC-004-1", "Identify Aron's line manager and KT owner on Helios", "PMO Coordinator", None,
                    "No manager means no owner for blockers", ["FL-004-1"],
                    "Hello Helios team,\n\nAron Bell joined Helios on 01 Oct as a reallocation, but no manager or KT owner is recorded. Who should we list for him?\n\nThanks,\nPMO Coordinator", days=1)],
)

f_eva_tl = fact("EV-003", "readiness_claim", "Readiness (Technical Lead)", "Ready with Support", "The Technical Lead classifies her as Ready with Support.")
f_eva_gap = fact("EV-003", "kt_progress", "Remaining KT", "2 complex scenarios open", "Two complex scenarios still need to be covered.")
f_eva_std = fact("EV-003", "kt_progress", "Standard requests", "supported execution", "can handle standard requests with occasional support")
f_eva_lm = fact("EV-004", "readiness_claim", "Readiness (Line Manager)", "Closed / independent", "The Line Manager considers onboarding closed.")
A["ONB-005"] = dict(
    evidence_status="Ready with Support", confidence="medium",
    status_explanation="Technical Lead says Ready with Support (2 complex scenarios still open); Line Manager says closed. The Technical Lead is the authority on readiness, so onboarding stays open.",
    facts=[f_eva_tl, f_eva_gap, f_eva_std, f_eva_lm], access=[],
    flags=[
        flag("FL-005-1", "CONFLICT", "medium", "Line Manager considers onboarding closed; Technical Lead says Ready with Support with 2 scenarios open", ["EV-003", "EV-004"]),
        flag("FL-005-2", "MISSING", "low", "No date recorded for the remaining complex scenarios or final readiness", ["EV-003"]),
    ],
    readiness=dict(suggested_level="Ready with Support",
                   basis="Handles standard requests with occasional support; two complex scenarios not yet covered.",
                   source_ids=["EV-003"],
                   tl_decision=dict(state="pending", level=None, reason=None, by=None, date=None)),
    contacts=dict(line_manager="Luca Gray", technical_lead="Technical Lead (name not recorded)", kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-005"], "21 Sep 2026, New Hire"),
        "project_role": ("done", ["TR-005"], "Orion"),
        "contacts": ("done", ["TR-005", "EV-003"], "Manager and Technical Lead active"),
        "kt_topics": ("done", ["EV-003"], "First training topics completed"),
        "execution_evidence": ("done", ["EV-003"], "Standard requests with occasional support"),
        "readiness_date": ("missing", ["EV-003"], "No date for remaining scenarios"),
        "readiness_validated": ("missing", ["EV-003"], "TL classification to be confirmed in tool"),
        "blockers_owned": ("done", [], "No blockers"),
    }),
    actions=[
        action("AC-005-1", "Tell Luca Gray onboarding stays open until the 2 complex scenarios are covered", "Line Manager", "Luca Gray",
               "Conflict with Technical Lead assessment", ["FL-005-1"],
               "Hi Luca,\n\nThanks for the update on Eva Stone. The Technical Lead classifies her as Ready with Support, with two complex scenarios still to cover, so we are keeping onboarding open until those are done. Nothing needed from you for now.\n\nThanks,\nPMO Coordinator"),
        action("AC-005-2", "Ask the Technical Lead to confirm readiness and set a date for the 2 remaining scenarios", "Technical Lead", None,
               "Readiness needs technical-owner validation and a target date", ["FL-005-2"],
               "Hi,\n\nCould you confirm Eva Stone's readiness as Ready with Support in the onboarding tool, and give a target date for covering the two remaining complex scenarios?\n\nThanks,\nPMO Coordinator"),
    ],
)

f_noah_doc = fact("EV-008", "doc_location", "Atlas training guide and runbook", "/Team/Operations/Onboarding", "Training guide and runbook are available in /Team/Operations/Onboarding.")
A["ONB-006"] = dict(
    evidence_status="Can't judge yet", confidence="medium",
    status_explanation="Start date (12 Oct) has passed but the tracker still says Pre-Onboarding; no access or KT evidence yet. Atlas documents are located.",
    facts=[f_noah_doc], access=[],
    flags=[flag("FL-006-1", "MISSING", "low", "Start date passed; no access or KT start confirmed", ["TR-006"])],
    readiness=None,
    contacts=dict(line_manager="Maya Ford", technical_lead=None, kt_owner="KT Owner (name not recorded)"),
    doc_links=[dict(label="Atlas training guide and runbook", path="/Team/Operations/Onboarding", source_id="EV-008",
                    note="Project-owned: reference only, do not copy")],
    checklist=checklist({
        "start_movement": ("done", ["TR-006"], "12 Oct 2026, New Hire"),
        "project_role": ("missing", ["TR-006"], "Project Atlas known; exact role not recorded"),
        "contacts": ("missing", ["TR-006", "EV-008"], "Manager and KT owner known; Technical Lead missing"),
        "docs_location": ("done", ["EV-008"], "Folder reference stored; documents not copied"),
        "blockers_owned": ("done", [], "No blockers reported"),
    }),
    actions=[action("AC-006-1", "Ask Maya Ford to confirm Noah has started and which accounts he needs", "Line Manager", "Maya Ford",
                    "Start date passed, status still Pre-Onboarding", ["FL-006-1"],
                    "Hi Maya,\n\nNoah Lane's start date was 12 Oct but his record still says Pre-Onboarding. Has he started, and which accounts does he need for Atlas?\n\nThanks,\nPMO Coordinator")],
)

f_iris_sh = fact("EV-007", "kt_progress", "Shadowing", "started", "Shadowing started;")
f_iris_acc = fact("EV-007", "access_state", "Project access", "expected", "access expected next week.")
A["ONB-007"] = dict(
    evidence_status="Can't judge yet", confidence="low",
    status_explanation="Tracker says On Track, but nothing has been recorded for 24 days. Access was 'expected next week' on 20 Sep and was never confirmed.",
    facts=[f_iris_sh, f_iris_acc],
    access=[dict(system="Project access (systems not named)", state="requested", requested_date=None, owner=None, next_follow_up=None, source_ids=["EV-007"])],
    flags=[
        flag("FL-007-1", "STALE", "high", "No update for 24 days; 'On Track' cannot be trusted", ["TR-007", "EV-007"]),
        flag("FL-007-2", "MISSING", "medium", "Access was expected the week of 27 Sep; no confirmation it is usable", ["EV-007"]),
    ],
    readiness=None,
    contacts=dict(line_manager="Rita Cole", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-007"], "15 Sep 2026, Reallocation"),
        "project_role": ("missing", ["TR-007"], "Project Nova known; exact role not recorded"),
        "contacts": ("missing", ["TR-007"], "Manager known; Technical Lead and KT owner missing"),
        "systems_identified": ("missing", ["EV-007"], "Systems not named"),
        "access_tracked": ("unknown", ["EV-007"], "Expected, never confirmed"),
        "execution_evidence": ("unknown", ["EV-007"], "Shadowing started on 20 Sep; nothing since"),
    }),
    actions=[action("AC-007-1", "Ask Rita Cole for a current update on Iris, including whether her access works", "Line Manager", "Rita Cole",
                    "Status 24 days old; access never confirmed", ["FL-007-1", "FL-007-2"],
                    "Hi Rita,\n\nIris Moon's onboarding record was last updated on 20 Sep (shadowing started, access expected the following week). Could you share where she is now and confirm whether her access works?\n\nThanks,\nPMO Coordinator", days=1)],
)

A["ONB-008"] = dict(
    evidence_status="Blocked", confidence="low",
    status_explanation="Tracker says Blocked, but no evidence explains the blocker or who owns it.",
    facts=[], access=[],
    flags=[flag("FL-008-1", "MISSING", "high", "Blocked with no recorded reason or owner", ["TR-008"])],
    readiness=None,
    contacts=dict(line_manager="Mark Hale", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-008"], "03 Oct 2026, New Hire"),
        "project_role": ("missing", ["TR-008"], "Project Pulse known; exact role not recorded"),
        "contacts": ("missing", ["TR-008"], "Manager known; Technical Lead and KT owner missing"),
        "blockers_owned": ("missing", ["TR-008"], "Blocker reason and owner unknown"),
    }),
    actions=[action("AC-008-1", "Ask Mark Hale what is blocking Theo and who owns it", "Line Manager", "Mark Hale",
                    "Blocker without reason or owner", ["FL-008-1"],
                    "Hi Mark,\n\nTheo Park is marked as Blocked as of 14 Oct, but no reason is recorded. What is blocking him, who owns the fix, and when do you expect it resolved?\n\nThanks,\nPMO Coordinator", days=1)],
)

f_lina = fact("EV-005", "request_open", "Role, KT owner, readiness date", "unanswered", "No response recorded as of 14 Oct 2026.")
A["ONB-009"] = dict(
    evidence_status="Can't judge yet", confidence="low",
    status_explanation="No project is recorded and the Technical Manager has not answered the request for Lina's role, KT owner and readiness date for 6 days.",
    facts=[f_lina], access=[],
    flags=[
        flag("FL-009-1", "MISSING", "high", "Project, exact role and KT owner not recorded", ["TR-009", "EV-005"]),
        flag("FL-009-2", "UNANSWERED", "high", "Request to Technical Manager unanswered for 6 days", ["EV-005"]),
    ],
    readiness=None,
    contacts=dict(line_manager="Nina Cross", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-009"], "06 Oct 2026, Reallocation"),
        "project_role": ("missing", ["TR-009", "EV-005"], "Project blank; role requested, no answer"),
        "contacts": ("missing", ["EV-005"], "KT owner requested, no answer"),
        "readiness_date": ("missing", ["EV-005"], "Requested, no answer"),
        "execution_evidence": ("unknown", ["TR-009"], "Tracker says KT Started; no evidence"),
    }),
    actions=[action("AC-009-1", "Escalate the unanswered request about Lina to the Technical Manager, copying Nina Cross", "Technical Manager", None,
                    "No reply in 6 days", ["FL-009-1", "FL-009-2"],
                    "Hello,\n\nFollowing up on our 08 Oct request about Lina West: we still need her exact project role, assigned KT owner and expected readiness date. Without these we cannot track her onboarding. Could you reply by end of week?\n\nCopying Nina Cross for visibility.\n\nThanks,\nPMO Coordinator", days=1)],
)

f_owen_std = fact("EV-006", "kt_progress", "Daily standard activities", "independent", "I can complete the daily standard activities alone")
f_owen_gap = fact("EV-006", "kt_progress", "Exceptions and production changes", "supported", "I still need help for exceptions and production changes.")
f_owen_acc = fact("EV-006", "access_state", "All tools", "usable", "All tools are available.")
f_owen_date = fact("EV-006", "request_open", "Final readiness review date", "missing", "I have not yet received a date for the final readiness review.")
A["ONB-010"] = dict(
    evidence_status="Partially Ready", confidence="medium",
    status_explanation="Owen works alone on standard activities but still needs help with exceptions and production changes. Based on self-report only; no readiness review is scheduled.",
    facts=[f_owen_std, f_owen_gap, f_owen_acc, f_owen_date],
    access=[dict(system="All tools (self-reported)", state="usable", requested_date=None, owner=None, next_follow_up=None, source_ids=["EV-006"])],
    flags=[flag("FL-010-1", "MISSING", "medium", "No date for the final readiness review; Technical Lead not identified", ["EV-006"])],
    readiness=dict(suggested_level="Partially Ready",
                   basis="Independent on standard activities; supported on exceptions and production changes. Self-reported, needs technical-owner validation.",
                   source_ids=["EV-006"],
                   tl_decision=dict(state="pending", level=None, reason=None, by=None, date=None)),
    contacts=dict(line_manager="Alex North", technical_lead=None, kt_owner=None),
    doc_links=[],
    checklist=checklist({
        "start_movement": ("done", ["TR-010"], "29 Sep 2026, New Hire"),
        "project_role": ("done", ["TR-010"], "Vega"),
        "contacts": ("missing", ["TR-010"], "Manager known; Technical Lead missing"),
        "access_tracked": ("done", ["EV-006"], "All tools available (self-reported)"),
        "execution_evidence": ("done", ["EV-006"], "Independent on standard work; supported on exceptions"),
        "readiness_date": ("missing", ["EV-006"], "No review date"),
        "readiness_validated": ("missing", ["EV-006"], "Pending Technical Lead"),
        "blockers_owned": ("done", [], "No blockers"),
    }),
    actions=[action("AC-010-1", "Ask Alex North to name Owen's Technical Lead and schedule the final readiness review", "Line Manager", "Alex North",
                    "Readiness review not scheduled", ["FL-010-1"],
                    "Hi Alex,\n\nOwen Hart reports he handles standard activities alone but still needs help with exceptions and production changes. He has no date for his final readiness review. Could you tell us his Technical Lead and schedule the review?\n\nThanks,\nPMO Coordinator")],
)

# ---------------- assemble ----------------
SEV = {"high": 3, "medium": 2, "low": 1}
details, summaries = {}, {}
for cid, emp, start, mov, proj, mgr, status, upd in TRACKER:
    a = A[cid]
    tr_id = f"TR-{cid[-3:]}"
    tracker_ev = dict(evidence_id=tr_id, type="tracker", from_role="Tracker", to_role=None, date=upd,
                      subject="Tracker row", text=f"Status: {status}. Project: {proj or '-'}. Manager: {mgr or '-'}. Start: {start}. Movement: {mov}.")
    evs = [tracker_ev] + [dict(evidence_id=k, **{x: y for x, y in v.items() if x != "case_id"})
                          for k, v in EVIDENCE.items() if v["case_id"] == cid]
    evs.sort(key=lambda e: e["date"])
    days = (TODAY - dt.date.fromisoformat(upd)).days
    d = dict(case_id=cid, employee=emp, start_date=start, movement=mov, project=proj, manager=mgr,
             tracker_status=status, last_update=upd, days_since_update=days, **a, evidence=evs)
    d["severity"] = max([SEV[f["severity"]] for f in d["flags"]] or [0])
    details[cid] = d
    summaries[cid] = dict(case_id=cid, employee=emp, project=proj, start_date=start, movement=mov,
                          tracker_status=status, evidence_status=a["evidence_status"], confidence=a["confidence"],
                          flags=a["flags"], days_since_update=days, open_actions=len(a["actions"]), severity=d["severity"])

cases = sorted(summaries.values(), key=lambda s: (-s["severity"], s["case_id"]))

# ---------------- demo: paste a new email into Leo's case ----------------
demo_text = "Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221."
EVIDENCE["EV-009"] = dict(case_id="ONB-002", type="email", from_role="Access Support", to_role="Project Manager",
                         date="2026-10-15", subject="Access update: Leo Marin", text=demo_text)
p1 = fact("EV-009", "access_state", "Orion Portal", "usable", "Orion Portal access approved. Leo logged in successfully today.")
p2 = fact("EV-009", "access_state", "Helix Service Desk", "requested", "Helix still pending, ticket HX-221.")
preview = dict(evidence=dict(evidence_id="EV-009", **{k: v for k, v in EVIDENCE["EV-009"].items() if k != "case_id"}),
               facts=[p1, p2], rejected_facts=[], needs_review=True)

leo = copy.deepcopy(details["ONB-002"])
leo["evidence"].append(preview["evidence"])
leo["facts"] += [p1, p2]
leo["last_update"], leo["days_since_update"] = "2026-10-15", 0
leo["access"][1].update(state="usable", source_ids=["EV-001", "EV-002", "EV-009"])
leo["access"][2].update(source_ids=["EV-001", "EV-002", "EV-009"], next_follow_up=due(1))
leo["access"][2]["ticket"] = "HX-221"
leo["flags"] = [flag("FL-002-2", "BLOCKED", "high", "Helix Service Desk not provisioned 8 days after request (ticket HX-221)", ["EV-002", "EV-009"])]
leo["status_explanation"] = "Orion Portal is now usable. Only Helix Service Desk remains blocked (ticket HX-221)."
leo["checklist"] = [dict(c, **({"note": "2 of 3 usable", "source_ids": ["EV-002", "EV-009"]} if c["item_id"] == "access_tracked" else {}))
                    for c in leo["checklist"]]
for c in leo["checklist"]:
    if c["item_id"] == "blockers_owned":
        c.update(state="done", note="Helix owned by Access Support, ticket HX-221", source_ids=["EV-009"])
leo["actions"] = [
    dict(details["ONB-002"]["actions"][0], state="rejected", reason="No longer needed: Orion approved (EV-009)"),
    action("AC-002-3", "Chase Access Support on Helix ticket HX-221", "Access Support", None,
           "Helix still pending", ["FL-002-2"],
           "Hello Access Support,\n\nThanks for approving Orion Portal for Leo Marin. Could you give an expected date for Helix Service Desk, ticket HX-221?\n\nThanks,\nPMO Coordinator", days=1),
]
leo["changed"] = ["access.Orion Portal", "flags", "actions", "status_explanation", "checklist.access_tracked", "checklist.blockers_owned"]

audit = {
    "ONB-005": [dict(at="2026-10-13T16:20:00", actor="Evidence Extractor", event="facts_extracted", detail="4 facts from EV-003, EV-004", source_ids=["EV-003", "EV-004"]),
                dict(at="2026-10-13T16:20:01", actor="Status Reconciler", event="conflict_resolved", detail="Technical Lead authority over Line Manager", source_ids=["EV-003", "EV-004"])],
    "ONB-002": [dict(at="2026-10-14T09:05:00", actor="Evidence Extractor", event="facts_extracted", detail="4 facts from EV-001, EV-002", source_ids=["EV-001", "EV-002"]),
                dict(at="2026-10-14T09:05:01", actor="Validator", event="flags_raised", detail="2 BLOCKED, 1 MISSING", source_ids=["EV-002"])],
}

out = {
    "_readme": "Mock responses for the frontend, keyed by endpoint (see the team doc, API contract). "
               "Reference 'today' is 2026-10-14. Every fact.quote appears word for word in its source evidence text. "
               "Demo flow: POST preview then POST save on ONB-002 returns the updated Leo case; 'changed' lists what to highlight.",
    "GET /api/meta": dict(reference_date=TODAY.isoformat(), mock_mode=True, provider="gemini (cached)",
                          statuses=["Ready", "Ready with Support", "Partially Ready", "Supported", "Shadowing", "Blocked", "Can't judge yet"],
                          flag_types=["BLOCKED", "UNANSWERED", "CONFLICT", "STALE", "MISSING"],
                          counters={t: sum(any(f["type"] == t for f in s["flags"]) for s in cases)
                                    for t in ["BLOCKED", "UNANSWERED", "CONFLICT", "STALE", "MISSING"]}),
    "GET /api/cases": cases,
    "GET /api/cases/{id}": details,
    "GET /api/cases/{id}/audit": {cid: audit.get(cid, []) for cid in details},
    "POST /api/cases/{id}/evidence/preview": {"ONB-002": dict(request=dict(text=demo_text, from_role="Access Support", date="2026-10-15"), response=preview)},
    "POST /api/cases/{id}/evidence": {"ONB-002": leo},
    "POST /api/actions/{action_id}/decision": dict(request=dict(decision="approve", edited_text=None),
                                                   response=dict(action_id="AC-002-2", state="approved", sent=False, note="Simulated: logged, not sent")),
    "POST /api/cases/{id}/readiness": dict(request=dict(decision="confirm", level=None, reason=None),
                                          response=dict(case_id="ONB-005", tl_decision=dict(state="confirmed", level="Ready with Support", reason=None,
                                                                                             by="Technical Lead", date="2026-10-14"))),
}

with open("data/mock_api.json", "w") as fh:
    json.dump(out, fh, indent=2, ensure_ascii=False)
print("OK", len(cases), "cases;", sum(len(d["facts"]) for d in details.values()), "facts; counters", out["GET /api/meta"]["counters"])
