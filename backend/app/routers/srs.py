"""Spaced repetition endpoints: due cards, review submission, stats."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..database import get_session
from ..fsrs import CardState, rating_from_correctness, retrievability, schedule
from ..models import Assessment, Curriculum, ReviewCard, User, utcnow
from ..security import get_current_user

router = APIRouter(prefix="/api/srs", tags=["srs"])


class ReviewSubmit(BaseModel):
    rating: int  # 1=Again 2=Hard 3=Good 4=Easy


class AnswerSubmit(BaseModel):
    chosen: int  # index of chosen answer


class CardRead(BaseModel):
    id: int
    curriculum_id: int
    curriculum_title: str
    objective: str
    difficulty: float
    stability: float
    reps: int
    lapses: int
    interval_days: int
    due: str
    last_review: str | None
    retrievability: float
    total_reviews: int
    total_correct: int
    item: dict | None  # MCQ question to present


class ReviewResult(BaseModel):
    card_id: int
    new_difficulty: float
    new_stability: float
    interval_days: int
    due: str
    correct: bool | None
    rating: int


class SRSStats(BaseModel):
    total_cards: int
    due_now: int
    due_today: int
    due_week: int
    avg_stability: float
    avg_difficulty: float
    total_reviews: int
    total_lapses: int
    retention_rate: float
    cards_by_curriculum: list[dict]


def _find_item_for_objective(
    db: Session, user_id: int, curriculum_id: int, objective: str
) -> dict | None:
    """Find a relevant MCQ item from past assessments for this objective."""
    assessments = db.exec(
        select(Assessment)
        .where(
            Assessment.owner_id == user_id,
            Assessment.curriculum_id == curriculum_id,
            Assessment.kind == "mcq",
        )
        .order_by(col(Assessment.created_at).desc())
    ).all()

    obj_lower = objective.lower()
    for a in assessments:
        for item in a.items:
            item_obj = (item.get("objective") or "general").lower()
            if item_obj == obj_lower:
                return {
                    "question": item["question"],
                    "choices": item["choices"],
                    "answer_index": item["answer_index"],
                    "explanation": item.get("explanation", ""),
                }
    return None


def _card_to_read(card: ReviewCard, curriculum_title: str, item: dict | None = None) -> CardRead:
    now = utcnow()  # naive, to match card.last_review loaded from the DB
    elapsed = (now - card.last_review).total_seconds() / 86400 if card.last_review else 0
    r = retrievability(elapsed, card.stability) if card.reps > 0 else 1.0

    return CardRead(
        id=card.id,
        curriculum_id=card.curriculum_id,
        curriculum_title=curriculum_title,
        objective=card.objective,
        difficulty=round(card.difficulty, 2),
        stability=round(card.stability, 2),
        reps=card.reps,
        lapses=card.lapses,
        interval_days=card.interval_days,
        due=card.due.isoformat(),
        last_review=card.last_review.isoformat() if card.last_review else None,
        retrievability=round(r, 3),
        total_reviews=card.total_reviews,
        total_correct=card.total_correct,
        item=item or card.last_item or None,
    )


def _interleave(cards: list, key_fn) -> list:
    """Round-robin across groups to interleave cards from different curricula/topics.

    Within each group, order is preserved (most overdue first). Adjacent cards
    in the output are from different groups whenever possible.
    """
    from collections import defaultdict

    buckets: dict[int, list] = defaultdict(list)
    for card in cards:
        buckets[key_fn(card)].append(card)

    result = []
    while buckets:
        empty_keys = []
        for k in list(buckets.keys()):
            result.append(buckets[k].pop(0))
            if not buckets[k]:
                empty_keys.append(k)
        for k in empty_keys:
            del buckets[k]
    return result


@router.get("/due")
def get_due_cards(
    curriculum_id: int | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    interleave: bool = Query(True),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[CardRead]:
    """Get cards due for review.

    With interleave=true (default), cards are round-robined across curricula so
    adjacent cards test different topics — improves long-term retention.
    With interleave=false, sorted by urgency (most overdue first).
    """
    now = utcnow()
    q = select(ReviewCard).where(
        ReviewCard.user_id == user.id,
        ReviewCard.due <= now,
    )
    if curriculum_id:
        q = q.where(ReviewCard.curriculum_id == curriculum_id)
    q = q.order_by(col(ReviewCard.due).asc()).limit(limit)

    cards = list(db.exec(q).all())

    if interleave and not curriculum_id:
        cards = _interleave(cards, lambda c: c.curriculum_id)

    curriculum_cache: dict[int, str] = {}
    results = []
    for card in cards:
        if card.curriculum_id not in curriculum_cache:
            c = db.get(Curriculum, card.curriculum_id)
            curriculum_cache[card.curriculum_id] = c.title if c else "Unknown"

        item = card.last_item
        if not item:
            item = _find_item_for_objective(db, user.id, card.curriculum_id, card.objective)
            if item:
                card.last_item = item
                db.add(card)

        results.append(_card_to_read(card, curriculum_cache[card.curriculum_id], item))

    if any(c.last_item for c in cards):
        db.commit()

    return results


@router.get("/cards")
def list_cards(
    curriculum_id: int | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[CardRead]:
    """List all review cards for the user."""
    q = select(ReviewCard).where(ReviewCard.user_id == user.id)
    if curriculum_id:
        q = q.where(ReviewCard.curriculum_id == curriculum_id)
    q = q.order_by(col(ReviewCard.due).asc())

    cards = db.exec(q).all()
    curriculum_cache: dict[int, str] = {}
    results = []
    for card in cards:
        if card.curriculum_id not in curriculum_cache:
            c = db.get(Curriculum, card.curriculum_id)
            curriculum_cache[card.curriculum_id] = c.title if c else "Unknown"
        results.append(_card_to_read(card, curriculum_cache[card.curriculum_id]))

    return results


@router.post("/{card_id}/review")
def submit_review(
    card_id: int,
    payload: ReviewSubmit,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> ReviewResult:
    """Submit a manual FSRS rating (1-4) for a card."""
    card = db.get(ReviewCard, card_id)
    if not card or card.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found")

    rating = max(1, min(4, payload.rating))
    now = utcnow()

    state = CardState(
        difficulty=card.difficulty,
        stability=card.stability,
        reps=card.reps,
        lapses=card.lapses,
        last_review=card.last_review,
        due=card.due,
    )
    result = schedule(state, rating, now)

    card.difficulty = result.difficulty
    card.stability = result.stability
    card.interval_days = result.interval_days
    card.due = result.due
    card.reps = result.reps
    card.lapses = result.lapses
    card.last_review = now
    card.total_reviews += 1
    if rating >= 3:
        card.total_correct += 1
    card.updated_at = now
    db.add(card)
    db.commit()

    return ReviewResult(
        card_id=card.id,
        new_difficulty=result.difficulty,
        new_stability=result.stability,
        interval_days=result.interval_days,
        due=result.due.isoformat(),
        correct=rating >= 3,
        rating=rating,
    )


@router.post("/{card_id}/answer")
def submit_answer(
    card_id: int,
    payload: AnswerSubmit,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> ReviewResult:
    """Submit an MCQ answer — auto-grades and derives FSRS rating."""
    card = db.get(ReviewCard, card_id)
    if not card or card.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found")

    item = card.last_item
    if not item:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No question loaded for this card"
        )

    correct = payload.chosen == item.get("answer_index")
    now = utcnow()

    elapsed_days = (now - card.last_review).total_seconds() / 86400 if card.last_review else 0
    rating = rating_from_correctness(correct, elapsed_days, card.stability)

    state = CardState(
        difficulty=card.difficulty,
        stability=card.stability,
        reps=card.reps,
        lapses=card.lapses,
        last_review=card.last_review,
        due=card.due,
    )
    result = schedule(state, rating, now)

    card.difficulty = result.difficulty
    card.stability = result.stability
    card.interval_days = result.interval_days
    card.due = result.due
    card.reps = result.reps
    card.lapses = result.lapses
    card.last_review = now
    card.total_reviews += 1
    if correct:
        card.total_correct += 1
    card.updated_at = now

    # Rotate to a different question for next review
    new_item = _find_item_for_objective(db, user.id, card.curriculum_id, card.objective)
    if new_item and new_item.get("question") != item.get("question"):
        card.last_item = new_item

    db.add(card)
    db.commit()

    return ReviewResult(
        card_id=card.id,
        new_difficulty=result.difficulty,
        new_stability=result.stability,
        interval_days=result.interval_days,
        due=result.due.isoformat(),
        correct=correct,
        rating=rating,
    )


@router.get("/stats")
def get_srs_stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SRSStats:
    """Aggregate SRS stats for the dashboard."""
    now = utcnow()
    today_end = now.replace(hour=23, minute=59, second=59)
    from datetime import timedelta

    week_end = now + timedelta(days=7)

    cards = db.exec(select(ReviewCard).where(ReviewCard.user_id == user.id)).all()

    if not cards:
        return SRSStats(
            total_cards=0,
            due_now=0,
            due_today=0,
            due_week=0,
            avg_stability=0,
            avg_difficulty=0,
            total_reviews=0,
            total_lapses=0,
            retention_rate=0,
            cards_by_curriculum=[],
        )

    due_now = sum(1 for c in cards if c.due <= now)
    due_today = sum(1 for c in cards if c.due <= today_end)
    due_week = sum(1 for c in cards if c.due <= week_end)
    total_reviews = sum(c.total_reviews for c in cards)
    total_correct = sum(c.total_correct for c in cards)
    total_lapses = sum(c.lapses for c in cards)
    active = [c for c in cards if c.reps > 0]

    by_curriculum: dict[int, dict] = {}
    curriculum_cache: dict[int, str] = {}
    for c in cards:
        if c.curriculum_id not in curriculum_cache:
            cur = db.get(Curriculum, c.curriculum_id)
            curriculum_cache[c.curriculum_id] = cur.title if cur else "Unknown"
        bucket = by_curriculum.setdefault(
            c.curriculum_id,
            {
                "curriculum_id": c.curriculum_id,
                "title": curriculum_cache[c.curriculum_id],
                "total": 0,
                "due": 0,
                "avg_stability": 0.0,
            },
        )
        bucket["total"] += 1
        if c.due <= now:
            bucket["due"] += 1
        bucket["avg_stability"] += c.stability

    for b in by_curriculum.values():
        if b["total"]:
            b["avg_stability"] = round(b["avg_stability"] / b["total"], 1)

    return SRSStats(
        total_cards=len(cards),
        due_now=due_now,
        due_today=due_today,
        due_week=due_week,
        avg_stability=round(sum(c.stability for c in active) / len(active), 1) if active else 0,
        avg_difficulty=round(sum(c.difficulty for c in active) / len(active), 1) if active else 0,
        total_reviews=total_reviews,
        total_lapses=total_lapses,
        retention_rate=round(total_correct / total_reviews * 100, 1) if total_reviews else 0,
        cards_by_curriculum=list(by_curriculum.values()),
    )


def upsert_cards_from_assessment(db: Session, assessment: Assessment) -> int:
    """Create or update review cards from a completed assessment's performance_vector.

    Called after test grading. Returns number of cards upserted.
    """
    if not assessment.performance_vector or not assessment.curriculum_id:
        return 0

    count = 0
    now = utcnow()

    for objective, perf in assessment.performance_vector.items():
        correct = perf.get("correct", 0)
        total = perf.get("total", 0)
        if total == 0:
            continue

        card = db.exec(
            select(ReviewCard).where(
                ReviewCard.user_id == assessment.owner_id,
                ReviewCard.curriculum_id == assessment.curriculum_id,
                ReviewCard.objective == objective,
            )
        ).first()

        mastery = correct / total
        # Map aggregate mastery to a synthetic rating
        if mastery >= 0.9:
            rating = 4
        elif mastery >= 0.6:
            rating = 3
        elif mastery >= 0.3:
            rating = 2
        else:
            rating = 1

        if card:
            state = CardState(
                difficulty=card.difficulty,
                stability=card.stability,
                reps=card.reps,
                lapses=card.lapses,
                last_review=card.last_review,
                due=card.due,
            )
        else:
            card = ReviewCard(
                user_id=assessment.owner_id,
                curriculum_id=assessment.curriculum_id,
                objective=objective,
            )
            state = CardState(
                difficulty=0,
                stability=0,
                reps=0,
                lapses=0,
                last_review=None,
                due=now,
            )

        result = schedule(state, rating, now)
        card.difficulty = result.difficulty
        card.stability = result.stability
        card.interval_days = result.interval_days
        card.due = result.due
        card.reps = result.reps
        card.lapses = result.lapses
        card.last_review = now
        card.total_reviews += total
        card.total_correct += correct
        card.updated_at = now

        # Cache a relevant item for review
        item = _find_item_for_objective(
            db, assessment.owner_id, assessment.curriculum_id, objective
        )
        if item:
            card.last_item = item

        db.add(card)
        count += 1

    db.commit()
    return count
