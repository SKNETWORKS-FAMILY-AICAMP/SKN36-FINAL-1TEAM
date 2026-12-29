# market_export.csv 생성 = market_indicators 중 수출 실적 (인계 문서 9장 6번, 5.9절 · 설계 문서 2.4·3.1)
# 원천: 원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv (HS 3304991000, 2023-01~, 14개국)
# 대조: 같은 폴더의 _all.csv(전체 국가 통합본)·연도별 파일 (적재 안 함, 값 대조만)
# 세로형: 1개 원본 행 → export_value(천 달러) + export_weight(톤) 2행. 실적이라 model_version·구간은 NULL
# indicator_id는 BIGSERIAL(DB가 자동 부여)이라 CSV에 넣지 않음
import collections, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, OUT, LOG, today, rd as read, write, update_record, source_id, MI_COLS, CUSTOMS_YEARS, CUSTOMS_PERIOD, EXPORT_HS, CUSTOMS_DIR, TARGET_COUNTRIES, ALL_COUNTRIES, customs_file, customs_year_file, in_years, check_months, require

RAW = os.path.join(BASE, '원본데이터', CUSTOMS_DIR)
SRC_FILE = customs_file(EXPORT_HS, TARGET_COUNTRIES)
EXCLUDED_FILE = 'market_export_제외목록.csv'
SOURCE_ID = source_id(CUSTOMS_DIR)   # 관세청 수출입무역통계


R = read(os.path.join(RAW, SRC_FILE))
C = {r['country_code']: r for r in read(os.path.join(OUT, 'countries.csv'), 'utf-8')}
targets = {k for k, v in C.items() if v['is_market_target'] == 'true'}

# ── 1. 원본 대조: 통합본(_all)·연도별 파일과 값이 같은지 ──
ALL = {(a['기간'], a['국가']): a for a in read(os.path.join(RAW, customs_file(EXPORT_HS, ALL_COUNTRIES)))}
YEAR = {}
years = sorted({r['기간'][:4] for r in R if in_years(r['기간'], CUSTOMS_YEARS)})   # 아직 값이 없는 해는 파일도 없다
for y in years:
    for a in read(os.path.join(RAW, customs_year_file(EXPORT_HS, y))):
        YEAR[(a['기간'], a['국가'])] = a

review, excluded, rows = [], [], []
for r in R:
    iso, p = r['iso3'].strip().upper(), r['기간'].strip()
    why = []
    if iso not in targets: why.append(f'대상 14개국 아님({iso})')
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', p): why.append(f'기간 형식 아님({p})')
    elif not in_years(p, CUSTOMS_YEARS): why.append(f'기간 {CUSTOMS_YEARS[0]}~{CUSTOMS_YEARS[1]} 밖({p})')
    if r['HS코드'].strip() != EXPORT_HS: why.append(f"HS코드 다름({r['HS코드']})")
    a, y = ALL.get((p, r['국가'])), YEAR.get((p, r['국가']))
    if not a or a['수출금액_천달러'] != r['수출금액_천달러'] or a['수출중량_톤'] != r['수출중량_톤']: why.append('통합본(_all)과 값 다름')
    if not y or y['수출 금액'] != r['수출금액_천달러'] or y['수출 중량'] != r['수출중량_톤']: why.append('연도별 파일과 값 다름')
    if why:
        excluded.append({'기간': p, 'iso3': iso, '국가': r['국가'], '사유': ' · '.join(why)}); continue
    for metric, col, unit in (('export_value', '수출금액_천달러', 'usd_k'), ('export_weight', '수출중량_톤', 't')):
        v = r[col].strip()
        if v == '':   # 결측은 0으로 채우지 않음 → value NOT NULL이라 행을 만들지 않고 기록
            excluded.append({'기간': p, 'iso3': iso, '국가': r['국가'], '사유': f'{metric} 값 없음(미확인)'}); continue
        rows.append({'country_code': iso, 'metric': metric, 'dimension': EXPORT_HS, 'keyword': '', 'period': p,
                     'value': f'{float(v):.2f}', 'unit': unit, 'model_version': '', 'lower_value': '', 'upper_value': '',
                     'compare_group': '', 'source_id': SOURCE_ID})

# 아래 검사에서 멈춰도 어느 행을 왜 뺐는지 볼 수 있게 먼저 남긴다. 뺀 행이 없어도 머리글만 써서 지난 실행의 목록이 남지 않게 한다
write(os.path.join(LOG, EXCLUDED_FILE), excluded, ['기간', 'iso3', '국가', '사유'], bom=True)

# ── 2. 설계 제약 검사 ──
key = collections.Counter((r['country_code'], r['metric'], r['period']) for r in rows)
twice = sorted(k for k, n in key.items() if n > 1)
require(not twice, f'ux_market_export 중복: {twice}')
for r in rows:
    require(r['country_code'] in C and float(r['value']) < 10**12 and r['unit'] in ('usd_k', 't'))
# 금액·중량이 모두 있는 달만 센다. 한쪽이라도 비면 빠진 달로 보고 멈춘다
hint = f' · 뺀 행 {len(excluded)}개의 사유는 _기록/{EXCLUDED_FILE}' if excluded else ''
check_months([(c, p) for c, metric, p in key if metric == 'export_value' and (c, 'export_weight', p) in key], targets, CUSTOMS_PERIOD, hint)

# ── 3. 이상값: 전월 대비 10배 이상 변동 → 원본(연도별 파일)과 다시 대조, 같으면 유지하고 검수 목록 ──
months = sorted({r['period'] for r in rows})
val = {(r['country_code'], r['period']): float(r['value']) for r in rows if r['metric'] == 'export_value'}
wt = {(r['country_code'], r['period']): float(r['value']) for r in rows if r['metric'] == 'export_weight'}
# 2026-12-20: 수출금액만 보던 것을 수출중량(export_weight)도 같은 기준으로 봄
for metric, series, unit in (('export_value', val, '천 달러'), ('export_weight', wt, '톤')):
    for c in sorted(targets):
        for a, b in zip(months, months[1:]):
            x, y = series.get((c, a)), series.get((c, b))
            if x and y and (y / x >= 10 or x / y >= 10):
                review.append({'country_code': c, '지표': metric, '단위': unit, '이전 달': a, '이전 값': x, '해당 달': b, '해당 값': y,
                               '해당 달 금액(천 달러)': val.get((c, b)), '해당 달 중량(톤)': wt.get((c, b)), '배율': round(max(y / x, x / y), 1),
                               '원본 대조': '연도별 파일과 같음 → 원본 값 유지', '처리': '사람 검수'})

rows.sort(key=lambda r: (r['country_code'], r['metric'], r['period']))
write(os.path.join(OUT, 'market_export.csv'), rows, MI_COLS)
if review: write(os.path.join(LOG, 'market_export_검수_10배변동.csv'), review, list(review[0]), bom=True)

# ── 4. 8장 기록 ──
update_record('market_indicators(수출 실적)', {
    '테이블': 'market_indicators(수출 실적)',
    '원본 파일': f'원본데이터/관세청/{SRC_FILE} (대조: _all.csv·연도별 {len(years)}개 파일)',
    '원본 행 수': len(R),
    '결과 행 수': f"{len(rows)} (export_value {sum(r['metric']=='export_value' for r in rows)} · export_weight {sum(r['metric']=='export_weight' for r in rows)}, 세로형 1행→2행)",
    '제외 행 수와 사유': f'{len(excluded)}' + (' · ' + '; '.join(collections.Counter(e['사유'] for e in excluded)) if excluded else ''),
    '매칭률': f"국가 코드 {len({r['country_code'] for r in rows})}/14 · 기간 {months[0]}~{months[-1]} ({len(months)}개월) · 원본 대조 {len(R)-len(excluded)}/{len(R)} 일치",
    '결측(미확인) 수': '빠진 국가·월 0',
    '사람 검수 필요 수': f'전월 대비 10배 변동 {len(review)} (원본과 같아 유지)',
    '처리 일시': today,
})
print(f"market_export.csv {len(rows)}행 (원본 {len(R)}행) · 제외 {len(excluded)} · 기간 {months[0]}~{months[-1]} · 빠진 달 0 · 10배 변동 {len(review)}")
