from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.core.config import settings

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")

# SQLite needs connect_args for multi-thread safety; PostgreSQL uses pool_pre_ping
if _is_sqlite:
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
    )

    # Enable WAL mode and foreign keys for SQLite
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
else:
    engine = create_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def ensure_schema_migrations(target_engine=None) -> None:
    """Apply idempotent additive column migrations for existing dev/prod databases."""
    bind = target_engine or engine
    inspector = inspect(bind)
    if not inspector.has_table("tasks"):
        return

    existing_cols = {col["name"] for col in inspector.get_columns("tasks")}
    additions = [
        ("external_provider", "VARCHAR(50)"),
        ("external_id", "VARCHAR(255)"),
        ("external_url", "VARCHAR(500)"),
    ]
    missing = [(col, col_type) for col, col_type in additions if col not in existing_cols]
    if not missing:
        return

    with bind.begin() as conn:
        for col, col_type in missing:
            conn.execute(text(f"ALTER TABLE tasks ADD COLUMN {col} {col_type}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
