import { useEffect, useRef, useState } from 'react';
import { useOutletContext } from 'react-router';

import { api } from '../../shared/api/client';
import { COUNTRIES } from '../../shared/catalog';
import Chat from '../../shared/ui/Chat';
import Icon from '../../shared/ui/Icon';
import Modal from '../../shared/ui/Modal';
import NeedProject from '../../shared/ui/NeedProject';
import PageHead from '../../shared/ui/PageHead';
import StepNav from '../../shared/ui/StepNav';
import Tabs from '../../shared/ui/Tabs';
import Compare from './Compare';
import Notes from './Notes';
import Review from './Review';
import { FILTERS, INGREDIENTS, flaskSrc, pick } from './ingredients';

// 빠른 질문 버튼과 서버에 보내는 action
const ACTIONS = { '더할 성분 찾기': 'add', '뺄 성분 검토': 'remove', '조합 확인': 'review' };
const CHIPS = Object.keys(ACTIONS);
const PAGE = 9;

function Arrows({ page, pages, onMove, label }) {
  return (
    <>
      <button className="side-arrow left" type="button" aria-label={`${label} 이전`} disabled={page === 0} onClick={() => onMove(page - 1)}><Icon name="left" size={22} /></button>
      <button className="side-arrow right" type="button" aria-label={`${label} 다음`} disabled={page >= pages - 1} onClick={() => onMove(page + 1)}><Icon name="right" size={22} /></button>
    </>
  );
}

export default function Lab() {
  const { project, draft, setDraft, saveBench, notify } = useOutletContext();
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('전체');
  const [shelfPage, setShelfPage] = useState(0);
  const [benchPage, setBenchPage] = useState(0);
  const [info, setInfo] = useState(null);
  const [tab, setTab] = useState('notes');
  const waiting = useRef(null); // 아직 답을 받지 못한 질문과 요청 번호
  const [history, setHistory] = useState(null); // { id, list } 저장한 대화
  const projectId = project?.project_id;

  useEffect(() => {
    if (!projectId) return;
    api(`projects/${projectId}/chat-messages/?channel=lab`)
      .then((rows) => setHistory({ id: projectId, list: rows.map((m) => ({ from: m.role === 'user' ? 'me' : 'ai', text: m.content, sources: m.sources })) }))
      .catch(() => notify('지난 대화를 불러오지 못했어요.'));
  }, [projectId]);

  const head = (side) => <PageHead className="lab-head" label="02 / THE INGREDIENT LAB" title="FIT:CH INGREDIENT LAB" side={side}>성분 조합을 탐색하고 실시간 피드백을 확인해 보세요.</PageHead>;
  if (!project) return <><StepNav />{head()}<NeedProject /></>;

  const c = project.conditions;
  const bench = pick(draft.bench);
  const q = query.trim().toLowerCase();
  const found = INGREDIENTS.filter((x) => (filter === '전체' || x.roles.some((r) => r.includes(filter))) && `${x.name} ${x.en} ${x.roles.join(' ')}`.toLowerCase().includes(q));
  const benchPages = Math.max(1, Math.ceil(bench.length / PAGE));
  const benchNow = Math.min(benchPage, benchPages - 1);
  const past = history?.id === projectId ? history.list : null;

  function savePh(event) {
    const input = event.currentTarget;
    if (!input.validity.valid) return notify('pH는 0~14 사이로 소수 둘째 자리까지 입력해 주세요.');
    const value = input.value === '' ? null : Number(input.value);
    if (value !== project.bench_ph) saveBench(projectId, { bench_ph: value });
  }

  function toggle(item) {
    const has = draft.bench.includes(item.id);
    setDraft({ bench: has ? draft.bench.filter((id) => id !== item.id) : [...draft.bench, item.id] });
    notify(`${item.name}을(를) 실험대${has ? '에서 뺐어요' : '에 담았어요'}.`);
  }

  // 연결이 끊겨 답을 못 받은 질문을 다시 보내면 같은 번호를 써서 두 번 실행되지 않게 한다.
  // 빠른 질문과 직접 쓴 질문 모두 Django를 거쳐 FastAPI로 보낸다.
  async function ask(question) {
    if (waiting.current?.message !== question) waiting.current = { request_id: crypto.randomUUID(), feature: 'ingredient', action: ACTIONS[question] ?? null, message: question };
    let run;
    try {
      run = await api(`projects/${project.project_id}/ai-runs/`, { method: 'POST', body: waiting.current });
    } catch (e) {
      if (e.answered) waiting.current = null;
      throw e;
    }
    if (['pending', 'running'].includes(run.status)) return '아직 답변을 만들고 있어요. 잠시 후 같은 질문을 다시 보내 주세요.';
    waiting.current = null;
    if (run.status === 'failed') return run.error?.message ?? '답변을 만들지 못했어요. 다시 시도해 주세요.';
    const answer = [run.result?.answer ?? '답변을 받았지만 내용을 읽지 못했어요.', ...(run.result?.warnings ?? [])].join('\n');
    return run.mock ? `[시험용 값] ${answer}` : { text: answer, sources: run.result?.sources };
  }

  return (
    <>
      <StepNav />
      {head(<span className="tag pink">{COUNTRIES[c.market_country]} · {c.product_type}</span>)}
      <div className="lab-room">
        <Review list={bench} conditions={c} />
        <div className="lab-core">
          <section>
            <h3 className="lab-title">원료 선반</h3>
            <div className="shelf">
              <label className="search"><Icon name="search" size={17} /><input aria-label="원료 검색" placeholder="원료 검색 (성분명 · 효능)" value={query} onChange={(e) => { setQuery(e.target.value); setShelfPage(0); }} /></label>
              <Tabs label="기능 필터" className="shelf-filters" items={['전체', ...FILTERS].map((f) => [f, f])} value={filter} onChange={(f) => { setFilter(f); setShelfPage(0); }} />
              {found.slice(shelfPage * PAGE, (shelfPage + 1) * PAGE).map((x, i) => {
                const on = draft.bench.includes(x.id);
                return (
                  <div key={x.id} className={`slot row${Math.floor(i / 3)} col${i % 3}`}>
                    <button className="flask" type="button" aria-pressed={on} onClick={() => toggle(x)}>
                      <img src={flaskSrc(x)} alt="" /><strong>{x.name}</strong><small>{x.roles.join(' · ')}</small>{on && <i>✓</i>}
                    </button>
                    <button className="slot-info" type="button" aria-label={`${x.name} 정보`} onClick={() => setInfo(x)}>⋮</button>
                  </div>
                );
              })}
              {!found.length && <p className="shelf-empty">{INGREDIENTS.length ? '조건에 맞는 원료가 없어요.' : '성분 자료 연동 준비 중이에요.'}</p>}
              <Arrows label="원료 선반" page={shelfPage} pages={Math.ceil(found.length / PAGE)} onMove={setShelfPage} />
            </div>
          </section>
          <section>
            <h3 className="lab-title">나의 실험대<span className="tag pink">{bench.length} 성분</span>
              <label className="bench-ph">pH <input key={`${projectId}-${project.bench_ph}`} type="number" min="0" max="14" step="0.01" placeholder="미정" defaultValue={project.bench_ph ?? ''} onBlur={savePh} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} /></label></h3>
            <div className="bench">
              <div className="bench-grid">
                {bench.slice(benchNow * PAGE, (benchNow + 1) * PAGE).map((x) => (
                  <button key={x.id} className="flask" type="button" aria-label={`${x.name} 빼기`} title="누르면 실험대에서 빠져요" onClick={() => toggle(x)}><img src={flaskSrc(x)} alt="" /><small>{x.name}</small></button>
                ))}
              </div>
              {!bench.length && <p className="bench-empty">왼쪽 원료 선반에서<br />성분을 골라 담아 보세요.</p>}
              <Arrows label="실험대" page={benchNow} pages={benchPages} onMove={setBenchPage} />
            </div>
          </section>
          <Chat key={`${projectId}-${past ? 'saved' : 'new'}`} history={past ?? []} chips={CHIPS} placeholder="연구원에게 질문하기…" onAsk={ask}
            greeting="안녕하세요, 연구원님! ♡ 성분 이름을 넣어 질문해 보세요. 왼쪽 원료 선반에서 성분을 선택할 수도 있어요. 위쪽 성분 검토에 현재 조합의 기획 피드백이 바로 표시돼요." />
        </div>
      </div>
      <Tabs label="실험 기록" className="line-tabs" items={[['notes', '오늘의 실험 기록'], ['compare', 'A/B 실험 비교']]} value={tab} onChange={setTab} />
      {tab === 'notes' ? <Notes key={project.project_id} /> : <Compare key={project.project_id} notes={draft.notes} onShowNotes={() => setTab('notes')} />}
      {info && (
        <Modal title={info.name} eyebrow="INGREDIENT" onClose={() => setInfo(null)}>
          <div className="info"><img src={flaskSrc(info)} alt="" /><div><p>{info.en}</p><p><span className="tag pink">{info.roles.join(' · ')}</span></p><p>{info.note}</p></div></div>
          <button className="btn dark" type="button" onClick={() => { toggle(info); setInfo(null); }}>{draft.bench.includes(info.id) ? '실험대에서 빼기' : '실험대에 담기'}</button>
        </Modal>
      )}
    </>
  );
}
