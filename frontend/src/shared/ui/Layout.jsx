import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';

import { INGREDIENTS } from '../../features/ingredient-lab/ingredients';
import { api, logout } from '../api/client';
import { useDrafts } from '../draft';
import Icon from './Icon';

// 메뉴를 바꾸면 web/templates/base.html도 함께 바꾼다.
// 화면은 원료 목록의 id를 쓰고, 서버에는 성분 번호(ingredientId)를 저장한다.
const benchIds = (project) => (project?.bench ?? []).flatMap((item) => INGREDIENTS.find((x) => x.ingredientId === item.ingredient_id)?.id ?? []);

// 원료 목록에 없는 성분과 이미 저장한 농도는 그대로 둔다.
function benchItems(project, ids) {
  const saved = new Map(project.bench.map((item) => [item.ingredient_id, item]));
  const hidden = project.bench.filter((item) => !INGREDIENTS.some((x) => x.ingredientId === item.ingredient_id));
  const chosen = ids.flatMap((id) => INGREDIENTS.find((x) => x.id === id)?.ingredientId ?? []);
  return [...hidden, ...chosen.map((code) => saved.get(code) ?? { ingredient_id: code, concentration_percent: null })];
}

const MENU = [
  ['/lab', '성분 랩실'],
  ['/report', '기획서 작성'],
  ['/workspace', '워크스페이스'],
  ['/manage', '결과물 관리'],
];

export default function Layout() {
  const [me, setMe] = useState(null);
  const [projects, setProjects] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    // 프로젝트 저장이 아직 준비되지 않았으면(503) 빈 목록으로 화면만 연다.
    const projectList = api('projects/').catch((e) => {
      if (e.status === 503) return [];
      throw e;
    });
    Promise.all([api('me/'), projectList])
      .then(([user, list]) => { setMe(user); setProjects(list); })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <main className="shell"><p className="error" role="alert">{error}</p></main>;
  if (!me) return <main className="shell"><p className="muted">불러오는 중</p></main>;
  return <Shell me={me} setMe={setMe} projects={projects} setProjects={setProjects} />;
}

function Shell({ me, setMe, projects, setProjects }) {
  const { pathname, search } = useLocation();
  const { draftOf, updateDraft } = useDrafts(me.id);
  const [activeId, setActiveId] = useState(() => sessionStorage.getItem('fitch-project'));
  const [toast, setToast] = useState('');
  const timer = useRef(0);
  const menu = useRef(null);
  const saving = useRef(Promise.resolve()); // 실험대 저장은 누른 순서대로 보낸다

  const project = projects.find((p) => p.project_id === activeId) ?? projects[0] ?? null;

  useEffect(() => { menu.current.open = false; }, [pathname, search]);
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  useEffect(() => {
    document.body.classList.toggle('lab-bg', pathname === '/lab');
    return () => document.body.classList.remove('lab-bg');
  }, [pathname]);
  useEffect(() => {
    const close = (e) => { if (!menu.current?.contains(e.target)) menu.current.open = false; };
    document.addEventListener('click', close);
    return () => document.removeEventListener('click', close);
  }, []);

  function selectProject(id) {
    sessionStorage.setItem('fitch-project', id);
    setActiveId(id);
  }

  function notify(message) {
    setToast(message);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(''), 2500);
  }

  const replaceProject = (id, values) => setProjects((list) => list.map((p) => (p.project_id === id ? { ...p, ...values } : p)));

  // 화면을 먼저 바꾸고 저장한다. 실패하면 서버에 저장된 값으로 되돌린다.
  function saveBench(projectId, values) {
    replaceProject(projectId, values);
    saving.current = saving.current
      .then(() => api(`projects/${projectId}/bench/`, { method: 'PUT', body: values }))
      .catch(async (e) => {
        notify(e.message);
        const stored = await api(`projects/${projectId}/bench/`).catch(() => null);
        if (stored) replaceProject(projectId, stored);
      });
  }

  // 실험대는 서버에, 노트 · 문서는 아직 이 브라우저에 있다.
  const fullDraftOf = (id) => ({ ...draftOf(id), bench: benchIds(projects.find((p) => p.project_id === id)) });

  const context = {
    me, setMe, projects, setProjects, project, selectProject, notify, saveBench, draftOf: fullDraftOf,
    draft: project && fullDraftOf(project.project_id),
    setDraft: ({ bench, ...change }, projectId = project.project_id) => {
      if (bench) saveBench(projectId, { bench: benchItems(projects.find((p) => p.project_id === projectId), bench) });
      if (Object.keys(change).length && !updateDraft(projectId, change)) notify('브라우저 저장 공간이 부족해 저장하지 못했어요.');
    },
  };

  return (
    <>
      <header className="top">
        <div className="top-in">
          <a className="logo" href="/"><img src="/static/img/peach.webp" alt="" />fit<i>:</i>ch</a>
          <nav className="nav" aria-label="주 메뉴">
            <a href="/">시장 인텔리전스</a>
            {MENU.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}
          </nav>
          <details className="user-menu" ref={menu}>
            <summary aria-label="내 메뉴"><img src="/static/img/peach.webp" alt="" /></summary>
            <div className="dropdown">
              <div className="dropdown-head"><div><strong>{me.name}</strong><small>{me.email}</small></div><img src="/static/img/peach.webp" alt="" /></div>
              <Link to="/workspace"><Icon name="grid" />워크스페이스</Link>
              <Link to="/workspace?tab=account"><Icon name="user" />정보수정</Link>
              <button type="button" onClick={logout}><Icon name="logout" />로그아웃</button>
            </div>
          </details>
        </div>
      </header>
      <main className="shell"><Outlet context={context} /></main>
      <footer className="footer">
        <span><img src="/static/img/peach.webp" alt="" /><b>fit:ch</b> Your next beauty brand.</span>
        <span>CHIAKSAN PEACHES · 2026</span>
      </footer>
      <div className={`toast ${toast ? 'show' : ''}`} role="status">{toast}</div>
    </>
  );
}
