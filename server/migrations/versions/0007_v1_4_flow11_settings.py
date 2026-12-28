"""DopaPal v1.4 Flow 11 (Settings): account_settings and account_appearances
(FR-SET-01..09, ERD v1.4 §17.10 Tables 23 & 26).

Every new table carries a non-null `account_id` referencing `users.id` (FR-ACC-01).

Revision ID: 0007_v1_4_flow11_settings
Revises: 0006_v1_4_flow5_assistant
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0007_v1_4_flow11_settings"
down_revision = "0006_v1_4_flow5_assistant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # 1. `account_settings` — ERD v1.4 Table 23 `setting`
    if not inspector.has_table("account_settings"):
        op.create_table(
            "account_settings",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("key", sa.String(length=64), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("account_id", "key", name="pk_account_settings_account_key"),
        )
        op.create_index("ix_account_settings_account_id", "account_settings", ["account_id"])

    # 2. `account_appearances` — ERD v1.4 Table 26 `appearance`
    if not inspector.has_table("account_appearances"):
        op.create_table(
            "account_appearances",
            sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False),
            sa.Column("theme_id", sa.String(length=48), nullable=False, server_default="paper-v12"),
            sa.Column("material", sa.String(length=24), nullable=False, server_default="gummy"),
            sa.Column("palette", sa.String(length=24), nullable=False, server_default="amber"),
            sa.Column("text_size", sa.String(length=16), nullable=False, server_default="standard"),
            sa.Column("reduce_motion", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("orb_material_override", sa.String(length=24), nullable=True),
            sa.Column("orb_palette_override", sa.String(length=24), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "material IN ('gummy', 'jelly', 'putty')",
                name="ck_account_appearances_material",
            ),
            sa.CheckConstraint(
                "palette IN ('amber', 'plum', 'sage', 'rose')",
                name="ck_account_appearances_palette",
            ),
            sa.CheckConstraint(
                "text_size IN ('compact', 'standard', 'large', 'xlarge')",
                name="ck_account_appearances_text_size",
            ),
            sa.CheckConstraint(
                "orb_material_override IS NULL OR orb_material_override IN ('gummy', 'jelly', 'putty')",
                name="ck_account_appearances_orb_material_override",
            ),
            sa.CheckConstraint(
                "orb_palette_override IS NULL OR orb_palette_override IN ('amber', 'plum', 'sage', 'rose')",
                name="ck_account_appearances_orb_palette_override",
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    for tbl in ("account_appearances", "account_settings"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
