# 22(비슷한 성분)·23(낮은 별점)·24(첫 고객 근거) 테스트와 손으로 적은 표 3개의 형식 검사 — 원본 데이터 없이
import csv
import importlib
import os
import re
import sys

import pytest
from _common import CheckError

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
related, low, basis = (importlib.import_module(m) for m in ('22_related_ingredients', '23_review_low_rating', '24_customer_basis'))


def table(name):
    with open(os.path.join(HERE, name), encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def ing(i, inci, effect='', basis=''):
    return {'ingredient_id': i, 'inci_name': inci, 'effect_codes': effect, 'effect_basis': basis}


def test_related_links_only_from_no_effect_to_effect():
    pair = [{'inci': 'A ACID', 'related_inci': 'SODIUM A', 'relation': '염(같은 산)', 'note': '', 'review_status': '확인 전'}]
    rows = related.build(pair, [ing('ING1', 'A ACID'), ing('ING2', 'SODIUM A', '{"보습"}')])
    assert rows == [{'ingredient_id': 'ING1', 'related_id': 'ING2', 'relation': '염(같은 산)', 'note': '', 'review_status': '확인 전'}]
    for bad in ([ing('ING1', 'A ACID'), ing('ING2', 'SODIUM A')], [ing('ING1', 'A ACID', '{"보습"}'), ing('ING2', 'SODIUM A', '{"보습"}')], [ing('ING1', 'A ACID')]):
        with pytest.raises(CheckError):
            related.build(pair, bad)
    for status in ('', '확인'):   # 확인 상태는 두 값만
        with pytest.raises(CheckError):
            related.build([{**pair[0], 'review_status': status}], [ing('ING1', 'A ACID'), ing('ING2', 'SODIUM A', '{"보습"}')])


def test_related_to_ingredient_with_few_papers_must_say_so():
    few = [ing('ING1', 'A ACID'), ing('ING2', 'SODIUM A', '', '{"_참고": {"주름": {"근거": ["논문 적음(읽고 정함)"]}}}')]
    team = [ing('ING1', 'A ACID'), ing('ING2', 'SODIUM A', '', '{"_참고": {"주름": {"근거": ["참고"]}}}')]
    pair = {'inci': 'A ACID', 'related_inci': 'SODIUM A', 'relation': '유도체', 'note': '가리키는 성분도 논문이 1~2편뿐임', 'review_status': '확인 전'}
    assert len(related.build([pair], few)) == 1
    for p, i in (({**pair, 'note': ''}, few), (pair, team), (pair, [few[0], ing('ING2', 'SODIUM A', '{"보습"}')])):
        with pytest.raises(CheckError):
            related.build([p], i)


def test_low_rating_counts_topics_in_low_texts_only():
    review = [{'review_id': str(i), 'product_id': 'p', 'country': 'USA', 'product_type': '세럼', 'rating': str(s), 'review_date': f'2026-01-0{i + 1}'} for i, s in enumerate((1, 3, 5, 5))]
    label = [{'review_id': str(i), 'product_id': 'p', 'complaint': c} for i, c in enumerate(('향;용기', '', '향', ''))]
    rows = {r['topic']: r for r in low.aggregate(review, label) if (r['country'], r['product_type']) == ('USA', '세럼')}
    assert set(rows) == {'향', '용기', '불만 주제 없음'}
    assert (rows['향']['low_n'], rows['향']['other_n'], rows['향']['low_texts'], rows['향']['other_texts']) == (1, 1, 2, 2)
    assert (rows['향']['first_date'], rows['향']['last_date']) == ('2026-01-01', '2026-01-04') and rows['향']['source']   # 견준 글(높은 별점)까지의 기간
    assert rows['향']['data_status'] == '건수만' and rows['향']['low_products'] == 1 and rows['향']['low_pct'] == ''


def test_needs_are_ranked_across_countries_not_within_one():
    rows = [{'metric': 'need_interest', 'dimension': d, 'country_code': c, 'value': v}
            for d, c, v in (('보습', 'USA', '90'), ('보습', 'JPN', '100'), ('주름', 'USA', '40'), ('주름', 'JPN', '10'), ('미백', 'USA', '0'))]
    assert basis.top_needs(rows)['USA'] == '주름 2개국 중 1위 / 보습 2개국 중 2위'
    assert basis.top_needs(rows, 1)['USA'] == '주름 2개국 중 1위'
    tie = [{'metric': 'need_interest', 'dimension': d, 'country_code': 'USA', 'value': '5'} for d in ('보습', '주름', '미백')]
    assert basis.top_needs(tie, 2)['USA'].count('1위') == 3   # 동점은 함께 적음


def test_basis_marks_what_is_missing():
    rows = basis.build(['USA'], {}, [], [], [])
    assert len(rows) == 4 and rows[0]['missing'] == '리뷰 없음 · 니즈 검색 없음 · 가격 없음' and rows[0]['price_mid'] == ''
    assert all(v == '' for k, v in rows[0].items() if k.endswith(('_period', '_source', '_source_id', '_date')))


def test_basis_keeps_period_and_source_of_each_part():
    topic = {'country': 'USA', 'product_type': '세럼', 'texts': '40', 'products': '5', 'data_status': '사용 가능', 'top_praise': '', 'top_complaint': '',
             'source': '리뷰', 'first_date': '2024-03-01', 'last_date': '2026-12-01', 'notice': '한 상품에 쏠림'}
    price = {'country_code': 'USA', 'product_type': 'serum', 'price_mid': '9', 'period': '2026-11', 'source_id': '2'}
    rows = {r['product_type']: r for r in basis.build(['USA'], {'USA': '보습'}, [topic], [], [price], ('2023~2026', '84'))}
    cols = ('review_source', 'review_first_date', 'review_last_date', 'need_period', 'need_source_id', 'price_period', 'price_source_id')
    assert [rows['serum'][c] for c in cols] == ['리뷰', '2024-03-01', '2026-12-01', '2023~2026', '84', '2026-11', '2']
    assert [rows['toner'][c] for c in cols] == ['', '', '', '2023~2026', '84', '', '']   # 리뷰·가격이 없는 칸
    assert (rows['serum']['review_notice'], rows['toner']['review_notice']) == ('한 상품에 쏠림', '')
    need = {'metric': 'need_interest', 'period': '2023~2026', 'source_id': '84'}
    assert basis.need_basis([need, need, {**need, 'metric': 'market_size', 'period': '2025'}]) == ('2023~2026', '84')
    with pytest.raises(CheckError):   # 기간이 섞이면 한 값으로 적을 수 없음
        basis.need_basis([need, {**need, 'period': '2022~2025'}])


def test_us_color_table():
    rows = table('us_color_additives.csv')
    assert len({r['cfr'] for r in rows}) == 65 and len({(r['cfr'], r['us_name']) for r in rows}) == len(rows)
    assert all({r['eye'], r['general'], r['external']} <= {'가능', '제한', '불가'} for r in rows)
    assert all(r['scope'] or r['note'] for r in rows if '제한' in (r['eye'], r['general'], r['external']))   # 제한이면 이유가 있어야 함
    # 05가 restricted로 두는 행(특정 제품에만 허용)
    assert {r['us_name'] for r in rows if r['scope']} == {
        'Bismuth citrate', 'Disodium EDTA-copper', 'Potassium sodium copper chlorophyllin', 'Dihydroxyacetone', 'Henna', 'Silver', 'Silver nitrate',
        'Luminescent zinc sulfide', 'D&C Black No. 2', 'D&C Black No. 3'}


def test_ad_and_related_tables():
    ads = table('ad_expressions_asean_eu.csv')
    assert len({(r['region'], r['id']) for r in ads}) == len(ads)
    assert {(r['region'], r['kind']) for r in ads} == {('ASEAN', '금지 표현'), ('EU', '금지 기준'), ('EU', '실증 기준')} | {
        (c, k) for c in ('IDN', 'THA') for k in ('금지 표현', '금지 기준', '실증 필요')}
    assert all(r['expression'].strip() == r['expression'] and r['ko'] and r['ref'] for r in ads)
    assert len({(r['region'], r['expression']) for r in ads}) == len(ads)
    # 태국 요약표 3쪽: 자극이 없다고 보증하는 말은 시험 결과가 있어도 쓸 수 없음
    assert next(r for r in ads if (r['region'], r['id']) == ('THA', '038'))['kind'] == '금지 표현'
    pairs = table('related_ingredients.csv')
    assert {r['review_status'] for r in pairs} <= set(related.REVIEW)
    assert len({r['inci'] for r in pairs}) == len(pairs) and not {r['inci'] for r in pairs} & {r['related_inci'] for r in pairs}


def phrases(r):
    return [x.strip().lower() for x in (r['search'] or r['expression']).split(';')]


def test_ad_phrases_can_be_searched_as_written():
    # kind가 '기준'으로 끝나지 않는 행은 ';'로만 나눠 글자로 찾으므로, 묶음 표기(/ , 괄호)나 앞붙이(ter-)가 남으면 영영 걸리지 않음
    ads = [r for r in table('ad_expressions_asean_eu.csv') if not r['kind'].endswith('기준')]
    for r in ads:
        assert all(x and not re.search(r'[/,()]|-$', x) for x in phrases(r)), r
        if r['search']:   # 풀어 적다가 권하는 문구까지 걸리게 하면 안 됨(원문 자체가 겹치는 태국 006 등은 README의 예외)
            assert not any(x in r['direction'].lower() for x in phrases(r)), r
    idn = {x for r in ads if r['region'] == 'IDN' for x in phrases(r)}
    assert {'mengurangi kerutan', 'memperlambat penuaan', 'menghilangkan jerawat', 'terbaik'} <= idn
    assert not idn & {'menghilangkan', 'mengurangi', 'mencegah', 'mengatasi'}   # 동사만 남으면 엉뚱한 문구가 걸림


# 접속사나 띄어쓰기가 있어도 풀지 않는 행과 그 이유
JOINED_AS_IS = {
    ('ASEAN', '01'): '풀어 적은 문구 안의 and는 원문 목적어의 일부(changes and degeneration conditions)',
    ('ASEAN', '11'): 'treating·preventing이 disease in human beings를 함께 받는 원칙 문장이라 원문 그대로 둠',
    ('IDN', '061'): '최음 효과와 호르몬 작용을 함께 말하는 문장이라 원문 그대로 둠',
    ('THA', '010'): '한 문장(문지르기만 해도 하얘진다)',
    ('THA', '037'): '나누면 ปลอดภัย(안전하다) 한 낱말이 남아 정상 문구까지 걸림',
    ('THA', '040'): 'และ가 식약청 이름(องค์การอาหารและยา)의 일부',
}


def test_joined_ad_phrases_are_split():
    ads = [r for r in table('ad_expressions_asean_eu.csv') if not r['kind'].endswith('기준')]

    def hits(region, text):
        return {r['id'] for r in ads if r['region'] == region and any(x in text.lower() for x in phrases(r))}

    for region, text, row in (('IDN', 'Serum ini membakar lemak', '038'), ('IDN', 'Krim menghilangkan keriput', '018'), ('IDN', 'mengatasi eksim', '062'),
                              ('THA', 'ครีมรักษาฝ้า', '014'), ('THA', 'ช่วยสลายไขมัน', '026')):
        assert row in hits(region, text), text
    # 접속사(인도네시아어·영어·태국어)나 태국어 띄어쓰기로 묶인 채 남으면 원문 전체가 똑같이 있을 때만 걸림
    joined = {(r['region'], r['id']) for r in ads for x in phrases(r) if re.search(r'\b(dan|atau|and|or)\b|หรือ|และ|[\u0e00-\u0e7f] [\u0e00-\u0e7f]', x)}
    assert joined == set(JOINED_AS_IS)
    for r in ads:   # 풀어 적은 뒤에도 원문 그대로 쓴 문구는 걸려야 함(/ , 괄호로 묶은 원문은 문구가 아니므로 제외)
        if r['search'] and not re.search(r'[/,()]|ter-', r['expression']):
            assert r['id'] in hits(r['region'], r['expression']), r
