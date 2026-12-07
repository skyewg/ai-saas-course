import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from langgraph.checkpoint.memory import InMemorySaver

import ai_chat
import api
import financial_tools
from sqlalchemy import create_engine, text


class ChatTests(unittest.TestCase):
    def test_clarification_uses_real_record_ids(self):
        answer = ai_chat.clarification_answer({
            'reason': 'Знайдено кілька транзакцій.',
            'candidates': [{'id': 61, 'type': 'expense', 'date': '2026-12-06',
                            'amount': '250.00', 'category': 'подорож'},
                           {'id': 62, 'type': 'expense', 'date': '2026-12-06',
                            'amount': '120.00', 'category': 'яблока'}],
        })
        self.assertIn('ID 61:', answer)
        self.assertIn('ID 62:', answer)
        self.assertNotIn('ID 1:', answer)

    def test_read_only_tools_filter_period_and_aggregate(self):
        engine = create_engine('sqlite://')
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT)'))
            connection.execute(text('CREATE TABLE transactions (id INTEGER PRIMARY KEY, category_id INTEGER, amount NUMERIC, transaction_date DATE)'))
            connection.execute(text('CREATE TABLE incomes (id INTEGER PRIMARY KEY, category_id INTEGER, amount NUMERIC, transaction_date DATE)'))
            connection.execute(text("INSERT INTO categories VALUES (1, 'coffee'), (2, 'salary')"))
            connection.execute(text("INSERT INTO transactions VALUES (1, 1, 10.10, '2026-01-01'), (2, 1, 20.20, '2026-01-31'), (3, 1, 99, '2026-02-01')"))
            connection.execute(text("INSERT INTO incomes VALUES (1, 2, 100, '2026-01-15')"))
        with patch.object(financial_tools, 'get_engine', return_value=engine):
            summary = financial_tools.get_transactions_summary('2026-01')
            categories = financial_tools.get_category_totals('2026-01')
            top = financial_tools.get_top_expenses('2026-01', 1)
            empty = financial_tools.get_transactions_summary('2025-01')
        self.assertEqual((summary['total_income'], summary['total_expense'], summary['balance']), ('100.00', '30.30', '69.70'))
        self.assertEqual(categories['categories'][0]['total_amount'], '30.30')
        self.assertEqual(top['expenses'], [{'id': 2, 'date': '2026-01-31', 'amount': '20.20', 'category': 'coffee'}])
        self.assertEqual(empty['balance'], '0.00')
        with self.assertRaises(ValueError): financial_tools.get_top_expenses('all', 0)
        with self.assertRaises(ValueError): financial_tools.get_transactions_summary('invalid')

    def test_graph_restores_thread_and_limits_model_context(self):
        graph = ai_chat.build_chat_graph(InMemorySaver())
        one = {'configurable': {'thread_id': 'one'}}
        two = {'configurable': {'thread_id': 'two'}}
        with patch.object(ai_chat, 'generate_reply', return_value={'answer': 'answer', 'pending_action': None}) as generate:
            for i in range(7):
                graph.invoke({'message': str(i), 'thread_id': 'one'}, one)
            graph.invoke({'message': 'other', 'thread_id': 'two'}, two)
        self.assertEqual(len(generate.call_args_list[6].args[0]), 10)
        self.assertEqual(generate.call_args_list[6].args[0][0]['content'], '1')
        self.assertEqual(generate.call_args_list[7].args[0], [])
        self.assertEqual(len(graph.get_state(one).values['messages']), 14)

    def test_handler_validates_and_returns_answer(self):
        request = MagicMock(content_type='application/json')
        async def body():
            return {'thread_id': 'a' * 32, 'message': 'Привіт'}
        request.json = body
        with patch.object(api, 'chat_reply', return_value={'answer': 'Вітаю', 'pending_action': None}) as chat:
            response = asyncio.run(api.chat_handler(request))
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.body), {'thread_id': 'a' * 32, 'answer': 'Вітаю', 'pending_action': None})
        chat.assert_called_once_with('a' * 32, 'Привіт')

        async def invalid():
            return {'thread_id': 'invalid', 'message': 'test'}
        request.json = invalid
        self.assertEqual(asyncio.run(api.chat_handler(request)).status, 400)

    def test_model_receives_history_then_new_message(self):
        client = MagicMock()
        client.__enter__.return_value = client
        chat = client.chats.create.return_value
        chat.send_message.return_value = SimpleNamespace(text='Відповідь')
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'test'}), patch.object(ai_chat.genai, 'Client', return_value=client):
            answer = ai_chat.generate_reply([{'role': 'user', 'content': 'Перше'}, {'role': 'assistant', 'content': 'Відповідь'}], 'Друге', 'a' * 32)
        contents = client.chats.create.call_args.kwargs['history']
        tools = client.chats.create.call_args.kwargs['config'].tools
        self.assertEqual([tool.__name__ for tool in tools], ['get_transactions_summary', 'get_category_totals', 'get_top_expenses', 'propose_create_transaction', 'propose_update_transaction'])
        self.assertEqual(answer, {'answer': 'Відповідь', 'pending_action': None})
        self.assertEqual([item.role for item in contents], ['user', 'model'])
        self.assertEqual([item.parts[0].text for item in contents], ['Перше', 'Відповідь'])
        chat.send_message.assert_called_once_with('Друге')

    def test_model_tool_proposal_is_returned_to_frontend(self):
        client = MagicMock()
        client.__enter__.return_value = client
        chat = client.chats.create.return_value

        def call_tool(message):
            tool = client.chats.create.call_args.kwargs['config'].tools[3]
            tool('expense', '45', 'кава', '2026-12-06')
            return SimpleNamespace(text='Перевірте дію у формі.')

        chat.send_message.side_effect = call_tool
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'test'}), \
                patch.object(ai_chat.genai, 'Client', return_value=client), \
                patch('ai_action_tools.create_action', return_value='b' * 32):
            result = ai_chat.generate_reply([], 'Додай 45 грн на каву', 'a' * 32)
        self.assertEqual(result['pending_action']['action_id'], 'b' * 32)
        self.assertEqual(result['pending_action']['kind'], 'create')


if __name__ == '__main__':
    unittest.main()
