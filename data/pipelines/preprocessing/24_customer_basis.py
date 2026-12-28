"""첫 고객 가설의 근거표: 나라 × 제품 유형마다 니즈 검색, 리뷰 만족·불만, 피부 타입, 가격대를 한 줄로 모은다 (UI-27, F-13)

  python -X utf8 24_customer_basis.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

08·17·20·21번 결과를 읽는다. 나이·성별·소득은 자료가 없어 넣지 않는다. 고객을 정해 주는 표가 아니라 가설을 쓸 때 볼 근거다.
가격대(price_bands.csv, #62)가 없으면 그 칸은 비운다.
"""
import collections
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write

KINDS = {'toner': '토너', 'serum': '세럼', 'cream': '크림', 'cleanser': '클렌저'}
SKINS = importlib.import_module('21_review_signals').SKINS   # 21번이 만든 '피부_○○' 열과 같은 목록
MIN_SKIN = 5   # 피부 타입을 적은 글이 이보다 적으면 건수만 보여 주고 '많다'고 쓰지 않는다


def top_needs(rows, n=3):
    """{나라: '여드름 71 / 보습 60 / …'}. 값은 니즈마다 나라끼리 견준 지수(0~100)라 한 나라 안의 니즈 순위로 쓰지 않는다
    → 그 니즈에서 15개국 중 몇 번째인지로 바꿔 순위가 높은 것부터. n번째와 순위가 같은 니즈는 모두 적음"""
    by_need = collections.defaultdict(list)
    for r in rows:
        if r['metric'] == 'need_interest' and float(r['value'] or 0) > 0:
            by_need[r['dimension']].append((float(r['value']), r['country_code']))
    out = collections.defaultdict(list)
    for need, vals in by_need.items():
        for v, c in vals:
            out[c].append((1 + sum(x > v for x, _ in vals), need, len(vals)))
    return {c: ' / '.join(f'{need} {total}개국 중 {rank}위' for rank, need, total in sorted(x) if rank <= sorted(x)[:n][-1][0]) for c, x in out.items()}


def need_basis(rows):
    """니즈 검색의 (기간, 출처 번호). 여러 기간이나 출처가 섞이면 멈춘다"""
    found = {(r['period'], r['source_id']) for r in rows if r['metric'] == 'need_interest'}
    require(len(found) == 1, ('니즈 검색의 기간·출처가 하나가 아님', found))
    return found.pop()


def build(countries, needs, topics, signals, prices, need_from=('', '')):
    """need_from = 니즈 검색의 (기간, 출처 번호). 자료가 없는 칸은 기간과 출처도 비운다"""
    topic = {(r['country'], r['product_type']): r for r in topics}
    signal = {(r['country'], r['product_type']): r for r in signals}
    price = {(r['country_code'], r['product_type']): r for r in prices}
    out = []
    for c in countries:
        for kind, ko in KINDS.items():
            t, s, p = topic.get((c, ko), {}), signal.get((c, ko), {}), price.get((c, kind), {})
            skins = [(int(s[f'피부_{k}']), k) for k in SKINS if s and int(s[f'피부_{k}'])]
            n_skin = sum(n for n, _ in skins)
            miss = [w for w, bad in (('리뷰 없음', not t), ('리뷰 적음', t.get('data_status') == '데이터 부족'), ('니즈 검색 없음', c not in needs),
                                     ('피부 타입 적음', bool(t) and n_skin < MIN_SKIN), ('가격 없음', not p.get('price_mid'))) if bad]
            out.append({'country': c, 'product_type': kind, 'need_rank': needs.get(c, ''),
                        'review_texts': t.get('texts', '0'), 'review_products': t.get('products', '0'), 'review_status': t.get('data_status', '없음'),
                        'praise': t.get('top_praise', ''), 'complaint': t.get('top_complaint', ''),
                        'skin_types': ' / '.join(f'{k} {n}건' for n, k in sorted(skins, reverse=True)),
                        'currency': p.get('currency', '') if p.get('price_mid') else '', 'price_low': p.get('price_low', ''), 'price_mid': p.get('price_mid', ''),
                        'price_high': p.get('price_high', ''), 'price_status': p.get('status', '없음'), 'missing': ' · '.join(miss),
                        'review_source': t.get('source', ''), 'review_first_date': t.get('first_date', ''), 'review_last_date': t.get('last_date', ''),
                        'need_period': need_from[0] if c in needs else '', 'need_source_id': need_from[1] if c in needs else '',
                        'price_period': p.get('period', ''), 'price_source_id': p.get('source_id', ''),
                        'review_notice': t.get('notice', '')})
    return out


def main():
    base = paths()['OUT']

    def read(*p):
        return rd(os.path.join(base, *p))

    countries = [r['country_code'] for r in read('countries.csv') if r['is_market_target'] == 'true']
    has_price = os.path.exists(os.path.join(base, 'price_bands.csv'))
    market = read('market_indicators.csv')
    rows = build(countries, top_needs(market), read('리뷰', '주제집계_요약.csv'), read('리뷰', '추가집계_나라별.csv'),
                 read('price_bands.csv') if has_price else [],
                 need_basis(market))
    require(len(rows) == len(countries) * len(KINDS), len(rows))
    write(os.path.join(base, '리뷰', '첫고객_근거표.csv'), rows, list(rows[0]), bom=True)
    print(f"{len(rows)}행 · 빠진 것 없음 {sum(not r['missing'] for r in rows)} · 리뷰 있음 {sum(r['review_status'] != '없음' for r in rows)}"
          f" · 가격 있음 {sum(bool(r['price_mid']) for r in rows)}" + ('' if has_price else ' (price_bands.csv 없음)'))


if __name__ == '__main__':
    main()
