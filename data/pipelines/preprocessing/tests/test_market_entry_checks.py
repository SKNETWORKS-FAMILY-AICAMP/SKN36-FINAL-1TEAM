# 15_market_entry_checks.py 테스트 — 합성 데이터로 대상 국가·금액 빈칸·출처 연결을 본다 (원본 데이터 없이)
import csv
import os
import subprocess
import sys

import pytest
from _common import table_cols

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAW = '원본데이터/규제원문/kr_law/화장품법_시행규칙_시행20261127.xml'
HEAD = ['ISO3', '기관', '검토할 항목', '통화', '공개금액', '적용범위', '출처']
ROWS = [
    ['USA', '기관A', '등록 확인', 'USD', '0', '등록 수수료만', 'https://example.com/a#page=1'],
    ['CAN', '기관B', '통지 확인', '', '', '', 'https://example.com/b'],
    ['KOR', '기관C', '규정 작성', 'KRW', '', '수수료 없음', f'시행규칙 · {LAW} · https://example.com/법령'],
]


def put(path, head, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows([head, *rows])


def run(tmp_path, rows, countries=('USA', 'KOR')):
    (tmp_path / '원본데이터').mkdir()
    put(tmp_path / '가공데이터_수집단계초안' / '비용' / 'entry.csv', HEAD, rows)
    put(tmp_path / 'countries.csv', ['country_code'], [[c] for c in countries])
    put(tmp_path / 'sources.csv', ['source_id', 'name', 'file_path', 'checked_at'],
        [['1', '화장품법 시행규칙', LAW, '2026-12-17'], ['2', 'FDA, JETRO, GOV.UK 등', '', '2026-12-16']])
    done = subprocess.run([sys.executable, '-X', 'utf8', os.path.join(HERE, '15_market_entry_checks.py'),
                           '--data-dir', str(tmp_path), '--out-dir', str(tmp_path)],
                          capture_output=True, text=True, encoding='utf-8')
    path = tmp_path / 'market_entry_checks.csv'
    if not path.exists():
        return done, None
    with open(path, encoding='utf-8', newline='') as f:
        return done, list(csv.DictReader(f))


def test_target_countries_fee_and_source(tmp_path):
    done, rows = run(tmp_path, ROWS)
    assert done.returncode == 0, done.stderr[-300:]
    assert list(rows[0]) == table_cols('market_entry_checks')
    usa, kor = rows   # 캐나다는 대상 국가가 아니라 빠짐
    assert (usa['country_code'], usa['fee_amount'], usa['currency']) == ('USA', '0', 'USD')   # 공개 금액 0은 그대로
    assert (kor['fee_amount'], kor['currency'], kor['fee_note']) == ('', '', '수수료 없음')      # 빈칸을 0으로 채우지 않음
    assert (usa['source_id'], usa['checked_at']) == ('2', '2026-12-16')
    assert (kor['source_id'], kor['checked_at'], kor['official_url']) == ('1', '2026-12-17', 'https://example.com/법령')


def test_stops_when_target_country_has_no_row(tmp_path):
    done, rows = run(tmp_path, ROWS, countries=('USA', 'KOR', 'JPN'))
    assert rows is None and 'JPN' in done.stderr


def test_stops_on_unlisted_country(tmp_path):
    done, rows = run(tmp_path, [*ROWS, ['CHN', '기관D', '확인', '', '', '', 'https://example.com/d']])
    assert rows is None and 'CHN' in done.stderr


@pytest.mark.parametrize('row, reason', [
    (['USA', '기관A', '둘째 항목', '', '5', '', 'https://example.com/a'], '통화가 없음'),
    (['USA', '기관A', '둘째 항목', 'USD', '약 5', '', 'https://example.com/a'], '숫자가 아님'),
    (['USA', '기관A', '둘째 항목', '', '', '', '주소 없음'], '주소가 하나가 아님'),
    (['USA', '기관A', '등록 확인', '', '', '', 'https://example.com/a'], '항목 중복'),
    (['KOR', '기관C', '둘째 항목', '', '', '', 'https://example.com/법령'], '시행규칙이 아님'),
])
def test_stops_on_bad_row(tmp_path, row, reason):
    done, rows = run(tmp_path, [*ROWS, row])
    assert rows is None and reason in done.stderr
