import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { Field, SelectField } from '../../shared/ui/Field';
import { api } from '../../shared/api/client';
import { COUNTRIES, STAGES } from '../../shared/catalog';

export default function Account() {
  const { me, setMe } = useOutletContext();
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  async function submit(event, action) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    setMessage('');
    setError('');
    try {
      await action(form);
    } catch (e) {
      setError(e.message);
    }
  }

  const save = async (form) => {
    setMe(await api('me/', { method: 'PATCH', body: form }));
    setMessage('저장했어요.');
  };

  const withdraw = async (form) => {
    if (!window.confirm('계정과 모든 프로젝트가 삭제되고 되돌릴 수 없어요. 탈퇴할까요?')) return;
    await api('me/', { method: 'DELETE', body: form });
    window.location.assign('/');
  };

  return (
    <>
      <h1>내 정보</h1>
      <p className="muted">{me.email}</p>
      {message && <p role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <form className="card" onSubmit={(e) => submit(e, save)}>
        <Field label="이름 / 닉네임" name="name" defaultValue={me.name} maxLength={50} required />
        <Field label="브랜드명" name="brand" defaultValue={me.brand} maxLength={80} />
        <SelectField label="관심 수출 국가" name="export_country" options={COUNTRIES} empty="미정" defaultValue={me.export_country} />
        <SelectField label="사업 진행 단계" name="stage" options={STAGES} defaultValue={me.stage} />
        <button className="btn dark">저장</button>
      </form>
      <form className="card" onSubmit={(e) => submit(e, withdraw)}>
        <h2>회원탈퇴</h2>
        <p className="muted">계정, 프로젝트, 실행 기록을 모두 삭제합니다.</p>
        <Field label="비밀번호 확인" name="password" type="password" autoComplete="current-password" required />
        <button className="btn danger">탈퇴하기</button>
      </form>
    </>
  );
}
