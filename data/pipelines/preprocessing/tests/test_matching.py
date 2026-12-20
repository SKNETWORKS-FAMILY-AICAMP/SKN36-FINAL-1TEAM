# _matching.py 순수 함수 테스트 — 잘못 걸러내는 경우(오탐)와 놓치는 경우(누락)를 함께 본다 (CODING_STYLE §3·§12)
import re

import pytest

import rules_definitions
from _matching import group_rx, lic_norm, split_ing, split_names

GROUP_REGEX = {g['group_id']: g['inci_regex'] for g in rules_definitions.groups}


def in_group(group_id, inci):
    """06이 rules.csv에 쓰는 정규식으로 03처럼 INCI(대문자)를 검사"""
    return bool(re.search(group_rx(group_id, GROUP_REGEX[group_id]), inci))


# ── lic_norm: 논문 라이선스 → CC BY·CC0만 통과 ──
@pytest.mark.parametrize('text, want', [
    ('CC BY 4.0', 'CC BY'),
    ('https://creativecommons.org/licenses/by/4.0/', 'CC BY'),
    ('This is an open access article under the Creative Commons Attribution License', 'CC BY'),
    ('cc0', 'CC0'),
    ('https://creativecommons.org/publicdomain/zero/1.0/', 'CC0'),
])
def test_lic_norm_allows_cc_by_and_cc0(text, want):
    assert lic_norm(text) == want


@pytest.mark.parametrize('text', [
    'CC BY-NC 4.0',
    'cc by-nc-nd',
    'https://creativecommons.org/licenses/by-nd/4.0/',
    'CC BY-SA',
    'Creative Commons Attribution-NonCommercial License',
])
def test_lic_norm_blocks_nc_nd_sa_even_with_cc_by(text):
    # 'CC BY'가 같이 적혀 있어도 비영리·변경 금지·동일조건이면 가장 엄격한 값으로
    assert lic_norm(text) == 'NC/ND/SA'


@pytest.mark.parametrize('text', ['', None, 'All rights reserved', 'available under the publisher license and terms'])
def test_lic_norm_unknown_is_empty(text):
    # 'and'·'license' 같은 단어만으로 nd·CC BY로 잘못 판정하지 않음
    assert lic_norm(text) == ''


# ── group_rx: 그룹 정규식 앞뒤 경계·제외어 ──
@pytest.mark.parametrize('group_id, inci', [
    ('AHA', 'GLYCOLIC ACID'),
    ('BHA', 'SALICYLIC ACID'),
    ('HYDROQUINONE', 'HYDROQUINONE'),
    ('NIACINAMIDE', 'NIACINAMIDE'),
    ('UV_MINERAL', 'ZINC OXIDE'),
    ('ESSENTIAL_OIL', 'MELALEUCA ALTERNIFOLIA LEAF OIL'),
    ('PEPTIDE', 'PALMITOYL TRIPEPTIDE-1'),
    ('VITE', 'TOCOPHERYL ACETATE'),
])
def test_group_rx_matches_group_members(group_id, inci):
    assert in_group(group_id, inci)


@pytest.mark.parametrize('group_id, inci', [
    ('AHA', 'THIOGLYCOLIC ACID'),                  # 앞에 영문자가 붙은 다른 물질
    ('HYDROQUINONE', 'DI-T-BUTYLHYDROQUINONE'),
    ('BHA', 'ACETYLSALICYLIC ACID'),
    ('NIACINAMIDE', 'NICOTINAMIDE MONONUCLEOTIDE'),  # 제외어(뉴클레오타이드)
    ('UV_MINERAL', 'ALUMINUM ZINC OXIDE'),           # 다른 무기산화물
    ('ESSENTIAL_OIL', 'MELALEUCA ALTERNIFOLIA LEAF EXTRACT'),  # 정유가 아닌 형태
    ('ESSENTIAL_OIL', 'MELALEUCA ALTERNIFOLIA LEAF OIL FERMENT FILTRATE'),
    ('PEPTIDE', 'CAMELINA SATIVA OLEOSOME'),
    ('VITE', 'TOCOPHEROL/WHEAT POLYPEPTIDE'),        # 혼합물(/)
])
def test_group_rx_rejects_other_substances(group_id, inci):
    assert not in_group(group_id, inci)


# ── split_names: 동의어 칸 나누기 ──
def test_split_names_keeps_commas_inside_names():
    assert split_names('1,2-Hexanediol') == ['1,2-Hexanediol']
    assert split_names("N,N-Dimethyl-p-phenylenediamine") == ['N,N-Dimethyl-p-phenylenediamine']


def test_split_names_splits_real_separators():
    assert split_names('Basic Red 76,CI 12245') == ['Basic Red 76', 'CI 12245']
    assert split_names('Water, Aqua\nEau') == ['Water', 'Aqua', 'Eau']


def test_split_names_joins_wrapped_line_and_fullwidth():
    assert split_names('Sodium \nHyaluronate') == ['Sodium Hyaluronate']
    assert split_names('ＧＬＹＣＥＲＩＮ') == ['GLYCERIN']
    assert split_names('') == []


# ── split_ing: 전성분 글자 → 성분명 ──
def test_split_ing_basic_and_prefix():
    assert split_ing('Ingredients: AQUA, GLYCERIN; NIACINAMIDE') == ['AQUA', 'GLYCERIN', 'NIACINAMIDE']


def test_split_ing_keeps_numbers_and_parentheses():
    assert split_ing('1,2-HEXANEDIOL, AQUA (WATER, EAU), GLYCERIN') == ['1,2-HEXANEDIOL', 'AQUA (WATER, EAU)', 'GLYCERIN']


def test_split_ing_drops_percent_and_may_contain():
    assert split_ing('NIACINAMIDE 5%, ZINC PCA. May contain: CI 77491') == ['NIACINAMIDE', 'ZINC PCA']
