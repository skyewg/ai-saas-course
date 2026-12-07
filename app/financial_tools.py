import calendar
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, literal, select, union_all

from database import categories, get_engine, incomes, transactions


def period_bounds(period: str) -> tuple[date | None, date | None]:
    """Resolve an inclusive date range; 'all' has no date restrictions."""
    if not isinstance(period, str):
        raise ValueError('Invalid period')
    today = datetime.now(ZoneInfo('Europe/Kyiv')).date()
    if period == 'all':
        return None, None
    if period in ('last_7_days', 'last_30_days'):
        days = 7 if period == 'last_7_days' else 30
        return today - timedelta(days=days - 1), today
    if period in ('this_month', 'last_month'):
        month = today.replace(day=1)
        if period == 'last_month':
            month = (month - timedelta(days=1)).replace(day=1)
        end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        return month, min(end, today) if period == 'this_month' else end
    if re.fullmatch(r'\d{4}-\d{2}', period):
        start = date.fromisoformat(period + '-01')
        return start, start.replace(day=calendar.monthrange(start.year, start.month)[1])
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}', period):
        start, end = (date.fromisoformat(part) for part in period.split('/'))
        if start > end:
            raise ValueError('Start date is after end date')
        return start, end
    raise ValueError('Invalid period')


def _combined(start: date | None, end: date | None):
    def query(table, kind):
        q = select(literal(kind).label('type'), table.c.transaction_date.label('date'),
                   table.c.amount, func.coalesce(categories.c.name, 'Без категорії').label('category'))\
            .select_from(table.outerjoin(categories, table.c.category_id == categories.c.id))
        if start is not None:
            q = q.where(table.c.transaction_date >= start)
        if end is not None:
            q = q.where(table.c.transaction_date <= end)
        return q
    return union_all(query(transactions, 'expense'), query(incomes, 'income')).subquery()


def get_transactions_summary(period: str) -> dict:
    """Get total income, total expense, balance, and counts for a period.

    Args:
        period: all, this_month, last_month, last_7_days, last_30_days, YYYY-MM,
            or an inclusive date range YYYY-MM-DD/YYYY-MM-DD. Dates use Kyiv time.
    """
    start, end = period_bounds(period)
    data = _combined(start, end)
    query = select(data.c.type, func.sum(data.c.amount).label('total'), func.count().label('count')).group_by(data.c.type)
    with get_engine().connect() as connection:
        rows = connection.execute(query).mappings().all()
    totals = {row['type']: row for row in rows}
    from decimal import Decimal
    income = totals['income']['total'] if 'income' in totals else Decimal('0')
    expense = totals['expense']['total'] if 'expense' in totals else Decimal('0')
    return {'period': period, 'start_date': start.isoformat() if start else None,
            'end_date': end.isoformat() if end else None, 'total_income': format(income, '.2f'),
            'total_expense': format(expense, '.2f'), 'balance': format(income - expense, '.2f'),
            'income_count': totals['income']['count'] if 'income' in totals else 0,
            'expense_count': totals['expense']['count'] if 'expense' in totals else 0, 'scope': 'all_users'}


def get_category_totals(period: str) -> dict:
    """Get income and expense totals by category for a period.

    Args:
        period: all, this_month, last_month, last_7_days, last_30_days, YYYY-MM,
            or inclusive YYYY-MM-DD/YYYY-MM-DD. Dates use Kyiv time.
    """
    start, end = period_bounds(period)
    data = _combined(start, end)
    query = (select(data.c.type, data.c.category, func.sum(data.c.amount).label('total'), func.count().label('count'))
             .group_by(data.c.type, data.c.category).order_by(data.c.type, func.sum(data.c.amount).desc(), data.c.category))
    with get_engine().connect() as connection:
        rows = connection.execute(query).mappings().all()
    return {'period': period, 'start_date': start.isoformat() if start else None,
            'end_date': end.isoformat() if end else None, 'scope': 'all_users',
            'categories': [{'type': row['type'], 'category': row['category'],
                            'total_amount': format(row['total'], '.2f'), 'transaction_count': row['count']} for row in rows]}


def get_top_expenses(period: str, limit: int) -> dict:
    """Get the largest individual expenses in a period, sorted by amount descending.

    Args:
        period: all, this_month, last_month, last_7_days, last_30_days, YYYY-MM,
            or inclusive YYYY-MM-DD/YYYY-MM-DD. Dates use Kyiv time.
        limit: Maximum number of expenses to return, from 1 to 50.
    """
    start, end = period_bounds(period)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError('Limit must be an integer from 1 to 50')
    query = (select(transactions.c.id, transactions.c.transaction_date, transactions.c.amount, categories.c.name.label('category'))
             .select_from(transactions.join(categories, transactions.c.category_id == categories.c.id)))
    if start is not None:
        query = query.where(transactions.c.transaction_date >= start)
    if end is not None:
        query = query.where(transactions.c.transaction_date <= end)
    query = query.order_by(transactions.c.amount.desc(), transactions.c.transaction_date.desc(), transactions.c.id.desc()).limit(limit)
    with get_engine().connect() as connection:
        rows = connection.execute(query).mappings().all()
    return {'period': period, 'start_date': start.isoformat() if start else None,
            'end_date': end.isoformat() if end else None, 'scope': 'all_users',
            'expenses': [{'id': row['id'], 'date': row['transaction_date'].isoformat(), 'amount': format(row['amount'], '.2f'),
                          'category': row['category']} for row in rows]}
