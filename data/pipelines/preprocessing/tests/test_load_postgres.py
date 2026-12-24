# load_postgres.py 테스트 — DB 없이 psql에 넣을 순서·글자만 본다 (실제 적재는 README의 로컬 Docker 시험으로 확인)
import io

import pytest

import load_postgres as lp
from _common import CheckError


@pytest.fixture
def out_dir(tmp_path):
    """적재 대상 CSV를 머리글 + 1행으로 만듦(열은 DB 설계 그대로, 줄 끝 CRLF = 결과 CSV와 같음)"""
    for fn, t in lp.LOAD:
        cols = [c[0] for c in lp._TABLES[t] if 'SERIAL' not in c[1] or t == 'sources']
        (tmp_path / fn).write_bytes((','.join(cols) + '\r\n' + ','.join('x' for _ in cols) + '\r\n').encode())
    return tmp_path


def sql_lines(parts):
    return [p for p in parts if isinstance(p, str)]


def test_delete_children_first_and_keep_upsert_tables(out_dir):
    deletes = [p for p in sql_lines(lp.script(out_dir)) if p.startswith('DELETE')]
    order = [d.split()[2].rstrip(';') for d in deletes]
    assert order.index('ingredient_co_use') < order.index('ingredients') < len(order)
    assert order.index('evidence') < order.index('papers')
    assert order.index('regulations') < order.index('ingredients')
    assert not any(t in order for t in lp.UPSERT)   # countries·sources는 지우지 않고 덮어씀


def test_aliases_and_evidence_follow_their_parents(out_dir):
    parts = sql_lines(lp.script(out_dir))
    copies = [p.split()[1].removeprefix('_stage_') for p in parts if p.startswith('COPY')]
    deletes = [p.split()[2].rstrip(';') for p in parts if p.startswith('DELETE')]
    for child, parent in (('ingredient_aliases', 'ingredients'), ('evidence', 'ingredients'), ('evidence', 'papers')):
        assert copies.index(parent) < copies.index(child) and deletes.index(child) < deletes.index(parent)


def test_market_indicators_keeps_forecast_rows(out_dir):
    assert 'DELETE FROM market_indicators WHERE model_version IS NULL;' in sql_lines(lp.script(out_dir))


@pytest.mark.parametrize('table, key', lp.SYNC.items())
def test_sync_tables_keep_ids(out_dir, table, key):
    """번호가 있는 행은 고치기만 하고, CSV에서 빠진 행만 지움(제조사 추천이 가리켜도 다시 적재할 수 있게)"""
    parts = sql_lines(lp.script(out_dir))
    assert [p for p in parts if p.startswith(f'DELETE FROM {table}')] == [
        f'DELETE FROM {table} WHERE {key} NOT IN (SELECT {key} FROM _stage_{table});']
    ins = next(p for p in parts if p.startswith(f'INSERT INTO {table} '))
    assert f'ON CONFLICT ({key}) DO UPDATE SET' in ins and f'{key} = EXCLUDED' not in ins and 'manufacturer_id' not in ins


def test_no_cascade(out_dir):
    assert not any('CASCADE' in p.upper() or 'TRUNCATE' in p.upper() for p in sql_lines(lp.script(out_dir)))


def test_upsert_sources_by_primary_key(out_dir):
    ins = [p for p in sql_lines(lp.script(out_dir)) if p.startswith('INSERT INTO sources')]
    assert len(ins) == 1 and 'ON CONFLICT (source_id) DO UPDATE SET' in ins[0] and 'source_id = EXCLUDED' not in ins[0]


def test_sequences_fixed_after_load(out_dir):
    parts = sql_lines(lp.script(out_dir))
    last_copy = max(i for i, p in enumerate(parts) if p.startswith('COPY'))
    assert any('setval' in p for p in parts[last_copy:])   # 적재 뒤에도 맞춤(지운 뒤 맞추는 것과 같은 글자)
    assert any("pg_get_serial_sequence('sources', 'source_id')" in p for p in parts)


def test_schema_sql_goes_first(out_dir):
    parts = lp.script(out_dir, 'CREATE TABLE t (a int);')
    assert parts.index('CREATE TABLE t (a int);') < min(i for i, p in enumerate(parts) if isinstance(p, str) and p.startswith('DELETE'))


def test_unknown_column_stops(out_dir):
    (out_dir / 'rules.csv').write_text('rule_id,없는열\r\nx,y\r\n', encoding='utf-8')
    with pytest.raises(CheckError):
        lp.script(out_dir)


def test_missing_file_stops(out_dir):
    (out_dir / 'papers.csv').unlink()
    with pytest.raises(CheckError):
        lp.script(out_dir)


@pytest.mark.parametrize('body, nl', [(b'a,b\r\n1,2\r\n', b'\r\n'), (b'a,b\n1,2', b'\n'), (b'\xef\xbb\xbfa,b\r\n1,2', b'\r\n')])
def test_stream_end_marker_matches_line_ending(tmp_path, body, nl):
    """CSV와 다른 줄바꿈의 끝 표시는 COPY가 '따옴표 없는 줄바꿈' 오류로 멈춤(2026-12-22 시험 적재)"""
    f = tmp_path / 'x.csv'
    f.write_bytes(body)
    buf = io.BytesIO()
    lp.stream(['COPY t FROM STDIN;', ('file', str(f))], buf)
    out = buf.getvalue()
    assert out.endswith(nl + b'\\.' + nl)
    assert b'\xef\xbb\xbf' not in out
