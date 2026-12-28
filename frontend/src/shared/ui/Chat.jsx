import { useEffect, useRef, useState } from 'react';

import Icon from './Icon';

const today = new Date().toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' });

// onAsk(질문)은 답변 문자열을 돌려준다. (Promise도 가능)
export default function Chat({ greeting, history = [], chips, placeholder, onAsk }) {
  const [messages, setMessages] = useState([{ from: 'ai', text: greeting }, ...history]);
  const [query, setQuery] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [folded, setFolded] = useState(false);
  const [large, setLarge] = useState(false);
  const log = useRef(null);

  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [messages, busy]);

  async function ask(question) {
    const q = question.trim();
    if (!q || busy) return;
    setMessages((list) => [...list, { from: 'me', text: q }]);
    setText('');
    setFolded(false);
    setBusy(true);
    let answer;
    try {
      answer = await onAsk(q);
    } catch (e) {
      answer = e.message;
    }
    setMessages((list) => [...list, { from: 'ai', text: answer }]);
    setBusy(false);
  }

  const shown = messages.filter((m) => m.text.includes(query.trim()));

  return (
    <aside className={`chat ${large ? 'large' : ''}`} aria-label="FIT:CH 대화">
      <div className="chat-tabs">
        <span><Icon name="calendar" size={14} />{today}</span>
        <span><Icon name="chat" size={14} />{messages.length}</span>
        <i /><i /><i />
      </div>
      <div className="chat-bar">
        <span className="heart" aria-hidden="true">♥</span>
        <label className="search"><Icon name="search" size={15} />
          <input aria-label="대화 검색" placeholder="대화 검색" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <span className="avatar"><img src="/static/img/peach.webp" alt="" /></span>
        <button className="chat-expand" type="button" aria-label={large ? '대화창 줄이기' : '대화창 크게 보기'}
          onClick={() => setLarge(!large)}><Icon name="expand" size={16} /></button>
      </div>
      {!folded && (
        <div className="chat-log" ref={log} role="log" aria-live="polite">
          {shown.map((m, i) => (
            <div key={i} className={`bubble ${m.from}`}>{m.from === 'ai' && <b>FITCH:</b>}<p>{m.text}</p></div>
          ))}
          {!shown.length && <p className="muted">검색 결과가 없어요.</p>}
          {busy && <p className="muted">답변을 준비하고 있어요…</p>}
        </div>
      )}
      <button className="chat-fold" type="button" aria-label={folded ? '대화 펼치기' : '대화 접기'} onClick={() => setFolded(!folded)}>
        <Icon name={folded ? 'up' : 'down'} />
      </button>
      <div className="chat-chips">
        {chips.map((chip) => <button key={chip} type="button" disabled={busy} onClick={() => ask(chip)}># {chip}</button>)}
      </div>
      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <input aria-label="질문 입력" placeholder={placeholder} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        <button aria-label="보내기" disabled={busy || !text.trim()}>↑</button>
      </form>
    </aside>
  );
}
