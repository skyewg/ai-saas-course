import React, { useEffect, useRef, useState } from 'react';

const STORAGE_KEY = 'finansovik_chat_v1';

function loadChat() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (saved && typeof saved.threadId === 'string' && Array.isArray(saved.messages) &&
        saved.messages.every((message) => ['user', 'assistant'].includes(message.role) && typeof message.content === 'string')) return saved;
  } catch { /* Storage may be unavailable or contain invalid data. */ }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  const threadId = Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('');
  return { threadId, messages: [] };
}

export default function Chat() {
  const [chat, setChat] = useState(loadChat);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [loading, setLoading] = useState(false);
  const [pendingText, setPendingText] = useState('');
  const [error, setError] = useState('');
  const pending = useRef(false);
  const endRef = useRef(null);

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(chat)); } catch { /* Keep chat usable for this session. */ }
  }, [chat]);
  useEffect(() => { if (open) endRef.current?.scrollIntoView?.({ block: 'end' }); }, [chat, open, loading]);

  async function send(event) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || pending.current) return;
    pending.current = true;
    setLoading(true);
    setPendingText(text);
    setError('');
    const messages = [...chat.messages, { role: 'user', content: text }];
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
        {loading && <div className="chat-message chat-message-user"><span className="sr-only">Ви: </span>{pendingText}</div>}
        {loading && <p className="chat-waiting" role="status">Помічник готує відповідь…</p>}
        <div ref={endRef} />
      </div>
      {error && <p className="chat-error" role="alert">{error}</p>}
      <form className="chat-form" onSubmit={send}><label className="sr-only" htmlFor="chat-message">Ваше повідомлення</label><textarea id="chat-message" rows="2" maxLength="4000" value={draft} disabled={loading} onChange={(event) => setDraft(event.target.value)} placeholder="Напишіть повідомлення…" /><button type="submit" disabled={loading || !draft.trim()}>{loading ? 'Очікуємо…' : 'Надіслати'}</button></form>
    </section>}
    <button className="chat-toggle" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Згорнути чат' : '💬 Чат із помічником'}</button>
  </aside>;
}
