import React, { useEffect, useRef, useState } from 'react';

const STORAGE_KEY = 'finansovik_chat_v1';
const CATEGORY_PATTERN = /^[\p{L}\p{M} '\-’ʼ]+$/u;
const ACTION_ID_PATTERN = /^[0-9a-f]{32}$/;

function validAction(action) {
  const amount = action.amount.trim().replace(',', '.');
  const category = action.category.trim();
  return ['income', 'expense'].includes(action.type) &&
    /^\d{1,10}(?:\.\d{1,2})?$/.test(amount) && Number(amount) > 0 &&
    category.length <= 100 && /\p{L}/u.test(category) && CATEGORY_PATTERN.test(category) &&
    (!action.date || /^\d{4}-\d{2}-\d{2}$/.test(action.date));
}

function readPendingAction(data) {
  if (!data || !ACTION_ID_PATTERN.test(data.action_id) ||
      !['create', 'update'].includes(data.kind) ||
      !['income', 'expense'].includes(data.type) ||
      typeof data.amount !== 'string' || typeof data.category !== 'string' ||
      typeof data.date !== 'string' ||
      (data.kind === 'update' && (!Number.isSafeInteger(data.target_id) ||
        !['income', 'expense'].includes(data.target_type)))) return null;
  return { ...data, actionId: data.action_id };
}

function loadChat() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (saved && typeof saved.threadId === 'string' && Array.isArray(saved.messages) &&
        saved.messages.every((message) => ['user', 'assistant'].includes(message.role) && typeof message.content === 'string')) {
      const pendingAction = readPendingAction(saved.pendingAction && {
        ...saved.pendingAction, action_id: saved.pendingAction.actionId || saved.pendingAction.action_id,
      });
      return { threadId: saved.threadId, messages: saved.messages, pendingAction };
    }
  } catch { /* Keep chat available if storage cannot be read. */ }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return { threadId: Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join(''), messages: [], pendingAction: null };
}

function ActionForm({ action, busy, onChange, onConfirm, onCancel }) {
  const previous = action.previous;
  return <form className="chat-action" onSubmit={(event) => { event.preventDefault(); onConfirm(); }}>
    <strong>{action.kind === 'update' ? 'Перевірте редагування' : 'Перевірте нову транзакцію'}</strong>
    {action.kind === 'update' && <p>Запис №{action.target_id}: {previous?.category || 'категорія невідома'}, {previous?.amount || '—'} грн, {previous?.date || 'дата невідома'}.</p>}
    <p>Дані зміняться лише після натискання «Підтвердити».</p>
    <label>Тип операції<select value={action.type} disabled={busy} onChange={(event) => onChange({ ...action, type: event.target.value })}><option value="expense">Витрата</option><option value="income">Дохід</option></select></label>
    <label>Сума, грн<input type="number" min="0.01" max="9999999999.99" step="0.01" required disabled={busy} value={action.amount} onChange={(event) => onChange({ ...action, amount: event.target.value })} /></label>
    <label>Категорія<input type="text" maxLength="100" required disabled={busy} value={action.category} onChange={(event) => onChange({ ...action, category: event.target.value })} /></label>
    <label>Дата<input type="date" required disabled={busy} value={action.date} onChange={(event) => onChange({ ...action, date: event.target.value })} /></label>
    <div className="chat-action-buttons"><button type="button" disabled={busy} onClick={onCancel}>Скасувати</button><button type="submit" disabled={busy || !validAction(action)}>{busy ? 'Зачекайте…' : 'Підтвердити'}</button></div>
  </form>;
}

async function postAction(path, body) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Не вдалося виконати дію.');
  return data;
}

export default function Chat({ onTransactionCreated }) {
  const [chat, setChat] = useState(loadChat);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [loading, setLoading] = useState(false);
  const [pendingText, setPendingText] = useState('');
  const [error, setError] = useState('');
  const pending = useRef(false);
  const endRef = useRef(null);

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(chat)); } catch { /* Keep chat available for this session. */ }
  }, [chat]);
  useEffect(() => { if (open) endRef.current?.scrollIntoView?.({ block: 'end' }); }, [chat, open, loading]);

  async function finishAction(confirmed) {
    const action = chat.pendingAction;
    if (!action || pending.current || (confirmed && !validAction(action))) return;
    pending.current = true;
    setLoading(true);
    setError('');
    try {
      await postAction(`/api/ai/actions/${action.actionId}/${confirmed ? 'confirm' : 'cancel'}`,
        confirmed ? { thread_id: chat.threadId, kind: action.kind, type: action.type,
          amount: action.amount, category: action.category, date: action.date }
          : { thread_id: chat.threadId, kind: action.kind });
      const content = confirmed
        ? action.kind === 'update' ? 'Транзакцію оновлено в базі даних.' : 'Транзакцію збережено в базі даних.'
        : 'Дію скасовано. Дані не змінено.';
      setChat((current) => ({ ...current, pendingAction: null,
        messages: [...current.messages, { role: 'assistant', content }] }));
      if (confirmed) onTransactionCreated?.();
    } catch (failure) {
      setError(failure.message || 'Не вдалося виконати дію. Спробуйте ще раз.');
    } finally {
      pending.current = false;
      setLoading(false);
    }
  }

  async function send(event) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || pending.current || chat.pendingAction) return;
    pending.current = true;
    setLoading(true);
    setPendingText(text);
    setError('');
    const messages = [...chat.messages, { role: 'user', content: text }];
    try {
      const data = await postAction('/api/ai/chat', { thread_id: chat.threadId, message: text });
      if (typeof data.answer !== 'string' || !data.answer.trim() || data.thread_id !== chat.threadId ||
          (data.pending_action && !readPendingAction(data.pending_action))) throw new Error('Некоректна відповідь сервера.');
      setChat({ ...chat, messages: [...messages, { role: 'assistant', content: data.answer }],
        pendingAction: readPendingAction(data.pending_action) });
      setDraft('');
    } catch (failure) {
      setError(failure.message || 'Не вдалося отримати відповідь. Спробуйте ще раз.');
    } finally {
      pending.current = false;
      setLoading(false);
      setPendingText('');
    }
  }

  return <aside className="chat-widget" aria-label="Чат із фінансовим помічником">
    {open && <section className="chat-panel" aria-labelledby="chat-heading">
      <div className="chat-header"><div><h2 id="chat-heading">Фінансовий помічник</h2><p>Запитайте про ваші фінанси</p></div><button type="button" className="chat-close" aria-label="Згорнути чат" onClick={() => setOpen(false)}>×</button></div>
      <div className="chat-messages" aria-live="polite" aria-busy={loading}>
        {chat.messages.length === 0 && !loading && <p className="chat-empty">Вітаю! Напишіть своє запитання, щоб почати розмову.</p>}
        {chat.messages.map((message, index) => <div key={index} className={`chat-message chat-message-${message.role}`}><span className="sr-only">{message.role === 'user' ? 'Ви: ' : 'Помічник: '}</span>{message.content}</div>)}
        {loading && pendingText && <div className="chat-message chat-message-user"><span className="sr-only">Ви: </span>{pendingText}</div>}
        {loading && pendingText && <p className="chat-waiting" role="status">Помічник готує відповідь…</p>}
        {chat.pendingAction && <ActionForm action={chat.pendingAction} busy={loading} onChange={(action) => setChat({ ...chat, pendingAction: action })} onConfirm={() => finishAction(true)} onCancel={() => finishAction(false)} />}
        <div ref={endRef} />
      </div>
      {error && <p className="chat-error" role="alert">{error}</p>}
      <form className="chat-form" onSubmit={send}><label className="sr-only" htmlFor="chat-message">Ваше повідомлення</label><textarea id="chat-message" rows="2" maxLength="4000" value={draft} disabled={loading || Boolean(chat.pendingAction)} onChange={(event) => setDraft(event.target.value)} placeholder={chat.pendingAction ? 'Спочатку підтвердьте або скасуйте дію' : 'Напишіть повідомлення…'} /><button type="submit" disabled={loading || Boolean(chat.pendingAction) || !draft.trim()}>{loading ? 'Очікуємо…' : 'Надіслати'}</button></form>
    </section>}
    <button className="chat-toggle" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Згорнути чат' : '💬 Чат із помічником'}</button>
  </aside>;
}
