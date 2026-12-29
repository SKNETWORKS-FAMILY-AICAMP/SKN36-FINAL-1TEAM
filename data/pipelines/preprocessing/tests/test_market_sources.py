# 25(클렌저 수출·판매 채널)·29(성분별 시장 반응) 테스트 — 원본 데이터 없이
import importlib
import os
import sys

import pytest
from _common import CUSTOMS_PERIOD, CUSTOMS_YEARS, CheckError, in_years, month_list

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
extra, market = (importlib.import_module(m) for m in ('25_market_extra', '29_ingredient_market'))


ONE_MONTH = ('2025-01', '2025-01')
JAN_TO_MAR = ('2025-01', '2025-03')
NAMES = {'USA': '미국', 'JPN': '일본'}


def customs(period='2025-01', usd='1,200', ton='3.4', iso='USA'):
    raw = {'기간': period, 'iso3': iso, '국가': NAMES[iso], 'HS코드': '3401300000',
           '수출금액_천달러': usd, '수출중량_톤': ton}
    return raw, {'기간': period, '국가': NAMES[iso], '수출 금액': usd, '수출 중량': ton}


def test_cleanser_uses_its_own_metric_names():
    raw, year = customs()
    rows = extra.cleanser([raw], [raw], [year], {'USA'}, 1, ONE_MONTH)
    assert [(r['metric'], r['value'], r['unit']) for r in rows] == [('cleanser_export_usd', '1200.00', 'usd_k'), ('cleanser_export_ton', '3.40', 't')]


def test_cleanser_stops_on_mismatch_blank_duplicate_or_missing_country():
    raw, year = customs()
    blank, blank_year = customs(usd='')
    other_hs = {**raw, 'HS코드': '3304991000'}
    # 다른 이유로 멈춰도 통과하지 않게 메시지까지 본다
    for args, why in (
        (([raw], [raw], [{**year, '수출 금액': '9'}], {'USA'}), '연도별 파일과 다름'),
        (([raw], [], [year], {'USA'}), '통합본·연도별 파일과 다름'),
        (([blank], [blank], [blank_year], {'USA'}), '값이 비었거나'),
        (([raw, raw], [raw], [year], {'USA'}), r"겹친 .*\('USA', '2025-01'\)"),
        (([raw], [raw], [year], {'USA', 'JPN'}), r"일부 국가.*\('JPN', '2025-01'\)"),
        (([other_hs], [raw], [year], {'USA'}), '대상 아님'),
    ):
        with pytest.raises(CheckError, match=why):
            extra.cleanser(*args, 1, ONE_MONTH)


def run_months(keys, period=JAN_TO_MAR):
    pairs = [customs(month, iso=iso) for iso, month in keys]
    raw = [r for r, _ in pairs]
    return extra.cleanser(raw, raw, [y for _, y in pairs], set(NAMES), 1, period)


def test_cleanser_passes_when_every_month_is_there():
    rows = run_months([(c, m) for c in NAMES for m in ('2025-01', '2025-02', '2025-03')])
    assert len(rows) == 12
    assert {r['period'] for r in rows} == {'2025-01', '2025-02', '2025-03'}


@pytest.mark.parametrize('lost', ['2025-01', '2025-02', '2025-03'])
def test_cleanser_reports_month_missing_in_every_country(lost):
    months = [m for m in ('2025-01', '2025-02', '2025-03') if m != lost]
    with pytest.raises(CheckError, match=rf"모든 국가에서 빠진 달: \['{lost}'\]"):
        run_months([(c, m) for c in NAMES for m in months])


def test_cleanser_reports_country_and_month_missing_in_one_country():
    keys = [(c, m) for c in NAMES for m in ('2025-01', '2025-02', '2025-03')]
    keys.remove(('JPN', '2025-02'))
    with pytest.raises(CheckError, match=r"일부 국가.*: \[\('JPN', '2025-02'\)\]"):
        run_months(keys)


def test_cleanser_reports_month_outside_period():
    keys = [(c, m) for c in NAMES for m in ('2025-01', '2025-02', '2025-03', '2025-04')]
    with pytest.raises(CheckError, match=r"밖의 달, CUSTOMS_PERIOD 확인: \['2025-04'\]"):
        run_months(keys)


def test_month_list_crosses_year_and_collected_period_is_in_years():
    assert month_list('2025-11', '2026-02') == ['2025-11', '2025-12', '2026-01', '2026-02']
    assert len(month_list('2023-01', '2026-11')) == 47
    assert all(in_years(month, CUSTOMS_YEARS) for month in CUSTOMS_PERIOD)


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


# 실제 상품 제목이 아니라 지어낸 문장
@pytest.mark.parametrize('title, names', [
    ('Testserum mit Kollagen, EGF und NAD+', {'NAD+', 'EGF', '콜라겐'}),
    ('Crema colágeno + ácido hialurónico + niacinamida', {'콜라겐', '히알루론산', '나이아신아마이드'}),
    ('CICA・レチノール テスト美容液', {'병풀(시카)', '레티놀'}),
    ('เซรั่ม 5% ไนอะซินาไมด์', {'나이아신아마이드'}),
    ('ครีมทดสอบ ขมิ้น และ โสม', {'인삼', '강황'}),
    ('Serum Retinol thực vật', {'바쿠치올'}),
    ('Crème test, acide salicylique', {'살리실릭애씨드'}),
    ('Crema di prova, acido salicilico', {'살리실릭애씨드'}),
    ('Crema de prueba, ácido salicílico', {'살리실릭애씨드'}),
    ('Test serum Salicylic Acid (BHA) 2%', {'살리실릭애씨드'}),
    ('Test toner AHA BHA PHA', {'AHA', 'BHA', 'PHA'}),
    ('Test cream with sodium salicylate', set()),
    ('Cicatrizing cream for Shanghai skin', set()),
])
def test_found_reads_several_languages(title, names):
    assert market.found(title) == names


def test_bha_alone_has_no_single_substance():
    assert market.TERMS['BHA'][1] == ''
    assert market.TERMS['살리실릭애씨드'][1] == 'SALICYLIC ACID'


def product(shop, units, title, country='USA', l3='Serums & Essences'):
    return {'country': country, 'shop_name': shop, 'period_units_sold': str(units), 'title': title, 'l3': l3}


def test_select_drops_other_products_and_merges_same():
    products = [product('A', 10, 'Retinol serum'), product('A', 5, 'Retinol PDRN serum'),
                product('B', 1, 'Retinol toothpaste'), product('C', 1, 'Retinol mask', l3='Face Masks')]
    names = market.read_names(products)
    items = market.select(products, names, drop={'다른 제품': (2,)}, same=((0, 1),))
    assert [(x['shop'], x['units'], x['names']) for x in items] == [('A', 15.0, {'레티놀', 'PDRN'})]
    # 합친 뒤에도 검수 파일에 쓸 제목별 성분은 그대로여야 한다
    assert names == {0: {'레티놀'}, 1: {'레티놀', 'PDRN'}, 2: {'레티놀'}}


@pytest.mark.parametrize('products, top_shop, status', [
    (2, 1, '자료 부족'), (3, 1, '참고(3~4개)'), (4, 2, '참고(3~4개)'), (4, 3, '참고(한 상점 치우침)'),
    (5, 2, '사용 가능'), (5, 3, '참고(한 상점 치우침)'), (6, 3, '사용 가능'),
])
def test_usage_status_boundaries(products, top_shop, status):
    assert market.usage_status(products, top_shop) == status


def test_aggregate_hides_share_when_few_and_marks_one_shop():
    def run(shops):
        items = [{'country': 'USA', 'shop': s, 'units': 10, 'names': {'레티놀'}} for s in shops] + [{'country': 'USA', 'shop': 'Z', 'units': 10, 'names': set()}]
        return market.aggregate(items, {'레티놀': 'ING1'}, '2026-11', 2)[0]
    assert (run('AB')['units_share_pct'], run('AB')['status']) == ('', '자료 부족')
    assert (run('AAB')['status'], run('ABC')['status'], run('ABC')['units_share_pct']) == ('참고(한 상점 치우침)', '참고(3~4개)', '75.00')
    assert run('ABCDE')['status'] == '사용 가능' and not {'title', 'shop', 'units'} & set(run('ABCDE'))
