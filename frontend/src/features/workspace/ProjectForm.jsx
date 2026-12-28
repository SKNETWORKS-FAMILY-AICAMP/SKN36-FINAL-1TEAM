import { useState } from 'react';
import { useNavigate, useOutletContext } from 'react-router';

import { api } from '../../shared/api/client';
import { COUNTRIES, PRODUCTS } from '../../shared/catalog';
import { Field, SelectField } from '../../shared/ui/Field';
import Modal from '../../shared/ui/Modal';

const optionalNumber = (value) => (value ? Number(value) : null);

// project가 있으면 개발 조건 수정, 없으면 새 제품 기획
export default function ProjectForm({ project, onClose }) {
  const { projects, setProjects, selectProject, notify } = useOutletContext();
  const [budget, setBudget] = useState(project ? project.conditions.budget ?? '' : 1000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const c = project?.conditions ?? {};

  async function submit(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    const conditions = {
      market_country: form.market_country,
      product_type: form.product_type,
      quantity: optionalNumber(form.quantity),
      budget: optionalNumber(form.budget),
      volume_ml: optionalNumber(form.volume_ml),
      launch_date: form.launch_date || null,
    };
    setBusy(true);
    setError('');
    try {
      if (project) {
        const path = `projects/${project.project_id}/`;
        await api(`${path}conditions/`, { method: 'PUT', body: { condition_version: project.condition_version, conditions } });
        const saved = await api(path);
        setProjects(projects.map((p) => (p.project_id === saved.project_id ? saved : p)));
        notify(`개발 조건을 V${saved.condition_version}로 저장했어요.`);
        onClose();
      } else {
        const created = await api('projects/', { method: 'POST', body: { product_name: form.product_name, conditions } });
        setProjects([created, ...projects]);
        selectProject(created.project_id);
        navigate('/lab');
      }
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <Modal eyebrow={project ? 'EDIT PLAN' : 'NEW PROJECT'} title={project ? '개발 조건 수정' : '새 제품 기획'} onClose={onClose}>
      <p className="intro">{project ? '저장하면 새 버전이 만들어지고 이전 조건도 남아요.' : '만들고 싶은 제품과 초기 개발 조건을 설정해 주세요.'}</p>
      <form onSubmit={submit}>
        {!project && <Field label="제품명" name="product_name" maxLength={100} placeholder="예: Daily Repair Serum" required />}
        <SelectField label="판매 국가" name="market_country" options={COUNTRIES} empty="판매 국가 선택" defaultValue={c.market_country ?? ''} required />
        <SelectField label="제품 유형" name="product_type" options={PRODUCTS} empty="제품 유형 선택" defaultValue={c.product_type ?? ''} required />
        <div className="divider"><span className="label rose">DEVELOPMENT PLAN</span><small>나중에 수정 가능</small></div>
        <div className="grid2">
          <Field label="희망 초도 생산 수량 (개)" name="quantity" type="number" min="1" defaultValue={project ? c.quantity ?? '' : 500} />
          <Field label="예상 총예산 (만원)" name="budget" type="number" min="1" value={budget} onChange={(e) => setBudget(e.target.value)}
            hint={budget ? `${Number(budget).toLocaleString()}만원 = ${(budget * 10000).toLocaleString()}원` : '미정'} />
          <Field label="목표 용량 (ml) · 선택" name="volume_ml" type="number" min="1" defaultValue={c.volume_ml ?? ''} />
          <Field label="예상 출시일" name="launch_date" type="date" defaultValue={c.launch_date ?? ''} />
        </div>
        <p className="hint">개발 조건은 선택 항목이에요. 희망 초도 생산 수량은 제조사의 실제 MOQ와 다를 수 있습니다.</p>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="btn dark wide" disabled={busy}>{busy ? '저장 중' : project ? '조건 저장' : '기획 시작 →'}</button>
      </form>
    </Modal>
  );
}
