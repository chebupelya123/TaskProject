"""Pydantic-схемы для API. Плоские, без ORM-магии."""
from __future__ import annotations

from pydantic import BaseModel, Field

class ProductOut(BaseModel):
    id: int
    key: str
    name: str
    icon: str
    buy_price: int
    sell_price: int
    stock: int
    sold_total: int
    unlock_stage: int
    demand_factor: float
    available: bool


class OperationOut(BaseModel):
    id: int
    day: int
    type: str
    product_name: str
    qty: int
    amount: int
    stock_after: int | None
    money_after: int
    note: str

class StateOut(BaseModel):
    day: int
    stage: str
    money: int
    player_taken: int
    total_revenue: int
    total_expenses: int
    profit: int
    auto: dict
    adapt_last_reset_day: int

class DayReportOut(BaseModel):
    day: int
    buyers: int
    missed_buyers: int
    sold: int
    revenue: int
    supply_cost: int
    by_product:dict
    auto_triggered: list
    auto_failed: list
    money_after: int

class OrderRequest(BaseModel):
    product_key: str
    qty: int = Field(gt=0)

class WithdrawRequest(BaseModel):
    amount: int = Field(gt=0)

class AutoConfigRequest(BaseModel):
    enabled: bool
    threshold: int = Field(ge=0)
    target: int = Field(ge=1)

class ReconcileOut(BaseModel):
    ok: bool
    revenue: dict
    expenses: dict
    withdraw: dict
    stock_issues: list
    money: int


