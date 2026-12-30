import { useState } from 'react';
import { useOutletContext } from 'react-router';

import { COUNTRIES } from '../../shared/catalog';
import NeedProject from '../../shared/ui/NeedProject';
import { TYPES } from '../reports/brief';

// 제조사 후보. 새 제조사 API를 연결하기 전까지 비어 있다.
// 지금 화면이 쓰는 모양(확정된 API 형식이 아님): { name, moq, products }
const MAKERS = [];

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
      {!MAKERS.length && <p className="empty">제조사 자료 연동 준비 중이에요. 연결하면 조건에 맞는 후보를 보여 드려요.</p>}
      {MAKERS.map((m) => (
        <article key={m.name} className="maker">
          <div><span className="label">제조사 후보</span><h3>{m.name}</h3></div>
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
