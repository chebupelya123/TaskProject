"""LangGraph-граф одного игрового дня.

День = одна транзакция. Ноды — чистые функции DayState → DayState.
На Шаге 3 нода `customers` заменится на Groq-версию с with_structured_output,
интерфейс (`customer_decisions: list[dict]`) не изменится.

Ключевое: деньги и остатки меняет ТОЛЬКО engine. Граф не трогает state.money.
"""
from __future__ import annotations

import random
from typing import Any, TypedDict
import os
from sqlalchemy.orm import Session
from langgraph.graph import END, START, StateGraph

from app import engine
from app.models import GameState, Operation, OperationType, Product



class DayState(TypedDict, total=False):
    # вход
    day: int
    stage: str
    money: int
    products: list[dict]        # key, name, icon, stock, buy, sell, demand_factor, unlock_stage
    auto: dict                  # enabled, threshold, target

    # результаты нод
    auto_actions: list[dict]           # что сделала автоматизация
    customer_decisions: list[dict]     # [{product_key, qty, buyer_id}]
    missed_buyers: int
    sales: list[dict]                  # фактически проведённые продажи
    day_report: dict




def _snapshot(session: Session) -> DayState:
    st = engine.get_state(session)
    products = [
        {
            "key": p.key,
            "name": p.name,
            "icon": p.icon,
            "stock": p.stock,
            "buy": p.buy_price,
            "sell": p.sell_price,
            "demand_factor": p.demand_factor,
            "unlock_stage": p.unlock_stage,
        }
        for p in session.query(Product).order_by(Product.id).all()
    ]
    return {
        "day": st.day,
        "stage": st.stage,
        "money": st.money,
        "products": products,
        "auto": {
            "enabled": st.auto_enabled,
            "threshold": st.auto_threshold,
            "target": st.auto_target,
        },
    }


def _available(products: list[dict], stage: str) -> list[dict]:
    stage_idx = {"stall": 0, "shop": 1, "chain": 2}[stage]
    return [p for p in products if p["unlock_stage"] <= stage_idx]



def node_snapshot(state: DayState) -> DayState:
    """Снимок уже собран снаружи (run_day), здесь — no-op для читаемости графа."""
    return state


def node_automation(state: DayState) -> DayState:
    """Rule-based автозаказ. На Шаге 3 → агент-поставщик (LLM)."""
    auto = state["auto"]
    actions: list[dict] = []

    if not auto.get("enabled"):
        return {**state, "auto_actions": actions}

    threshold = int(auto.get("threshold") or 0)
    target = int(auto.get("target") or 0)
    if target <= threshold:
        actions.append({
            "product": None, "qty": 0, "cost": 0,
            "ok": False,
            "reason": "Правило не сработало: target <= threshold",
        })
        return {**state, "auto_actions": actions}

    for p in _available(state["products"], state["stage"]):
        if p["stock"] < threshold:
            qty = target - p["stock"]
            if qty <= 0:
                continue
            actions.append({
                "product": p["key"],
                "product_name": p["name"],
                "qty": qty,
                "cost": qty * p["buy"],
                "ok": True,        # фактический результат проверит executor
                "reason": "",
            })
    return {**state, "auto_actions": actions}


def node_automation_execute(session: Session, state: DayState) -> DayState:
    """Проводит автозаказы через engine. После — обновляет снимок money/products."""
    executed: list[dict] = []
    for a in state.get("auto_actions", []):
        if a.get("product") is None:
            executed.append(a)
            continue
        res = engine.order_product(
            session, a["product"], a["qty"],
            auto=True, note="Автозаказ по правилу",
        )
        executed.append({
            **a,
            "ok": res.ok,
            "cost": res.cost if res.ok else 0,
            "reason": res.reason,
        })

    # обновляем снимок после автозаказов
    fresh = _snapshot(session)
    return {
        **state,
        "auto_actions": executed,
        "money": fresh["money"],
        "products": fresh["products"],
    }


def node_customers(state: DayState) -> DayState:
    """Покупатели за день. LLM, если USE_LLM=true и ключ есть; иначе rule-based."""
    import os

    products = _available(state["products"], state["stage"])
    stage_idx = {"stall": 0, "shop": 1, "chain": 2}[state["stage"]]
    target_buyers = 2 + stage_idx * 3 + random.randint(0, 2 + stage_idx * 2)

    use_llm = os.getenv("USE_LLM", "false").lower() == "true"

    if use_llm:
        from app.agents import generate_customer_decisions
        snapshot = {
            "day": state["day"],
            "stage": state["stage"],
            "products": products,
            "target_buyers": target_buyers,
        }
        llm_result = generate_customer_decisions(snapshot)
        if llm_result is not None:
            # Валидация: только существующие товары и не больше остатка
            stock_by_key = {p["key"]: p["stock"] for p in products}
            cleaned = []
            for d in llm_result["decisions"]:
                key = d["product_key"]
                if key not in stock_by_key:
                    continue
                qty = max(1, min(int(d["qty"]), 5))
                cleaned.append({
                    "buyer_id": int(d["buyer_id"]),
                    "product_key": key,
                    "qty": qty,
                })
            return {
                **state,
                "customer_decisions": cleaned,
                "missed_buyers": int(llm_result.get("missed", 0)),
            }

    # ---------- fallback: rule-based ----------
    decisions: list[dict] = []
    missed = 0
    for buyer_id in range(1, target_buyers + 1):
        weights = [p["demand_factor"] if p["stock"] > 0 else 0.0 for p in products]
        total_w = sum(weights)
        if total_w <= 0:
            missed += 1
            continue
        r = random.random() * total_w
        acc = 0.0
        chosen = None
        for p, w in zip(products, weights):
            acc += w
            if r <= acc:
                chosen = p
                break
        if chosen is None:
            missed += 1
            continue
        decisions.append({
            "buyer_id": buyer_id,
            "product_key": chosen["key"],
            "qty": random.randint(1, 3),
        })
    return {**state, "customer_decisions": decisions, "missed_buyers": missed}


def node_sales_execute(session: Session, state: DayState) -> DayState:
    """Проводит продажи через engine. Возвращает фактически проданное."""
    sales: list[dict] = []
    for d in state.get("customer_decisions", []):
        res = engine.sell_product(
            session, d["product_key"], d["qty"],
            note=f"Покупатель #{d['buyer_id']}",
        )
        if res.ok:
            sales.append({
                "buyer_id": d["buyer_id"],
                "product_key": d["product_key"],
                "sold": res.sold,
                "revenue": res.revenue,
            })

    fresh = _snapshot(session)
    return {**state, "sales": sales, "money": fresh["money"], "products": fresh["products"]}


def node_adapt(session: Session, state: DayState) -> DayState:
    """Адаптация спроса по итогам продаж. Меняет demand_factor, не трогает операции."""
    sold_by_key: dict[str, int] = {}
    for s in state.get("sales", []):
        sold_by_key[s["product_key"]] = sold_by_key.get(s["product_key"], 0) + s["sold"]

    st = engine.get_state(session)
    stage_idx = {"stall": 0, "shop": 1, "chain": 2}[state["stage"]]
    expected = 2 + stage_idx

    products = _available(state["products"], state["stage"])
    for p in products:
        dbp = session.query(Product).filter_by(key=p["key"]).one()
        sold = sold_by_key.get(p["key"], 0)
        if sold > expected * 1.5:
            dbp.demand_factor = min(2.5, dbp.demand_factor + 0.08)
        elif sold < expected * 0.5:
            dbp.demand_factor = max(0.4, dbp.demand_factor - 0.05)
        dbp.demand_factor += (1.0 - dbp.demand_factor) * 0.03

    st.adapt_last_reset_day = st.day
    session.flush()

    fresh = _snapshot(session)
    return {**state, "products": fresh["products"]}


def node_report(session: Session, state: DayState) -> DayState:
    """Итог дня: выручка/расходы за день (по журналу), сводка по продажам."""
    st = engine.get_state(session)
    day = state["day"]

    # Дневные агрегаты из журнала (не из state — чтобы отчёт сходился с операциями)
    day_ops = session.query(Operation).filter(Operation.day == day).all()
    day_revenue = sum(o.amount for o in day_ops if o.type == OperationType.SELL.value)
    day_supply  = -sum(o.amount for o in day_ops
                       if o.type in (OperationType.SUPPLY.value, OperationType.AUTO.value))

    sold_total = sum(s["sold"] for s in state.get("sales", []))
    by_product: dict[str, dict] = {}
    for s in state.get("sales", []):
        b = by_product.setdefault(s["product_key"], {"sold": 0, "revenue": 0})
        b["sold"] += s["sold"]
        b["revenue"] += s["revenue"]

    report = {
        "day": day,
        "buyers": len(state.get("customer_decisions", [])),
        "missed_buyers": state.get("missed_buyers", 0),
        "sold": sold_total,
        "revenue": day_revenue,
        "supply_cost": day_supply,
        "by_product": by_product,
        "auto_triggered": [a for a in state.get("auto_actions", []) if a.get("ok")],
        "auto_failed": [a for a in state.get("auto_actions", []) if not a.get("ok") and a.get("product")],
        "money_after": st.money,
    }
    return {**state, "day_report": report}


def build_day_graph(session: Session):
    """Возвращает скомпилированный граф. session прокидывается в ноды через замыкание."""
    g = StateGraph(DayState)

    g.add_node("snapshot", node_snapshot)
    g.add_node("automation", node_automation)
    g.add_node("automation_execute", lambda s: node_automation_execute(session, s))
    g.add_node("customers", node_customers)
    g.add_node("sales_execute", lambda s: node_sales_execute(session, s))
    g.add_node("adapt", lambda s: node_adapt(session, s))
    g.add_node("report", lambda s: node_report(session, s))

    g.add_edge(START, "snapshot")
    g.add_edge("snapshot", "automation")
    g.add_edge("automation", "automation_execute")
    g.add_edge("automation_execute", "customers")
    g.add_edge("customers", "sales_execute")
    g.add_edge("sales_execute", "adapt")
    g.add_edge("adapt", "report")
    g.add_edge("report", END)

    return g.compile()


def run_day(session: Session) -> dict:
    """Прогоняет один день. Возвращает day_report.

    Вызывается внутри уже открытой сессии (обычно db.session_scope()).
    После успешного дня увеличивает state.day на 1.
    """
    initial = _snapshot(session)
    graph = build_day_graph(session)
    final: DayState = graph.invoke(initial)

    # день завершён — сдвигаем счётчик
    st = engine.get_state(session)
    st.day += 1
    session.flush()

    return final["day_report"]


def run_days(session: Session, n: int) -> list[dict]:
    """Быстрая симуляция нескольких дней (для кнопки «⏩ 5 дней»)."""
    reports = []
    for _ in range(n):
        reports.append(run_day(session))
    return reports