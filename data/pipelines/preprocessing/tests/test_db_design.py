"""DB 설계 명세(schema_spec.py)의 연결이 맞는지 확인한다."""

import _common

SERIAL_TYPES = {"SERIAL": "INT", "BIGSERIAL": "BIGINT"}


def test_foreign_keys_match_target_type():
    """FK 열은 있는 열을 가리키고 타입·길이가 같다."""
    types = {
        f"{table[0]}.{column[0]}": SERIAL_TYPES.get(column[1], column[1])
        for table in _common._schema.T
        for column in table[4]
    }
    links = [
        (f"{table[0]}.{column[0]}", column[3])
        for table in _common._schema.T
        for column in table[4]
        if column[3]
    ]
    wrong = [(source, target) for source, target in links if types[source] != types.get(target)]
    assert links
    assert not wrong


def test_reference_tables_do_not_need_service_tables():
    """참조 표는 서비스 표보다 먼저 만들 수 있고, Django가 만드는 표는 서비스 표에 있다."""
    service = _common._schema.SERVICE
    wrong = [
        (table[0], column[3])
        for table in _common._schema.T
        for column in table[4]
        if table[0] not in service and column[3] and column[3].split(".")[0] in service
    ]
    assert not wrong
    assert _common._schema.DJANGO <= service


def test_unique_columns_exist():
    """중복 방지 기준의 열이 표에 있다."""
    columns = {table[0]: {column[0] for column in table[4]} for table in _common._schema.T}
    for table, keys, _ in _common._schema.UNIQUES:
        assert {key.strip() for key in keys.strip("()").split(",")} <= columns[table]


def test_allowed_values_point_to_real_columns():
    """허용 값 목록(VALUES)의 표와 열이 실제로 있다. 이름이 틀리면 SQL에서 CHECK가 조용히 빠진다."""
    columns = {table[0]: {column[0] for column in table[4]} for table in _common._schema.T}
    for table, values in _common._schema.VALUES.items():
        assert values.keys() <= columns[table]
        assert all(values.values())
