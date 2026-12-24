# market_extra.csv 생성 = market_indicators에 더하는 지표 2종 (이슈 #69): 클렌저 수출 실적, TikTok Shop 판매 채널
#   ① 클렌저 수출: 관세청 HS 3401300000. export_value(HS 3304991000)와 지표 이름을 나눈다.
#      조회 API·v_export_actual·수출 예측이 HS 코드를 구분하지 않아, 같은 이름을 쓰면 한 달에 두 값이 되어 섞인다
#      '피부세척용' 전체라 몸을 씻는 제품도 들어 있다(얼굴 클렌저만의 수출액이 아님)
#   ② 판매 채널: 스킨케어 매출의 영상·라이브·기타 비중, 상위 상점·상품의 판매량 비중 (가공 지표만)
#      2026-11 월간으로 받았지만 상위 50개 상품의 판매량이 같은 달 상품 파일과 4~13배 달라 '기간 확인 필요'로 표시한다
#      전년 대비 칸은 나라마다 -40~-90%로 나와 쓰지 않는다
import os
import re
from collections import Counter

from _common import (
    MI_COLS,
    check_len,
    in_years,
    paths,
    rd,
    require,
    source_id,
    today,
    update_record,
    write,
)

HS = '3401300000'
# 관세청 자료를 받은 기간(양 끝 달 포함). 새 달을 받으면 끝 달을 고친다.
# 입력에서 구하면 한 달이 모든 나라에서 빠져도 알 수 없어 따로 적는다
PERIOD = ('2023-01', '2026-11')
CUSTOMS = f'customs_{HS}_2023-2026_14countries.csv'
RANK = 'fastmoss_2026-11_beauty_l2_ranking.csv'
CHANNEL_GROUP = 'FastMoss 스킨케어 매출 비중(기간 확인 필요)'
TOP_GROUP = 'FastMoss 스킨케어 판매량 비중(기간 확인 필요)'
SHARE_SUM_TOLERANCE = 0.1  # 원본 비중이 소수 둘째 자리라 세 채널의 합이 100에서 조금 어긋난다
CHANNELS = {'영상': 'video', '라이브': 'live', '기타': 'other'}
TOPS = {'상위 10개 상점': 'top_10_shops_units_sold_share_percent', '상위 50개 상품': 'top_50_products_units_sold_share_percent'}


def row(**kw):
    return {**dict.fromkeys(MI_COLS, ''), **kw}


def month_list(first, last):
    """첫 달부터 끝 달까지(양 끝 포함) 'YYYY-MM' 목록"""
    start, end = (int(v[:4]) * 12 + int(v[5:]) - 1 for v in (first, last))
    return [f'{n // 12}-{n % 12 + 1:02d}' for n in range(start, end + 1)]


def check_months(raw, targets, period):
    """수집 대상 기간의 모든 달이 나라마다 한 번씩 있는지. 아니면 어느 달·나라인지 알리고 멈춘다"""
    want = month_list(*period)
    count = Counter((r['iso3'], r['기간']) for r in raw)
    months = {m for _, m in count}
    lost = [m for m in want if m not in months]
    require(not lost, f'모든 국가에서 빠진 달: {lost}')
    outside = sorted(months - set(want))
    require(not outside, f'수집 대상 기간({period[0]}~{period[1]}) 밖의 달, PERIOD 확인: {outside}')
    gaps = [(c, m) for c in sorted(targets) for m in want if (c, m) not in count]
    require(not gaps, f'일부 국가에서 빠진 (국가, 월): {gaps}')
    twice = sorted(k for k, n in count.items() if n > 1)
    require(not twice, f'겹친 (국가, 월): {twice}')


def cleanser(raw, total, yearly, targets, sid, period):
    """관세청 행 → 금액·중량 2행. 통합본·연도별 파일과 값이 다르거나, 대상 기간의 나라·월이 비거나 겹치면 멈춘다"""
    whole = {(r['기간'], r['국가']): (r['수출금액_천달러'], r['수출중량_톤']) for r in total}
    by_year = {(r['기간'], r['국가']): (r['수출 금액'], r['수출 중량']) for r in yearly}
    out = []
    for r in raw:
        key, val = (r['기간'], r['국가']), (r['수출금액_천달러'].strip(), r['수출중량_톤'].strip())
        require(r['HS코드'] == HS and r['iso3'] in targets and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', r['기간']) and in_years(r['기간']), ('대상 아님', r))
        require(all(val) and whole.get(key) == val and by_year.get(key) == val, ('값이 비었거나 통합본·연도별 파일과 다름', r))
        for metric, v, unit in (('cleanser_export_usd', val[0], 'usd_k'), ('cleanser_export_ton', val[1], 't')):
            out.append(row(country_code=r['iso3'], metric=metric, dimension=HS, period=r['기간'], value=f"{float(v.replace(',', '')):.2f}", unit=unit, source_id=sid))
    check_months(raw, targets, period)
    return out


def channel(ranking, targets, sid):
    """스킨케어 행 → 나라마다 채널 3행 + 상위 집중도 2행"""
    skin = [r for r in ranking if r['category_name'] == 'Skincare']
    require(sorted(r['country'] for r in skin) == sorted(targets), '나라마다 스킨케어 1행이어야 함')
    out = []
    for r in skin:
        share = {k: float(r[f'channel_gmv_share.{c}_gmv_share_percent']) for k, c in CHANNELS.items()}
        require(abs(sum(share.values()) - 100) < SHARE_SUM_TOLERANCE, ('채널 비중 합이 100이 아님', r['country'], share))
        tops = {k: float(r[c]) for k, c in TOPS.items()}
        for metric, group, vals in (('channel_share', CHANNEL_GROUP, share), ('top_seller_share', TOP_GROUP, tops)):
            for k, v in vals.items():
                require(0 <= v <= 100, ('비중이 0~100 밖', r['country'], k, v))
                out.append(row(country_code=r['country'], metric=metric, dimension=k, period=r['month'], value=f'{v:.2f}', unit='%', compare_group=group, source_id=sid))
    return out


def main():
    RAW, OUT = paths()['RAW'], paths()['OUT']
    customs, fast = os.path.join(RAW, '관세청'), os.path.join(RAW, 'fastmoss_tiktok')
    targets = {c['country_code'] for c in rd(os.path.join(OUT, 'countries.csv')) if c['is_market_target'] == 'true'}
    raw = rd(os.path.join(customs, CUSTOMS))
    yearly = [r for y in sorted({r['기간'][:4] for r in raw}) for r in rd(os.path.join(customs, f'customs_{HS}_{y}.csv'))]
    total = rd(os.path.join(customs, f'customs_{HS}_2023-2026_all.csv'))
    a = cleanser(raw, total, yearly, targets, source_id('관세청'), PERIOD)
    b = channel(rd(os.path.join(fast, RANK)), targets, source_id('FastMoss'))
    rows = sorted(a + b, key=lambda r: (r['metric'], r['country_code'], r['dimension'], r['period']))
    for r in rows:
        check_len('market_indicators', r)
    write(os.path.join(OUT, 'market_extra.csv'), rows, MI_COLS)
    first, last = PERIOD   # cleanser()가 입력과 같은지 이미 확인함
    countries = len({r['iso3'] for r in raw})
    update_record('market_indicators(클렌저 수출·판매 채널)', {
        '테이블': 'market_indicators(클렌저 수출·판매 채널)', '원본 파일': f'원본데이터/관세청/{CUSTOMS} · fastmoss_tiktok/{RANK}(스킨케어 {len(targets)}행)',
        '원본 행 수': len(raw) + len(targets), '결과 행 수': f'{len(rows)} (클렌저 수출 {len(a)} · 판매 채널 {len(b)})', '제외 행 수와 사유': '0',
        '매칭률': f'국가 {countries}/{len(targets)} · {first}~{last} · 통합본·연도별 파일과 {len(raw)}/{len(raw)} 일치',
        '결측(미확인) 수': '0', '사람 검수 필요 수': f'{len(b)} (판매 채널 자료의 기간 확인)', '처리 일시': today})
    print(f'market_extra.csv {len(rows)}행 (클렌저 수출 {len(a)} · 판매 채널 {len(b)}) · {first}~{last}')


if __name__ == '__main__':
    main()
