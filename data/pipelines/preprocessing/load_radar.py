# 피치 레이더 시연용 목업(JSON) → PostgreSQL 레이더 표 3개(radar_*) 적재 (이슈 #85)
# 실행(load_postgres.py로 국가를 먼저 넣은 뒤):
#   python -X utf8 load_radar.py [--psql "<psql 명령>"] [--file <목업 JSON>]
#   --psql : 접속 명령(load_postgres.py와 같음)
# 규칙:
#   - 세 표를 지우고 다시 넣음. 한 트랜잭션이라 하나라도 실패하면 아무것도 바뀌지 않음
#   - 시연용 표시(is_mock)가 없는 행이 있으면 멈춤(실제 판매 자료를 이 표에 넣지 않음)
#   - 현황 번호(radar_id)는 목업의 시장 순서 × 상황 순서로 1부터 매김
import csv
import io
import json
import os
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
from _common import HERE, _arg, check_len, require, table_cols
from load_postgres import PSQL_STDIN, _seq_fix

MOCK = os.path.join(HERE, "..", "..", "fixtures", "radar", "pitch_radar_mock.json")
TABLES = ("radar_scenarios", "radar_status", "radar_weekly")  # 외래키 순서(부모 먼저)


def status_row(radar_id, market, scenario, manufacturer):
    summary, events = scenario["summary"], scenario["events"]
    where = (market["market_id"], scenario["scenario_id"])
    require(scenario["is_mock"] is True, f"시연용 표시가 없음: {where}")
    require(len(events) <= 1, f"행사가 둘 이상이라 한 행에 넣을 수 없음: {where}")
    event = events[0] if events else {}
    return {
        "radar_id": radar_id,
        "country_code": market["country_iso3"],
        "product_type": market["product_type"],
        "scenario_id": scenario["scenario_id"],
        "description": scenario["description"],
        "current_week": summary["week"],
        "rating_change": summary["rating_change"],
        "signals": json.dumps(summary["radar"], ensure_ascii=False),
        "manufacturer_name": manufacturer,
        "lead_time_days": summary["lead_time_days"],
        "event_name": event.get("label"),
        "event_start_week": event.get("start_week"),
        "event_end_week": event.get("end_week"),
        "is_mock": "true",
    }


def rows(mock):
    """목업 → {테이블: 행 목록}. 상황 이름·순서가 시장마다 다르면 멈춤"""
    markets = [mock["markets"][m["market_id"]] for m in mock["market_index"]]
    require(markets, "목업에 시장이 없음")
    names = [(s["scenario_id"], s["scenario_name"]) for s in markets[0]["scenarios"]]
    out = {
        "radar_scenarios": [
            {"scenario_id": i, "name": n, "sort_order": k} for k, (i, n) in enumerate(names, 1)
        ],
        "radar_status": [],
        "radar_weekly": [],
    }
    weekly_cols = [c for c in table_cols("radar_weekly") if c != "radar_id"]
    manufacturer = mock["reorder"]["manufacturer_name"]
    for market in markets:
        got = [(s["scenario_id"], s["scenario_name"]) for s in market["scenarios"]]
        require(got == names, f"상황이 다른 시장과 다름: {market['market_id']} {got}")
        for scenario in market["scenarios"]:
            radar_id = len(out["radar_status"]) + 1
            out["radar_status"].append(status_row(radar_id, market, scenario, manufacturer))
            out["radar_weekly"] += [
                {"radar_id": radar_id} | {c: week[c] for c in weekly_cols}
                for week in scenario["weeks"]
            ]
    for table in TABLES:
        for row in out[table]:
            check_len(table, {c: v for c, v in row.items() if v is not None})
    return out


def script(data):
    """psql에 넣을 SQL. 값은 CSV로 흘려 넣는다(COPY … FROM STDIN)"""
    parts = ["\\set ON_ERROR_STOP on", "SET client_encoding = UTF8;"]
    parts += [f"DELETE FROM {t};" for t in reversed(TABLES)]
    for table in TABLES:
        cols = table_cols(table, with_id=True)
        body = io.StringIO()
        writer = csv.DictWriter(body, fieldnames=cols, lineterminator="\n")
        writer.writerows(data[table])
        parts.append(f"COPY {table} ({', '.join(cols)}) FROM STDIN WITH (FORMAT csv);")
        parts.append(body.getvalue() + "\\.")
    parts.append(_seq_fix("radar_status", "radar_id"))
    return "\n".join(parts) + "\n"


def main():
    with open(_arg("--file") or MOCK, encoding="utf-8") as f:
        data = rows(json.load(f))
    psql = shlex.split(_arg("--psql") or "psql")
    done = subprocess.run(psql + PSQL_STDIN, input=script(data).encode("utf-8"))
    if done.returncode != 0:
        raise SystemExit("적재 실패 — 바뀐 것 없음(한 트랜잭션). 위 psql 오류를 확인하세요")
    print("적재 완료: " + " · ".join(f"{t} {len(data[t])}행" for t in TABLES))


if __name__ == "__main__":
    main()
