"""Тесты LLM-ноды покупателей. Сеть не используется."""
from __future__ import annotations

import pytest

from app import db, engine
from app.graph import run_day
from app.models import Operation, OperationType
from app.seed import seed


@pytest.fixture()
def session():
    db.init_db("sqlite:///:memory:")
    db.reset_db()
    with db.session_scope() as s:
        seed(s)
        yield s


def test_llm_decisions_are_validated(session, monkeypatch):
    """LLM может вернуть несуществующий ключ или огромный qty — нода чистит."""
    monkeypatch.setenv("USE_LLM", "true")
    import app.agents as agents

    def fake_generate(snapshot):
        return {
            "decisions": [
                {"buyer_id": 1, "product_key": "bread", "qty": 999},  # обрежется до 5
                {"buyer_id": 2, "product_key": "ghost", "qty": 2},    # такого товара нет
                {"buyer_id": 3, "product_key": "milk",  "qty": 2},
            ],
            "missed": 1,
        }

    monkeypatch.setattr(agents, "generate_customer_decisions", fake_generate)

    run_day(session)

    sells = session.query(Operation).filter(Operation.type == OperationType.SELL.value).all()
    keys_sold = {o.product_name for o in sells}
    assert "ghost" not in keys_sold

    bread_sells = [o for o in sells if o.product_name == "Хлеб"]
    assert bread_sells
    assert all(o.qty <= 5 for o in bread_sells)


def test_llm_fallback_when_unavailable(session, monkeypatch):
    """Если LLM вернул None — день всё равно проходит через rule-based."""
    monkeypatch.setenv("USE_LLM", "true")
    import app.agents as agents
    monkeypatch.setattr(agents, "generate_customer_decisions", lambda snapshot: None)

    report = run_day(session)
    assert report["day"] == 1
    sells = session.query(Operation).filter(Operation.type == OperationType.SELL.value).count()
    assert sells > 0


def test_reconcile_still_ok_with_llm(session, monkeypatch):
    monkeypatch.setenv("USE_LLM", "true")
    import app.agents as agents

    calls = {"n": 0}
    def fake_generate(snapshot):
        calls["n"] += 1
        return {
            "decisions": [{"buyer_id": 1, "product_key": "bread", "qty": 1}],
            "missed": 0,
        }

    monkeypatch.setattr(agents, "generate_customer_decisions", fake_generate)

    for _ in range(3):
        run_day(session)

    rep = engine.reconcile(session)
    assert rep["ok"], rep
    assert calls["n"] == 3  # ровно 1 LLM-вызов в день