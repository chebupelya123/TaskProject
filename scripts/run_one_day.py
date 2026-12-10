"""Прогон одного дня из консоли — чтобы проверить живой Groq без UI.

Запуск:
    python -m scripts.run_one_day
"""

from __future__ import annotations

from dotenv import load_dotenv
from app import db,engine
from app.graph import run_day
from app.seed import seed


def main():
    load_dotenv()
    db.init_db("sqlite:///shop.db")
    with db.session_scope() as session:
        seed(session)
        before = engine.get_state(session)
        print(f"День {before.day}, этап={before.stage}, деньги={before.money}")
        report = run_day(session)
        after = engine.get_state(session)
        print("\n=== Отчёт дня ===")
        for k, v in report.items():
            print(f"{k}: {v}")
        print(f"\nДень {after.day}, деньги={after.money}")
        rep = engine.reconcile(session)
        print(f"Сверка: ok={rep['ok']}")

if __name__ == "__main__":
    main()