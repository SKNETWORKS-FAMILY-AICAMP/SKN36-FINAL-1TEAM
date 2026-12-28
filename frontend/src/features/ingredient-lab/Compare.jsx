import { useState } from 'react';

import { COUNTRIES } from '../../shared/catalog';
import { groupByRole, namesOf, overlaps, pick } from './ingredients';

const ROWS = [
  ['시장 · 유형', (n) => `${COUNTRIES[n.country]} · ${n.type}`],
  ['성분', (n) => namesOf(pick(n.bench))],
  ['기능', (n) => groupByRole(pick(n.bench)).map(([r]) => r).join(' · ')],
  ['겹치는 기능', (n) => overlaps(pick(n.bench)).map(([r]) => r).join(' · ') || '없음'],
  ['장점', (n) => n.strength || '기록 없음'],
  ['한계', (n) => n.limit || '기록 없음'],
  ['검토 사항', (n) => n.todo || '기록 없음'],
];

export default function Compare({ notes, onShowNotes }) {
  const [ids, setIds] = useState([notes[0]?.id ?? '', notes[1]?.id ?? '']);
  const [a, b] = ids.map((id) => notes.find((n) => n.id === id));

  const choice = (index, letter, label) => (
    <div className="field"><label htmlFor={`note-${letter}`}><span className="letter">{letter}</span>{label}</label>
      <select id={`note-${letter}`} value={ids[index]} onChange={(e) => setIds(ids.map((id, i) => (i === index ? e.target.value : id)))}>
        <option value="">실험 노트 선택</option>{notes.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}
      </select></div>
  );

  return (
    <section className="compare">
      <span className="label">01 / SELECT</span>
      <h2>비교할 실험 노트를 선택하세요.</h2>
      <div className="compare-pick">{choice(0, 'A', '기준 실험 노트')}<button type="button" aria-label="A와 B 바꾸기" onClick={() => setIds([ids[1], ids[0]])}>⇄</button>{choice(1, 'B', '비교 실험 노트')}</div>
      {notes.length < 2 && <div className="dashed"><p>저장한 실험이 2개 이상 필요해요. 실험을 기록한 뒤 비교해 보세요.</p><button className="btn sm" type="button" onClick={onShowNotes}>실험 보관함 보기</button></div>}
      {a && b && (
        <div className="table-card"><div className="table-wrap"><table><thead><tr><th>항목</th><th>A · {a.name}</th><th>B · {b.name}</th></tr></thead>
          <tbody>{ROWS.map(([name, value]) => <tr key={name} className={value(a) === value(b) ? '' : 'diff'}><td><b>{name}</b></td><td>{value(a)}</td><td>{value(b)}</td></tr>)}</tbody></table></div></div>
      )}
      {a && b && <p className="hint">분홍색 줄은 두 실험이 다른 항목이에요. 실제 효과를 비교한 결과는 아니에요.</p>}
    </section>
  );
}
