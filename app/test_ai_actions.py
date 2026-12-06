import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import create_engine, select

import ai_actions
import database
from api import validate_action_request


THREAD_ID = 'a' * 32
ACTION_DATA = ('expense', Decimal('450.00'), 'таксі', date(2026, 12, 6))


class ActionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite+pysqlite:///:memory:')
        with self.engine.begin() as connection:
            connection.exec_driver_sql('CREATE TABLE transactions (id BIGINT PRIMARY KEY, user_id BIGINT, category_id BIGINT, amount NUMERIC, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, transaction_date DATE)')
            connection.exec_driver_sql('CREATE TABLE incomes (id BIGINT PRIMARY KEY, user_id BIGINT, category_id BIGINT, amount NUMERIC, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, transaction_date DATE)')
        ai_actions.metadata.create_all(self.engine)
        self.engine_patch = patch.object(ai_actions, 'get_engine', return_value=self.engine)
        self.engine_patch.start()
        self.addCleanup(self.engine_patch.stop)
        self.addCleanup(self.engine.dispose)

    def audit_events(self, action_id):
        with self.engine.connect() as connection:
            rows = connection.execute(select(ai_actions.action_audit)
                                      .where(ai_actions.action_audit.c.action_id == action_id)
                                      .order_by(ai_actions.action_audit.c.created_at,
                                                ai_actions.action_audit.c.event)).mappings().all()
        return rows

    def test_confirm_creates_once_and_changes_status(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        calls = []

        def save(connection, *args):
            calls.append(args)
            return 42

        with patch.object(ai_actions, '_save_web_transaction', side_effect=save):
            self.assertEqual(ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA), 42)
            with self.assertRaises(ai_actions.ActionNotPending):
                ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA)
        self.assertEqual(calls, [ACTION_DATA])
        with self.engine.connect() as connection:
            action = connection.execute(select(ai_actions.pending_actions)).mappings().one()
        self.assertEqual(action['status'], 'confirmed')
        self.assertEqual(action['transaction_id'], '42')
        events = self.audit_events(action_id)
        self.assertEqual({row['event'] for row in events}, {'pending', 'confirmed'})
        self.assertEqual(len(events), 2)
        confirmed = next(row for row in events if row['event'] == 'confirmed')
        self.assertEqual(confirmed['transaction_id'], 42)
        self.assertEqual(confirmed['amount'], Decimal('450.00'))

    def test_cancel_prevents_confirmation(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        ai_actions.cancel_action(action_id, THREAD_ID)
        with self.assertRaises(ai_actions.ActionNotPending):
            ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA)
        with self.assertRaises(ai_actions.ActionNotPending):
            ai_actions.cancel_action(action_id, THREAD_ID)
        self.assertEqual({row['event'] for row in self.audit_events(action_id)}, {'pending', 'cancelled'})

    def test_unknown_or_other_thread_cannot_change_action(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        with self.assertRaises(ai_actions.ActionNotFound):
            ai_actions.cancel_action(action_id, 'b' * 32)
        with self.assertRaises(ai_actions.ActionNotFound):
            ai_actions.cancel_action('0' * 32, THREAD_ID)

    def test_failed_transaction_keeps_action_pending(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        with patch.object(ai_actions, '_save_web_transaction', side_effect=RuntimeError('database error')):
            with self.assertRaises(RuntimeError):
                ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA)
        with self.engine.connect() as connection:
            status = connection.execute(select(ai_actions.pending_actions.c.status)).scalar_one()
        self.assertEqual(status, 'pending')
        self.assertEqual([row['event'] for row in self.audit_events(action_id)], ['pending'])

    def test_existing_pending_action_can_be_confirmed_when_audit_table_is_new(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        ai_actions.action_audit.drop(self.engine)
        with patch.object(ai_actions, '_save_web_transaction', return_value=9):
            ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA)
        self.assertEqual([row['event'] for row in self.audit_events(action_id)], ['confirmed'])

    def test_audit_failure_rolls_back_transaction_and_status(self):
        action_id = ai_actions.create_action(THREAD_ID, *ACTION_DATA)
        original_write_audit = ai_actions._write_audit

        def save(connection, *args):
            connection.execute(database.transactions.insert().values(
                id=2, user_id=1, category_id=1, amount=Decimal('450.00'),
                transaction_date=date(2026, 12, 6),
            ))
            return 2

        def audit(connection, **values):
            if values['event'] == 'confirmed':
                raise RuntimeError('audit unavailable')
            return original_write_audit(connection, **values)

        with patch.object(ai_actions, '_save_web_transaction', side_effect=save), \
                patch.object(ai_actions, '_write_audit', side_effect=audit):
            with self.assertRaises(RuntimeError):
                ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA)
        with self.engine.connect() as connection:
            status = connection.execute(select(ai_actions.pending_actions.c.status)).scalar_one()
            count = connection.execute(select(database.transactions.c.id)).all()
        self.assertEqual(status, 'pending')
        self.assertEqual(count, [])
        self.assertEqual([row['event'] for row in self.audit_events(action_id)], ['pending'])

    def seed_expense(self):
        with self.engine.begin() as connection:
            connection.execute(database.transactions.insert().values(
                id=1, user_id=1, category_id=1, amount=Decimal('450.00'),
                transaction_date=date(2026, 12, 6),
            ))

    def test_update_requires_pending_and_current_target(self):
        self.seed_expense()
        action_id = ai_actions.create_update_action(
            THREAD_ID, 1, 'expense', 'expense', Decimal('450.00'), 'транспорт', date(2026, 12, 6),
        )
        def update(connection, *args):
            connection.execute(database.transactions.update().where(database.transactions.c.id == 1)
                               .values(amount=Decimal('450.00')))
            return 1
        with patch.object(ai_actions, '_update_transaction', side_effect=update) as mocked:
            self.assertEqual(ai_actions.confirm_action(
                action_id, THREAD_ID, 'expense', Decimal('450.00'), 'транспорт',
                date(2026, 12, 6), 'update'), 1)
            with self.assertRaises(ai_actions.ActionNotPending):
                ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA, 'update')
        self.assertEqual(mocked.call_count, 1)
        events = self.audit_events(action_id)
        self.assertEqual({row['event'] for row in events}, {'pending', 'confirmed'})
        self.assertTrue(all(row['kind'] == 'update' and row['target_id'] == 1 for row in events))
        self.assertEqual(next(row for row in events if row['event'] == 'pending')['previous_category_id'], 1)

    def test_update_rejects_stale_or_missing_target(self):
        self.seed_expense()
        action_id = ai_actions.create_update_action(
            THREAD_ID, 1, 'expense', 'expense', Decimal('450.00'), 'транспорт', date(2026, 12, 6),
        )
        with self.engine.begin() as connection:
            connection.execute(database.transactions.update().where(database.transactions.c.id == 1)
                               .values(amount=Decimal('500.00')))
        with self.assertRaises(ai_actions.ActionConflict):
            ai_actions.confirm_action(action_id, THREAD_ID, *ACTION_DATA, 'update')
        ai_actions.cancel_action(action_id, THREAD_ID, 'update')
        self.assertEqual({row['event'] for row in self.audit_events(action_id)}, {'pending', 'cancelled'})
        with self.assertRaises(ai_actions.ActionNotFound):
            ai_actions.create_update_action(THREAD_ID, 999, 'expense', *ACTION_DATA)


class ActionPayloadTests(unittest.TestCase):
    def test_amount_must_be_positive(self):
        for amount in ('0', '-5', 'abc'):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                validate_action_request({'thread_id': THREAD_ID, 'type': 'expense',
                                         'amount': amount, 'category': 'таксі'}, transaction=True)

    def test_type_must_be_income_or_expense(self):
        with self.assertRaises(ValueError):
            validate_action_request({'thread_id': THREAD_ID, 'type': 'transfer',
                                     'amount': '5', 'category': 'таксі'}, transaction=True)

    def test_update_must_identify_an_existing_record_shape(self):
        payload = {'thread_id': THREAD_ID, 'kind': 'update', 'type': 'expense',
                   'amount': '450', 'category': 'транспорт', 'target_type': 'expense'}
        for target_id in (None, 0, True, '1'):
            with self.subTest(target_id=target_id), self.assertRaises(ValueError):
                validate_action_request({**payload, 'target_id': target_id},
                                        transaction=True, require_target=True)


if __name__ == '__main__':
    unittest.main()
