# verify_outputs.py 테스트 — 잘못된 결과 파일에서 오류로 중단되지 않고 '실패' 목록으로 알리는지 (데이터 없이)
import os
import subprocess
import sys

import pytest

import load_postgres as lp
from _common import table_cols

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def verify(tmp_path, change):
    """머리글만 있는 결과 13개를 만들고 change의 파일만 내용을 바꿔 검증을 실행"""
    (tmp_path / '원본데이터').mkdir()
    for fn, table in lp.LOAD:
        (tmp_path / fn).write_text(change.get(fn, ','.join(table_cols(table)) + '\n'), encoding='utf-8')
    return subprocess.run([sys.executable, '-X', 'utf8', os.path.join(HERE, 'verify_outputs.py'),
                           '--data-dir', str(tmp_path), '--out-dir', str(tmp_path)],
                          capture_output=True, text=True, encoding='utf-8')


def test_every_header_only_file_is_listed(tmp_path):
    out = verify(tmp_path, {}).stdout
    assert [fn for fn, _ in lp.LOAD if f'✗ {fn}: 행 없음' not in out] == []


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
    rows = [','.join(pid if c == 'paper_id' else 'x' for c in cols) for pid in ('PMC1', 'PMID2', '10.1111/a')]
    out = verify(tmp_path, {'papers.csv': '\n'.join([','.join(cols), *rows]) + '\n'}).stdout
    assert "paper_id 형식이 PMC+숫자·PMID+숫자가 아님 1개 (예: ['10.1111/a'])" in out
