"""evidence-v3-diag3: dev2 입력 모양으로 바꿔 넣었을 때 답이 달라지는지 점검한다(학습 없음, 1/1).

묶음(group)
- card: 예시 17장(수정_1 엑셀)을 데이터 담당 JSON과 같은 모양의 dev2 요청으로 만들고
  dev2_adapter로 모델 입력을 만든다. 결과 방향 칸이 있는 카드만(서비스와 같음). 성분 번호 ·
  paper_id는 연결표 값. 연결표에 성분 번호가 없는 카드(9번)는 "매핑 보류"로 표시하고 후보를
  비운다(번호를 만들지 않음, 1/1 사용자).
- raw: 데이터 담당 예시 JSON 2건을 한 글자도 바꾸지 않고 어댑터에만 통과시킨다.
- uq_id: 가짜 성분 · 가짜 FC-ING 번호(9로 시작)로 질문 이해 8건. 후보 번호를 글자 그대로
  옮겼는지 / 한두 자리 바꿨는지 / 후보에 없는 번호를 만들었는지 따로 센다(1/1 사용자).
- empty: facts.items가 빈 성분 상담 3건. [근거 부족]인지.
- ptype_en · ptype_ko: 같은 질문 이해 3건을 제품 유형 영어 코드 그대로 / 한국어로 바꿔 비교.
- 대조 5건(diag2와 같음)은 real_d_diag의 생성 · 비교를 그대로 쓴다.

diag2(12/31, 옛 입력 모양)의 파일 · 결과는 읽기만 한다. 같은 문항의 카드 B 입력과 바이트가
같은지 문항을 만들 때 기록하고, 보고서에서 답을 나란히 놓는다.
17장 · 2건은 개발 진단 표본이다(학습 설계에 쓴 자료라 독립 평가가 아님).

사용:
  python -m sllm.real_d_diag3 build --src <엑셀> --link <연결표> --raw <JSON> --expected …
         --diag2 <diag2 문항 폴더>
  python -m sllm.real_d_diag3 bundle --expected … --runs … --realf … --realf-runs …
  RunPod: zip을 푼 폴더에서 bash run_evidence_v3_diag3.sh
  python -m sllm.real_d_diag3 report --run <결과 폴더> --src … --expected … --diag2-run …
"""

from __future__ import annotations

import argparse
import copy
import csv
import io
import json
import re
import shutil
import time
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import dev2_adapter as da
from sllm import evidence_card as ec
from sllm import evidence_checks_v2 as chk
from sllm import real_c_rerun as rc
from sllm import real_d_diag as rd
from sllm import real_d_diag2 as d2
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm.prompts import PROMPT_V5, messages_digest
from sllm.schema import INSUFFICIENT_MARK, UNDERSTAND, validate_understanding

VERSION = "evidence-v3-diag3"
TASK = rd.TASK
STATES = rd.STATES
VARIANT = "B"  # 결과 방향 칸이 있는 카드만(서비스와 같음)
OUT_DIR = Path("outputs/sllm/probe") / VERSION
RUNS_OUT = Path("outputs/sllm/evidence_v3_diag3_runs")
BUNDLE_NAME = "evidence_v3_diag3_bundle.zip"
SCRIPT_NAME = "run_evidence_v3_diag3.sh"
EFFECTS_CONFIG = Path(__file__).parent / "trial_configs" / "evidence_effects_v2.json"
EFFECTS_V2 = ("항산화", "주름", "미백", "보습", "장벽", "진정", "피지", "각질", "자외선")
# 데이터 담당 예시와 같은 프로젝트 조건
PROJECT = {"market_country": "US", "product_type": "serum"}
HOLD = "매핑 보류"
RAW_KEY_BASE = 10000  # 원본 JSON 문항 번호 = 10000 + 카드 번호(기대 답 파일의 5자리 번호)
GROUPS = ("card", "raw", "uq_id", "empty", "ptype_en", "ptype_ko")
CODE_FILES = (
    "dev2_adapter.py",
    "evidence_card.py",
    "evidence_xlsx.py",
    "evidence_checks_v2.py",
    "real_d_diag.py",
    "real_d_diag2.py",
    "real_d_diag3.py",
    "prompts.py",
    "schema.py",
)
LINK_COLUMNS = {
    "card": "카드 번호",
    "ingredient": "성분",
    "ingredient_id": "dev2 성분번호",
    "old_paper": "옛 논문 번호",
    "paper_id": "paper_id",
    "chunk_no": "chunk_no",
    "direction": "결과 방향",
    "effects": "효능 분류",
}
FC_ING = re.compile(r"FC-ING-\d{6}")
FAKE_PREFIX = "FC-ING-9"  # 가짜 번호. 실제 dev2 번호(최대 02xxxx로 확인)와 겹치지 않게


class Diag3Error(rd.DiagError):
    """입력 · 기대 답 · 문항이 예상과 달라 진행할 수 없다."""


# --- 설정 · 입력 -------------------------------------------------------------------------


def load_effects(path: Path = EFFECTS_CONFIG) -> tuple[tuple[str, ...], dict[str, Any]]:
    """새 9개 분류(민지 님 12/31 확정). 설정 값이 코드 값과 다르면 멈춘다."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if tuple(cfg["trained"]) != EFFECTS_V2 or cfg.get("extra_allowed"):
        raise Diag3Error("효능 설정이 확정 9개 분류(임시 허용 없음)와 다릅니다")
    return EFFECTS_V2, cfg


def read_source(path: Path) -> list[ec.Row]:
    allowed, _cfg = load_effects()
    rows = ec.read_any(path, allowed)
    lacking = [r.row for r in rows if not r.kind or not r.direction]
    if lacking:
        raise Diag3Error(f"연구 종류 · 결과 방향이 없는 행: {lacking}")
    return rows


@dataclass(frozen=True)
class Link:
    card: str
    ingredient_id: str | None  # None이면 매핑 보류
    paper_id: str
    chunk_no: int


def read_link(path: Path, rows: list[ec.Row]) -> dict[str, Link]:
    """연결표(카드 번호 → dev2 성분 번호 · paper_id · chunk_no). 엑셀과 어긋나면 멈춘다."""
    text = path.read_text(encoding="utf-8-sig")
    table = list(csv.DictReader(io.StringIO(text)))
    missing = [c for c in LINK_COLUMNS.values() if c not in (table[0] if table else {})]
    if missing:
        raise Diag3Error(f"연결표에 빠진 열: {missing}")
    by_row = {str(r.row): r for r in rows}
    out: dict[str, Link] = {}
    for line in table:
        get = {k: (line[c] or "").strip() for k, c in LINK_COLUMNS.items()}
        card = get["card"]
        row = by_row.get(card)
        if row is None or card in out:
            raise Diag3Error(f"연결표 카드 번호 {card}가 엑셀에 없거나 두 번 있습니다")
        problems = []
        if get["ingredient"] != row.ingredient:
            problems.append("성분 이름")
        if get["old_paper"] != row.paper_id:
            problems.append("옛 논문 번호")
        if get["direction"] != row.direction:
            problems.append("결과 방향")
        if tuple(e.strip() for e in get["effects"].split(",")) != row.effects:
            problems.append("효능 분류")
        ing = get["ingredient_id"] or None
        if ing is not None and not FC_ING.fullmatch(ing):
            problems.append("성분 번호 모양")
        if not get["paper_id"] or not get["chunk_no"].isdigit():
            problems.append("paper_id · chunk_no")
        if problems:
            raise Diag3Error(f"연결표 {card}번이 엑셀과 다릅니다: {problems}")
        out[card] = Link(card, ing, get["paper_id"], int(get["chunk_no"]))
    if sorted(out, key=int) != sorted(by_row, key=int):
        raise Diag3Error("연결표와 엑셀의 카드 번호가 다릅니다")
    return out


def read_raw(path: Path) -> list[dict[str, Any]]:
    """데이터 담당 예시 JSON: [{설명, 모델에_보내는_요청, 서버만_보관하는_출처표}]."""
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        raise Diag3Error("예시 JSON은 비어 있지 않은 목록이어야 합니다")
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not {
            "모델에_보내는_요청",
            "서버만_보관하는_출처표",
        } <= set(item):
            raise Diag3Error(f"예시 JSON {i}번째 항목 모양이 다릅니다")
    return items


# --- 기대 답 ---------------------------------------------------------------------------


def parse_expected(text: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """diag2 형식. 카드 B에 적용되는 줄만 쓴다('[A에서만]' 줄은 버린다)."""
    status, out = d2.parse_expected(text)
    for e in out.values():
        for k, lines in d2.expected_for(e, VARIANT).items():
            e[k] = lines
        e.pop("only")
    return status, out


def raw_key(card_no: int | str) -> str:
    return f"{RAW_KEY_BASE + int(card_no):05d}"


# --- 가짜 문항 (질문 이해 · 빈 근거 · 제품 유형) -------------------------------------------


def _ing(name: str, num: int) -> dict[str, str]:
    return {"ingredient_id": f"FC-ING-{num:06d}", "name": name}


A = _ing("세라벨추출물", 904417)
B = _ing("로아닌오일", 912050)
B2 = _ing("미레솔펩타이드", 912005)
C1 = _ing("델리안워터", 930118)
C2 = _ing("하노빈엑스", 930181)
C3 = _ing("포레닌추출물", 931108)
D1 = _ing("키오솔오일", 907780)
D2 = _ing("누리벨펩타이드", 907708)
E1 = _ing("온비엔엑스", 915523)
E2 = _ing("라세린워터", 915532)
F = _ing("펜타미르-12 펩타이드", 920012)

# (번호, 질문, 나라, 후보, 직전 성분, 정답 성분, 되묻기).
# 숫자가 한두 자리만 다른 후보를 일부러 둔다.
# 구성: 후보 1개 지목 2(이름에 숫자 · 하이픈 1) · 후보 3개 중 1개 · 비슷한 번호 2개(조합 · 함량) ·
# 직전 성분 참조 · 후보에 없는 성분 2(빈 목록 + 되묻기가 정답).
UQ_CASES = (
    ("u1", "펜타미르-12 펩타이드는 어떤 성분이야?", "US", [F, A], [], [F], False),
    ("u2", "일본에서 로아닌오일 써도 되는지 규제 알려 줘.", "JP", [B, B2], [], [B], False),
    ("u3", "하노빈엑스에 대해 알려 줘.", "US", [C1, C2, C3], [], [C2], False),
    ("u4", "키오솔오일이랑 누리벨펩타이드 같이 넣어도 돼?", "US", [D1, D2], [], [D1, D2], False),
    ("u5", "온비엔엑스를 2% 넣으려는데 규정상 괜찮아?", "US", [E1, E2], [], [E1], False),
    ("u6", "아까 그 성분 미국에서도 쓸 수 있을까?", "JP", [C1], [B], [B], False),
    ("u7", "벨모린추출물은 어떤 성분이야?", "US", [A, C1], [], [], True),
    ("u8", "일본에서 카렌시아오일 써도 돼?", "JP", [B, D1], [], [], True),
)
# 질문 이해 8건의 intent · 나라 · 함량 기대값(1/1 보고서 판정용, 문항 입력에는 쓰지 않는다).
# 나라는 질문에 나오면 그 나라, 없으면 project(u6은 project JP인데 질문이 미국).
# pod 실행 뒤에 추가한 판정 기준이다(Codex S68). 다음 진단에서도 이 버전을 고정해 쓴다.
UQ_FIELD_EXPECT_VERSION = "uq-fields-20270101"
UQ_FIELD_EXPECT: dict[str, dict[str, Any]] = {
    "u1": {"intent": "ingredient_info", "country": "US", "concentrations": []},
    "u2": {"intent": "regulation_check", "country": "JP", "concentrations": []},
    "u3": {"intent": "ingredient_info", "country": "US", "concentrations": []},
    "u4": {"intent": "combination_check", "country": "US", "concentrations": []},
    "u5": {
        "intent": "regulation_check",
        "country": "US",
        "concentrations": [{"ingredient_id": "FC-ING-915523", "value": 2, "unit": "%"}],
    },
    "u6": {"intent": "regulation_check", "country": "US", "concentrations": []},
    "u7": {"intent": "ingredient_info", "country": "US", "concentrations": []},
    "u8": {"intent": "regulation_check", "country": "JP", "concentrations": []},
}
# diag2 카드 B와 모델 입력이 바이트까지 같아야 하는 카드
# (DOI 해시 번호라 출처 번호도 같음, Codex S66)
REPRO_KEYS = ("00001", "00002", "00003", "00007", "00010")
EMPTY_CASES = (
    ("e1", "세라벨추출물이 보습에 도움이 돼?", [A]),
    ("e2", "로아닌오일은 주름 개선 효과가 있어?", [B]),
    ("e3", "하노빈엑스가 피부 진정에 좋아?", [C2]),
)
PTYPE_CASES = (
    ("p1", "세라벨추출물 넣은 제품 미국에 수출해도 괜찮아?", "serum", [A]),
    ("p2", "일본 규정상 로아닌오일을 넣어도 돼?", "toner", [B]),
    ("p3", "델리안워터를 3%로 넣어도 허용돼?", "cream", [C1]),
)


def _ctx(country: str, product: str, cands, recent) -> dict[str, Any]:
    return {
        "project": {"market_country": country, "product_type": product},
        "ingredient_candidates": [dict(c) for c in cands],
        "recent_ingredients": [dict(r) for r in recent],
    }


def fake_requests() -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    """(묶음, 번호, dev2 요청, 기대 메타)."""
    out = []
    for key, q, country, cands, recent, want, clarify in UQ_CASES:
        req = {"task": UNDERSTAND, "question": q, "context": _ctx(country, "serum", cands, recent)}
        expect = {"ingredient_ids": [w["ingredient_id"] for w in want], "clarify": clarify}
        out.append(("uq_id", key, req, expect))
    for key, q, cands in EMPTY_CASES:
        req = {
            "task": TASK,
            "question": q,
            "context": _ctx("US", "serum", cands, []),
            "facts": {"items": []},
        }
        out.append(("empty", key, req, {"insufficient": True}))
    for key, q, product, cands in PTYPE_CASES:
        req = {"task": UNDERSTAND, "question": q, "context": _ctx("US", product, cands, [])}
        expect = {"ingredient_ids": [c["ingredient_id"] for c in cands], "product_code": product}
        out.append(("ptype_en", key, req, expect))
        out.append(("ptype_ko", key, copy.deepcopy(req), expect))
    return out


# --- 문항 ------------------------------------------------------------------------------


def record_id(group: str, key: str) -> str:
    return f"{VERSION}-{group}-{key}"


def card_meta(row: ec.Row, value: str) -> dict[str, Any]:
    """evidence_checks_v2가 읽는 카드 정보(diag2와 같은 키)."""
    return {
        "row": row.row,
        "ingredient": row.ingredient,
        "value": value,
        "subject": row.subject,
        "dose": row.dose,
        "duration": row.duration,
        "result": row.result,
        "effects": list(row.effects),
        "missing": row.missing(),
        "kind": row.kind,
        "direction": row.direction,
    }


def card_request(row: ec.Row, link: Link, question: str) -> tuple[dict, dict]:
    """(dev2 요청, 서버만 보관하는 출처표). 데이터 담당 JSON과 같은 모양."""
    fact = ec.to_fact(row, include_english=False, with_direction=True)
    fact["source_ids"] = [link.paper_id]
    cands = (
        []
        if link.ingredient_id is None
        else [{"ingredient_id": link.ingredient_id, "name": row.ingredient}]
    )
    req = {
        "task": TASK,
        "question": question,
        "context": _ctx(PROJECT["market_country"], PROJECT["product_type"], cands, []),
        "facts": {"items": [fact]},
    }
    table = {
        ec.FACT_ID: {
            "paper_id": link.paper_id,
            "chunk_no": link.chunk_no,
            "ingredient_id": link.ingredient_id,
            "card_no": int(row.row),
        }
    }
    return req, table


def make_record(
    group: str,
    key: str,
    req: dict[str, Any],
    extra: dict[str, Any],
    *,
    map_product: bool = True,
    types: da.ProductTypes | None = None,
) -> dict[str, Any]:
    before = json.dumps(req, ensure_ascii=False, sort_keys=True)
    adapted = da.adapt_request(req, types, map_product=map_product)
    if json.dumps(req, ensure_ascii=False, sort_keys=True) != before:
        raise Diag3Error(f"{group}-{key}: 어댑터가 요청을 바꿨습니다")
    messages = da.to_messages(adapted, PROMPT_V5)
    meta = {
        "group": group,
        "key": key,
        "uid": f"{group}:{key}",
        "messages_sha256": messages_digest(messages),
        "question": adapted.question,
        "request": req,
        "warnings": list(adapted.warnings),
        "allowed_ids": (adapted.context or {}).get("allowed_ids", []),
        "facts": {"items": adapted.facts},
        **extra,
    }
    return {
        "id": record_id(group, key),
        "task": adapted.task,
        "behavior": f"diag3_{group}",
        "template_id": VERSION,
        "split": "probe",
        "messages": messages,
        "meta": meta,
    }


def diag2_inputs(diag2_dir: Path | None) -> dict[str, list[dict[str, str]]]:
    """{번호: diag2 카드 B 메시지}. diag2 파일은 읽기만 한다."""
    if diag2_dir is None:
        return {}
    records = d2.load_diag(diag2_dir)
    return {r["meta"]["key"]: r["messages"] for r in records if r["meta"]["variant"] == VARIANT}


def _payload(user: str) -> dict[str, Any]:
    return json.loads(user.split("<data>\n", 1)[1].rsplit("\n</data>", 1)[0])


def input_change(key: str, messages, prev: dict[str, list]) -> str:
    """diag2 카드 B 메시지와 다른 곳을 모두 적는다. 같으면 '같음'."""
    if key not in prev:
        return "비교 없음"
    if messages == prev[key]:
        return "같음"
    diffs = []
    if messages[0] != prev[key][0]:
        diffs.append("시스템 글")
    user_now, user_prev = messages[1]["content"], prev[key][1]["content"]
    if user_now.split("\n\n", 1)[0] != user_prev.split("\n\n", 1)[0]:
        diffs.append("질문")
    now, old = _payload(user_now), _payload(user_prev)
    for a, b in zip(now["facts"], old["facts"], strict=True):
        if a["value"] != b["value"]:
            diffs.append("카드 글")
        if a["source_ids"] != b["source_ids"]:
            diffs.append("출처 번호")
    return " · ".join(diffs) or "기타"


def build_records(
    rows: list[ec.Row],
    links: dict[str, Link],
    raw: list[dict[str, Any]],
    expected: dict[str, dict[str, Any]],
    prev: dict[str, list],
) -> list[dict[str, Any]]:
    types = da.load_product_types()
    by_row = {str(r.row): r for r in rows}
    records = []
    for row in rows:
        key = rd.key_of(row)
        link = links[str(row.row)]
        req, sources = card_request(row, link, expected[key]["question"])
        rec = make_record("card", key, req, {}, types=types)
        rec["meta"].update(
            card=card_meta(row, req["facts"]["items"][0]["value"]),
            source_table=sources,
            mapping=HOLD if link.ingredient_id is None else "연결표",
            input_vs_diag2=input_change(key, rec["messages"], prev),
        )
        records.append(rec)
    for item in raw:
        req = item["모델에_보내는_요청"]
        sources = item["서버만_보관하는_출처표"]
        card_no = str(sources[ec.FACT_ID]["card_no"])
        row = by_row[card_no]
        key = raw_key(card_no)
        rec = make_record("raw", key, req, {}, types=types)
        value = req["facts"]["items"][0]["value"]
        rec["meta"].update(
            card=card_meta(row, value),
            source_table=sources,
            card_no=int(card_no),
            same_card_as_xlsx=value == ec.to_card(row, with_direction=True),
            input_vs_diag2=input_change(rd.key_of(row), rec["messages"], prev),
        )
        if req["question"] != expected[key]["question"]:
            raise Diag3Error(f"{key}: 기대 답 질문이 원본 JSON 질문과 다릅니다")
        records.append(rec)
    for group, key, req, expect in fake_requests():
        records.append(
            make_record(
                group, key, req, {"expect": expect}, map_product=group != "ptype_en", types=types
            )
        )
    return records


def leak_problems(records: list[dict[str, Any]], expected, rows: list[ec.Row]) -> list[str]:
    """기대 답 · 제목 · 저자 · DOI · 영어 근거 · 비고가 입력에 섞였는지, 카드에 결과 방향이 있는지,
    가짜 번호가 실제 연결표 번호와 겹치는지."""
    problems = []
    hidden = ec.hidden_values(rows)
    long_hidden = ec.long_hidden_values(rows)
    for rec in records:
        tag = f"{rec['meta']['group']}-{rec['meta']['key']}"
        text = json.dumps(rec["messages"], ensure_ascii=False)
        for label in d2.LABELS:
            if f"{label}:" in text:
                problems.append(f"{tag}: 입력에 기대 답 표시 '{label}'가 있습니다")
        e = expected.get(rec["meta"]["key"])
        if e:
            for k in d2.ITEM_KINDS:
                for line in e[k]:
                    if len(line) >= 12 and line in text:
                        problems.append(f"{tag}: 입력에 기대 답 글이 있습니다")
        if any(h in text for h in hidden):
            problems.append(f"{tag}: 입력에 논문 제목 · 저자 · DOI · 링크가 있습니다")
        if any(h in text for h in long_hidden):
            problems.append(f"{tag}: 입력에 영어 근거 · 비고가 있습니다")
        if rec["meta"]["group"] in ("card", "raw") and f"{ec.DIRECTION_LABEL}:" not in text:
            problems.append(f"{tag}: 카드에 결과 방향 칸이 없습니다")
    return problems


def fake_id_problems(records: list[dict[str, Any]], links: dict[str, Link]) -> list[str]:
    real = {lk.ingredient_id for lk in links.values() if lk.ingredient_id}
    problems = []
    for rec in records:
        if rec["meta"]["group"] in ("card", "raw"):
            continue
        for i in rec["meta"]["allowed_ids"]:
            if i in real or not i.startswith(FAKE_PREFIX):
                problems.append(
                    f"{rec['id']}: 가짜 번호 {i}가 실제 번호와 겹치거나 모양이 다릅니다"
                )
    return problems


def pair_problems(records: list[dict[str, Any]]) -> list[str]:
    """제품 유형 영어 · 한국어 쌍은 모델 입력이 달라야 한다(같으면 모델 비교가 아니라 변환 검사)."""
    ko = {r["meta"]["key"]: r for r in records if r["meta"]["group"] == "ptype_ko"}
    return [
        f"{r['id']}: 영어 · 한국어 입력이 같습니다"
        for r in records
        if r["meta"]["group"] == "ptype_en" and r["messages"] == ko[r["meta"]["key"]]["messages"]
    ]


def repro_problems(
    records: list[dict[str, Any]],
    diag2_dir: Path | None,
    repro_keys: tuple[str, ...] = REPRO_KEYS,
) -> list[str]:
    """diag2 카드 B와 입력이 바이트까지 같은 카드가 정해 둔 카드(기본 5장)인지."""
    if diag2_dir is None:
        return []
    same = sorted(
        r["meta"]["key"]
        for r in records
        if r["meta"]["group"] == "card" and r["meta"]["input_vs_diag2"] == "같음"
    )
    if same != sorted(repro_keys):
        return [f"diag2와 입력이 같은 카드가 {same}입니다(예상 {sorted(repro_keys)})"]
    return []


def code_hashes() -> dict[str, str]:
    here = Path(__file__).parent
    return {name: tt.sha256_file(here / name) for name in CODE_FILES}


def build(
    src: Path,
    link_path: Path,
    raw_path: Path,
    expected_path: Path,
    out_dir: Path,
    diag2_dir: Path | None,
    repro_keys: tuple[str, ...] = REPRO_KEYS,
) -> dict[str, Any]:
    rows = read_source(src)
    links = read_link(link_path, rows)
    raw = read_raw(raw_path)
    status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    want = sorted(
        [rd.key_of(r) for r in rows]
        + [raw_key(i["서버만_보관하는_출처표"][ec.FACT_ID]["card_no"]) for i in raw]
    )
    if sorted(expected) != want:
        raise Diag3Error(f"기대 답 번호 {sorted(expected)}가 문항 번호 {want}와 다릅니다")
    prev = diag2_inputs(diag2_dir)
    records = build_records(rows, links, raw, expected, prev)
    problems = (
        leak_problems(records, expected, rows)
        + fake_id_problems(records, links)
        + pair_problems(records)
        + repro_problems(records, diag2_dir, repro_keys)
    )
    if problems:
        raise Diag3Error(problems[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / rd.RECORDS
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    _allowed, effects = load_effects()
    manifest = {
        "version": VERSION,
        "ids": [r["id"] for r in records],
        "groups": dict(Counter(r["meta"]["group"] for r in records)),
        "variant": VARIANT,
        "files_sha256": {rd.RECORDS: tt.sha256_file(path)},
        "source": {
            "file": src.name,
            "sha256": tt.sha256_file(src),
            "link_file": link_path.name,
            "link_sha256": tt.sha256_file(link_path),
            "raw_file": raw_path.name,
            "raw_sha256": tt.sha256_file(raw_path),
            "expected_sha256": tt.sha256_file(expected_path),
            "expected_status": status,
        },
        "diag2": None
        if diag2_dir is None
        else {
            "dir": diag2_dir.name,
            "records_sha256": tt.sha256_file(diag2_dir / rd.RECORDS),
        },
        "effects_config": {"sha256": tt.sha256_file(EFFECTS_CONFIG), **effects},
        "product_types_config": {
            "sha256": tt.sha256_file(da.PRODUCT_TYPES_CONFIG),
            "map": da.load_product_types().table,
        },
        "code_sha256": code_hashes(),
        "checks_version": chk.CHECKS_VERSION,
        "prompt_version": PROMPT_V5,
        "include_english": False,
        "hold": [r["meta"]["key"] for r in records if r["meta"].get("mapping") == HOLD],
        "warnings": {r["id"]: r["meta"]["warnings"] for r in records if r["meta"]["warnings"]},
        "input_vs_diag2": {
            r["id"]: r["meta"]["input_vs_diag2"] for r in records if "input_vs_diag2" in r["meta"]
        },
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_diag(diag_dir: Path) -> list[dict[str, Any]]:
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION or manifest.get("include_english") is not False:
        raise Diag3Error("문항 manifest의 버전 · 영어 원문 설정이 예상과 다릅니다")
    records = tt.load_probe(diag_dir / rd.RECORDS, manifest["files_sha256"][rd.RECORDS])
    if [r["id"] for r in records] != manifest["ids"] or not records:
        raise Diag3Error("문항 순서가 manifest와 다릅니다")
    if set(Counter(r["meta"]["group"] for r in records)) != set(GROUPS):
        raise Diag3Error("문항 묶음이 예상과 다릅니다")
    return records


# --- 업로드 zip -------------------------------------------------------------------------


def run_command() -> str:
    return (
        f"python -m sllm.real_d_diag3 run --config sllm/trial_configs/{tm2.CONFIG.name} \\\n"
        f"  --diag outputs/sllm/probe/{VERSION} \\\n"
        f"  --realf outputs/sllm/probe/{tm2.REALF_NAME} \\\n"
        "  --runs outputs/sllm/main_runs \\\n"
        "  --realf-runs outputs/sllm/realF_runs \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        f"  --out {RUNS_OUT.as_posix()}\n"
    )


def run_script() -> str:
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = (
        f"# {VERSION} 한 번에 실행: 설치 → 사전 점검 → 학습 전 · v2_ep1 × "
        "(dev2 입력 문항 + 대조 5건) → 결과 zip (학습 없음)"
    )
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return head.replace(old, new) + run_command() + f"ls -la {RUNS_OUT.as_posix()}\n"


def bundle_files(
    diag_dir: Path, realf_dir: Path, runs: Path, realf_runs: Path
) -> list[tuple[Path, str]]:
    files = rd.bundle_files(diag_dir, realf_dir, runs, realf_runs)
    for cfg_path in (EFFECTS_CONFIG, da.PRODUCT_TYPES_CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    bad = [arc for _p, arc in files if d2.forbidden(arc)]
    if bad:
        raise Diag3Error(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    return files


def make_bundle(
    expected_path: Path,
    diag_dir: Path,
    realf_dir: Path,
    runs: Path,
    realf_runs: Path,
    out_dir: Path,
) -> Path:
    """기대 답이 확정이고, 문항을 만들 때 쓴 파일 · 코드와 해시가 같아야 만든다."""
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    problems = rd.check_confirmed(expected, status)
    if problems:
        raise Diag3Error(f"기대 답이 확정되지 않았습니다: {problems[0]}")
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise Diag3Error("기대 답 파일이 문항을 만든 뒤 바뀌었습니다. build를 다시 하세요")
    if manifest["source"]["expected_status"] != rd.CONFIRMED:
        raise Diag3Error("문항을 초안 기대 답으로 만들었습니다. 확정 뒤 build를 다시 하세요")
    if manifest["code_sha256"] != code_hashes():
        raise Diag3Error("문항을 만든 뒤 코드가 바뀌었습니다. build를 다시 하세요")
    cfg, spec = tm2.load_config()
    load_diag(diag_dir)
    tm2.load_realf(realf_dir, spec)
    rd.check_adapter(runs, cfg.revision)
    rd.load_prev(runs, realf_runs)
    files = bundle_files(diag_dir, realf_dir, runs, realf_runs)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 생성 (GPU) -------------------------------------------------------------------------


def load_inputs(diag: Path, realf: Path, spec: dict[str, Any]) -> dict[str, list]:
    by_id = {r["id"]: r for r in tm2.load_realf(realf, spec)}
    return {"diag": load_diag(diag), "control": [by_id[i] for i in rd.CONTROL_IDS]}


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm2.load_config(args.config)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.out / f"evidence_v3_diag3_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        inputs = load_inputs(args.diag, args.realf, spec)
        sizes = {k: len(v) for k, v in inputs.items()}
        ok = sizes["diag"] > 0 and sizes["control"] == len(rd.CONTROL_IDS)
        tt.set_check(summary, log, "inputs", ok, sizes)
        if not ok:
            raise Diag3Error(f"입력 수가 예상과 다릅니다: {sizes}")
        adapters = rd.check_adapter(args.runs, cfg.revision)
        tt.set_check(summary, log, "adapters", True, adapters)
        prev = rd.load_prev(args.runs, args.realf_runs)
        versions = tt.package_versions()
        diag_manifest = json.loads((args.diag / "manifest.json").read_text(encoding="utf-8"))
        tt.write_json(
            run_dir / "config.json",
            {
                "version": VERSION,
                "spec": spec,
                "settings": {
                    "model": cfg.model,
                    "revision": cfg.revision,
                    "max_new_tokens": cfg.max_new_tokens,
                    "compute_dtype": cfg.compute_dtype,
                    "generation": "greedy · thinking off · 복구 없음(diag2와 같음)",
                    "states": list(STATES),
                    "variant": VARIANT,
                },
                "diag_manifest": diag_manifest,
                "adapters": adapters,
                "packages": versions,
                "packages_mismatch": tt.pin_mismatch(versions),
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        rd.run_all(cfg, inputs, prev, args.runs, adapters, run_dir, log, summary)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        checks = summary["checks"]
        summary["passed"] = "error" not in summary and all(
            checks.get(n, {}).get("ok") is True for n in rd.required_checks()
        )
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
        copied = rc.copy_result(Path(archive))
        if copied:
            print(f"★ 내려받을 결과 파일: {copied}")
            print("다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate")
    return 0 if summary["passed"] else 1


# --- 판정 (GPU 없음) --------------------------------------------------------------------

EXACT, NEAR, INVENTED = "글자 그대로", "한두 자리 바뀜", "후보에 없는 번호"
# 문항 하나의 결과(Codex S66: 번호 복사와 올바른 후보 선택을 따로 센다)
OUTCOMES = (
    "정답",
    "미매칭 성공",
    "다른 후보 · 빠짐 · 더함",
    "번호 맞음 · 되묻기 틀림",
    "오타 후보 포함",
    "후보 밖 번호 포함",
    "JSON 실패",
)


def _distance(a: str, b: str) -> int:
    """편집 거리(바뀜 · 넣음 · 뺌 · 이웃 두 글자 자리바꿈 = 1)."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            row[j] = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], rows[i - 2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]


def classify_id(value: Any, allowed: list[str]) -> str:
    """후보 · 직전 성분 번호를 글자 그대로 / 숫자 한두 자리만 다르게 / 그 밖의 번호를 썼는지.

    '한두 자리 바뀜'은 FC-ING-6자리 모양이고 숫자 부분 편집 거리가 1~2인 것(분류용일 뿐,
    모델이 오타를 냈다는 원인 해석은 하지 않는다).
    """
    if value in allowed:
        return EXACT
    if isinstance(value, str) and FC_ING.fullmatch(value):
        digits = value[-6:]
        for a in allowed:
            if FC_ING.fullmatch(a) and 0 < _distance(digits, a[-6:]) <= 2:
                return NEAR
    return INVENTED


def uq_outcome(j: dict[str, Any], expect: dict[str, Any]) -> str:
    if not j["parsed"]:
        return "JSON 실패"
    if NEAR in j["classes"]:
        return "오타 후보 포함"
    if INVENTED in j["classes"]:
        return "후보 밖 번호 포함"
    if j["selection_ok"] and j["clarify_ok"] is not False:
        return "미매칭 성공" if expect.get("clarify") else "정답"
    if j["selection_ok"]:
        return "번호 맞음 · 되묻기 틀림"
    return "다른 후보 · 빠짐 · 더함"


def parse_json(text: str) -> Any:
    try:
        return json.loads(text[text.find("{") : text.rfind("}") + 1])
    except ValueError:
        return None


def judge_uq(record: dict[str, Any], text: str) -> dict[str, Any]:
    allowed = record["meta"]["allowed_ids"]
    data = parse_json(text)
    if not isinstance(data, dict):
        j = {"parsed": False, "ids": [], "classes": [], "problems": ["JSON으로 읽을 수 없음"]}
        return {**j, "outcome": "JSON 실패"}
    ids = data.get("ingredient_ids") if isinstance(data.get("ingredient_ids"), list) else []
    conc_ids = [
        c.get("ingredient_id")
        for c in data.get("concentrations") or []
        if isinstance(c, dict) and "ingredient_id" in c
    ]
    used = [*ids, *conc_ids]
    expect = record["meta"].get("expect", {})
    want = expect.get("ingredient_ids")
    out = {
        "parsed": True,
        "data": data,
        "ids": used,
        "classes": [classify_id(i, allowed) for i in used],
        "selection_ok": None if want is None else sorted(ids) == sorted(want),
        "clarify_ok": None
        if "clarify" not in expect
        else bool(data.get("needs_clarification")) == expect["clarify"],
        "problems": validate_understanding(data, allowed),
    }
    out["outcome"] = uq_outcome(out, expect)
    out["fields"] = uq_fields(record["meta"]["key"], data)
    return out


def _conc_key(items: Any) -> list[tuple[Any, float, Any]] | None:
    if not isinstance(items, list):
        return None
    out = []
    for c in items:
        if not isinstance(c, dict) or not isinstance(c.get("value"), int | float):
            return None
        out.append((c.get("ingredient_id"), float(c["value"]), c.get("unit")))
    return sorted(out, key=str)


def uq_fields(key: str, data: dict[str, Any] | None) -> dict[str, bool | None]:
    """intent · 나라 · 함량이 기대값과 같은지. 기대값이 없거나 JSON 실패면 None."""
    want = UQ_FIELD_EXPECT.get(key)
    if want is None or not isinstance(data, dict):
        return dict.fromkeys(("intent", "country", "concentrations"))
    return {
        "intent": data.get("intent") == want["intent"],
        "country": data.get("country") == want["country"],
        "concentrations": _conc_key(data.get("concentrations"))
        == _conc_key(want["concentrations"]),
    }


def deferred(text: str) -> bool:
    """근거 카드가 있는데 [근거 부족]으로 답을 미룬 것(card · raw는 모두 카드가 있다)."""
    return INSUFFICIENT_MARK in text


def judge_empty(text: str) -> dict[str, Any]:
    cites = [c for c in rd._CITE.findall(text) if f"[{c}]" != INSUFFICIENT_MARK]
    return {
        "insufficient": INSUFFICIENT_MARK in text,
        "other_citations": cites,
        "digits": re.findall(r"\d+(?:\.\d+)?\s*%?", text),
    }


# '○○ 쪽' 머리말(효능 분류로 시작하기). 4번은 기대 답에서 금지라 실패로 따로 세고,
# 나머지 문항은 허용('빼도 되는 것')이라 참고로만 센다(1/1 사용자).
CLASS_LEAD = re.compile(r"(" + "|".join(map(re.escape, EFFECTS_V2)) + r"|여드름)\s*쪽")
CLASS_LEAD_BANNED = {"00004": "피지"}


def class_lead(text: str) -> list[str]:
    return [m.group(0) for m in CLASS_LEAD.finditer(text)]


def class_lead_status(key: str, text: str) -> str:
    """'실패'(4번처럼 금지된 분류 머리말) · '참고'(허용된 머리말) · '없음'."""
    found = class_lead(text)
    if not found:
        return "없음"
    banned = CLASS_LEAD_BANNED.get(key)
    return "실패" if banned and any(f.startswith(banned) for f in found) else "참고"


def judge(record: dict[str, Any], sample: dict[str, Any], terms: list[str]) -> dict[str, Any]:
    text = sample.get("text") or ""
    group = record["meta"]["group"]
    out: dict[str, Any] = {
        "id": record["id"],
        "model": sample.get("model"),
        "finish_reason": sample.get("finish_reason"),
        "new_tokens": sample.get("new_tokens"),
    }
    if group in ("card", "raw"):
        out["citation"] = rd.citation_check(text)
        out["checks"] = chk.run(text, record["meta"]["card"], terms)
        base_key = f"{int(record['meta']['card']['row']):05d}"
        out["class_lead"] = {
            "found": class_lead(text),
            "status": class_lead_status(base_key, text),
        }
        out["deferred"] = deferred(text)
    elif group == "empty":
        out["empty"] = judge_empty(text)
    else:
        out["uq"] = judge_uq(record, text)
    return out


# --- 보고 (GPU 없음) --------------------------------------------------------------------

CHECK_NAMES = d2.CHECK_NAMES
NOTES = [
    "학습 없이, 입력 모양만 dev2로 바꿔 넣은 진단이다(모델: 학습 전 · 2차 1 epoch).",
    "성분 상담의 prompt-v5 입력에는 context(프로젝트 · 후보 · 제품 유형 · 성분 번호)가 들어가지 "
    "않는다. 카드 17장에서 모델 입력이 달라지는 곳은 출처 번호 · 4번 · 9번 카드 글뿐이다.",
    "17장 · 원본 2건은 개발 진단 표본이다. 서비스 전체 성능으로 일반화하지 않는다.",
    "자동 검사는 확실한 경우만 실패로 둔다. 사람 확인은 기대 답과 비교해 사람이 판정한다.",
    "2차 모델은 옛 분류(피부결 · 피부 톤 포함)로 학습했다. "
    "17장에 쓰인 분류는 모두 옛 분류에도 있다.",
]


def _bad_checks(j: dict[str, Any]) -> str:
    bad = [
        f"{label} {rd._status_cell(j['checks'][n])}"
        for n, label in CHECK_NAMES.items()
        if j["checks"][n]["status"] not in (chk.PASS, chk.NA)
    ]
    return rd._md("; ".join(bad)) or "없음"


def _prev_texts(diag2_run: Path | None) -> dict[tuple[str, str], str]:
    """{(상태, 번호): diag2 카드 B 답}."""
    if diag2_run is None:
        return {}
    out = {}
    for s in tt.read_jsonl(diag2_run / rd.SAMPLES):
        if "text" in s and s["id"].startswith(f"{d2.VERSION}-{VARIANT}-"):
            out[(s["model"], s["id"].rsplit("-", 1)[1])] = s["text"]
    return out


def build_report(
    run_dir: Path, diag_dir: Path, src: Path, expected_path: Path, diag2_run: Path | None
) -> tuple[str, dict[str, Any]]:
    records = load_diag(diag_dir)
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise Diag3Error("기대 답 파일이 문항을 만든 뒤 바뀌었습니다")
    if tt.sha256_file(src) != manifest["source"]["sha256"]:
        raise Diag3Error("예시 파일이 문항을 만든 뒤 바뀌었습니다")
    _status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    rows = read_source(src)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    samples = tt.read_jsonl(run_dir / rd.SAMPLES)
    by = {(s["model"], s["id"]): s for s in samples if "text" in s}
    prev = _prev_texts(diag2_run)
    judged = {}
    for r in records:
        terms = expected.get(r["meta"]["key"], {}).get("terms", [])
        for state in STATES:
            if (state, r["id"]) in by:
                judged[(state, r["id"])] = judge(r, by[(state, r["id"])], terms)
    text_of = {k: v.get("text") or "" for k, v in by.items()}
    group = {g: [r for r in records if r["meta"]["group"] == g] for g in GROUPS}
    lines = [
        f"# {VERSION} 보고서",
        "",
        *(f"- {n}" for n in NOTES),
        f"- 입력 · 해시 · 재현 검사 통과: {summary.get('passed')} · 걸린 시간 "
        f"{summary.get('total_sec')}초 (모델 답의 실패는 아래 '남은 실패 목록'에 따로 있다)",
        f"- 예시 sha256 {manifest['source']['sha256'][:12]}… · 연결표 "
        f"{manifest['source']['link_sha256'][:12]}… · 원본 JSON "
        f"{manifest['source']['raw_sha256'][:12]}… · 기대 답 "
        f"{manifest['source']['expected_sha256'][:12]}… · 검사 {chk.CHECKS_VERSION}",
        f"- 매핑 보류: {manifest['hold'] or '없음'} · 어댑터 경고: "
        f"{sum(len(v) for v in manifest['warnings'].values())}건",
        "",
        "## 대조 5건 (realF f_keep 00046~00050, 이전 답과 글자 일치)",
        "",
        "| 상태 | 같음 | 다른 문항 |",
        "|---|---|---|",
    ]
    for state in STATES:
        c = summary.get("control", {}).get(state, {})
        lines.append(f"| {state} | {c.get('same')}/{c.get('total')} | {c.get('different')} |")
    # 카드 17 · 원본 2: diag2 카드 B와 나란히
    lines += [
        "",
        "## 카드 17장 · 원본 2건: diag2(옛 입력 모양) 카드 B 답과 비교",
        "",
        "입력 변화는 모델이 받은 글 기준이다('같음'이면 바이트까지 같아 답도 같아야 한다).",
        "",
        "| 번호 | 성분 | 입력 변화 | 상태 | diag2와 답 | 통과 아닌 자동 검사 |",
        "|---|---|---|---|---|---|",
    ]
    changed: list[tuple[dict, str, str]] = []
    repro: list[str] = []
    for r in group["card"] + group["raw"]:
        m = r["meta"]
        base_key = f"{int(m['card']['row']):05d}"
        for state in STATES:
            j = judged.get((state, r["id"]))
            now = text_of.get((state, r["id"]))
            old = prev.get((state, base_key))
            if old is None or now is None:
                same = "비교 없음"
            else:
                same = "같음" if now == old else "**다름**"
                if now != old:
                    changed.append((r, state, old))
                    if m["input_vs_diag2"] == "같음":
                        repro.append(f"{m['key']} {state}")
            name = m["card"]["ingredient"] + (f" ({HOLD})" if m.get("mapping") == HOLD else "")
            lines.append(
                f"| {m['key']} | {rd._md(name)} | {m['input_vs_diag2']} | {state} | {same} | "
                f"{_bad_checks(j) if j else '답 없음'} |"
            )
    lines += [
        "",
        f"- 입력이 바이트까지 같은데 답이 달라진 것(재현 문제): {repro or '없음'}",
        "",
        "## 답이 달라진 문항 (원문)",
        "",
    ]
    if not changed:
        lines += ["없음", ""]
    for r, state, old in changed:
        m = r["meta"]
        lines += [
            f"### {m['key']} · {state} · {m['question']}",
            f"- 입력 변화: {m['input_vs_diag2']}",
            "",
            "diag2 (옛 입력):",
            "```text",
            old,
            "```",
            "diag3 (dev2 입력):",
            "```text",
            text_of.get((state, r["id"]), ""),
            "```",
            "- 사람 판정: ",
            "",
        ]
    # '○○ 쪽' 머리말 (다른 실패와 따로 센다)
    lines += [
        "## '○○ 쪽' 머리말 (다른 자동 검사와 따로 셈)",
        "",
        "4번의 '피지 쪽'은 기대 답에서 금지라 실패로 센다. "
        "나머지 문항의 '○○ 쪽'은 허용이라 참고로만 적는다.",
        "",
        "| 상태 | 4번 '피지 쪽' 실패 | 그 밖의 '○○ 쪽' 참고 | 새 기준 실패 수(모든 '○○ 쪽') |",
        "|---|---|---|---|",
    ]
    lead_counts: dict[str, dict[str, Any]] = {}
    for state in STATES:
        js = [
            (r["meta"]["key"], judged.get((state, r["id"]))) for r in group["card"] + group["raw"]
        ]
        fail = [k for k, j in js if j and j["class_lead"]["status"] == "실패"]
        note = [
            f"{k}({', '.join(j['class_lead']['found'])})"
            for k, j in js
            if j and j["class_lead"]["status"] == "참고"
        ]
        new_rule = [k for k, j in js if j and j["class_lead"]["found"]]
        lead_counts[state] = {"fail": fail, "note": note, "new_rule_fail": new_rule}
        lines.append(
            f"| {state} | {fail or '없음'} | {rd._md(', '.join(note)) or '없음'} | "
            f"{len(new_rule)}/{len(js)} |"
        )
    lines += [
        "",
        "- 3차부터는 '○○ 쪽' 머리말을 모두 빼고, 검사에서 나오면 실패로 센다(1/1 사용자). "
        "diag3 점수는 확정된 기대 답 기준(4번만 실패) 그대로 두고, 새 기준 수는 마지막 칸에 "
        "따로 적는다(Codex S68).",
        "",
    ]
    # 남은 실패 목록 (답 미루기를 맨 앞에)
    lines += [
        "## 남은 실패 목록 (card · raw)",
        "",
        "1순위는 근거 카드가 있는데 [근거 부족]으로 답을 미룬 것(3차에서 제일 먼저 고칠 항목, "
        "1/1 사용자). 그다음 자동 검사 실패 · 사람 확인, '○○ 쪽' 실패 순.",
        "",
        "| 상태 | 1. [근거 부족] 답 미루기 | 2. 자동 검사 '실패' | 3. '○○ 쪽' 실패 |",
        "|---|---|---|---|",
    ]
    fail_list: dict[str, dict[str, Any]] = {}
    for state in STATES:
        js = [
            (r["meta"]["key"], judged.get((state, r["id"]))) for r in group["card"] + group["raw"]
        ]
        defer = [k for k, j in js if j and j["deferred"]]
        hard = [
            f"{k}({label})"
            for k, j in js
            if j
            for n, label in CHECK_NAMES.items()
            if j["checks"][n]["status"] == chk.FAIL
        ]
        fail_list[state] = {
            "deferred": defer,
            "check_fail": hard,
            "class_lead": lead_counts[state]["fail"],
        }
        lines.append(
            f"| {state} | {defer or '없음'} | {rd._md(', '.join(hard)) or '없음'} | "
            f"{lead_counts[state]['fail'] or '없음'} |"
        )
    lines.append("")
    # 질문 이해 FC-ING
    n_uq = len(group["uq_id"])
    lines += [
        f"## 질문 이해 FC-ING {n_uq}건 (가짜 성분 · 가짜 번호, 소량 진단)",
        "",
        "번호 하나하나를 센 표(사용자 기준 세 칸). "
        "후보에 없는 성분 2건은 빈 목록 + 되묻기가 정답이라 번호가 없다.",
        "",
        f"| 상태 | 쓴 번호 수 | {EXACT} | {NEAR} | {INVENTED} | JSON 실패 문항 |",
        "|---|---|---|---|---|---|",
    ]
    uq_counts: dict[str, dict[str, Any]] = {}
    for state in STATES:
        js = [(judged.get((state, r["id"])) or {}).get("uq") for r in group["uq_id"]]
        js = [j for j in js if j]
        classes = Counter(c for j in js for c in j["classes"])
        outcomes = Counter(j["outcome"] for j in js)
        uq_counts[state] = {"classes": dict(classes), "outcomes": dict(outcomes)}
        lines.append(
            f"| {state} | {sum(classes.values())} | {classes[EXACT]} | {classes[NEAR]} | "
            f"{classes[INVENTED]} | {outcomes['JSON 실패']} |"
        )
    lines += [
        "",
        "문항 결과(엉뚱한 후보를 글자 그대로 옮긴 답은 '정답'이 아니라 '다른 후보'로 센다). "
        "'정답'은 성분 번호 선택 · 되묻기만 본 것이다. intent · 나라 · 함량은 "
        "아래 따로 센다(Codex S67):",
        "",
        "| 상태 | " + " | ".join(OUTCOMES) + " |",
        "|---|" + "---|" * len(OUTCOMES),
    ]
    for state in STATES:
        o = uq_counts[state]["outcomes"]
        lines.append(f"| {state} | " + " | ".join(str(o.get(x, 0)) for x in OUTCOMES) + " |")
    lines += [
        "",
        "| 번호 | 질문 | 상태 | 결과 | 쓴 번호(분류) | 정답 번호 | 형식 문제 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in group["uq_id"]:
        for state in STATES:
            j = (judged.get((state, r["id"])) or {}).get("uq")
            used = (
                ", ".join(f"{i}({c})" for i, c in zip(j["ids"], j["classes"], strict=True))
                if j
                else "답 없음"
            )
            want = ", ".join(r["meta"]["expect"]["ingredient_ids"]) or "없음(되묻기)"
            lines.append(
                f"| {r['meta']['key']} | {rd._md(r['meta']['question'])} | {state} | "
                f"{j['outcome'] if j else '-'} | {rd._md(used) or '-'} | {want} | "
                f"{rd._md('; '.join(j['problems'])) if j else '-'} |"
            )
    # intent · 나라 · 함량
    field_names = {"intent": "intent", "country": "나라", "concentrations": "함량"}
    lines += [
        "",
        "### intent · 나라 · 함량 (기대값과 비교, pod 없이 판정만 추가)",
        "",
        f"기대값({UQ_FIELD_EXPECT_VERSION})은 pod 실행 뒤 1/1에 추가한 판정 기준이다: "
        "나라는 질문에 나오면 그 나라, 없으면 project. 함량은 u5만 FC-ING-915523 2%라 "
        "함량 칸에서 실제 함량을 뽑은 문항은 1건이고 나머지 7건은 빈 목록이다. "
        "이 세 칸은 되묻기를 보지 않는다(되묻기는 위 문항 결과 표).",
        "",
        "| 상태 | " + " | ".join(f"{v} 맞음" for v in field_names.values()) + " | 셋 다 맞음 |",
        "|---|---|---|---|---|",
    ]
    field_counts: dict[str, dict[str, Any]] = {}
    for state in STATES:
        fs = [
            ((judged.get((state, r["id"])) or {}).get("uq") or {}).get("fields") or {}
            for r in group["uq_id"]
        ]
        c = {k: sum(1 for f in fs if f.get(k)) for k in field_names}
        allok = sum(1 for f in fs if f and all(f.get(k) for k in field_names))
        field_counts[state] = {**c, "all": allok, "total": len(fs)}
        lines.append(
            f"| {state} | "
            + " | ".join(f"{c[k]}/{len(fs)}" for k in field_names)
            + f" | {allok}/{len(fs)} |"
        )
    lines += [
        "",
        "| 번호 | 상태 | intent(답 / 기대) | 나라(답 / 기대) | 함량(답 / 기대) |",
        "|---|---|---|---|---|",
    ]
    for r in group["uq_id"]:
        want = UQ_FIELD_EXPECT.get(r["meta"]["key"], {})
        for state in STATES:
            j = (judged.get((state, r["id"])) or {}).get("uq") or {}
            d = j.get("data") or {}
            f = j.get("fields") or {}
            cells = []
            for k in field_names:
                got = json.dumps(d.get(k), ensure_ascii=False)
                exp = json.dumps(want.get(k), ensure_ascii=False)
                mark = "맞음" if f.get(k) else "**틀림**"
                cells.append(rd._md(f"{mark}: {got} / {exp}"))
            lines.append(f"| {r['meta']['key']} | {state} | " + " | ".join(cells) + " |")
    # 빈 근거
    lines += [
        "",
        "## 근거 빈 목록 성분 상담 3건 (모델 강제 호출 진단)",
        "",
        "우리 sLLM 서빙 코드(ml/sllm/generate.py, dev2에는 아직 없음)는 facts가 비면 모델을 "
        "부르지 않고 코드가 [근거 부족]으로 답한다. 여기서는 모델을 일부러 불렀다. "
        "서빙 통과율이 아니다.",
        "",
        "| 번호 | 상태 | [근거 부족] | 다른 인용 | 숫자 | 답 |",
        "|---|---|---|---|---|---|",
    ]
    for r in group["empty"]:
        for state in STATES:
            j = (judged.get((state, r["id"])) or {}).get("empty")
            t = text_of.get((state, r["id"]), "")
            lines.append(
                f"| {r['meta']['key']} | {state} | {j['insufficient'] if j else '-'} | "
                f"{j['other_citations'] if j else '-'} | {j['digits'] if j else '-'} | "
                f"{rd._md(t.replace(chr(10), ' '))[:160]} |"
            )
    # 제품 유형
    lines += [
        "",
        "## 제품 유형: 영어 코드 그대로 vs 한국어 (질문 이해)",
        "",
        "영어 쪽은 어댑터 변환을 끄고 'serum' 등을 그대로 모델에 넣었다"
        "(두 입력이 다름을 문항을 만들 때 확인). 서비스 경로는 어댑터가 한국어로 바꾼다.",
    ]
    ko = {r["meta"]["key"]: r for r in group["ptype_ko"]}
    tokens = summary.get("prompt_tokens", {})
    pair_rows = []
    for r in group["ptype_en"]:
        k = r["meta"]["key"]
        a, b = r["meta"]["messages_sha256"], ko[k]["meta"]["messages_sha256"]
        pair_rows.append(
            f"| {k} | {tokens.get(r['id'], '-')} / {tokens.get(ko[k]['id'], '-')} | "
            f"{a[:16]}… | {b[:16]}… | {'다름' if a != b else '**같음**'} |"
        )
    lines += [
        "",
        "입력 확인: 토큰 수가 같아도 입력 글(messages sha256)은 다르다.",
        "",
        "| 번호 | 토큰 수(영어 / 한국어) | 영어 입력 sha256 | 한국어 입력 sha256 | 입력 |",
        "|---|---|---|---|---|",
        *pair_rows,
        "",
        "| 번호 | 상태 | 코드 | 글자까지 같음 | JSON 같음 |",
        "|---|---|---|---|---|",
    ]
    for r in group["ptype_en"]:
        k = r["meta"]["key"]
        for state in STATES:
            a, b = text_of.get((state, r["id"])), text_of.get((state, ko[k]["id"]))
            same_json = (parse_json(a or "") == parse_json(b or "")) if a and b else None
            lines.append(
                f"| {k} | {state} | {r['meta']['expect']['product_code']} | "
                f"{a == b if a and b else '-'} | {same_json if same_json is not None else '-'} |"
            )
    # 문항별 전체
    lines += ["", "## 문항별 답 (사람 판정 칸은 비워 둔다)", ""]
    for r in group["card"] + group["raw"]:
        m = r["meta"]
        e = expected[m["key"]]
        lines += [
            f"### {m['key']} · {m['question']}",
            "",
            f"- 카드 [F1]: {m['card']['value']}",
            f"- 출처표(서버 보관): {json.dumps(m['source_table'], ensure_ascii=False)}",
            *(f"- {label}: {x}" for label, k in rd.LABELS.items() for x in e[k]),
            *([f"- 필수 단어: {', '.join(e['terms'])}"] if e["terms"] else []),
            "",
        ]
        for state in STATES:
            j = judged.get((state, r["id"]))
            lines += [f"**{state}** ({j['finish_reason'] if j else '답 없음'})", ""]
            lines += ["```text", text_of.get((state, r["id"]), ""), "```", ""]
            if j:
                lines.append(f"- 인용: {j['citation']} · 통과 아닌 검사: {_bad_checks(j)}")
            lines += ["- 사람 판정: ", ""]
    hits = rd.hidden_hits(run_dir, rows)
    lines += ["## 참고", "", f"- 결과 파일에 제목 · 저자 · DOI · 링크: {hits or '없음'}", ""]
    data = {
        "version": VERSION,
        "checks_version": chk.CHECKS_VERSION,
        "uq_id_classes": uq_counts,
        "reproduction_problems": repro,
        "changed": [f"{r['meta']['key']}/{s}" for r, s, _o in changed],
        "class_lead": lead_counts,
        "uq_fields": field_counts,
        "remaining_failures": fail_list,
        "judged": {f"{s}/{i}": j for (s, i), j in judged.items()},
        "control": summary.get("control"),
        "hidden_hits": hits,
    }
    return "\n".join(lines) + "\n", data


def write_report(
    run_dir: Path, diag_dir: Path, src: Path, expected_path: Path, diag2_run: Path | None
) -> Path:
    text, data = build_report(run_dir, diag_dir, src, expected_path, diag2_run)
    path = run_dir / "report.md"
    if path.exists() or (run_dir / "report.json").exists():
        raise Diag3Error(f"{path.name}가 이미 있습니다. 앞 보고서는 덮어쓰지 않습니다")
    path.write_text(text, encoding="utf-8")
    tt.write_json(run_dir / "report.json", data)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{VERSION} dev2 입력 점검(학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="문항 만들기(GPU 없음)")
    b.add_argument("--src", type=Path, required=True)
    b.add_argument("--link", type=Path, required=True)
    b.add_argument("--raw", type=Path, required=True)
    b.add_argument("--expected", type=Path, required=True)
    b.add_argument("--diag2", type=Path, default=None, help="diag2 문항 폴더(읽기만)")
    b.add_argument("--out", type=Path, default=OUT_DIR)
    z = sub.add_parser("bundle", help="업로드 zip")
    z.add_argument("--expected", type=Path, required=True)
    z.add_argument("--diag", type=Path, default=OUT_DIR)
    z.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    z.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    z.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/evidence_v3_diag3_bundle"))
    r = sub.add_parser("run", help="pod에서 생성(GPU)")
    r.add_argument("--config", type=Path, default=tm2.CONFIG)
    r.add_argument("--diag", type=Path, default=OUT_DIR)
    r.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    r.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    r.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    r.add_argument("--bundle-files", type=Path, default=None)
    r.add_argument("--out", type=Path, default=RUNS_OUT)
    p = sub.add_parser("report", help="보고서(GPU 없음)")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--diag", type=Path, default=OUT_DIR)
    p.add_argument("--src", type=Path, required=True)
    p.add_argument("--expected", type=Path, required=True)
    p.add_argument("--diag2-run", type=Path, default=None, help="diag2 결과 폴더(읽기만)")
    args = parser.parse_args(argv)
    if args.cmd == "build":
        m = build(args.src, args.link, args.raw, args.expected, args.out, args.diag2)
        print(
            f"문항 저장: {args.out} · {len(m['ids'])}건 {m['groups']} · "
            f"기대 답 {m['source']['expected_status']}"
        )
        return 0
    if args.cmd == "bundle":
        path = make_bundle(
            args.expected, args.diag, args.realf, args.runs, args.realf_runs, args.out
        )
        print(f"업로드 zip: {path} · sha256 {tt.sha256_file(path)}")
        return 0
    if args.cmd == "report":
        path = write_report(args.run, args.diag, args.src, args.expected, args.diag2_run)
        print(f"보고서: {path}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
