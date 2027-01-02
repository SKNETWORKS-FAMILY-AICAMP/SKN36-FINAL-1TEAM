import { useEffect, useRef, useState } from 'react';
import { Link, useOutletContext, useSearchParams } from 'react-router';

import { api } from '../../shared/api/client';
import { COUNTRIES } from '../../shared/catalog';
import { newId } from '../../shared/draft';
import Chat from '../../shared/ui/Chat';
import Icon, { FolderArt } from '../../shared/ui/Icon';
import NeedProject from '../../shared/ui/NeedProject';
import PageHead from '../../shared/ui/PageHead';
import StepNav from '../../shared/ui/StepNav';
import Tabs from '../../shared/ui/Tabs';
import ProjectForm from '../workspace/ProjectForm';
import ExportChart from './ExportChart';
import { TYPES, editBrief, makeBrief } from './brief';
import { EXPORTS } from './exports';

const KPIS = [['판매 국가', '판매 시장'], ['첫 고객', '첫 고객'], ['핵심 메시지', '핵심 메시지'], ['우선 채널', '우선 채널']];

function Paper({ brief, version, final }) {
  const { type, title, country, rows } = brief;
  const { '후속 작업': next, ...table } = rows;
  const growth = EXPORTS[country]?.growth;
  return (
    <>
      <div className="label rose">FIT:CH / {type === 'product' ? 'PRODUCT' : 'MARKETING'} BRIEF</div>
      <h2>{title}</h2>
      {type === 'marketing' && <div className="kpis">{KPIS.map(([name, key]) => <div key={name}><small>{name}</small><strong>{rows[key]}</strong></div>)}</div>}
      <p>{type === 'product' ? '상품 기획서' : '해외 시장 마케팅 기획서'} · {version} · {final ? 'FINAL' : 'DRAFT'}</p>
      <hr />
      {type === 'marketing' && (
        <><h3>01. 타깃 국가 선정 근거</h3>
          <p>{COUNTRIES[country]}{growth !== undefined && ` · 최근 3개월 수출 ${growth > 0 ? '+' : ''}${growth}% (전년 동기 대비)`}</p>
          <ExportChart country={country} /></>
      )}
      <h3>{type === 'product' ? '01. 제품 개발 요구사항' : '02. 시장 진출 전략'}</h3>
      <table><tbody>{Object.entries(table).map(([name, value]) => <tr key={name}><td>{name}</td><td>{value}</td></tr>)}</tbody></table>
      <h3>{type === 'product' ? '02' : '03'}. 후속 작업</h3>
      <p>{next}</p>
      <hr />
      <p>입력한 조건을 정리한 기획 초안 · AI가 쓴 글이 아니며 제조·효능·규제 판정을 포함하지 않습니다.</p>
    </>
  );
}

export default function Report() {
  const { project, draft, setDraft, notify } = useOutletContext();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState('marketing');
  const [folderTab, setFolderTab] = useState('now');
  const [editing, setEditing] = useState(false);
  const paper = useRef(null);
  const waiting = useRef(null); // 아직 답을 받지 못한 요청과 요청 번호
  const [history, setHistory] = useState(null); // { id, list } 저장한 대화
  const projectId = project?.project_id;

  useEffect(() => {
    if (!projectId) return;
    api(`projects/${projectId}/chat-messages/?channel=document`)
      .then((rows) => setHistory({ id: projectId, list: rows.map((m) => ({ from: m.role === 'user' ? 'me' : 'ai', text: m.content })) }))
      .catch(() => notify('지난 대화를 불러오지 못했어요.'));
  }, [projectId]);

  const head = (side) => <PageHead label="03 / MAKE IT REAL" title="상품 기획서 작성" side={side}>제품 기획을 제조사와 마케팅 파트너에게 전달할 문서로 완성하세요.</PageHead>;
  if (!project) return <><StepNav />{head()}<NeedProject /></>;

  const opened = draft.docs.find((d) => d.id === params.get('doc'));
  const type = opened?.type ?? tab;
  const version = opened?.version ?? Math.max(0, ...draft.docs.filter((d) => d.type === type).map((d) => d.version)) + 1;
  const brief = opened?.brief ?? makeBrief(type, project, draft);
  const versionText = `${opened ? '저장본' : '작업본'} V${version}`;
  const listed = folderTab === 'now' ? draft.docs.filter((d) => d.type === type) : draft.docs;

  function save() {
    const doc = { id: newId(), type, version, brief, at: new Date().toISOString(), final: false, folder: '' };
    setDraft({ docs: [doc, ...draft.docs] });
    notify(`${TYPES[type]} V${version}을 저장했어요.`);
  }

  function remove(doc) {
    if (!window.confirm(`${TYPES[doc.type]} V${doc.version}을 삭제할까요? 되돌릴 수 없어요.`)) return;
    setDraft({ docs: draft.docs.filter((d) => d.id !== doc.id) });
    if (doc.id === opened?.id) setParams({});
  }

  function download() {
    const page = `<!doctype html><html lang="ko"><meta charset="utf-8"><title>FIT:CH</title><style>body{font:14px/1.7 "Malgun Gothic",sans-serif;max-width:720px;margin:40px auto;color:#42383b}table{width:100%;border-collapse:collapse}td{padding:8px;border-bottom:1px solid #ecdee4}hr{border:0;border-top:1px solid #ecdee4}small{display:block;color:#8f697b}</style>${paper.current.innerHTML}</html>`;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([page], { type: 'text/html' }));
    link.download = `${brief.title}_${TYPES[type]}_V${version}.html`.replace(/[\\/:*?"<>|]/g, '_');
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  // 문구 수정은 화면에서 바로 하고, 나머지 요청은 Django를 거쳐 AI에 보낸다.
  async function ask(question) {
    const local = editBrief(question, brief);
    if (local) {
      if (opened) return '저장본은 고칠 수 없어요. ‘현재 작업본으로’를 누른 뒤 수정해 주세요.';
      if (local.edits) setDraft({ edits: { ...draft.edits, [type]: { ...draft.edits[type], ...local.edits } } });
      return local.reply;
    }
    if (waiting.current?.message !== question) waiting.current = { request_id: crypto.randomUUID(), feature: 'marketing', message: question };
    let run;
    try {
      run = await api(`projects/${projectId}/ai-runs/`, { method: 'POST', body: waiting.current });
    } catch (e) {
      if (e.answered) waiting.current = null;
      throw e;
    }
    waiting.current = null;
    if (run.status === 'failed') return run.error?.message ?? '답변을 만들지 못했어요. 다시 시도해 주세요.';
    const answer = [run.result?.answer ?? '답변을 받았지만 내용을 읽지 못했어요.', ...(run.result?.warnings ?? [])].join('\n');
    return run.mock ? `[시험용 값] ${answer}` : answer;
  }

  return (
    <>
      <StepNav />
      {head(<button className="btn sm" type="button" onClick={() => setEditing(true)}>개발 조건 수정</button>)}
      <div className="report-grid">
        <aside className="report-side">
          <div className="row"><span className="label rose">MY FILES</span><Link className="btn ghost sm" to="/manage">결과물 관리 ›</Link></div>
          <h3><FolderArt width={30} />프로젝트 폴더</h3>
          <Tabs label="문서 범위" className="pill-tabs small" items={[['now', '현재 작업본'], ['all', '전체 폴더']]} value={folderTab} onChange={setFolderTab} />
          <p className="row"><b>{project.product_name}</b><small>{listed.length}</small></p>
          {listed.map((d) => (
            <div key={d.id} className="doc-row">
              <button type="button" aria-pressed={d.id === opened?.id} onClick={() => setParams({ doc: d.id })}><b>{TYPES[d.type]} · V{d.version}</b><small>{d.final ? '확정본' : '임시 저장'} · {new Date(d.at).toLocaleString('ko-KR')}</small></button>
              <button className="icon-btn" type="button" aria-label={`${TYPES[d.type]} V${d.version} 삭제`} onClick={() => remove(d)}><Icon name="trash" /></button>
            </div>
          ))}
          <p className="hint">{listed.length ? '저장된 버전은 그대로 남고, 고치면 새 버전으로 저장할 수 있어요.' : '아직 저장한 문서가 없어요.'} 지금은 이 브라우저에만 저장돼요.</p>
        </aside>
        <section className="report-preview">
          <div className="row wrap"><div><h3>기획서 미리보기</h3><small>{versionText} · {TYPES[type]}</small></div>
            <div className="btns">{opened ? <button className="btn sm" type="button" onClick={() => { setTab(type); setParams({}); }}>현재 작업본으로</button> : <button className="btn plum sm" type="button" onClick={save}><Icon name="save" size={17} />현재 버전 저장</button>}</div></div>
          <Tabs label="기획서 종류" className="line-tabs doc-tabs" items={Object.entries(TYPES)} value={type} onChange={(key) => { setTab(key); if (opened) setParams({}); }} />
          <article className="paper" ref={paper}><Paper brief={brief} version={versionText} final={opened?.final} /></article>
          <button className="btn" type="button" onClick={download}>↓ 문서 다운로드</button>
          <p className="hint">제조 가능성·광고 적법성 등은 별도 확인이 필요한 초안입니다.</p>
        </section>
        <Chat key={`${projectId}-${history?.id === projectId ? 'saved' : 'new'}`} history={history?.id === projectId ? history.list : []}
          chips={['마케팅 초안 써줘', '홍보 문구 써줘', '사용감 강조', '샘플 평가', '현지 마케팅', '기획서 재생성']} placeholder="예: 20대를 위한 홍보 문구 써줘" onAsk={ask}
          greeting="마케팅 초안이나 홍보 문구를 부탁해 보세요. ‘항목: 새 문장’으로 기획서 문구를 바꿀 수도 있어요. AI가 쓴 글은 게시하기 전에 확인해 주세요." />
      </div>
      {editing && <ProjectForm project={project} onClose={() => setEditing(false)} />}
    </>
  );
}
