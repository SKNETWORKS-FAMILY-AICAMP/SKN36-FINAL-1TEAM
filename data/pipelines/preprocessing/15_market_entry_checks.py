# market_entry_checks.csv 생성 = 국가별 진입 확인 항목 (UI-09 '다음에 할 일' 근거, F-14)
# 규칙:
#   ① countries에 있는 15개국만 넣음. 원본의 캐나다·브라질·폴란드는 대상 국가가 아니라 뺌
#   ② 금액 빈칸은 0으로 채우지 않음(빈칸 = 금액 정보 없음 → fee_note를 보여 줌). 원본의 0은 '공개 금액 0'이라 그대로 두고 적용 범위(fee_note)와 함께 보여 줄 것
#   ③ 출처: 한국은 화장품법 시행규칙 문서 행, 그 밖은 기관 안내 묶음 행. 원본 '출처' 칸에서는 주소만 뽑음
#   ④ 확인일은 그 출처의 checked_at. 수수료는 바뀔 수 있으므로 화면에 확인일을 함께 표시
import collections, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, OUT, today, rd, write, update_record, source_id, sources, table_cols, check_len, require

TABLE = 'market_entry_checks'
RAW_ROWS = rd(os.path.join(BASE, '가공데이터_수집단계초안', '비용', 'entry.csv'))
COUNTRIES = {r['country_code'] for r in rd(os.path.join(OUT, 'countries.csv'))}
OUT_OF_SCOPE = {'CAN', 'BRA', 'POL'}
KR_LAW_FILE = '화장품법_시행규칙_시행20261127.xml'
SID_AGENCY = source_id(name='FDA, JETRO, GOV.UK')
SID_KR = source_id(file=KR_LAW_FILE)
CHECKED = {int(s['source_id']): s['checked_at'] for s in sources()}

rows = []
excluded = collections.Counter()
for r in RAW_ROWS:
    code = r['ISO3'].strip()
    if code not in COUNTRIES:
        require(code in OUT_OF_SCOPE, ('대상 국가도 제외 국가도 아님', code))
        excluded[code] += 1
        continue
    urls = re.findall(r'https?://\S+', r['출처'])
    require(len(urls) == 1, ('출처 주소가 하나가 아님', code, r['출처']))
    fee = r['공개금액'].strip()
    require(fee == '' or fee.isdigit(), ('공개금액이 숫자가 아님', code, fee))
    require(not fee or r['통화'].strip(), ('금액은 있는데 통화가 없음', code, fee))
    if code == 'KOR': require(KR_LAW_FILE in r['출처'], ('한국 행 출처가 시행규칙이 아님', r['출처']))
    sid = SID_KR if code == 'KOR' else SID_AGENCY
    rows.append({'country_code': code, 'agency': r['기관'].strip(), 'check_item': r['검토할 항목'].strip(),
                 'currency': r['통화'].strip() if fee else '', 'fee_amount': fee, 'fee_note': r['적용범위'].strip(),
                 'official_url': urls[0], 'source_id': sid, 'checked_at': CHECKED[sid]})
    check_len(TABLE, rows[-1])

n = collections.Counter(r['country_code'] for r in rows)
require(set(n) == COUNTRIES, ('진입 확인 항목이 없는 국가', COUNTRIES - set(n)))
keys = [(r['country_code'], r['check_item']) for r in rows]
require(len(keys) == len(set(keys)), '같은 국가·항목 중복')
write(os.path.join(OUT, f'{TABLE}.csv'), rows, table_cols(TABLE))

no_fee = sum(not r['fee_amount'] for r in rows)
update_record(TABLE, {
    '테이블': TABLE,
    '원본 파일': '가공데이터_수집단계초안/비용/entry.csv',
    '원본 행 수': len(RAW_ROWS),
    '결과 행 수': len(rows),
    '제외 행 수와 사유': f"{sum(excluded.values())} (대상 15개국 밖: {'·'.join(sorted(excluded))})",
    '매칭률': f'국가 {len(n)}/{len(COUNTRIES)}',
    '결측(미확인) 수': f'금액 빈칸 {no_fee} (기관 확인 필요 또는 수수료 없는 절차 · fee_note에 구분)',
    '사람 검수 필요 수': f'{len(rows)} (수수료·절차는 실제 신청 전 공식 안내에서 재확인)',
    '처리 일시': today,
})
print(f'{TABLE}.csv {len(rows)}행 · 국가 {len(n)} · 제외 {sum(excluded.values())} · 금액 빈칸 {no_fee}')
