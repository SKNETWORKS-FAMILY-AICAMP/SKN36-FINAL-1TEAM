import { useEffect, useState } from 'react';
import { useOutletContext } from 'react-router';

import { Field, SelectField } from '../../shared/ui/Field';
import { api } from '../../shared/api/client';
import { COUNTRIES, PRODUCTS } from '../../shared/catalog';

const TO_CHECK = '확인 필요';
const number = (value, unit) => (value == null ? TO_CHECK : `${value.toLocaleString()}${unit}`);

export default function Workspace() {
  const { me } = useOutletContext();
  const [projects, setProjects] = useState(null);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api('projects/').then(setProjects).catch((e) => setError(e.message));
  }, []);

  async function createProject(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    try {
      const project = await api('projects/', {
        method: 'POST',
        body: {
          product_name: form.product_name,
          conditions: {
            market_country: form.market_country,
            product_type: form.product_type,
            quantity: form.quantity ? Number(form.quantity) : null,
            budget: form.budget ? Number(form.budget) : null,
            volume_ml: form.volume_ml ? Number(form.volume_ml) : null,
            launch_date: form.launch_date || null,
          },
        },
      });
      setProjects((list) => [project, ...(list ?? [])]);
      setCreating(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="row">
        <div>
          <h1>나의 워크스페이스</h1>
          <p className="muted">{me.brand || `${me.name}님의 브랜드`} · 진행 중인 제품을 한곳에서 확인합니다.</p>
        </div>
        <button className="btn dark" type="button" onClick={() => setCreating(!creating)}>
          {creating ? '닫기' : '+ 새 제품 기획'}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      {creating && (
        <form className="card" onSubmit={createProject}>
          <h2>새 제품 기획</h2>
          <Field label="제품 이름" name="product_name" maxLength={120} required />
          <div className="grid2">
            <SelectField label="판매 국가" name="market_country" options={COUNTRIES} />
            <SelectField label="제품 유형" name="product_type" options={PRODUCTS} />
            <Field label="희망 초도 수량 (개, 선택)" name="quantity" type="number" min="1" />
            <Field label="예상 총예산 (만원, 선택)" name="budget" type="number" min="1" />
            <Field label="목표 용량 (ml, 선택)" name="volume_ml" type="number" min="1" />
            <Field label="출시일 (선택)" name="launch_date" type="date" />
          </div>
          <button className="btn dark" disabled={busy}>{busy ? '저장 중' : '프로젝트 만들기'}</button>
        </form>
      )}

      <section className="card">
        <h2>내 제품 프로젝트 {projects?.length}</h2>
        {!projects && !error && <p className="muted">불러오는 중</p>}
        {projects?.length === 0 && <p className="muted">아직 프로젝트가 없어요. 새 제품 기획으로 시작해 보세요.</p>}
        {projects?.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>프로젝트</th><th>시장</th><th>예산</th><th>희망 초도 수량</th><th>출시일</th><th>조건 버전</th></tr></thead>
              <tbody>
                {projects.map(({ project_id, product_name, condition_version, conditions: c }) => (
                  <tr key={project_id}>
                    <td><strong>{product_name}</strong></td>
                    <td>{COUNTRIES[c.market_country]} · {c.product_type}</td>
                    <td>{number(c.budget, '만원')}</td>
                    <td>{number(c.quantity, '개')}</td>
                    <td>{c.launch_date ?? TO_CHECK}</td>
                    <td>V{condition_version}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
