"""Fictional people for scale tests and demos (no LLM, fixed random seed).

Each person gets a project, manager, role, start date and a scenario (on track, ahead, behind, can't tell).
Messages are written so that every fact's quote appears word for word in its message text (receipts work),
and milestone dates follow the same plan as the Progress Forecaster. The pipeline then decides the pace:
the scenario only shapes the evidence, it is never stored as a result. All cases have synthetic = 1.
"""
import random
from datetime import date, timedelta

from app import data
from app.agents.forecast import shift_working_days

FIRST = ["Ada", "Ben", "Cleo", "Dan", "Ela", "Finn", "Gia", "Hugo", "Ines", "Jon", "Kai", "Lena", "Milo", "Nia",
         "Omar", "Pia", "Quin", "Rosa", "Sami", "Tess", "Uma", "Vik", "Wren", "Xena", "Yara", "Zeno", "Alba", "Bora",
         "Dea", "Erin", "Flor", "Gent", "Hana", "Ilir", "Jeta", "Klea", "Luan", "Mira", "Noel", "Orsi"]
LAST = ["Abbot", "Brook", "Carver", "Dale", "Ember", "Frost", "Grove", "Hale", "Ives", "Jensen", "Keane", "Lark",
        "Moss", "North", "Oakes", "Price", "Quill", "Reed", "Shaw", "Thorne", "Vance", "Wells", "Young", "Zane",
        "Ash", "Birch", "Cole", "Drake", "Ellis", "Fenn", "Gale", "Hart", "Ingram", "Joy", "Knox", "Lowe"]
# project -> (weight, managers); project names are fictional
PROJECTS = {
    "Aurora": (14, ["Jon Vale", "Kira Holt"]), "Nimbus": (12, ["Sara Neri", "Ivo Brand"]),
    "Helios": (10, ["Petra Lind", "Ari Cho"]), "Orion": (10, ["Luca Gray", "Mona Fell"]),
    "Atlas": (8, ["Maya Ford"]), "Nova": (8, ["Rita Cole", "Teo Mark"]), "Pulse": (7, ["Mark Hale"]),
    "Vega": (7, ["Alex North", "Lia Stern"]), "Lyra": (6, ["Dora Quinn"]), "Draco": (6, ["Emil Roth"]),
    "Cygnus": (6, ["Hana Berg"]), "Polaris": (6, ["Omar Daly", "Vera Kent"]),
}
ROLES = ["Service Desk Analyst", "Application Support Engineer", "Release Coordinator", "Data Analyst",
         "QA Engineer", "Integration Developer"]
SYSTEMS = ["Nova VPN", "Orion Portal", "Helix Service Desk", "Atlas Wiki", "Pulse Monitoring", "Vega Reports"]
TOPICS = ["release process", "incident triage", "month-end reporting", "change approvals", "data refresh"]
TASKS = ["standard requests", "daily checks", "routine releases", "user access reviews", "report updates"]
SCENARIOS = [("on_track", 40), ("behind", 25), ("ahead", 12), ("cant_tell", 23)]
TRACKER_BY_MILESTONE = ["KT Started", "KT Started", "Shadowing", "On Track", "Partially Ready", "Ready with Support"]


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def _business_day(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


class _Person:
    """Collects messages for one person; each fact quote is a whole sentence of its message."""

    def __init__(self, case_id: str):
        self.case_id, self.messages = case_id, []

    def say(self, when: date, from_role: str, sentences: list[tuple[str, dict | None]], to_role=None, kind="email"):
        n = len(self.messages) + 1
        ev_id = f"SE-{data.case_suffix(self.case_id)}-{n}"
        text = " ".join(s for s, _ in sentences)
        facts = [dict(fact_id=f"F-{ev_id}-{k}", source_id=ev_id, quote=s, date=when.isoformat(), **f)
                 for k, (s, f) in enumerate([x for x in sentences if x[1]], start=1)]
        ev = dict(evidence_id=ev_id, case_id=self.case_id, type=kind, from_role=from_role, to_role=to_role,
                  date=when.isoformat(), subject="Onboarding update", text=text)
        self.messages.append((ev, facts))
        return ev_id


def generate(n: int = 1000, seed: int = 42, rules: dict | None = None) -> list[dict]:
    """Returns [{case, messages: [(evidence, facts)], validations: [{level, source_id, note}]}]."""
    rules = rules or data.rules()
    fc = rules["forecast"]
    ref = date.fromisoformat(rules["reference_date"])
    rng = random.Random(seed)
    names = rng.sample([f"{f} {l}" for f in FIRST for l in LAST], k=min(n, len(FIRST) * len(LAST)))
    projects, weights = list(PROJECTS), [PROJECTS[p][0] for p in PROJECTS]
    out = []
    for i in range(1, n + 1):
        case_id = f"SYN-{i:04d}"
        name = names[(i - 1) % len(names)]
        first = name.split()[0]
        project = rng.choices(projects, weights)[0]
        manager = rng.choice(PROJECTS[project][1])
        role = rng.choice(ROLES)
        movement = "New Hire" if rng.random() < 0.6 else "Reallocation"
        start = _business_day(ref - timedelta(days=rng.randint(-10, 110)))
        scenario = rng.choices([s for s, _ in SCENARIOS], [w for _, w in SCENARIOS])[0]
        plan = fc["plan_by_movement"].get(movement, fc["default_plan_working_days"])
        offsets = [fc["m1_working_days"]] + [round(plan * fc["milestone_shares"][m]) for m in ("M2", "M3", "M4", "M5")]
        stall_k = None
        if scenario == "behind":
            # choose how late first (3-5 working days = slightly, up to 25 = clearly), then the start date
            stall_k = rng.choices(range(5), [3, 3, 3, 2, 1])[0]
            late = rng.randint(3, 5) if rng.random() < 0.35 else rng.randint(6, 25)
            start = shift_working_days(ref, -(offsets[stall_k] + late))
        if start > ref:
            scenario = "future"
        sub = rng.random()
        if scenario == "cant_tell" and sub < 0.25:
            project = None                                     # project not recorded
        expected = [shift_working_days(start, fc["m1_working_days"])] + \
                   [shift_working_days(start, round(plan * fc["milestone_shares"][m])) for m in ("M2", "M3", "M4", "M5")]
        systems = rng.sample(SYSTEMS, k=rng.choice([2, 2, 3]))
        topic, task, task2 = rng.choice(TOPICS), *rng.sample(TASKS, 2)
        p = _Person(case_id)
        validations = []

        def clip(d: date) -> date:
            return max(start, min(d, ref))

        # kickoff: role and access request (before or on the start date)
        p.say(clip(start - timedelta(days=rng.randint(0, 4))) if start <= ref else ref - timedelta(days=rng.randint(0, 3)),
              "PMO Coordinator",
              [(f"Role confirmed: {role}.", dict(type="role_info", subject="Role", value=role)),
               (f"Please create {first}'s {' and '.join(systems)} accounts.",
                dict(type="request_open", subject="Access request", value="requested"))],
              to_role="Access Support")

        def reach(k: int, when: date, self_reported=False):
            when = clip(when)
            if k == 0:
                p.say(when, "Access Support",
                      [(f"{s} is active.", dict(type="access_state", subject=s, value="usable")) for s in systems])
            elif k == 1:
                p.say(when, "KT Owner", [(f"{first} shadowed the {topic} with the team.",
                                          dict(type="kt_progress", subject="Shadowing", value="started"))])
            elif k == 2 and self_reported:
                p.say(when, "Employee", [(f"I can handle {task} with some help from the team.",
                                          dict(type="kt_progress", subject=task.capitalize(), value="supported"))],
                      kind="check_in")
            elif k == 2:
                p.say(when, "Technical Lead", [(f"{first} handles {task} with support from the team.",
                                                dict(type="kt_progress", subject=task.capitalize(), value="supported execution"))])
            elif k == 3:
                p.say(when, "Technical Lead", [(f"{first} now completes {task2} independently.",
                                                dict(type="kt_progress", subject=task2.capitalize(), value="independent"))])
            elif k == 4:
                level = rng.choice(["Ready with Support", "Ready"])
                sid = p.say(when, "Technical Lead", [(f"The Technical Lead classifies {first} as {level}.",
                                                      dict(type="readiness_claim", subject="Readiness (Technical Lead)",
                                                           value=level))])
                validations.append(dict(level=level, source_id=sid, note="Confirmed in the readiness review"))

        def ping(days_ago: int):
            p.say(ref - timedelta(days=days_ago), "Line Manager",
                  [(f"{first} is settling in well with the {project or 'new'} team.", None)])

        due = [k for k in range(5) if expected[k] <= ref]
        furthest = -1
        if scenario in ("on_track", "future"):
            self_rep = rng.random() < 0.25
            for k in due:
                reach(k, shift_working_days(expected[k], rng.randint(-1, 1)), self_reported=self_rep)
                furthest = k
            if scenario == "on_track":
                ping(rng.randint(0, 5))
        elif scenario == "ahead":
            nxt = (due[-1] + 1) if due else 0
            for k in due:
                reach(k, shift_working_days(expected[k], -rng.randint(0, 2)))
                furthest = k
            if nxt <= 4:
                early = min(shift_working_days(expected[nxt], -rng.randint(5, 15)), ref - timedelta(days=rng.randint(0, 4)))
                if early >= start:
                    reach(nxt, early)
                    furthest = nxt
            ping(rng.randint(0, 5))
        elif scenario == "behind":
            if stall_k == 0 and rng.random() < 0.6:           # blocked access (always clearly behind)
                blocked = rng.choice(systems)
                p.say(ref - timedelta(days=rng.randint(0, 4)), "Access Support",
                      [(f"{s} is active.", dict(type="access_state", subject=s, value="usable"))
                       for s in systems if s != blocked] +
                      [(f"{blocked} is still awaiting application-owner approval.",
                        dict(type="access_state", subject=blocked, value="requested"))])
            else:                                              # stalled before milestone stall_k
                for k in range(stall_k):
                    reach(k, shift_working_days(expected[k], rng.randint(0, 2)))
                    furthest = k
            ping(rng.randint(0, 5))
        else:                                                  # can't tell
            if sub < 0.25:                                     # project missing, recent evidence
                for k in due[:2]:
                    reach(k, expected[k])
                    furthest = k
                ping(rng.randint(0, 5))
            elif sub < 0.75:                                   # stale: nothing for 9 to 40 days
                last = ref - timedelta(days=rng.randint(9, 40))
                p.messages = [(e, f) for e, f in p.messages if e["date"] <= last.isoformat()]
                for k in due:
                    if expected[k] <= last:
                        reach(k, min(expected[k], last))
                        furthest = k
            else:                                              # only the tracker
                p.messages = []
        p.messages = [(e, f) for e, f in p.messages if e["date"] <= ref.isoformat()]
        last_update = max([e["date"] for e, _ in p.messages] or [(ref - timedelta(days=rng.randint(0, 5))).isoformat()])
        if scenario == "cant_tell" and 0.25 <= sub < 0.75:
            last_update = max(e["date"] for e, _ in p.messages) if p.messages else last_update
        status = "Pre-Onboarding" if start > ref else ("Access Pending" if scenario == "behind" and furthest < 0
                                                       else TRACKER_BY_MILESTONE[furthest + 1])
        case = dict(case_id=case_id, employee=name, start_date=start.isoformat(), movement=movement, project=project,
                    manager=manager, role=role, tracker_status=status, last_update=last_update)
        out.append(dict(case=case, messages=p.messages, validations=validations))
    return out


def load(conn, people: list[dict]) -> None:
    """Insert generated people into the SQLite store (app/db.py). No LLM: facts are stored as written."""
    from app import db
    for person in people:
        db.add_case(conn, person["case"], synthetic=True)
        for ev, facts in person["messages"]:
            db.add_evidence(conn, ev, facts=facts)
        for v in person["validations"]:
            db.add_validation(conn, person["case"]["case_id"], v["level"], v["source_id"], v["note"], by="Seed script")
