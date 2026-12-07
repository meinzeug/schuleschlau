"""Source-bound learning cycles: evidence decides; AI explains and prepares.

One automatic review per completed unit, one explicit retry, no provider loops.
An AI opinion never upgrades an uncertain answer to a mastery observation.
"""

import copy
import hashlib
import json
import logging
import math
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import case, func, or_, select, update

from . import schemas as s
from .attempt_order import valid_attempt_number
from .config import settings
from .db import (
    DB,
    Activity,
    Assignment,
    Attempt,
    Child,
    Family,
    Job,
    LearningUnit,
    Material,
    ProviderConfig,
    UnitCoaching,
    UnitSource,
    Usage,
    get_db,
    now,
    uid,
)
from .model_routing import job_config
from .providers import ProviderError, config_for_function, external_allowed, request_provider, reserve, settle
from .security import child_user, rate_limit

router = APIRouter(tags=["Betreutes Lernen"])
log = logging.getLogger("schulpilot.coaching")
CHECK_KINDS = ("check", "spaced_review", "study_recall")
RECOMMENDED_DAILY_ROUNDS = 3
MAX_REQUESTS = 2
MAX_PRACTICE_REQUESTS = 2
PRACTICE_LIMIT_MESSAGE = (
    "Die neue Übung konnte nicht vorbereitet werden. Deine Antworten und dein Rückblick bleiben gespeichert. "
    "Öffne eine vorhandene Runde."
)


def _verified_prior_checks(db, unit):
    from . import competences
    from .competence_models import QuestionCompetence

    bindings = {row.question_id: row for row in db.scalars(
        select(QuestionCompetence).where(QuestionCompetence.unit_id == unit.id,
                                         QuestionCompetence.role == "prior_check"))}
    return {q["id"] for q in unit.questions if (binding := bindings.get(q["id"]))
            and competences.binding_current(db, binding, unit, q)}


def observations(db, unit):
    attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == unit.id).order_by(
        Attempt.question_id, Attempt.created, func.coalesce(valid_attempt_number(Attempt.evaluation), 0), Attempt.id)))
    events = list(db.scalars(select(Activity).where(Activity.unit_id == unit.id)))
    bad_time = {a.question_id for a in attempts if not math.isfinite(a.created)}
    return [
        {
            "question_id": q["id"],
            "learning_goal_id": q.get("learning_goal_id"),
            "time_uncertain": q["id"] in bad_time,
            "type": q["type"],
            "prompt": q["prompt"],
            "expected_answer": q["answer"],
            "accepted": q["accepted"],
            "task_explanation": q["explanation"],
            "evidence_kind": "reflection" if any(
                a.question_id == q["id"] and (a.evaluation or {}).get("method") == "open_learning_v1"
                for a in attempts
            ) else (q.get("presentation") or {}).get("evidence_kind", "knowledge"),
            "attempts": [
                {"answer": a.answer, "outcome": a.outcome, "assisted": a.assisted,
                 "independence_uncertain": q["id"] in bad_time or bool((a.evaluation or {}).get("independence_uncertain"))}
                for a in attempts
                if a.question_id == q["id"]
            ],
            "deterministic_outcome": "uncertain" if q["id"] in bad_time else next(
                (a.outcome for a in reversed(attempts) if a.question_id == q["id"]), "uncertain"
            ),
            "hints_used": sum(e.kind == "hint" and e.detail.get("question_id") == q["id"] for e in events),
        }
        for q in unit.questions
    ]


def uncertain_independence(question):
    """A correct first attempt may have been exposed without proof of help."""
    attempts = question["attempts"]
    return bool(question.get("time_uncertain")) or (len(attempts) == 1 and bool(attempts[0].get("independence_uncertain")))


def open_contribution(question):
    return question.get("evidence_kind") in ("reflection", "creative", "self_report", "movement")


def independently_correct(db, unit):
    if unit.status != "completed":
        return False
    items = [item for item in observations(db, unit) if not open_contribution(item)]
    helped = db.scalar(
        select(Activity.id).where(
            Activity.unit_id == unit.id,
            Activity.kind == "explanation",
            Activity.created <= unit.completed,
        )
    )
    difficulty_feedback = any(
        e.detail.get("kind") in ("too_hard", "unclear")
        for e in db.scalars(
            select(Activity).where(
                Activity.unit_id == unit.id,
                Activity.kind == "feedback",
                Activity.created <= unit.completed,
            )
        )
    )
    return (
        bool(items)
        and not helped
        and not difficulty_feedback
        and all(
            len(q["attempts"]) == 1
            and q["attempts"][0]["outcome"] == "correct"
            and not q["attempts"][0]["assisted"]
            and not uncertain_independence(q)
            and not q["hints_used"]
            for q in items
        )
    )


def root_and_units(db, unit):
    root = db.get(LearningUnit, unit.learning_root_id) if unit.learning_root_id else unit
    if not root or root.child_id != unit.child_id:
        root = unit
    units = list(
        db.scalars(
            select(LearningUnit).where(
                LearningUnit.child_id == unit.child_id,
                or_(LearningUnit.id == root.id, LearningUnit.learning_root_id == root.id),
            )
        )
    )
    by_id = {u.id: u for u in units}

    def depth(value):
        seen = {value.id}
        parent_id = value.followup_of or value.review_of
        while parent_id in by_id and parent_id not in seen:
            seen.add(parent_id)
            parent = by_id[parent_id]
            parent_id = parent.followup_of or parent.review_of
        return len(seen)

    answered_at = dict(
        db.execute(
            select(Attempt.unit_id, func.max(Attempt.created))
            .where(Attempt.unit_id.in_(by_id))
            .group_by(Attempt.unit_id)
        ).all()
    )
    units.sort(key=lambda u: (u.completed or 2**62,
        answered_at[u.id] if u.id in answered_at and math.isfinite(answered_at[u.id]) else 0,
        depth(u), u.created, u.id))
    return root, units


def planned_review(child, subject, successful_dates, *, difficult=False, anchor=None):
    from .learning import local_day

    prefs = s.Preferences(**child.preferences)
    intervals = (1, 3, 7, 14, 30)
    interval = 1 if difficult else intervals[min(max(0, len(successful_dates) - 1), len(intervals) - 1)]
    target = (anchor or local_day(child)) + timedelta(days=interval)
    if prefs.pause_until:
        target = max(target, prefs.pause_until + timedelta(days=1))
    for offset in range(35):
        candidate = target + timedelta(days=offset)
        if candidate.weekday() in prefs.weekdays and (
            not prefs.subject_days.get(subject) or candidate.weekday() in prefs.subject_days[subject]
        ):
            return candidate.isoformat()
    # No compatible learning day: no invented date. Parents see this conflict.
    return None


def goal_catalog(db, unit):
    root, chain = root_and_units(db, unit)
    item = db.get(UnitCoaching, root.id)
    if item and (item.report or {}).get("learning_goals"):
        return item
    for old in chain:
        item = db.get(UnitCoaching, old.id)
        if item and (item.report or {}).get("learning_goals"):
            return item
    return None


def goals_for(db, unit):
    item = goal_catalog(db, unit)
    return item.report["learning_goals"] if item else []


def source_goals(materials, subject, topic):
    """Recognizable fraction procedures have concrete, quoted targets.

    Other subjects use the validated AI proposal. This is not an assertion
    that a photo contains the whole curriculum or every possible skill.
    """
    content = "\n".join(m["content"] for m in materials)
    if subject.casefold() not in ("mathematik", "mathe") or not re.search(
        r"br[uü]ch|nenner|z[aä]hler", (topic + " " + content).casefold()
    ):
        return []
    result = []
    for pattern, label in (
        (r"nenner\s*(?:sagt|gibt|steht|:)|zähler\s*(?:zählt|steht|:)", "Zähler und Nenner benennen"),
        (r"addier|addition", "Brüche addieren"),
        (r"kürz", "Brüche kürzen"),
        (r"erweit", "Brüche erweitern"),
        (r"gleichwert", "Gleichwertige Brüche erkennen"),
        (r"brüche[^.!?\n]{0,80}vergleich|vergleich[^.!?\n]{0,80}brüche", "Brüche vergleichen"),
    ):
        for material in materials:
            match = re.search(pattern, material["content"], re.I)
            if match:
                start = max(
                    material["content"].rfind("\n", 0, match.start()) + 1,
                    material["content"].rfind(".", 0, match.start()) + 1,
                )
                start = max(start, match.start() - 100)
                excerpt = material["content"][start : start + 350].strip()
                result.append({"id": f"g{len(result) + 1}", "label": label, "source_excerpt": excerpt})
                break
    return result


def goal_states(db, unit):
    root, chain = root_and_units(db, unit)
    goals = goals_for(db, root)
    labels = {g["id"]: g["label"] for g in goals}
    dates = {g["id"]: [] for g in goals}
    practice = {g["id"]: {"practiced_tasks": 0, "independent_tasks": 0, "assisted_tasks": 0,
                           "needs_practice_tasks": 0, "uncertain_tasks": 0, "reflection_tasks": 0,
                           "attempts": 0} for g in goals}
    child = db.get(Child, unit.child_id)
    zone = ZoneInfo(s.Preferences(**child.preferences).timezone)
    # A question becomes known when it is answered, even when its round is
    # still open. Completion order can differ from answer order, including
    # across devices and midnight; it cannot establish a new recall probe.
    valid_time = Attempt.created.between(-sys.float_info.max, sys.float_info.max)
    attempt_bounds = {(unit_id, question_id): (first, last) for unit_id, question_id, first, last in db.execute(
        select(Attempt.unit_id, Attempt.question_id,
               func.min(case((valid_time, Attempt.created), else_=None)),
               func.max(case((valid_time, Attempt.created), else_=None)))
        .where(Attempt.unit_id.in_([old.id for old in chain])).group_by(Attempt.unit_id, Attempt.question_id))}
    groups_by_unit = {}
    encounters = {}
    unknown_signatures = set()
    contribution_goals, assessed_goals = set(), set()
    for old in chain:
        old_report = db.get(UnitCoaching, old.id)
        mapping = (
            {q["question_id"]: q["learning_goal_id"] for q in (old_report.report or {}).get("question_reviews", [])}
            if old_report
            else {}
        )
        by_id = {q["question_id"]: q for q in observations(db, old)}
        groups = {}
        for question in old.questions:
            goal_id = question.get("learning_goal_id") or mapping.get(question["id"])
            if goal_id in dates and not conflicting_fraction_goal(question["prompt"], labels[goal_id]):
                groups.setdefault(goal_id, []).append(by_id[question["id"]])
        groups_by_unit[old.id] = groups
        for goal_id, items in groups.items():
            for item in items:
                (contribution_goals if open_contribution(item) else assessed_goals).add(goal_id)
        # Exposure belongs to the question, not to the later goal mapping.
        # Earlier unmapped, wrongly mapped and open questions still mean the
        # child has encountered the same task. Do not turn them into a new
        # recall test by assigning a different goal on a later round.
        for question in old.questions:
            item = by_id[question["id"]]
            bounds = attempt_bounds.get((old.id, item["question_id"]))
            if not bounds:
                continue
            goal_id = question.get("learning_goal_id") or mapping.get(question["id"])
            eligible_goal = (goal_id in dates and
                not conflicting_fraction_goal(question["prompt"], labels[goal_id]) and not open_contribution(item))
            signature = ((fraction_task_signature(item["prompt"]) or normalized_prompt(item["prompt"]))
                if old.subject.casefold() in ("mathe", "mathematik") else
                " ".join(unicodedata.normalize("NFC", item["prompt"]).split()))
            if item["time_uncertain"]:
                unknown_signatures.add(signature)
                continue
            encounters.setdefault(signature, []).append((bounds[0], old.id, item["question_id"],
                goal_id if eligible_goal else None))
    fresh_groups = set()
    for signature, values in encounters.items():
        if signature in unknown_signatures:
            continue
        first = min(value[0] for value in values)
        earliest = [value for value in values if value[0] == first]
        if len(earliest) == 1 and earliest[0][3] is not None:
            fresh_groups.add((earliest[0][1], earliest[0][3]))
    checks = []
    for old in chain:
        groups = groups_by_unit[old.id]
        for goal_id, items in groups.items():
            for item in items:
                attempts = item["attempts"]
                if not attempts:
                    continue
                count = practice[goal_id]
                count["practiced_tasks"] += 1
                count["attempts"] += len(attempts)
                if item["time_uncertain"]:
                    count["uncertain_tasks"] += 1
                    continue
                if open_contribution(item):
                    count["reflection_tasks"] += 1
                    continue
                last = attempts[-1]
                key = ("uncertain_tasks" if uncertain_independence(item) else "independent_tasks" if len(attempts) == 1 and not last["assisted"] else "assisted_tasks") if last["outcome"] == "correct" else "needs_practice_tasks" if last["outcome"] == "incorrect" else "uncertain_tasks"
                count[key] += 1
        if old.status != "completed":
            continue
        helped = bool(
            db.scalar(
                select(Activity.id).where(
                    Activity.unit_id == old.id, Activity.kind == "explanation", Activity.created <= old.completed
                )
            )
        )
        hard = any(
            e.detail.get("kind") in ("too_hard", "unclear")
            for e in db.scalars(
                select(Activity).where(
                    Activity.unit_id == old.id, Activity.kind == "feedback", Activity.created <= old.completed
                )
            )
        )
        for goal_id, items in groups.items():
            # An open contribution is neither a successful knowledge check nor
            # an error. In mixed rounds it must not hide or invalidate the
            # separate assessed questions for the same goal.
            items = [item for item in items if not open_contribution(item)]
            if not items:
                continue
            # An unknown answer time cannot establish a dated check or a
            # difficulty ordering for any goal containing that answer.
            if any(item["time_uncertain"] for item in items):
                continue
            clean = (
                not helped
                and not hard
                and all(
                    len(q["attempts"]) == 1
                    and q["deterministic_outcome"] == "correct"
                    and not q["attempts"][0]["assisted"]
                    and not uncertain_independence(q)
                    and not q["hints_used"]
                    for q in items
                )
            )
            # An uncertain verdict or possibly exposed first answer is not
            # an independent check, but neither proves a new difficulty.
            difficulty = helped or hard or any(
                q["hints_used"] or len(q["attempts"]) > 1
                or any(a["outcome"] == "incorrect" or (a["assisted"] and not uncertain_independence(q))
                       for a in q["attempts"])
                for q in items
            )
            fresh = (old.id, goal_id) in fresh_groups
            last_answer = max((attempt_bounds[(old.id, q["question_id"])][1]
                for q in items if q["attempts"]), default=None)
            if last_answer is not None:
                checks.append((last_answer, old.id, goal_id, difficulty,
                    clean and old.round_kind in CHECK_KINDS and fresh))
    # Apply evidence in answer order too: a round finished later cannot move
    # an older answer or difficulty past a newer independent check.
    difficulty_days = {}
    for stamp, _, goal_id, difficulty, clean in sorted(checks):
        day = datetime.fromtimestamp(stamp, zone).date().isoformat()
        if difficulty:
            dates[goal_id] = []
            difficulty_days[goal_id] = day
        elif clean and day > difficulty_days.get(goal_id, ""):
            if day not in dates[goal_id]:
                dates[goal_id].append(day)
    return [
        {
            **g,
            "assessment_applicable": g["id"] not in (contribution_goals - assessed_goals),
            "practice": practice[g["id"]],
            "successful_check_dates": dates[g["id"]],
            "successful_check_days": len(dates[g["id"]]),
            "secure_observation": len(dates[g["id"]]) >= 3
            and (date.fromisoformat(dates[g["id"]][-1]) - date.fromisoformat(dates[g["id"]][0])).days >= 7,
        }
        for g in goals
    ]


def focus_ids(db, unit, action):
    states = [state for state in goal_states(db, unit) if state["assessment_applicable"]]
    if action == "repair":
        report = db.get(UnitCoaching, unit.id)
        reviewed = {
            r["question_id"]: r["learning_goal_id"]
            for r in (report.report if report else {}).get("question_reviews", [])
        }
        labels = {g["id"]: g["label"] for g in states}
        by_question = {}
        for q in unit.questions:
            target = q.get("learning_goal_id") or reviewed.get(q["id"])
            by_question[q["id"]] = None if target in labels and conflicting_fraction_goal(q["prompt"], labels[target]) else target
        weak = {
            by_question[q["question_id"]]
            for q in observations(db, unit)
            if not open_contribution(q) and (
                q["deterministic_outcome"] != "correct" or q["hints_used"] or any(a["assisted"] for a in q["attempts"]))
        }
        states.sort(key=lambda g: (g["id"] not in weak, g["successful_check_days"], g["id"]))
        selected = [g["id"] for g in states if g["id"] in weak]
        if selected:
            return selected[:2]
    states = [g for g in states if not g["secure_observation"]] or states
    states.sort(key=lambda g: (g["successful_check_days"], g["successful_check_dates"][-1:] or [""], g["id"]))
    return [g["id"] for g in states[:2]]


def persistent_errors(db, units):
    done = [u for u in units if u.status == "completed"]
    return len(done) >= 2 and all(
        any(not open_contribution(q) and q["deterministic_outcome"] == "incorrect" and len(q["attempts"]) >= 2
            for q in observations(db, u))
        for u in done[-2:]
    )


def open_assessment_only(db, unit):
    items = [item for item in observations(db, unit) if not open_contribution(item)]
    outcomes = [q["deterministic_outcome"] for q in items]
    return "incorrect" not in outcomes and (
        "uncertain" in outcomes or any(
            q["deterministic_outcome"] == "correct" and uncertain_independence(q) for q in items
        )
    )


def progress(db, unit, *, ledger=None):
    from .learning_progress import read_ledger, topic_evidence, totals

    root, units = root_and_units(db, unit)
    if ledger is None:
        ledger = read_ledger(db, unit.child_id)
    chain_ids = {u.id for u in units}
    child = db.get(Child, unit.child_id)
    prefs = s.Preferences(**child.preferences)
    completed = [u for u in units if u.status == "completed"]
    clean = {u.id: independently_correct(db, u) for u in completed}
    goals = goal_states(db, unit)
    assessed_goals = [goal for goal in goals if goal["assessment_applicable"]]
    dates = sorted({d for goal in assessed_goals for d in goal["successful_check_dates"]})
    secure = bool(assessed_goals) and all(goal["secure_observation"] for goal in assessed_goals)
    latest = completed[-1] if completed else root
    coaching = db.get(UnitCoaching, latest.id)
    pending = next((u for u in units if u.status != "completed"), None)
    if pending:
        state = "needs_practice" if pending.round_kind == "repair" else "checking"
    elif completed and not clean[latest.id]:
        state = "needs_practice"
    else:
        state = "secure" if secure else "consolidating" if dates else "learning"
    if completed and open_assessment_only(db, latest):
        state = "assessment_open"
    try:
        catalog = goal_catalog(db, root)
        context(db, db.get(LearningUnit, catalog.unit_id) if catalog else root)
        sources_current = True
    except ProviderError:
        sources_current = False
        state = "source_changed"
    from .subject_content import open_learning_unit

    open_contribution = open_learning_unit(unit)
    if open_contribution:
        state, secure, dates = "reflection", False, []
    labels = {
        "reflection": "Eigene Gedanken festgehalten",
        "learning": "Gelernt – jetzt selbstständig prüfen",
        "checking": "Eine neue Abrufprobe steht bereit",
        "needs_practice": "Gezielt weiter üben",
        "assessment_open": "Antwortprüfung offen – mit der Lernhilfe klären",
        "consolidating": "Wissen festigen und später wieder abrufen",
        "secure": "Im geprüften Stoff gefestigt",
        "source_changed": "Lernstoff geändert oder entfernt – gemeinsam neu prüfen",
    }
    return {
        "evidence_kind": "reflection" if open_contribution else "knowledge",
        "root_unit_id": root.id,
        "latest_unit_id": latest.id,
        "subject": root.subject,
        "topic": root.topic,
        "state": state,
        "label": labels[state],
        "successful_check_dates": dates,
        "successful_check_days": min((g["successful_check_days"] for g in assessed_goals), default=0),
        "learning_goals": goals,
        "required_check_days": 3,
        "minimum_span_days": 7,
        "secure_observation": secure and state == "secure",
        "completed_rounds": len(completed),
        "practice": totals([row for row in ledger if row["id"] in chain_ids]),
        "topic_practice": topic_evidence(ledger, root.subject, root.topic),
        "next_unit_id": pending.id if pending else None,
        "next_review": None
        if not sources_current
        else coaching.next_review
        if coaching
        else planned_review(
            child,
            root.subject,
            min(assessed_goals, key=lambda g: g["successful_check_days"], default={"successful_check_dates": []})[
                "successful_check_dates"
            ],
            anchor=datetime.fromtimestamp(latest.completed, ZoneInfo(prefs.timezone)).date()
            if latest.completed
            else None,
        ),
        "needs_parent": not sources_current or bool(coaching and coaching.decision == "parent_help" and persistent_errors(db, units)),
        "needs_source_review": not sources_current,
        "assessment_open": state == "assessment_open",
        "notice": "Gilt für den bestätigten Stoff dieser Lernfolge. Keine Garantie für den gesamten Unterricht; spätere Wiederholungen bleiben wichtig.",
    }


def paths(db, child_id, *, ledger=None):
    from .learning_progress import read_ledger

    roots = list(
        db.scalars(
            select(LearningUnit)
            .where(
                LearningUnit.child_id == child_id,
                LearningUnit.learning_root_id.is_(None),
                LearningUnit.followup_of.is_(None),
                LearningUnit.round_kind != "vocabulary",
                LearningUnit.status == "completed",
            )
            .order_by(LearningUnit.created.desc())
            .limit(100)
        )
    )
    if ledger is None:
        ledger = read_ledger(db, child_id)
    return [progress(db, root, ledger=ledger) for root in roots]


def plan_review(db, unit):
    from .learning import local_day

    child = db.get(Child, unit.child_id)
    prefs = s.Preferences(**child.preferences)
    today = local_day(child)
    root, units = root_and_units(db, unit)
    evidence = progress(db, unit)
    assessed_goals = [goal for goal in evidence["learning_goals"] if goal["assessment_applicable"]]
    clean = independently_correct(db, unit)
    done = [u for u in units if u.status == "completed"]
    recent_hard = persistent_errors(db, done)
    action = "repair" if not clean else "spaced" if unit.round_kind in CHECK_KINDS else "check"
    if action == "spaced" and (
        not assessed_goals
        or any(today.isoformat() not in goal["successful_check_dates"] for goal in assessed_goals)
    ):
        action = "check"
    reason = {
        "repair": "Wir üben die Schritte, bei denen Fehler, Hilfen oder offene Bewertungen gespeichert sind.",
        "check": "Eine neue kurze Abrufprobe zeigt, was du schon ohne Hilfe anwenden kannst.",
        "spaced": "Diese Abrufprobe ist selbstständig gelungen. Wir prüfen den Stoff an einem späteren Tag erneut.",
    }[action]
    if open_assessment_only(db, unit):
        reason = "Die Bewertung oder Selbstständigkeit einzelner Antworten ist offen. Das ist kein nachgewiesener Fehler. Die Lernhilfe kann die Antwort klären; eine neue kurze Runde bietet einen weiteren Versuch ohne die vorige Vorlage."
    from .daily_planner import period_starts

    start, _ = period_starts(today, prefs.timezone)
    rounds_today = sum(u.created >= start for u in units)
    if recent_hard:
        action, reason = (
            "parent_help",
            "In zwei Runden blieb nach weiteren Versuchen ein Fehler offen. Die App bietet eine andere Erklärung an; bei Bedarf hilft ein gemeinsamer Blick auf diesen Schritt.",
        )
    elif action in ("repair", "check") and rounds_today >= RECOMMENDED_DAILY_ROUNDS:
        reason += " Eine kurze Pause kann guttun. Danach geht es mit dem nächsten Lernschritt weiter."
    return {
        "next_action": action,
        "reason": reason,
        "next_review": planned_review(
            child,
            root.subject,
            min(
                assessed_goals,
                key=lambda g: g["successful_check_days"],
                default={"successful_check_dates": []},
            )["successful_check_dates"],
            difficult=not clean,
        ),
    }


def continuation_block(db, unit, child, *, check_sources=True):
    """Protect source/explicit release dates, never recommended learning time."""
    from .learning import local_day

    today = local_day(child).isoformat()
    if unit.not_before and unit.not_before > today:
        return f"Diese spätere Abrufprobe beginnt frühestens am {unit.not_before}."
    goal = db.get(Assignment, unit.assignment_id) if unit.assignment_id else None
    if goal and goal.scheduled_for and goal.scheduled_for > today:
        return f"Dieser Lernauftrag beginnt am {goal.scheduled_for}. Deine Eltern können ihn neu planen."
    # Validate all copied source revisions again when a prepared round starts.
    if check_sources:
        try:
            context(db, unit)
        except ProviderError as error:
            return str(error)
    return None


def context(db, unit):
    child = db.get(Child, unit.child_id)
    source_rows = list(
        db.scalars(select(UnitSource).where(UnitSource.unit_id == unit.id).order_by(UnitSource.material_id))
    )
    previous_coach = db.get(UnitCoaching, unit.id)
    if not source_rows and previous_coach and previous_coach.report:
        source_rows = [
            UnitSource(material_id=m["id"], revision=m["revision"])
            for m in previous_coach.report.get("source_revisions", [])
        ]
    if not source_rows and unit.material_id:
        material = db.get(Material, unit.material_id)
        if material:
            source_rows = [UnitSource(material_id=material.id, revision=material.revision)]
    from .learning_sources import UnusableSources, exact_quote, policy, project

    materials = []
    original_sources = []
    for source in source_rows:
        material = db.get(Material, source.material_id)
        if (
            not material
            or material.child_id != unit.child_id
            or not material.confirmed
            or material.revision != source.revision
        ):
            raise ProviderError("Der bestätigte Stoff wurde geändert oder gelöscht. Bitte zuerst gemeinsam prüfen.")
        original_sources.append(material)
        from .source_lineage import learning_source

        safe = learning_source(db, material)
        materials.append(
            {
                "id": material.id,
                "revision": material.revision,
                "subject": material.subject,
                "topic": material.topic,
                "content": safe["content"],
                "source_policy": policy(safe),
                "uncertainties": material.uncertainties,
            }
        )
    try:
        project(db, original_sources)
    except UnusableSources as error:
        raise ProviderError(str(error)) from None
    assignment = db.get(Assignment, unit.assignment_id) if unit.assignment_id else None
    if assignment:
        from .material_tasks import homework_note_supported

        if not homework_note_supported(db, assignment):
            raise ProviderError("Die Hausaufgabe stammt aus einer ungeklärten Quellenstelle. Bitte die Originalseite und den Auftrag gemeinsam prüfen.")
    if assignment and unit.goal_revision is not None and assignment.revision != unit.goal_revision:
        raise ProviderError(
            "Der verbindliche Elternauftrag wurde geändert. Bitte zuerst den aktuellen Lernplan gemeinsam prüfen."
        )
    if not materials and not assignment:
        raise ProviderError("Der bestätigte Stoff oder Elternauftrag ist nicht mehr verfügbar.")
    if sum(len(m["content"]) for m in materials) > 60_000:
        raise ProviderError("Die Quellen sind für eine gemeinsame Lernbegleitung zu umfangreich.")
    goal = (
        {
            "subject": assignment.subject,
            "topic": assignment.topic,
            "note": assignment.note,
            "revision": assignment.revision,
        }
        if assignment
        else None
    )
    completed_questions = observations(db, unit)
    homework_practice = (len(materials) == 1 and bool(unit.questions)
                         and db.get(Material, materials[0]["id"]).purpose == "homework")
    learning_goals = goals_for(db, unit)
    texts = [material["content"] for material in materials]
    if goal:
        texts.extend(str(value) for key, value in goal.items() if key != "revision")
    if any(not exact_quote(item["source_excerpt"], texts) for item in learning_goals):
        raise ProviderError("Ein gespeichertes Lernziel beruht auf einer inzwischen ungeklärten Quellenstelle. Die ursprünglichen Antworten bleiben erhalten; bitte zuerst die Quelle prüfen.")
    if not learning_goals:
        candidates = source_goals(materials, unit.subject, unit.topic)
        # Complete the audited mixed fraction/triangle catalogue only when the
        # general area rule is literally present. Never attach a fraction goal
        # to a geometry question merely because it shares the same unit.
        if unit.subject.casefold() in ("mathematik", "mathe") and len(candidates) < 4:
            for material in materials:
                text = material["content"]
                match = re.search(r"(?i)(?:A|fläche)\s*=\s*(?:g\s*[*·×]\s*h|h\s*[*·×]\s*g)\s*/\s*2", text)
                if match and "dreieck" in text.casefold():
                    start = max(0, text.rfind("\n", 0, match.start()) + 1)
                    if re.search(r"nicht|falsch|fehler", text[start:match.start()], re.I):
                        continue
                    candidates.append({"id":f"g{len(candidates)+1}", "label":"Fläche eines Dreiecks berechnen", "source_excerpt":text[start:start+350]})
                    break
        candidate_ids = {goal["id"] for goal in candidates}
        if homework_practice and all(question.get("learning_goal_id") for question in unit.questions):
            assigned = {question["learning_goal_id"] for question in unit.questions}
            if assigned <= candidate_ids and all(
                fraction_task_goal(question["prompt"], candidates) == question["learning_goal_id"]
                for question in unit.questions
            ):
                # First homework checks may test only a prerequisite. Keep
                # their verified IDs; do not prescribe an untested broad topic.
                candidates = [goal for goal in candidates if goal["id"] in assigned]
                candidate_ids = assigned
        # A fraction-only catalogue must never prescribe the entire mixed
        # fraction/geometry round. Let the same reserved review propose quoted
        # goals for the complete source instead; stored catalogues remain binding.
        prior_checks = _verified_prior_checks(db, unit)
        source_questions = [(observation, question) for observation, question in
                            zip(completed_questions, unit.questions, strict=True)
                            if question["id"] not in prior_checks]
        if candidates and source_questions and all(
            fraction_task_goal(question["prompt"], candidates) in candidate_ids
            for _, question in source_questions
        ):
            learning_goals = candidates
            # Assignment is based on the confirmed rule and the stored prompt,
            # restored by question ID in the adapter; no model-selected IDs.
            for observation, question in source_questions:
                if observation["learning_goal_id"] is None:
                    observation["learning_goal_id"] = fraction_task_goal(question["prompt"], candidates)
    snapshot = {
        "materials": materials,
        "goal": goal,
        "preferences": child.preferences,
        "questions": unit.questions,
        "observations": completed_questions,
        "learning_goals": learning_goals,
    }
    if homework_practice:
        snapshot["homework_original_prompts"] = [materials[0]["content"]]
    signature = hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    _, chain = root_and_units(db, unit)
    payload = {
        "grade": child.grade,
        "required_subject": unit.subject,
        "required_topic": unit.topic,
        "materials": [{k: m[k] for k in ("subject", "topic", "content", "uncertainties", "source_policy")} for m in materials],
        "goal": goal,
        "completed_questions": completed_questions,
        "previous_prompts": [q["prompt"] for previous in chain for q in previous.questions][-80:],
        "learning_goals": snapshot["learning_goals"],
    }
    if homework_practice:
        # Provider context only: the persisted coach job retains its existing
        # authority/session checks and never becomes a generic homework job.
        payload.update(homework_practice=True, homework_original_prompts=snapshot["homework_original_prompts"])
    return signature, payload, [{"id": m["id"], "revision": m["revision"]} for m in materials]


def support_check_context(db, unit):
    """Read the same source-bound prerequisites for capability and enqueue.

    A saved explanation alone cannot supply a missing learning-goal catalogue.
    This never creates goals, changes learning data or reserves a model call.
    """
    result = context(db, unit)
    if not result[1]["learning_goals"]:
        if unit.round_kind == "vocabulary":
            raise ProviderError(
                "Für diese Wortschatzrunde gibt es keine zusätzliche Lernprobe. "
                "Kehre zur offenen Aufgabe zurück und übe dort weiter."
            )
        raise ProviderError(
            "Beende zuerst deine gespeicherte Runde. Ihr Rückblick legt die nächste passende Lernprobe fest."
        )
    return result


def report_projection(db, unit, stored):
    """Every screen uses saved verdicts; model prose cannot claim bookkeeping."""
    if not stored:
        return stored
    report = copy.deepcopy(stored)
    def factual_prose(value):
        sentences = re.split(r"(?<=[.!?])\s+", value)
        return " ".join(s for s in sentences if not re.search(
            r"gespeichert|verbucht|bewertet|mit\s+hilfe|selbstständig|alleine?\s+gelöst|hinweis\w*\s+(?:genutzt|verwendet)", s, re.I))

    for field in ("strengths", "practice_focus"):
        if isinstance(report.get(field), list):
            report[field] = [text for value in report[field] if (text := factual_prose(value))]
    if isinstance(report.get("explanation"), str):
        report["explanation"] = factual_prose(report["explanation"])
    items = {q["question_id"]: q for q in observations(db, unit)}
    independent = supported = incorrect = uncertain = independence_uncertain = reflections = 0
    for q in items.values():
        attempts = q["attempts"]
        if not attempts:
            continue
        if open_contribution(q):
            reflections += 1
        elif q["deterministic_outcome"] == "correct":
            if uncertain_independence(q):
                independence_uncertain += 1
            elif len(attempts) == 1 and not attempts[-1]["assisted"]:
                independent += 1
            else:
                supported += 1
        elif q["deterministic_outcome"] == "incorrect":
            incorrect += 1
        else:
            uncertain += 1
    contribution_text = "1 eigener Beitrag" if reflections == 1 else f"{reflections} eigene Beiträge"
    report["summary"] = (f"{independent} beim ersten Versuch selbstständig richtig, "
                         f"{supported} mit Unterstützung oder erneut richtig, {incorrect} weiter üben, "
                         f"{uncertain} Bewertungen offen, {independence_uncertain} richtig mit offenem Selbstständigkeitsnachweis. "
                         f"{contribution_text} ohne Leistungsbewertung. "
                         "Eine offene Prüfung ist kein nachgewiesener Fehler.")
    for review in report.get("question_reviews", []):
        observed = items.get(review["question_id"])
        if observed is None:
            continue
        if open_contribution(observed):
            review["saved_outcome"] = "uncertain"
            review["outcome"] = "uncertain"
            review["assessment_kind"] = "reflection"
            review["hints_used"] = observed["hints_used"]
            review["feedback"] = "Dein eigener Beitrag ist gespeichert und wird nicht als richtig oder falsch bewertet."
            continue
        known = observed["deterministic_outcome"]
        review["saved_outcome"] = known
        review["hints_used"] = observed["hints_used"]
        if known != "uncertain":
            if review.get("outcome") != known:
                review["feedback"] = observed["task_explanation"]
            review["outcome"], review["assessment_kind"] = known, "fixed_result"
        # Keep explanations, but discard model-generated claims about state,
        # help or persistence. These are supplied from our own saved events.
        prose = factual_prose(review.get("feedback", ""))
        label = {"correct": "Gespeichert: richtig.", "incorrect": "Gespeichert: noch nicht richtig.",
                 "uncertain": "Die Prüfung ist offen; eine KI-Einschätzung ändert sie nicht."}[known]
        support = f" {observed['hints_used']} Hinweise aufgerufen." if observed["hints_used"] else " Kein Aufgabenhinweis aufgerufen."
        review["feedback"] = label + support + (" " + prose if prose else "")
    return report


def practice_attempt_count(db, unit):
    """Read-only count of this unit's existing preparation attempts, not reviews."""
    return db.scalar(select(func.count()).select_from(Job).where(
        Job.child_id == unit.child_id,
        Job.kind == "coach_practice",
        Job.payload["unit_id"].as_string() == unit.id,
    )) or 0


def view(db, unit):
    from .subject_content import open_learning_unit

    if open_learning_unit(unit):
        return {"status":"local", "local_only":True, "can_retry":False,
                "reason":"Eigene Gedanken oder Beschreibungen sind gespeichert. Daraus wird keine gemessene Fähigkeit abgeleitet."}
    item = db.get(UnitCoaching, unit.id)
    if not item:
        return None
    status, reason = item.status, item.reason
    job = db.get(Job, item.job_id) if item.job_id else None
    if status == "pending" and job and job.status == "failed":
        status, reason = "failed", job.error
    elif status == "pending" and not job:
        status, reason = (
            "failed",
            "Die frühere Verarbeitung ist nicht mehr verfügbar. Deine Antworten bleiben gespeichert.",
        )
    decision = item.decision
    if status == "ready" and decision == "parent_help":
        _, units = root_and_units(db, unit)
        if not persistent_errors(db, units):
            decision = "check" if independently_correct(db, unit) else "repair"
            reason = "Die App bietet zunächst eine passende Erklärung und einen weiteren Lernschritt. Eine offene Bewertung ist kein nachgewiesener Fehler."
    practice_job = db.scalar(
        select(Job)
        .where(
            Job.child_id == unit.child_id,
            Job.kind == "coach_practice",
            Job.payload["unit_id"].as_string() == unit.id,
        )
        .order_by(Job.payload["practice_number"].as_integer().desc().nullslast(), Job.created.desc(), Job.id.desc())
        .limit(1)
    )
    plan_counts = {}
    if practice_job and practice_job.status in ("queued", "running", "completed"):
        saved_plan = (practice_job.payload or {}).get("practice_plan")
        if isinstance(saved_plan, dict):
            requested = saved_plan.get("requested_count")
            effective = saved_plan.get("effective_count")
            # Reveal only counts from the own bound job, not its authority,
            # source, learner goal, or plan fingerprint.
            if (type(requested) is int and 3 <= requested <= 5 and type(effective) is int
                    and ((saved_plan.get("version") == 2 and effective == requested)
                         or (settings.extended_fraction_practice_enabled
                             and saved_plan.get("version") == 1 and effective == 2))):
                if practice_job.status == "completed":
                    saved_questions = None
                    if (item.next_unit_id and isinstance(practice_job.result, dict)
                            and practice_job.result.get("unit_id") == item.next_unit_id):
                        saved_questions = db.scalar(select(LearningUnit.questions).where(
                            LearningUnit.id == item.next_unit_id, LearningUnit.child_id == unit.child_id,
                            LearningUnit.followup_of == unit.id))
                    counts_match = isinstance(saved_questions, list) and len(saved_questions) == effective
                else:
                    # An in-flight job must not label a different, existing round.
                    counts_match = item.next_unit_id is None
                if counts_match:
                    plan_counts = {"practice_requested_count": requested, "practice_question_count": effective}
                    if practice_job.status == "completed":
                        plan_counts["practice_ready_question_count"] = effective
    # Only preparation state/attempt availability; ordinary source, access and
    # quota checks remain authoritative at the explicit request endpoint.
    practice_can_retry = (
        unit.status == "completed" and status == "ready"
        and bool((item.report or {}).get("practice_deferred")) and not item.next_unit_id
        and decision in ("repair", "check")
        and (not practice_job or practice_job.status not in ("queued", "running"))
        and practice_attempt_count(db, unit) < MAX_PRACTICE_REQUESTS
    )
    return {
        "status": status,
        "decision": decision,
        "reason": reason,
        "report": report_projection(db, unit, item.report),
        "next_unit_id": item.next_unit_id,
        "next_review": item.next_review,
        "request_count": item.request_count,
        "can_retry": status in ("blocked", "failed") and item.request_count < MAX_REQUESTS,
        "provider": item.provider,
        "model": item.model,
        "practice_deferred": bool((item.report or {}).get("practice_deferred") and not item.next_unit_id),
        "practice_can_retry": practice_can_retry,
        "practice_job_id": practice_job.id if practice_job else None,
        "practice_status": practice_job.status if practice_job else None,
        **plan_counts,
        "practice_error": practice_job.error if practice_job else None,
        "practice_error_code": (
            "visual_unavailable"
            if practice_job and practice_job.status == "failed" and practice_job.error_code == "visual_unavailable"
            else None
        ),
        "assessment_notice": "KI-Einschätzungen ergänzen die feste Prüfung. Unklare Antworten zählen dadurch nicht automatisch als selbstständig richtig gelöst.",
    }


def normalized_prompt(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split()).rstrip(".?!")


def fraction_task_signature(prompt):
    lower = unicodedata.normalize("NFKC", prompt).casefold()
    parts = re.findall(r"\b(\d{1,4})\s*/\s*([1-9]\d{0,3})\b", lower)
    if not parts:
        return None
    if len(parts) == 2 and "+" in lower:
        return "add", tuple(sorted(parts))
    # Read the requested operation before supporting instructions. In
    # particular, "Erweitere ... Kürze das Ergebnis nicht" is expansion.
    operation = re.search(r"\b(?:kürz\w*|gekürz\w*|einfachste form|erweit\w*)", lower)
    if operation:
        if operation[0].startswith("erweit"):
            factor = re.search(r"mit\s+(?:(?:dem\s+)?faktor\s+)?([1-9]\d{0,3})\b", lower)
            return ("expand", parts[0], factor[1]) if factor else None
        return "reduce", parts[0]
    if len(parts) == 2 and re.search(r"\b(?:vergleich\w*|grösser|groesser|kleiner)\b", lower):
        return "compare", tuple(sorted(parts))
    if "zähler" in lower or "nenner" in lower:
        return "component", "zähler" if "zähler" in lower else "nenner", parts[0]
    return None


def fraction_task_goal(prompt, goals):
    from .subject_content import legacy_presentation

    geometry = next((g["id"] for g in goals if g["label"] == "Fläche eines Dreiecks berechnen"), None)
    if geometry and re.search(r"fläch", prompt, re.I) and legacy_presentation({"prompt":prompt}):
        return geometry
    if re.search(r"dieselbe Menge|gleichwertig", prompt, re.I):
        return next((g["id"] for g in goals if g["label"] == "Gleichwertige Brüche erkennen"), None)
    labels = ("Zähler und Nenner benennen", "Brüche addieren", "Brüche kürzen", "Brüche erweitern", "Brüche vergleichen")
    known = {g["label"]: g["id"] for g in goals if g["label"] in labels}
    if not known:
        return None
    lower = prompt.casefold()
    label = None
    signature = fraction_task_signature(prompt)
    if signature:
        label = labels[{"component": 0, "add": 1, "reduce": 2, "expand": 3, "compare": 4}[signature[0]]]
    elif "kürz" in lower or "einfachste form" in lower:
        label = labels[2]
    elif "erweit" in lower:
        label = labels[3]
    elif re.search(r"\d+\s*/\s*\d+\s*\+\s*\d+\s*/\s*\d+", lower) or "addier" in lower:
        label = labels[1]
    elif any(word in lower for word in ("zähler", "nenner", "bruchstrich", "begriffe")):
        label = labels[0]
    return known.get(label, "outside_confirmed_goals") if label else None


def conflicting_fraction_goal(prompt, label):
    """Identify explicit prerequisite questions assigned to operation goals.

    A reference to numerator and denominator inside an addition rule does not
    make a prerequisite question evidence of adding. Leave ambiguous prompts
    alone; never rewrite a previously stored question or its goal.
    """
    question = unicodedata.normalize("NFKC", prompt).casefold()
    goal = unicodedata.normalize("NFKC", label).casefold()
    prerequisite = (
        bool(re.search(r"welche zahl ist (?:der|die) (?:zähler|nenner)", question))
        or bool(re.search(r"welchen bruch beschreibt das", question) and "teile" in question)
    )
    operation_question = bool(re.search(r"addier|subtrahier|erweit|kürz|\d\s*/\s*\d\s*[+−-]\s*\d\s*/", question))
    operation_goal = bool(re.search(r"addier|subtrahier|erweit|kürz|vergleich", goal))
    return prerequisite and not operation_question and operation_goal


def validate_new_round(db, previous_unit, data, *, desired_ids=None):
    if (
        data["subject"].casefold() != previous_unit.subject.casefold()
        or data["topic"].casefold() != previous_unit.topic.casefold()
    ):
        raise ProviderError("Die neue Lernprobe weicht vom bestätigten Lernziel ab.")
    _, chain = root_and_units(db, previous_unit)
    previous = {normalized_prompt(q["prompt"]) for old in chain for q in old.questions}
    previous_arithmetic = {fraction_task_signature(q["prompt"]) for old in chain for q in old.questions} - {None}
    if any(
        normalized_prompt(q["prompt"]) in previous or fraction_task_signature(q["prompt"]) in previous_arithmetic
        for q in data["questions"]
    ):
        raise ProviderError(
            "Die neue Runde wiederholt eine bereits gestellte Aufgabe. Keine zusätzliche Lernprobe wurde behauptet."
        )
    goals = goals_for(db, previous_unit)
    if goals:
        desired = set(desired_ids if desired_ids is not None else focus_ids(db, previous_unit, "check"))
        if {q.get("learning_goal_id") for q in data["questions"]} != desired:
            raise ProviderError("Die neue Runde deckt die angeforderten Lernziele nicht ab.")
        for question in data["questions"]:
            goal_id = fraction_task_goal(question["prompt"], goals)
            if goal_id and goal_id != question.get("learning_goal_id"):
                raise ProviderError(
                    "Eine Bruchaufgabe ist dem falschen oder einem nicht bestätigten Lernziel zugeordnet."
                )
            chosen = next((g for g in goals if g["id"] == question.get("learning_goal_id")), None)
            if chosen and conflicting_fraction_goal(question["prompt"], chosen["label"]):
                raise ProviderError("Eine Grundlagenfrage passt nicht zum zugeordneten Rechenziel.")


def save_report(
    db, unit, item, data, sources, *, synthetic=False, defer_practice=False, practice_identity=None, record_review=True,
    extended_practice=None,
):
    from .learning import record

    # A saved review can contain server-cleared prerequisite mappings when it
    # is loaded again for an explicitly requested follow-up exercise.
    data = s.StoredCoachingOutput.model_validate(data).model_dump()
    goals = data["learning_goals"]
    old_goals = goals_for(db, unit)
    prescribed_goals = context(db, unit)[1]["learning_goals"]
    by_goal = {g["id"]: g for g in goals}
    if len(by_goal) != len(goals) or len({normalized_prompt(g["label"]) for g in goals}) != len(goals):
        raise ProviderError("Die Lernziele der KI-Auswertung sind nicht eindeutig.")
    if prescribed_goals:
        if by_goal != {g["id"]: g for g in prescribed_goals}:
            raise ProviderError("Die KI hat gespeicherte Lernziele verändert. Die Ausgabe wurde verworfen.")
        data["learning_goals"] = prescribed_goals
    else:
        source_payload = context(db, unit)[1]
        texts = [m["content"] for m in source_payload["materials"]]
        if source_payload["goal"]:
            texts.extend(str(v) for k, v in source_payload["goal"].items() if k != "revision")
        from .learning_sources import exact_quote

        if any(not exact_quote(goal["source_excerpt"], texts) for goal in goals):
            raise ProviderError("Ein vorgeschlagenes Lernziel hat keinen wörtlichen Beleg im bestätigten Stoff.")
        if any(re.search(r"\b(?:verstehen|lernen|beherrschen|wissen)\s*$", goal["label"], re.I) for goal in goals):
            raise ProviderError("Ein Lernziel ist zu allgemein. Benötigt wird eine konkret prüfbare Fähigkeit.")
    observations_by_id = {q["question_id"]: q for q in observations(db, unit)}
    prior_checks = _verified_prior_checks(db, unit)
    reviews = data["question_reviews"]
    if len(reviews) != len(observations_by_id) or {r["question_id"] for r in reviews} != set(observations_by_id):
        raise ProviderError("Die KI-Rückmeldung ist nicht vollständig den beantworteten Aufgaben zugeordnet.")
    for review in reviews:
        original = observations_by_id[review["question_id"]]
        assigned_goal = original["learning_goal_id"]
        # A separately checked prerequisite is not evidence of the selected
        # subject goal. It may still receive feedback, but no model-selected
        # target may turn it into an operation mastery observation.
        verified_prior_check = review["question_id"] in prior_checks
        if verified_prior_check and assigned_goal is None:
            review["learning_goal_id"] = None
        if assigned_goal is not None:
            # These assignments were checked when the questions were created.
            # Keep them authoritative even for legacy/mixed provider schemas.
            if assigned_goal not in by_goal:
                raise ProviderError("Eine gespeicherte Aufgabe verweist auf ein unbekanntes Lernziel.")
            review["learning_goal_id"] = assigned_goal
        if review["learning_goal_id"] is None and verified_prior_check and assigned_goal is None:
            pass
        elif review["learning_goal_id"] not in by_goal:
            raise ProviderError("Die Aufgabenrückmeldung verweist auf ein unbekanntes Lernziel.")
        if (review["learning_goal_id"] is not None and assigned_goal is None
                and conflicting_fraction_goal(original["prompt"], by_goal[review["learning_goal_id"]]["label"])):
            raise ProviderError("Die Grundlagenfrage wurde einem unpassenden Rechenziel zugeordnet. Die Antworten bleiben erhalten.")
        goal_id = (fraction_task_goal(original["prompt"], goals)
                   if assigned_goal is None and not verified_prior_check else None)
        if goal_id and goal_id != review["learning_goal_id"]:
            raise ProviderError("Die Aufgabenrückmeldung passt nicht zum erkennbaren Lernziel.")
        if open_contribution(original):
            # A provider opinion cannot turn a personal/creative contribution
            # into a graded result, including in an otherwise mixed unit.
            review["outcome"] = "uncertain"
            review["assessment_kind"] = "reflection"
            review["feedback"] = "Dein eigener Beitrag ist gespeichert und wird nicht als richtig oder falsch bewertet."
            continue
        known = observations_by_id[review["question_id"]]["deterministic_outcome"]
        if known != "uncertain" and known != review["outcome"]:
            raise ProviderError(
                "Die KI-Rückmeldung widerspricht einer fest prüfbaren Antwort. Sie wurde nicht übernommen."
            )
        review["assessment_kind"] = "ai_opinion" if known == "uncertain" and not synthetic else "fixed_result"
        # A report about an old answer must not substitute numbers from a new
        # exercise. New worked examples belong in the separate explanation.
        numbers = set(re.findall(r"\d+", json.dumps(original, ensure_ascii=False)))
        if not set(re.findall(r"\d+", review["feedback"])).issubset(numbers):
            raise ProviderError("Die Rückmeldung nennt Zahlen, die nicht zur gespeicherten Aufgabe gehören.")
    next_unit = data.pop("next_unit")
    if extended_practice is not None:
        # Only the later exercise worker may pass the privately verified
        # model. Neither automatic reviews nor clients gain the wider shape.
        if (record_review or synthetic or defer_practice or not practice_identity or next_unit is not None
                or not isinstance(extended_practice, s.ExtendedFractionPracticeUnitOutput)):
            raise ProviderError("Die längere Anschlussrunde ist nicht für diesen gespeicherten Rückblick freigegeben.")
        next_unit = extended_practice.model_dump(mode="json")
    deferred = defer_practice and next_unit is None and item.decision in ("repair", "check")
    wants_next = item.decision in ("repair", "check") and not deferred
    if wants_next != bool(next_unit):
        raise ProviderError("Die Anschlussübungen passen nicht zur gespeicherten Lernplanung.")
    if next_unit:
        if (
            next_unit["subject"].casefold() != unit.subject.casefold()
            or next_unit["topic"].casefold() != unit.topic.casefold()
        ):
            raise ProviderError("Die Anschlussübung weicht vom bestätigten Lernziel ab.")
        if extended_practice is None and len(next_unit["questions"]) != 2:
            raise ProviderError("Die Anschlussrunde benötigt genau zwei kurze Aufgaben.")
        root, _ = root_and_units(db, unit)
        desired = focus_ids(db, unit, item.decision) if old_goals else None
        validate_new_round(db, unit, next_unit, desired_ids=desired)
        selected = {q.get("learning_goal_id") for q in next_unit["questions"]}
        if not selected.issubset(by_goal):
            raise ProviderError("Die Anschlussübungen verwenden unbekannte Lernziele.")
        for question in next_unit["questions"]:
            goal_id = fraction_task_goal(question["prompt"], goals)
            if goal_id and goal_id != question.get("learning_goal_id"):
                raise ProviderError("Die Anschlussaufgabe passt nicht zum erkennbaren Lernziel.")
        if not old_goals and item.decision == "repair":
            weak = {
                r["learning_goal_id"]
                for r in reviews
                if r["learning_goal_id"] is not None and not open_contribution(observations_by_id[r["question_id"]]) and (
                    observations_by_id[r["question_id"]]["deterministic_outcome"] != "correct"
                    or observations_by_id[r["question_id"]]["hints_used"]
                    or any(a["assisted"] for a in observations_by_id[r["question_id"]]["attempts"]))
            }
            if not set(sorted(weak)[:2]).issubset(selected):
                raise ProviderError("Die Anschlussübungen greifen die beobachteten Schwierigkeiten nicht auf.")
        followup = LearningUnit(
            child_id=unit.child_id,
            learning_root_id=root.id,
            followup_of=unit.id,
            round_kind=item.decision,
            material_id=unit.material_id,
            assignment_id=unit.assignment_id,
            goal_revision=unit.goal_revision,
            subject=unit.subject,
            topic=unit.topic,
            explanation=next_unit["explanation"],
            questions=next_unit["questions"],
            estimated_minutes=5,
            introduction_seen=item.decision == "check",
            synthetic=unit.synthetic,
            provider=practice_identity[0] if practice_identity else item.provider,
            model=practice_identity[1] if practice_identity else item.model,
        )
        db.add(followup)
        db.flush()
        for source in sources:
            db.add(UnitSource(unit_id=followup.id, material_id=source["id"], revision=source["revision"]))
        item.next_unit_id = followup.id
    values = list(observations_by_id.values())
    graded = [q for q in values if not open_contribution(q)]
    independent = [
        q
        for q in graded
        if len(q["attempts"]) == 1
        and q["deterministic_outcome"] == "correct"
        and not q["attempts"][0]["assisted"]
        and not uncertain_independence(q)
        and not q["hints_used"]
    ]
    possible_exposure = [q for q in graded if q["deterministic_outcome"] == "correct" and uncertain_independence(q)]
    supported = [q for q in graded if q["deterministic_outcome"] == "correct" and q not in independent and q not in possible_exposure]
    unresolved = [q for q in graded if q["deterministic_outcome"] != "correct" or q in possible_exposure]
    data.update(
        practice_deferred=deferred,
        source_revisions=sources,
        summary=f"{len(graded)} Wissensaufgaben bearbeitet: {len(independent)} beim ersten Versuch ohne zusätzliche Hilfe richtig, {len(supported)} mit Unterstützung gelöst, {len(unresolved)} brauchen Übung oder eine weitere Prüfung. "
                + ("1 eigener Beitrag bleibt" if len(values) - len(graded) == 1 else f"{len(values) - len(graded)} eigene Beiträge bleiben") + " ohne Leistungsbewertung.",
        strengths=[
            q["prompt"][:250] + " · beim ersten Versuch ohne zusätzliche Hilfe richtig" for q in independent[:3]
        ],
        practice_focus=[q["prompt"][:300] for q in graded if q not in independent][:3],
    )
    item.report = data
    item.status = "ready"
    if record_review:
        record(
            db,
            unit.child_id,
            "coach_support" if item.decision == "parent_help" else "coach_review",
            {"decision": item.decision},
            unit.id,
        )
    elif item.next_unit_id:
        record(db, unit.child_id, "unit_created", {"subject": unit.subject, "topic": unit.topic}, item.next_unit_id)


def synthetic_report(db, unit, action):
    from .synthetic import sample_unit

    _, chain = root_and_units(db, unit)
    goals = goals_for(db, unit) or context(db, unit)[1]["learning_goals"]
    if not goals:
        material = db.get(Material, unit.material_id) if unit.material_id else None
        goals = [
            {
                "id": "g1",
                "label": "Brüche an neuen Beispielen anwenden",
                "source_excerpt": material.content[:200] if material else unit.topic,
            }
        ]

    def goal_for_question(question):
        if question.get("learning_goal_id"):
            return question["learning_goal_id"]
        lower = question["prompt"].casefold()
        key = (
            "erweit"
            if "erweit" in lower
            else "kürz"
            if "kürz" in lower
            else "addier"
            if "+" in lower or "addier" in lower
            else "zähler"
        )
        return next((g["id"] for g in goals if key in g["label"].casefold()), goals[0]["id"])

    desired = focus_ids(db, unit, action)
    if action == "repair":
        old = {q["id"]: q for q in unit.questions}
        weak = {
            goal_for_question(old[q["question_id"]])
            for q in observations(db, unit)
            if not open_contribution(q) and (
                q["deterministic_outcome"] != "correct" or q["hints_used"] or any(a["assisted"] for a in q["attempts"]))
        }
        desired = sorted(weak)[:2] or desired
    selected_goals = [g for g in goals if g["id"] in desired] or goals[:2]
    next_unit = None
    if action in ("repair", "check"):
        # Explicitly fixed demo tasks. No fabricated provider response.
        next_unit = sample_unit(len(chain))
        denominator = 10 + len(chain) * 2
        for index, q in enumerate(next_unit["questions"][:2]):
            selected_goal = selected_goals[index % len(selected_goals)]
            q.update(
                id=f"practice{index}",
                type="short",
                prompt=f"Rechne aus: {index + 1}/{denominator} + 2/{denominator} = ?",
                options=[],
                answer=f"{index + 3}/{denominator}",
                accepted=[],
                hints=["Addiere die Zähler. Der Nenner bleibt gleich."],
                explanation=f"Das Ergebnis ist {index + 3}/{denominator}.",
                learning_goal_id=selected_goal["id"],
            )
            if "Zähler" in selected_goal["label"]:
                q.update(
                    prompt=f"Welcher Zähler steht in dem Bruch {index + 1}/{denominator}?",
                    answer=str(index + 1),
                    hints=["Der Zähler steht oben."],
                    explanation=f"Der Zähler ist {index + 1}.",
                )
            elif "kürzen" in selected_goal["label"]:
                from fractions import Fraction

                reduced = Fraction(index + 1, denominator)
                q.update(
                    prompt=f"Kürze {2 * (index + 1)}/{2 * denominator} vollständig.",
                    answer=f"{reduced.numerator}/{reduced.denominator}",
                    hints=["Teile beide Zahlen durch den größten gemeinsamen Teiler."],
                    explanation=f"Der vollständig gekürzte Bruch ist {reduced.numerator}/{reduced.denominator}.",
                )
            elif "erweitern" in selected_goal["label"]:
                q.update(
                    prompt=f"Erweitere den Bruch {index + 1}/{denominator} mit dem Faktor 2.",
                    answer=f"{2 * (index + 1)}/{2 * denominator}",
                    hints=["Multipliziere beide Zahlen mit 2."],
                    explanation=f"Der erweiterte Bruch ist {2 * (index + 1)}/{2 * denominator}.",
                )
        next_unit["questions"] = next_unit["questions"][:2]
        next_unit.update(subject=unit.subject, topic=unit.topic)
    return {
        "learning_goals": goals,
        "explanation": "Hinweise sind erlaubt. Mit einer neuen Aufgabe und späteren Wiederholungen kannst du weiter üben.",
        "question_reviews": [
            {
                "question_id": q["question_id"],
                "learning_goal_id": goal_for_question(
                    next(question for question in unit.questions if question["id"] == q["question_id"])
                ),
                "outcome": q["deterministic_outcome"],
                "feedback": q["task_explanation"],
            }
            for q in observations(db, unit)
        ],
        "next_unit": next_unit,
    }


def schedule(unit_id, *, automatic=False):
    """Never roll back a saved child answer when AI/quota/network is unavailable."""
    try:
        with DB.begin() as db:
            unit = db.get(LearningUnit, unit_id)
            if not unit or unit.status != "completed":
                raise HTTPException(409, "Bitte die Einheit zuerst abschließen.")
            from .subject_content import open_learning_unit

            if open_learning_unit(unit):
                return view(db, unit)
            if unit.round_kind == "vocabulary":
                return {"status": "not_needed", "reason": "Sprachrunden verwenden ihre gespeicherte Sprachbewertung und Wiedervorlage."}
            db.execute(update(Child).where(Child.id == unit.child_id).values(grade=Child.grade))
            item = db.get(UnitCoaching, unit_id)
            if item and (automatic or item.status == "ready" or item.request_count >= MAX_REQUESTS):
                return view(db, unit)
            if item and item.job_id:
                job = db.get(Job, item.job_id)
                if job and job.status in ("queued", "running"):
                    return view(db, unit)
            item = item or UnitCoaching(unit_id=unit.id)
            db.add(item)
            db.flush()
            if unit.assignment_id and unit.goal_revision is None:
                goal = db.get(Assignment, unit.assignment_id)
                if goal:
                    unit.goal_revision = goal.revision
            planned = plan_review(db, unit)
            item.decision, item.reason, item.next_review = (
                planned["next_action"],
                planned["reason"],
                planned["next_review"],
            )
            signature, payload, sources = context(db, unit)
            if unit.synthetic:
                item.provider, item.model = "synthetic", "fixed-coaching-v1"
                save_report(db, unit, item, synthetic_report(db, unit, item.decision), sources, synthetic=True)
                return view(db, unit)
            if db.scalar(select(Job.id).where(Job.child_id == unit.child_id, Job.status.in_(["queued", "running"]))):
                raise HTTPException(
                    409,
                    "Eine Verarbeitung läuft noch. Die Antworten sind gespeichert; du kannst die Begleitung danach anfordern.",
                )
            child = db.get(Child, unit.child_id)
            config = config_for_function(db.get(ProviderConfig, 1), "coach")
            item.provider, item.model = config.provider, config.model
            job = Job(
                id=uid(),
                child_id=unit.child_id,
                kind="coach",
                payload={
                    "unit_id": unit.id,
                    "signature": signature,
                    "next_action": item.decision,
                    "next_review": item.next_review,
                    "reason": item.reason,
                    "defer_practice": True,
                    # Preserve only the already checked source identities and
                    # revisions for the authorized, read-only job trace.
                    "sources": copy.deepcopy(sources),
                },
                idempotency="coach:" + unit.id + ":" + str(item.request_count + 1),
            )
            db.add(job)
            db.flush()
            reserve(db, db.get(Family, child.family_id), child.id, job.id, "coach")
            item.job_id, item.status = job.id, "pending"
            item.request_count += 1
            return view(db, unit)
    except Exception as error:
        reason = (
            str(error.detail)
            if isinstance(error, HTTPException)
            else str(error)
            if isinstance(error, ProviderError)
            else "Die Lernbegleitung konnte nicht vorbereitet werden. Deine Antworten bleiben gespeichert."
        )
        with DB.begin() as db:
            unit = db.get(LearningUnit, unit_id)
            if not unit:
                return None
            db.execute(update(Child).where(Child.id == unit.child_id).values(grade=Child.grade))
            item = db.get(UnitCoaching, unit_id)
            if item and item.status in ("ready", "pending") and item.job_id:
                return view(db, unit)
            item = item or UnitCoaching(unit_id=unit_id)
            item.status, item.reason = "blocked", reason[:500]
            db.add(item)
            db.flush()
            return view(db, unit)


def process(job_id):
    from .learning_sources import failure_billing

    result = None
    provider_requested = False
    try:
        with DB() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            unit = db.get(LearningUnit, job.payload["unit_id"])
            item = db.get(UnitCoaching, job.payload["unit_id"])
            if (
                not unit
                or unit.child_id != job.child_id
                or unit.status != "completed"
                or not item
                or item.job_id != job.id
            ):
                raise ProviderError("Die beantwortete Einheit ist nicht mehr für diesen Auftrag verfügbar.")
            signature, payload, sources = context(db, unit)
            if signature != job.payload["signature"]:
                raise ProviderError(
                    "Quellen, Antworten oder Elternvorgaben wurden geändert. Bitte die aktuelle Lernbegleitung anfordern."
                )
            config = job_config(db, job, "coach")
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if not usage or (usage.provider, usage.model, usage.config_revision) != (
                config.provider,
                config.model,
                config.revision,
            ):
                raise ProviderError(
                    "Die Anbieter-Konfiguration wurde geändert. Kein anderer Anbieter wurde aufgerufen."
                )
            payload["next_action"] = job.payload["next_action"]
            payload["focus_goal_ids"] = focus_ids(db, unit, payload["next_action"])
            payload["defer_practice"] = bool(job.payload.get("defer_practice"))
            values = {c.name: getattr(config, c.name) for c in ProviderConfig.__table__.columns}
            from .commerce import usage_terms

            child = db.get(Child, job.child_id)
            usage_terms(db, db.get(Family, child.family_id), enforce=True)
            from .catalog_ai import with_catalog_context

            payload = with_catalog_context(db, child, payload)
            from .model_routing import enabled

            if enabled(config):
                from .learning_controller import projection

                session = projection(db, unit)
                payload["controller_context"] = {"strategy_version": session["strategy_version"],
                    "action": session["action"], "observations": session["observations"]}
            db.rollback()
        provider_requested = True
        result = request_provider(ProviderConfig(**values), "coach", payload)
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            unit = db.scalar(select(LearningUnit).where(LearningUnit.id == job.payload["unit_id"]).with_for_update())
            db.execute(update(Child).where(Child.id == job.child_id).values(grade=Child.grade))
            item = db.get(UnitCoaching, unit.id) if unit else None
            if not unit or not item or item.job_id != job.id or context(db, unit)[0] != job.payload["signature"]:
                raise ProviderError(
                    "Der Lernstand oder die Elternplanung wurde während der Auswertung geändert. Die Ausgabe wurde verworfen."
                )
            if plan_review(db, unit)["next_action"] != item.decision:
                raise ProviderError(
                    "Die verfügbare Lernzeit wurde während der Auswertung geändert. Bitte den aktuellen Plan öffnen."
                )
            verify_current_provider(db, unit, values, "coach", job)
            save_report(db, unit, item, result.data, sources, defer_practice=bool(job.payload.get("defer_practice")))
            if result.action_proposal:
                from .learning_controller import accept_proposal

                accept_proposal(db, unit, result.action_proposal, job.id)
            if result.catalog_assignment:
                from .catalog_ai import remember

                remember(db, "unit", unit, result.catalog_assignment)
                if item.next_unit_id and (next_unit := db.get(LearningUnit, item.next_unit_id)):
                    remember(db, "unit", next_unit, result.catalog_assignment)
            job.status, job.finished, job.result = "completed", int(now()), {"unit_id": unit.id}
            settle(db, db.scalar(select(Usage).where(Usage.job_id == job.id)), result)
    except Exception as error:
        reason = (
            str(error)
            if isinstance(error, ProviderError)
            else "Die KI-Auswertung konnte nicht sicher übernommen werden. Antworten und Lernstand bleiben gespeichert."
        )
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if job and job.status == "running":
                from .job_failures import failure_code

                job.status, job.error, job.finished = "failed", reason[:500], int(now())
                job.error_code = failure_code(error)
                item = db.get(UnitCoaching, job.payload["unit_id"])
                if item and item.job_id == job.id:
                    item.status, item.reason = "failed", reason[:500]
                usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
                if usage:
                    settle(db, usage, failure_billing(result, error, provider_requested=provider_requested), failed=True)
        log.warning("coach_failed type=%s", type(error).__name__)


@router.post("/units/{unit_id}/coaching")
def request_coaching(unit_id: str, p=Depends(child_user), db=Depends(get_db)):
    from .learning import get_unit

    unit = get_unit(db, p, unit_id, True)
    if unit.status != "completed":
        raise HTTPException(409, "Bitte die Einheit zuerst abschließen.")
    rate_limit(db, "coach-request:" + p.user.id, 10, 600)
    db.rollback()
    return schedule(unit_id)


def _practice_plan_snapshot(db, unit, child, action):
    from .subject_round_counts import for_subject

    return {
        "version": 1,
        "subject_id": unit.subject_id,
        "preferences_revision": child.preferences_revision,
        "requested_count": for_subject(child, unit.subject_id, None),
        # All existing compilers and answer bindings still require two tasks.
        "effective_count": 2,
        "focus_goal_ids": focus_ids(db, unit, action),
    }


def _verified_practice_focus(db, job, unit, child, action, sources):
    if "practice_plan" not in job.payload:
        # In-flight, unversioned jobs retain the original behavior.
        return focus_ids(db, unit, action)
    snapshot = _practice_plan_snapshot(db, unit, child, action)
    stored = job.payload["practice_plan"]
    if isinstance(stored, dict) and type(stored.get("version")) is int and stored["version"] == 2:
        requested = snapshot["requested_count"]
        digest = stored.get("fingerprint")
        if (type(requested) is not int or not 3 <= requested <= 5
                or not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None):
            raise ProviderError("Der Auftrag für die längere Anschlussrunde ist ungültig.")
        snapshot.update(version=2, effective_count=requested, fingerprint=digest)
    if (
        stored != snapshot
        or job.payload.get("next_action") != action
        or job.payload.get("sources") != sources
    ):
        raise ProviderError(
            "Quellen, Lernziele oder Elternvorgaben wurden seit der Anforderung geändert. "
            "Bitte den aktuellen Rückblick öffnen."
        )
    return snapshot["focus_goal_ids"]


def _extended_practice_context(db, unit, child, action, focus, context_payload, sources):
    from .visual_references import with_visual_context

    material = {"subject": unit.subject, "topic": unit.topic,
                "content": "\n\n".join(row["content"] for row in context_payload["materials"])}
    payload = {**context_payload, "review": True, "practice_kind": action, "focus_goal_ids": focus,
               "material": material}
    return with_visual_context(db, child, payload, [db.get(Material, source["id"]) for source in sources])


@router.post("/units/{unit_id}/practice", status_code=202)
def request_practice(
    unit_id: str,
    idempotency: str = Header(alias="Idempotency-Key", default=""),
    p=Depends(child_user),
    db=Depends(get_db),
):
    from .learning import get_unit, lock_evidence_writer
    from .materials import enqueue

    unit = get_unit(db, p, unit_id, True, True, allow_deferred=True)
    # The current request must still be authorized even when its key points
    # to an earlier job. That job retains its original worker authority.
    lock_evidence_writer(db, p, unit)
    child = db.get(Child, unit.child_id, populate_existing=True)
    if reason := continuation_block(db, unit, child, check_sources=False):
        raise HTTPException(409, reason)
    item = db.get(UnitCoaching, unit.id)
    if not item or item.status != "ready" or not item.report.get("practice_deferred") or item.next_unit_id:
        raise HTTPException(409, "Bitte den aktuellen Rückblick öffnen.")
    try:
        signature, context_payload, sources = context(db, unit)
    except ProviderError as error:
        raise HTTPException(409, str(error)) from None
    payload = {"unit_id": unit.id, "signature": signature, "next_action": item.decision}
    previous = db.scalar(select(Job).where(Job.idempotency == p.user.id + ":" + idempotency)) if idempotency else None
    if previous:
        payload["practice_number"] = previous.payload.get("practice_number", 1)
        # Replay retains its original authority, including an absent legacy
        # binding. A fresh session may observe this job, never reauthorize it.
        for key in ("session_id", "family_id", "sources", "practice_plan"):
            if key in previous.payload:
                payload[key] = previous.payload[key]
        return enqueue(db, p, db.get(Child, unit.child_id), "coach_practice", payload, idempotency)
    if plan_review(db, unit)["next_action"] not in ("repair", "check"):
        raise HTTPException(
            409, "Bitte schau in deinen Rückblick. Eine spätere Wiederholung oder Elternhilfe ist dran."
        )
    attempts = practice_attempt_count(db, unit)
    if attempts >= MAX_PRACTICE_REQUESTS:
        raise HTTPException(409, PRACTICE_LIMIT_MESSAGE)
    payload["practice_number"] = attempts + 1
    payload["sources"] = sources
    payload["practice_plan"] = _practice_plan_snapshot(db, unit, child, item.decision)
    payload.update(session_id=p.session.id, family_id=child.family_id)
    snapshot = payload["practice_plan"]
    count = snapshot["requested_count"]
    if not (settings.extended_fraction_practice_enabled and unit.subject == "Mathematik"
            and type(count) is int and 3 <= count <= 5 and sources):
        return enqueue(db, p, child, "coach_practice", payload, idempotency)

    # Decide only against the provider that was actually reserved. Commit the
    # reservation and extended plan together under the same child lock.
    from .unit_fraction_compositions import extended_binding, extended_fingerprint

    queued = enqueue(db, p, child, "coach_practice", payload, idempotency, commit=False)
    usage = db.scalar(select(Usage).where(Usage.job_id == queued["id"]))
    if usage and usage.provider == "openrouter":
        try:
            candidate_payload = _extended_practice_context(
                db, unit, child, item.decision, snapshot["focus_goal_ids"], context_payload, sources,
            )
            binding = extended_binding(candidate_payload, count=count, current_prompts=_practice_history_prompts(db, unit))
        except ValueError:
            binding = None  # The explicit two-task request remains available.
        if binding:
            job = db.get(Job, queued["id"])
            job.payload = {**job.payload, "practice_plan": {
                **snapshot, "version": 2, "effective_count": count, "fingerprint": extended_fingerprint(binding),
            }}
    db.commit()
    return queued


def _practice_history_prompts(db, unit):
    if unit.school_day_id:
        units = db.scalars(select(LearningUnit).where(LearningUnit.child_id == unit.child_id,
            LearningUnit.school_day_id == unit.school_day_id).order_by(LearningUnit.created, LearningUnit.id))
    else:
        _, units = root_and_units(db, unit)
    return [question["prompt"] for previous in units for question in previous.questions]


def process_practice(job_id):
    """An unavailable generator must never discard an already saved review."""
    from .controller_jobs import authority
    from .learning_sources import failure_billing

    result = None
    provider_requested = False
    try:
        with DB() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            authority(db, job)
            unit = db.get(LearningUnit, job.payload["unit_id"])
            item = db.get(UnitCoaching, unit.id) if unit else None
            if not unit or unit.child_id != job.child_id or not item or item.status != "ready" or item.next_unit_id:
                raise ProviderError("Diese Lernrunde wurde inzwischen verändert.")
            if reason := continuation_block(db, unit, db.get(Child, unit.child_id), check_sources=False):
                raise ProviderError(reason)
            signature, payload, sources = context(db, unit)
            if signature != job.payload["signature"] or plan_review(db, unit)["next_action"] not in ("repair", "check"):
                raise ProviderError(
                    "Die Quellen oder der nächste Lernschritt wurden geändert. Bitte den aktuellen Lernplan öffnen."
                )
            config = job_config(db, job, "unit")
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if not usage or (usage.provider, usage.model, usage.config_revision) != (
                config.provider,
                config.model,
                config.revision,
            ):
                raise ProviderError("Die KI-Einstellungen wurden geändert. Bitte erneut vorbereiten.")
            from .commerce import usage_terms

            child = db.get(Child, unit.child_id)
            usage_terms(db, db.get(Family, child.family_id), enforce=True)
            payload.update(
                review=True,
                practice_kind=item.decision,
                focus_goal_ids=_verified_practice_focus(db, job, unit, child, item.decision, sources),
                material={
                    "subject": unit.subject,
                    "topic": unit.topic,
                    "content": "\n\n".join(m["content"] for m in payload["materials"]),
                },
            )
            from .db import LearningMemory

            memory = db.get(LearningMemory, unit.id)
            proposal = (memory.working or {}).get("model_proposal") if memory else None
            if proposal and proposal.get("status") == "accepted":
                # A validated model suggestion shapes this explicitly requested
                # round; it cannot change goals, canonical answers or the budget.
                payload["controller_next_step"] = {k: proposal[k] for k in
                    ("kind", "learning_goal_id", "expected_result", "on_success", "on_error")}
            complete_history = _practice_history_prompts(db, unit)
            if unit.school_day_id:
                # Existing bounded model context stays bounded; the new compiler
                # receives only compact candidate-pair exclusions from ALL rows.
                payload["previous_prompts"] = complete_history[-120:]
            # Review observations belong in the report, not the new exercise request.
            payload.pop("completed_questions", None)
            from .catalog_ai import with_catalog_context

            payload = with_catalog_context(db, child, payload)
            from .visual_references import with_visual_context

            payload = with_visual_context(db, child, payload, [db.get(Material, source["id"]) for source in sources])
            from .package_decimal_addition import HISTORY, REFERENCE
            from .package_decimal_addition import history as decimal_history

            if any(r.get("id") == REFERENCE for r in (payload.get("visual_context") or {}).get("references", [])):
                payload[HISTORY] = decimal_history(db, child.id)
            from .unit_fraction_compositions import with_practice_history

            payload = with_practice_history(payload, complete_history)
            from .coach_fraction_expansions import with_history as with_expansion_history

            payload = with_expansion_history(payload, complete_history)
            practice_plan = job.payload.get("practice_plan", {})
            count = practice_plan["effective_count"] if practice_plan.get("version") == 2 else None
            if count is not None:
                from .unit_fraction_compositions import extended_binding, extended_fingerprint

                binding = extended_binding(payload, count=count)
                if (not settings.extended_fraction_practice_enabled or config.provider != "openrouter"
                        or binding is None or extended_fingerprint(binding) != practice_plan["fingerprint"]):
                    raise ProviderError("Der bestätigte Plan für die längere Anschlussrunde ist nicht mehr verfügbar.")
            values = {c.name: getattr(config, c.name) for c in ProviderConfig.__table__.columns}
            db.rollback()
        provider_requested = True
        if count is None:
            result = request_provider(ProviderConfig(**values), "unit", payload)
        else:
            result = request_provider(ProviderConfig(**values), "unit", payload, extended_fraction_count=count)
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            db.execute(update(Child).where(Child.id == job.child_id).values(grade=Child.grade))
            db.expire_all()
            # Expiring also refreshes the optimistic Job token. Never adopt a
            # newer interrupted/cancelled state as permission to publish.
            if job.status != "running":
                return
            authority(db, job)
            unit = db.get(LearningUnit, job.payload["unit_id"])
            item = db.get(UnitCoaching, unit.id) if unit else None
            if (
                not unit
                or not item
                or item.status != "ready"
                or item.next_unit_id
                or unit.child_id != job.child_id
                or plan_review(db, unit)["next_action"] not in ("repair", "check")
            ):
                raise ProviderError(
                    "Der Lernplan wurde während der Vorbereitung geändert. Bitte den aktuellen Plan öffnen."
                )
            current_signature, current_payload, current_sources = context(db, unit)
            if current_signature != job.payload["signature"]:
                raise ProviderError(
                    "Der Lernplan wurde während der Vorbereitung geändert. Bitte den aktuellen Plan öffnen."
                )
            child = db.get(Child, unit.child_id)
            if reason := continuation_block(db, unit, child, check_sources=False):
                raise ProviderError(reason)
            if job.payload.get("practice_plan", {}) != practice_plan:
                raise ProviderError("Der Auftrag für die Anschlussrunde wurde geändert.")
            if "practice_plan" in job.payload:
                focus = _verified_practice_focus(db, job, unit, child, item.decision, current_sources)
            data = {key: copy.deepcopy(item.report[key]) for key in s.CoachingOutput.model_fields if key != "next_unit"}
            for review in data["question_reviews"]:
                review.pop("assessment_kind", None)
            data["next_unit"] = result.data
            from .package_decimal_addition import validate_history as validate_decimal_history

            validate_decimal_history(db, unit.child_id, {"units": [result.data]})
            verify_current_provider(db, unit, values, "unit", job)
            from .coach_fraction_expansions import CURRENT_ERROR as EXPANSION_HISTORY_CHANGED
            from .coach_fraction_expansions import validate_practice_history as validate_expansion_history
            from .fraction_practice_plan import CURRENT_ERROR as PRACTICE_HISTORY_CHANGED
            from .unit_fraction_compositions import validate_practice_history

            verified_extended = None
            current_prompts = _practice_history_prompts(db, unit)
            if count is None:
                try:
                    validate_practice_history(payload, result.data, current_prompts)
                    validate_expansion_history(payload, result.data, current_prompts)
                except ValueError as error:
                    if error.args not in ((PRACTICE_HISTORY_CHANGED,), (EXPANSION_HISTORY_CHANGED,)):
                        raise
                    raise ProviderError(error.args[0]) from None
            else:
                from .unit_fraction_compositions import EXTENDED_OUTPUT_ERROR, verify_extended_result

                if not settings.extended_fraction_practice_enabled:
                    raise ProviderError("Die längere Anschlussrunde ist nicht mehr freigegeben.")
                try:
                    current_scope = _extended_practice_context(db, unit, child, item.decision, focus, current_payload,
                                                               current_sources)
                    verified_extended = verify_extended_result(current_scope, result.data, count=count,
                        fingerprint=practice_plan["fingerprint"], current_prompts=current_prompts)
                except ValueError as error:
                    reason = PRACTICE_HISTORY_CHANGED if error.args == (PRACTICE_HISTORY_CHANGED,) else EXTENDED_OUTPUT_ERROR
                    raise ProviderError(reason) from None
                data["next_unit"] = None
            save_report(
                db,
                unit,
                item,
                data,
                sources,
                practice_identity=(values["provider"], values["model"]),
                record_review=False,
                extended_practice=verified_extended,
            )
            if item.next_unit_id:
                from .visual_references import remember as remember_visuals

                remember_visuals(db, db.get(LearningUnit, item.next_unit_id), result.data, payload)
            if result.catalog_assignment and item.next_unit_id:
                from .catalog_ai import remember

                remember(db, "unit", db.get(LearningUnit, item.next_unit_id), result.catalog_assignment)
            job.status, job.finished, job.result = "completed", int(now()), {"unit_id": item.next_unit_id}
            settle(db, db.scalar(select(Usage).where(Usage.job_id == job.id)), result)
    except Exception as error:
        reason = (
            str(error)
            if isinstance(error, ProviderError)
            else "Die neue Übung konnte nicht sicher erstellt werden. Dein Rückblick bleibt gespeichert."
        )
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if job and job.status == "running":
                from .job_failures import failure_code

                job.status, job.error, job.finished = "failed", reason[:500], int(now())
                job.error_code = failure_code(error)
                usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
                if usage:
                    settle(db, usage, failure_billing(result, error, provider_requested=provider_requested), failed=True)
        log.warning("coach_practice_failed type=%s", type(error).__name__)


def verify_current_provider(db, unit, values, function, job):
    from .commerce import usage_terms

    current = job_config(db, job, function)
    if (current.revision, current.provider, current.model) != (values["revision"], values["provider"], values["model"]):
        raise ProviderError("Die KI-Einstellungen wurden während der Vorbereitung geändert.")
    external_allowed(current, db=db)
    family = db.get(Family, db.get(Child, unit.child_id).family_id)
    if family.expires and family.expires < now():
        raise ProviderError("Dieser Zugang ist abgelaufen. Die Antworten bleiben gespeichert.")
    usage_terms(db, family, enforce=True)
