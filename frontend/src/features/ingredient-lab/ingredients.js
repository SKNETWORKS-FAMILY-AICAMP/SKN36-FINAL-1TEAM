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
