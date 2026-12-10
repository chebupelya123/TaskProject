"""Тесты графа дня."""
from __future__ import annotations

import pytest

from app import db, engine
from app.graph import run_day, run_days
from app.models import GameState, Operation, OperationType, Product
from app.seed import seed


@pytest.fixture()
def session():
    db.init_db("sqlite:///:memory:")
    db.reset_db()
    with db.session_scope() as s:
        seed(s)
        yield s


def test_run_day_increments_day_and_returns_report(session):
    st = engine.get_state(session)
    assert st.day == 1
    report = run_day(session)
    assert st.day == 2
    assert report["day"] == 1
    assert "revenue" in report and "supply_cost" in report


def test_run_day_keeps_reconcile_ok(session):
    # прогоняем несколько дней, чтобы накопились операции всех типов
    run_days(session, 3)
    engine.order_product(session, "bread", 10)
    engine.sell_product(session, "bread", 5)
    engine.withdraw_player(session, 50)

    report = engine.reconcile(session)
    assert report["ok"], report


def test_automation_triggers_on_low_stock(session):
    st = engine.get_state(session)
    st.auto_enabled = True
    st.auto_threshold = 5
    st.auto_target = 20
    session.flush()

    # обнулим склад хлеба, чтобы автозаказ точно сработал
    bread = session.query(Product).filter_by(key="bread").one()
    bread.stock = 0
    session.flush()

    money_before = st.money
    report = run_day(session)

    # Автозаказ случился и прошёл
    triggered = [a for a in report["auto_triggered"] if a.get("product") == "bread"]
    assert triggered, report["auto_triggered"]
    assert triggered[0]["qty"] == 20

    # Деньги уменьшились на стоимость заказа (плюс продажи их вернули,
    # поэтому проверяем не money, а сам факт операции в журнале).
    auto_ops = session.query(Operation).filter(Operation.type == OperationType.AUTO.value).all()
    assert any(o.product_name == "Хлеб" and o.qty == 20 for o in auto_ops)


def test_automation_disabled_does_nothing(session):
    st = engine.get_state(session)
    st.auto_enabled = False
    session.flush()

    bread = session.query(Product).filter_by(key="bread").one()
    bread.stock = 0
    session.flush()

    before = session.query(Operation).count()
    run_day(session)
    auto_ops = session.query(Operation).filter(Operation.type == OperationType.AUTO.value).count()
    assert auto_ops == 0


def test_adapt_changes_demand_factor(session):
    # разгоним спрос: несколько дней подряд
    before = {p.key: p.demand_factor for p in session.query(Product).all()}
    run_days(session, 5)
    after = {p.key: p.demand_factor for p in session.query(Product).all()}
    # хотя бы у одного товара спрос должен измениться
    changed = any(abs(before[k] - after[k]) > 1e-6 for k in before)
    assert changed, (before, after)


def test_sales_go_through_engine(session):
    """Все продажи в журнале должны иметь type=sell, ненулевой qty и корректную сумму."""
    run_day(session)
    sells = (session.query(Operation)
             .filter(Operation.type == OperationType.SELL.value)
             .all())
    assert sells, "Ожидались продажи за день"

    for o in sells:
        assert o.qty > 0
        assert o.amount > 0
        p = session.query(Product).filter_by(name=o.product_name).one()
        assert o.amount == o.qty * p.sell_price, (
            f"{o.product_name}: amount={o.amount}, qty={o.qty}, price={p.sell_price}"
        )


def test_insufficient_funds_in_automation_is_logged(session):
    """Автозаказ при нехватке денег не должен списывать деньги."""
    st = engine.get_state(session)
    st.money = 10
    st.auto_enabled = True
    st.auto_threshold = 100
    st.auto_target = 200
    session.flush()

    # обнулим несколько товаров
    for p in session.query(Product).filter(Product.unlock_stage == 0).all():
        p.stock = 0
    session.flush()

    money_before = st.money
    report = run_day(session)

    # день прошёл (возможно с продажами), но неудачные автозаказы должны быть в отчёте
    failed = report["auto_failed"]
    assert failed, report
    # ни один неудачный автозаказ не должен был обнулить деньги в минус
    assert st.money >= 0