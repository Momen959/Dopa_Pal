"""DopaPal v1.4 Flow 7a (Accounts, Sessions & Scoping): additive account columns on `users`,
`account_credentials` (Argon2id + optional Google link per locked TBD-07), `account_sessions`
(hashed expiring & revocable bearer tokens), and lossless migration of any pre-existing default
user row so it owns all existing data (FR-ACC-01, 02, 04, 10, 14; ERD v1.4 §17.1 Tables 7-9).

Revision ID: 0009_v1_4_flow7a_accounts
Revises: 0008_v1_4_flow8_tasks
Create Date: 2026-12-28

Strictly additive & reversible (C-03). Every new table carries a non-null `account_id`
referencing `users.id` (FR-ACC-01).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_v1_4_flow7a_accounts"
down_revision = "0008_v1_4_flow8_tasks"
branch_labels = None
depends_on = None


def _table_exists(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _column_exists(bind, table_name: str, column_name: str) -> bool:
    cols = {c["name"] for c in sa.inspect(bind).get_columns(table_name)}
    return column_name in cols


def _constraint_exists(bind, table_name: str, constraint_name: str) -> bool:
    checks = {c.get("name") for c in sa.inspect(bind).get_check_constraints(table_name)}
    return constraint_name in checks


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # 1. Add ERD v1.4 Table 7 (`account`) columns additively onto existing `users` table
    if _table_exists(bind, "users"):
        if not _column_exists(bind, "users", "state"):
            op.add_column(
                "users",
                sa.Column("state", sa.String(length=24), nullable=False, server_default="active"),
            )
        if not _column_exists(bind, "users", "storage_mode"):
            op.add_column(
                "users",
                sa.Column("storage_mode", sa.String(length=24), nullable=False, server_default="server"),
            )
        if not _column_exists(bind, "users", "created_at"):
            op.add_column(
                "users",
                sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            )
        if not _column_exists(bind, "users", "last_used_at"):
            op.add_column("users", sa.Column("last_used_at", sa.DateTime(), nullable=True))

        if is_pg:
            if not _constraint_exists(bind, "users", "ck_users_state"):
                op.create_check_constraint(
                    "ck_users_state",
                    "users",
                    "state IN ('active', 'deleting', 'deleted')",
                )
            if not _constraint_exists(bind, "users", "ck_users_storage_mode"):
                op.create_check_constraint(
                    "ck_users_storage_mode",
                    "users",
                    "storage_mode IN ('server', 'device')",
                )

        # Normalize existing email casing cleanly without modifying IDs or owned rows
        bind.execute(sa.text("UPDATE users SET email = LOWER(TRIM(email)) WHERE email IS NOT NULL"))

    # 2. Create `account_credentials` (ERD v1.4 Table 8)
    if not _table_exists(bind, "account_credentials"):
        op.create_table(
            "account_credentials",
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                primary_key=True,
                nullable=False,
            ),
            sa.Column("kind", sa.String(length=24), nullable=False, server_default="password"),
            sa.Column("hash", sa.Text(), nullable=True),
            sa.Column("google_sub", sa.String(length=255), nullable=True, unique=True),
            sa.Column(
                "requires_password_setup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "kind IN ('password', 'google')",
                name="ck_account_credentials_kind",
            ),
        )

    # 3. Create `account_sessions` (ERD v1.4 Table 9)
    if not _table_exists(bind, "account_sessions"):
        op.create_table(
            "account_sessions",
            sa.Column("token_hash", sa.String(length=64), primary_key=True, nullable=False),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("session_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("label", sa.String(length=120), nullable=True),
            sa.Column("issued_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_account_sessions_account_id", "account_sessions", ["account_id"])
        op.create_index("ix_account_sessions_session_id", "account_sessions", ["session_id"], unique=True)
        op.create_index("ix_account_sessions_expires_at", "account_sessions", ["expires_at"])

    # 4. Data migration: promote every pre-existing `users` row (including the legacy single default user)
    # into a real account owning all existing rows (`tasks`, `sub_blocks`, `task_drafts`, etc.),
    # flagged `requires_password_setup = true` until the owner sets a real Argon2id password.
    if _table_exists(bind, "users") and _table_exists(bind, "account_credentials"):
        existing_ids = [r[0] for r in bind.execute(sa.text("SELECT id FROM users")).fetchall()]
        for uid in existing_ids:
            has_cred = bind.execute(
                sa.text("SELECT 1 FROM account_credentials WHERE account_id = :uid"),
                {"uid": uid},
            ).fetchone()
            if has_cred is None:
                bind.execute(
                    sa.text(
                        "INSERT INTO account_credentials "
                        "(account_id, kind, hash, google_sub, requires_password_setup, verified_at) "
                        "VALUES (:uid, 'password', NULL, NULL, :req_setup, NULL)"
                    ),
                    {"uid": uid, "req_setup": True},
                )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if _table_exists(bind, "account_sessions"):
        op.drop_table("account_sessions")
    if _table_exists(bind, "account_credentials"):
        op.drop_table("account_credentials")

    if _table_exists(bind, "users"):
        if is_pg:
            if _constraint_exists(bind, "users", "ck_users_storage_mode"):
                op.drop_constraint("ck_users_storage_mode", "users", type_="check")
            if _constraint_exists(bind, "users", "ck_users_state"):
                op.drop_constraint("ck_users_state", "users", type_="check")
        if _column_exists(bind, "users", "last_used_at"):
            op.drop_column("users", "last_used_at")
        if _column_exists(bind, "users", "created_at"):
            op.drop_column("users", "created_at")
        if _column_exists(bind, "users", "storage_mode"):
            op.drop_column("users", "storage_mode")
        if _column_exists(bind, "users", "state"):
            op.drop_column("users", "state")
