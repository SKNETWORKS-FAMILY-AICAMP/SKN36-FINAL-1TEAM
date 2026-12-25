"""23_review_low_rating.py: 낮은 별점만 골라 받은 글은 따로 세고 비율을 비운다"""
import importlib

import pytest
from _common import CheckError

low = importlib.import_module('23_review_low_rating')


def row(i, rating='1', complaint='향'):
    return {'review_id': i, 'product_id': 'p', 'country': 'GBR', 'product_type': '크림', 'rating': rating, 'review_date': '2026-01-01',
            'complaint': complaint, 'text_clean': i, 'text_hash': low.rt.rv.text_hash(i)}


def test_marked_without_percentage_and_known_reviews_skipped():
    out = low.aggregate_low_only([row(str(i)) for i in range(12)], {('0', 'p')})
    assert [(r['collected_as'], r['low_n'], r['low_pct'], r['data_status']) for r in out] == [('낮은 별점만 모은 글', 11, '', '건수만')]


def test_high_rating_rejected():
    with pytest.raises(CheckError):
        low.aggregate_low_only([row('a', rating='4')], set())


def test_product_rules_of_18_applied():
    """18번에서 뺀 상품은 세지 않고, 유형을 바로잡은 상품은 바로잡은 유형으로 센다"""
    excluded, (fixed, kind) = next(iter(low.rt.rv.EXCLUDED_PRODUCTS)), next(iter(low.rt.rv.TYPE_FIXES.items()))
    out = low.aggregate_low_only([{**row('a'), 'product_id': excluded}, {**row('b'), 'product_id': fixed}], set())
    assert row('b')['product_type'] != kind and [(r['product_type'], r['low_n']) for r in out] == [(kind, 1)]


def test_reviews_outside_period_not_counted():
    """18번과 같은 분석 기간을 쓴다. 시작일과 종료일은 넣고 그 밖은 뺀다"""
    days = (low.rt.rv.START, low.rt.rv.END, '2023-12-31', '2026-12-23')
    out = low.aggregate_low_only([{**row(d), 'review_date': d} for d in days], set())
    assert [(r['low_n'], r['first_date'], r['last_date']) for r in out] == [(2, low.rt.rv.START, low.rt.rv.END)]


def test_main_keeps_normal_counts_and_adds_marked_rows(tmp_path, monkeypatch):
    """따로 받은 글이 있어도 일반 리뷰 행은 그대로이고 구분한 행만 뒤에 붙는다"""
    folder = tmp_path / '리뷰'
    folder.mkdir()
    normal = [{**row(str(i), rating='1' if i < 10 else '5'), 'text_status': '분석 가능', 'praise': ''} for i in range(20)]
    for name, rows in (('reviews_clean.csv', normal), ('reviews_excluded.csv', []), ('리뷰주제_분류.csv', normal)):
        low.write(str(folder / name), rows, list(normal[0]))
    monkeypatch.setattr(low, 'paths', lambda: {'OUT': str(tmp_path)})
    low.main()
    before = low.rd(str(folder / '낮은별점_불만주제.csv'))
    extra = [normal[0], row('x'), row('y')]   # 첫 줄은 일반 리뷰에 이미 있는 글
    low.write(str(folder / '낮은별점_따로받은글.csv'), extra, list(row('x')), extrasaction='ignore')
    low.main()
    after = low.rd(str(folder / '낮은별점_불만주제.csv'))
    assert before == after[:len(before)] and {r['collected_as'] for r in before} == {low.NORMAL}
    assert [(r['collected_as'], r['low_n'], r['low_pct']) for r in after[len(before):]] == [(low.LOW_ONLY, '2', '')]
