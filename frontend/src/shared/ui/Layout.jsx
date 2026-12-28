import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';

import { api, logout } from '../api/client';
import { useDrafts } from '../draft';
import Icon from './Icon';

// 메뉴를 바꾸면 web/templates/base.html도 함께 바꾼다.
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
    Promise.all([api('me/'), api('projects/')])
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

  const context = {
    me, setMe, projects, setProjects, project, selectProject, notify, draftOf,
    draft: project && draftOf(project.project_id),
    setDraft: (change, projectId = project.project_id) => {
      if (!updateDraft(projectId, change)) notify('브라우저 저장 공간이 부족해 저장하지 못했어요.');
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
        <span>CHIAKSAN PEACHES · 2026 / AI 결과는 시연용</span>
      </footer>
      <div className={`toast ${toast ? 'show' : ''}`} role="status">{toast}</div>
    </>
  );
}
