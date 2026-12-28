import { useState } from 'react';

import { COUNTRIES } from '../../shared/catalog';
import PageHead from '../../shared/ui/PageHead';
import { PLATFORMS, STATUS, dateKey, eventsOf } from './events';

const WEEK = ['일', '월', '화', '수', '목', '금', '토'];
const short = (date) => date.slice(5).replace('-', '/');

export default function Calendar() {
  const now = new Date();
  const [cursor, setCursor] = useState({ year: now.getFullYear(), month: now.getMonth(), day: now.getDate() });
  const [country, setCountry] = useState('');
  const [platform, setPlatform] = useState('');
  const { year, month, day } = cursor;

  const platforms = country ? PLATFORMS[country] : [...new Set(Object.values(PLATFORMS).flat())];
  const lastDay = new Date(year, month + 1, 0).getDate();
  const [monthStart, monthEnd, selected, today] = [dateKey(year, month, 1), dateKey(year, month, lastDay), dateKey(year, month, day), dateKey(now.getFullYear(), now.getMonth(), now.getDate())];
  const events = eventsOf(year).filter((e) => (!country || e.country === country) && (!platform || e.platform === platform) && e.start <= monthEnd && e.end >= monthStart);
  const on = (date) => events.filter((e) => e.start <= date && e.end >= date);
  const offset = new Date(year, month, 1).getDay();
  const cells = Array.from({ length: Math.ceil((offset + lastDay) / 7) * 7 }, (_, i) => i - offset + 1);

  function move(step) {
    const next = new Date(year, month + step, 1);
    setCursor({ year: next.getFullYear(), month: next.getMonth(), day: 1 });
  }

  function pickCountry(value) {
    setCountry(value);
    if (value && !PLATFORMS[value].includes(platform)) setPlatform('');
  }

  return (
    <section>
      <PageHead className="tight" label="CAMPAIGN PLANNER / 05" title={<>마케팅 캘린더<i className="dot">.</i></>}>국가와 판매 채널별 쇼핑 시즌을 확인하고 출시와 캠페인을 준비하세요.</PageHead>
      <div className="cal-filters">
        <label>수출 국가<select value={country} onChange={(e) => pickCountry(e.target.value)}><option value="">전체 국가</option>{Object.keys(PLATFORMS).map((c) => <option key={c} value={c}>{COUNTRIES[c]}</option>)}</select></label>
        <label>플랫폼<select value={platform} onChange={(e) => setPlatform(e.target.value)}><option value="">전체 플랫폼</option>{platforms.map((p) => <option key={p}>{p}</option>)}</select></label>
        <div className="cal-legend">{Object.entries(STATUS).map(([key, text]) => <span key={key}><i className={`cal-dot ${key}`} />{text}</span>)}</div>
      </div>
      <div className="cal-layout">
        <div>
          <div className="row cal-title"><h2>{year}년 {month + 1}월</h2>
            <div className="btns"><button className="btn sm" type="button" aria-label="이전 달" onClick={() => move(-1)}>‹</button><button className="btn sm" type="button" onClick={() => setCursor({ year: now.getFullYear(), month: now.getMonth(), day: now.getDate() })}>오늘</button><button className="btn sm" type="button" aria-label="다음 달" onClick={() => move(1)}>›</button></div>
          </div>
          <div className="cal-grid cal-week" aria-hidden="true">{WEEK.map((w) => <span key={w}>{w}</span>)}</div>
          <div className="cal-grid">
            {cells.map((d) => {
              const date = dateKey(year, month, d);
              if (d < 1 || d > lastDay) return <div key={date} className="cal-cell outside">{Number(date.slice(8))}</div>;
              return (
                <button key={date} type="button" className="cal-cell" aria-pressed={date === selected} onClick={() => setCursor({ year, month, day: d })}>
                  <b>{d}{date === today && <small>오늘</small>}</b>
                  {on(date).map((e) => <span key={e.country + e.title} className={`cal-event ${e.status}`}>{e.title}</span>)}
                </button>
              );
            })}
          </div>
          <p className="hint">날짜를 선택하면 오른쪽에 행사 상세가 표시됩니다.</p>
        </div>
        <aside className="agenda">
          <span className="label rose">{WEEK[new Date(year, month, day).getDay()]}요일</span>
          <h2>{day}<small>/ {month + 1}</small></h2>
          {on(selected).length === 0 && <p className="hint">선택한 날에는 등록된 일정이 없어요.</p>}
          {on(selected).map((e) => (
            <article key={e.country + e.title} className={`agenda-event ${e.status}`}>
              <small>{COUNTRIES[e.country]} · {e.platform} · {STATUS[e.status]}</small><strong>{e.title}</strong><small>{short(e.start)} – {short(e.end)}</small>
              <p>{e.note}</p>{e.url && <a href={e.url} target="_blank" rel="noreferrer">공식 페이지 ↗</a>}
            </article>
          ))}
          <hr />
          <span className="label rose">THIS MONTH</span>
          <h3>이달의 주요 일정</h3>
          {events.length === 0 && <p className="hint">이달의 등록 일정이 없습니다.</p>}
          {events.map((e) => (
            <button key={e.country + e.title} className="agenda-link" type="button" onClick={() => setCursor({ year, month, day: e.start < monthStart ? 1 : Number(e.start.slice(8)) })}>
              <i className={`cal-dot ${e.status}`} /><span>{e.title}<small>{COUNTRIES[e.country]} · {e.platform}</small></span><small>{short(e.start)}</small>
            </button>
          ))}
        </aside>
      </div>
      <p className="hint">공식 공지 확인 이력은 2026년 일부 행사에 한정됩니다. 플랫폼 예상 일정은 실제 판매 기간이 아닌 기획용 예시입니다. 향후 일정은 판매자 공지로 확인하세요.</p>
    </section>
  );
}
