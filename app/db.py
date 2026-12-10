from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app import models  # noqa: F401
from app.models import Base

engine = None
SessionLocal: sessionmaker | None = None

def init_db(url: str = "sqlite:///shop.db", *, echo: bool = False ) -> None:
    """Инициализирует глобальный engine и создаёт таблицы."""
    global engine, SessionLocal

    # Для in-memory SQLite нужен StaticPool, иначе каждая сессия — новая БД
    connect_args = {}
    pool_kwargs = {}
    if url.startswith("sqlite") and ":memory:" in url:
        from sqlalchemy.pool import StaticPool
        connect_args["check_same_thread"] = False
        pool_kwargs["poolclass"] = StaticPool
    elif url.startswith("sqlite"):
        connect_args["check_same_thread"] = False


    engine = create_engine(url, echo=echo, future=True, connect_args=connect_args, **pool_kwargs)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False,future=True)
    Base.metadata.create_all(engine)

def get_engine():
    if engine is None:
        raise RuntimeError("init_db() не вызван")
    return engine

@contextmanager
def session_scope() -> Iterator[Session]:
    if SessionLocal is None:
        raise RuntimeError("init_db() не вызван")
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

def reset_db() -> None:
    """Для тестов: удалить все таблицы и пересоздать."""
    if engine is None:
        raise RuntimeError("init_db() не вызван")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
