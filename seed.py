import json

from sqlalchemy.dialects.postgresql import insert

from app.db import SessionLocal
from app.models import Dish, Restaurant


def load(db, model, path):
    with open(path, encoding="utf-8") as file:
        rows = json.load(file)
    for i in range(0, len(rows), 1000):
        stmt = insert(model).values(rows[i:i + 1000])
        db.execute(stmt.on_conflict_do_nothing(index_elements=["id"]))
    db.commit()
    print(model.__name__, db.query(model).count())


with SessionLocal() as db:
    load(db, Restaurant, "data/restaurants.json")
    load(db, Dish, "data/dishes.json")