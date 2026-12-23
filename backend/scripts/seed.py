import json
from pathlib import Path

#loads the dataset into neon.

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app import models
from app.db import Base, SessionLocal, engine
from app.services.normalize import KNOWN_ALLERGENS

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def upsert(db, model, rows: list[dict], key: str = "id", batch: int = 500) -> None:
    """INSERT ... ON CONFLICT (id) DO UPDATE: insert new rows, refresh existing ones."""
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        stmt = insert(model).values(chunk)
        updates = {col: stmt.excluded[col] for col in chunk[0] if col != key}
        db.execute(stmt.on_conflict_do_update(index_elements=[key], set_=updates))


def main() -> None:
    Base.metadata.create_all(bind=engine)

    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))

    # Stop early if the data uses an allergen label we don't know about.
    found = {a for d in dishes for a in d["allergens"]}
    assert found <= KNOWN_ALLERGENS, f"Unexpected allergen labels: {found - KNOWN_ALLERGENS}"

    with SessionLocal() as db:
        upsert(db, models.Restaurant, restaurants)
        upsert(db, models.Dish, dishes)
        db.commit()
        r = db.scalar(select(func.count()).select_from(models.Restaurant))
        d = db.scalar(select(func.count()).select_from(models.Dish))
        closed = db.scalar(select(func.count()).select_from(models.Restaurant)
                           .where(models.Restaurant.is_open.is_(False)))
    print(f"Seeded: {r} restaurants ({closed} closed), {d} dishes")


if __name__ == "__main__":
    main()