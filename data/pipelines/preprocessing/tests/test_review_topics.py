"""20_review_topics.py: 주제 집계"""
import importlib

import pytest
from _common import CheckError

rt = importlib.import_module('20_review_topics')


def review(i, product='p1', kind='크림', text='x', day='2025-01-01'):
    return {'review_id': str(i), 'country': 'THA', 'product_type': kind, 'product_id': product, 'text_clean': text, 'review_date': day}


def label(i, praise='', complaint='', not_used='', product='p1', text='x'):
    return {'review_id': str(i), 'product_id': product, 'text_hash': rt.rv.text_hash(text), 'praise': praise, 'complaint': complaint, 'not_used': not_used, 'classifier': 'Claude'}


def test_counts_use_only_classified_reviews():
    rows = [review(1), review(2), review(3, 'p2', '세럼'), review(4)]
    labels = [label(1, '향;보습'), label(2, '', '향'), label(3, '향', product='p2')]
    topics, brief = rt.aggregate(rows, labels)
    scent = next(t for t in topics if t['product_type'] == '전체' and t['topic'] == '향')
    assert (scent['texts'], scent['praise_n'], scent['praise_pct'], scent['praise_products'], scent['complaint_n']) == (3, 2, 66.7, 2, 1)
    whole = next(b for b in brief if b['product_type'] == '전체')
    assert whole['unclassified'] == 1 and whole['data_status'] == '데이터 부족'


def test_period_covers_only_counted_reviews():
    rows = [review(1, day='2024-05-01'), review(2, day='2026-02-03'), review(3, day='2026-12-01')]   # 3번은 분류 전이라 세지 않음
    for r in sum(rt.aggregate(rows, [label(1, '향'), label(2, '향')]), []):
        assert (r['source'], r['first_date'], r['last_date']) == (rt.rv.SOURCE, '2024-05-01', '2026-02-03')


def test_no_counted_review_gives_blank_not_zero():
    topics, brief = rt.aggregate([review(1)], [])
    assert {(r['praise_pct'], r['complaint_pct'], r['top_product_pct'], r['first_date']) for r in topics} == {('', '', '', '')}
    assert brief[0]['top_product_pct'] == '' and rt.pct(0, 10) == 0


def test_delivery_not_ranked_as_product_topic():
    _, brief = rt.aggregate([review(1)], [label(1, rt.DELIVERY, rt.DELIVERY)])
    assert brief[0]['top_praise'] == '' and brief[0]['product_complaint_n'] == 0 and brief[0]['delivery_complaint_n'] == 1


def test_unknown_topic_and_duplicate_rejected():
    with pytest.raises(CheckError):
        rt.check_labels([label(1, '없는 주제')])
    with pytest.raises(CheckError):
        rt.check_labels([label(1), label(1)])


def test_few_mentions_not_ranked_and_flagged_per_side():
    rows = [review(i) for i in range(6)]
    labels = [label(i, '향', '용기' if i == 0 else '') for i in range(6)]
    topics, brief = rt.aggregate(rows, labels)
    assert brief[0]['top_praise'].startswith('향 6건') and brief[0]['top_complaint'] == ''
    box = next(t for t in topics if t['topic'] == '용기')
    scent = next(t for t in topics if t['topic'] == '향')
    assert box['few_complaint'] == 'O' and scent['few_praise'] == '' and scent['few_complaint'] == 'O'


def test_changed_text_needs_new_label():
    ok, stale = rt.current_labels([review(1, text='따갑다'), review(2)], [label(1, '보습'), label(2, '향')])
    assert [r['review_id'] for r in ok] == ['2'] and [r['review_id'] for r in stale] == ['1']


def test_same_review_id_on_two_products_kept_apart():
    rows = [review(1), review(1, 'p2', '세럼')]
    labels, _ = rt.current_labels(rows, [label(1, '향'), label(1, '보습', product='p9')], [review(1, 'p9')])
    _, brief = rt.aggregate(rows, labels)
    whole = next(b for b in brief if b['product_type'] == '전체')
    assert whole['texts'] == 1 and whole['unclassified'] == 1


def test_unclassified_group_still_listed():
    _, brief = rt.aggregate([review(1), review(2, 'p2', '토너')], [label(1, '향')])
    toner = next(b for b in brief if b['product_type'] == '토너')
    assert (toner['texts'], toner['unclassified'], toner['data_status']) == (0, 1, '분류 전') and '미분류 1건' in toner['reason']


def test_ties_at_third_place_all_shown_and_half_rounds_up():
    text = rt.top3([(9, '보습'), (8, '흡수'), (6, '향'), (6, '세정력'), (5, '용기')], 96)
    assert text == '보습 9건(9.4%) / 흡수 8건(8.3%) / 향 6건(6.3%) / 세정력 6건(6.3%)'


def test_skew_notice_for_one_product_or_one_shop():
    def cell(*counts, shop=None):   # 상품마다 글 수. shop이 없으면 상품마다 판매점이 다르다
        return [{'product_id': f'p{i}', 'shop_name': shop or f's{i}'} for i, n in enumerate(counts) for _ in range(n)]
    assert '50.0%가 한 상품' in rt.skew_notice(cell(20, 10, 10))        # 정확히 절반도 표시
    assert rt.skew_notice(cell(1999, 1001, 1000)) == ''                 # 49.975%: 반올림하면 50.0%지만 절반이 아님
    assert '100.0%가 한 판매점' in rt.skew_notice(cell(15, 15, 15, shop='s'))
    assert rt.skew_notice(cell(15, 15, 15)) == ''
    assert rt.skew_notice(cell(29)) == '' and rt.skew_notice([]) == ''  # 데이터 부족
    assert rt.skew_notice([{**r, 'shop_name': ''} for r in cell(15, 15, 15)]) == ''   # 판매점 이름이 빈 글은 한 판매점으로 묶지 않음


def test_skew_notice_names_both_when_shop_share_is_larger():
    def rows(*groups):   # (상품, 판매점, 글 수)
        return [{'product_id': p, 'shop_name': s} for p, s, n in groups for _ in range(n)]
    both = rt.skew_notice(rows(('p1', 'a', 20), ('p2', 'a', 10), ('p3', 'b', 10)))
    assert both == '글의 50.0%가 한 상품에서, 75.0%가 한 판매점에서 나왔습니다. 시장 전체보다 그 상품과 판매점의 평가에 가깝습니다.'
    assert '판매점' not in rt.skew_notice(rows(('p1', 'a', 20), ('p2', 'b', 10), ('p3', 'c', 10)))   # 판매점 글이 모두 그 상품 글


def test_notice_written_to_summary():
    rows = [review(i, product=f'p{max(0, i - 27)}') for i in range(30)]   # p0 28건, p1·p2 1건씩
    _, brief = rt.aggregate(rows, [label(r['review_id'], '향', product=r['product_id']) for r in rows])
    assert {b['product_type']: b['notice'] for b in brief} == dict.fromkeys(('전체', '크림'), rt.skew_notice(rows)) and brief[0]['notice']
