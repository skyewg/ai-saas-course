import unittest
from unittest.mock import patch

import ai_action_tools


THREAD_ID = 'a' * 32
TRANSACTIONS = [
    {'id': 1, 'type': 'expense', 'amount': '450.00', 'category': 'таксі', 'date': '2026-12-06'},
    {'id': 2, 'type': 'expense', 'amount': '120.00', 'category': 'кава', 'date': '2026-12-06'},
]


class ActionToolTests(unittest.TestCase):
    def test_create_proposal_requires_valid_data_and_never_confirms(self):
        create, _, pending, _ = ai_action_tools.build_action_tools(THREAD_ID)
        with patch.object(ai_action_tools, 'create_action', return_value='b' * 32) as save:
            self.assertEqual(create('expense', '0', 'таксі')['status'], 'needs_clarification')
            self.assertEqual(create('expense', '450', '', '')['status'], 'needs_clarification')
            self.assertEqual(save.call_count, 0)
            result = create('expense', '450', 'таксі', '2026-12-06')
            self.assertEqual(result['status'], 'pending')
            self.assertEqual(result['action']['amount'], '450.00')
            self.assertEqual(pending, [result['action']])
            create('expense', '450', 'таксі', '2026-12-06')
            save.assert_called_once()

    def test_update_asks_when_target_is_ambiguous(self):
        _, update, pending, clarifications = ai_action_tools.build_action_tools(THREAD_ID)
        with patch.object(ai_action_tools, 'get_transactions', return_value=TRANSACTIONS), \
                patch.object(ai_action_tools, 'create_update_action') as save:
            result = update(target_type='expense', target_date='2026-12-06', new_category='подорож')
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertEqual(len(result['candidates']), 2)
        self.assertEqual(clarifications, [result])
        self.assertEqual(pending, [])
        save.assert_not_called()

    def test_update_proposes_only_unique_record(self):
        _, update, pending, _ = ai_action_tools.build_action_tools(THREAD_ID)
        with patch.object(ai_action_tools, 'get_transactions', return_value=TRANSACTIONS), \
                patch.object(ai_action_tools, 'create_update_action', return_value='c' * 32) as save:
            result = update(target_type='expense', target_date='2026-12-06',
                            target_amount='450', new_category='подорож')
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(result['action']['previous']['category'], 'таксі')
        self.assertEqual(result['action']['category'], 'подорож')
        self.assertEqual(len(pending), 1)
        save.assert_called_once()


if __name__ == '__main__':
    unittest.main()
