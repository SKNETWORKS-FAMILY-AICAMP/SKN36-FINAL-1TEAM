// 화면설계서의 시연용 원료 목록. 성분 API가 연결되면 지운다.
// ingredientId는 참조 DB(ingredients)의 번호이고, 실험대는 이 번호로 저장한다.
export const INGREDIENTS = [
  { id: 'ha', ingredientId: 'ING21003', name: '히알루론산', en: 'Hyaluronic Acid', roles: ['보습'], note: '수분 유지 관련 원료', flask: 1 },
  { id: 'pan', ingredientId: 'ING16872', name: '판테놀', en: 'Panthenol', roles: ['보습', '진정'], note: '피부 컨디셔닝 관련', flask: 2 },
  { id: 'cent', ingredientId: 'ING06535', name: '병풀추출물', en: 'Centella Asiatica', roles: ['진정'], note: '진정 콘셉트 후보', flask: 7 },
  { id: 'cer', ingredientId: 'ING07923', name: '세라마이드', en: 'Ceramide', roles: ['피부 장벽'], note: '피부 장벽 관리 관련', flask: 3 },
  { id: 'gly', ingredientId: 'ING01331', name: '글리세린', en: 'Glycerin', roles: ['보습'], note: '보습 기능 관련 원료', flask: 5 },
  { id: 'nia', ingredientId: 'ING01623', name: '나이아신아마이드', en: 'Niacinamide', roles: ['피부 컨디셔닝'], note: '피부 컨디셔닝 관련', flask: 4 },
  { id: 'squal', ingredientId: 'ING09380', name: '스쿠알란', en: 'Squalane', roles: ['보습', '장벽'], note: '유연제 콘셉트 후보', flask: 10 },
  { id: 'allant', ingredientId: 'ING11198', name: '알란토인', en: 'Allantoin', roles: ['진정'], note: '피부 컨디셔닝 관련', flask: 9 },
  { id: 'beta', ingredientId: 'ING06328', name: '베타글루칸', en: 'Beta-Glucan', roles: ['보습', '진정'], note: '보습 콘셉트 후보', flask: 8 },
  { id: 'toc', ingredientId: 'ING16207', name: '토코페롤', en: 'Tocopherol', roles: ['항산화'], note: '항산화 관련 원료', flask: 6 },
  { id: 'green', ingredientId: 'ING01885', name: '녹차추출물', en: 'Green Tea Extract', roles: ['항산화', '진정'], note: '피부 컨디셔닝 관련', flask: 2 },
  { id: 'lac', ingredientId: 'ING04262', name: '락틱애씨드', en: 'Lactic Acid', roles: ['각질 관리'], note: '적용 농도 및 pH 검토 필요', flask: 4 },
  { id: 'ala', ingredientId: 'ING11228', name: '알로에베라', en: 'Aloe Vera', roles: ['보습', '진정'], note: '피부 컨디셔닝 관련', flask: 7 },
  { id: 'oat', ingredientId: 'ING01133', name: '귀리추출물', en: 'Oat Extract', roles: ['진정'], note: '피부 컨디셔닝 관련', flask: 10 },
];
export const FILTERS = ['보습', '진정', '장벽', '항산화', '각질'];

export const pick = (ids) => INGREDIENTS.filter((x) => ids.includes(x.id));
export const flaskSrc = (item) => `/static/img/flask-${String(item.flask).padStart(2, '0')}.webp`;
export const namesOf = (list) => list.map((x) => x.name).join(', ');

// [기능, 그 기능을 가진 성분들]
export function groupByRole(list) {
  const roles = [...new Set(list.flatMap((x) => x.roles))];
  return roles.map((role) => [role, list.filter((x) => x.roles.includes(role))]);
}
export const overlaps = (list) => groupByRole(list).filter(([, items]) => items.length > 1);

// 빠른 질문(#)에 대한 규칙 기반 답변
export function quickAnswer(question, list) {
  const caution = '실제 배합 농도, pH, 안전성 및 효능은 제조사 시험과 자료 확인이 필요해요.';
  if (question === '더할 성분 찾기') {
    const have = new Set(list.flatMap((x) => x.roles));
    const next = INGREDIENTS.filter((x) => !x.roles.some((r) => have.has(r))).slice(0, 3);
    return next.length ? `아직 없는 기능의 후보예요: ${next.map((x) => `${x.name}(${x.roles.join(' · ')})`).join(', ')}. ${caution}` : `카탈로그의 모든 기능을 담았어요. ${caution}`;
  }
  if (!list.length) return '실험대가 비어 있어요. 원료 선반에서 성분을 먼저 담아 주세요.';
  const same = overlaps(list).map(([role, items]) => `${role}: ${namesOf(items)}`).join(' / ');
  if (question === '뺄 성분 검토') return same ? `기능이 겹치는 성분이에요. ${same}. 사용감과 원가를 비교해 제거할 후보를 골라 보세요.` : '기능이 겹치는 성분이 없어요.';
  return `현재 선택: ${namesOf(list)}. ${same ? `겹치는 기능은 ${same}.` : '겹치는 기능은 없어요.'} ${caution}`;
}
