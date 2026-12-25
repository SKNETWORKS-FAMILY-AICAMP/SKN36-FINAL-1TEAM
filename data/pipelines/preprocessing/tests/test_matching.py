# _matching.py 순수 함수 테스트 — 잘못 걸러내는 경우(오탐)와 놓치는 경우(누락)를 함께 본다 (CODING_STYLE §3·§12)
import re

import pytest

import rules_definitions
from _matching import (DOI_ID_LEN, PAPER_ID, asean_alt_names, asean_members, cas_ok, doi_paper_id, everyday_variants, group_rx, loose_cas_list, lic_norm, merge_key, name_key,
                       paper_id, paper_link, pg_list, product_types, repeated_dois, semicolon_pieces, split_ing, split_names)

GROUP_REGEX = {g['group_id']: g['inci_regex'] for g in rules_definitions.groups}


def in_group(group_id, inci):
    """06이 rules.csv에 쓰는 정규식으로 03처럼 INCI(대문자)를 검사"""
    return bool(re.search(group_rx(group_id, GROUP_REGEX[group_id]), inci))


# ── paper_id·merge_key: PMC에 없는 논문의 번호와 중복 확인 (이슈 #49) ──
@pytest.mark.parametrize('pmcid, pmid, want', [
    ('PMC11891958', '40062421', 'PMC11891958'),   # PMCID가 있으면 전과 같음
    (' pmc11891958 ', '', 'PMC11891958'),
    ('', '38497297', 'PMID38497297'),
    ('', '', ''),
    (None, None, ''),
    ('', '10.1111/jocd.16259', ''),               # 번호 칸에 다른 값이 들어온 경우
])
def test_paper_id(pmcid, pmid, want):
    assert paper_id(pmcid, pmid) == want


@pytest.mark.parametrize('doi, title, want', [
    ('10.3390/cosmetics12010021', '', 'DOI009e2538901c'),    # papers.csv에 들어 있는 번호와 같아야 함
    (' 10.3390/COSMETICS12010021 ', 'x', 'DOI009e2538901c'),  # 빈칸·대소문자가 달라도 같은 번호
    ('https://doi.org/10.3390/cosmetics12010021', '', 'DOI009e2538901c'),
    ('http://dx.doi.org/10.3390/cosmetics12010021', '', 'DOI009e2538901c'),
    ('doi: 10.3390/cosmetics12010021', '', 'DOI009e2538901c'),
    ('', '', ''),
    (None, None, ''),
    ('https://doi.org/', '', ''),   # 주소만 있으면 빈 값(다른 논문이 한 번호가 되지 않게)
])
def test_doi_paper_id(doi, title, want):
    assert doi_paper_id(doi, title) == want


def test_doi_paper_id_uses_title_when_doi_is_missing():
    number = doi_paper_id('', 'Some title')
    assert number == doi_paper_id(None, 'some title ') and PAPER_ID.fullmatch(number)
    assert len(number) == len('DOI') + DOI_ID_LEN


@pytest.mark.parametrize('pid, doi, want', [
    ('PMC1', '10.1/a', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC1/'),
    ('PMID2', '10.1/a', 'https://europepmc.org/article/MED/2'),
    ('DOI009e2538901c', '10.3390/cosmetics12010021', 'https://doi.org/10.3390/cosmetics12010021'),
    ('DOI009e2538901c', 'https://doi.org/10.1/a(2).5', 'https://doi.org/10.1/a(2).5'),
    ('DOI009e2538901c', '10.1/a#b?c<d>', 'https://doi.org/10.1/a%23b%3Fc%3Cd%3E'),
    ('DOI009e2538901c', '', ''),   # 'https://doi.org/'만 남는 깨진 링크를 만들지 않음
])
def test_paper_link(pid, doi, want):
    assert paper_link(pid, doi) == want


@pytest.mark.parametrize('number, ok', [
    ('PMC123', True), ('PMID123', True), ('DOI009e2538901c', True),
    ('DOI009e2538901', False), ('DOI009E2538901C', False), ('DOI10.1111/a', False), ('10.1111/a', False), ('123', False),
])
def test_paper_id_format(number, ok):
    assert bool(PAPER_ID.fullmatch(number)) == ok


@pytest.mark.parametrize('pmid, doi, want', [
    ('1', '10.1/b', 'PMC10'),         # PMID가 같음
    ('2', '10.1/a', 'PMC10'),         # DOI가 같음
    ('2', 'https://doi.org/10.1/A', 'PMC10'),   # 주소가 붙고 대소문자가 다른 같은 DOI
    ('2', '10.1/b', 'PMID2'),         # 다른 논문
    ('2', '', 'PMID2'),
])
def test_merge_key_joins_paper_without_pmcid(pmid, doi, want):
    key_of = {}
    assert merge_key('PMC10', '1', '10.1/a', key_of) == 'PMC10'
    assert merge_key('PMID' + pmid, pmid, doi, key_of) == want


def test_merge_key_ignores_empty_pmid_and_doi():
    key_of = {}
    merge_key('PMC10', '', '', key_of)
    assert key_of == {} and merge_key('PMID2', '2', '', key_of) == 'PMID2'


@pytest.mark.parametrize('dois, want', [
    (['10.1/a', 'https://doi.org/10.1/A'], ['10.1/a']),   # 적는 모양만 다른 같은 DOI
    (['10.1/a', '10.1/b'], []),
    (['', None, 'https://doi.org/'], []),   # DOI가 없는 논문끼리는 중복이 아님
])
def test_repeated_dois(dois, want):
    assert repeated_dois(dois) == want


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


def test_split_ing_middle_dot_separator():
    # 2026-12-21: 가운뎃점으로 나열한 전성분은 나누고, 숫자 사이 가운뎃점은 이름의 일부로 둠
    assert split_ing('AQUA · SODIUM LAURETH SULFATE · GLYCERIN') == ['AQUA', 'SODIUM LAURETH SULFATE', 'GLYCERIN']
    assert split_ing('1·2-HEXANEDIOL · AQUA') == ['1·2-HEXANEDIOL', 'AQUA']


def test_split_ing_other_separators_when_few_commas():
    # 2026-12-21 (1d0a6ea 독립 검토): 쉼표 없이 ' - '·'. '·' & '로 나열한 전성분
    assert split_ing('AQUA - GLYCERIN - PROPYLENE GLYCOL') == ['AQUA', 'GLYCERIN', 'PROPYLENE GLYCOL']
    assert split_ing('Water. Glycerin. Copper Tripeptide-1') == ['Water', 'Glycerin', 'Copper Tripeptide-1']
    assert split_ing('AQUA. PARAFFINUM LIQUIDUM. STEARIC ACID') == ['AQUA', 'PARAFFINUM LIQUIDUM', 'STEARIC ACID']   # 대문자 목록
    assert split_ing('Copper Tripeptide-1. Phenoxyethanol. Water') == ['Copper Tripeptide-1', 'Phenoxyethanol', 'Water']   # 숫자 뒤 마침표
    # 쉼표 목록 안의 줄바꿈 하이픈은 그대로(10번 find에서 처리)
    assert split_ing('AQUA, PEN - TYLENE GLYCOL, GLYCERIN') == ['AQUA', 'PEN - TYLENE GLYCOL', 'GLYCERIN']
    assert split_ing('AQUA, GLYCERIN, &lt;') == ['AQUA', 'GLYCERIN']


def test_split_ing_drops_percent_and_may_contain():
    assert split_ing('NIACINAMIDE 5%, ZINC PCA. May contain: CI 77491') == ['NIACINAMIDE', 'ZINC PCA']


# ── product_types: OBF 태그·제품명 → 제품 유형 (2026-12-22) ──
@pytest.mark.parametrize('tags, name, want', [
    (['face', 'toners'], 'Rose toner', ['toner']),
    (['face', 'lotion-tonique'], 'Lotion tonique', ['toner']),
    (['face', 'face-lotions'], 'Cetaphil Moisturizing Cream', []),             # face-lotions는 보습 로션 → toner 아님
    (['facial toner'], 'Gentle refining toner', ['toner']),                   # 2026-12-21: 공백 낀 태그
    (['gesichtswasser'], 'Ultra Sensitive Gesichtswasser', ['toner']),         # 독일어 태그
    (['toniques'], 'Tonique végétal hydratant', ['toner']),                    # 프랑스어 태그
    (['hair tonics'], 'Saç Toniği', []),                                       # 헤어 토닉은 제외어로 빠짐
    (['siero'], 'Siero viso antiage', ['serum']),                              # 2026-12-21: 현지어 세럼·크림·세안제 태그
    (['tagescreme'], 'Niacinamide Tagescreme', ['cream']),
    (['gezichtsreiniging'], 'CeraVe Schuimende Reinigingsgel', ['cleanser']),
    (['cremes-douche'], 'Crème de douche', []),                                # 샤워 크림은 크림 아님
    (['polident denture cleanser tablet'], 'Polident', []),                    # 틀니 세정제
    (['bebe', 'eaux-nettoyantes'], 'Eau nettoyante', []),                      # 아기용
    (['tonique-pour-cheveux'], 'reuzel', []),                                  # 2026-12-21: 헤어 토닉
    (['women health restorative tonic'], 'Hempushpa', []),                     # 먹는 토닉
    (['beverages', 'tonic-water'], 'Acqua Distillata alle Rose Tonico', []),   # 음료 태그
    (['face-creams'], 'CeraVe SPF50 Cream', []),                               # 숫자 붙은 SPF
    (['face-creams'], 'Crème Bébé', []),                                       # 악센트 있는 아기용
    (['contour-des-yeux', 'face-creams'], 'Soin yeux', []),                    # 프랑스어 눈가
    (['feuchtigkeitspflege', 'serums'], 'Hyaluron Serum', ['serum']),          # 'spf'가 단어 안에 있어도 제외 안 함
    (['moisturizer'], 'Vanilla Body Moisturizer', []),                         # 제품명 제외어
    (['day-creams'], 'Soin de Jour SPF 15', []),
    (['sun-care', 'face-creams'], 'Day cream', []),                            # 태그 제외어(앞부분)
    (['face-creams'], 'Sunday Riley cream', ['cream']),                        # 브랜드 안 'sun'은 제외 안 함
    # 2026-12-21 (1d0a6ea 독립 검토): 크림 태그의 세안·마스크·비누·우유 크림·LSF, 비화장품
    (['facial-creams'], 'Effaclar Deep Cleaning Foaming Crem', ['cleanser']),
    (['face', 'facial-creams', 'face-masks'], 'Anti-boutons Masque Nettoyant', []),
    (['facial-creams', 'soaps'], 'savon au lait de chèvre', ['cleanser']),
    (['facial-creams', 'day-creams'], 'Uiercrème', []),
    (['facial-creams'], 'Gesichtscreme Niacinamide LSF 30', []),
    (['facial-creams'], 'Płatki z kwasem salicylowym', []),
    (['moisturizers'], 'mudmasky serum infused moisturizer', ['cream']),       # 브랜드 안 'mask'는 제외 안 함
    (['cleansers', 'facial-creams'], 'Hydrating Facial Cleanser', ['cleanser']),   # 세안 크림은 세안제로만
    (['face', 'cleansers', 'household-cleansers', 'wood-cleansers'], 'Murphy Oil Soap Wood Cleaning Spray', []),
    (['serums-physiologiques'], 'Serum physiologique', []),
    (['serums', 'make up', 'primer'], 'Primer Serum', []),
    (['face', 'cleansers', 'nose-strips'], 'Bandes nez', []),
    (['cleansers', 'non-cosmetic-product'], 'Lingettes démaquillantes lavables', []),
])
def test_product_types(tags, name, want):
    assert product_types(tags, name) == want


# ── cas_ok·asean_members: ASEAN 부속서 VI·VII 칸 → 구성원(이름, CAS) ──
def test_cas_ok():
    assert cas_ok('122-99-6') and cas_ok('532-32-1')
    assert not cas_ok('122-99-7')


def test_asean_members_splits_named_cas_list():
    text = ('Propionic acid (CAS No. 79-09-4) and its salts Ammonium propionate (CAS No.17496-08-1) / '
            'Calcium propionate (CAS No. 4075-81-4)')
    assert asean_members(text) == [('Propionic acid', '79-09-4'), ('Ammonium propionate', '17496-08-1'), ('Calcium propionate', '4075-81-4')]


def test_asean_members_joins_broken_cas_and_drops_heading():
    text = 'Salts of benzoic acid (INCI) Ammonium benzoate (CAS No.1863-63- 4)/ Calcium benzoate (CAS No. 2090-05-3)'
    assert asean_members(text) == [('Ammonium benzoate', '1863-63-4'), ('Calcium benzoate', '2090-05-3')]


def test_asean_members_single_substance():
    assert asean_members('2-Phenoxyethanol CAS No. 122-99-6') == [('2-Phenoxyethanol', '122-99-6')]
    assert asean_members('Benzethonium Chloride (INCI)') == []


# ── semicolon_pieces: ';'로 이은 원문 이름 → 조각 ──
def test_semicolon_pieces():
    assert semicolon_pieces(["4-Methylbenzylidene Camphor; 3-(4'-methylbenzylidene)-camphor"]) == [
        '4-Methylbenzylidene Camphor', "3-(4'-methylbenzylidene)-camphor"]
    assert semicolon_pieces(['6-Methoxy-m-toluidine; (p-Cresidine)']) == ['6-Methoxy-m-toluidine', 'p-Cresidine']   # 괄호 벗김
    assert semicolon_pieces(['Zinc oxide']) == []                       # ';' 없는 이름은 조각 없음
    assert semicolon_pieces(['Foo; (C1)']) == []                         # 4자 미만 조각 버림


# ── 2026-12-21 리뷰 반영: 연속 CAS·각주·깨진 CAS·묶음 제목, 다른 이름 ──
def test_asean_members_extra_cas_joins_previous_member():
    # 이름 없이 이어지는 번호는 앞 구성원의 다른 번호(전에는 이름이 빈 구성원이 생김)
    text = 'Benzalkonium chloride, bromide and saccharinate (13) Benzalkonium chloride (CAS No. 8001-54-5, 63449-41-2), Benzalkonium bromide (CAS No. 91080-29-4)'
    assert asean_members(text) == [('Benzalkonium chloride', '8001-54-5 63449-41-2'), ('Benzalkonium bromide', '91080-29-4')]


def test_asean_members_trailing_footnote_is_not_heading():
    # 이름 끝 각주 '(11)'·'(12)'를 묶음 제목 끝으로 보면 이름이 통째로 지워졌음(ASEAN VI 44)
    text = ('Alkyl (C12-22) trimethyl ammonium bromide and chloride) (+) Behentrimonium chloride (11) (CAS No. 17301- 53-0), '
            'cetrimonium chloride (12) (CAS No. 112-02- 7)')
    assert asean_members(text) == [('Behentrimonium chloride', '17301-53-0'), ('cetrimonium chloride', '112-02-7')]


def test_asean_members_bad_cas_keeps_name_and_fixes_split_digit():
    # 검증 숫자가 틀린 번호는 이름만 남기고, '7773-03- 07'(줄바꿈으로 0이 낀 끝자리)은 7773-03-7로
    text = 'Propyl benzoate (CAS No. 92315-68-6)/ Potassium hydrogen sulfite (CAS No.7773-03- 07 )'
    assert asean_members(text) == [('Propyl benzoate', ''), ('Potassium hydrogen sulfite', '7773-03-7')]
    assert loose_cas_list(text) == ['7773-03-7']


def test_asean_members_drops_esters_heading():
    text = ('Salts of benzoic acid other than that listed under reference number 1 and esters of benzoic acid '
            'Ammonium benzoate (CAS No.1863-63- 4)/ Calcium benzoate (CAS No. 2090-05-3)')
    assert asean_members(text) == [('Ammonium benzoate', '1863-63-4'), ('Calcium benzoate', '2090-05-3')]


@pytest.mark.parametrize('raw, want', [
    ('5-Chloro-2-(2,4-dichlorophenoxy) phenol (INCI) Triclosan (INN)', 'Triclosan'),
    ('4-(3-ethoxy-4-hydroxyphenyl)butan-2-one Hydroxyethoxyphenyl Butanone', 'Hydroxyethoxyphenyl Butanone'),
    ('Sodium N-(hydroxymethyl) glycinate (Sodium Hydroxymethylglycinate)', 'Sodium Hydroxymethylglycinate'),
    ('Ethoxylated Ethyl-4-aminobenzoate (PEG-25 PABA)', 'PEG-25 PABA'),
])
def test_asean_alt_names_finds_common_name(raw, want):
    assert want in asean_alt_names(raw)


def test_asean_alt_names_skips_chemical_fragments():
    alts = asean_alt_names('1-(4-Chlorophenoxy)-1-(imidazol-1-yl)-3,3-dimethylbutan-2-one)15 Climbazole')
    assert 'Climbazole' in alts and 'imidazol-1-yl' not in alts and '4-Chlorophenoxy' not in alts
    assert asean_alt_names('Benzoic acid, and its sodium salt') == ['Benzoic acid, and its sodium salt']   # 소문자로 시작하는 끝 낱말은 일반명으로 안 봄


# ── 2026-12-21 2차 검증 반영: 같은 이름 두 번(부속서 III) ──
@pytest.mark.parametrize('raw, want', [
    ('Pyrithione Zinc Zinc pyrithione', 'Zinc pyrithione'),
    ('Hydroquinone Hydroquinone', 'Hydroquinone'),
    ('Potassium Hydroxide Potassium Hydroxide', 'Potassium Hydroxide'),
])
def test_asean_alt_names_repeated_name(raw, want):
    assert want in asean_alt_names(raw)


def test_asean_alt_names_no_half_when_words_differ():
    assert asean_alt_names('Magnesium fluoride Calcium fluoride') == ['Magnesium fluoride Calcium fluoride']   # 두 물질 — 절반을 이름으로 쓰지 않음


# ── 2026-12-21 (047cb02 재검토) ──
@pytest.mark.parametrize('tags, name', [
    (['moisturizers'], 'Mains à Croquer | Soin mains & ongles'),     # generic_name의 손
    (['cleansers'], 'Cils démasq'),                                    # 속눈썹 리무버
    (['moisturizers'], 'Everyday Vulva Moisturizer'),
    (['moisturizers'], 'agave conditioner'),
    (['moisturizers'], 'Muscle & joint area'),
    (['serums', 'serums-dentaires'], 'Soin Sérum Sensibilité Email'),  # 치아용 세럼(태그)
    (['moisturizers'], 'Moisture Lotion | Baby moisturiser'),
])
def test_product_types_excludes_more_non_face(tags, name):
    assert product_types(tags, name) == []


def test_product_types_cream_excludes_scrub():
    assert product_types(['facial-creams', 'face-scrubs'], 'Visibly Clear Désincrustant | Crème Nettoyante') == ['cleanser']   # 크림이 아니라 세안제(사용자 결정)
    assert product_types(['facial-creams'], 'Hydra Day Cream') == ['cream']


def test_split_ing_period_before_digit():
    assert split_ing('AQUA. SHEA BUTTER. 1,2-HEXANEDIOL') == ['AQUA', 'SHEA BUTTER', '1,2-HEXANEDIOL']


def test_product_types_cleanser_excludes_mask():
    assert product_types(['cleansers', 'face-masks'], 'The Clean Beauty Clay Mask') == []
    assert product_types(['cleansers'], 'Gentle Foaming Cleanser') == ['cleanser']


def test_product_types_cleansing_cream_and_soap_go_to_cleanser():
    assert product_types(['facial-creams'], 'Effaclar Deep Cleaning Foaming Cream') == ['cleanser']
    assert product_types(['face', 'facial-creams', 'soaps', 'face-masks'], 'savon au lait de chèvre') == ['cleanser']
    assert product_types(['facial-creams', 'face-masks'], 'Hydra Mask Cream') == []   # 마스크는 세안제도 아님


def test_product_types_name_overrides_cream_cleanser_tag():
    # 2026-12-21 (2ff02b7 재검토): 태그는 크림·세안제인데 이름이 세럼·토닉이면 이름대로
    assert product_types(['face', 'facial-creams'], 'ALBA PEPTIDE SERUM') == ['serum']
    assert product_types(['face', 'facial-creams'], 'PLU Laboratories GHK-Cu Face Tonic') == ['toner']
    assert product_types(['face', 'cleansers'], 'Lotion Tonique Fraîcheur') == ['toner']
    # 이름에 크림·세안 낱말도 있으면 태그대로
    assert product_types(['facial-creams'], 'Crema antiedad de día booster') == ['cream']
    assert product_types(['cleansers'], 'White Serum Cica | Facial wash') == ['cleanser']
    assert product_types(['serums'], 'Anaze Leave-in collagen Serum Treatment') == []


def test_product_types_cream_word_only_in_product_name():
    # 2026-12-21 (v31 재검토): generic_name의 'Crème de soin'은 일반 설명 — 제품명이 세럼이면 세럼
    assert product_types(['facial-creams'], 'Double Serum | Crème de soin') == ['serum']
    assert product_types(['facial-creams'], 'Sérum Crème anti-rides') == ['cream']


@pytest.mark.parametrize('tags,name', [
    (['facial-creams'], 'Crème de jour IPS 6'),               # 프랑스어 SPF
    (['cleansers'], '25 lingettes démaquillantes'),           # 물티슈
    (['cleansers'], 'Maximum Strength Cleansing Pads'),       # 패드
    (['moisturizers'], 'Self-tanning face cream'),            # 셀프 태닝
    (['cleansers'], "Argile verte Prête à l'emploi"),         # 점토 팩
    (['face-serums'], 'Anti-Aging 2in1 Face Serum + Mask'),   # 마스크는 세럼도 아님
])
def test_product_types_v43_exclusions(tags, name):
    assert product_types(tags, name) == []


def test_product_types_multi_type_resolved_by_clear_name():
    # 2026-12-21 (80d7209 최종 검토): 유형이 둘 이상이어도 이름이 분명하면 이름대로
    assert product_types(['face-serums', 'facial-creams'], 'Banana Bright Vitamin C Serum') == ['serum']
    assert product_types(['toners', 'cleansers'], 'Rice Toner') == ['toner']


def test_split_ing_apostrophe_separator_and_unclosed_paren():
    assert split_ing("AQUA/WATER/EAU ' CETEARYL ISONONANOATE 'GLYCERIN ' DIMETHICONE")[:3] == ['AQUA/WATER/EAU', 'CETEARYL ISONONANOATE', 'GLYCERIN']
    got = split_ing('WATER, CL 77891 (TITANIUM DIOXIDE, BHT, DIAZOLIDINYL UREA')
    assert 'BHT' in [x.strip() for x in got] and 'DIAZOLIDINYL UREA' in [x.strip() for x in got]


# ── 11 별칭 표: 일상 표기 규칙 ──
@pytest.mark.parametrize('name, want', [
    ('살리실릭애씨드', '살리실산'),
    ('글라이콜릭애씨드', '글리콜산'),          # 두 규칙 겹침
    ('하이알루로닉애씨드', '히알루론산'),      # 닉 → ㄴ 받침
    ('락틱애씨드', '락트산'),
    ('아젤라익애씨드', '아젤라산'),
    ('코직애씨드', '코직산'),
    ('나이아신아마이드', '나이아신아미드'),
    ('다이메티콘', '디메치콘'),
])
def test_everyday_variants_found(name, want):
    assert want in [v for v, _ in everyday_variants(name)]


@pytest.mark.parametrize('name', ['글리세린', '병풀추출물', '판테놀'])
def test_everyday_variants_leave_plain_names(name):
    assert everyday_variants(name) == []


def test_everyday_variants_only_at_word_start_for_di():
    """'다이'는 이름 앞·숫자·하이픈 뒤에서만 '디'로(낱말 가운데 '다이'는 그대로)"""
    assert [v for v, _ in everyday_variants('부틸렌다이올')] == []


def test_everyday_variants_skip_short():
    """규칙 결과가 3글자 미만이면 버림(짧을수록 다른 낱말과 겹침)"""
    assert all(len(name_key(v)) >= 3 for v, _ in everyday_variants('틱애씨드'))


def test_pg_list_round_trip():
    """03의 pg_array 형식(따옴표 안 \\·\") 되돌리기, 따옴표 없는 형식, 빈 값"""
    assert pg_list('{"a b","d\\"e","x\\\\y"}') == ['a b', 'd"e', 'x\\y']
    assert pg_list('{a,b}') == ['a', 'b']
    assert pg_list('') == [] and pg_list('{}') == []


def test_name_key_matches_backend_rule():
    assert name_key(' Niacin-amide (B3) ') == 'niacinamideb3'
