# 25(클렌저 수출·판매 채널)·29(성분별 시장 반응) 테스트 — 원본 데이터 없이
import importlib
import os
import sys

import pytest
from _common import CheckError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
extra, market = (importlib.import_module(m) for m in ('25_market_extra', '29_ingredient_market'))


def customs(period='2025-01', usd='1,200', ton='3.4'):
    raw = {'기간': period, 'iso3': 'USA', '국가': '미국', 'HS코드': '3401300000', '수출금액_천달러': usd, '수출중량_톤': ton}
    return raw, {'기간': period, '국가': '미국', '수출 금액': usd, '수출 중량': ton}


def test_cleanser_uses_its_own_metric_names():
    raw, year = customs()
    rows = extra.cleanser([raw], [raw], [year], {'USA'}, 1)
    assert [(r['metric'], r['value'], r['unit']) for r in rows] == [('cleanser_export_usd', '1200.00', 'usd_k'), ('cleanser_export_ton', '3.40', 't')]


def test_cleanser_stops_on_mismatch_blank_duplicate_or_missing_country():
    raw, year = customs()
    blank, blank_year = customs(usd='')
    for args in (([raw], [raw], [{**year, '수출 금액': '9'}], {'USA'}), ([raw], [], [year], {'USA'}), ([blank], [blank], [blank_year], {'USA'}),
                 ([raw, raw], [raw], [year], {'USA'}), ([raw], [raw], [year], {'USA', 'JPN'}), ([{**raw, 'HS코드': '3304991000'}], [raw], [year], {'USA'})):
        with pytest.raises(CheckError):
            extra.cleanser(*args, 1)


def rank(video='60'):
    return {'country': 'USA', 'month': '2026-11', 'category_name': 'Skincare', 'channel_gmv_share.video_gmv_share_percent': video,
            'channel_gmv_share.live_gmv_share_percent': '10', 'channel_gmv_share.other_gmv_share_percent': '30',
            'top_10_shops_units_sold_share_percent': '40', 'top_50_products_units_sold_share_percent': '20'}


def test_channel_is_marked_as_unconfirmed_period():
    rows = extra.channel([rank(), {**rank(), 'category_name': 'Makeup'}], {'USA'}, 2)
    assert {r['dimension']: r['value'] for r in rows} == {'영상': '60.00', '라이브': '10.00', '기타': '30.00', '상위 10개 상점': '40.00', '상위 50개 상품': '20.00'}
    assert all('기간 확인 필요' in r['compare_group'] and len(r['compare_group']) <= 50 for r in rows)
    with pytest.raises(CheckError):
        extra.channel([rank('70')], {'USA'}, 2)


@pytest.mark.parametrize('title, names', [
    ('Serum mit NAD+, EGF & Kollagenextrakt', {'NAD+', 'EGF', '콜라겐'}),
    ('Crema colágeno + ácido hialurónico + niacinamida', {'콜라겐', '히알루론산', '나이아신아마이드'}),
    ('CICA×レチノール配合', {'병풀(시카)', '레티놀'}),
    ('เซรั่ม 5% ไนอะซินาไมด์', {'나이아신아마이드'}),
    ('ครีมโสมขมิ้นไข่มุก', {'인삼', '강황'}),
    ('Serum Retinol thực vật', {'바쿠치올'}),
    ('Cicatrizing cream for Shanghai skin', set()),
])
def test_found_reads_several_languages(title, names):
    assert market.found(title) == names


def product(shop, units, title, country='USA', l3='Serums & Essences'):
    return {'country': country, 'shop_name': shop, 'period_units_sold': str(units), 'title': title, 'l3': l3}


def test_select_drops_other_products_and_merges_same():
    items = market.select([product('A', 10, 'Retinol serum'), product('A', 5, 'Retinol serum new'), product('B', 1, 'Retinol toothpaste'),
                           product('C', 1, 'Retinol mask', l3='Face Masks')], drop={'다른 제품': (2,)}, same=((0, 1),))
    assert [(x['shop'], x['units'], x['names']) for x in items] == [('A', 15.0, {'레티놀'})]


def test_aggregate_hides_share_when_few_and_marks_one_shop():
    def run(shops):
        items = [{'country': 'USA', 'shop': s, 'units': 10, 'names': {'레티놀'}} for s in shops] + [{'country': 'USA', 'shop': 'Z', 'units': 10, 'names': set()}]
        return market.aggregate(items, {'레티놀': 'ING1'}, '2026-11', 2)[0]
    assert (run('AB')['units_share_pct'], run('AB')['status']) == ('', '자료 부족')
    assert (run('AAB')['status'], run('ABC')['status'], run('ABC')['units_share_pct']) == ('참고(한 상점 치우침)', '참고(3~4개)', '75.00')
    assert run('ABCDE')['status'] == '사용 가능' and not {'title', 'shop', 'units'} & set(run('ABCDE'))
