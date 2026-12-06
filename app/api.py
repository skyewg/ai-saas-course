import asyncio
import logging
import os
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from aiohttp import web

from ai_analysis import AnalysisUnavailable, analyze_transactions
from ai_chat import ChatUnavailable, chat_reply
from ai_actions import (ActionConflict, ActionNotFound, ActionNotPending, cancel_action,
                        confirm_action, create_action, create_update_action)
from database import delete_transaction, get_summary, get_transactions, save_web_transaction, update_transaction


def validate_transaction(data: object) -> tuple[str, Decimal, str, date]:
    if not isinstance(data, dict):
        raise ValueError("Надішліть дані у форматі JSON-об’єкта.")

    operation_type = data.get("type")
    types = {"expense": "expense", "income": "income", "витрата": "expense", "витрати": "expense", "дохід": "income"}
    if not isinstance(operation_type, str) or operation_type.strip().casefold() not in types:
        raise ValueError("Тип операції має бути income або expense.")
    operation_type = types[operation_type.strip().casefold()]

    amount_input = data.get("amount")
    if isinstance(amount_input, bool) or not isinstance(amount_input, (str, int, Decimal)):
        raise ValueError("Вкажіть невід’ємну суму з не більше ніж двома знаками після коми.")
    amount_text = str(amount_input).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", amount_text):
        raise ValueError("Вкажіть невід’ємну суму з не більше ніж двома знаками після коми.")
    amount = Decimal(amount_text)

    category = data.get("category")
    if not isinstance(category, str):
        raise ValueError("Категорія має містити лише літери.")
    category = category.strip().casefold()
    if (not category or len(category) > 100 or not any(char.isalpha() for char in category)
            or any(not (unicodedata.category(char)[0] in ("L", "M") or char in " '-’ʼ") for char in category)):
        raise ValueError("Категорія має містити лише літери, пробіли, дефіс або апостроф (до 100 символів).")

    date_input = data.get("date")
    if date_input in (None, ""):
        transaction_date = datetime.now(ZoneInfo("Europe/Kyiv")).date()
    else:
        if not isinstance(date_input, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date_input):
            raise ValueError("Вкажіть дату у форматі РРРР-ММ-ДД.")
        try:
            transaction_date = date.fromisoformat(date_input)
        except ValueError:
            raise ValueError("Вкажіть дійсну дату у форматі РРРР-ММ-ДД.") from None

    return operation_type, amount, category, transaction_date


async def create_transaction_handler(request: web.Request) -> web.Response:
    if request.content_type != "application/json":
        return web.json_response({"error": "Надішліть дані у форматі JSON."}, status=415)
    try:
        data = json.loads(await request.text(), parse_float=Decimal)
        operation_type, amount, category, transaction_date = validate_transaction(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Некоректний JSON."}, status=400)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)

    try:
        transaction_id = await asyncio.to_thread(
            save_web_transaction, operation_type, amount, category, transaction_date
        )
    except Exception as error:
        logging.error("Не вдалося зберегти транзакцію: %s", type(error).__name__)
        return web.json_response({"error": "Не вдалося зберегти транзакцію."}, status=503)

    return web.json_response({
        "id": transaction_id,
        "type": operation_type,
        "amount": format(amount, ".2f"),
        "category": category,
        "date": transaction_date.isoformat(),
    }, status=201)


async def transactions_handler(request: web.Request) -> web.Response:
    try:
        transactions = await asyncio.to_thread(get_transactions)
    except Exception as error:
        logging.error("Не вдалося отримати транзакції: %s", type(error).__name__)
        return web.json_response({"error": "Не вдалося отримати транзакції."}, status=503)

    return web.json_response(transactions)


async def summary_handler(request: web.Request) -> web.Response:
    try:
        summary = await asyncio.to_thread(get_summary)
    except Exception as error:
        logging.error("Не вдалося отримати підсумок: %s", type(error).__name__)
        return web.json_response({"error": "Не вдалося отримати підсумок."}, status=503)

    return web.json_response(summary)


async def analyze_transactions_handler(request: web.Request) -> web.Response:
    try:
        transactions = await asyncio.to_thread(get_transactions)
    except Exception as error:
        logging.error('Не вдалося отримати транзакції для аналізу: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося отримати транзакції.'}, status=503)

    try:
        result = await asyncio.to_thread(analyze_transactions, transactions)
    except AnalysisUnavailable as error:
        return web.json_response({'error': str(error)}, status=503)
    except Exception as error:
        logging.error('Не вдалося проаналізувати транзакції: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося проаналізувати транзакції.'}, status=503)
    return web.json_response(result)


async def chat_handler(request: web.Request) -> web.Response:
    if request.content_type != 'application/json':
        return web.json_response({'error': 'Надішліть JSON.'}, status=415)
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({'error': 'Некоректний JSON.'}, status=400)
    if not isinstance(data, dict):
        return web.json_response({'error': 'Очікується JSON-об’єкт.'}, status=400)
    thread_id, message = data.get('thread_id'), data.get('message')
    if not isinstance(thread_id, str) or not re.fullmatch(r'[0-9a-f]{32}', thread_id):
        return web.json_response({'error': 'Некоректний thread_id.'}, status=400)
    if not isinstance(message, str) or not message.strip() or len(message) > 4000:
        return web.json_response({'error': 'Повідомлення має містити від 1 до 4000 символів.'}, status=400)
    try:
        answer = await asyncio.to_thread(chat_reply, thread_id, message.strip())
    except ChatUnavailable as error:
        return web.json_response({'error': str(error)}, status=503)
    except Exception as error:
        logging.error('Помилка чату: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося обробити повідомлення.'}, status=503)
    return web.json_response({'answer': answer, 'thread_id': thread_id})


def validate_action_request(data: object, *, transaction: bool, require_target: bool = False) -> tuple:
    if not isinstance(data, dict):
        raise ValueError('Очікується JSON-об’єкт.')
    thread_id = data.get('thread_id')
    if not isinstance(thread_id, str) or not re.fullmatch(r'[0-9a-f]{32}', thread_id):
        raise ValueError('Некоректний thread_id.')
    kind = data.get('kind', 'create')
    if kind not in ('create', 'update'):
        raise ValueError('Тип дії має бути create або update.')
    if not transaction:
        return thread_id, kind
    operation_type, amount, category, transaction_date = validate_transaction(data)
    if amount <= 0:
        raise ValueError('Сума має бути більшою за 0.')
    if require_target and kind == 'update':
        target_id, target_type = data.get('target_id'), data.get('target_type')
        if (isinstance(target_id, bool) or not isinstance(target_id, int)
                or not 0 < target_id <= 9223372036854775807
                or target_type not in ('income', 'expense')):
            raise ValueError('Вкажіть коректний ID і тип транзакції для редагування.')
        return thread_id, kind, operation_type, amount, category, transaction_date, target_id, target_type
    return thread_id, kind, operation_type, amount, category, transaction_date


async def read_action_request(request: web.Request, *, transaction: bool, require_target: bool = False):
    if request.content_type != 'application/json':
        raise web.HTTPUnsupportedMediaType(text='Надішліть JSON.')
    try:
        data = json.loads(await request.text(), parse_float=Decimal)
        return validate_action_request(data, transaction=transaction, require_target=require_target)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise web.HTTPBadRequest(text='Некоректний JSON.') from None
    except ValueError as error:
        raise web.HTTPBadRequest(text=str(error)) from None


def action_id_from_request(request: web.Request) -> str:
    action_id = request.match_info['action_id']
    if not re.fullmatch(r'[0-9a-f]{32}', action_id):
        raise ValueError('Некоректний action_id.')
    return action_id


async def create_action_handler(request: web.Request) -> web.Response:
    try:
        data = await read_action_request(request, transaction=True, require_target=True)
    except web.HTTPException as error:
        return web.json_response({'error': error.text}, status=error.status)
    try:
        thread_id, kind, operation_type, amount, category, transaction_date, *target = data
        if kind == 'update':
            action_id = await asyncio.to_thread(
                create_update_action, thread_id, *target, operation_type, amount, category, transaction_date,
            )
        else:
            action_id = await asyncio.to_thread(create_action, thread_id, operation_type, amount, category, transaction_date)
    except ActionNotFound:
        return web.json_response({'error': 'Транзакцію для редагування не знайдено.'}, status=404)
    except Exception as error:
        logging.error('Не вдалося створити дію: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося створити дію.'}, status=503)
    return web.json_response({'action_id': action_id, 'status': 'pending', 'kind': kind, 'thread_id': thread_id}, status=201)


async def confirm_action_handler(request: web.Request) -> web.Response:
    try:
        action_id = action_id_from_request(request)
        thread_id, kind, operation_type, amount, category, transaction_date = await read_action_request(request, transaction=True)
    except ValueError as error:
        return web.json_response({'error': str(error)}, status=400)
    except web.HTTPException as error:
        return web.json_response({'error': error.text}, status=error.status)
    try:
        transaction_id = await asyncio.to_thread(
            confirm_action, action_id, thread_id, operation_type, amount, category, transaction_date, kind,
        )
    except ActionNotFound:
        return web.json_response({'error': 'Дію не знайдено.'}, status=404)
    except ActionNotPending:
        return web.json_response({'error': 'Ця дія вже підтверджена або скасована.'}, status=409)
    except ActionConflict:
        return web.json_response({'error': 'Транзакцію вже змінили. Скасуйте дію та виберіть її знову.'}, status=409)
    except Exception as error:
        logging.error('Не вдалося підтвердити дію: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося підтвердити дію.'}, status=503)
    return web.json_response({
        'action_id': action_id, 'status': 'confirmed', 'kind': kind, 'transaction_id': transaction_id,
        'type': operation_type, 'amount': format(amount, '.2f'), 'category': category,
        'date': transaction_date.isoformat(),
    })


async def cancel_action_handler(request: web.Request) -> web.Response:
    try:
        action_id = action_id_from_request(request)
        thread_id, kind = await read_action_request(request, transaction=False)
    except ValueError as error:
        return web.json_response({'error': str(error)}, status=400)
    except web.HTTPException as error:
        return web.json_response({'error': error.text}, status=error.status)
    try:
        await asyncio.to_thread(cancel_action, action_id, thread_id, kind)
    except ActionNotFound:
        return web.json_response({'error': 'Дію не знайдено.'}, status=404)
    except ActionNotPending:
        return web.json_response({'error': 'Ця дія вже підтверджена або скасована.'}, status=409)
    except Exception as error:
        logging.error('Не вдалося скасувати дію: %s', type(error).__name__)
        return web.json_response({'error': 'Не вдалося скасувати дію.'}, status=503)
    return web.json_response({'action_id': action_id, 'status': 'cancelled', 'kind': kind})


async def delete_transaction_handler(request: web.Request) -> web.Response:
    transaction_id_text = request.match_info["id"]
    operation_types = request.query.getall("type", [])
    if (not re.fullmatch(r"[0-9]{1,19}", transaction_id_text)
            or not 0 < int(transaction_id_text) <= 9223372036854775807
            or len(operation_types) != 1 or operation_types[0] not in ("income", "expense")):
        return web.json_response({"error": "Вкажіть коректний ID і тип транзакції."}, status=400)

    try:
        deleted = await asyncio.to_thread(delete_transaction, int(transaction_id_text), operation_types[0])
    except Exception as error:
        logging.error("Не вдалося видалити транзакцію: %s", type(error).__name__)
        return web.json_response({"error": "Не вдалося видалити транзакцію."}, status=503)

    if not deleted:
        return web.json_response({"error": "Транзакцію не знайдено."}, status=404)
    return web.Response(status=204)


async def update_transaction_handler(request: web.Request) -> web.Response:
    transaction_id_text = request.match_info["id"]
    original_types = request.query.getall("type", [])
    if (not re.fullmatch(r"[0-9]{1,19}", transaction_id_text)
            or not 0 < int(transaction_id_text) <= 9223372036854775807
            or len(original_types) != 1 or original_types[0] not in ("income", "expense")):
        return web.json_response({"error": "Вкажіть коректний ID і поточний тип транзакції."}, status=400)
    if request.content_type != "application/json":
        return web.json_response({"error": "Надішліть дані у форматі JSON."}, status=415)
    try:
        data = json.loads(await request.text(), parse_float=Decimal)
        operation_type, amount, category, transaction_date = validate_transaction(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Некоректний JSON."}, status=400)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)

    try:
        updated_id = await asyncio.to_thread(
            update_transaction, int(transaction_id_text), original_types[0],
            operation_type, amount, category, transaction_date,
        )
    except Exception as error:
        logging.error("Не вдалося оновити транзакцію: %s", type(error).__name__)
        return web.json_response({"error": "Не вдалося оновити транзакцію."}, status=503)
    if updated_id is None:
        return web.json_response({"error": "Транзакцію не знайдено."}, status=404)
    return web.json_response({
        "id": updated_id, "type": operation_type, "amount": format(amount, ".2f"),
        "category": category, "date": transaction_date.isoformat(),
    })


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/api/transactions", transactions_handler, allow_head=False)
    app.router.add_post("/api/transactions", create_transaction_handler)
    app.router.add_delete("/api/transactions/{id}", delete_transaction_handler)
    app.router.add_put("/api/transactions/{id}", update_transaction_handler)
    app.router.add_get("/api/summary", summary_handler, allow_head=False)
    app.router.add_post('/api/ai/analize-transactions', analyze_transactions_handler)
    app.router.add_post('/api/ai/chat', chat_handler)
    app.router.add_post('/api/ai/actions', create_action_handler)
    app.router.add_post('/api/ai/actions/{action_id}/confirm', confirm_action_handler)
    app.router.add_post('/api/ai/actions/{action_id}/cancel', cancel_action_handler)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host=os.getenv("API_HOST", "127.0.0.1"), port=8080)
