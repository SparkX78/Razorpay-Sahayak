from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def upgrade_local_sqlite_schema() -> None:
    """Non-destructively add fields introduced after an existing local demo database was created."""
    if not settings.database_url.startswith("sqlite"):
        return
    inspector = inspect(engine)
    if not inspector.has_table("payment_failures"):
        return
    required_columns = {
        "payment_id": "VARCHAR(128)", "order_id": "VARCHAR(128)", "error_description": "TEXT",
        "error_source": "VARCHAR(128)", "error_step": "VARCHAR(128)", "error_reason": "VARCHAR(128)",
    }
    existing = {column["name"] for column in inspector.get_columns("payment_failures")}
    with engine.begin() as connection:
        for name, definition in required_columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE payment_failures ADD COLUMN {name} {definition}"))
