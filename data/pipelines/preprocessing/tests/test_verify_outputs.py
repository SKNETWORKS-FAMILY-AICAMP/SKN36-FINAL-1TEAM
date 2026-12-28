# verify_outputs.py 테스트 — 잘못된 결과 파일에서 오류로 중단되지 않고 '실패' 목록으로 알리는지 (데이터 없이)
import csv
import os
import subprocess
import sys

import pytest

import load_postgres as lp
from _common import table_cols

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def verify(tmp_path, change):
    """머리글만 있는 결과 파일들을 만들고 change의 파일만 내용을 바꿔 검증을 실행"""
    (tmp_path / '원본데이터').mkdir()
    for fn, table in lp.LOAD:
        (tmp_path / fn).write_text(change.get(fn, ','.join(table_cols(table)) + '\n'), encoding='utf-8')
    return subprocess.run([sys.executable, '-X', 'utf8', os.path.join(HERE, 'verify_outputs.py'),
                           '--data-dir', str(tmp_path), '--out-dir', str(tmp_path)],
                          capture_output=True, text=True, encoding='utf-8')


def test_every_header_only_file_is_listed(tmp_path):
    out = verify(tmp_path, {}).stdout
    assert [fn for fn, _ in lp.LOAD if f'✗ {fn}: 행 없음' not in out] == []


@pytest.mark.parametrize('kind, rank, ok', [('efficacy', '1', True), ('efficacy', '', False), ('efficacy', '5', False), ('combo', '', True), ('combo', '1', False)])
def test_evidence_rank_is_checked(tmp_path, kind, rank, ok):
    values = {'evidence_type': kind, 'paper_id': 'P1', 'evidence_rank': rank}
    cols = table_cols('evidence')
    text = ','.join(cols) + '\n' + ','.join(values.get(c, '') for c in cols) + '\n'
    out = verify(tmp_path, {'evidence.csv': text}).stdout
    assert ('쓰는 순서(evidence_rank)가 잘못됨' not in out) is ok


@pytest.mark.parametrize('change, message', [
    ({}, 'rules.csv: 행 없음'),                                         # 머리글만 있음 (PR #23 리뷰: IndexError)
    ({'rules.csv': ''}, 'rules.csv: 열이 DB 설계와 다름 []'),             # 0바이트
    ({'countries.csv': 'x\n1\n'}, "countries.csv: 열이 DB 설계와 다름 ['x']"),   # 다른 열
    ({'market_export.csv': 'x\n1\n'}, "market_export.csv: 열이 DB 설계와 다름 ['x']"),
    ({'ingredient_aliases.csv': 'x\n1\n'}, "ingredient_aliases.csv: 열이 DB 설계와 다름 ['x']"),
])
def test_broken_file_is_reported_not_crashed(tmp_path, change, message):
    done = verify(tmp_path, change)
    assert 'Traceback' not in done.stderr, done.stderr[-300:]
    assert done.returncode == 1 and f'✗ {message}' in done.stdout


def test_wrong_paper_id_is_reported(tmp_path):
    cols = table_cols('papers')
    rows = [','.join(pid if c == 'paper_id' else 'x' for c in cols) for pid in ('PMC1', 'PMID2', 'DOI009e2538901c', '10.1111/a')]
    out = verify(tmp_path, {'papers.csv': '\n'.join([','.join(cols), *rows]) + '\n'}).stdout
    assert "paper_id 형식이 PMC+숫자·PMID+숫자·DOI+12자리가 아님 1개 (예: ['10.1111/a'])" in out


def test_source_value_the_db_rejects_is_reported(tmp_path):
    cols = table_cols('sources', with_id=True)
    row = {'source_id': '126', 'kind': 'document', 'grade': 'yellow', 'display_scope': '가공 지표만',
           'rag_allowed': '확인 필요', 'train_allowed': '불가'}
    text = '\n'.join([','.join(cols), ','.join(row.get(c, 'x') for c in cols)]) + '\n'
    out = verify(tmp_path, {'sources.csv': text}).stdout
    assert "rag_allowed에 DB가 받지 않는 값 1행 (예: 126번 '확인 필요')" in out
    assert '에 DB가 받지 않는 값' not in out.replace('rag_allowed에 DB가 받지 않는 값', '')


def test_regulation_without_effective_date_is_reported(tmp_path):
    def table(name, *rows):
        cols = table_cols(name, with_id=name == 'sources')
        return '\n'.join([','.join(cols), *(','.join(r.get(c, 'x') for c in cols) for r in rows)]) + '\n'
    sources = table('sources', {'source_id': '1', 'name': '각국 규제 원문', 'effective_date': ''},
                    {'source_id': '2', 'name': '식약처 공공데이터 OpenAPI', 'effective_date': ''},
                    {'source_id': '3', 'name': 'uk annex II', 'effective_date': '2026-08-15'})
    out = verify(tmp_path, {'sources.csv': sources, 'regulations.csv': table('regulations', *({'source_id': i} for i in '123'))}).stdout
    assert '기준일이 없는 출처에 이어진 행 1개 (예: 각국 규제 원문)' in out


def test_added_ingredients_have_no_duplicate_substance():
    """같은 물질이 두 행이면 한쪽에서 금지가 안 보임(#58 염모 색소 13건): CAS·INCI·이름·별칭이 두 행에 겹치지 않아야 함"""
    with open(os.path.join(HERE, 'ingredients_added.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    seen, dup = {}, []
    for n, r in enumerate(rows):
        names = [r['name_ko'], r['inci_name'], *r['aliases'].split('|'), *r['cas_no'].split(', ')]
        for x in {v.strip().upper() for v in names if v.strip()}:
            if seen.setdefault(x, n) != n: dup.append(x)
    assert dup == []


def test_asean_aha_gap_is_reported(tmp_path):
    """이어지지 않은 에스터와, 숫자도 '확인 필요'도 없는 행을 알림"""
    def table(name, *rows):
        cols = table_cols(name)
        return '\n'.join([','.join(cols), *(','.join(r.get(c, '') for c in cols) for r in rows)]) + '\n'
    a6 = {'jurisdiction_code': 'ASEAN', 'list_type': 'restricted', 'ref_no': 'A6'}
    out = verify(tmp_path, {
        'ingredients.csv': table('ingredients', {'ingredient_id': 'I1', 'inci_name': 'METHYL LACTATE'}, {'ingredient_id': 'I2', 'inci_name': 'ETHYL LACTATE'},
                                 *({'ingredient_id': f'J{n}', 'inci_name': x} for n, x in enumerate(
                                     ('CETYL LACTATE', 'SODIUM LACTATE', 'NEW LACTATE', 'LACTATE DEHYDROGENASE', 'SODIUM THIOGLYCOLATE')))),
        'regulations.csv': table('regulations', {**a6, 'ingredient_id': 'I1', 'raw_name': 'Methyl lactate', 'limit_note': '수동 확인'},
                                 {**a6, 'ingredient_id': 'I3', 'raw_name': 'Butyl lactate', 'limit_note': '확인 필요: 원문에 이름 없음', 'max_conc_pct': '10', 'reg_id': 'REG-X'})}).stdout
    assert "ASEAN A6에 이어지지 않은 성분 ['ETHYL LACTATE', 'CETYL LACTATE', 'SODIUM LACTATE']" in out
    assert "넣을지 정하지 않은 락테이트·글라이콜레이트 ['NEW LACTATE']" in out   # 효소·티오글라이콜레이트는 알리지 않음
    assert "'확인 필요' 행에 한도 숫자가 있음 ['REG-X']" in out
    assert "숫자도 '확인 필요'도 없는 행 ['Methyl lactate']" in out


def test_price_band_gaps_are_reported(tmp_path):
    def table(name, *rows):
        cols = table_cols(name)
        return '\n'.join([','.join(cols), *(','.join(r.get(c, 'x') for c in cols) for r in rows)]) + '\n'
    bands = [{'country_code': 'USA', 'product_type': t, 'status': '사용 가능'} for t in ('serum', 'toner', 'cream')]
    bands[0]['price_mid'] = ''   # 가격이 비었는데 '사용 가능'
    out = verify(tmp_path, {'countries.csv': table('countries', {'country_code': 'USA', 'is_market_target': 'true'}, {'country_code': 'KOR'}),
                            'price_bands.csv': table('price_bands', *bands)}).stdout
    assert '국가·제품 유형이 모자라거나 겹침 (3행, 기대 4행)' in out
    assert '가격 빈칸과 상태가 맞지 않음 1행 (예: USA serum)' in out
