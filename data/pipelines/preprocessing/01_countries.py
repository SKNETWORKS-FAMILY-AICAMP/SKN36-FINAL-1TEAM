# countries.csv 생성 (14개 시장국 + KOR). 원본 없음(근거 기반 구축) · reg_data_status는 원본데이터/규제표 파일 구성 기준 초안
# 2026-12-22: reg_data_status 앞의 규제 건수는 05_regulations.py가 채움(01만 돌리면 자료 구성 문구만 들어감)
import csv, os
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import OUT, today, update_record, check_len, table_cols


# 2026-12-22: 규제 건수는 여기 적지 않음(05를 고치면 숫자가 어긋났음: ASEAN 2,056 적힘 vs 실제 2,058)
#   → 05_regulations.py가 regulations.csv를 쓴 뒤 관할별 건수(종류별·원문/식약처 보충)를 세어 이 문구 앞에 붙임. 여기는 자료 구성만
STATUS = {
    'KR': '별표1 금지·별표2 제한(보존제·자외선 포함) 원문 + 식약처 국가별 제한 보충(색소 고시 목록 구간). 색소 고시 원문 미수집',
    'EU': '부속서 II~VI 변환(팀 기존표, 묶음 항목은 구성원별 행) + 식약처 국가별 제한 보충',
    'UK': '부속서 II~VI 변환',
    'ASEAN': '부속서 II·III·IV(색소)·VI(보존제)·VII(자외선) 원문 변환 + 식약처 국가별 제한 보충(원문에 없는 성분만)',
    'US': '21 CFR 700 + 21 CFR 73·74 색소(eCFR 2026-12-21, Part 82 레이크 색소는 없음) + OTC M020 자외선(선크림 범위 밖) + 식약처 보충',
    'JP': '별표1~4(고시 제331호, 2024-07-12 현행본) + 영문 기준 중 별표에 없는 성분 + 식약처 보충',
    'MX': '현행본 금지·제한·색소 + 2010 고시 보존제·자외선(2014 개정이 안 바꾼 표, 2014 이후 개정 미확인)',
}
# (ISO3, 한글명, 관할, 시장 분석 대상)
COUNTRIES = [
    ('IDN', '인도네시아', 'ASEAN', True), ('USA', '미국', 'US', True), ('THA', '태국', 'ASEAN', True),
    ('PHL', '필리핀', 'ASEAN', True), ('MYS', '말레이시아', 'ASEAN', True), ('GBR', '영국', 'UK', True),
    ('VNM', '베트남', 'ASEAN', True), ('MEX', '멕시코', 'MX', True), ('SGP', '싱가포르', 'ASEAN', True),
    ('JPN', '일본', 'JP', True), ('DEU', '독일', 'EU', True), ('FRA', '프랑스', 'EU', True),
    ('ITA', '이탈리아', 'EU', True), ('ESP', '스페인', 'EU', True), ('KOR', '한국', 'KR', False),
]

cols = table_cols('countries')
with open(os.path.join(OUT, 'countries.csv'), 'w', encoding='utf-8', newline='') as f:
    w = csv.writer(f); w.writerow(cols)
    for code, ko, jur, tgt in COUNTRIES:
        check_len('countries', dict(zip(cols, (code, ko, jur, STATUS[jur]))))
        w.writerow([code, ko, jur, STATUS[jur], 'true' if tgt else 'false'])

# 8장 기록 (테이블별 1행, 같은 테이블 행은 덮어씀)
update_record('countries', {'테이블': 'countries', '원본 파일': '- (근거 기반 구축 · reg_data_status는 원본데이터/규제표 파일 구성 기준)',
             '원본 행 수': '-', '결과 행 수': len(COUNTRIES), '제외 행 수와 사유': 'BRA 제외(범위 밖)',
             '매칭률': '-', '결측(미확인) 수': 0, '사람 검수 필요 수': '7 (관할별 reg_data_status 문구 확인)',
             '처리 일시': today})
print('countries.csv', len(COUNTRIES), '행')
