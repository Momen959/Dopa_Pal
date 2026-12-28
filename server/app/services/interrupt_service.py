"""Flow 3 (Interruptions) policy gate service implementing SRS v1.4 FR-INT-01..10 & AC-INT-01..05.

Single structural gate (`InterruptPolicy`):
- Exactly three classes may interrupt: `checkup`, `closeout`, `hard_deadline` (inside 24h on a task marked hard_deadline).
- Every other event (`sync_findings`, `pp_earned`, `assistant_proposal`, `orb_remark`, `overdue_task`, `reminder`)
  waits quietly in `bubble_queue_items` and NEVER opens a window, plays a sound, reaches OS notifications, or speaks on the Orb.
- Notification preferences and Focus Mode live on the server scoped by non-null `account_id`, surviving restarts.
- TBD-08 interim behaviour: bubble/in-app only; no path to the OS notification centre.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.interrupt import (
    ALLOWED_INTERRUPT_CLASSES,
    BubbleQueueItem,
    FocusModeRecord,
    InterruptEvent,
    NotificationPreference,
)
from app.models.task import Task
from app.models.user import User
from app.services import day_service

HARD_DEADLINE_WINDOW_HOURS = 24.0


def _now_naive() -> datetime.datetime:
    """Consistent local naive clock matching tasks.deadline, wake_time_pref, and day_service."""
    return datetime.datetime.now().replace(microsecond=0)


# ---------------------------------------------------------------------------
# Notification Preferences (FR-INT-05, AC-INT-03)
# ---------------------------------------------------------------------------

def get_notification_preferences(db: Session, account_id: int) -> dict[str, bool]:
    rows = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.account_id == account_id)
        .all()
    )
    by_cls = {r.cls: bool(r.enabled) for r in rows}
    return {cls: by_cls.get(cls, True) for cls in ALLOWED_INTERRUPT_CLASSES}


def set_notification_preferences(
    db: Session, account_id: int, updates: dict[str, bool]
) -> dict[str, bool]:
    now = _now_naive()
    for cls, enabled in updates.items():
        if cls not in ALLOWED_INTERRUPT_CLASSES or enabled is None:
            continue
        row = (
            db.query(NotificationPreference)
            .filter(
                NotificationPreference.account_id == account_id,
                NotificationPreference.cls == cls,
            )
            .first()
        )
        if row is None:
            db.add(NotificationPreference(
                account_id=account_id,
                cls=cls,
                enabled=bool(enabled),
                updated_at=now,
            ))
        else:
            row.enabled = bool(enabled)
            row.updated_at = now
    db.commit()
    return get_notification_preferences(db, account_id)


def is_interrupt_class_enabled(db: Session, account_id: int, cls: str) -> bool:
    if cls not in ALLOWED_INTERRUPT_CLASSES:
        return False
    prefs = get_notification_preferences(db, account_id)
    return bool(prefs.get(cls, True))


# ---------------------------------------------------------------------------
# Server-Persisted Focus Mode (FR-INT-06, FR-INT-07, AC-INT-04)
# ---------------------------------------------------------------------------

def _get_or_create_focus_row(db: Session, account_id: int) -> FocusModeRecord:
    row = (
        db.query(FocusModeRecord)
        .filter(FocusModeRecord.account_id == account_id)
        .first()
    )
    if row is None:
        row = FocusModeRecord(
            account_id=account_id,
            on=False,
            started_at=None,
            ends_at=None,
            priority_boost=1.0,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def deliver_held_interrupts(
    db: Session, account_id: int, now: Optional[datetime.datetime] = None
) -> list[InterruptEvent]:
    """FR-INT-07 / AC-INT-04: release any interrupts held while Focus Mode was active."""
    current = now or _now_naive()
    held_rows = (
        db.query(InterruptEvent)
        .filter(
            InterruptEvent.account_id == account_id,
            InterruptEvent.status == "held",
        )
        .order_by(InterruptEvent.raised_at.asc())
        .all()
    )
    delivered: list[InterruptEvent] = []
    for ev in held_rows:
        if not is_interrupt_class_enabled(db, account_id, ev.cls):
            ev.status = "suppressed"
            continue
        ev.status = "delivered"
        ev.delivered_at = current
        ev.fired_once = True
        delivered.append(ev)
    if held_rows:
        db.commit()
        for ev in delivered:
            db.refresh(ev)
    return delivered


def get_focus_mode(
    db: Session, account_id: int, now: Optional[datetime.datetime] = None
) -> tuple[FocusModeRecord, list[InterruptEvent]]:
    """Read server-persisted Focus Mode; auto-end & deliver held interrupts when ends_at passes."""
    current = now or _now_naive()
    row = _get_or_create_focus_row(db, account_id)
    released: list[InterruptEvent] = []
    if row.on and row.ends_at is not None and current >= row.ends_at:
        row.on = False
        row.ends_at = None
        row.priority_boost = 1.0
        row.updated_at = current
        db.commit()
        db.refresh(row)
        released = deliver_held_interrupts(db, account_id, now=current)
    return row, released


def set_focus_mode(
    db: Session,
    account_id: int,
    *,
    is_active: bool,
    duration_minutes: Optional[int] = None,
    now: Optional[datetime.datetime] = None,
) -> tuple[FocusModeRecord, list[InterruptEvent]]:
    current = now or _now_naive()
    row = _get_or_create_focus_row(db, account_id)
    released: list[InterruptEvent] = []
    if is_active:
        row.on = True
        row.started_at = current
        row.ends_at = (
            current + datetime.timedelta(minutes=max(1, int(duration_minutes)))
            if duration_minutes is not None
            else None
        )
        row.priority_boost = 1.25
        row.updated_at = current
        db.commit()
        db.refresh(row)
    else:
        row.on = False
        row.started_at = None
        row.ends_at = None
        row.priority_boost = 1.0
        row.updated_at = current
        db.commit()
        db.refresh(row)
        released = deliver_held_interrupts(db, account_id, now=current)
    return row, released


# ---------------------------------------------------------------------------
# Quiet Bubble Queue (FR-INT-02, 08, 09, 10, AC-INT-01, AC-INT-05)
# ---------------------------------------------------------------------------

def enqueue_bubble_item(
    db: Session,
    account_id: int,
    *,
    kind: str,
    title: str,
    body: Optional[str] = None,
    subject_id: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Place any non-interrupt event quietly into the server-persisted bubble queue.

    Never opens a window, never plays a sound, never reaches OS notifications, never speaks on the Orb.
    """
    item = BubbleQueueItem(
        item_id=str(uuid.uuid4()),
        account_id=account_id,
        kind=(kind or "info")[:48],
        title=(title or "Update").strip()[:255],
        body=(body or "").strip()[:500] or None,
        subject_id=str(subject_id)[:64] if subject_id is not None else None,
        payload_json=payload,
        status="waiting",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    waiting_count = (
        db.query(BubbleQueueItem)
        .filter(BubbleQueueItem.account_id == account_id, BubbleQueueItem.status == "waiting")
        .count()
    )
    return {
        "decision": "queued",
        "interrupt": False,
        "open_window": False,
        "play_sound": False,
        "os_notification": False,
        "orb_speak": False,
        "queue_count": waiting_count,
        "item": serialize_queue_item(item),
    }


def list_bubble_queue(
    db: Session, account_id: int, *, status: str = "waiting"
) -> list[BubbleQueueItem]:
    q = db.query(BubbleQueueItem).filter(BubbleQueueItem.account_id == account_id)
    if status != "all":
        q = q.filter(BubbleQueueItem.status == status)
    return q.order_by(BubbleQueueItem.created_at.desc()).all()


def dismiss_bubble_queue_item(
    db: Session, account_id: int, item_id: str
) -> Optional[BubbleQueueItem]:
    row = (
        db.query(BubbleQueueItem)
        .filter(BubbleQueueItem.item_id == item_id, BubbleQueueItem.account_id == account_id)
        .first()
    )
    if not row:
        return None
    row.status = "dismissed"
    row.opened_at = _now_naive()
    db.commit()
    db.refresh(row)
    return row


def clear_bubble_queue(db: Session, account_id: int) -> int:
    now = _now_naive()
    rows = (
        db.query(BubbleQueueItem)
        .filter(BubbleQueueItem.account_id == account_id, BubbleQueueItem.status == "waiting")
        .all()
    )
    for r in rows:
        r.status = "seen"
        r.opened_at = now
    if rows:
        db.commit()
    return len(rows)


# ---------------------------------------------------------------------------
# Single InterruptPolicy Gate (FR-INT-01..10)
# ---------------------------------------------------------------------------

def can_orb_speak_unprompted(
    db: Session, account_id: int, event_class: str, now: Optional[datetime.datetime] = None
) -> bool:
    """FR-INT-10 / AC-INT-05: Orb speaks unprompted ONLY for the 3 interrupt classes when Focus Mode is OFF."""
    if event_class not in ALLOWED_INTERRUPT_CLASSES:
        return False
    focus, _ = get_focus_mode(db, account_id, now=now)
    if focus.on:
        return False
    return is_interrupt_class_enabled(db, account_id, event_class)


def route_event(
    db: Session,
    account_id: int,
    *,
    kind: str,
    title: str,
    message: str,
    subject_id: Optional[int] = None,
    dedup_key: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    """Single structural gate (SRS Figure 6 / Class Diagram InterruptPolicy).

    - Non-interrupt kinds ALWAYS go to `bubble_queue_items` (zero window, sound, OS notif, or speech).
    - The 3 interrupt classes (`checkup`, `closeout`, `hard_deadline`) verify:
      1. If `hard_deadline`: task exists for `account_id`, is open, `hard_deadline=True`, and due within 24h (FR-INT-03).
      2. Dedup (`FR-INT-04`): fires at most once per `dedup_key` until acted on.
      3. Account preference enabled (`FR-INT-05`).
      4. Focus Mode (`FR-INT-06`, `FR-INT-07`): if active, stored as `status='held'` until block ends.
    """
    current = now or _now_naive()
    norm_kind = (kind or "").strip().lower()

    # Non-interrupt classes NEVER open the gate (FR-INT-01, FR-INT-02, FR-INT-09, FR-INT-10)
    if norm_kind not in ALLOWED_INTERRUPT_CLASSES:
        return enqueue_bubble_item(
            db,
            account_id,
            kind=norm_kind or "info",
            title=title,
            body=message,
            subject_id=str(subject_id) if subject_id is not None else None,
            payload=payload,
        )

    # FR-INT-03: verify hard_deadline claims against the actual task row!
    if norm_kind == "hard_deadline":
        if subject_id is None:
            return enqueue_bubble_item(db, account_id, kind="reminder", title=title, body=message, payload=payload)
        task = (
            db.query(Task)
            .filter(
                Task.id == subject_id,
                Task.user_id == account_id,
                Task.status == "pending",
                Task.deleted_at.is_(None),
            )
            .first()
        )
        if task is None or not bool(task.hard_deadline) or task.deadline is None:
            return enqueue_bubble_item(
                db,
                account_id,
                kind="reminder",
                title=title,
                body=message,
                subject_id=str(subject_id),
                payload=payload,
            )
        dl = task.deadline.replace(tzinfo=None) if task.deadline.tzinfo else task.deadline
        hours_until = (dl - current).total_seconds() / 3600.0
        if hours_until > HARD_DEADLINE_WINDOW_HOURS:
            # Outside 24h window -> NOT an interrupt!
            return {
                "decision": "not_due_within_24h",
                "interrupt": False,
                "open_window": False,
                "play_sound": False,
                "os_notification": False,
                "orb_speak": False,
            }

    key = dedup_key or f"{norm_kind}:{subject_id or current.date().isoformat()}"

    # FR-INT-04: an interrupt fires at most once for its event until acted on
    existing = (
        db.query(InterruptEvent)
        .filter(
            InterruptEvent.account_id == account_id,
            InterruptEvent.dedup_key == key,
            InterruptEvent.status.in_(("delivered", "held", "acted")),
        )
        .first()
    )
    if existing is not None:
        return {
            "decision": "already_fired",
            "interrupt": False,
            "open_window": False,
            "play_sound": False,
            "os_notification": False,
            "orb_speak": False,
            "event": serialize_interrupt_event(existing),
        }

    # FR-INT-05: check server-persisted account notification preference
    if not is_interrupt_class_enabled(db, account_id, norm_kind):
        ev = InterruptEvent(
            event_id=str(uuid.uuid4()),
            account_id=account_id,
            cls=norm_kind,
            subject_id=subject_id if norm_kind == "hard_deadline" else None,
            dedup_key=key,
            title=title[:255],
            message=message[:500],
            payload_json=payload,
            status="suppressed",
            raised_at=current,
            delivered_at=None,
            fired_once=False,
            allow_speech=False,
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return {
            "decision": "suppressed_by_preference",
            "interrupt": False,
            "open_window": False,
            "play_sound": False,
            "os_notification": False,
            "orb_speak": False,
            "event": serialize_interrupt_event(ev),
        }

    # FR-INT-06 & FR-INT-07: Focus Mode holds every interrupt until the block ends
    focus, _released = get_focus_mode(db, account_id, now=current)
    if focus.on:
        ev = InterruptEvent(
            event_id=str(uuid.uuid4()),
            account_id=account_id,
            cls=norm_kind,
            subject_id=subject_id if norm_kind == "hard_deadline" else None,
            dedup_key=key,
            title=title[:255],
            message=message[:500],
            payload_json=payload,
            status="held",
            raised_at=current,
            delivered_at=None,
            fired_once=False,
            allow_speech=False,
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return {
            "decision": "held_by_focus_mode",
            "interrupt": False,
            "open_window": False,
            "play_sound": False,
            "os_notification": False,
            "orb_speak": False,
            "event": serialize_interrupt_event(ev),
        }

    # Admitted interrupt! (TBD-08 interim: in-app/bubble & orb speech only, NEVER OS notification centre)
    ev = InterruptEvent(
        event_id=str(uuid.uuid4()),
        account_id=account_id,
        cls=norm_kind,
        subject_id=subject_id if norm_kind == "hard_deadline" else None,
        dedup_key=key,
        title=title[:255],
        message=message[:500],
        payload_json=payload,
        status="delivered",
        raised_at=current,
        delivered_at=current,
        fired_once=True,
        allow_speech=True,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return {
        "decision": "delivered",
        "interrupt": True,
        "open_window": True,
        "play_sound": False,
        "os_notification": False,  # TBD-08 interim: bubble only
        "orb_speak": True,
        "event": serialize_interrupt_event(ev),
    }


def evaluate_interrupts(
    db: Session,
    account_id: int,
    user: User,
    *,
    now: Optional[datetime.datetime] = None,
) -> dict[str, Any]:
    """Evaluate all three allowed interrupt sources through the single gate (FR-INT-01..07)."""
    current = now or _now_naive()
    today = current.date()
    focus, released_from_focus = get_focus_mode(db, account_id, now=current)

    newly_admitted: list[dict[str, Any]] = [
        {"decision": "delivered_after_focus", "event": serialize_interrupt_event(ev)}
        for ev in released_from_focus
    ]
    newly_held: list[dict[str, Any]] = []

    day_rec = day_service.get_or_create_day_record(db, account_id, today, user=user)

    # 1. Morning check-up interrupt: wake time reached and check-up not yet done today
    wake_pref = user.wake_time_pref or datetime.time(7, 30)
    wake_dt = datetime.datetime.combine(today, wake_pref)
    if day_rec.checkup_status != "done" and current >= wake_dt:
        res = route_event(
            db,
            account_id,
            kind="checkup",
            title="Morning check-up",
            message="Morning. How much do you have today, honestly?",
            dedup_key=f"checkup:{today.isoformat()}",
            payload={"day": today.isoformat()},
            now=current,
        )
        if res["decision"] == "delivered":
            newly_admitted.append(res)
        elif res["decision"] == "held_by_focus_mode":
            newly_held.append(res)

    # 2. End-of-day close-out interrupt: balance spent or end-of-day hour (TBD-11 interim)
    co_open, co_trigger = day_service.should_open_closeout(day_rec, now=current)
    if co_open:
        res = route_event(
            db,
            account_id,
            kind="closeout",
            title="End-of-day close-out",
            message="The day is done. You did enough today.",
            dedup_key=f"closeout:{today.isoformat()}",
            payload={"day": today.isoformat(), "trigger": co_trigger},
            now=current,
        )
        if res["decision"] == "delivered":
            newly_admitted.append(res)
        elif res["decision"] == "held_by_focus_mode":
            newly_held.append(res)

    # 3. Hard deadline inside next 24 hours (FR-INT-03, FR-INT-04, AC-INT-02)
    hard_tasks = (
        db.query(Task)
        .filter(
            Task.user_id == account_id,
            Task.status == "pending",
            Task.deleted_at.is_(None),
            Task.hard_deadline.is_(True),
            Task.deadline.is_not(None),
        )
        .all()
    )
    for task in hard_tasks:
        dl = task.deadline.replace(tzinfo=None) if task.deadline.tzinfo else task.deadline
        hours_until = (dl - current).total_seconds() / 3600.0
        if hours_until <= HARD_DEADLINE_WINDOW_HOURS:
            due_label = dl.strftime("%a %d %b · %H:%M")
            res = route_event(
                db,
                account_id,
                kind="hard_deadline",
                title=task.title,
                message=f"Hard deadline due {due_label}. Start it now or move it.",
                subject_id=task.id,
                dedup_key=f"hard_deadline:task:{task.id}",
                payload={
                    "task_id": task.id,
                    "title": task.title,
                    "deadline": dl.isoformat(),
                    "actions": ["start_now", "move"],
                },
                now=current,
            )
            if res["decision"] == "delivered":
                newly_admitted.append(res)
            elif res["decision"] == "held_by_focus_mode":
                newly_held.append(res)

    state = get_interrupt_state(db, account_id, now=current)
    state["newly_delivered"] = newly_admitted
    state["newly_held"] = newly_held
    return state


def run_interrupt_evaluation_tick(
    db: Session,
    *,
    now: Optional[datetime.datetime] = None,
) -> list[dict[str, Any]]:
    """Server-side scheduled interrupt evaluation pass across all accounts (FR-INT-01..07).

    Called by `_periodic_interrupt_evaluation()` in `app.main` so overnight hard deadlines,
    morning check-up times, close-out thresholds, and Focus Mode `ends_at` expirations fire
    on the server even when no client request or poll occurs.
    """
    current = now or _now_naive()
    users = (
        db.query(User)
        .filter(User.state == "active", User.storage_mode == "server")
        .order_by(User.id.asc())
        .all()
    )
    outcomes: list[dict[str, Any]] = []
    for user in users:
        state = evaluate_interrupts(db, account_id=user.id, user=user, now=current)
        outcomes.append({
            "account_id": user.id,
            "newly_delivered": state.get("newly_delivered") or [],
            "newly_held": state.get("newly_held") or [],
        })
    return outcomes


def act_on_interrupt(
    db: Session,
    account_id: int,
    event_id: str,
    *,
    action: str = "dismiss",
) -> tuple[Optional[InterruptEvent], Optional[str]]:
    ev = (
        db.query(InterruptEvent)
        .filter(InterruptEvent.event_id == event_id, InterruptEvent.account_id == account_id)
        .first()
    )
    if not ev:
        return None, "Interrupt event not found."

    now = _now_naive()
    ev.status = "acted"
    ev.acted_at = now
    if action == "move" and ev.cls == "hard_deadline" and ev.subject_id is not None:
        task = db.query(Task).filter(Task.id == ev.subject_id, Task.user_id == account_id).first()
        if task:
            tomorrow = datetime.date.today() + datetime.timedelta(days=1)
            for blk in (task.sub_blocks or []):
                if blk.status == "pending" and blk.scheduled_date <= datetime.date.today():
                    blk.scheduled_date = tomorrow
    db.commit()
    db.refresh(ev)
    return ev, None


def get_interrupt_state(
    db: Session, account_id: int, now: Optional[datetime.datetime] = None
) -> dict[str, Any]:
    current = now or _now_naive()
    focus, _released = get_focus_mode(db, account_id, now=current)
    prefs = get_notification_preferences(db, account_id)
    active_events = (
        []
        if focus.on
        else (
            db.query(InterruptEvent)
            .filter(
                InterruptEvent.account_id == account_id,
                InterruptEvent.status == "delivered",
            )
            .order_by(InterruptEvent.delivered_at.desc())
            .all()
        )
    )
    held_count = (
        db.query(InterruptEvent)
        .filter(
            InterruptEvent.account_id == account_id,
            InterruptEvent.status == "held",
        )
        .count()
    )
    queue_count = (
        db.query(BubbleQueueItem)
        .filter(
            BubbleQueueItem.account_id == account_id,
            BubbleQueueItem.status == "waiting",
        )
        .count()
    )
    return {
        "account_id": account_id,
        "focus_mode": serialize_focus_mode(focus),
        "preferences": prefs,
        "active_interrupts": [serialize_interrupt_event(e) for e in active_events],
        "held_count": held_count,
        "bubble_queue_count": queue_count,
        "os_notifications_enabled": False,  # TBD-08 interim: bubble only
    }


def serialize_focus_mode(row: FocusModeRecord) -> dict[str, Any]:
    return {
        "account_id": row.account_id,
        "on": bool(row.on),
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ends_at": row.ends_at.isoformat() if row.ends_at else None,
        "priority_boost": float(row.priority_boost),
    }


def serialize_interrupt_event(ev: InterruptEvent) -> dict[str, Any]:
    return {
        "event_id": ev.event_id,
        "account_id": ev.account_id,
        "cls": ev.cls,
        "subject_id": ev.subject_id,
        "dedup_key": ev.dedup_key,
        "title": ev.title,
        "message": ev.message,
        "payload": ev.payload_json,
        "status": ev.status,
        "raised_at": ev.raised_at.isoformat() if ev.raised_at else None,
        "delivered_at": ev.delivered_at.isoformat() if ev.delivered_at else None,
        "acted_at": ev.acted_at.isoformat() if ev.acted_at else None,
        "fired_once": bool(ev.fired_once),
        "allow_speech": bool(ev.allow_speech),
    }


def serialize_queue_item(item: BubbleQueueItem) -> dict[str, Any]:
    return {
        "item_id": item.item_id,
        "account_id": item.account_id,
        "kind": item.kind,
        "title": item.title,
        "body": item.body,
        "subject_id": item.subject_id,
        "payload": item.payload_json,
        "status": item.status,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "opened_at": item.opened_at.isoformat() if item.opened_at else None,
    }
