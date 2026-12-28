import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { api, logout } from '../../shared/api/client';
import { COUNTRIES, STAGES } from '../../shared/catalog';
import { clearDrafts } from '../../shared/draft';
import { Field, SelectField } from '../../shared/ui/Field';
import Icon from '../../shared/ui/Icon';

export default function Account() {
  const { me, setMe, notify } = useOutletContext();
  const [view, setView] = useState('profile');
  const [error, setError] = useState('');

  async function submit(event, action) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    setError('');
    try {
      await action(form);
    } catch (e) {
      setError(e.message);
    }
  }

  const save = async (form) => {
    setMe(await api('me/', { method: 'PATCH', body: form }));
    notify('변경사항을 저장했어요.');
  };

  const withdraw = async (form) => {
    if (!window.confirm('계정과 모든 프로젝트가 삭제되고 되돌릴 수 없어요. 탈퇴할까요?')) return;
    await api('me/', { method: 'DELETE', body: form });
    clearDrafts(me.id);
    window.location.assign('/');
  };

  const menu = (key, icon, label, className = '') => (
    <button type="button" className={className} aria-pressed={view === key} onClick={() => { setView(key); setError(''); }}><Icon name={icon} size={17} />{label}</button>
  );

  return (
    <div className="account">
      <aside>
        <div className="account-head"><span><img src="/static/img/peach.webp" alt="" /></span><div><h3>{me.name}</h3><small>{me.email}</small></div></div>
        {menu('profile', 'user', '개인정보 수정')}
        {menu('password', 'lock', '비밀번호 변경')}
        <hr />
        <button type="button" onClick={logout}><Icon name="logout" size={17} />로그아웃</button>
        {menu('withdraw', 'trash', '회원탈퇴', 'danger')}
      </aside>
      {view === 'profile' && (
        <form onSubmit={(e) => submit(e, save)}>
          <h2>개인정보 수정</h2>
          <p>프로필과 브랜드 정보를 관리하세요.</p>
          <div className="grid2">
            <Field label="이름 / 닉네임" name="name" defaultValue={me.name} maxLength={50} required />
            <Field label="이메일" name="email" value={me.email} readOnly />
          </div>
          <Field label="브랜드명" name="brand" defaultValue={me.brand} maxLength={80} />
          <div className="grid2">
            <SelectField label="관심 수출 국가" name="export_country" options={COUNTRIES} empty="미정" defaultValue={me.export_country} />
            <SelectField label="사업 진행 단계" name="stage" options={STAGES} defaultValue={me.stage} />
          </div>
          {error && <p className="error" role="alert">{error}</p>}
          <div className="form-end"><button className="btn rose">변경사항 저장</button></div>
        </form>
      )}
      {view === 'password' && <section><h2>비밀번호 변경</h2><p>비밀번호 변경 기능은 준비 중이에요.</p></section>}
      {view === 'withdraw' && (
        <form onSubmit={(e) => submit(e, withdraw)}>
          <h2>회원탈퇴</h2>
          <p>계정, 프로젝트, 실행 기록을 모두 삭제합니다. 되돌릴 수 없어요.</p>
          <Field label="비밀번호 확인" name="password" type="password" autoComplete="current-password" required />
          {error && <p className="error" role="alert">{error}</p>}
          <div className="form-end"><button className="btn danger">탈퇴하기</button></div>
        </form>
      )}
    </div>
  );
}
