from datetime import timedelta

from app.services.ai.chunking import ChunkingEngine, MAX_BLOCK_MINUTES


def test_short_task_produces_single_titled_block(fixed_now):
    engine = ChunkingEngine()
    deadline = fixed_now + timedelta(days=5)
    # 1.0 hour = 60 mins <= 120m unified cap (FR-CAP-07) -> single titled block (FR-CAP-06)
    result = engine.plan_sub_blocks(
        estimated_hours=1.0,
        deadline=deadline,
        reference_time=fixed_now,
        title="Reply to landlord",
    )
    assert len(result.sub_blocks) == 1
    assert result.sub_blocks[0].duration_minutes == 60
    assert result.sub_blocks[0].title == "Reply to landlord"
    assert not result.was_compressed


def test_six_hour_task_splits_within_unified_120m_cap(fixed_now):
    engine = ChunkingEngine()
    deadline = fixed_now + timedelta(days=10)
    # 6.0 hours = 360 mins -> every block <= 120m and every block titled (FR-CAP-06, FR-CAP-07)
    result = engine.plan_sub_blocks(
        estimated_hours=6.0,
        deadline=deadline,
        reference_time=fixed_now,
        title="Prepare quarterly report",
    )
    assert MAX_BLOCK_MINUTES == 120
    assert len(result.sub_blocks) >= 3
    assert sum(b.duration_minutes for b in result.sub_blocks) == 360
    assert all(1 <= b.duration_minutes <= 120 for b in result.sub_blocks)
    assert all(bool(b.title and b.title.strip()) for b in result.sub_blocks)


def test_blocks_spread_across_window_not_clustered_at_deadline(fixed_now):
    engine = ChunkingEngine()
    deadline = fixed_now + timedelta(days=14)
    result = engine.plan_sub_blocks(
        estimated_hours=6.0,
        deadline=deadline,
        reference_time=fixed_now,
        title="Write thesis chapter",
    )
    dates = [b.scheduled_date for b in result.sub_blocks]
    assert dates[0] == fixed_now.date()  # starts today, no delay
    assert dates == sorted(dates)        # strictly increasing
    assert dates[-1] < deadline.date()   # buffer before the actual deadline


def test_complex_task_produces_shorter_blocks_and_never_exceeds_cap(fixed_now):
    engine = ChunkingEngine()
    deadline = fixed_now + timedelta(days=10)
    result = engine.plan_sub_blocks(
        estimated_hours=3.0,  # 180 mins
        deadline=deadline,
        reference_time=fixed_now,
        title="Design system architecture implementation plan",
        interest_tag="engineering",
    )
    assert len(result.sub_blocks) >= 3
    assert all(b.duration_minutes <= 120 for b in result.sub_blocks)
    assert all(bool(b.title and b.title.strip()) for b in result.sub_blocks)


def test_overdue_deadline_compresses_to_today(fixed_now):
    engine = ChunkingEngine()
    deadline = fixed_now - timedelta(days=2)  # already past
    result = engine.plan_sub_blocks(
        estimated_hours=4.0,
        deadline=deadline,
        reference_time=fixed_now,
        title="Finish lab sheet",
    )
    assert result.was_compressed
    assert len(result.sub_blocks) >= 2
    assert all(b.duration_minutes <= 120 for b in result.sub_blocks)
    assert all(b.scheduled_date == fixed_now.date() for b in result.sub_blocks)


def test_custom_block_size_and_ai_subtasks_over_cap_are_split_and_titled(fixed_now):
    engine = ChunkingEngine(block_minutes=30)
    deadline = fixed_now + timedelta(days=5)
    result = engine.plan_sub_blocks(
        estimated_hours=1.5,
        deadline=deadline,
        reference_time=fixed_now,
        title="Study notes",
    )
    assert len(result.sub_blocks) == 3
    assert all(b.duration_minutes <= 30 for b in result.sub_blocks)

    # AI-provided oversized or untitled steps are still split <= 120m and titled (FR-CAP-06/07)
    ai_engine = ChunkingEngine()
    ai_res = ai_engine.plan_sub_blocks(
        estimated_hours=5.0,
        deadline=deadline,
        reference_time=fixed_now,
        title="Build prototype",
        ai_sub_tasks=[
            {"title": None, "duration_minutes": 200},
            {"title": "Test hardware", "duration_minutes": 100},
        ],
    )
    assert sum(b.duration_minutes for b in ai_res.sub_blocks) == 300
    assert all(b.duration_minutes <= 120 for b in ai_res.sub_blocks)
    assert all(bool(b.title and b.title.strip()) for b in ai_res.sub_blocks)
