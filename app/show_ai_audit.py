"""Show recent AI action audit events without changing the database."""

import argparse

from sqlalchemy import inspect, select

from ai_actions import action_audit
from database import get_engine


def main() -> None:
    parser = argparse.ArgumentParser(description='Показати останні дії AI помічника.')
    parser.add_argument('--limit', type=int, default=20, help='Кількість подій (1–100, типово 20).')
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error('--limit має бути від 1 до 100.')

    engine = get_engine()
    if not inspect(engine).has_table(action_audit.name):
        print('Журнал ще порожній.')
        return
    with engine.connect() as connection:
        rows = connection.execute(
            select(action_audit).order_by(action_audit.c.created_at.desc()).limit(args.limit)
        ).mappings().all()
    if not rows:
        print('Журнал ще порожній.')
        return
    for row in rows:
        target = f" ціль={row['target_type']}:{row['target_id']}" if row['target_id'] is not None else ''
        transaction = f" транзакція={row['transaction_id']}" if row['transaction_id'] is not None else ''
        print(f"{row['created_at'].isoformat()} {row['event']} {row['kind']} "
              f"action={row['action_id']}{target}{transaction} "
              f"{row['transaction_type']} {row['amount']} грн {row['category']}")


if __name__ == '__main__':
    main()
