import { useEffect, useRef, useState } from 'react';

import Icon from './Icon';

const today = new Date().toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' });

// 같은 논문은 한 번만 보여 준다.
function Sources({ list }) {
  const papers = [...new Map(list.filter((s) => s.url).map((s) => [s.paper_id, s])).values()];
  if (!papers.length) return null;
  return (
    <ul className="chat-sources" aria-label="출처 논문">
      {papers.map((s) => <li key={s.paper_id}><a href={s.url} target="_blank" rel="noreferrer">{s.title} ({s.year})</a></li>)}
    </ul>
  );
}

// onAsk(질문)은 답변 문자열이나 { text, sources }를 돌려준다. (Promise도 가능)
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
    setMessages((list) => [...list, { from: 'ai', ...(typeof answer === 'string' ? { text: answer } : answer) }]);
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
            <div key={i} className={`bubble ${m.from}`}>{m.from === 'ai' && <b>FITCH:</b>}<p>{m.text}</p>{m.sources && <Sources list={m.sources} />}</div>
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
