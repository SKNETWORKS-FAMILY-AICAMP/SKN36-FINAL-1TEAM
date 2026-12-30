export const AXES = ['판매', '검색 관심', '리뷰 평점', '재고 여유', '마케팅 반응', '가격 경쟁력'];
export const TARGET = [];

// 상황별 판매 신호. 자료를 연결하기 전까지 비어 있다. TARGET은 AXES 순서의 목표 점수 6개다.
// 지금 화면이 쓰는 모양(확정된 API 형식이 아님): { label, kpis, actual(8주), forecast(10주), event, radar(6개), insight }
export const SCENARIOS = {};
