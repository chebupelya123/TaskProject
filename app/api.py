"""REST-роутер. Единственные изменяющие игру эндпоинты:
- POST /api/day, POST /api/days
- POST /api/order, POST /api/withdraw
- POST /api/auto, POST /api/adapt/reset, POST /api/expand
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import engine
from app.db import session_scope
from app.graph import run_day, run_days
from app.models import GameState, Operation, Product
from app.schemas import (
    AutoConfigRequest, DayReportOut, OperationOut, OrderRequest,
    ProductOut, ReconcileOut, StateOut, WithdrawRequest,
)

router = APIRouter(prefix="/api")

def get_session():
    with session_scope() as session:
        yield session

def state_out(st:GameState) -> StateOut:
    return StateOut(
        day=st.day,
        stage=st.stage,
        money=st.money,
        player_taken=st.player_taken,
        total_revenue=st.total_revenue,
        total_expenses=st.total_expenses,
        profit=st.total_revenue - st.total_expenses,
        auto={
            "enabled": st.auto_enabled,
            "threshold": st.auto_threshold,
            "target": st.auto_target,
            "log": st.auto_log,
        },
        adapt_last_reset_day=st.adapt_last_reset_day,
    )

def product_out(p:Product, stage_idx: int) -> ProductOut:
    return ProductOut(
        id=p.id, key=p.key, name=p.name, icon=p.icon,
        buy_price=p.buy_price, sell_price=p.sell_price,
        stock=p.stock, sold_total=p.sold_total,
        unlock_stage=p.unlock_stage,
        demand_factor=round(p.demand_factor, 3),
        available=p.unlock_stage <= stage_idx,

    )

def op_out(o:Operation) -> OperationOut:
    return OperationOut(
        id=o.id, day=o.day, type=o.type, product_name=o.product_name,
        qty=o.qty, amount=o.amount, stock_after=o.stock_after,
        money_after=o.money_after, note=o.note or "",
    )

#Раздел с получением данных

@router.get("/state", response_model=StateOut)
def get_state(session: Session = Depends(get_session)):
    return state_out(engine.get_state(session))

@router.get("/products", response_model=list[ProductOut])
def list_products(
    q: str | None = Query(None, description="Поиск по имени/ключу"),
    only_available: bool = False,
    low_stock_below: int | None = Query(None, ge=0),
    session: Session = Depends(get_session),
):
    st = engine.get_state(session)
    stage_idx = {"stall": 0, "shop": 1, "chain": 2}[st.stage]

    rows = session.query(Product).order_by(Product.id).all()
    out: list[ProductOut] = []
    for p in rows:
        if only_available and p.unlock_stage > stage_idx:
            continue
        if q:
            ql = q.lower()
            if ql not in p.name.lower() and ql not in p.key.lower():
                continue
        if low_stock_below is not None and p.stock >= low_stock_below:
            continue
        out.append(product_out(p, stage_idx))
    return out

@router.get("/operations")
def list_operations(
    type: str | None = Query(None, description="supply|sell|buy|withdraw|auto"),
    product: str | None = Query(None, description="Подстрока в product_name"),
    day_from: int | None = Query(None, ge=1),
    day_to: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
):
    q = session.query(Operation)
    if type:
        q = q.filter(Operation.type == type)
    if product:
        q = q.filter(Operation.product_name.ilike(f"%{product}%"))
    if day_from is not None:
        q = q.filter(Operation.day >= day_from)
    if day_to is not None:
        q = q.filter(Operation.day <= day_to)

    total = q.count()
    rows = q.order_by(Operation.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [op_out(o) for o in rows],
    }


@router.get("/reconcile", response_model=ReconcileOut)
def reconcile(session: Session = Depends(get_session)):
    return engine.reconcile(session)


#Раздел с вводом

@router.post("/day", response_model=DayReportOut)
def post_day(session: Session = Depends(get_session)):
    return run_day(session)

@router.post("/days", response_model=list[DayReportOut])
def post_days(
        n: int = Query(5,ge=1, le=30),
        session: Session = Depends(get_session),
):
    return run_days(session, n)

@router.post("/order")
def post_order(req: OrderRequest, session: Session = Depends(get_session)):
    res = engine.order_product(session, req.product_key, req.qty)
    if not res.ok:
        raise HTTPException(status_code=400, detail=res.reason)
    return {"ok": True, "cost": res.cost, "operation_id": res.operation_id}

@router.post("/withdraw")
def post_withdraw(req: WithdrawRequest, session: Session = Depends(get_session)):
    res = engine.withdraw_player(session, req.amount)
    if not res.ok:
        raise HTTPException(status_code=400, detail=res.reason)
    return {"ok": True, "amount": res.cost, "operation_id": res.operation_id}

@router.post("/auto", response_model=StateOut)
def post_auto(req: AutoConfigRequest, session: Session = Depends(get_session)):
    st = engine.get_state(session)
    st.auto_enabled = req.enabled
    st.auto_threshold = req.threshold
    st.auto_target = req.target
    st.auto_log = (
        f"Автоматизация {'включена' if req.enabled else 'выключена'}: "
        f"порог={req.threshold}, заказ до={req.target}"
    )
    session.flush()
    return state_out(st)


@router.post("/adapt/reset", response_model=StateOut)
def post_adapt_reset(session: Session = Depends(get_session)):
    st = engine.get_state(session)
    for p in session.query(Product).all():
        p.demand_factor = 1.0
    st.adapt_last_reset_day = st.day
    session.flush()
    return state_out(st)

@router.post("/expand")
def post_expand(session: Session = Depends(get_session)):
    res = engine.expand_stage(session)
    if not res.ok:
        raise HTTPException(status_code=400, detail=res.reason)
    return {"ok": True, "cost": res.cost}


