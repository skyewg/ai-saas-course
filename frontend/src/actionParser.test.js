import assert from 'node:assert/strict';
import test from 'node:test';
import { readAction, readUpdateRequest, validAction } from './actionParser.js';

test('expense request opens a valid draft', () => {
  const action = readAction('Додай витрату на таксі 450 грн');
  assert.deepEqual(action, { type: 'expense', amount: '450', category: 'таксі', date: '' });
  assert.equal(validAction(action), true);
});

test('other write phrases open a draft instead of reaching the read-only chat', () => {
  assert.deepEqual(readAction('Можеш додати дохід зарплата 1000 грн?'),
    { type: 'income', amount: '1000', category: 'зарплата', date: '' });
  assert.deepEqual(readAction('Внеси транзакцію 120 грн за каву.'),
    { type: 'expense', amount: '120', category: 'каву', date: '' });
});

test('missing values require correction and read requests stay in the AI chat', () => {
  assert.equal(validAction(readAction('Додай витрату')), false);
  assert.equal(readAction('Скільки витрат за тиждень?'), null);
});

test('editing request identifies the operation without guessing the target record', () => {
  assert.deepEqual(readUpdateRequest('Зміни категорію цієї витрати на транспорт'), {
    kind: 'update', targetType: 'expense', targetDate: '', desiredCategory: 'транспорт', desiredAmount: '',
  });
  assert.deepEqual(readUpdateRequest('Виправ суму доходу на 1200 грн'), {
    kind: 'update', targetType: 'income', targetDate: '', desiredCategory: '', desiredAmount: '1200',
  });
  assert.equal(readUpdateRequest('Які витрати на транспорт?'), null);
});

test('the reported phrase creates an update draft and keeps the transaction date', () => {
  assert.deepEqual(readUpdateRequest('Заміни категорію транзакцію витрати від 6 грудня 2026 на подорож'), {
    kind: 'update', targetType: 'expense', targetDate: '2026-12-06',
    desiredCategory: 'подорож', desiredAmount: '',
  });
});
