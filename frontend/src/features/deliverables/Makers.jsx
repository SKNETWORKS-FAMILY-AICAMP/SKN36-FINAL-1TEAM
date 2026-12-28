import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { COUNTRIES } from '../../shared/catalog';
import NeedProject from '../../shared/ui/NeedProject';
import { TYPES } from '../reports/brief';

// 화면설계서의 가상 업체. 제조사 API가 연결되면 지운다.
const MAKERS = [
  { name: 'LAB OEM A', moq: 500, products: '세럼 · 앰플' },
  { name: 'STUDIO ODM B', moq: 300, products: '확인 필요' },
  { name: 'BEAUTY FACTORY C', moq: 1000, products: '확인 필요' },
];

export default function Makers() {
  const { project, draft, notify } = useOutletContext();
  const [docId, setDocId] = useState('');
  if (!project) return <NeedProject />;

  const { market_country, product_type, quantity } = project.conditions;
  const doc = draft.docs.find((d) => d.id === docId);
  const country = COUNTRIES[doc?.brief.country ?? market_country];
  const type = doc?.brief.rows['제품 유형'] ?? product_type;
  const amount = doc?.brief.rows['희망 수량'] ?? (quantity == null ? '확인 필요' : `${quantity.toLocaleString()}개`);
  const wanted = Number(amount.replace(/\D/g, '')) || null;

  async function copy(maker) {
    const text = `안녕하세요, ${maker.name} 담당자님.\n${project.product_name} 제조를 문의드립니다.\n- 판매 국가: ${country}\n- 제품 유형: ${type}\n- 희망 수량: ${amount}\n최소 주문 수량, 단가, 납기와 CGMP 인증 여부를 안내 부탁드립니다.`;
    try {
      await navigator.clipboard.writeText(text);
      notify('문의 내용을 복사했어요.');
    } catch {
      notify('이 브라우저에서는 복사할 수 없어요.');
    }
  }

  const badge = (moq) => (wanted == null ? <span className="badge check">확인 필요</span> : wanted >= moq ? <span className="badge allowed">MOQ 충족</span> : <span className="badge ban">MOQ 미충족</span>);

  return (
    <section className="makers">
      <div className="row"><h2>맞춤 제조사 추천</h2><span className="tag pink">데이터 미연동</span></div>
      <div className="field"><label htmlFor="maker-doc">제조사 추천 기준 문서</label><select id="maker-doc" value={docId} onChange={(e) => setDocId(e.target.value)}><option value="">현재 작업본</option>{draft.docs.filter((d) => d.type === 'product').map((d) => <option key={d.id} value={d.id}>{TYPES[d.type]} V{d.version}</option>)}</select></div>
      <div className="brief-row"><div><span className="label rose">MATCHING BRIEF / 현재 기준</span><strong>{project.product_name}</strong></div><span>{country} · {type} · 희망 {amount}</span></div>
      <p>업체별 데이터 미연동 · 아래 3개 가상 업체는 카드 구성 예시입니다.</p>
      {MAKERS.map((m) => (
        <article key={m.name} className="maker">
          <div><span className="label">가상 업체 · UI 예시</span><h3>{m.name}</h3><small>실제 업체 정보가 아닙니다.</small></div>
          <dl>
            <div><dt>최소 주문 수량 (MOQ)</dt><dd>최소 주문 {m.moq.toLocaleString()}개부터</dd></div>
            <div><dt>MOQ 충족 여부</dt><dd>{badge(m.moq)}</dd></div>
            <div><dt>제조업 등록</dt><dd><span className="badge check">등록 확인 필요</span></dd></div>
            <div><dt>CGMP</dt><dd><span className="badge check">CGMP 확인 필요</span></dd></div>
            <div><dt>제조 제품 유형</dt><dd>{m.products}</dd></div>
            <div><dt>단가 · 납기</dt><dd>직접 문의</dd></div>
          </dl>
          <div className="maker-btns"><button className="btn sm" type="button" disabled>공식 문의 페이지 열기 ↗</button><small>공식 문의 URL 확인 필요</small><button className="btn sm" type="button" onClick={() => copy(m)}>문의 내용 복사</button></div>
        </article>
      ))}
      <p className="hint">MOQ와 등록·CGMP 정보는 변경될 수 있어요. 공식 문의 페이지에서 확인 후 문의하세요.</p>
    </section>
  );
}
