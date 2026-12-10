"""Инварианты движка из ТЗ."""
from __future__ import annotations

import pytest

from app import db
from app.engine import (
    InsufficientFunds, expand_stage, get_state, order_product,
    reconcile, sell_product, withdraw_player,
)
from app.models import Operation, OperationType
from app.seed import seed


@pytest.fixture()
def session():
    db.init_db("sqlite:///:memory:")
    db.reset_db()
    with db.session_scope() as s:
        seed(s)
        yield s


def test_initial_state(session):
    st = get_state(session)
    assert st.money == 800
    assert st.day == 1
    assert st.total_revenue == 0
    assert st.total_expenses == 0
    assert st.player_taken == 0


def test_supply_increases_stock_decreases_money(session):
    st = get_state(session)
    money_before = st.money
    res = order_product(session, "bread", 5)
    assert res.ok
    assert res.cost == 5 * 20
    assert st.money == money_before - res.cost
    assert st.total_expenses == res.cost
    from app.engine import get_product
    assert get_product(session, "bread").stock == 10 + 5


def test_cannot_sell_more_than_stock(session):
    from app.engine import get_product
    p = get_product(session, "bread")
    start_stock = p.stock
    res = sell_product(session, "bread", start_stock + 100)
    assert res.ok
    assert res.sold == start_stock
    assert p.stock == 0
    assert res.revenue == start_stock * p.sell_price


def test_sell_empty_stock_fails(session):
    from app.engine import get_product
    p = get_product(session, "bread")
    sell_product(session, "bread", p.stock)  # обнулили
    res = sell_product(session, "bread", 1)
    assert not res.ok
    assert res.reason == "Нет в наличии"


def test_insufficient_funds_does_not_change_money(session):
    st = get_state(session)
    st.money = 100
    session.flush()

    money_before = st.money
    res = order_product(session, "cheese", 10)  # 10*90=900 > 100
    assert not res.ok
    assert st.money == money_before
    # В журнале появилась операция-отказ с qty=0, amount=0
    op = session.get(Operation, res.operation_id)
    assert op.qty == 0
    assert op.amount == 0
    assert "Не хватило денег" in op.note


def test_withdraw_does_not_touch_revenue(session):
    st = get_state(session)
    order_product(session, "bread", 5)
    sell_product(session, "bread", 15)

    revenue_before = st.total_revenue
    money_before = st.money

    res = withdraw_player(session, 100)
    assert res.ok
    assert st.money == money_before - 100
    assert st.player_taken == 100
    assert st.total_revenue == revenue_before  # выручка не тронута


def test_reconcile_after_mixed_ops(session):
    order_product(session, "bread", 10)
    sell_product(session, "bread", 12)
    order_product(session, "milk", 5)
    sell_product(session, "milk", 6)
    withdraw_player(session, 50)

    report = reconcile(session)
    assert report["ok"], report
    assert report["revenue"]["ok"]
    assert report["expenses"]["ok"]
    assert report["withdraw"]["ok"]


def test_expand_requires_money_and_day(session):
    st = get_state(session)
    # день 1, денег 800 — не хватает
    res = expand_stage(session)
    assert not res.ok

    st.day = 5
    st.money = 2000
    session.flush()
    res = expand_stage(session)
    assert res.ok
    assert st.stage == "shop"
    assert st.money == 2000 - 1500