from __future__ import annotations

from sqlalchemy.orm import Session
from app.models import GameState, Product, Stage

BASE_PRODUCTS = [
    # key,      name,       icon, buy, sell, start, unlock_stage
    ("bread",  "Хлеб",     "🍞", 20,  35,  10, 0),
    ("milk",   "Молоко",   "🥛", 35,  60,   8, 0),
    ("water",  "Вода",     "💧", 15,  30,  12, 0),
    ("apple",  "Яблоки",   "🍎", 40,  70,   6, 1),
    ("cheese", "Сыр",      "🧀", 90, 150,   4, 1),
    ("coffee", "Кофе",     "☕", 120, 200,  3, 2),
    ("phone",  "Чехол",    "📱", 200, 350,  2, 2),
]

def seed(session: Session) -> None:
    if session.query(GameState).first() is None:
        session.add(GameState(day=1,stage=Stage.STALL.value))

    existing_keys = {p.key for p in session.query(Product).all()}
    for key, name, icon, buy, sell, start, unlock in BASE_PRODUCTS:
        if key in existing_keys:
            continue
        session.add(Product(
            key=key,
            name=name,
            icon=icon,
            buy_price=buy,
            sell_price=sell,
            stock=start,
            sold_total=0,
            unlock_stage=unlock,
            demand_factor=1.0,
        ))
    session.flush()
