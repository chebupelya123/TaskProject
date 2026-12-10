"""SQLAlchemy-модели под ТЗ."""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Stage(str, enum.Enum):
    STALL = "stall"
    SHOP = "shop"
    CHAIN = "chain"


class OperationType(str, enum.Enum):
    SUPPLY = "supply"
    SELL = "sell"
    BUY = "buy"
    WITHDRAW = "withdraw"
    AUTO = "auto"


class Product(Base):
    __tablename__ = "products"          # ← с «s»

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    icon: Mapped[str] = mapped_column(String(16), default="📦")

    buy_price: Mapped[int] = mapped_column(Integer)
    sell_price: Mapped[int] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, default=0)
    sold_total: Mapped[int] = mapped_column(Integer, default=0)

    unlock_stage: Mapped[int] = mapped_column(Integer, default=0)
    demand_factor: Mapped[float] = mapped_column(Float, default=1.0)

    operations: Mapped[list["Operation"]] = relationship(back_populates="product")


class Operation(Base):
    __tablename__ = "operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[int] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(16), index=True)

    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id"), nullable=True
    )
    product_name: Mapped[str] = mapped_column(String(80), default="")

    qty: Mapped[int] = mapped_column(Integer, default=0)
    amount: Mapped[int] = mapped_column(Integer, default=0)

    stock_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    money_after: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    product: Mapped[Product | None] = relationship(back_populates="operations")


class GameState(Base):
    __tablename__ = "game_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    day: Mapped[int] = mapped_column(Integer, default=1)
    stage: Mapped[str] = mapped_column(String(16), default=Stage.STALL.value)

    money: Mapped[int] = mapped_column(Integer, default=800)
    player_taken: Mapped[int] = mapped_column(Integer, default=0)
    total_revenue: Mapped[int] = mapped_column(Integer, default=0)
    total_expenses: Mapped[int] = mapped_column(Integer, default=0)   # ← с «s»

    auto_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_threshold: Mapped[int] = mapped_column(Integer, default=3)
    auto_target: Mapped[int] = mapped_column(Integer, default=10)
    auto_log: Mapped[str] = mapped_column(Text, default="Автоматизация выключена.")

    adapt_last_reset_day: Mapped[int] = mapped_column(Integer, default=1)

    def stage_enum(self) -> Stage:          # ← метод на месте
        return Stage(self.stage)