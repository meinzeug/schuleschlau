"""A source-sized course, generated one small, budgeted stage at a time.

The estimate describes planned practice, never mastery or already generated
questions. Existing answers are immutable; missed days do not add workload.
"""

import copy
import hashlib
import json
import logging
import math
import re

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select, update

from . import schemas as s
from .config import settings
from .db import (
    DB,
    Attempt,
    Child,
    Family,
    Job,
    LearningMemory,
    LearningUnit,
    ProviderConfig,
    SchoolDay,
    UnitSource,
    Usage,
    get_db,
    now,
    uid,
)
from .learning import record
from .model_routing import job_config, selection
from .providers import ProviderError, Result, request_provider, reserve, settle, source_excerpt_candidates
from .school_day import get_day, pages, planning_fingerprint
from .security import authenticated, child_user, rate_limit

router = APIRouter(tags=["Lernreise"])
log = logging.getLogger("schulpilot.study_path")
TECHNICAL_REVIEW_MESSAGE = "Die Vorbereitung dieser Etappe muss technisch geprüft werden. Weitere Versuche sind vorerst gesperrt. Deine gespeicherten Runden bleiben verfügbar."
PHASES = (("understand", "Verstehen"), ("detective", "Fehlerdetektiv"), ("apply", "Anwenden"), ("recall", "Erinnern"))
STAGE_ACTIONS = {
    "understand": (
        "Einen bisher ungeprüften Zusammenhang verstehen und die passende Begründung auswählen.",
        "Zwei Angaben aus dem Heft vergleichen und den entscheidenden Unterschied erkennen.",
        "Eine ausdrücklich als falsch markierte Behauptung mit dem bestätigten Wissen richtigstellen.",
    ),
    "detective": (
        "Eine ausdrücklich als falsch markierte Aussage mit einer richtigen Begründung korrigieren.",
        "Zwei Erklärungen vergleichen und den sachlichen Denkfehler finden.",
        "Den passenden Fachbegriff zur Korrektur eines beschriebenen Irrtums nennen.",
    ),
    "apply": (
        "Das bestätigte Wissen auf einen kleinen neuen, ausdrücklich erfundenen Alltagsfall anwenden.",
        "Eine passende Beobachtung oder Folge anhand der bestätigten Regel vorhersagen.",
        "Den passenden Fachbegriff in einer neuen Situation zuordnen.",
    ),
    "recall": (
        "Einen noch nicht geprüften Zusammenhang ohne vorweggenommene Lösung abrufen.",
        "Eine richtige Begründung für eine bestätigte Beobachtung selbst wiedererkennen.",
        "Einen Begriff gezielt aus dem Gedächtnis abrufen, ohne die Antwort in der Frage zu nennen.",
    ),
}


def task_briefs(items, previous_prompts, phase, count, *, contents=None):
    """Literal source anchors distribute practice beyond already asked facts.

    Lexical overlap only prioritizes passages; it is never a claim of semantic
    coverage or mastery. The model must still create and validate real tasks.
    """
    candidates = source_excerpt_candidates({"materials": [{"content": text} for text in
        (contents if contents is not None else [m.content for m in items])]})
    stopwords = set(
        "der die das den dem des ein eine einer eines einem einen ist sind im in am an auf und oder zu mit für von als es sie er auch nicht wird werden hat haben bei man sich aus zum zur".split()
    )

    def words(value):
        return set(re.findall(r"\w{3,}", value.casefold())) - stopwords

    previous = words(" ".join(previous_prompts))
    selected = set()
    available = list(candidates)
    actions = STAGE_ACTIONS.get(phase, STAGE_ACTIONS["understand"])
    result = []
    for index in range(count):
        if not available:
            available = list(candidates)
        if not available:
            raise ProviderError("Für die Etappe fehlt bestätigter Lernstoff.")
        excerpt = min(
            available,
            key=lambda text: (
                (len(words(text) & previous) + 0.5 * len(words(text) & selected)) / max(1, len(words(text))),
                -min(len(words(text)), 25),
            ),
        )
        available.remove(excerpt)
        selected |= words(excerpt)
        result.append({"number": index + 1, "action": actions[index % len(actions)], "source_excerpt": excerpt})
    return result


def day_fraction_history(db, day_id, payload, *, prompts=None):
    """Keep source-backed exclusions local while bounding provider context."""
    from .study_fraction_integer import source_rule, used_products

    if prompts is None:
        prompts = [q["prompt"] for unit in db.scalars(
            select(LearningUnit).where(LearningUnit.school_day_id == day_id)) for q in unit.questions]
    if source_rule(payload):
        payload["_fraction_integer_history"] = [list(item) for item in sorted(
            (n, d, k) for n, d, k in used_products(prompts)
            if 1 <= n < d <= 10 and 3 <= d and 2 <= k <= 6)]
    return prompts[-120:]


def validate_fraction_comparison_application(subject, topic, phase, contents, questions):
    """Do not present component-only questions as a sourced comparison stage."""
    from fractions import Fraction

    from .coaching import fraction_task_signature
    from .math_tasks import _comparison_examples, is_fraction_comparison_topic

    if subject != "Mathematik" or phase != "apply" or not is_fraction_comparison_topic(topic):
        return
    examples = _comparison_examples([{"content": text} for text in contents])
    if not examples:
        return  # No claim that an arbitrary source teaches a comparison rule.
    allowed = {tuple(sorted(((str(n), str(d)), (str(a), str(b))))) for (n, d, a, b), _ in examples}
    for question in questions:
        signature = fraction_task_signature(question.get("prompt", ""))
        if not signature or signature[0] != "compare" or signature[1] not in allowed:
            raise ProviderError("Die Aufgaben passen noch nicht zum Bruchvergleich.", code="invalid_output")
        prompt = question["prompt"].casefold()
        larger = bool(re.search(r"\b(?:grösser|groesser)\b", prompt))
        smaller = bool(re.search(r"\bkleiner\b", prompt))
        if larger == smaller or question.get("type") != "short":
            raise ProviderError("Die Vergleichsaufgabe ist nicht eindeutig.", code="invalid_output")
        candidates = [Fraction(int(n), int(d)) for n, d in signature[1]]
        expected = max(candidates) if larger else min(candidates)
        answer = question.get("answer", "")
        try:
            correct = bool(re.fullmatch(r"\d{1,2}/[1-9]\d?", answer)) and Fraction(answer) == expected
        except (TypeError, ValueError, ZeroDivisionError):
            correct = False
        if not correct:
            raise ProviderError("Die Lösung des Bruchvergleichs ist nicht eindeutig.", code="invalid_output")


def sources(db, day):
    from .material_review import held

    items = [m for m in pages(db, day) if not held(db, m)]
    if not items or any(not m.confirmed or not m.content.strip() for m in items):
        raise ProviderError("Bitte zuerst alle Heftseiten prüfen und bestätigen.")
    from .learning_sources import UnusableSources, project

    try:
        safe = project(db, items)
    except UnusableSources as error:
        raise ProviderError(str(error)) from None
    if sum(len(value["content"]) for value in safe) > 60_000:
        raise ProviderError("Der Stoff ist für eine Lernreise zu umfangreich. Bitte auf mehrere Schultage verteilen.")
    return [material for material, value in zip(items, safe, strict=True) if value["content"].strip()]


def fingerprint(items, db=None):
    from .source_lineage import learning_source

    # Safe content/policy are part of a pending stage, not a retroactive score.
    values = [(m.id, m.revision, {key: value for key, value in learning_source(db, m).items()
                                if key != "policy_version"}) for m in items]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def compatible_fingerprints(items, db):
    """Legacy compatibility requires byte-identical eligible text AND exclusions.

    A policy label alone is not a changed source. Recompute historical hashes
    against today's full safe projection; never accept an older quarantine.
    """
    from .source_lineage import learning_source

    rows = [(m.id, m.revision, learning_source(db, m)) for m in items]
    return {fingerprint(items, db), *(
        hashlib.sha256(json.dumps([(mid, revision, {**value, "policy_version": policy})
            for mid, revision, value in rows], sort_keys=True).encode()).hexdigest()
        for policy in ("literal-safety-1", "literal-safety-2", "literal-safety-3"))}


def page_extent(material, *, content=None):
    words = len(re.findall(r"\w+", material.content if content is None else content))
    # Confirmed transcription is a better signal than image size or A4 alone.
    # Diagrams/formulas can be short; they still get more than one exposure.
    target = max(2 if words < 40 else 4, min(12, math.ceil(words / 55)))
    return {"material_id": material.id, "word_count": words, "target_questions": target}


def bounded_extents(items, db=None):
    from .source_lineage import learning_source

    extents = [page_extent(material, content=learning_source(db, material)["content"])
               if db is not None else page_extent(material) for material in items]
    # A large batch must not spend the entire cap on its first pages.
    # Keep every confirmed page represented while reducing the densest stages.
    while sum(e["target_questions"] for e in extents) > 120:
        max(extents, key=lambda entry: entry["target_questions"])["target_questions"] -= 1
    return extents


def prerequisite_only_sources(db, day, blocks, items):
    """Find a fully evidenced check-only path without altering any learner data.

    Unknown/legacy question roles are deliberately not guessed from IDs or
    text. Pending stages, unrelated units and stale source links also make
    this conservative projection inapplicable.
    """
    if not blocks:
        return []
    if sum(block.get("question_count", 0) for block in blocks) + 2 > 120:
        return []
    allowed = {item.id: item for item in items}
    grouped = {}
    for block in blocks:
        grouped.setdefault(block.get("subject"), []).append(block)
    chosen = []
    for subject, subject_blocks in grouped.items():
        if not subject or any(not block.get("unit_id") for block in subject_blocks):
            continue
        matched = None
        for block in subject_blocks:
            unit = db.get(LearningUnit, block["unit_id"])
            memory = db.get(LearningMemory, block["unit_id"])
            if not unit or unit.child_id != day.child_id or unit.subject != subject or not unit.questions or not memory or memory.child_id != day.child_id:
                break
            entry = (memory.working or {}).get("entry_plan") or {}
            roles = {question.get("id"): question.get("role") for question in entry.get("questions", [])}
            if any(roles.get(question.get("id")) != "prior_check" for question in unit.questions):
                break
            links = list(db.scalars(select(UnitSource).where(UnitSource.unit_id == unit.id)))
            if not links or any(link.material_id not in allowed or allowed[link.material_id].revision != link.revision for link in links):
                break
            source = next((allowed[link.material_id] for link in links if allowed[link.material_id].subject == subject), None)
            if not source:
                break
            matched = matched or source
        else:
            if matched:
                chosen.append(matched)
    return chosen


def append_application_stages(db, day, items, plan):
    """Append bounded planned work only; retain every existing block and job."""
    candidates = prerequisite_only_sources(db, day, plan.get("blocks", []), items)
    if not candidates:
        return plan
    value = copy.deepcopy(plan)
    remaining = 120 - sum(block.get("question_count", 0) for block in value["blocks"])
    from .subject_round_counts import for_subject

    child = db.get(Child, day.child_id)
    for material in candidates:
        count = for_subject(child, material.subject_id, 2)
        if remaining < count:
            break
        value["blocks"].append({
            "id": uid(), "title": material.topic or f"Seite {material.page_number or 1}",
            "phase": "apply", "label": "Anwenden", "subject": material.subject,
            "material_ids": [material.id], "question_count": count, "unit_id": None, "job_id": None,
        })
        remaining -= count
    return value


def ensure_plan(db, day):
    items = sources(db, day)
    child = db.get(Child, day.child_id)
    from .subject_round_counts import for_subject

    source_hash = fingerprint(items, db)
    if day.learning_plan and day.learning_plan.get("source_hash") in compatible_fingerprints(items, db):
        current = copy.deepcopy({**day.learning_plan, "source_hash": source_hash, "fingerprint_version": 2})
        by_id = {item.id: item for item in items}
        total = sum(block.get("question_count", 0) for block in current.get("blocks", []))
        for block in current.get("blocks", []):
            if block.get("unit_id") or block.get("job_id"):
                continue
            ids = {by_id[mid].subject_id for mid in block.get("material_ids", []) if mid in by_id}
            if len(ids) != 1 or None in ids:
                continue
            count = for_subject(child, next(iter(ids)), None)
            old = block.get("question_count", 0)
            if count is not None and type(old) is int and total - old + count <= 120:
                block["question_count"] = count
                total += count - old
        day.learning_plan = append_application_stages(db, day, items, current)
        return day.learning_plan
    material_ids = {m.id for m in items}
    revisions = {m.id: m.revision for m in items}
    existing = []
    for unit in db.scalars(
        select(LearningUnit).where(LearningUnit.school_day_id == day.id).order_by(LearningUnit.created, LearningUnit.id)
    ):
        links = list(db.scalars(select(UnitSource).where(UnitSource.unit_id == unit.id)))
        if links and all(
            link.material_id in revisions and revisions[link.material_id] == link.revision for link in links
        ):
            existing.append((unit, {link.material_id for link in links}))
    extents = bounded_extents(items, db)
    # One explicitly sized round remains possible even for a short source.
    for material, extent in zip(items, extents, strict=True):
        count = for_subject(child, material.subject_id, None)
        if count is not None:
            extent["target_questions"] = max(count, extent["target_questions"])
    total = min(120, sum(e["target_questions"] for e in extents))
    blocks = []
    credits = {m.id: 0 for m in items}
    for unit, links in existing:
        blocks.append(
            {
                "id": "unit-" + unit.id,
                "title": unit.topic,
                "phase": "learning",
                "label": "Erste Runde",
                "subject": unit.subject,
                "question_count": len(unit.questions),
                "unit_id": unit.id,
                "job_id": None,
            }
        )
        for _ in unit.questions:
            chosen = min(links & material_ids, key=lambda key: (credits[key], key))
            credits[chosen] += 1
    remaining = max(0, total - sum(b["question_count"] for b in blocks))
    for material, extent in zip(items, extents, strict=True):
        count = min(remaining, max(0, extent["target_questions"] - credits[material.id]))
        configured = for_subject(child, material.subject_id, None)
        while count:
            if configured is not None:
                if remaining < configured:
                    break
                take = configured
                phase, label = PHASES[(len(blocks) - len(existing)) % len(PHASES)]
                blocks.append({"id": uid(), "title": material.topic or f"Seite {material.page_number or 1}",
                    "phase": phase, "label": label, "subject": material.subject, "material_ids": [material.id],
                    "question_count": take, "unit_id": None, "job_id": None})
                count = max(0, count - take)
                remaining -= take
                continue
            if count == remaining == 1:
                previous = next(
                    (
                        b
                        for b in reversed(blocks)
                        if not b.get("unit_id") and b.get("subject") == material.subject and b["question_count"] < 5
                    ),
                    None,
                )
                if previous:
                    previous["question_count"] += 1
                    if material.id not in previous["material_ids"]:
                        previous["material_ids"].append(material.id)
                        previous["title"] = (previous["title"] + " · " + material.topic)[:160]
                remaining = count = 0
                break
            take = min(5, count)
            if count - take == 1:
                take -= 1
            # A remaining single question joins a two-task contrast stage.
            take = max(2, take)
            phase, label = PHASES[(len(blocks) - len(existing)) % len(PHASES)]
            blocks.append(
                {
                    "id": uid(),
                    "title": material.topic or f"Seite {material.page_number or 1}",
                    "phase": phase,
                    "label": label,
                    "subject": material.subject,
                    "material_ids": [material.id],
                    "question_count": take,
                    "unit_id": None,
                    "job_id": None,
                }
            )
            count = max(0, count - take)
            remaining = max(0, remaining - take)
    day.learning_plan = {"version": 1, "fingerprint_version": 2, "source_hash": source_hash, "extents": extents, "blocks": blocks}
    day.learning_plan = append_application_stages(db, day, items, day.learning_plan)
    return day.learning_plan


def block_reason(db, child, subject, *, unit_id=None, question_count=2, current_plan=None):
    # Scheduling and remaining goal minutes inform recommendations. An
    # explicit stage request is voluntary and still uses the ordinary budget.
    if unit_id is None:
        return None
    unit = db.get(LearningUnit, unit_id)
    if not unit or unit.child_id != child.id:
        return "Diese Etappe ist nicht verfügbar."
    from .coaching import continuation_block

    return continuation_block(db, unit, child, check_sources=False)


def source_backed_blocks(db, day, *, material_ids=None, unit_ids=None):
    """Read-only projection: no offer from deleted/foreign source snapshots.

    Saved rounds remain available independently. A dangling saved-round ID is
    never converted back into a fresh generation request.
    """
    from .db import Material

    if material_ids is None:
        material_ids = set(db.scalars(select(Material.id).where(
            Material.child_id == day.child_id, Material.school_day_id == day.id,
            Material.confirmed.is_(True))))
    if unit_ids is None:
        unit_ids = set(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id == day.child_id)))
    return [block for block in (day.learning_plan or {}).get("blocks", [])
            if (block.get("unit_id") in unit_ids if block.get("unit_id") else
                bool(block.get("material_ids")) and set(block["material_ids"]) <= material_ids)]


def plan_sources_current(db, day):
    """Shared read-only gate; never rebuild a plan or publish an exercise."""
    value = day.learning_plan or {}
    if not value:
        return False
    try:
        return value.get("source_hash") in compatible_fingerprints(sources(db, day), db)
    except ProviderError:
        return False


def path_data(db, day, child):
    value = day.learning_plan or {}
    from .material_review import held
    from .school_preparation import automatic_rounds_data

    pending_review = [m for m in pages(db, day) if not held(db, m) and (not m.confirmed or not m.content.strip())]
    result = {
        "available": bool(value),
        "id": day.id,
        "day_id": day.id,
        "total_questions": 0,
        "completed_questions": 0,
        "ready_questions": 0,
        "blocks": [],
        "next_block_id": None,
        "can_continue": False,
        "technical_review_required": False,
        "block_reason": None,
        "stale": False,
        "pending_review_count": len(pending_review),
        "next_review_material_id": pending_review[0].id if pending_review else None,
        "application_missing": False,
        "automatic_rounds": automatic_rounds_data(day.preparation or {}),
    }
    if not value:
        return result
    result["stale"] = not plan_sources_current(db, day)
    if not result["stale"]:
        result["application_missing"] = bool(prerequisite_only_sources(db, day, value.get("blocks", []), sources(db, day)))
    from .learning_origins import open_rounds

    result["related_rounds"] = open_rounds(db, child.id, day.id)
    from .round_deferrals import candidates as deferral_candidates
    from .round_deferrals import is_deferred

    deferred_memories = deferral_candidates(db, child.id)

    for saved in source_backed_blocks(db, day):
        unit = db.get(LearningUnit, saved.get("unit_id")) if saved.get("unit_id") else None
        job = db.get(Job, saved.get("job_id")) if saved.get("job_id") else None
        status = (
            "completed"
            if unit and unit.status == "completed"
            else "ready"
            if unit
            else "generating"
            if job and job.status in ("queued", "running")
            else "planned"
        )
        count = len(unit.questions) if unit else saved["question_count"]
        answered = 0
        if unit:
            attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == unit.id)))
            for question in unit.questions:
                responses = [a for a in attempts if a.question_id == question["id"]]
                answered += int(len(responses) >= 3 or any(a.outcome in ("correct", "uncertain") for a in responses))
        block = {key: saved.get(key) for key in ("id", "title", "phase", "label", "unit_id", "job_id")}
        block.update(
            status=status,
            round_deferred=bool(unit and unit.id in deferred_memories and is_deferred(db, unit, deferred_memories[unit.id])),
            question_count=count,
            completed_questions=answered,
            error=job.error if job and job.status == "failed" else None,
        )
        result["blocks"].append(block)
        result["total_questions"] += count
        result["completed_questions"] += answered
        result["ready_questions"] += count - answered if status == "ready" else 0
    # Prefer the suggested portion, then explicitly available voluntary work.
    # Neither a free day nor a reached time goal closes the source-sized path.
    from .learning import plan

    current = plan(db, child)
    deferred_blocks = [b for b in result["blocks"] if b.get("round_deferred")]
    open_blocks = [b for b in result["blocks"] if b["status"] != "completed" and not b.get("round_deferred")]
    offered = [
        (b, item)
        for item in [*current["today"], *current.get("voluntary", [])]
        for b in open_blocks
        if (item["kind"] == "study_path" and item["id"] == day.id and item.get("block_id") == b["id"])
        or (item["kind"] == "unit" and item["id"] == b.get("unit_id"))
    ]
    # Within this explicitly opened day, use an available saved round before
    # proposing another paid generation. Parent duties and started rounds keep
    # precedence; only planner-eligible steps participate, preserving release
    # dates and each subject's prerequisite chain. GET never changes the plan.
    preferred = min(offered, key=lambda pair: (
        not pair[1].get("mandatory", False),
        pair[1].get("status") not in ("active", "paused"),
        pair[0]["status"] != "ready",
    ))[0] if offered else None
    # Do not silently skip a deferred prerequisite via the legacy fallback.
    # Other independently planner-eligible blocks remain available.
    next_block = preferred or (None if deferred_blocks else next(iter(open_blocks), None))
    if next_block:
        saved = next(b for b in value["blocks"] if b["id"] == next_block["id"])
        unit = db.get(LearningUnit, saved.get("unit_id")) if saved.get("unit_id") else None
        result["next_block_id"] = saved["id"]
        result["block_reason"] = block_reason(
            db,
            child,
            unit.subject if unit else saved.get("subject", ""),
            unit_id=unit.id if unit else None,
            question_count=next_block["question_count"],
            current_plan=current,
        )
    if result["stale"]:
        result["block_reason"] = (
            "Bitte zuerst die offenen Heftseiten prüfen. Deine Antworten bleiben erhalten."
            if pending_review else
            "Die Heftseiten wurden geändert. Bitte die Lernreise neu planen. Deine Antworten bleiben erhalten."
        )
    if next_block and not unit and not result["stale"]:
        current_job = db.get(Job, saved.get("job_id")) if saved.get("job_id") else None
        if not current_job or current_job.status not in ("queued", "running"):
            condition = (Job.child_id == child.id, Job.kind == "study_block",
                         Job.payload["day_id"].as_string() == day.id,
                         Job.payload["block_id"].as_string() == saved["id"])
            count = db.scalar(select(func.count()).select_from(Job).where(*condition))
            latest = db.scalar(select(Job).where(*condition).order_by(Job.created.desc(), Job.id.desc()).limit(1))
            if count >= 3 and latest and latest.status == "failed":
                result["technical_review_required"] = True
                result["block_reason"] = TECHNICAL_REVIEW_MESSAGE
    result["can_continue"] = bool(result["next_block_id"] and not result["block_reason"])
    return result


@router.get("/school-days/{day_id}/study-path")
def view(day_id: str, p=Depends(authenticated), db=Depends(get_db)):
    day, child = get_day(db, p, day_id)
    return path_data(db, day, child)


def _study_writer_child(db, p, child_id, *, automatic=False):
    from .security import child_access, lock_session_after_child

    lock_session_after_child(db, p.user.id, p.session.id)
    if p.user.role not in (("child", "parent") if automatic else ("child",)):
        raise HTTPException(403, "Nur mit einem Kinderzugang verfügbar.")
    child = db.get(Child, child_id, populate_existing=True)
    family = db.get(Family, child.family_id, populate_existing=True) if child else None
    if not child or not family:
        raise HTTPException(404, "Kind nicht gefunden.")
    if family.expires and family.expires < now():
        raise HTTPException(410, "Dieser Zugang ist abgelaufen. Gespeicherte Antworten bleiben erhalten.")
    return child_access(db, p, child.id, write=p.user.role == "parent")


@router.post("/school-days/{day_id}/study-path")
def create(day_id: str, p=Depends(child_user), db=Depends(get_db)):
    day, child = get_day(db, p, day_id)
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    child = _study_writer_child(db, p, child.id)
    db.refresh(day)
    try:
        if (
            day.learning_plan
            and not plan_sources_current(db, day)
            and db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(["queued", "running"])))
        ):
            raise HTTPException(409, "Bitte die laufende Vorbereitung zuerst beenden lassen.")
        ensure_plan(db, day)
    except ProviderError as error:
        raise HTTPException(409, str(error)) from None
    db.commit()
    return path_data(db, day, child)


@router.post("/school-days/{day_id}/blocks/{block_id}", status_code=202)
def generate(
    day_id: str,
    block_id: str,
    idempotency: str = Header(alias="Idempotency-Key", default=""),
    p=Depends(child_user),
    db=Depends(get_db),
):
    return enqueue_block(db, p, day_id, block_id, idempotency)


def automatic_circuit_entry(db, day, block):
    """Match only the first longer stage following the published circuit entry."""
    from .physics_circuit_entry_snapshot import confirmed_followup_entry

    pages = block.get("material_ids")
    if (not settings.extended_physics_auto_study_enabled or block.get("subject") != "Physik"
            or block.get("phase") != "understand" or type(block.get("question_count")) is not int
            or block["question_count"] not in (3, 4, 5)
            or not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0], str)):
        return None
    return confirmed_followup_entry(db, day, pages[0])


def enqueue_block(db, p, day_id, block_id, idempotency, *, automatic=False, circuit_entry_id=None):
    """Reserve one block; automatic is exclusively for the internal worker.

    The public route never accepts this flag. Automatic preparation can work
    ahead without marking a stage started, but retains all source, identity,
    budget and provider checks used by the regular route.
    """
    day, child = get_day(db, p, day_id)
    if not idempotency or len(idempotency) > 80:
        raise HTTPException(422, "Bitte einen eindeutigen Anfrageschlüssel verwenden.")
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    child = _study_writer_child(db, p, child.id, automatic=automatic)
    db.refresh(day)
    # Upgrade only a proven metadata-compatible fingerprint; keep every block,
    # failed attempt and saved round. A real source change still needs a replan.
    if plan_sources_current(db, day):
        ensure_plan(db, day)
    value = copy.deepcopy(day.learning_plan or {})
    block = next((b for b in value.get("blocks", []) if b["id"] == block_id), None)
    if not block:
        raise HTTPException(404, "Etappe nicht gefunden.")
    if circuit_entry_id is not None and (not automatic or automatic_circuit_entry(db, day, block) != circuit_entry_id):
        raise HTTPException(409, "Die Stromkreis-Einstiegsrunde ist nicht mehr sicher belegt.")
    previous = db.scalar(select(Job).where(Job.idempotency == p.user.id + ":" + idempotency))
    if previous:
        if (
            previous.kind != "study_block"
            or previous.child_id != child.id
            or previous.payload.get("block_id") != block_id
            or previous.payload.get("day_id") != day.id
            or previous.payload.get("circuit_followup_entry_id") != circuit_entry_id
        ):
            raise HTTPException(409, "Dieser Anfrageschlüssel gehört zu einer anderen Etappe.")
        return {"id": previous.id, "status": previous.status}
    # Never generate an old smaller stage if the 120-question planning cap
    # prevented the saved pending plan from adopting the parent preference.
    selected_pages = [item for item in sources(db, day) if item.id in block.get("material_ids", [])]
    selected_ids = {item.subject_id for item in selected_pages}
    configured = (child.preferences or {}).get("subject_question_counts", {})
    if configured and len(selected_ids) > 1 and any(sid in configured for sid in selected_ids if sid is not None):
        raise HTTPException(409, "Die Fachzuordnung ist nicht eindeutig. Bitte die Heftseiten zuerst prüfen.")
    if len(selected_ids) == 1 and None not in selected_ids:
        from .subject_round_counts import for_subject

        count = for_subject(child, next(iter(selected_ids)), None)
        if count is not None and block.get("question_count") != count:
            raise HTTPException(409, "Die Lernvorgabe passt nicht mehr zur Planung. Bitte die Lernreise neu vorbereiten.")
    state = path_data(db, day, child)
    if state["stale"] or block.get("unit_id"):
        raise HTTPException(409, state["block_reason"] or "Diese Etappe ist nicht mehr verfügbar.")
    # The learner can explicitly choose the first available stage of another
    # subject. The planner's voluntary list retains source order within each
    # subject and excludes future or unavailable stages.
    if not automatic and state["next_block_id"] != block_id:
        from .learning import plan

        current = plan(db, child)
        if not any(item.get("kind") == "study_path" and item.get("id") == day.id
                   and item.get("block_id") == block_id for item in current.get("voluntary", [])):
            raise HTTPException(409, "Bitte zuerst die vorherige Etappe dieses Fachs abschließen.")
    elif not automatic and state["block_reason"]:
        raise HTTPException(409, state["block_reason"])
    if db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(["queued", "running"]))):
        raise HTTPException(409, "Eine Vorbereitung läuft noch. Bitte kurz warten.")
    attempts = db.scalar(
        select(func.count())
        .select_from(Job)
        .where(Job.child_id == child.id, Job.kind == "study_block", Job.payload["block_id"].as_string() == block_id)
    )
    if attempts >= 3:
        raise HTTPException(409, TECHNICAL_REVIEW_MESSAGE)
    from .study_authority import bind as bind_authority

    authority = bind_authority(db, p, child)
    rate_limit(db, "study:" + p.user.id, 12, 600, commit=False)
    job = Job(
        id=uid(),
        child_id=child.id,
        kind="study_block",
        idempotency=p.user.id + ":" + idempotency,
        payload={
            "day_id": day.id,
            "block_id": block_id,
            "source_hash": value["source_hash"],
            "planning": planning_fingerprint(db, child),
            "study_authority": authority,
            "completion_origin": authority,
            **({"automatic_study_stage": True} if automatic else {}),
            **({"circuit_followup_entry_id": circuit_entry_id} if circuit_entry_id is not None else {}),
        },
    )
    db.add(job)
    db.flush()
    family = db.get(Family, child.family_id)
    if family.synthetic or any(m.synthetic for m in sources(db, day)):
        raise HTTPException(
            409,
            "Die Beispielseiten haben feste Beispielaufgaben. Eigene Lernreisen starten mit deinen bestätigten Seiten.",
        )
    reserve(db, family, child.id, job.id, "unit")
    if automatic:
        from .providers import external_allowed
        from .schulbuddy import lock_installation_for_commit

        lock_installation_for_commit(db)
        external_allowed(job_config(db, job, "unit"), db=db)
    block["job_id"] = job.id
    day.learning_plan = value
    db.commit()
    return {"id": job.id, "status": job.status}


def job_context(db, job):
    day = db.get(SchoolDay, job.payload["day_id"])
    child = db.get(Child, job.child_id)
    if not day or day.child_id != job.child_id or not child:
        raise ProviderError("Der Schultag ist nicht mehr verfügbar.")
    from .study_authority import validate as validate_authority

    validate_authority(db, child, job.payload.get("study_authority"))
    family = db.get(Family, child.family_id)
    if not family or (family.expires and family.expires < now()):
        raise ProviderError("Dieser Zugang ist abgelaufen. Die Antworten bleiben gespeichert.")
    items = sources(db, day)
    value = day.learning_plan or {}
    block = next((b for b in value.get("blocks", []) if b["id"] == job.payload["block_id"]), None)
    if (
        not block
        or block.get("job_id") != job.id
        or block.get("unit_id")
        or job.payload["source_hash"] not in compatible_fingerprints(items, db)
        or value.get("source_hash") not in compatible_fingerprints(items, db)
    ):
        raise ProviderError("Die Heftseiten oder die Lernreise wurden verändert. Bitte neu planen.")
    if planning_fingerprint(db, child) != job.payload["planning"]:
        raise ProviderError("Deine Eltern haben die Planung geändert. Bitte die neue Planung öffnen.")
    if reason := block_reason(db, child, block["subject"], question_count=block["question_count"]):
        raise ProviderError(reason)
    selected = [m for m in items if m.id in block["material_ids"]]
    if len(selected) != len(block["material_ids"]):
        raise ProviderError("Eine Heftseite fehlt. Bitte die Lernreise neu planen.")
    return day, child, block, selected


def _study_history(db, day, child):
    # The caller keeps only the last 120 prompts for the provider context.
    # Preserve question order within each unit and break timestamp ties stably.
    units = list(db.scalars(select(LearningUnit).where(
        LearningUnit.school_day_id == day.id, LearningUnit.child_id == child.id
    ).order_by(LearningUnit.created, LearningUnit.id)))
    prompts = [q["prompt"] for unit in units for q in unit.questions]
    sources = set(db.execute(select(UnitSource.material_id, UnitSource.revision).where(
        UnitSource.unit_id == units[0].id))) if len(units) == 1 and len(prompts) == 2 else set()
    return prompts, sources


def _longer_biology_enabled(automatic):
    return (settings.extended_biology_auto_study_enabled if automatic
            else settings.extended_biology_study_enabled)


def _longer_entry_answered(db, day, child):
    # An existing round does not prove acquisition. Do not reveal a prior
    # solution as the next introduction before both entry tasks are solved.
    entry = db.scalar(select(LearningUnit).where(
        LearningUnit.school_day_id == day.id, LearningUnit.child_id == child.id,
        LearningUnit.status == "completed"))
    if entry is None:
        return False
    question_ids = {q["id"] for q in entry.questions}
    correct = set(db.scalars(select(Attempt.question_id).where(
        Attempt.unit_id == entry.id, Attempt.outcome == "correct")))
    if len(entry.questions) != 2 or len(question_ids) != 2 or not question_ids <= correct:
        return False
    from .learning_progress import read_ledger

    history = read_ledger(db, child.id, [entry.id])
    return (len(history) == 1 and history[0]["practiced_tasks"] == 2
            and history[0]["independent_tasks"] + history[0]["assisted_tasks"] == 2)


def _check_stage_evidence(db, child_id, subject, marker):
    from .learning_evidence_marker import matches, snapshot

    if not matches(marker, snapshot(db, child_id, subject)):
        raise ProviderError("Dein Lernstand hat sich während der Vorbereitung geändert. Bitte erneut öffnen.")


def _check_stage_dispatch(job_id, binding, config, *, subject, evidence_marker):
    """Check committed changes after assembling the prompt. Never hold a lock across the call."""
    from .commerce import usage_terms
    from .providers import external_allowed

    with DB() as db:
        # Re-read the authorised child/subject after leaving the prompt
        # transaction. Run the potentially expensive history comparison
        # before rechecking the running job, sender and provider permissions.
        child_id, payload = binding
        if payload.get("automatic_study_stage") is True:
            _check_stage_evidence(db, child_id, subject, evidence_marker)
        job = db.get(Job, job_id)
        if not job or job.status != "running" or job.kind != "study_block" or (job.child_id, job.payload) != binding:
            raise ProviderError("Die Vorbereitung dieser Etappe ist nicht mehr aktuell.")
        _, child, _, _ = job_context(db, job)
        usage_terms(db, db.get(Family, child.family_id), enforce=True)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        current = job_config(db, job, "unit")
        expected = (config.provider, config.model, config.revision)
        if (not usage or usage.status != "reserved" or usage.child_id != child.id
                or usage.family_id != child.family_id or usage.function != "unit"
                or (usage.provider, usage.model, usage.config_revision) != expected
                or (current.provider, current.model, current.revision) != expected
                or selection(current) != selection(config)):
            raise ProviderError("Die KI-Einstellungen wurden geändert. Bitte erneut vorbereiten.")
        external_allowed(current, db=db)


def process(job_id):
    from .learning_sources import failure_billing

    result = None
    provider_requested = False
    try:
        with DB() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            day, child, block, items = job_context(db, job)
            automatic = job.payload.get("automatic_study_stage") is True
            local_circuit = "circuit_followup_entry_id" in job.payload
            if local_circuit and (not automatic or not isinstance(job.payload["circuit_followup_entry_id"], str)
                    or automatic_circuit_entry(db, day, block) != job.payload["circuit_followup_entry_id"]):
                raise ProviderError("Die Stromkreis-Einstiegsrunde ist nicht mehr sicher belegt.")
            evidence_marker = None
            if automatic:
                from .learning_evidence_marker import snapshot

                evidence_marker = snapshot(db, child.id, block["subject"])
            config = job_config(db, job, "unit")
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if not usage or (usage.provider, usage.model, usage.config_revision) != (
                config.provider,
                config.model,
                config.revision,
            ):
                raise ProviderError("Die KI-Einstellungen wurden geändert. Bitte erneut vorbereiten.")
            from .commerce import usage_terms

            usage_terms(db, db.get(Family, child.family_id), enforce=True)
            all_previous_prompts, prior_sources = _study_history(db, day, child)
            previous_prompts = all_previous_prompts[-120:]
            from .grades import subject_key
            from .learning_guidance import strategies
            from .learning_sources import project

            safe = project(db, items)
            payload = {
                "grade": child.grade,
                "instructional_support": strategies(db, child).get(subject_key(block["subject"]), "practice_and_retrieval"),
                "required_subject": block["subject"],
                "required_topic": block["title"],
                "material": {
                    "subject": block["subject"],
                    "topic": block["title"],
                    "content": "\n\n".join(value["content"] for value in safe),
                    "uncertainties": [warning for m in items for warning in m.uncertainties],
                },
                "study_block": {
                    "mode": block["phase"],
                    "question_count": block["question_count"],
                    "tasks": task_briefs(items, previous_prompts, block["phase"], block["question_count"],
                                         contents=[value["content"] for value in safe]),
                },
                "previous_prompts": previous_prompts,
            }
            # The compact exclusions stay local and cover the complete day;
            # normal provider prompts remain limited to the latest 120.
            payload["previous_prompts"] = day_fraction_history(db, day.id, payload, prompts=all_previous_prompts)
            from .catalog_ai import with_catalog_context

            payload = with_catalog_context(db, child, payload)
            from .visual_references import with_visual_context

            payload = with_visual_context(db, child, payload, items)
            from .biology_followup_plan import longer_plan
            from .biology_followup_plan import prepare as prepare_biology_followup

            # The full same-day history stays local to this deterministic
            # selector; the provider still receives the bounded history above.
            local_kind, local_plan, local_payload = None, None, payload
            if _longer_biology_enabled(automatic) and len(items) == 1:
                local_plan = longer_plan(payload, all_previous_prompts, prior_sources=prior_sources)
                if local_plan is not None and automatic and not _longer_entry_answered(db, day, child):
                    local_plan = None
                if local_plan is not None:
                    local_kind = "biology"
            if (local_plan is None and (local_circuit or settings.extended_physics_study_enabled and not automatic)
                    and len(items) == 1 and block["subject"] == "Physik"):
                from .physics_circuit_followup_plan import longer_plan as circuit_plan
                from .physics_circuit_followup_plan import study_context

                local_payload = study_context(db, payload)
                local_plan = circuit_plan(local_payload, all_previous_prompts, prior_sources=prior_sources)
                if local_plan is not None and not _longer_entry_answered(db, day, child):
                    local_plan = None
                if local_plan is not None:
                    local_kind = "physics"
            if local_circuit and local_kind != "physics":
                # A separately scheduled local circuit stage must never
                # dispatch learner content or bill a provider as fallback.
                raise ProviderError("Für diese Stromkreis-Runde reicht der aktuelle Heftbeleg nicht aus.")
            local_context = None
            if local_plan is not None:
                from .providers import external_allowed

                # Preserve the ordinary account, policy and budget gates even
                # though this narrow stage does not make an external request.
                external_allowed(config, db=db)
                if local_kind == "biology":
                    from .biology_longer_visuals import render
                else:
                    from .physics_circuit_followup_visuals import prepare_visuals as render
                local_data, local_context = render(db, local_plan, local_payload, all_previous_prompts,
                                                   prior_sources=prior_sources)
            payload = prepare_biology_followup(payload, all_previous_prompts, prior_sources=prior_sources)
            from .package_decimal_addition import HISTORY, REFERENCE
            from .package_decimal_addition import history as decimal_history

            if any(r.get("id") == REFERENCE for r in (payload.get("visual_context") or {}).get("references", [])):
                payload[HISTORY] = decimal_history(db, child.id)
            from .unit_multiples_common import with_history

            payload = with_history(payload, previous_prompts)
            values = {c.name: getattr(config, c.name) for c in ProviderConfig.__table__.columns}
            route_snapshot = copy.deepcopy(selection(config))
            binding = (job.child_id, job.payload)
            if automatic:
                if local_plan is not None:
                    # Local stages do not go through the dispatch check.
                    _check_stage_evidence(db, child.id, block["subject"], evidence_marker)
                # Source projection and prompt assembly may take time. Reuse
                # the durable planning binding, which includes grade revisions
                # and settings but stays out of the provider payload.
                if planning_fingerprint(db, child) != job.payload["planning"]:
                    raise ProviderError("Deine Eltern haben die Planung geändert. Bitte die neue Planung öffnen.")
            db.rollback()
        if local_plan is not None:
            result = Result(local_data, 0, 0, 0, cost_source="cancelled")
        else:
            request_config = ProviderConfig(**values)
            request_config._selected_route = route_snapshot
            _check_stage_dispatch(
                job_id, binding, request_config, subject=block["subject"], evidence_marker=evidence_marker,
            )
            provider_requested = True
            result = request_provider(request_config, "unit", payload)
        data = s.UnitOutput.model_validate(result.data).model_dump()
        from .providers import is_mathematics, validate_choice_variety

        if not is_mathematics(data["subject"]):
            validate_choice_variety(data["questions"])
        validate_fraction_comparison_application(
            payload["required_subject"], payload["required_topic"], payload["study_block"]["mode"],
            [value["content"] for value in safe], data["questions"],
        )
        from .coaching import normalized_prompt

        if (
            data["subject"] != payload["required_subject"]
            or data["topic"] != payload["required_topic"]
            or len(data["questions"]) != payload["study_block"]["question_count"]
        ):
            raise ProviderError("Die Etappe passt nicht zum geplanten Stoffumfang.")
        prompts = [normalized_prompt(q["prompt"]) for q in data["questions"]]
        if len(set(prompts)) != len(prompts) or set(prompts) & {
            normalized_prompt(p) for p in payload["previous_prompts"]
        }:
            raise ProviderError("Die KI hat bereits gestellte Fragen wiederholt. Bitte neu vorbereiten.")
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            db.execute(update(Child).where(Child.id == job.child_id).values(grade=Child.grade))
            db.refresh(job)
            if job.status != "running":
                return
            if automatic or local_plan is not None:
                from .schulbuddy import lock_sender_after_child

                origin = job.payload.get("study_authority")
                if not isinstance(origin, dict) or not all(isinstance(origin.get(k), str) and origin[k]
                                                           for k in ("user_id", "session_id")):
                    raise ProviderError("Die Anmeldung für diese Vorbereitung ist nicht mehr verfügbar.")
                lock_sender_after_child(db, origin["user_id"], origin["session_id"])
            day, child, block, items = job_context(db, job)
            if automatic:
                _check_stage_evidence(db, child.id, block["subject"], evidence_marker)
            from .package_decimal_addition import validate_history as validate_decimal_history

            validate_decimal_history(db, child.id, {"units": [data]})
            from .commerce import usage_terms
            from .providers import external_allowed

            current_config = job_config(db, job, "unit")
            if (
                current_config.revision != values["revision"]
                or current_config.provider != values["provider"]
                or current_config.model != values["model"]
            ):
                raise ProviderError("Die KI-Einstellungen wurden während der Vorbereitung geändert.")
            external_allowed(current_config, db=db)
            usage_terms(db, db.get(Family, child.family_id), enforce=True)
            visual_payload = payload
            visual_validation = None
            if local_plan is not None:
                if local_kind == "biology":
                    enabled = _longer_biology_enabled(automatic)
                elif local_circuit:
                    enabled = (automatic_circuit_entry(db, day, block) == job.payload["circuit_followup_entry_id"])
                else:
                    enabled = settings.extended_physics_study_enabled and not automatic
                if (not enabled or len(items) != 1
                        or ((automatic or local_kind == "physics") and not _longer_entry_answered(db, day, child))):
                    raise ProviderError("Die längere Etappe ist nicht mehr verfügbar.")
                fresh_prompts, fresh_sources = _study_history(db, day, child)
                fresh_payload = with_visual_context(db, child, {
                    **payload, "required_subject": block["subject"], "required_topic": block["title"],
                    "study_block": {**payload["study_block"], "mode": block["phase"],
                                    "question_count": block["question_count"]},
                }, items)
                visual_payload = {**payload, "visual_context": local_context}
                if local_kind == "physics":
                    fresh_payload = study_context(db, fresh_payload)
                    validation = {"previous_prompts": fresh_prompts}
                else:
                    validation = {"previous": fresh_prompts}
                visual_validation = {"saved": local_plan, "payload": fresh_payload,
                                     "prior_sources": fresh_sources, **validation}
            unit = LearningUnit(
                child_id=child.id,
                school_day_id=day.id,
                material_id=items[0].id,
                estimated_minutes=min(
                    s.Preferences(**child.preferences).session_minutes, max(5, block["question_count"] * 2)
                ),
                package_version=day.package_version,
                round_kind="study_recall" if block["phase"] == "recall" else "study_block",
                introduction_seen=block["phase"] == "recall",
                synthetic=False,
                provider="local" if local_plan is not None else values["provider"],
                model=local_plan["revision"] if local_plan is not None else values["model"],
                **{key: data[key] for key in ("subject", "topic", "explanation", "questions")},
            )
            db.add(unit)
            db.flush()
            from .visual_references import remember as remember_visuals

            if visual_validation is None:
                remember_visuals(db, unit, data, visual_payload)
            elif local_kind == "physics":
                remember_visuals(db, unit, data, visual_payload, longer_physics=visual_validation)
            else:
                remember_visuals(db, unit, data, visual_payload, longer_biology=visual_validation)
            for material in items:
                db.add(UnitSource(unit_id=unit.id, material_id=material.id, revision=material.revision))
            if result.catalog_assignment:
                from .catalog_ai import remember

                remember(db, "unit", unit, result.catalog_assignment)
            value = copy.deepcopy(day.learning_plan)
            next(b for b in value["blocks"] if b["id"] == block["id"])["unit_id"] = unit.id
            day.learning_plan = value
            if automatic:
                # Observation only: answer paths do not all lock Child. This
                # is not an atomic proof that no evidence changed, and cannot
                # be used as a start-time mastery or freshness guarantee.
                job.payload = {**job.payload, "automatic_evidence_observation": {
                    "consistency": "best_effort", "marker": evidence_marker,
                }}
            record(
                db,
                child.id,
                "unit_created",
                {"subject": unit.subject, "topic": unit.topic, "school_day_id": day.id, "phase": block["phase"]},
                unit.id,
            )
            job.status, job.finished, job.result = "completed", int(now()), {"unit_id": unit.id}
            from .school_preparation import resume_rounds_after_manual_success

            resume_rounds_after_manual_success(db, day, child, job, block)
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if automatic or local_plan is not None:
                from .schulbuddy import lock_installation_for_commit, lock_provider_for_commit

                with db.no_autoflush:
                    lock_provider_for_commit(db)
                    settle(db, usage, result)
                    lock_installation_for_commit(db)
                db.flush()
                base_config = db.get(ProviderConfig, 1)
                if not base_config:
                    raise ProviderError("Die KI-Einstellung ist nicht mehr verfügbar.")
                db.refresh(base_config)
                current_config = job_config(db, job, "unit")
                if (current_config.revision, current_config.provider, current_config.model) != (
                        values["revision"], values["provider"], values["model"]):
                    raise ProviderError("Die KI-Einstellungen wurden während der Vorbereitung geändert.")
                external_allowed(current_config, db=db)
            else:
                settle(db, usage, result)
    except Exception as error:
        reason = (
            str(error)
            if isinstance(error, ProviderError)
            else "Die Etappe konnte nicht sicher vorbereitet werden. Deine Antworten bleiben gespeichert."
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
        log.warning("study_block_failed type=%s", type(error).__name__)
