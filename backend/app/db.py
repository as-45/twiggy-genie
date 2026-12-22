from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

# The engine holds a small pool of open connections to Neon.
# pool_pre_ping checks a connection still works before using it,
# because Neon closes idle connections.
engine = create_engine(
    settings.sqlalchemy_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
)

# A "session" is one conversation with the database (one request).
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Every table class in Phase 1 will inherit from this."""
    pass


def get_db():
    """Gives each API request its own session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db() -> bool:
    """Runs 'SELECT 1'. If this works, the database is reachable."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True