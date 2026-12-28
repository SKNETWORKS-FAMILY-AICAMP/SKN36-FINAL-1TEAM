import { useState } from 'react';
import { useNavigate, useOutletContext } from 'react-router';

import { Field } from '../../shared/ui/Field';
import Icon, { FolderArt } from '../../shared/ui/Icon';
import Modal from '../../shared/ui/Modal';
import { TYPES } from '../reports/brief';

const VIEWS = [['all', '모든 폴더', 'folder'], ['recent', '최근 문서', 'calendar'], ['final', '확정본', 'save'], ['draft', '임시 저장', 'doc']];

export default function Files() {
  const { projects, project, selectProject, draftOf, setDraft, notify } = useOutletContext();
  const [view, setView] = useState('all');
  const [folder, setFolder] = useState(null); // { id: 프로젝트, name: 하위 폴더 }
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('new');
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();

  const all = projects.flatMap((p) => draftOf(p.project_id).docs.map((d) => ({ ...d, projectId: p.project_id, projectName: p.product_name })));
  const q = query.trim().toLowerCase();
  const folders = projects.flatMap((p) => {
    const draft = draftOf(p.project_id);
    const count = (name) => draft.docs.filter((d) => d.folder === name).length;
    return [
      ...(draft.docs.length ? [{ id: p.project_id, name: '', title: p.product_name, count: count('') }] : []),
      ...draft.docFolders.map((name) => ({ id: p.project_id, name, title: name, owner: p.product_name, count: count(name) })),
    ];
  }).filter((f) => f.title.toLowerCase().includes(q));

  const docs = all
    .filter((d) => (view === 'final' ? d.final : view === 'draft' ? !d.final : true))
    .filter((d) => !folder || (d.projectId === folder.id && d.folder === folder.name))
    .filter((d) => `${d.brief.title} ${TYPES[d.type]}`.toLowerCase().includes(q))
    .sort((a, b) => (sort === 'new' ? b.at.localeCompare(a.at) : a.brief.title.localeCompare(b.brief.title, 'ko')));
  const showFolders = view === 'all' && !folder;

  function update(doc, change) {
    setDraft({ docs: draftOf(doc.projectId).docs.map((d) => (d.id === doc.id ? { ...d, ...change } : d)) }, doc.projectId);
  }

  function remove(doc) {
    if (!window.confirm(`${doc.brief.title} V${doc.version}을 삭제할까요? 되돌릴 수 없어요.`)) return;
    setDraft({ docs: draftOf(doc.projectId).docs.filter((d) => d.id !== doc.id) }, doc.projectId);
  }

  function openDoc(doc) {
    selectProject(doc.projectId);
    navigate(`/report?doc=${doc.id}`);
  }

  function addFolder(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    const name = form.folder_name.trim();
    const { docFolders } = draftOf(form.project);
    if (!name || docFolders.includes(name)) return notify('다른 폴더 이름을 입력해 주세요.');
    setDraft({ docFolders: [...docFolders, name] }, form.project);
    setAdding(false);
  }

  return (
    <section className="files">
      <div className="files-head"><div><span className="label rose">YOUR FILES / LIBRARY</span><h2>저장한 문서</h2><p>프로젝트별 상품 기획서와 마케팅 기획서를 한곳에.</p></div>
        <button className="btn sm" type="button" disabled={!project} onClick={() => setAdding(true)}>새 폴더 <Icon name="arrow" size={15} /></button></div>
      <div className="window">
        <aside>
          <div className="lights" aria-hidden="true"><i /><i /><i /></div>
          <b>보관함</b>
          {VIEWS.map(([key, label, icon]) => <button key={key} type="button" aria-pressed={view === key} onClick={() => { setView(key); setFolder(null); }}><Icon name={icon} size={16} />{label}</button>)}
          <small>이 브라우저에 저장</small>
        </aside>
        <div className="window-main">
          <div className="window-bar">
            <h3>{folder ? <><button className="text-btn" type="button" onClick={() => setFolder(null)}>모든 폴더</button> / {folder.title}</> : VIEWS.find(([key]) => key === view)[1]}</h3>
            <label className="search"><Icon name="search" size={16} /><input aria-label="문서 검색" placeholder="문서 검색" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
            <select aria-label="정렬" value={sort} onChange={(e) => setSort(e.target.value)}><option value="new">최근 순</option><option value="name">이름 순</option></select>
          </div>
          <div className="tiles">
            {showFolders && folders.map((f) => <button key={f.id + f.name} className="file" type="button" onClick={() => setFolder(f)}><FolderArt /><strong>{f.title}</strong><small>{f.owner && `${f.owner} · `}문서 {f.count}개</small></button>)}
            {!showFolders && docs.map((d) => (
              <div key={d.id} className="file">
                <button type="button" onClick={() => openDoc(d)}><span className="paper-icon"><Icon name="doc" size={34} /></span><strong>{d.brief.title}</strong><small>{TYPES[d.type]} · V{d.version}</small></button>
                <span className={`status ${d.final ? 'done' : ''}`}>{d.final ? '확정본' : '임시 저장'}</span>
                <div><button className="text-btn" type="button" onClick={() => update(d, { final: !d.final })}>{d.final ? '확정 취소' : '확정'}</button><button className="text-btn" type="button" onClick={() => remove(d)}>삭제</button></div>
                {draftOf(d.projectId).docFolders.length > 0 && <select aria-label="폴더 이동" value={d.folder} onChange={(e) => update(d, { folder: e.target.value })}><option value="">{d.projectName}</option>{draftOf(d.projectId).docFolders.map((name) => <option key={name}>{name}</option>)}</select>}
              </div>
            ))}
          </div>
          {(showFolders ? folders : docs).length === 0 && <p className="empty">{showFolders ? '폴더가 없어요. 기획서를 저장하면 여기에 모여요.' : '문서가 없어요.'}</p>}
          <footer>폴더 {folders.length}개 · 문서 {all.length}개</footer>
        </div>
      </div>
      {adding && (
        <Modal eyebrow="LIBRARY" title="새 폴더" onClose={() => setAdding(false)}><form onSubmit={addFolder}>
          <div className="field"><label htmlFor="project">프로젝트</label><select id="project" name="project" defaultValue={project.project_id}>{projects.map((p) => <option key={p.project_id} value={p.project_id}>{p.product_name}</option>)}</select></div>
          <Field label="폴더 이름" name="folder_name" maxLength={30} required /><button className="btn dark">만들기</button></form></Modal>
      )}
    </section>
  );
}
