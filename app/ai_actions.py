"""Persistent, single-use actions proposed in the AI chat."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import BigInteger, CheckConstraint, Column, Date, DateTime, MetaData, Numeric, String, Table, func, select

from database import _save_web_transaction, _update_transaction, get_engine, incomes, transactions


metadata = MetaData()
pending_actions = Table(
    'ai_pending_actions', metadata,
    Column('id', String(32), primary_key=True),
    Column('thread_id', String(32), nullable=False, index=True),
    Column('status', String(16), nullable=False),
    Column('type', String(16), nullable=False),
    Column('amount', Numeric(12, 2), nullable=False),
    Column('category', String(100), nullable=False),
    Column('transaction_date', Date, nullable=False),
    Column('transaction_id', String(20)),
    Column('created_at', DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("status IN ('pending', 'confirmed', 'cancelled')", name='ck_ai_action_status'),
    CheckConstraint("type IN ('income', 'expense')", name='ck_ai_action_type'),
    CheckConstraint('amount > 0', name='ck_ai_action_amount_positive'),
)

update_actions = Table(
    'ai_pending_updates', metadata,
    Column('id', String(32), primary_key=True),
    Column('thread_id', String(32), nullable=False, index=True),
    Column('status', String(16), nullable=False),
    Column('target_id', BigInteger, nullable=False),
    Column('target_type', String(16), nullable=False),
    Column('original_amount', Numeric(12, 2), nullable=False),
    Column('original_category_id', BigInteger),
    Column('original_date', Date, nullable=False),
    Column('type', String(16), nullable=False),
    Column('amount', Numeric(12, 2), nullable=False),
    Column('category', String(100), nullable=False),
    Column('transaction_date', Date, nullable=False),
    Column('transaction_id', BigInteger),
    Column('created_at', DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("status IN ('pending', 'confirmed', 'cancelled')", name='ck_ai_update_status'),
    CheckConstraint("target_type IN ('income', 'expense')", name='ck_ai_update_target_type'),
    CheckConstraint("type IN ('income', 'expense')", name='ck_ai_update_type'),
    CheckConstraint('amount > 0', name='ck_ai_update_amount_positive'),
)

action_audit = Table(
    'ai_action_audit', metadata,
    Column('id', String(32), primary_key=True),
    Column('action_id', String(32), nullable=False, index=True),
    Column('thread_id', String(32), nullable=False, index=True),
    Column('kind', String(16), nullable=False),
    Column('event', String(16), nullable=False),
    Column('target_type', String(16)),
    Column('target_id', BigInteger),
    Column('transaction_type', String(16), nullable=False),
    Column('transaction_id', BigInteger),
    Column('amount', Numeric(12, 2), nullable=False),
    Column('category', String(100), nullable=False),
    Column('transaction_date', Date, nullable=False),
    Column('previous_amount', Numeric(12, 2)),
    Column('previous_category_id', BigInteger),
    Column('previous_date', Date),
    Column('created_at', DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("kind IN ('create', 'update')", name='ck_ai_audit_kind'),
    CheckConstraint("event IN ('pending', 'confirmed', 'cancelled')", name='ck_ai_audit_event'),
)


class ActionNotFound(Exception):
    pass


class ActionNotPending(Exception):
    pass


class ActionConflict(Exception):
    pass


def create_action_table() -> None:
    metadata.create_all(get_engine(), tables=[pending_actions, action_audit], checkfirst=True)


def create_update_table() -> None:
    metadata.create_all(get_engine(), tables=[update_actions, action_audit], checkfirst=True)


def ensure_audit_table() -> None:
    action_audit.create(get_engine(), checkfirst=True)


def _write_audit(connection, *, action_id: str, thread_id: str, kind: str, event: str,
                 operation_type: str, amount: Decimal, category: str,
                 transaction_date: date, transaction_id: int | None = None,
                 target_type: str | None = None, target_id: int | None = None,
                 previous_amount: Decimal | None = None,
                 previous_category_id: int | None = None,
                 previous_date: date | None = None) -> None:
    connection.execute(action_audit.insert().values(
        id=uuid4().hex, action_id=action_id, thread_id=thread_id, kind=kind, event=event,
        target_type=target_type, target_id=target_id, transaction_type=operation_type,
        transaction_id=transaction_id, amount=amount, category=category,
        transaction_date=transaction_date, previous_amount=previous_amount,
        previous_category_id=previous_category_id, previous_date=previous_date,
    ))


def create_action(thread_id: str, operation_type: str, amount: Decimal,
                  category: str, transaction_date: date) -> str:
    create_action_table()
    action_id = uuid4().hex
    with get_engine().begin() as connection:
        connection.execute(pending_actions.insert().values(
            id=action_id, thread_id=thread_id, status='pending', type=operation_type,
            amount=amount, category=category, transaction_date=transaction_date,
        ))
        _write_audit(
            connection, action_id=action_id, thread_id=thread_id, kind='create', event='pending',
            operation_type=operation_type, amount=amount, category=category,
            transaction_date=transaction_date,
        )
    return action_id


def create_update_action(thread_id: str, target_id: int, target_type: str,
                         operation_type: str, amount: Decimal, category: str,
                         transaction_date: date) -> str:
    create_update_table()
    source = incomes if target_type == 'income' else transactions
    action_id = uuid4().hex
    with get_engine().begin() as connection:
        original = connection.execute(
            select(source.c.amount, source.c.category_id, source.c.transaction_date)
            .where(source.c.id == target_id).with_for_update()
        ).one_or_none()
        if original is None:
            raise ActionNotFound()
        connection.execute(update_actions.insert().values(
            id=action_id, thread_id=thread_id, status='pending', target_id=target_id,
            target_type=target_type, original_amount=original.amount,
            original_category_id=original.category_id, original_date=original.transaction_date,
            type=operation_type, amount=amount, category=category, transaction_date=transaction_date,
        ))
        _write_audit(
            connection, action_id=action_id, thread_id=thread_id, kind='update', event='pending',
            operation_type=operation_type, amount=amount, category=category,
            transaction_date=transaction_date, target_type=target_type, target_id=target_id,
            previous_amount=original.amount, previous_category_id=original.category_id,
            previous_date=original.transaction_date,
        )
    return action_id


def _lock_pending_action(connection, table, action_id: str, thread_id: str):
    action = connection.execute(
        select(table).where(
            table.c.id == action_id,
            table.c.thread_id == thread_id,
        ).with_for_update()
    ).mappings().one_or_none()
    if action is None:
        raise ActionNotFound()
    if action['status'] != 'pending':
        raise ActionNotPending()
    return action


def confirm_action(action_id: str, thread_id: str, operation_type: str,
                   amount: Decimal, category: str, transaction_date: date,
                   kind: str = 'create') -> int:
    ensure_audit_table()
    with get_engine().begin() as connection:
        table = update_actions if kind == 'update' else pending_actions
        action = _lock_pending_action(connection, table, action_id, thread_id)
        if kind == 'update':
            source = incomes if action['target_type'] == 'income' else transactions
            current = connection.execute(
                select(source.c.amount, source.c.category_id, source.c.transaction_date)
                .where(source.c.id == action['target_id']).with_for_update()
            ).one_or_none()
            if current is None:
                raise ActionNotFound()
            if (current.amount != action['original_amount'] or
                    current.category_id != action['original_category_id'] or
                    current.transaction_date != action['original_date']):
                raise ActionConflict()
            transaction_id = _update_transaction(
                connection, action['target_id'], action['target_type'],
                operation_type, amount, category, transaction_date,
            )
            if transaction_id is None:
                raise ActionNotFound()
        else:
            transaction_id = _save_web_transaction(connection, operation_type, amount, category, transaction_date)
        connection.execute(table.update().where(table.c.id == action_id).values(
            status='confirmed', type=operation_type, amount=amount, category=category,
            transaction_date=transaction_date, transaction_id=transaction_id,
        ))
        _write_audit(
            connection, action_id=action_id, thread_id=thread_id, kind=kind, event='confirmed',
            operation_type=operation_type, amount=amount, category=category,
            transaction_date=transaction_date, transaction_id=transaction_id,
            target_type=action['target_type'] if kind == 'update' else None,
            target_id=action['target_id'] if kind == 'update' else None,
            previous_amount=action['original_amount'] if kind == 'update' else None,
            previous_category_id=action['original_category_id'] if kind == 'update' else None,
            previous_date=action['original_date'] if kind == 'update' else None,
        )
    return transaction_id


def cancel_action(action_id: str, thread_id: str, kind: str = 'create') -> None:
    ensure_audit_table()
    with get_engine().begin() as connection:
        table = update_actions if kind == 'update' else pending_actions
        action = _lock_pending_action(connection, table, action_id, thread_id)
        connection.execute(table.update().where(table.c.id == action_id).values(status='cancelled'))
        _write_audit(
            connection, action_id=action_id, thread_id=thread_id, kind=kind, event='cancelled',
            operation_type=action['type'], amount=action['amount'], category=action['category'],
            transaction_date=action['transaction_date'],
            target_type=action['target_type'] if kind == 'update' else None,
            target_id=action['target_id'] if kind == 'update' else None,
            previous_amount=action['original_amount'] if kind == 'update' else None,
            previous_category_id=action['original_category_id'] if kind == 'update' else None,
            previous_date=action['original_date'] if kind == 'update' else None,
        )
