# _common.py 테스트 — 데이터 폴더 없이 import되는지, 검사(require)가 python -O와 상관없이 동작하는지
import pytest

import _common


def test_import_without_data_dir_does_not_exit():
    # import만으로 데이터 폴더를 찾거나 폴더를 만들지 않음(경로는 BASE·OUT 등을 가져갈 때 정함)
    assert _common.today
    assert callable(_common.require)


def test_require_raises_check_error():
    _common.require(True, '통과')
    with pytest.raises(_common.CheckError, match='길이'):
        _common.require(False, '길이 초과')


def test_paths_need_data_dir(monkeypatch):
    monkeypatch.setattr(_common, '_PATHS', {})
    monkeypatch.setattr(_common.sys, 'argv', ['x'])
    monkeypatch.delenv('FITCH_DATA_DIR', raising=False)
    with pytest.raises(SystemExit):
        _common.paths()


def test_paths_from_env(monkeypatch, tmp_path):
    (tmp_path / '원본데이터').mkdir()
    monkeypatch.setattr(_common, '_PATHS', {})
    monkeypatch.setattr(_common.sys, 'argv', ['x'])
    monkeypatch.setenv('FITCH_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('FITCH_OUT_DIR', str(tmp_path / 'out'))
    p = _common.paths()
    assert p['RAW'] == str(tmp_path / '원본데이터')
    assert (tmp_path / 'out' / '_기록').is_dir()
    assert _common.OUT == str(tmp_path / 'out')


def test_arg_reads_both_forms():
    assert _common._arg('--out-dir', ['s.py', '--out-dir', 'a']) == 'a'
    assert _common._arg('--out-dir', ['s.py', '--out-dir=b']) == 'b'
    assert _common._arg('--out-dir', ['s.py']) is None


@pytest.mark.parametrize('options, want', [
    ([], ['psql']),
    (['--psql', 'docker exec -i pg psql -U postgres -d fitch'],
     ['docker', 'exec', '-i', 'pg', 'psql', '-U', 'postgres', '-d', 'fitch']),
    (['--psql="C:/Program Files/psql.exe" -d fitch'], ['C:/Program Files/psql.exe', '-d', 'fitch']),
])
def test_psql_command(monkeypatch, options, want):
    assert _common.psql_command(['s.py', *options]) == want
    monkeypatch.setattr(_common.sys, 'argv', ['s.py', *options])
    assert _common.psql_command() == want


@pytest.mark.parametrize('v, want', [('2023', True), ('2026-11', True), ('2024-03-01', True), (2025, True),
                                     ('2022-12', False), ('2027', False)])
def test_in_years(v, want):
    assert _common.in_years(v) is want


@pytest.mark.parametrize('years', [_common.PAPER_YEARS, _common.CUSTOMS_YEARS])
def test_paper_and_export_years_are_apart_from_market_years(years):
    """논문과 수출 실적은 2027년까지 받고 다른 시장 값은 2026년까지다"""
    assert _common.in_years('2027', years)
    assert not _common.in_years('2027')
    assert not _common.in_years('2028', years)


def test_customs_file_name_stays_when_years_grow():
    """수출 예측(ml/export_forecast)이 이 이름으로 읽는다"""
    assert _common.customs_file('1', 'all') == 'customs_1_2023-2026_all.csv'


@pytest.mark.parametrize('last, want', [('2026-12', '마지막 달 2026-12'),
                                        ('2027-01', '마지막 달 2027-01 · 2027년은 1개월치라 연 합계를 다른 해와 비교 금지')])
def test_last_month_text(last, want):
    assert _common.last_month_text(last) == want


def test_table_cols_follow_schema():
    cols = _common.table_cols('market_indicators')
    assert 'indicator_id' not in cols            # BIGSERIAL은 DB가 매김
    assert cols[:2] == ['country_code', 'metric']
    assert 'source_id' in _common.table_cols('sources', with_id=True)


def test_check_len_uses_schema_length():
    col, n = next(iter(_common.COL_LEN['rules'].items()))   # 설계의 VARCHAR(n) 열 하나
    _common.check_len('rules', {col: 'K' * n})
    with pytest.raises(_common.CheckError):
        _common.check_len('rules', {col: 'K' * (n + 1)})


REG = {'jurisdiction_code': 'EU', 'list_type': 'restricted', 'ref_no': '98', 'raw_name': 'Salicylic acid',
       'ingredient_id': 'ING00001', 'source_id': '3', 'leave_on_max_pct': '2'}


def test_reg_id_is_fixed_value():
    # 값이 바뀌면 이미 적재한 Neo4j 규제 노드와 끊기므로 계산 방법을 고치면 여기서 걸리게 함
    assert _common.reg_id(REG) == 'REG-EU-ad10bccbe3d6'


def test_reg_id_ignores_columns_that_get_corrected():
    assert _common.reg_id({**REG, 'ingredient_id': '', 'source_id': '9', 'leave_on_max_pct': ''}) == _common.reg_id(REG)
    assert _common.reg_id({**REG, 'raw_name': ' Salicylic\n acid '}) == _common.reg_id(REG)


@pytest.mark.parametrize('col, value', [('jurisdiction_code', 'UK'), ('list_type', 'preservative'), ('ref_no', '99'), ('raw_name', 'Salicylates')])
def test_reg_id_differs_by_key_columns(col, value):
    assert _common.reg_id({**REG, col: value}) != _common.reg_id(REG)


def test_reg_id_needs_name():
    with pytest.raises(_common.CheckError):
        _common.reg_id({**REG, 'raw_name': ' '})
