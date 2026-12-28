# 전처리 결과 → PostgreSQL 적재 (참조 데이터 16개 테이블) — 2026-12-22 시험 적재 후 정리(이슈 #22)
# 실행 순서(README '실행'과 같음): 01~12 → apply_* 3개 → 26·27·13·15·17·22·25·29 → verify_outputs.py
# 검증을 통과한 뒤 아래 명령으로 적재:
#   python -X utf8 load_postgres.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>] [--psql "<psql 명령>"] [--schema <fitch_schema.sql>]
#   --psql   : 접속 명령(기본 'psql', 접속 정보는 PGHOST·PGPORT·PGUSER·PGDATABASE·PGPASSWORD 환경변수)
#              로컬 Docker 예: --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch"
#   --schema : 빈 DB면 설계 SQL(../db_design/build_db_design.py가 만듦)로 테이블부터 만듦
# 규칙:
#   - 한 트랜잭션: 하나라도 실패하면 아무것도 바뀌지 않음(psql -1 + ON_ERROR_STOP)
#   - 파이썬 표준 라이브러리만 씀. CSV는 psql 표준 입력으로 흘려 넣음(COPY FROM STDIN) → DB 서버가 파일 경로를 몰라도 됨
#   - countries·sources는 번호를 바꾸지 않고 덮어씀(UPSERT): 다른 곳(ML 예측 행·서비스 테이블)이 가리키고 있어도 됨
#   - ingredients·manufacturers는 번호를 유지하며 갱신(SYNC): 성분 ID·업체명이 같으면 고치고, 새 행은 더하고, CSV에서 빠진 행만 지움
#     → 서비스 테이블(제조사 추천 등)이 가리켜도 다시 적재할 수 있음. 가리키는 행이 CSV에서 빠졌으면 멈춤 (이슈 #85)
#   - 나머지는 지우고 다시 넣음. CASCADE를 쓰지 않으므로 가리키는 행이 있으면 지우지 않고 멈춤
#     market_indicators는 실적·관측 행(model_version 없음)만 지움 — ML 예측 행은 따로 적재하므로 남김
#   - 자동 번호(SERIAL)는 지운 뒤 '남은 최댓값 + 1'부터, 적재 뒤 최댓값으로 맞춤
#     (2026-12-22 시험 적재: sources는 CSV에 번호가 있어 시퀀스가 1에 머물러 다음 INSERT가 중복 오류였고,
#      다시 적재하면 regulations 번호가 이어서 늘어났음)
#   - 결과 CSV에만 있는 열(schema_spec.CSV_ONLY)은 임시 표까지만 읽고 테이블에는 넣지 않음
#   - 2026-12-22: ingredient_aliases(별칭)·evidence(논문 근거 문장) 추가
import csv, os, re, subprocess
from decimal import Decimal
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import _TABLES, DB_COLS, _arg, paths, psql_command, rd, require

# (결과 파일, 테이블) — 외래키 순서(부모 먼저). 지울 때는 거꾸로
LOAD = [('countries.csv', 'countries'), ('sources.csv', 'sources'), ('ingredients.csv', 'ingredients'),
        ('ingredient_aliases.csv', 'ingredient_aliases'),
        ('regulations.csv', 'regulations'), ('rules.csv', 'rules'), ('papers.csv', 'papers'), ('evidence.csv', 'evidence'),
        ('market_export.csv', 'market_indicators'), ('market_indicators.csv', 'market_indicators'),
        ('market_extra.csv', 'market_indicators'), ('ingredient_market.csv', 'ingredient_market'),
        ('manufacturers.csv', 'manufacturers'), ('product_type_ingredients.csv', 'product_type_ingredients'),
        ('ingredient_co_use.csv', 'ingredient_co_use'), ('market_entry_checks.csv', 'market_entry_checks'),
        ('ingredient_related.csv', 'ingredient_related'),
        ('price_bands.csv', 'price_bands'), ('review_topics.csv', 'review_topics')]
UPSERT = ('countries', 'sources')
SYNC = {'ingredients': 'ingredient_id', 'manufacturers': 'name'}   # {테이블: 같은 행인지 보는 열(UNIQUE)}
KEEP_WHERE = {'market_indicators': 'model_version IS NULL'}   # 이 조건의 행만 지움


def header(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return next(csv.reader(f))


def count_rows(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return sum(1 for _ in csv.reader(f)) - 1


def pk_cols(table):
    return [c[0] for c in _TABLES[table] if c[2]]


def serial_cols(table):
    return [c[0] for c in _TABLES[table] if 'SERIAL' in c[1]]


def tables():
    return list(dict.fromkeys(t for _, t in LOAD))


def _seq_fix(table, col):
    seq = f"pg_get_serial_sequence('{table}', '{col}')"
    return f'SELECT setval({seq}, COALESCE((SELECT max({col}) FROM {table}), 0) + 1, false);'


def rounded_values(table, rows):
    """DB의 소수 자릿수를 넘어 반올림될 값: [(열, 값)]. PostgreSQL은 알리지 않고 반올림한다"""
    scale = {c[0]: int(m.group(1)) for c in _TABLES[table] for m in [re.fullmatch(r'NUMERIC\(\d+,(\d+)\)', c[1])] if m}
    return [(c, r[c]) for r in rows for c in scale if r.get(c) and -Decimal(r[c]).normalize().as_tuple().exponent > scale[c]]


def script(out_dir, schema_sql=None):
    """psql에 넣을 순서: 글자(SQL) 또는 ('file', 경로)(그 CSV 내용 + 끝 표시 '\\.'를 그대로 흘림)"""
    parts = ['\\set ON_ERROR_STOP on', 'SET client_encoding = UTF8;']
    if schema_sql:
        parts.append(schema_sql)
    for t in reversed(tables()):
        if t in UPSERT or t in SYNC:
            continue
        parts.append(f'DELETE FROM {t}' + (f' WHERE {KEEP_WHERE[t]}' if t in KEEP_WHERE else '') + ';')
    for t in tables():
        parts += [_seq_fix(t, c) for c in serial_cols(t)]
    for fn, t in LOAD:
        path = os.path.join(out_dir, fn)
        require(os.path.exists(path), f'결과 파일 없음: {path}')
        cols = header(path)
        unknown = [c for c in cols if c not in {x[0] for x in _TABLES[t]}]
        require(not unknown, f'{fn}: 설계({t})에 없는 열 {unknown}')
        db_cols = [c for c in cols if c in DB_COLS[t]]
        csv_only = [c for c in cols if c not in DB_COLS[t]]
        require(not csv_only or t in UPSERT or t in SYNC, f'{fn}: 임시 표를 거치지 않는 테이블에 CSV에만 있는 열 {csv_only}')
        col_list = ', '.join(db_cols)
        if t in UPSERT or t in SYNC:
            key = [SYNC[t]] if t in SYNC else pk_cols(t)
            sets = ', '.join(f'{c} = EXCLUDED.{c}' for c in db_cols if c not in key)
            # 자동 번호 기본값은 복사하지 않음: 임시 표가 번호를 먼저 써서 실제 번호가 뒤로 밀림
            parts.append(f'CREATE TEMP TABLE _stage_{t} ON COMMIT DROP AS SELECT {", ".join(db_cols + [f"NULL::text AS {c}" for c in csv_only])} FROM {t} WITH NO DATA;')
            parts.append(f'COPY _stage_{t} ({", ".join(cols)}) FROM STDIN WITH (FORMAT csv, HEADER true);')
            parts.append(('file', path))
            if t in SYNC:   # 빠진 행을 먼저 지워야 사업자번호가 같은 업체의 이름이 바뀌어도 UNIQUE에 걸리지 않음
                parts.append(f'DELETE FROM {t} WHERE {key[0]} NOT IN (SELECT {key[0]} FROM _stage_{t});')
            parts.append(f'INSERT INTO {t} ({col_list}) SELECT {col_list} FROM _stage_{t} '
                         f'ON CONFLICT ({", ".join(key)}) DO UPDATE SET {sets};')
        else:
            parts.append(f'COPY {t} ({col_list}) FROM STDIN WITH (FORMAT csv, HEADER true);')
            parts.append(('file', path))
    for t in tables():
        parts += [_seq_fix(t, c) for c in serial_cols(t)]
    return parts


def stream(parts, out):
    """script() 결과를 바이트로 써 넣음. CSV는 앞 BOM을 빼고, 끝 표시 '\\.'를 CSV와 같은 줄바꿈으로 붙임
    (2026-12-22 시험 적재: 결과 CSV는 줄 끝이 CRLF라 LF만 쓴 끝 표시를 COPY가 '따옴표 없는 줄바꿈'으로 보고 멈췄음)"""
    for p in parts:
        if isinstance(p, tuple):
            with open(p[1], 'rb') as f:
                data = f.read()
            data = data[3:] if data.startswith(b'\xef\xbb\xbf') else data
            nl = b'\r\n' if b'\r\n' in data[:65536] else b'\n'
            if data and not data.endswith(b'\n'):
                data += nl
            out.write(data + b'\\.' + nl)
        else:
            out.write(p.encode('utf-8') + b'\n')


def expected_counts(out_dir):
    want = {}
    for fn, t in LOAD:
        want[t] = want.get(t, 0) + count_rows(os.path.join(out_dir, fn))
    return want


def count_sql():
    return ' UNION ALL '.join(f"SELECT '{t}', count(*) FROM {t}" + (f' WHERE {KEEP_WHERE[t]}' if t in KEEP_WHERE else '')
                              for t in tables()) + ';'


PSQL_STDIN = ['-q', '-1', '-v', 'ON_ERROR_STOP=1', '-f', '-']   # 표준 입력을 한 트랜잭션으로 실행(load_forecast.py도 씀)


def main():
    out_dir = paths()['OUT']
    psql = psql_command()
    schema_path = _arg('--schema')
    schema_sql = None
    if schema_path:
        with open(schema_path, encoding='utf-8') as f:
            schema_sql = f.read()
    for fn, t in LOAD:
        lost = rounded_values(t, rd(os.path.join(out_dir, fn)))
        require(not lost, f'{fn}: DB에 넣으면 반올림되는 값 {len(lost)}개 {lost[:3]}. 설계의 소수 자릿수를 늘리세요')
    parts = script(out_dir, schema_sql)
    want = expected_counts(out_dir)
    proc = subprocess.Popen(psql + PSQL_STDIN, stdin=subprocess.PIPE)
    try:
        stream(parts, proc.stdin)
        proc.stdin.close()
    except BrokenPipeError:   # psql이 오류로 먼저 끝남 → 아래에서 실패로 알림
        pass
    if proc.wait() != 0:
        raise SystemExit('적재 실패 — 바뀐 것 없음(한 트랜잭션). 위 psql 오류를 확인하세요')
    got = subprocess.run(psql + ['-At', '-F', '|', '-c', count_sql()], capture_output=True, text=True, encoding='utf-8', check=True).stdout
    got = {t: int(n) for t, n in (line.split('|') for line in got.split() if '|' in line)}
    bad = []
    for t, n in want.items():
        # countries·sources는 덮어쓰기라 DB에 CSV에 없는 행이 더 있을 수 있음(지우지 않음)
        ok = got.get(t, -1) >= n if t in UPSERT else got.get(t) == n
        print(f'{t:26} CSV {n:>7}행 · DB {got.get(t, "-"):>7}행' + ('' if ok else '  ✗'))
        if not ok: bad.append(t)
    if bad:
        raise SystemExit(f'행 수가 다른 테이블 {bad}')
    print('\n적재 완료')


if __name__ == '__main__':
    main()
