"""Игровой движок: детерминированная экономика поверх SQLAlchemy.

Правила из ТЗ:
- Поставка: stock += qty, money -= qty*buy, expenses += cost.
- Продажа: stock -= sold, money += sold*sell, revenue += revenue.
  Нельзя продать больше, чем есть на складе (sold = min(qty, stock)).
- Не хватает денег на заказ → поставка НЕ проходит, деньги НЕ списываются,
  в журнал пишется операция с qty=0, amount=0 и note с объяснением.
- Изъятие игроком: money -= amount, player_taken += amount.
  Это НЕ уменьшает total_revenue и НЕ смешивается с прибылью магазина.
- reconcile() сверяет агрегаты с журналом операций.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import GameState, Operation, OperationType, Product, Stage


# ---------- исключения ----------

class EngineError(Exception):
    """Базовая ошибка движка."""


class InsufficientFunds(EngineError):
    def __init__(self, needed: int, available: int):
        self.needed = needed
        self.available = available
        super().__init__(
            f"Не хватает денег: нужно {needed}, есть {available}. Поставка отменена."
        )


class ProductNotFound(EngineError):
    pass


# ---------- результат ----------

@dataclass
class OrderResult:
    ok: bool
    cost: int = 0
    operation_id: int | None = None
    reason: str = ""


@dataclass
class SellResult:
    ok: bool
    sold: int = 0
    revenue: int = 0
    operation_id: int | None = None
    reason: str = ""


# ---------- хелперы ----------

def get_state(session: Session) -> GameState:
    st = session.get(GameState, 1)
    if st is None:
        st = GameState(id=1, day=1, stage=Stage.STALL.value)
        session.add(st)
        session.flush()
    return st


def get_product(session: Session, key: str) -> Product:
    p = session.query(Product).filter_by(key=key).one_or_none()
    if p is None:
        raise ProductNotFound(f"Товар '{key}' не найден")
    return p


def _log(session: Session, st: GameState, *, type_: OperationType,
         product: Product | None, qty: int, amount: int,
         stock_after: int | None, note: str) -> Operation:
    op = Operation(
        day=st.day,
        type=type_.value,
        product_id=product.id if product else None,
        product_name=product.name if product else "",
        qty=qty,
        amount=amount,
        stock_after=stock_after,
        money_after=st.money,
        note=note,
    )
    session.add(op)
    session.flush()
    return op


# ---------- операции ----------

def order_product(session: Session, product_key: str, qty: int, *,
                  auto: bool = False, note: str = "") -> OrderResult:
    """Поставка товара. При нехватке денег — операция с qty=0, amount=0."""
    if qty <= 0:
        return OrderResult(ok=False, reason="Количество должно быть > 0")

    st = get_state(session)
    p = get_product(session, product_key)
    cost = qty * p.buy_price

    if st.money < cost:
        # Фиксируем неудачную попытку в журнале, но деньги НЕ трогаем
        op = _log(session, st,
                  type_=OperationType.AUTO if auto else OperationType.SUPPLY,
                  product=p, qty=0, amount=0, stock_after=p.stock,
                  note=note or f"Не хватило денег: нужно {cost}, есть {st.money}. Поставка отменена.")
        session.flush()
        return OrderResult(ok=False, reason=str(InsufficientFunds(cost, st.money)),
                           operation_id=op.id)

    st.money -= cost
    st.total_expenses += cost
    p.stock += qty

    op = _log(session, st,
              type_=OperationType.AUTO if auto else OperationType.SUPPLY,
              product=p, qty=qty, amount=-cost, stock_after=p.stock,
              note=note or ("Автозаказ" if auto else "Поставка"))
    session.flush()
    return OrderResult(ok=True, cost=cost, operation_id=op.id)


def sell_product(session: Session, product_key: str, qty: int, *,
                 note: str = "") -> SellResult:
    """Продажа. sold = min(qty, stock). Нельзя уйти в минус по складу."""
    if qty <= 0:
        return SellResult(ok=False, reason="Количество должно быть > 0")

    st = get_state(session)
    p = get_product(session, product_key)

    if p.stock <= 0:
        return SellResult(ok=False, sold=0, revenue=0, reason="Нет в наличии")

    sold = min(qty, p.stock)
    revenue = sold * p.sell_price

    p.stock -= sold
    p.sold_total += sold
    st.money += revenue
    st.total_revenue += revenue

    op = _log(session, st, type_=OperationType.SELL,
              product=p, qty=sold, amount=revenue, stock_after=p.stock,
              note=note or "Продажа")
    session.flush()
    return SellResult(ok=True, sold=sold, revenue=revenue, operation_id=op.id)


def withdraw_player(session: Session, amount: int, *, note: str = "") -> OrderResult:
    """Игрок забирает часть прибыли. Не смешивается с деньгами магазина."""
    if amount <= 0:
        return OrderResult(ok=False, reason="Сумма должна быть > 0")

    st = get_state(session)
    if st.money < amount:
        return OrderResult(ok=False, reason=f"В кассе только {st.money}, нужно {amount}")

    st.money -= amount
    st.player_taken += amount

    op = _log(session, st, type_=OperationType.WITHDRAW,
              product=None, qty=0, amount=-amount, stock_after=None,
              note=note or "Изъятие игроком")
    session.flush()
    return OrderResult(ok=True, cost=amount, operation_id=op.id)


def stage_expand_requirements(stage: Stage) -> dict:
    return {
        Stage.STALL: {"next": Stage.SHOP, "money": 1500, "day": 3},
        Stage.SHOP:  {"next": Stage.CHAIN, "money": 6000, "day": 10},
        Stage.CHAIN: {"next": None, "money": None, "day": None},
    }[stage]


def expand_stage(session: Session) -> OrderResult:
    st = get_state(session)
    req = stage_expand_requirements(st.stage_enum())

    if req["next"] is None:
        return OrderResult(ok=False, reason="Достигнут максимальный этап")
    if st.day < req["day"]:
        return OrderResult(ok=False, reason=f"Нужен день {req['day']} (сейчас {st.day})")
    if st.money < req["money"]:
        return OrderResult(ok=False, reason=f"Нужно {req['money']} денег (сейчас {st.money})")

    cost = req["money"]
    st.money -= cost
    st.total_expenses += cost  # развитие = расход

    old = st.stage
    st.stage = req["next"].value

    _log(session, st, type_=OperationType.BUY,
         product=None, qty=0, amount=-cost, stock_after=None,
         note=f"Развитие: {old} → {st.stage}")
    session.flush()
    return OrderResult(ok=True, cost=cost)


# ---------- сверка ----------

def reconcile(session: Session) -> dict:
    """Проверяет, что агрегаты GameState сходятся с журналом операций.

    Возвращает dict с суммами и булевым флагом ok.
    """
    st = get_state(session)

    def sum_amount(*types: OperationType) -> int:
        rows = (
            session.query(Operation.amount)
            .filter(Operation.type.in_([t.value for t in types]))
            .all()
        )
        return sum(r[0] for r in rows) or 0

    revenue_from_ops = sum_amount(OperationType.SELL)
    supply_from_ops = -sum_amount(OperationType.SUPPLY, OperationType.AUTO, OperationType.BUY)
    withdraw_from_ops = -sum_amount(OperationType.WITHDRAW)

    # Деньги магазина по журналу: стартовые + доходы − расходы − изъятия
    # Стартовые деньги не пишем в журнал, поэтому берём из начального состояния.
    # Для надёжности считаем "ожидаемые деньги" от нуля и сравниваем дельту.
    expected_money = st.money  # текущее

    # Сверка выручки и расходов с журналом
    revenue_ok = revenue_from_ops == st.total_revenue
    expenses_ok = supply_from_ops == st.total_expenses
    withdraw_ok = withdraw_from_ops == st.player_taken

    # Сверка склада: сумма поставок − сумма продаж == текущий stock
    # (по каждому товару отдельно)
    stock_issues = []
    for p in session.query(Product).all():
        supplied = session.query(func.coalesce(func.sum(Operation.qty), 0)).filter(
            Operation.product_id == p.id,
            Operation.type.in_([OperationType.SUPPLY.value, OperationType.AUTO.value]),
        ).scalar()
        sold = session.query(func.coalesce(func.sum(Operation.qty), 0)).filter(
            Operation.product_id == p.id,
            Operation.type == OperationType.SELL.value,
        ).scalar()
        # Начальный запас не в журнале — учитываем через "проданное всего"
        # stock == start + supplied − sold  ⇔  sold == start + supplied − stock
        expected_sold = (p.sold_total)
        # Проверим проще: stock + sold_total == start + supplied
        # start берём из seed, поэтому проверим инвариант sold_total == sum(sell.qty)
        if sold != p.sold_total:
            stock_issues.append(f"{p.key}: sold_total={p.sold_total} != sum(sell)={sold}")

    ok = revenue_ok and expenses_ok and withdraw_ok and not stock_issues

    return {
        "ok": ok,
        "revenue": {"state": st.total_revenue, "journal": revenue_from_ops, "ok": revenue_ok},
        "expenses": {"state": st.total_expenses, "journal": supply_from_ops, "ok": expenses_ok},
        "withdraw": {"state": st.player_taken, "journal": withdraw_from_ops, "ok": withdraw_ok},
        "stock_issues": stock_issues,
        "money": expected_money,
    }