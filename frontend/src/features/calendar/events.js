// 화면설계서의 시연용 일정. 캘린더 API가 연결되면 지운다.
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

export function eventsOf(year) {
  const thanksgiving = 1 + ((4 - new Date(year, 10, 1).getDay() + 7) % 7) + 21;
  const events = [];
  const add = (country, platform, title, start, end, status, note, url) => {
    const full = (day) => (day.length === 5 ? `${year}-${day}` : day);
    events.push({ country, platform, title, start: full(start), end: full(end), status, note, url });
  };

  add('US', '공통', 'Black Friday', dateKey(year, 10, thanksgiving + 1), dateKey(year, 10, thanksgiving + 1), 'season', '할인율과 재고, 랜딩 페이지 준비를 검토하세요. 실제 판매 기간은 업체별로 다릅니다.');
  add('US', '공통', 'Cyber Monday', dateKey(year, 10, thanksgiving + 4), dateKey(year, 10, thanksgiving + 4), 'season', '광고 소재 및 배송 조건을 점검하세요.');
  for (const country of Object.keys(PLATFORMS)) {
    add(country, '공통', 'Holiday / 연말 시즌', '12-24', '12-25', 'season', '선물 세트 및 연말 기획전 검토. 실제 할인 기간은 판매 채널별로 확인하세요.');
    add(country, '공통', '밸런타인데이', '02-14', '02-14', 'season', '선물 및 세트 상품 캠페인 아이디어.');
  }
  add('JP', '공통', '골든위크 기획 시즌', '04-29', '05-05', 'season', '여행·휴대용 상품 기획 검토. 실제 공휴일과 세일 기간은 별도 확인.');
  add('JP', '공통', '신년 기획 시즌', '01-01', '01-03', 'season', '신년 세트와 후쿠부쿠로 기획 검토.');
  add('KR', '공통', '가정의 달', '05-01', '05-08', 'season', '선물용 스킨케어 제품 및 패키지 기획.');
  if (year === 2026) {
    add('US', 'Amazon', 'Prime Day', '06-23', '06-26', 'confirmed', 'Amazon 공식 발표 기준 4일 행사.', 'https://www.aboutamazon.com/news/retail/amazon-prime-day-june-2026');
    add('JP', 'Qoo10', '메가와리 (メガ割)', '11-20', '12-02', 'confirmed', 'Qoo10 Japan 공식 메가와리 행사 기간.', 'https://note.com/qoo10official/n/n313c69afe86f?hl=en');
    add('KR', '올리브영', 'O.Y SALE', '11-29', '12-05', 'confirmed', '올리브영 공식 뉴스룸 발표 기준.', 'https://corp.oliveyoung.com/en/newsroom/press/388');
  } else {
    add('US', 'Amazon', 'Prime Day 준비 예시', '07-01', '07-07', 'plan', '임의의 준비 기간입니다. 공식 행사일 미확인.');
    for (const month of ['03', '06', '09', '12']) {
      add('JP', 'Qoo10', '메가와리 준비 예시', `${month}-01`, `${month}-07`, 'plan', '임의의 준비 기간입니다. 공식 판매자 공지 확인 필요.');
      add('KR', '올리브영', 'O.Y SALE 준비 예시', `${month}-01`, `${month}-07`, 'plan', '분기별 세일 대비 기획용 기간. 공식 개최일 아님.');
    }
  }
  add('US', 'TikTok Shop', '연말 라이브 캠페인 준비', '12-10', '12-16', 'plan', '팀이 정한 예시 기간. 플랫폼 공식 행사일 아님.');
  add('JP', 'Rakuten', '슈퍼 SALE 대비 예시', '12-01', '12-07', 'plan', '임의의 캠페인 준비 기간. 실제 행사는 공식 확인 필요.');
  add('KR', '네이버 스마트스토어', '연말 기획전 준비 예시', '12-12', '12-18', 'plan', '임의의 자체 기획 기간. 네이버 공식 세일 일정 아님.');
  return events.sort((a, b) => a.start.localeCompare(b.start));
}
