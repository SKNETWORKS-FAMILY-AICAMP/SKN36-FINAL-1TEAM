"""21_review_signals.py: 전체 느낌·잘 맞음·재구매·피부 타입 집계"""
import importlib

import pytest
from _common import CheckError

rs = importlib.import_module('21_review_signals')


def review(i, product='p1'):
    return {'review_id': str(i), 'product_id': product, 'country': 'IDN', 'product_type': '세럼', 'text_clean': 'x'}


def signal(i, overall='만족', fit='', repurchase='', skin=''):
    return {'review_id': str(i), 'product_id': 'p1', 'overall': overall, 'fit': fit, 'repurchase': repurchase, 'skin_type': skin}


def test_unknown_feeling_not_in_denominator():
    row = rs.by_country([review(i) for i in range(5)], [signal(0, fit='맞음'), signal(1, '불만'), signal(2, '알 수 없음'), signal(3)])[0]
    assert (row['texts'], row['느낌을 아는 글'], row['만족 비율(%)'], row['unclassified'], row['잘맞음_맞음']) == (4, 3, 66.7, 1, 1)


def test_topics_by_repurchase_and_skin():
    topic = [{'review_id': str(i), 'product_id': 'p1', 'praise': p, 'complaint': ''} for i, p in enumerate(['보습', '향', '보습'])]
    rows = rs.by_group([review(i) for i in range(3)], [signal(0, repurchase='했음', skin='건성;민감성'), signal(1, repurchase='했음'), signal(2)], topic)
    pick = {(r['group'], r['value']): r for r in rows if r['topic'] == '보습' and r['product_type'] == '전체'}
    assert (pick['재구매', '했음']['texts'], pick['재구매', '했음']['praise_n']) == (2, 1)
    assert pick['피부 타입', '건성']['praise_n'] == pick['피부 타입', '민감성']['praise_n'] == 1
    assert pick['비교: 모든 글', '전체']['praise_n'] == 2


def test_unknown_value_rejected():
    for bad in (signal(1, '좋음'), signal(1, skin='아무 피부')):
        with pytest.raises(CheckError):
            rs.check_signals([bad])
