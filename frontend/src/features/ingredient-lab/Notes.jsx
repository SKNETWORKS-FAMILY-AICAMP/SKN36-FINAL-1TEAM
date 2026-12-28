import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { COUNTRIES } from '../../shared/catalog';
import { newId } from '../../shared/draft';
import { Field } from '../../shared/ui/Field';
import Icon, { FolderArt } from '../../shared/ui/Icon';
import Modal from '../../shared/ui/Modal';
import { namesOf, pick } from './ingredients';

const MEMOS = [['strength', '장점'], ['limit', '한계'], ['todo', '검토 사항']];

export default function Notes() {
  const { project, draft, setDraft, notify } = useOutletContext();
  const [folder, setFolder] = useState('');
  const [open, setOpen] = useState(null); // { note } | { folder: true }
  const { notes, noteFolders } = draft;
  const note = open?.note;
  const shown = notes.filter((n) => n.folder === folder);

  function record() {
    if (!draft.bench.length) return notify('실험대에 성분을 먼저 담아 주세요.');
    setOpen({ note: { bench: draft.bench, country: project.conditions.market_country, type: project.conditions.product_type } });
  }

  function saveNote(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    const saved = { ...note, ...form, id: note.id ?? newId(), at: note.at ?? new Date().toISOString() };
    setDraft({ notes: note.id ? notes.map((n) => (n.id === note.id ? saved : n)) : [saved, ...notes] });
    setOpen(null);
    notify('실험 기록을 저장했어요.');
  }

  function removeNote() {
    if (!window.confirm('이 실험 기록을 삭제할까요?')) return;
    setDraft({ notes: notes.filter((n) => n.id !== note.id) });
    setOpen(null);
  }

  function addFolder(event) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get('folder_name').trim();
    if (!name || noteFolders.includes(name)) return notify('다른 폴더 이름을 입력해 주세요.');
    setDraft({ noteFolders: [...noteFolders, name] });
    setOpen(null);
  }

  return (
    <section className="notes">
      <span className="label rose">LAB NOTE / MY EXPERIMENTS</span>
      <h2>오늘의 실험을 기록하세요.</h2>
      <p>성분 조합마다 장점, 한계, 검토 사항을 기록하고 다시 열어보세요.</p>
      <div className="row notes-bar">
        <div><button className="text-btn strong" type="button" onClick={() => setFolder('')}>실험 보관함</button>{folder && ` / ${folder}`} <small>{shown.length}개 노트 · 이 브라우저에 저장</small></div>
        <button className="btn sm" type="button" onClick={() => setOpen({ folder: true })}>새 폴더 <Icon name="arrow" size={15} /></button>
      </div>
      <div className="note-files">
        <button className="note-file new" type="button" onClick={record}><span>＋</span><strong>새 실험 기록</strong><small>현재 조합 저장</small></button>
        {!folder && noteFolders.map((name) => <button key={name} className="note-file" type="button" onClick={() => setFolder(name)}><FolderArt width={84} /><strong>{name}</strong><small>노트 {notes.filter((n) => n.folder === name).length}개</small></button>)}
        {shown.map((n) => <button key={n.id} className="note-file" type="button" onClick={() => setOpen({ note: n })}><span className="paper-icon"><Icon name="flask" size={30} /></span><strong>{n.name}</strong><small>성분 {n.bench.length}개 · {new Date(n.at).toLocaleDateString('ko-KR')}</small></button>)}
      </div>

      {note && (
        <Modal eyebrow="LAB NOTE" title={note.id ? '실험 기록' : '새 실험 기록'} onClose={() => setOpen(null)}>
          <p className="intro">{COUNTRIES[note.country]} · {note.type} · {namesOf(pick(note.bench))}</p>
          <form onSubmit={saveNote}>
            <Field label="실험 이름" name="name" maxLength={60} defaultValue={note.name ?? `실험 ${notes.length + 1}`} required />
            {MEMOS.map(([key, label]) => <div key={key} className="field"><label htmlFor={key}>{label}</label><textarea id={key} name={key} rows="2" maxLength={500} defaultValue={note[key]} /></div>)}
            <div className="field"><label htmlFor="folder">폴더</label><select id="folder" name="folder" defaultValue={note.folder ?? folder}><option value="">실험 보관함</option>{noteFolders.map((f) => <option key={f}>{f}</option>)}</select></div>
            <div className="btns"><button className="btn dark">저장</button>
              {note.id && <button className="btn" type="button" onClick={() => { setDraft({ bench: note.bench }); setOpen(null); notify('이 조합을 실험대로 불러왔어요.'); }}>실험대로 불러오기</button>}
              {note.id && <button className="btn danger" type="button" onClick={removeNote}>삭제</button>}</div>
          </form>
        </Modal>
      )}
      {open?.folder && <Modal eyebrow="LAB NOTE" title="새 폴더" onClose={() => setOpen(null)}><form onSubmit={addFolder}><Field label="폴더 이름" name="folder_name" maxLength={30} required /><button className="btn dark">만들기</button></form></Modal>}
    </section>
  );
}
