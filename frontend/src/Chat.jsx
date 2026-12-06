import React, { useEffect, useRef, useState } from 'react';
import { readAction, readUpdateRequest, validAction } from './actionParser.js';

const STORAGE_KEY = 'finansovik_chat_v1';

function loadChat() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (saved && typeof saved.threadId === 'string' && Array.isArray(saved.messages) &&
      saved.messages.every((message) => ['user', 'assistant'].includes(message.role) && typeof message.content === 'string')) {
      const action = saved.pendingAction;
      const pendingAction = action && ['expense', 'income'].includes(action.type) &&
        typeof action.amount === 'string' && typeof action.category === 'string' && typeof action.date === 'string' ? action : null;
      return { threadId: saved.threadId, messages: saved.messages, pendingAction };
    }
  } catch { /* Keep chat usable if storage is unavailable. */ }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return { threadId: Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join(''), messages: [], pendingAction: null };
}

function ActionForm({ action, busy, onChange, onConfirm, onCancel }) {
  return <form className="chat-action" onSubmit={(event) => { event.preventDefault(); onConfirm(); }}>
    <strong>{action.kind === 'update' ? 'Перевірте зміни транзакції' : 'Перевірте операцію'}</strong>
    <p>{action.kind === 'update' ? 'Ці дані замінять вибраний запис лише після підтвердження.' : 'Підтвердьте дані або скасуйте дію.'}</p>
    <label>Тип операції<select value={action.type} disabled={busy} onChange={(event) => onChange({ ...action, type: event.target.value })}><option value="expense">Витрата</option><option value="income">Дохід</option></select></label>
    <label>Сума, грн<input type="number" min="0.01" max="9999999999.99" step="0.01" required disabled={busy} value={action.amount} onChange={(event) => onChange({ ...action, amount: event.target.value })} /></label>
    <label>Категорія<input type="text" maxLength="100" required disabled={busy} value={action.category} onChange={(event) => onChange({ ...action, category: event.target.value })} placeholder="Наприклад, таксі" /></label>
    <label>Дата (необов’язково)<input type="date" disabled={busy} value={action.date} onChange={(event) => onChange({ ...action, date: event.target.value })} /></label>
    <div className="chat-action-buttons"><button type="button" disabled={busy} onClick={onCancel}>Скасувати</button><button type="submit" disabled={busy || !validAction(action)}>{busy ? 'Зачекайте…' : 'Підтвердити'}</button></div>
  </form>;
}

function UpdatePicker({ action, options, busy, onSelect, onShowAll, onContinue, onCancel }) {
  const choices = (options?.data || []).filter((item) =>
    (!action.targetType || item.type === action.targetType) &&
    (!action.targetDate || (item.date || item.created_at).slice(0, 10) === action.targetDate));
  return <div className="chat-action">
    <strong>Яку транзакцію змінити?</strong>
    <p>{action.targetDate ? `Шукаємо записи за ${action.targetDate}. ` : ''}Оберіть конкретну транзакцію перед зміною.</p>
    {options?.status === 'loading' && <p role="status">Завантажуємо транзакції…</p>}
    {options?.status === 'error' && <p role="alert">Не вдалося завантажити транзакції. Скасуйте дію та спробуйте ще раз.</p>}
    {options?.status === 'success' && choices.length === 0 && <p>Транзакцій за цими умовами немає.</p>}
    {options?.status === 'success' && choices.length === 0 && action.targetDate && <button type="button" className="chat-show-all" onClick={onShowAll}>Показати всі дати</button>}
    {options?.status === 'success' && choices.length > 0 && <label>Транзакція
      <select value={action.selectedKey || ''} disabled={busy} onChange={(event) => onSelect(event.target.value)}>
        <option value="">Оберіть запис</option>
        {choices.map((item) => <option key={`${item.type}:${item.id}`} value={`${item.type}:${item.id}`}>
          {item.type === 'expense' ? 'Витрата' : 'Дохід'} · {item.category} · {item.amount} грн · {(item.date || item.created_at).slice(0, 10)} · №{item.id}
        </option>)}
      </select>
    </label>}
    <div className="chat-action-buttons"><button type="button" disabled={busy} onClick={onCancel}>Скасувати</button><button type="button" disabled={busy || !action.selectedKey} onClick={onContinue}>{busy ? 'Зачекайте…' : 'Перевірити зміни'}</button></div>
  </div>;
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
  const [updateOptions, setUpdateOptions] = useState(null);
  const pending = useRef(false);
  const endRef = useRef(null);

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(chat)); } catch { /* Keep chat usable for this session. */ }
  }, [chat]);
  useEffect(() => { if (open) endRef.current?.scrollIntoView?.({ block: 'end' }); }, [chat, open, loading]);
  useEffect(() => {
    if (chat.pendingAction?.kind !== 'update' || chat.pendingAction.actionId) return;
    const controller = new AbortController();
    setUpdateOptions({ status: 'loading', data: [] });
    fetch('/api/transactions', { signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error('Request failed'); return response.json(); })
      .then((data) => setUpdateOptions(Array.isArray(data) ? { status: 'success', data } : { status: 'error', data: [] }))
      .catch((failure) => { if (failure.name !== 'AbortError') setUpdateOptions({ status: 'error', data: [] }); });
    return () => controller.abort();
  }, [chat.pendingAction?.kind, chat.pendingAction?.actionId]);

  async function chooseTarget() {
    const action = chat.pendingAction;
    const item = updateOptions?.data.find((row) => `${row.type}:${row.id}` === action?.selectedKey);
    if (!item || pending.current) return;
    const proposed = {
      kind: 'update', targetId: item.id, targetType: item.type,
      type: item.type, amount: action.desiredAmount || String(item.amount),
      category: action.desiredCategory || item.category, date: (item.date || item.created_at).slice(0, 10),
    };
    if (!validAction(proposed)) {
      setError('Запис має некоректні дані для редагування. Оберіть інший запис.');
      return;
    }
    pending.current = true;
    setLoading(true);
    setError('');
    try {
      const created = await postAction('/api/ai/actions', {
        thread_id: chat.threadId, kind: 'update', target_id: item.id, target_type: item.type,
        type: proposed.type, amount: proposed.amount, category: proposed.category, date: proposed.date,
      });
      if (!/^[0-9a-f]{32}$/.test(created.action_id)) throw new Error('Сервер повернув некоректний action_id.');
      setChat((current) => ({ ...current, pendingAction: { ...proposed, actionId: created.action_id } }));
    } catch (failure) {
      setError(failure.message || 'Не вдалося підготувати редагування.');
    } finally {
      pending.current = false;
      setLoading(false);
    }
  }

  async function finishAction(confirmed) {
    const action = chat.pendingAction;
    if (!action || pending.current || (confirmed && !validAction(action))) return;
    pending.current = true;
    setLoading(true);
    setError('');
    try {
      let actionId = action.actionId;
      if (!actionId && confirmed && action.kind !== 'update') {
        const created = await postAction('/api/ai/actions', { thread_id: chat.threadId, ...action });
        actionId = created.action_id;
        if (!/^[0-9a-f]{32}$/.test(actionId)) throw new Error('Сервер повернув некоректний action_id.');
        setChat((current) => ({ ...current, pendingAction: { ...current.pendingAction, actionId } }));
      }
      if (actionId) {
        await postAction(`/api/ai/actions/${actionId}/${confirmed ? 'confirm' : 'cancel'}`,
          confirmed ? { thread_id: chat.threadId, kind: action.kind || 'create', type: action.type, amount: action.amount, category: action.category, date: action.date }
            : { thread_id: chat.threadId, kind: action.kind || 'create' });
      }
      const content = confirmed ? (action.kind === 'update' ? 'Транзакцію оновлено в базі даних.' : 'Операцію підтверджено й збережено в базі даних.') : 'Дію скасовано. Дані не змінено.';
      setChat((current) => ({ ...current, pendingAction: null,
        messages: [...current.messages, { role: 'assistant', content }] }));
      setUpdateOptions(null);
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
    setError('');
    const messages = [...chat.messages, { role: 'user', content: text }];
    const update = readUpdateRequest(text);
    if (update) {
      setUpdateOptions(null);
      setChat({ ...chat, messages, pendingAction: {
        ...update, type: update.targetType || 'expense', amount: '', category: '', date: '', selectedKey: '',
      } });
      setDraft('');
      return;
    }
    const action = readAction(text);
    if (action) {
      if (!validAction(action)) {
        setChat({ ...chat, messages, pendingAction: action });
        setDraft('');
        return;
      }
      pending.current = true;
      setLoading(true);
      setPendingText(text);
      try {
        const created = await postAction('/api/ai/actions', { thread_id: chat.threadId, ...action });
        if (!/^[0-9a-f]{32}$/.test(created.action_id)) throw new Error('Сервер повернув некоректний action_id.');
        setChat({ ...chat, messages, pendingAction: { ...action, actionId: created.action_id } });
        setDraft('');
      } catch (failure) {
        setError(failure.message || 'Не вдалося підготувати дію.');
      } finally {
        pending.current = false;
        setLoading(false);
        setPendingText('');
      }
      return;
    }
    pending.current = true;
    setLoading(true);
    setPendingText(text);
    try {
      const response = await fetch('/api/ai/chat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ thread_id: chat.threadId, message: text }),
      });
      if (!response.ok) throw new Error('Request failed');
      const data = await response.json();
      if (typeof data.answer !== 'string' || !data.answer.trim() || data.thread_id !== chat.threadId) throw new Error('Invalid response');
      setChat({ ...chat, messages: [...messages, { role: 'assistant', content: data.answer }] });
      setDraft('');
    } catch {
      setError('Не вдалося отримати відповідь. Перевірте підключення та спробуйте ще раз.');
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
        {chat.pendingAction?.kind === 'update' && !chat.pendingAction.actionId && <UpdatePicker action={chat.pendingAction} options={updateOptions} busy={loading} onSelect={(selectedKey) => setChat({ ...chat, pendingAction: { ...chat.pendingAction, selectedKey } })} onShowAll={() => setChat({ ...chat, pendingAction: { ...chat.pendingAction, targetDate: '', selectedKey: '' } })} onContinue={chooseTarget} onCancel={() => finishAction(false)} />}
        {chat.pendingAction && (chat.pendingAction.kind !== 'update' || chat.pendingAction.actionId) && <ActionForm action={chat.pendingAction} busy={loading} onChange={(action) => setChat({ ...chat, pendingAction: action })} onConfirm={() => finishAction(true)} onCancel={() => finishAction(false)} />}
        <div ref={endRef} />
      </div>
      {error && <p className="chat-error" role="alert">{error}</p>}
      <form className="chat-form" onSubmit={send}><label className="sr-only" htmlFor="chat-message">Ваше повідомлення</label><textarea id="chat-message" rows="2" maxLength="4000" value={draft} disabled={loading || Boolean(chat.pendingAction)} onChange={(event) => setDraft(event.target.value)} placeholder={chat.pendingAction ? 'Спочатку підтвердьте або скасуйте дію' : 'Напишіть повідомлення…'} /><button type="submit" disabled={loading || Boolean(chat.pendingAction) || !draft.trim()}>{loading ? 'Очікуємо…' : 'Надіслати'}</button></form>
    </section>}
    <button className="chat-toggle" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Згорнути чат' : '💬 Чат із помічником'}</button>
  </aside>;
}
