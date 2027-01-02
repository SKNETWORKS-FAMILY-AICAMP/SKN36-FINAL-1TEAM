import { useEffect, useState } from 'react';
import { useOutletContext } from 'react-router';

import { api } from '../../shared/api/client';
import { COUNTRIES } from '../../shared/catalog';
import Icon from '../../shared/ui/Icon';
import { groupByRole, overlaps } from './ingredients';

const RULES = [
  ['ban', '사용 금지', '공식 규정에서 사용 금지가 확인된 경우'],
  ['limit', '사용 제한', '허용 농도·용도·제품 유형 등 조건이 있는 경우'],
  ['allowed', '허용 목록 · 조건 확인', '허용 목록에 있지만 조건을 확인해야 함'],
  ['check', '확인 필요', '규제 자료에 조항이 없거나 적용 조건을 확정할 수 없음'],
];
// 서버 판정 값과 배지
const DECISIONS = { prohibited: 'ban', restricted: 'limit', allowed: 'allowed', needs_verification: 'check' };
const Badge = ({ kind }) => <span className={`badge ${kind}`}>{RULES.find(([k]) => k === kind)[1]}</span>;
const Pills = ({ items }) => <div className="pills">{items.map((x) => <span key={x.id}>{x.name}</span>)}</div>;
const Empty = ({ children }) => <p className="empty">{children}</p>;

const RoleRows = ({ groups, note }) => groups.map(([role, items]) => (
  <div key={role} className="role-row"><b>{role}{note && <small> ×{items.length}</small>}</b><div><Pills items={items} />{note && <p>{note}</p>}</div></div>
));

// 조회 실패를 "확인 필요" 판정처럼 보이지 않게 따로 안내한다.
function RegulationTable({ list, country }) {
  const { project } = useOutletContext();
  const [loaded, setLoaded] = useState(null); // { key, data } 또는 { key, error }
  const [attempt, setAttempt] = useState(0);
  const query = new URLSearchParams(list.map((x) => ['ingredient_id', x.ingredientId]));
  const path = `projects/${project.project_id}/regulations/?${query}`;
  const key = `${country} ${path}`;

  useEffect(() => {
    let stale = false; // 성분이나 국가가 바뀐 뒤 늦게 온 답은 버린다
    setLoaded(null);
    api(path)
      .then((data) => {
        if (data.country_code !== country) throw new Error('판매 국가가 바뀌었어요. 화면을 새로고침해 주세요.');
        if (!stale) setLoaded({ key, data });
      })
      .catch((e) => { if (!stale) setLoaded({ key, error: e.message }); });
    return () => { stale = true; };
  }, [key, path, country, attempt]);

  const now = loaded?.key === key ? loaded : null;
  if (now?.error) return <div className="empty" role="alert"><p>{now.error}</p><button className="btn sm" type="button" onClick={() => setAttempt(attempt + 1)}>다시 불러오기</button></div>;
  if (!now) return <Empty>규제 자료를 확인하고 있어요.</Empty>;

  const found = new Map(now.data.items.map((item) => [item.ingredient_id, item]));
  const names = new Map(now.data.sources.map((s) => [s.source_code, s.name]));
  return (
    <div className="table-wrap"><table><thead><tr><th>선택 성분</th><th>판정</th><th>근거와 확인 항목</th></tr></thead>
      <tbody>{list.map((x) => {
        const item = found.get(x.ingredientId);
        return (
          <tr key={x.id}><td><b>{x.name}</b><small>{x.en}</small></td><td><Badge kind={DECISIONS[item.decision]} /></td>
            <td>
              {item.facts.map((f) => <p key={f.fact_id}>{f.value}<small>출처: {f.source_ids.map((id) => names.get(id) ?? id).join(', ')} · 기준일 {f.as_of_date ?? '미확인'}</small></p>)}
              {item.reasons.map((reason) => <p key={reason}>{reason}</p>)}
            </td></tr>
        );
      })}</tbody></table></div>
  );
}

export default function Review({ list, conditions }) {
  const [tab, setTab] = useState('review');
  const [open, setOpen] = useState(true);
  const roles = groupByRole(list);
  const same = overlaps(list);
  const memos = [
    ...(same.length ? [`기능 중복(${same.map(([r]) => r).join(', ')}): 성분별 선정 이유와 원가를 확인하세요.`] : []),
    '함량, 원료 등급, 제형 정보가 없어 효과 및 실제 제조 적합성을 판단할 수 없습니다.',
  ];

  const views = {
    review: ['자동 성분 기획 검토', '현재 실험대의 기획 후보', list.length, list.length ? (
      <>
        <div className="stats">{[[list.length, '담은 성분'], [roles.length, '기능 수'], [same.length, '겹치는 기능']].map(([n, t]) => <div key={t}><b>{n}</b><span>{t}</span></div>)}</div>
        <p className="lead">{conditions.product_type}에 {roles.map(([r]) => r).join(' · ')} 관련 후보를 담은 제품 기획입니다. 실제 효능과 안전성은 별도 검증이 필요합니다.</p>
        <Pills items={list} />
      </>
    ) : <Empty>원료 선반에서 성분을 담으면 현재 조합을 검토해 드려요.</Empty>],
    pros: ['조합 장점', '성분 기능에 근거한 기획 포인트', roles.length, list.length ? <RoleRows groups={roles} /> : <Empty>성분을 담으면 기능별 기획 후보가 정리돼요.</Empty>],
    memo: ['조합 메모', '개발할 때 함께 확인할 내용', list.length ? memos.length : 0, list.length ? <ol className="memo">{memos.map((m) => <li key={m}>{m}</li>)}</ol> : <Empty>원가·제형·함량 관련 메모가 여기에 정리돼요.</Empty>],
    dup: ['중복 및 확인 사항', '기능 중복과 성분 충돌은 별개로 확인해요.', same.length, (
      <>
        {list.length > 0 && (same.length ? <RoleRows groups={same} note="기능이 겹쳐요. 선정 이유와 사용 목적을 확인하세요." /> : <Empty>카탈로그 기능 중복 없음</Empty>)}
        <div className="conflict"><strong>성분 충돌 및 배합 적합성 <Badge kind="check" /></strong>
          <p>{list.length < 2 ? '두 가지 이상 성분을 담으면 성분 간 충돌 확인 항목을 보여드려요.' : '혼합 시 침전, 변색, 점도·안정성 변화는 제조사 배합 시험으로 확인해야 해요.'}</p>
          <p>기능 중복은 성분 충돌과 동일하지 않으며, 미확인은 충돌 없음이라는 뜻이 아니에요.</p></div>
      </>
    )],
    rule: ['규제 판정', '판매 국가별 원료 금지·제한 검토', list.length, (
      <>
        <p><b>{COUNTRIES[conditions.market_country]}</b> · {conditions.product_type}</p>
        {list.length ? <RegulationTable list={list} country={conditions.market_country} /> : <Empty>원료 선반에서 성분을 선택하면 성분별 판정이 표시돼요.</Empty>}
        <p className="hint">공식 규제 자료를 자동으로 정리한 참고 결과예요. 법적 적합성을 확정하지 않으니 최신 원문을 확인해 주세요.</p>
        <div className="rules">{RULES.map(([kind, , text]) => <div key={kind}><Badge kind={kind} />{text}</div>)}</div>
      </>
    )],
  };
  const [title, subtitle, , body] = views[tab];

  return (
    <>
      {open && (
        <section className="review">
          <header><span><i className="mini-folder" />성분 검토</span><small>실험대 {list.length}개 성분</small></header>
          <nav aria-label="검토 항목"><p>검토 항목</p>
            {Object.entries(views).map(([key, [name, , count]]) => (
              <button key={key} type="button" aria-pressed={key === tab} onClick={() => setTab(key)}><i className="mini-folder" />{name}{count > 0 && <small>{count}</small>}</button>
            ))}
          </nav>
          <div className="review-body"><h2>{title}</h2><p className="sub">{subtitle}</p>{body}<p className="hint">기능 분류만 비교한 기획 메모 · 실제 효능, 안전성 및 법적 적합성 판정 아님</p></div>
        </section>
      )}
      <div className="review-fold"><button type="button" aria-label={open ? '성분 검토 접기' : '성분 검토 펼치기'} onClick={() => setOpen(!open)}><Icon name={open ? 'up' : 'down'} size={15} />{!open && '성분 검토 펼치기'}</button></div>
    </>
  );
}
