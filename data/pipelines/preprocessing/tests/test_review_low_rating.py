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
