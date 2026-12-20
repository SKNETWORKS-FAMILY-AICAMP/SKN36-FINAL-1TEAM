# countries.csv 생성 (14개 시장국 + KOR). 원본 없음(근거 기반 구축) · reg_data_status는 원본데이터/규제표 파일 구성 기준 초안
import csv, datetime, os
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import OUT, LOG, today, update_record, check_len, table_cols


STATUS = {
    # 2026-12-20 사용자 승인(전수검사 낮음 #57~59): 원본 파일 행 수 → regulations에 실제로 들어간 행 수(2026-12-20 기준, 재검증 수정 후 다시 셈)로. 05를 바꾸면 같이 고칠 것
    'KR': 'KR 별표1 금지 1,319·별표2 제한 466(제한 280·보존제 153·자외선 33) + 식약처 국가별 제한 보충 127(금지 1·제한 1·색소 125 — 색소는 식약처 국가별 규제의 색소 고시 목록 구간). 색소 고시 원문 미수집',
    'EU': 'EU 부속서 II~VI 변환(팀 기존표, 묶음 항목은 구성원별 행) 2,626(금지 1,868·제한 507·색소 157·보존제 61·자외선 33) + 식약처 국가별 제한 보충 300(금지 250·제한 49·색소 1)',
    'UK': 'UK 부속서 II~VI 변환',
    'ASEAN': 'ASEAN 부속서 II·III 원문 변환(금지 [1]·[2] 묶음 32항목은 물질별 행) 2,056(금지 1,827·제한 229), 부속서 IV~VII(색소·보존제·자외선) 원문 미변환 + 식약처 국가별 제한 보충 384(색소 156·금지 6·제한 222 — 색소는 이 보충분만 있음)',
    # 2026-12-18 사용자 승인(전수검사 중간 #16·#17): regulations에 실제로 들어간 구성으로 문구 수정
    'US': '21 CFR 700 금지 7·제한 2 + OTC M020 자외선 17(선크림 범위 밖) + 식약처 국가별 제한(미국: 금지 9·제한 63·색소 3). 21 CFR 73·74 색소 첨가물 목록 미적재',
    'JP': '별표1~4(팀 기존표, 2016-06 개정 반영본) 128 + 영문 기준 중 별표에 없는 1 + 식약처 국가별 제한(일본 125). 현행 고시 제331호와 대조 필요',
    'MX': '현행본(vigente) 금지·제한·색소 변환. 보존제·자외선 필터 현행본 없음(2010년판만 있음)',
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
