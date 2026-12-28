import { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router';

import Icon from './Icon';

const STEPS = [
  ['/lab', '성분 랩실', 'flask'],
  ['/report', '기획서 작성', 'doc'],
  ['/manage', '결과물 관리', 'folder'],
];

// 오른쪽 위에 떠 있는 3단계 이동 메뉴. 아래로 내리면 작게 접힌다.
export default function StepNav() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(true);
  const step = STEPS.findIndex(([to]) => to === pathname) + 1;

  useEffect(() => {
    const onScroll = () => setOpen(window.scrollY < 60);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  if (!open) {
    return (
      <div className="steps small">
        <button className="steps-toggle" type="button" aria-label="단계 메뉴 펼치기" onClick={() => setOpen(true)}>
          {step}/3<Icon name="down" size={12} />
        </button>
      </div>
    );
  }
  return (
    <nav className="steps" aria-label="기획 단계">
      {STEPS.map(([to, label, icon]) => <NavLink key={to} to={to}><Icon name={icon} size={20} />{label}</NavLink>)}
      <button className="steps-close" type="button" aria-label="단계 메뉴 접기" onClick={() => setOpen(false)}>×</button>
    </nav>
  );
}
