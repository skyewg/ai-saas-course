"""Gemini tools that prepare actions; they never change financial records."""

from decimal import Decimal, InvalidOperation

from ai_actions import ActionNotFound, create_action, create_update_action
from database import get_transactions
from transaction_validation import validate_transaction


def build_action_tools(thread_id: str):
    pending_actions: list[dict] = []
    clarifications: list[dict] = []

    def needs_clarification(reason: str, candidates: list[dict] | None = None) -> dict:
        result = {'status': 'needs_clarification', 'reason': reason}
        if candidates:
            result['candidates'] = candidates
        clarifications.append(result)
        return result

    def propose_create_transaction(operation_type: str, amount: str, category: str,
                                   date: str = '') -> dict:
        """Prepare an income or expense proposed by the user, awaiting confirmation.

        Call this for requests to add or record a transaction. Never claim it was saved.
        Ask the user for missing type, amount, or category rather than guessing.

        Args:
            operation_type: 'income' or 'expense'.
            amount: Positive monetary amount as a string, for example '450.00'.
            category: Text category, for example 'таксі'.
            date: Transaction date YYYY-MM-DD; empty string means today in Kyiv.
        """
        if pending_actions:
            return {'status': 'pending', 'action': pending_actions[0]}
        try:
            kind, value, name, transaction_date = validate_transaction({
                'type': operation_type, 'amount': amount, 'category': category, 'date': date,
            })
            if value <= 0:
                raise ValueError('Сума має бути більшою за 0.')
        except ValueError as error:
            return needs_clarification(str(error))
        action_id = create_action(thread_id, kind, value, name, transaction_date)
        pending = {'action_id': action_id, 'kind': 'create', 'type': kind,
                   'amount': format(value, '.2f'), 'category': name,
                   'date': transaction_date.isoformat()}
        pending_actions.append(pending)
        return {'status': 'pending', 'action': pending}

    def propose_update_transaction(target_type: str = '', target_date: str = '',
                                   target_category: str = '', target_amount: str = '',
                                   target_id: int = 0, new_type: str = '',
                                   new_amount: str = '', new_category: str = '',
                                   new_date: str = '') -> dict:
        """Find one existing transaction and prepare an edit awaiting confirmation.

        Use clues from the user's message and chat history. If multiple records match,
        return the candidates and ask the user which one; do not guess. This tool
        creates a pending action only when exactly one existing record matches.

        Args:
            target_type: Current type 'income' or 'expense'; empty if unknown.
            target_date: Current transaction date YYYY-MM-DD; empty if unknown.
            target_category: Current category; empty if unknown.
            target_amount: Current amount as a string; empty if unknown.
            target_id: Exact current record ID if the user identified it; otherwise 0.
            new_type: Desired type, or empty to keep the current type.
            new_amount: Desired amount as a string, or empty to keep it.
            new_category: Desired category, or empty to keep it.
            new_date: Desired date YYYY-MM-DD, or empty to keep it.
        """
        if pending_actions:
            return {'status': 'pending', 'action': pending_actions[0]}
        if target_type and target_type not in ('income', 'expense'):
            return needs_clarification('Уточніть тип запису: дохід чи витрата.')
        if not isinstance(target_id, int) or isinstance(target_id, bool) or target_id < 0:
            return needs_clarification('Уточніть ID транзакції.')
        if target_amount:
            try:
                amount_filter = Decimal(str(target_amount).replace(',', '.'))
            except InvalidOperation:
                return needs_clarification('Уточніть суму початкової транзакції.')
        else:
            amount_filter = None
        if not any((target_type, target_date, target_category, target_amount, target_id)):
            return needs_clarification('Уточніть, яку саме транзакцію змінити: дату, тип, категорію або суму.')
        candidates = [row for row in get_transactions()
                      if (not target_type or row['type'] == target_type)
                      and (not target_date or row['date'] == target_date)
                      and (not target_category or row['category'].casefold() == target_category.casefold())
                      and (amount_filter is None or Decimal(row['amount']) == amount_filter)
                      and (not target_id or row['id'] == target_id)]
        if not candidates:
            return needs_clarification('Транзакцію за цими ознаками не знайдено.')
        if len(candidates) > 1:
            return needs_clarification(
                'Знайдено кілька транзакцій. Уточніть одну з них.',
                [{'id': row['id'], 'type': row['type'], 'date': row['date'],
                  'amount': row['amount'], 'category': row['category']}
                 for row in candidates[:8]],
            )
        original = candidates[0]
        try:
            kind, value, name, transaction_date = validate_transaction({
                'type': new_type or original['type'],
                'amount': new_amount or original['amount'],
                'category': new_category or original['category'],
                'date': new_date or original['date'],
            })
            if value <= 0:
                raise ValueError('Сума має бути більшою за 0.')
        except ValueError as error:
            return needs_clarification(str(error))
        try:
            action_id = create_update_action(
                thread_id, original['id'], original['type'], kind, value, name, transaction_date,
            )
        except ActionNotFound:
            return needs_clarification('Транзакцію вже видалено. Уточніть інший запис.')
        pending = {'action_id': action_id, 'kind': 'update', 'type': kind,
                   'amount': format(value, '.2f'), 'category': name,
                   'date': transaction_date.isoformat(),
                   'target_id': original['id'], 'target_type': original['type'],
                   'previous': {'type': original['type'], 'amount': original['amount'],
                                'category': original['category'], 'date': original['date']}}
        pending_actions.append(pending)
        return {'status': 'pending', 'action': pending}

    return propose_create_transaction, propose_update_transaction, pending_actions, clarifications
