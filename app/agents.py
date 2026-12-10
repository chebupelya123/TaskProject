"""LLM-агенты на Groq (openai/gpt-oss-120b).

Один вызов за игровой день — батч решений всех покупателей.
Формат выхода совпадает с rule-based нодой: list[{buyer_id, product_key, qty}].

Если ключа нет / USE_LLM=false / LLM упал — вызывающий код использует fallback.
"""

from __future__ import  annotations

import os
import time
from typing import Literal

from pydantic import BaseModel, Field

try:
    from langchain_groq import ChatGroq
    from langchain_core.messages import SystemMessage, HumanMessage
    _HAS_GROQ = True
except Exception:
    _HAS_GROQ = False

class CustomerDecision(BaseModel):
    """Одно решение покупателя."""
    buyer_id: int = Field(description="Порядковый номер покупателя, начиная с 1")
    product_key: str = Field(description="Ключ товара из списка доступных (например, bread)")
    qty: int = Field(ge=1, le=5, description="Сколько единиц взять (1–5)")

class CustomersBatch(BaseModel):
    """Батч решений за день."""
    decisions: list[CustomerDecision] = Field(
        default_factory=list,
        description="Список решений. Может быть пустым, если все ушли без покупки.",
    )
    missed: int = Field(
        default=0, ge=0,
        description="Сколько покупателей ушло без покупки (нет нужного товара)",
    )


def _make_llm():
    if not _HAS_GROQ:
        raise RuntimeError("langchain не установлен")
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("ключ не найден")
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    return ChatGroq(api_key=api_key, model=model, temperature=0.6)

SYSTEM_PROMPT = """Ты — симулятор покупателей в маленьком магазине.
Твоя задача — за один ответ сгенерировать реалистичный поток покупок за день.

Правила:
- Покупатели ходят за товарами из списка AVAILABLE. Не выдумывай товары вне списка.
- Если товара с высоким спросом мало — покупатели могут взять меньше или уйти без покупки.
- Если товара НЕТ в наличии (stock=0) — этот товар покупать нельзя.
- Количество qty: 1–3 обычно, до 5 если товар дешёвый и спрос высокий.
- demand_factor показывает, насколько товар популярен сейчас (1.0 — база, >1 — спрос вырос).
- Всего покупателей должно быть примерно столько, сколько указано в TARGET_BUYERS.
- Часть покупателей (missed) может уйти без покупки — если нужного товара нет или дорого.
- Не придумывай buyer_id больше TARGET_BUYERS.
"""


def _user_prompt(snapshot: dict) -> str:
    products = snapshot['products']
    stage = snapshot['stage']
    day = snapshot['day']
    target = snapshot['target_buyers']

    lines = [f"DAY={day} STAGE = {stage} TARGET_BUYERS = {target}", "", "AVAILABLE:"]
    for p in products:
        lines.append(
            f"- {p['key']}: name={p['name']}, stock={p['stock']}, "
            f"sell={p['sell']}, demand_factor={p['demand_factor']:.2f}"
        )
    return "\n".join(lines)

def generate_customer_decisions(
        snapshot: dict,
        *,
        max_attempts: int = 3,
        base_delay: float = 2.0,
) -> dict | None:
    """Возвращает {"decisions": [...], "missed": int} или None при провале.

    snapshot: {day, stage, products: [...], target_buyers: int}
    """

    try:
        llm = _make_llm()
    except Exception:
        return None
    structured = llm.with_structured_output(CustomersBatch)

    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result: CustomersBatch = structured.invoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=_user_prompt(snapshot)),
            ])
            return {
                "decisions": [d.model_dump() for d in result.decisions],
                "missed": result.missed,
            }
        except Exception as e:  # noqa: BLE001
            last_err = e
            # экспоненциальная пауза только для rate-limit-подобных ошибок
            msg = str(e).lower()
            if "rate" in msg or "429" in msg or "too many" in msg:
                time.sleep(base_delay * (2 ** (attempt - 1)))
            else:
                break

        _ = last_err  # можно залогировать
        return None