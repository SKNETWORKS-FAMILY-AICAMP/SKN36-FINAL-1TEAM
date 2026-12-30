import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { COUNTRIES } from '../../shared/catalog';
import Icon from '../../shared/ui/Icon';
import NeedProject from '../../shared/ui/NeedProject';
import Tabs from '../../shared/ui/Tabs';
import { AXES, SCENARIOS, TARGET } from './scenarios';

const COLORS = ['#7d93e0', '#f2b84b', '#e58aa8', '#74b79a', '#b58ad6', '#ef9a76'];

function SalesChart({ data, weeks }) {
  const skip = 8 - weeks;
  const actual = data.actual.slice(skip);
  const forecast = data.forecast.slice(skip);
  const [width, height, left, top, bottom] = [640, 260, 44, 16, 34];
  const x = (i) => left + (i * (width - left - 16)) / (forecast.length - 1);
  const y = (v) => top + (height - top - bottom) * (1 - v / 800);
  const line = (values) => values.map((v, i) => `${i ? 'L' : 'M'}${x(i)} ${y(v)}`).join('');
  const last = actual.length - 1;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`최근 ${weeks}주 판매: ${actual.join(', ')}개`}>
      <defs>
        <linearGradient id="sales-line"><stop stopColor="#f6b2a8" /><stop offset=".45" stopColor="#ef93b5" /><stop offset=".75" stopColor="#c29be0" /><stop offset="1" stopColor="#97a8e6" /></linearGradient>
        <linearGradient id="sales-area" x2="0" y2="1"><stop stopColor="#ef93b5" stopOpacity=".38" /><stop offset="1" stopColor="#ef93b5" stopOpacity="0" /></linearGradient>
      </defs>
      {data.event && <><rect x={x(last + 0.5)} y={top} width={x(last + 2) - x(last + 0.5) + 8} height={height - top - bottom} rx="10" fill="#f8e3ec" /><text x={x(last + 1.3)} y={top + 18} textAnchor="middle" fill="#b0597c">행사 기간</text></>}
      {[0, 200, 400, 600].map((v) => <g key={v}><line x1={left} x2={width - 16} y1={y(v)} y2={y(v)} stroke="#eee5ea" /><text x={left - 10} y={y(v) + 4} textAnchor="end">{v}</text></g>)}
      <path d={`${line(actual)}L${x(last)} ${y(0)}L${x(0)} ${y(0)}Z`} fill="url(#sales-area)" />
      <path d={line(forecast)} fill="none" stroke="#9d8ec0" strokeWidth="2" strokeDasharray="6 6" />
      <path d={line(actual)} fill="none" stroke="url(#sales-line)" strokeWidth="4" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last)} cy={y(actual[last])} r="6" fill="#b0597c" stroke="#fff" strokeWidth="2.5" />
      <text x={x(0)} y={height - 8}>{weeks}주 전</text><text x={x(last)} y={height - 8} textAnchor="middle" fontWeight="700">이번 주</text><text x={width - 16} y={height - 8} textAnchor="end">+2주</text>
    </svg>
  );
}

function SignalChart({ values }) {
  const point = (i, v) => {
    const angle = -Math.PI / 2 + (i * Math.PI) / 3;
    return [210 + Math.cos(angle) * 1.28 * v, 165 + Math.sin(angle) * 1.28 * v];
  };
  const shape = (list) => list.map((v, i) => point(i, v).map((n) => n.toFixed(1)).join()).join(' ');
  return (
    <svg viewBox="0 0 420 330" role="img" aria-label={AXES.map((a, i) => `${a} ${values[i]}`).join(', ')}>
      {[100, 78, 56, 34].map((r, i) => <polygon key={r} points={shape(Array(6).fill(r))} fill={['#eef0fb', '#e2e6f8', '#d6dcf5', '#cad2f2'][i]} stroke="#c3cbef" />)}
      <polygon points={shape(TARGET)} fill="none" stroke="#9fa9d4" strokeWidth="1.5" strokeDasharray="4 4" />
      <polygon points={shape(values)} fill="#7d93e055" stroke="#5f7bd6" strokeWidth="2.5" strokeLinejoin="round" />
      {values.map((v, i) => { const [cx, cy] = point(i, v); return <circle key={AXES[i]} cx={cx} cy={cy} r="5" fill={COLORS[i]} stroke="#fff" strokeWidth="2" />; })}
      {AXES.map((axis, i) => { const [x, y] = point(i, 116); return <text key={axis} x={x} y={y + 4} textAnchor={i % 3 === 0 ? 'middle' : i < 3 ? 'start' : 'end'}>{axis}</text>; })}
    </svg>
  );
}

export default function Radar() {
  const { projects, project, selectProject, draft } = useOutletContext();
  const [scenario, setScenario] = useState(Object.keys(SCENARIOS)[0]);
  const [weeks, setWeeks] = useState(8);
  const [query, setQuery] = useState('');
  if (!project) return <NeedProject />;

  const data = SCENARIOS[scenario];
  const q = query.trim().toLowerCase();
  const found = q ? projects.filter((p) => `${p.product_name} ${COUNTRIES[p.conditions.market_country]} ${p.conditions.product_type}`.toLowerCase().includes(q)) : [];

  return (
    <section className="radar">
      <span className="label rose">PEACH RADAR / LIVE SIGNALS</span>
      <h2>피치 레이더<i className="dot">.</i></h2>
      <p>내 제품을 골라 판매 · 재고 · 리뷰 신호를 한눈에 확인하세요.</p>
      <div className="radar-pick">
        <label className="search"><Icon name="search" size={19} /><input aria-label="내 제품 검색" placeholder="제품명, 국가, 제품 유형으로 내 제품 찾기" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
        {q && <div className="radar-results">{found.map((p) => <button key={p.project_id} type="button" onClick={() => { selectProject(p.project_id); setQuery(''); }}><b>{p.product_name}</b> {COUNTRIES[p.conditions.market_country]} · {p.conditions.product_type}</button>)}{!found.length && <p className="hint">찾는 제품이 없어요.</p>}</div>}
      </div>
      <div className="row wrap">
        <div><h3>{project.product_name}</h3><p>{COUNTRIES[project.conditions.market_country]} · {project.conditions.product_type} · 성분 {draft.bench.length}개</p></div>
        {data && <div className="radar-case">시연 상황<Tabs label="시연 상황" className="pill-tabs ink" items={Object.entries(SCENARIOS).map(([k, v]) => [k, v.label])} value={scenario} onChange={setScenario} /></div>}
      </div>
      {!data && <div className="empty-card"><h3>판매 신호 연동 준비 중이에요.</h3><p>자료를 연결하면 판매 추이와 시장 신호를 여기에서 볼 수 있어요.</p></div>}
      {data && <><div className="radar-kpis">
        {data.kpis.map(([name, value, note, change, dir]) => <div key={name}><span>{name}</span><strong>{value}</strong><small>{note}{change && <> · <b className={dir}>{change}</b></>}</small></div>)}
      </div>
      <div className="radar-main">
        <div className="radar-card">
          <div className="row"><div><h3>판매 추이 · {COUNTRIES[project.conditions.market_country]}</h3><p>실제 판매와 예측 비교</p></div><Tabs label="기간" className="box-tabs" items={[[8, '최근 8주'], [4, '최근 4주']]} value={weeks} onChange={setWeeks} /></div>
          <SalesChart data={data} weeks={weeks} />
          <div className="legend"><span><i />실제</span><span><i className="dash" />예측 (마케팅 캘린더 반영)</span></div>
          <h3>판매 인사이트</h3><p>{data.insight}</p>
        </div>
        <div className="radar-card">
          <h3>시장 신호 레이더</h3><p>이번 주 신호와 목표 비교 (0–100)</p>
          <div className="signals">{AXES.map((axis, i) => <div key={axis}>{axis} · {data.radar[i]}<i><b style={{ width: `${data.radar[i]}%`, background: COLORS[i] }} /></i></div>)}</div>
          <SignalChart values={data.radar} />
          <div className="legend"><span><i className="blue" />이번 주</span><span><i className="dash" />목표</span></div>
        </div>
      </div>
      </>}
      <div className="cols2">
        {['이상 감지', '재발주 알림'].map((title) => <div key={title} className="radar-card soon"><h3>{title}</h3><p>중간발표 이후에 개발 예정</p></div>)}
      </div>
      {data && <p className="hint">판매 · 리뷰 · 재고는 시연용 목업 데이터예요.</p>}
    </section>
  );
}
