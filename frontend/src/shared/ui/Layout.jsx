import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router';

import { api, logout } from '../api/client';

// 메뉴를 바꾸면 web/templates/base.html도 함께 바꾼다.
const MENU = [
  ['/lab', '성분 랩실'],
  ['/report', '기획서 작성'],
  ['/workspace', '워크스페이스'],
  ['/manage', '결과물 관리'],
];

export default function Layout() {
  const [me, setMe] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api('me/').then(setMe).catch((e) => setError(e.message));
  }, []);

  return (
    <>
      <header className="top">
        <a className="logo" href="/"><img src="/static/img/peach.png" alt="" />fit:ch</a>
        <nav className="nav" aria-label="주 메뉴">
          <a href="/">시장 인텔리전스</a>
          {MENU.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}
        </nav>
        <div className="actions">
          <NavLink to="/account">{me ? `${me.name}님` : '내 정보'}</NavLink>
          <button className="btn" type="button" onClick={logout}>로그아웃</button>
        </div>
      </header>
      <main className="shell">
        {error && <p className="error" role="alert">{error}</p>}
        {me && <Outlet context={{ me, setMe }} />}
      </main>
    </>
  );
}
