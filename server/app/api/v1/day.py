"""Flow 2 (The Day) API endpoints: today ranking, weights, check-up, energy completion, and close-out.

Implements SRS v1.4 FR-DAY-01..22 and AC-DAY-01..09.
All queries are scoped by `account_id = user.id` (FR-ACC-01).
"""

from __future__ import annotations

import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_server_storage
from app.core.database import get_db
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import day_service, reward_service, task_service
from app.services.websocket_manager import manager as ws_manager

router = APIRouter(prefix="/day", tags=["Day"])


class RankingWeightsPatch(BaseModel):
    urgency: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    feasibility: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    effort: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    interest: Optional[float] = Field(default=None, ge=0.0, le=10.0)


class ProfileInterestsPatch(BaseModel):
    interests: list[str] = Field(default_factory=list)


class CheckupSubmitRequest(BaseModel):
    answer_text: Optional[str] = None
    level: Optional[str] = None  # 'low' | 'medium' | 'high'
    balance_override: Optional[int] = Field(default=None, ge=10, le=150)
    use_llm: bool = True


class CompleteWithCostRequest(BaseModel):
    actual_cost: Optional[int] = Field(default=None, ge=1, le=500)


class CloseoutContinueRequest(BaseModel):
    extra_energy: int = Field(default=25, ge=5, le=100)


@router.get("/today")
def api_get_today(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return day_service.rank_tasks_for_day(
        db, account_id=user.id, language=user.language or "en"
    )


@router.patch("/weights")
def api_update_ranking_weights(
    payload: RankingWeightsPatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    updates = {
        k: v
        for k, v in payload.model_dump().items()
        if v is not None
    }
    weights = day_service.update_ranking_weights(db, account_id=user.id, updates=updates)
    day_view = day_service.rank_tasks_for_day(
        db, account_id=user.id, language=user.language or "en"
    )
    return {"ranking_weights": weights, "today": day_view}


@router.patch("/interests")
def api_update_profile_interests(
    payload: ProfileInterestsPatch,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    cleaned = [s.strip().lower() for s in payload.interests if s and s.strip()]
    day_service.set_profile_facet(db, account_id=user.id, facet="interests", value=cleaned, source="edit")
    return {"interests": cleaned}


@router.get("/checkup")
def api_get_checkup(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return day_service.get_checkup_prompt(db, account_id=user.id, user=user)


@router.post("/checkup")
async def api_submit_checkup(
    payload: CheckupSubmitRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    llm_client = None
    if payload.use_llm:
        ai = task_service.get_ai_service()
        if ai._options.use_llm and ai._llm_client:
            llm_client = ai._llm_client

    result = day_service.submit_checkup(
        db,
        account_id=user.id,
        user=user,
        answer_text=payload.answer_text,
        level=payload.level,
        balance_override=payload.balance_override,
        llm_client=llm_client,
        use_llm=payload.use_llm,
    )
    try:
        await ws_manager.publish(user.id, "state_updated", {
            "balance_set": result["day_record"]["balance_set"],
            "tier": result["tier"],
            "date": result["day_record"]["day"],
        })
    except Exception:
        pass
    return result


@router.post("/checkup/proposals/{proposal_id}/confirm")
async def api_confirm_resize_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prop, err = day_service.confirm_resize_proposal(db, account_id=user.id, proposal_id=proposal_id)
    if err:
        raise HTTPException(status_code=404, detail=err)
    try:
        await ws_manager.publish(user.id, "schedule_recalculated", {"proposal_id": proposal_id})
    except Exception:
        pass
    return {"proposal": day_service.serialize_resize_proposal(prop)}


@router.post("/checkup/proposals/{proposal_id}/cancel")
def api_cancel_resize_proposal(
    proposal_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prop, err = day_service.cancel_resize_proposal(db, account_id=user.id, proposal_id=proposal_id)
    if err:
        raise HTTPException(status_code=404, detail=err)
    return {"proposal": day_service.serialize_resize_proposal(prop)}


@router.post("/complete-task/{task_id}")
async def api_complete_task_with_cost(
    task_id: int,
    payload: CompleteWithCostRequest = CompleteWithCostRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-DAY-05, 07, 16 / AC-DAY-03: complete a task, record actual energy cost, and calibrate comparable work."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user.id, Task.deleted_at.is_(None)).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    est_price, _cls = day_service.get_task_price_and_class(db, user.id, task)
    actual = payload.actual_cost if payload.actual_cost is not None else est_price
    now_naive = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    task.status = "completed"
    task.completed_at = now_naive
    for blk in (task.sub_blocks or []):
        if blk.status != "completed":
            blk.status = "completed"
            blk.completed_at = now_naive

    calibration = day_service.record_actual_energy_cost(
        db,
        account_id=user.id,
        task=task,
        actual_cost=actual,
    )
    # FR-INT-01/02/AC-INT-01: PP/completion updates go quietly to the bubble queue (no popup/sound).
    from app.services import interrupt_service
    interrupt_service.enqueue_bubble_item(
        db,
        account_id=user.id,
        kind="pp_earned",
        title=f"Completed: {task.title}",
        body=f"Spent {actual} energy.",
        subject_id=str(task.id),
    )
    try:
        await ws_manager.publish(user.id, "task_updated", {"task_id": task.id, "status": "completed"})
    except Exception:
        pass
    return {
        "task_id": task.id,
        "status": task.status,
        "recorded_cost": task.energy_price,
        "calibration": calibration,
    }


@router.post("/complete-block/{sub_block_id}")
async def api_complete_block_with_cost(
    sub_block_id: int,
    payload: CompleteWithCostRequest = CompleteWithCostRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-DAY-05, 07 / AC-DAY-03: complete a sub-block with actual energy cost & calibration."""
    sb = (
        db.query(SubBlock)
        .join(Task)
        .filter(SubBlock.id == sub_block_id, Task.user_id == user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not sb:
        raise HTTPException(status_code=404, detail="Sub-block not found")

    task = sb.task
    est_price, _cls = day_service.get_task_price_and_class(db, user.id, task)
    total_mins = sum(max(1, b.duration_minutes) for b in (task.sub_blocks or [])) or sb.duration_minutes
    default_share = max(1, int(round(est_price * (sb.duration_minutes / max(1, total_mins)))))
    actual = payload.actual_cost if payload.actual_cost is not None else default_share

    reward_res = reward_service.complete_sub_block(db, user.id, sub_block_id)
    if "error" in reward_res:
        raise HTTPException(status_code=400, detail=reward_res["error"])

    if reward_res.get("task_completed"):
        task.completed_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        from app.services import work_service
        work_service._award_task_pp_once(db, user.id, task, block_id=sb.id)
        db.commit()
        await work_service.propagate_task_state(db, user, task, target_state="completed")

    calibration = day_service.record_actual_energy_cost(
        db,
        account_id=user.id,
        task=task,
        sub_block=sb,
        actual_cost=actual,
    )
    from app.services import interrupt_service
    interrupt_service.enqueue_bubble_item(
        db,
        account_id=user.id,
        kind="pp_earned",
        title=f"Step done: {sb.title or task.title}",
        body=f"Spent {actual} energy.",
        subject_id=str(sb.id),
    )
    try:
        await ws_manager.publish(user.id, "block_completed", {
            "sub_block_id": sub_block_id,
            "task_completed": reward_res.get("task_completed", False),
            "balance_remaining": calibration["balance_remaining"],
        })
    except Exception:
        pass
    return {
        "sub_block_id": sub_block_id,
        "task_completed": reward_res.get("task_completed", False),
        "recorded_cost": sb.actual_cost,
        "calibration": calibration,
    }


@router.get("/closeout")
def api_get_closeout(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return day_service.get_closeout_state(db, account_id=user.id, user=user)


@router.post("/closeout/continue")
async def api_continue_from_closeout(
    payload: CloseoutContinueRequest = CloseoutContinueRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = day_service.continue_day_from_closeout(
        db, account_id=user.id, user=user, extra_energy=payload.extra_energy
    )
    try:
        await ws_manager.publish(user.id, "state_updated", {
            "balance_set": res["day_record"]["balance_set"],
            "date": res["day_record"]["day"],
        })
    except Exception:
        pass
    return res


@router.post("/closeout/accept")
async def api_accept_closeout(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = day_service.accept_closeout(db, account_id=user.id, user=user)
    try:
        await ws_manager.publish(user.id, "schedule_recalculated", {"closeout": "accepted"})
    except Exception:
        pass
    return res
