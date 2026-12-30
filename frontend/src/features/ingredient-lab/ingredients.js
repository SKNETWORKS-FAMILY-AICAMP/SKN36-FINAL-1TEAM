// 원료 선반에 놓을 성분. 새 성분 API를 연결하기 전까지 비어 있다.
// 지금 화면이 쓰는 모양(확정된 API 형식이 아님): { id, ingredientId(성분 번호), name, en, roles: [기능], note, flask: 1~10(병 그림) }
export const INGREDIENTS = [];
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
  if (!INGREDIENTS.length) return '성분 자료를 아직 연결하지 않아 답할 수 없어요. 연결한 뒤 이용해 주세요.';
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
