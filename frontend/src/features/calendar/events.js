// 화면의 국가·플랫폼 선택지. 행사 자료가 아니다.
export const PLATFORMS = {
  US: ['Amazon', 'TikTok Shop', '공통'],
  JP: ['Qoo10', 'Rakuten', '공통'],
  KR: ['올리브영', '네이버 스마트스토어', '공통'],
};
export const STATUS = { confirmed: '공식 확인 이력', season: '시즌 기준', plan: '예상 / 기획' };

export const dateKey = (year, month, day) => {
  const d = new Date(year, month, day);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

// 그 해의 행사 목록. 새 행사 API를 연결하기 전까지 비어 있다.
// 지금 화면이 쓰는 모양(확정된 API 형식이 아님): { country, platform, title, start, end, status, note, url } (날짜는 YYYY-MM-DD)
export const EVENTS = [];
export const eventsOf = (year) => EVENTS.filter((e) => e.start <= `${year}-12-31` && e.end >= `${year}-01-01`);
