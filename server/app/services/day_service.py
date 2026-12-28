"""Flow 2 (The Day): ranking, energy pricing & calibration, check-up, and close-out.

Implements SRS v1.4 FR-DAY-01..22 and AC-DAY-01..09.
Every query on Flow 2 tables is strictly scoped by non-null `account_id` (FR-ACC-01).
Interim behaviours for TBD-09 (configurable per-class energy rates) and TBD-11
(close-out opens when balance is spent OR at end-of-day hour) follow SRS Table 99.
"""

from __future__ import annotations

import datetime
import re
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.day import (
    DayRecord,
    DayResizeProposal,
    EnergyCalibrationLog,
    ProfileField,
)
from app.models.state import StateLog
from app.models.task import SubBlock, Task
from app.models.user import User

# Interim configurable per-class energy rates (units per hour, TBD-09).
# Unconstrained data — NOT fixed in schema — and calibrated per account on completion (FR-DAY-07).
DEFAULT_ENERGY_RATES: dict[str, float] = {
    "deep_work": 10.0,
    "creative": 8.5,
    "standard": 6.5,
    "coordination": 5.0,
    "admin": 4.5,
    "routine": 4.0,
}

DEFAULT_RANKING_WEIGHTS: dict[str, float] = {
    "urgency": 0.35,
    "feasibility": 0.40,
    "effort": 0.15,
    "interest": 0.10,
}

DEFAULT_END_OF_DAY_HOUR = 21
DEFAULT_DAILY_BALANCE = 70

_LOW_ENERGY_HINTS = (
    "rough night", "slept badly", "bad sleep", "didn't sleep", "no sleep",
    "running on nothing", "exhausted", "drained", "tired", "wiped", "burnt",
    "burned out", "low", "nothing", "barely", "awful", "terrible",
    "تعبان", "مرهق", "منمتش", "نوم وحش", "فصلان", "مافيش طاقة", "قليل",
)
_HIGH_ENERGY_HINTS = (
    "great", "energized", "strong", "ready", "good sleep", "slept well",
    "full", "high", "sharp", "focused", "fresh", "solid",
    "تمام", "كويس جدا", "مليان طاقة", "مرتاح", "يوم كامل", "عالي",
)

_INTENSITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "deep_work": (
        "write", "essay", "thesis", "research", "architect", "debug", "code",
        "implement", "design", "study", "analysis", "report", "algorithm", "exam",
        "بحث", "كتابة", "برمجة", "مذاكرة", "تقرير",
    ),
    "creative": (
        "draft", "brainstorm", "sketch", "slides", "presentation", "video", "story",
        "تصميم", "عرض",
    ),
    "coordination": (
        "email", "reply", "call", "meet", "sync", "accountant", "landlord",
        "message", "ping", "follow up", "schedule", "chat", "ask",
        "إيميل", "ايميل", "مكالمة", "اجتماع", "رد على",
    ),
    "admin": (
        "invoice", "tax", "form", "receipt", "bank", "pay", "rent", "renew",
        "فاتورة", "دفع", "إيجار",
    ),
    "routine": (
        "clean", "groceries", "laundry", "tidy", "desk", "water", "dishes",
        "تنظيف", "مشتريات",
    ),
}


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Profile facets (ERD Table 10 `profile_fields`, scoped by account_id)
# ---------------------------------------------------------------------------

def get_profile_facet(db: Session, account_id: int, facet: str, default: Any) -> Any:
    row = (
        db.query(ProfileField)
        .filter(ProfileField.account_id == account_id, ProfileField.facet == facet)
        .first()
    )
    if row is None or row.value is None:
        return default
    return row.value


def set_profile_facet(
    db: Session,
    account_id: int,
    facet: str,
    value: Any,
    source: str = "edit",
    provisional_days: Optional[int] = None,
) -> ProfileField:
    now = _utcnow_naive()
    provisional_until = (
        now + datetime.timedelta(days=provisional_days) if provisional_days else None
    )
    row = (
        db.query(ProfileField)
        .filter(ProfileField.account_id == account_id, ProfileField.facet == facet)
        .first()
    )
    if row is None:
        row = ProfileField(
            account_id=account_id,
            facet=facet,
            value=value,
            source=source,
            recorded_at=now,
            provisional_until=provisional_until,
        )
        db.add(row)
    else:
        row.value = value
        row.source = source
        row.recorded_at = now
        row.provisional_until = provisional_until
    db.commit()
    db.refresh(row)
    return row


def get_ranking_weights(db: Session, account_id: int) -> dict[str, float]:
    raw = get_profile_facet(db, account_id, "ranking_weights", None)
    weights = dict(DEFAULT_RANKING_WEIGHTS)
    if isinstance(raw, dict):
        for k in weights:
            if k in raw:
                try:
                    weights[k] = max(0.0, float(raw[k]))
                except (TypeError, ValueError):
                    pass
    total = sum(weights.values())
    if total <= 0:
        return dict(DEFAULT_RANKING_WEIGHTS)
    return {k: round(v / total, 4) for k, v in weights.items()}


def update_ranking_weights(
    db: Session, account_id: int, updates: dict[str, float]
) -> dict[str, float]:
    current = get_ranking_weights(db, account_id)
    for key in ("urgency", "feasibility", "effort", "interest"):
        if key in updates and updates[key] is not None:
            current[key] = max(0.0, float(updates[key]))
    total = sum(current.values())
    if total <= 0:
        current = dict(DEFAULT_RANKING_WEIGHTS)
    else:
        current = {k: round(v / total, 4) for k, v in current.items()}
    set_profile_facet(db, account_id, "ranking_weights", current, source="edit")
    return current


def get_profile_interests(db: Session, account_id: int) -> list[str]:
    raw = get_profile_facet(db, account_id, "interests", [])
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip()]
    return []


def get_energy_rates(db: Session, account_id: int) -> dict[str, float]:
    raw = get_profile_facet(db, account_id, "energy_rates", None)
    rates = dict(DEFAULT_ENERGY_RATES)
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                rates[str(k).strip().lower()] = max(0.5, float(v))
            except (TypeError, ValueError):
                pass
    return rates


def get_end_of_day_hour(db: Session, account_id: int, user: Optional[User] = None) -> int:
    val = get_profile_facet(db, account_id, "end_of_day_hour", None)
    if isinstance(val, int) and 0 <= val <= 23:
        return val
    if user and user.wake_time_pref:
        # Derive a natural 14-hour active window from wake time if not explicitly set (TBD-11 interim)
        return min(23, (user.wake_time_pref.hour + 14) % 24 or 21)
    return DEFAULT_END_OF_DAY_HOUR


# ---------------------------------------------------------------------------
# Energy Pricing & Calibration (FR-DAY-05..09, AC-DAY-02, AC-DAY-03, TBD-09)
# ---------------------------------------------------------------------------

def infer_intensity_class(title: str = "", raw_text: str = "", interest_tag: Optional[str] = None) -> str:
    """Infer an unconstrained intensity class label from work nature (never a fixed 60 placeholder)."""
    blob = f"{title or ''} {raw_text or ''} {interest_tag or ''}".lower()
    for cls_name, keywords in _INTENSITY_KEYWORDS.items():
        if any(kw in blob for kw in keywords):
            return cls_name
    return "standard"


def normalize_intensity_class(intensity_class: Optional[str], title: str = "", raw_text: str = "", interest_tag: Optional[str] = None) -> str:
    cleaned = (intensity_class or "").strip().lower().replace(" ", "_").replace("-", "_")
    if cleaned:
        return cleaned[:64]
    return infer_intensity_class(title=title, raw_text=raw_text, interest_tag=interest_tag)


def estimate_energy_price(
    db: Session,
    account_id: int,
    estimated_hours: float,
    intensity_class: Optional[str] = None,
    title: str = "",
    raw_text: str = "",
    interest_tag: Optional[str] = None,
) -> tuple[int, str]:
    """FR-DAY-06 / FR-DAY-08 / AC-DAY-02: price = duration * calibrated rate(intensity_class)."""
    cls = normalize_intensity_class(intensity_class, title=title, raw_text=raw_text, interest_tag=interest_tag)
    rates = get_energy_rates(db, account_id)
    rate = rates.get(cls, rates.get("standard", 6.5))
    hours = max(0.1, float(estimated_hours or 0.5))
    price = max(1, int(round(hours * rate)))
    return price, cls


def get_task_price_and_class(db: Session, account_id: int, task: Task) -> tuple[int, str]:
    """Return a task's real integer energy price and intensity class (never fixed 60)."""
    cls = normalize_intensity_class(
        task.intensity_class,
        title=task.title,
        raw_text=task.raw_source_text or "",
        interest_tag=task.interest_tag,
    )
    if task.energy_price is not None and task.energy_price > 0:
        return int(task.energy_price), cls
    return estimate_energy_price(
        db,
        account_id,
        estimated_hours=task.estimated_hours or 1.0,
        intensity_class=cls,
        title=task.title,
        raw_text=task.raw_source_text or "",
        interest_tag=task.interest_tag,
    )


def record_actual_energy_cost(
    db: Session,
    account_id: int,
    *,
    task: Task,
    actual_cost: int,
    sub_block: Optional[SubBlock] = None,
    day: Optional[datetime.date] = None,
) -> dict[str, Any]:
    """FR-DAY-07 / AC-DAY-03: record actual completion cost, spend balance, and calibrate comparable work."""
    target_day = day or datetime.date.today()
    estimated_cost, cls = get_task_price_and_class(db, account_id, task)
    if sub_block is not None and task.sub_blocks:
        total_mins = sum(max(1, b.duration_minutes) for b in task.sub_blocks)
        share_est = max(1, int(round(estimated_cost * (sub_block.duration_minutes / max(1, total_mins)))))
        duration_minutes = max(1, int(sub_block.duration_minutes))
    else:
        share_est = max(1, estimated_cost)
        duration_minutes = max(15, int(round((task.estimated_hours or 1.0) * 60)))

    actual = max(1, int(actual_cost))

    # Update the completed record itself (FR-DAY-07)
    if sub_block is not None:
        sub_block.actual_cost = actual
    else:
        task.energy_price = actual
        task.intensity_class = cls

    # Append calibration log row (account_id non-null)
    log_row = EnergyCalibrationLog(
        account_id=account_id,
        task_id=task.id,
        sub_block_id=sub_block.id if sub_block is not None else None,
        intensity_class=cls,
        estimated_cost=share_est,
        actual_cost=actual,
        duration_minutes=duration_minutes,
    )
    db.add(log_row)

    # Calibrate the per-class rate for comparable future work (FR-DAY-07, AC-DAY-03)
    rates = get_energy_rates(db, account_id)
    old_rate = rates.get(cls, rates.get("standard", 6.5))
    ratio = actual / float(max(1, share_est))
    # Smooth 50/50 adaptation so actual > estimated ALWAYS raises the rate & actual < estimated lowers it
    new_rate = round(max(1.0, min(40.0, old_rate * (0.5 + 0.5 * ratio))), 3)
    if actual > share_est and new_rate <= old_rate:
        new_rate = round(old_rate + 0.5, 3)
    elif actual < share_est and new_rate >= old_rate:
        new_rate = round(max(1.0, old_rate - 0.5), 3)
    rates[cls] = new_rate
    set_profile_facet(db, account_id, "energy_rates", rates, source="observed")

    # Spend from today's DayRecord (FR-DAY-05, FR-DAY-14, FR-DAY-20)
    record = get_or_create_day_record(db, account_id, target_day)
    record.balance_spent = int(record.balance_spent or 0) + actual
    db.commit()
    db.refresh(record)

    remaining = max(0, int(record.balance_set) - int(record.balance_spent))
    return {
        "intensity_class": cls,
        "estimated_cost": share_est,
        "actual_cost": actual,
        "old_rate": old_rate,
        "new_rate": new_rate,
        "balance_set": record.balance_set,
        "balance_spent": record.balance_spent,
        "balance_remaining": remaining,
        "closeout_should_open": record.balance_spent >= record.balance_set,
    }


# ---------------------------------------------------------------------------
# DayRecord (ERD Table 12 `day_record`, composite PK (account_id, day))
# ---------------------------------------------------------------------------

def get_or_create_day_record(
    db: Session,
    account_id: int,
    day: Optional[datetime.date] = None,
    user: Optional[User] = None,
) -> DayRecord:
    target_day = day or datetime.date.today()
    record = (
        db.query(DayRecord)
        .filter(DayRecord.account_id == account_id, DayRecord.day == target_day)
        .first()
    )
    if record is None:
        eod = get_end_of_day_hour(db, account_id, user=user)
        record = DayRecord(
            account_id=account_id,
            day=target_day,
            balance_set=DEFAULT_DAILY_BALANCE,
            balance_spent=0,
            checkup_status="open",
            closeout_outcome=None,
            end_of_day_hour=eod,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
    return record


def should_open_closeout(record: DayRecord, now: Optional[datetime.datetime] = None) -> tuple[bool, Optional[str]]:
    """TBD-11 interim: opens when balance is spent OR when end-of-day hour is reached."""
    if record.closeout_outcome == "accepted":
        return False, "already_closed"
    if int(record.balance_spent or 0) >= int(record.balance_set or 0):
        return True, "balance_spent"
    current = now or datetime.datetime.now()
    eod_hour = record.end_of_day_hour if record.end_of_day_hour is not None else DEFAULT_END_OF_DAY_HOUR
    if current.hour >= eod_hour and record.closeout_outcome != "continued":
        return True, "end_of_day_hour"
    return False, None


# ---------------------------------------------------------------------------
# Ranking Engine (FR-DAY-01..04, AC-DAY-01)
# ---------------------------------------------------------------------------

def _compute_urgency(deadline: Optional[datetime.datetime], now: datetime.datetime) -> tuple[float, bool]:
    if deadline is None:
        return 0.0, False
    dl = deadline.replace(tzinfo=None) if deadline.tzinfo else deadline
    now_n = now.replace(tzinfo=None) if now.tzinfo else now
    hours_left = (dl - now_n).total_seconds() / 3600.0
    due_today = dl.date() <= now_n.date() or hours_left <= 24.0
    if hours_left <= 24.0:
        return 1.0, True
    # Smooth decay over 14 days
    horizon = 14.0 * 24.0
    score = max(0.05, min(1.0, 1.0 - ((hours_left - 24.0) / horizon)))
    return round(score, 4), due_today


def _compute_feasibility(price: int, balance_remaining: int) -> tuple[float, bool]:
    if balance_remaining <= 0:
        return 0.05, False
    if price <= balance_remaining:
        # Fits cleanly inside remaining balance; modest preference for comfortable headroom
        headroom = 1.0 - (price / float(max(1, balance_remaining))) * 0.25
        return round(max(0.75, min(1.0, headroom)), 4), True
    # Cannot be finished with today's remaining balance (FR-DAY-04)
    deficit_ratio = balance_remaining / float(max(1, price))
    return round(max(0.02, min(0.15, deficit_ratio * 0.15)), 4), False


def _compute_effort_factor(estimated_hours: float) -> float:
    hrs = max(0.25, float(estimated_hours or 1.0))
    return round(1.0 / (1.0 + hrs / 2.0), 4)


def _compute_interest_factor(
    task: Task, profile_interests: list[str]
) -> tuple[Optional[float], bool]:
    """FR-DAY-03: unknown interest returns (None, False) — NEVER treated as novel."""
    if task.interest_score is not None:
        return round(max(0.0, min(1.0, float(task.interest_score))), 4), True
    tag = (task.interest_tag or "").strip().lower()
    if tag and profile_interests:
        if any(tag == p or tag in p or p in tag for p in profile_interests):
            return 1.0, True
    return None, False


def _build_rank_reason(
    *,
    due_today: bool,
    deadline: Optional[datetime.datetime],
    fits_today: bool,
    price: int,
    balance_remaining: int,
    interest_known: bool,
    interest_score: Optional[float],
    language: str = "en",
) -> str:
    is_ar = (language or "en").lower().startswith("ar")
    if is_ar:
        if due_today and fits_today:
            return f"معاده النهارده ومناسب لطاقتك الباقية ({price} من {balance_remaining})."
        if due_today and not fits_today:
            return f"معاده النهارده، لكنه محتاج {price} طاقة وأكبر من الباقي ({balance_remaining})."
        if fits_today and deadline is not None:
            return f"يناسب الباقي من يومك ({price} طاقة) وله ميعاد قريب."
        if fits_today:
            return f"يناسب الباقي من يومك ({price} طاقة) وممكن تخلصه بهدوء."
        return f"محتاج {price} طاقة — أكبر من الباقي النهارده ({balance_remaining})."

    if due_today and fits_today:
        return f"Due today, and it fits inside the {balance_remaining} energy you have left ({price} energy)."
    if due_today and not fits_today:
        return f"Due today, but costs {price} energy — more than the {balance_remaining} left today."
    if fits_today and interest_known and (interest_score or 0) >= 0.7:
        return f"Fits today's remaining balance ({price} of {balance_remaining}) and matches your interests."
    if fits_today and deadline is not None:
        return f"Fits inside what is left today ({price} of {balance_remaining}) with an upcoming deadline."
    if fits_today:
        return f"Fits comfortably inside today's remaining {balance_remaining} energy."
    return f"Costs {price} energy, which exceeds the {balance_remaining} remaining today."


def rank_tasks_for_day(
    db: Session,
    account_id: int,
    *,
    day: Optional[datetime.date] = None,
    now: Optional[datetime.datetime] = None,
    language: str = "en",
) -> dict[str, Any]:
    """Compute ranked tasks, plain reasons, balance summary, and arithmetic scratch-note (FR-DAY-01..09)."""
    target_day = day or datetime.date.today()
    current_now = now or datetime.datetime.now()
    record = get_or_create_day_record(db, account_id, target_day)
    weights = get_ranking_weights(db, account_id)
    profile_interests = get_profile_interests(db, account_id)
    balance_remaining = max(0, int(record.balance_set) - int(record.balance_spent))

    pending_tasks = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "pending",
            Task.deleted_at.is_(None),
        )
        .all()
    )

    ranked_items: list[dict[str, Any]] = []
    for task in pending_tasks:
        price, intensity_cls = get_task_price_and_class(db, account_id, task)
        urgency, due_today = _compute_urgency(task.deadline, current_now)
        feasibility, fits_today = _compute_feasibility(price, balance_remaining)
        effort = _compute_effort_factor(task.estimated_hours or 1.0)
        interest_val, interest_known = _compute_interest_factor(task, profile_interests)

        # FR-DAY-03: if interest is unknown, redistribute its weight over known factors (not novelty!)
        if interest_known and interest_val is not None:
            total_score = (
                weights["urgency"] * urgency
                + weights["feasibility"] * feasibility
                + weights["effort"] * effort
                + weights["interest"] * interest_val
            )
        else:
            known_w = weights["urgency"] + weights["feasibility"] + weights["effort"]
            if known_w <= 0:
                total_score = 0.0
            else:
                total_score = (
                    (weights["urgency"] / known_w) * urgency
                    + (weights["feasibility"] / known_w) * feasibility
                    + (weights["effort"] / known_w) * effort
                )

        pending_blocks = sorted(
            [b for b in (task.sub_blocks or []) if b.status == "pending"],
            key=lambda b: b.sequence,
        )
        first_block = pending_blocks[0] if pending_blocks else None
        reason = _build_rank_reason(
            due_today=due_today,
            deadline=task.deadline,
            fits_today=fits_today,
            price=price,
            balance_remaining=balance_remaining,
            interest_known=interest_known,
            interest_score=interest_val,
            language=language,
        )

        ranked_items.append({
            "task_id": task.id,
            "title": task.title,
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "due_today": due_today,
            "hard_deadline": bool(task.hard_deadline),
            "estimated_hours": task.estimated_hours,
            "energy_price": price,
            "intensity_class": intensity_cls,
            "interest_tag": task.interest_tag,
            "interest_known": interest_known,
            "fits_today": fits_today,
            "rank_score": round(total_score * 100.0, 2),
            "factors": {
                "urgency": urgency,
                "feasibility": feasibility,
                "effort": effort,
                "interest": interest_val,
            },
            "rank_reason": reason,
            "first_block": (
                {
                    "sub_block_id": first_block.id,
                    "title": first_block.title or task.title,
                    "duration_minutes": first_block.duration_minutes,
                    "scheduled_date": first_block.scheduled_date.isoformat(),
                }
                if first_block
                else None
            ),
            "pending_blocks_count": len(pending_blocks),
            "total_blocks_count": len(task.sub_blocks or []),
        })

    ranked_items.sort(key=lambda item: (-item["rank_score"], item["energy_price"], item["task_id"]))

    affordable = [it for it in ranked_items if it["fits_today"]]
    top = ranked_items[0] if ranked_items else None
    second = ranked_items[1] if len(ranked_items) > 1 else None
    top_reason = top["rank_reason"] if top else (
        "No open tasks waiting right now." if not (language or "en").startswith("ar") else "مافيش مهام مفتوحة دلوقتي."
    )

    arithmetic_preview = None
    if top is not None:
        after_top = balance_remaining - top["energy_price"]
        arithmetic_preview = {
            "balance_remaining": balance_remaining,
            "top_task_title": top["title"],
            "top_task_price": top["energy_price"],
            "after_top_remaining": after_top,
            "fits_top": top["fits_today"],
            "second_task_title": second["title"] if second else None,
            "second_task_price": second["energy_price"] if second else None,
        }

    closeout_open, closeout_trigger = should_open_closeout(record, now=current_now)

    pending_proposal = (
        db.query(DayResizeProposal)
        .filter(
            DayResizeProposal.account_id == account_id,
            DayResizeProposal.day == target_day,
            DayResizeProposal.status == "pending",
        )
        .order_by(DayResizeProposal.created_at.desc())
        .first()
    )

    return {
        "day": target_day.isoformat(),
        "day_record": serialize_day_record(record),
        "balance_set": record.balance_set,
        "balance_spent": record.balance_spent,
        "balance_remaining": balance_remaining,
        "affordable_count": len(affordable),
        "closeout_should_open": closeout_open,
        "closeout_trigger": closeout_trigger,
        "ranking_weights": weights,
        "energy_rates": get_energy_rates(db, account_id),
        "top_reason": top_reason,
        "arithmetic_preview": arithmetic_preview,
        "pending_resize_proposal": serialize_resize_proposal(pending_proposal) if pending_proposal else None,
        "ranked_tasks": ranked_items,
    }


def serialize_day_record(record: DayRecord) -> dict[str, Any]:
    remaining = max(0, int(record.balance_set) - int(record.balance_spent))
    return {
        "account_id": record.account_id,
        "day": record.day.isoformat(),
        "balance_set": record.balance_set,
        "balance_spent": record.balance_spent,
        "balance_remaining": remaining,
        "checkup_status": record.checkup_status,
        "checkup_answers": record.checkup_answers,
        "closeout_outcome": record.closeout_outcome,
        "completed_summary": record.completed_summary,
        "moved": record.moved,
        "end_of_day_hour": record.end_of_day_hour,
    }


def serialize_resize_proposal(prop: DayResizeProposal) -> dict[str, Any]:
    return {
        "id": prop.id,
        "account_id": prop.account_id,
        "day": prop.day.isoformat(),
        "reason": prop.reason,
        "proposed_balance": prop.proposed_balance,
        "proposed_moves": list(prop.proposed_moves or []),
        "status": prop.status,
        "created_at": prop.created_at.isoformat() if prop.created_at else None,
        "resolved_at": prop.resolved_at.isoformat() if prop.resolved_at else None,
    }


# ---------------------------------------------------------------------------
# Morning Check-up (FR-DAY-10..14, AC-DAY-04, AC-DAY-05, AC-DAY-06)
# ---------------------------------------------------------------------------

def _classify_checkup_answer(answer_text: Optional[str], level: Optional[str]) -> tuple[str, int, int]:
    """Map answer text or choice into (tier, daily_balance, mood_1_to_5)."""
    lv = (level or "").strip().lower()
    if lv in {"low", "rough", "small"}:
        return "low", 35, 2
    if lv in {"medium", "steady", "some", "normal"}:
        return "medium", 70, 3
    if lv in {"high", "full", "strong"}:
        return "high", 100, 5

    txt = (answer_text or "").strip().lower()
    if any(h in txt for h in _LOW_ENERGY_HINTS):
        return "low", 35, 2
    if any(h in txt for h in _HIGH_ENERGY_HINTS):
        return "high", 100, 5
    # Check explicit numeric balance if the user wrote a number like "50"
    m = re.search(r"\b(\d{2,3})\b", txt)
    if m:
        val = max(15, min(120, int(m.group(1))))
        tier = "low" if val <= 45 else ("high" if val >= 85 else "medium")
        mood = 2 if tier == "low" else (5 if tier == "high" else 3)
        return tier, val, mood
    return "medium", 70, 3


def get_checkup_prompt(db: Session, account_id: int, user: User, day: Optional[datetime.date] = None) -> dict[str, Any]:
    target_day = day or datetime.date.today()
    record = get_or_create_day_record(db, account_id, target_day, user=user)
    is_ar = (user.language or "en").lower().startswith("ar")
    question = "إنت عندك قد إيه النهارده؟" if is_ar else "Morning. How much do you have today, honestly?"
    choices = (
        [
            {"id": "low", "label": "مش كتير", "hint": "نخلّي اليوم خفيف على قدّك", "balance": 35},
            {"id": "medium", "label": "كام ساعة كويسة", "hint": "يوم متوازن بدون ضغط", "balance": 70},
            {"id": "high", "label": "يوم كامل تقريباً", "hint": "عندك مساحة كويسة النهارده", "balance": 100},
        ]
        if is_ar
        else [
            {"id": "low", "label": "Not much today", "hint": "Keep the day light and gentle", "balance": 35},
            {"id": "medium", "label": "A few good hours", "hint": "A steady, realistic day", "balance": 70},
            {"id": "high", "label": "Pretty full tank", "hint": "Room for heavier work today", "balance": 100},
        ]
    )
    pending_proposal = (
        db.query(DayResizeProposal)
        .filter(
            DayResizeProposal.account_id == account_id,
            DayResizeProposal.day == target_day,
            DayResizeProposal.status == "pending",
        )
        .order_by(DayResizeProposal.created_at.desc())
        .first()
    )
    from app.services import conversation_engine
    engine_qs = [
        conversation_engine.render_question_payload(
            q,
            language=user.language,
            spoken_language=user.spoken_language,
            answers_so_far={},
        )
        for q in conversation_engine.question_registry.get_for_depth("checkup")
    ]
    return {
        "day": target_day.isoformat(),
        "wake_time": user.wake_time_pref.strftime("%H:%M") if user.wake_time_pref else "07:30",
        "checkup_status": record.checkup_status,
        "already_answered_today": record.checkup_status == "done",
        "question": question,
        "choices": choices,
        "engine_questions": engine_qs,
        "day_record": serialize_day_record(record),
        "pending_resize_proposal": serialize_resize_proposal(pending_proposal) if pending_proposal else None,
    }


def submit_checkup(
    db: Session,
    account_id: int,
    user: User,
    *,
    answer_text: Optional[str] = None,
    level: Optional[str] = None,
    balance_override: Optional[int] = None,
    day: Optional[datetime.date] = None,
    llm_client: Optional[Any] = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """FR-DAY-10..14 / AC-DAY-04..06: conversational check-up (model ON or OFF), repeatable as correction."""
    target_day = day or datetime.date.today()
    record = get_or_create_day_record(db, account_id, target_day, user=user)
    was_correction = record.checkup_status == "done"

    tier, inferred_balance, mood_score = _classify_checkup_answer(answer_text, level)
    balance_set = max(10, min(150, int(balance_override))) if balance_override is not None else inferred_balance

    is_ar = (user.language or "en").lower().startswith("ar")
    driven_by = "scripted"
    reply: Optional[str] = None
    if use_llm and llm_client is not None and (answer_text or "").strip():
        try:
            prompt = (
                "The user just answered their morning energy check-up for an ADHD desk companion. "
                f"User answer: {(answer_text or '').strip()!r}. "
                f"Their daily energy balance is set to {balance_set}. "
                "Reply in ONE warm, calm, non-judgmental sentence (no exclamation marks, no guilt, no follow-up questions). "
                + ("Reply in warm Egyptian Arabic." if is_ar else "Reply in plain English.")
            )
            generated = llm_client.chat(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are a calm, brief companion setting today's energy balance.",
                max_tokens=80,
            )
            if generated and generated.strip():
                reply = generated.strip()
                driven_by = "model"
        except Exception:
            reply = None

    if not reply:
        if is_ar:
            reply = {
                "low": f"تمام، خلّينا اليوم على {balance_set} طاقة — هتمشي بهدوء ومن غير ضغط.",
                "medium": f"حلو، يومك على {balance_set} طاقة. نبدأ بأكتر حاجة مناسبة دلوقتي.",
                "high": f"جميل، يومك فيه {balance_set} طاقة النهارده.",
            }[tier]
        else:
            reply = {
                "low": f"Got it — setting today to {balance_set} energy so the day stays light.",
                "medium": f"Steady day — balance is set to {balance_set} energy.",
                "high": f"Solid tank today — balance is set to {balance_set} energy.",
            }[tier]

    # Update single DayRecord row (FR-DAY-13, FR-DAY-14, AC-DAY-06)
    history = list((record.checkup_answers or {}).get("turns", [])) if isinstance(record.checkup_answers, dict) else []
    history.append({
        "at": _utcnow_naive().isoformat(),
        "answer_text": (answer_text or "").strip() or None,
        "level": tier,
        "balance_set": balance_set,
        "driven_by": driven_by,
        "is_correction": was_correction,
    })
    record.balance_set = balance_set
    record.checkup_status = "done"
    record.checkup_answers = {
        "latest_tier": tier,
        "latest_answer": (answer_text or "").strip() or level or tier,
        "latest_reply": reply,
        "driven_by": driven_by,
        "turns": history,
    }

    # Keep legacy StateLog in sync (upsert — never 400 reject!)
    existing_sl = (
        db.query(StateLog)
        .filter(StateLog.user_id == account_id, StateLog.date == target_day)
        .first()
    )
    now_naive = _utcnow_naive()
    if existing_sl is None:
        db.add(StateLog(
            user_id=account_id,
            date=target_day,
            wake_time=None,
            startup_time=now_naive,
            mood_score=mood_score,
            computed_state_score=float(min(100, balance_set)),
        ))
    else:
        existing_sl.mood_score = mood_score
        existing_sl.computed_state_score = float(min(100, balance_set))

    db.commit()
    db.refresh(record)

    # FR-DAY-12 / AC-DAY-05: low energy proposes a smaller day — NEVER moves anything until confirmed!
    resize_proposal = None
    if tier == "low" or balance_set <= 45:
        resize_proposal = _create_resize_proposal_if_needed(
            db, account_id, target_day, balance_set, language=user.language or "en"
        )

    return {
        "day_record": serialize_day_record(record),
        "reply": reply,
        "tier": tier,
        "driven_by": driven_by,
        "is_correction": was_correction,
        "resize_proposal": serialize_resize_proposal(resize_proposal) if resize_proposal else None,
    }


def _create_resize_proposal_if_needed(
    db: Session,
    account_id: int,
    day: datetime.date,
    proposed_balance: int,
    language: str = "en",
) -> Optional[DayResizeProposal]:
    """Identify tasks/blocks that exceed the smaller balance and stage a proposal (moves NOTHING yet)."""
    pending_tasks = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "pending",
            Task.deleted_at.is_(None),
        )
        .all()
    )
    if not pending_tasks:
        return None

    tomorrow = day + datetime.timedelta(days=1)
    # Sort so smallest/most urgent stay today and heavy/overflow items are proposed for tomorrow
    priced = []
    for t in pending_tasks:
        price, cls = get_task_price_and_class(db, account_id, t)
        priced.append((t, price, cls))
    priced.sort(key=lambda pair: (pair[0].deadline or datetime.datetime.max, pair[1]))

    running = 0
    proposed_moves: list[dict[str, Any]] = []
    for task, price, cls in priced:
        if running + price <= proposed_balance and price <= proposed_balance:
            running += price
            continue
        first_pending = next((b for b in sorted(task.sub_blocks or [], key=lambda x: x.sequence) if b.status == "pending"), None)
        proposed_moves.append({
            "task_id": task.id,
            "title": task.title,
            "energy_price": price,
            "intensity_class": cls,
            "action": "defer_to_tomorrow",
            "current_date": first_pending.scheduled_date.isoformat() if first_pending else day.isoformat(),
            "proposed_date": tomorrow.isoformat(),
        })

    if not proposed_moves:
        return None

    # Supersede any prior pending proposal for today
    prev_pending = (
        db.query(DayResizeProposal)
        .filter(
            DayResizeProposal.account_id == account_id,
            DayResizeProposal.day == day,
            DayResizeProposal.status == "pending",
        )
        .all()
    )
    for old in prev_pending:
        old.status = "cancelled"
        old.resolved_at = _utcnow_naive()

    reason = (
        f"بما إن طاقتك النهارده {proposed_balance}، نقترح نأجل {len(proposed_moves)} مهام لبكرة."
        if (language or "en").lower().startswith("ar")
        else f"With {proposed_balance} energy today, we can lighten the day by moving {len(proposed_moves)} task(s) to tomorrow."
    )
    prop = DayResizeProposal(
        id=str(uuid.uuid4()),
        account_id=account_id,
        day=day,
        reason=reason,
        proposed_balance=proposed_balance,
        proposed_moves=proposed_moves,
        status="pending",
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return prop


def confirm_resize_proposal(db: Session, account_id: int, proposal_id: str) -> tuple[Optional[DayResizeProposal], Optional[str]]:
    """FR-DAY-12 / AC-DAY-05: apply confirmed day resize moves atomically."""
    prop = (
        db.query(DayResizeProposal)
        .filter(DayResizeProposal.id == proposal_id, DayResizeProposal.account_id == account_id)
        .first()
    )
    if not prop:
        return None, "Resize proposal not found."
    if prop.status != "pending":
        return prop, None

    moved_count = 0
    for move in (prop.proposed_moves or []):
        tid = move.get("task_id")
        target_date_str = move.get("proposed_date")
        if not tid or not target_date_str:
            continue
        target_date = datetime.date.fromisoformat(str(target_date_str)[:10])
        task = db.query(Task).filter(Task.id == tid, Task.user_id == account_id).first()
        if not task:
            continue
        for blk in (task.sub_blocks or []):
            if blk.status == "pending" and blk.scheduled_date <= prop.day:
                blk.scheduled_date = target_date
                moved_count += 1

    prop.status = "confirmed"
    prop.resolved_at = _utcnow_naive()
    db.commit()
    db.refresh(prop)
    return prop, None


def cancel_resize_proposal(db: Session, account_id: int, proposal_id: str) -> tuple[Optional[DayResizeProposal], Optional[str]]:
    prop = (
        db.query(DayResizeProposal)
        .filter(DayResizeProposal.id == proposal_id, DayResizeProposal.account_id == account_id)
        .first()
    )
    if not prop:
        return None, "Resize proposal not found."
    if prop.status == "pending":
        prop.status = "cancelled"
        prop.resolved_at = _utcnow_naive()
        db.commit()
        db.refresh(prop)
    return prop, None


# ---------------------------------------------------------------------------
# End-of-Day Close-out (FR-DAY-15..22, AC-DAY-06..09, TBD-11)
# ---------------------------------------------------------------------------

def _collect_day_completed_and_remaining(
    db: Session, account_id: int, day: datetime.date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Return (completed_today, remaining_open, pp_earned_today) — ALWAYS completed FIRST (FR-DAY-22)."""
    day_start = datetime.datetime.combine(day, datetime.time.min)
    day_end = datetime.datetime.combine(day, datetime.time.max)

    completed_blocks = (
        db.query(SubBlock)
        .join(Task)
        .filter(
            Task.user_id == account_id,
            SubBlock.status == "completed",
            SubBlock.completed_at >= day_start,
            SubBlock.completed_at <= day_end,
        )
        .all()
    )
    completed_tasks_direct = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "completed",
            Task.completed_at >= day_start,
            Task.completed_at <= day_end,
        )
        .all()
    )

    completed_items: list[dict[str, Any]] = []
    seen_task_ids: set[int] = set()
    for blk in completed_blocks:
        completed_items.append({
            "kind": "block",
            "task_id": blk.task_id,
            "sub_block_id": blk.id,
            "title": blk.title or blk.task.title,
            "task_title": blk.task.title,
            "duration_minutes": blk.duration_minutes,
            "actual_cost": blk.actual_cost,
        })
        seen_task_ids.add(blk.task_id)
    for t in completed_tasks_direct:
        if t.id not in seen_task_ids:
            completed_items.append({
                "kind": "task",
                "task_id": t.id,
                "title": t.title,
                "actual_cost": t.energy_price,
            })

    remaining_tasks = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "pending",
            Task.deleted_at.is_(None),
        )
        .all()
    )
    remaining_items: list[dict[str, Any]] = []
    for t in remaining_tasks:
        price, cls = get_task_price_and_class(db, account_id, t)
        pending_blocks = [b for b in (t.sub_blocks or []) if b.status == "pending"]
        remaining_items.append({
            "task_id": t.id,
            "title": t.title,
            "energy_price": price,
            "intensity_class": cls,
            "pending_blocks": len(pending_blocks),
            "completed_blocks": len([b for b in (t.sub_blocks or []) if b.status == "completed"]),
        })

    # Interim PP sum (Flow 9 replaces with append-only pp_ledger_entry)
    pp_earned_today = len(completed_items) * 20
    return completed_items, remaining_items, pp_earned_today


def get_closeout_state(
    db: Session,
    account_id: int,
    user: User,
    *,
    day: Optional[datetime.date] = None,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    """FR-DAY-15, 16, 21, 22 / AC-DAY-07: close-out preview listing completed FIRST, never requiring empty list."""
    target_day = day or datetime.date.today()
    record = get_or_create_day_record(db, account_id, target_day, user=user)
    should_open, trigger = should_open_closeout(record, now=now)
    completed, remaining, pp_earned = _collect_day_completed_and_remaining(db, account_id, target_day)

    is_ar = (user.language or "en").lower().startswith("ar")
    verdict = (
        "كفاية كده النهارده — عملت شغل كويس."
        if is_ar
        else "The day is done. You did enough today."
    )

    # Order of summary sections strictly puts completed BEFORE remaining (FR-DAY-22 / AC-DAY-07)
    sections = [
        {"section": "completed", "count": len(completed), "items": completed},
        {"section": "remaining", "count": len(remaining), "items": remaining},
    ]

    from app.services import conversation_engine
    engine_qs = [
        conversation_engine.render_question_payload(
            q,
            language=user.language,
            spoken_language=user.spoken_language,
            answers_so_far={},
        )
        for q in conversation_engine.question_registry.get_for_depth("closeout")
    ]
    return {
        "day": target_day.isoformat(),
        "should_open": should_open,
        "trigger": trigger,
        "verdict": verdict,
        "can_close": True,  # FR-DAY-21: never requires task list to be empty
        "sections_order": ["completed", "remaining"],
        "sections": sections,
        "completed": completed,
        "remaining": remaining,
        "pp_earned_today": pp_earned,
        "engine_questions": engine_qs,
        "day_record": serialize_day_record(record),
    }


def continue_day_from_closeout(
    db: Session,
    account_id: int,
    user: User,
    *,
    extra_energy: int = 25,
    day: Optional[datetime.date] = None,
) -> dict[str, Any]:
    """FR-DAY-17 / AC-DAY-08: person has more energy -> raise balance, continue day, do NOT close."""
    target_day = day or datetime.date.today()
    record = get_or_create_day_record(db, account_id, target_day, user=user)
    added = max(5, min(100, int(extra_energy)))
    # Ensure balance rises above spent so day genuinely continues
    min_needed = max(int(record.balance_set), int(record.balance_spent)) + added
    record.balance_set = min_needed
    record.closeout_outcome = "continued"
    db.commit()
    db.refresh(record)

    is_ar = (user.language or "en").lower().startswith("ar")
    message = (
        f"تمام، زودنا رصيد النهارده لـ {record.balance_set} — كمّل على راحتك."
        if is_ar
        else f"Balance raised to {record.balance_set}. The day stays open."
    )
    return {
        "closed": False,
        "added_energy": added,
        "message": message,
        "day_record": serialize_day_record(record),
    }


def accept_closeout(
    db: Session,
    account_id: int,
    user: User,
    *,
    day: Optional[datetime.date] = None,
) -> dict[str, Any]:
    """FR-DAY-18..22 / AC-DAY-06, 07, 09: move remaining tasks/blocks to tomorrow keeping history, close day."""
    target_day = day or datetime.date.today()
    tomorrow = target_day + datetime.timedelta(days=1)
    record = get_or_create_day_record(db, account_id, target_day, user=user)
    completed, remaining, pp_earned = _collect_day_completed_and_remaining(db, account_id, target_day)

    moved_entries: list[dict[str, Any]] = []
    pending_tasks = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "pending",
            Task.deleted_at.is_(None),
        )
        .all()
    )
    for task in pending_tasks:
        moved_blocks: list[int] = []
        for blk in (task.sub_blocks or []):
            # FR-DAY-19: move pending blocks to tomorrow while preserving completed blocks & history!
            if blk.status == "pending" and blk.scheduled_date <= target_day:
                blk.scheduled_date = tomorrow
                moved_blocks.append(blk.id)
        moved_entries.append({
            "task_id": task.id,
            "title": task.title,
            "moved_to": tomorrow.isoformat(),
            "moved_block_ids": moved_blocks,
            "preserved_completed_blocks": len([b for b in (task.sub_blocks or []) if b.status == "completed"]),
        })

    record.closeout_outcome = "accepted"
    record.completed_summary = {
        "completed_count": len(completed),
        "completed": completed,
        "pp_earned": pp_earned,
        "closed_at": _utcnow_naive().isoformat(),
    }
    record.moved = moved_entries
    db.commit()
    db.refresh(record)

    is_ar = (user.language or "en").lower().startswith("ar")
    message = (
        "عملت كفاية النهارده وشغل كويس فعلاً. الباقي اتنقل لبكرة من غير ما حاجة تضيع."
        if is_ar
        else "You did enough today, and you did well. Everything left has moved quietly to tomorrow."
    )

    return {
        "closed": True,
        "message": message,
        "sections_order": ["completed", "remaining"],
        "completed": completed,
        "moved": moved_entries,
        "pp_earned_today": pp_earned,
        "day_record": serialize_day_record(record),
    }
