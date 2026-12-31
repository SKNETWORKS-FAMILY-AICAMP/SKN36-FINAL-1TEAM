"""적재 공통 도구: 임시 표 COPY 후 UPSERT, 원본 파일 등록, 실행 이력.

pipeline_run·data_source·source_file 은 두 담당자가 함께 쓰는 표다.
공통 적재 모듈이 정해지면 이 파일만 바꾸면 되도록 datasets.py 와 나눠 두었다.
"""

import hashlib
import uuid

from psycopg import sql


def table_id(name):
    return sql.Identifier(*name.split("."))


def copy_temp(cur, table, rows, columns):
    """본 표와 같은 타입의 임시 표를 만들어 COPY 한다. 제약은 본 표에 넣을 때 검사된다."""
    temp = sql.Identifier("tmp_" + table.replace(".", "_"))
    names = sql.SQL(", ").join(map(sql.Identifier, columns))
    cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(temp))
    cur.execute(
        sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} WITH NO DATA").format(
            temp, names, table_id(table)
        )
    )
    with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(temp, names)) as copy:
        for row in rows:
            copy.write_row([row[column] for column in columns])
    return temp


def upsert(cur, table, rows, conflict, *, keep=("load_run_id",)):
    """새 행과 값이 바뀐 행만 쓴다. keep 열만 다르면 그대로 둔다. 쓴 행 수를 돌려준다."""
    if not rows:
        return 0
    columns = list(rows[0])
    temp = copy_temp(cur, table, rows, columns)
    names = sql.SQL(", ").join(map(sql.Identifier, columns))
    updates = [c for c in columns if c not in conflict]
    compared = [c for c in updates if c not in keep]
    action = sql.SQL("DO NOTHING")
    if compared:
        action = sql.SQL("DO UPDATE SET {} WHERE ({}) IS DISTINCT FROM ({})").format(
            sql.SQL(", ").join(
                sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in updates
            ),
            sql.SQL(", ").join(sql.SQL("t.{}").format(sql.Identifier(c)) for c in compared),
            sql.SQL(", ").join(sql.SQL("EXCLUDED.{}").format(sql.Identifier(c)) for c in compared),
        )
    cur.execute(
        sql.SQL("INSERT INTO {} AS t ({}) SELECT {} FROM {} ON CONFLICT ({}) {}").format(
            table_id(table),
            names,
            names,
            temp,
            sql.SQL(", ").join(map(sql.Identifier, conflict)),
            action,
        )
    )
    return cur.rowcount


def delete_missing(cur, table, rows, key, scope):
    """scope 열의 값이 같은 행 가운데 이번 입력에 없는 것을 지운다(파생 데이터 교체용)."""
    if not rows:
        return 0
    temp = copy_temp(cur, table, rows, list(dict.fromkeys([*key, scope])))
    cur.execute(
        sql.SQL(
            "DELETE FROM {table} t WHERE t.{scope} IN (SELECT {scope} FROM {temp}) "
            "AND NOT EXISTS (SELECT 1 FROM {temp} n WHERE {match})"
        ).format(
            table=table_id(table),
            temp=temp,
            scope=sql.Identifier(scope),
            match=sql.SQL(" AND ").join(
                sql.SQL("n.{0} = t.{0}").format(sql.Identifier(c)) for c in key
            ),
        )
    )
    return cur.rowcount


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register_source(cur, source):
    """data_source 를 넣고 번호를 돌려준다. 이미 있으면 사람이 적은 이용 조건을 덮어쓰지 않는다."""
    columns = list(source)
    cur.execute(
        sql.SQL(
            "INSERT INTO data_source ({}) VALUES ({}) ON CONFLICT (source_code) DO NOTHING"
        ).format(
            sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        ),
        list(source.values()),
    )
    cur.execute(
        "SELECT data_source_id FROM data_source WHERE source_code = %s", (source["source_code"],)
    )
    return cur.fetchone()[0]


def register_file(cur, data_source_id, root, relative_path):
    """원본이나 전달 파일 1개를 등록하고 번호를 돌려준다. 폴더는 해시가 없다."""
    path = root / relative_path
    if not path.exists():
        raise FileNotFoundError(f"원본을 찾을 수 없습니다: {relative_path}")
    digest = file_sha256(path) if path.is_file() else None
    key = relative_path.rstrip("/")
    # 전처리 파일은 경로가 같고 내용이 바뀌므로 해시를 붙여 버전을 구분한다
    if key.startswith("전처리/") and digest:
        key = f"{key}@{digest[:12]}"
    cur.execute(
        "SELECT source_file_id FROM source_file WHERE source_key = %s "
        "OR (data_source_id = %s AND sha256 = %s)",
        (key, data_source_id, digest),
    )
    found = cur.fetchone()
    if found:
        return found[0]
    cur.execute(
        "INSERT INTO source_file (data_source_id, source_key, sha256, storage_uri) "
        "VALUES (%s, %s, %s, %s) RETURNING source_file_id",
        (data_source_id, key, digest, relative_path),
    )
    return cur.fetchone()[0]


def run_dataset(
    conn,
    dataset_code,
    output_version,
    load,
    *,
    batch_id=None,
    code_version=None,
    reason="manual",
    parent=None,
):
    """데이터 1종을 한 트랜잭션으로 적재한다. 실패해도 실행 이력은 남는다.

    load(cur, run_id) 는 (읽은 건수, 새로 넣거나 고친 건수)를 돌려준다.
    conn 은 autocommit 이어야 한다.
    """
    batch_id = batch_id or uuid.uuid4()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM pipeline_run WHERE dataset_code = %s AND stage = 'load' "
            "AND status = 'success' AND output_version = %s "
            "AND pipeline_run_id = (SELECT max(pipeline_run_id) FROM pipeline_run "
            "WHERE dataset_code = %s AND stage = 'load' AND status = 'success')",
            (dataset_code, output_version, dataset_code),
        )
        if cur.fetchone():
            return None
        cur.execute(
            "INSERT INTO pipeline_run "
            "(batch_id, dataset_code, stage, run_reason, output_version, code_version, "
            "parent_run_id) VALUES (%s, %s, 'load', %s, %s, %s, %s) RETURNING pipeline_run_id",
            (batch_id, dataset_code, reason, output_version, code_version, parent),
        )
        run_id = cur.fetchone()[0]
        try:
            with conn.transaction():
                read, written = load(cur, run_id)
        except Exception as error:
            cur.execute(
                "UPDATE pipeline_run SET status = 'failed', finished_at = now(), "
                "error_summary = %s WHERE pipeline_run_id = %s",
                (f"{type(error).__name__}: {error}"[:2000], run_id),
            )
            raise
        cur.execute(
            "UPDATE pipeline_run SET status = 'success', finished_at = now(), "
            "input_count = %s, loaded_count = %s WHERE pipeline_run_id = %s",
            (read, written, run_id),
        )
    return read, written
