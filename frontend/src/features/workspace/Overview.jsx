import { useState } from 'react';
import { Link, useNavigate, useOutletContext, useSearchParams } from 'react-router';

import { COUNTRIES, STAGES } from '../../shared/catalog';
import { progressOf } from '../../shared/draft';
import Modal from '../../shared/ui/Modal';
import { INGREDIENTS } from '../ingredient-lab/ingredients';
import ProjectForm from './ProjectForm';

const amount = (value, unit) => (value == null ? '미정' : `${value.toLocaleString()}${unit}`);

// [제목, 정렬 기준]
const COLUMNS = [
  ['프로젝트', (r) => r.product_name],
  ['시장', (r) => COUNTRIES[r.conditions.market_country]],
  ['성분', (r) => r.draft.bench.length],
  ['진행률', (r) => r.progress.percent],
  ['필요한 조치', null],
  ['예산', (r) => r.conditions.budget ?? -1],
  ['희망 초도 수량', (r) => r.conditions.quantity ?? -1],
];

export default function Overview() {
  const { me, projects, project, selectProject, draftOf } = useOutletContext();
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(params.has('new'));
  const [detailId, setDetailId] = useState(null);
  const [sort, setSort] = useState({ index: -1, dir: 1 });
  const navigate = useNavigate();

  const rows = projects.map((p) => {
    const draft = draftOf(p.project_id);
    return { ...p, draft, progress: progressOf(draft) };
  });
  const key = COLUMNS[sort.index]?.[1];
  const sorted = key
    ? [...rows].sort((a, b) => {
      const [x, y] = [key(a), key(b)];
      return sort.dir * (typeof x === 'string' ? x.localeCompare(y, 'ko') : x - y);
    })
    : rows;
  const average = rows.length ? Math.round(rows.reduce((sum, r) => sum + r.progress.percent, 0) / rows.length) : 0;
  const docs = rows.flatMap((r) => r.draft.docs);
  const finals = docs.filter((d) => d.final).length;
  const detail = rows.find((r) => r.project_id === detailId);

  function resume(id) {
    selectProject(id);
    navigate('/lab');
  }

  function closeForm() {
    setCreating(false);
    if (params.has('new')) setParams({}, { replace: true });
  }

  return (
    <div className="stack">
      <div className="profile">
        <span className="profile-photo"><img src="/static/img/peach.webp" alt="" /></span>
        <div>
          <h3>{me.name}님의 브랜드</h3>
          <p><span className="tag">{me.brand || '브랜드명 미정'}</span><span className="tag pink">{STAGES[me.stage]}</span>{COUNTRIES[me.export_country] ?? '관심 국가 미정'}</p>
        </div>
        <button className="btn dark sm" type="button" onClick={() => setCreating(true)}>+ 새 제품 기획</button>
      </div>

      <div className="cols2">
        <section className="tile">
          <div className="tile-k">평균 진행률<b>{average}%</b></div>
          <div className="segments" aria-hidden="true">{Array.from({ length: 20 }, (_, i) => <i key={i} className={i < average / 5 ? 'on' : ''} />)}</div>
          <div className="tile-sub">프로젝트 {rows.length}개 기준{rows.length > 0 && <span className="status">진행 중</span>}</div>
        </section>
        <section className="tile">
          <div className="tile-k">저장한 기획서<b>{docs.length}<small>개</small></b></div>
          <div className="tile-sub push">확정본 {finals} · 임시 저장 {docs.length - finals}<Link className="btn ghost sm" to="/manage">결과물 관리 →</Link></div>
        </section>
      </div>

      <section className="table-card">
        <div className="table-head"><h3>내 제품 프로젝트 <span>{rows.length}</span></h3><button className="btn sm" type="button" onClick={() => setCreating(true)}>+ 프로젝트 추가</button></div>
        {rows.length === 0 ? <p className="empty">아직 프로젝트가 없어요. 새 제품 기획으로 시작해 보세요.</p> : (
          <div className="table-wrap">
            <table>
              <thead><tr>
                {COLUMNS.map(([title, sortKey], index) => (
                  <th key={title} aria-sort={sort.index === index ? (sort.dir > 0 ? 'ascending' : 'descending') : undefined}>
                    {sortKey ? <button type="button" onClick={() => setSort({ index, dir: sort.index === index ? -sort.dir : 1 })}>{title} <i>{sort.index === index ? (sort.dir > 0 ? '↑' : '↓') : '↕'}</i></button> : title}
                  </th>
                ))}
                <th><span className="sr-only">작업</span></th>
              </tr></thead>
              <tbody>
                {sorted.map(({ project_id: id, product_name, conditions: c, draft, progress }) => (
                  <tr key={id}>
                    <td>
                      <b className={id === project.project_id ? 'current' : ''}>{product_name}</b>
                      <small>{c.launch_date ? `출시 ${c.launch_date}` : '출시일 미정'}<button className="text-btn" type="button" onClick={() => setDetailId(id)}>프로젝트 상세</button></small>
                    </td>
                    <td>{COUNTRIES[c.market_country]} · {c.product_type}</td>
                    <td>{draft.bench.length}개</td>
                    <td><span className="mini-bar"><i style={{ width: `${progress.percent}%` }} /></span>{progress.percent}%</td>
                    <td><span className="status">{progress.next}</span></td>
                    <td>{amount(c.budget, '만원')}</td>
                    <td>{amount(c.quantity, '개')}</td>
                    <td className="right">
                      <button className="btn dark sm" type="button" onClick={() => resume(id)}>이어하기 →</button>{' '}
                      <button className="btn ghost sm" type="button" onClick={() => { selectProject(id); setParams({ tab: 'radar' }); }}>피치 레이더</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {creating && <ProjectForm onClose={closeForm} />}
      {detail && (
        <Modal title="프로젝트 상세" onClose={() => setDetailId(null)}>
          <h3>{detail.product_name}</h3>
          <dl className="detail">
            <dt>현재 조치</dt><dd>{detail.progress.next}</dd>
            <dt>판매 국가</dt><dd>{COUNTRIES[detail.conditions.market_country]}</dd>
            <dt>제품 유형</dt><dd>{detail.conditions.product_type}</dd>
            <dt>개발 조건 버전</dt><dd>V{detail.condition_version}</dd>
            <dt>희망 초도 생산 수량</dt><dd>{amount(detail.conditions.quantity, '개')}</dd>
            <dt>예상 총예산</dt><dd>{amount(detail.conditions.budget, '만원')}</dd>
            <dt>목표 용량</dt><dd>{amount(detail.conditions.volume_ml, 'ml')}</dd>
            <dt>선택 성분</dt><dd>{INGREDIENTS.filter((x) => detail.draft.bench.includes(x.id)).map((x) => x.name).join(', ') || '미선택'}</dd>
          </dl>
          <button className="btn" type="button" onClick={() => resume(detail.project_id)}>프로젝트 이어하기 →</button>
        </Modal>
      )}
    </div>
  );
}
