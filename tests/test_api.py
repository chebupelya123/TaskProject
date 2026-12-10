"""Тесты API через TestClient. Каждый тест — своя in-memory БД."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import db
from app.api import get_session
from main import app
from app.seed import seed


@pytest.fixture()
def client():
    """Поднимаем приложение с in-memory БД вместо shop.db."""
    db.init_db("sqlite:///:memory:")
    db.reset_db()
    with db.session_scope() as s:
        seed(s)

    def override_session():
        with db.session_scope() as s:
            yield s

    app.dependency_overrides[get_session] = override_session
    # lifespan инициализирует shop.db — нам он не нужен,
    # поэтому используем TestClient без контекста (lifespan не запускается).
    c = TestClient(app)
    yield c
    app.dependency_overrides.clear()


# ---------- чтение ----------
def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_state(client):
    r = client.get("/api/state")
    assert r.status_code == 200
    j = r.json()
    assert j["day"] == 1
    assert j["stage"] == "stall"
    assert j["money"] == 800
    assert j["profit"] == 0


def test_products_default(client):
    """Регресс: раньше падало с TypeError при low_stock_below=None."""
    r = client.get("/api/products")
    assert r.status_code == 200
    data = r.json()
    assert len(data) >= 3
    assert all("stock" in p for p in data)


def test_products_filters(client):
    r = client.get("/api/products?only_available=true")
    assert r.status_code == 200
    # на этапе «ларёк» доступны только товары с unlock_stage=0
    assert all(p["available"] for p in r.json())

    r = client.get("/api/products?low_stock_below=5")
    assert r.status_code == 200
    assert all(p["stock"] < 5 for p in r.json())

    r = client.get("/api/products?q=хлеб")
    assert r.status_code == 200
    names = [p["name"].lower() for p in r.json()]
    assert any("хлеб" in n for n in names)


def test_operations_empty(client):
    r = client.get("/api/operations")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 0
    assert data["items"] == []


# ---------- действия ----------
def test_order_and_sell(client):
    r = client.post("/api/order", json={"product_key": "bread", "qty": 5})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["cost"] == 5 * 20

    r = client.post("/api/day")
    assert r.status_code == 200
    report = r.json()
    assert report["day"] == 1
    assert "revenue" in report


def test_order_insufficient_funds(client):
    # 100 единиц сыра = 9000, а денег 800 — должно вернуть 400
    r = client.post("/api/order", json={"product_key": "cheese", "qty": 100})
    assert r.status_code == 400
    assert "Не хватает" in r.json()["detail"]

    # деньги не должны измениться
    r = client.get("/api/state")
    assert r.json()["money"] == 800


def test_withdraw(client):
    """Регресс: раньше падало с AttributeError на res.amount."""
    client.post("/api/order", json={"product_key": "bread", "qty": 10})
    client.post("/api/day")

    st = client.get("/api/state").json()
    profit = st["total_revenue"] - st["total_expenses"]
    if profit <= 0:
        pytest.skip("Прибыли нет — пропускаем (день был неудачным)")

    amount = min(50, st["money"])
    r = client.post("/api/withdraw", json={"amount": amount})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["amount"] == amount

    after = client.get("/api/state").json()
    assert after["player_taken"] == st["player_taken"] + amount
    assert after["money"] == st["money"] - amount


def test_withdraw_too_much(client):
    r = client.post("/api/withdraw", json={"amount": 999999})
    assert r.status_code == 400


def test_days(client):
    r = client.post("/api/days?n=3")
    assert r.status_code == 200
    reports = r.json()
    assert len(reports) == 3
    st = client.get("/api/state").json()
    assert st["day"] == 4  # 1 + 3


def test_auto_config(client):
    r = client.post("/api/auto", json={"enabled": True, "threshold": 5, "target": 15})
    assert r.status_code == 200
    assert r.json()["auto"]["enabled"] is True
    assert r.json()["auto"]["threshold"] == 5


def test_adapt_reset(client):
    # сдвинем demand_factor через несколько дней
    client.post("/api/days?n=3")
    r = client.post("/api/adapt/reset")
    assert r.status_code == 200
    # после сброса все множители = 1.0
    products = client.get("/api/products").json()
    assert all(abs(p["demand_factor"] - 1.0) < 1e-6 for p in products)


def test_expand_requires_conditions(client):
    r = client.post("/api/expand")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "день" in detail.lower() or "деньги" in detail.lower()


def test_reconcile(client):
    client.post("/api/order", json={"product_key": "bread", "qty": 10})
    client.post("/api/day")
    r = client.get("/api/reconcile")
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert j["revenue"]["ok"]
    assert j["expenses"]["ok"]
    assert j["withdraw"]["ok"]


# ---------- статика ----------
def test_index_html_exists(client):
    r = client.get("/")
    assert r.status_code == 200
    # либо HTML, либо JSON-заглушка — оба варианта допустимы,
    # главное — не 500
    assert r.text  # не пусто


def test_static_files_served(client):
    for path in ("/static/index.html", "/static/style.css", "/static/app.js"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"