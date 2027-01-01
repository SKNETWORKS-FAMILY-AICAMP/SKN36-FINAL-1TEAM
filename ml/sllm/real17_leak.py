"""예시 17건(민지 님 실제 자료)의 문장 · 성분 · 숫자가 합성 학습 데이터에 들어갔는지 센다.

실제 자료는 깃에 올리지 않는 data/evidence_v3/의 엑셀에만 있다. 이 모듈은 결과를 개수 · 행 번호로만
보고하고 실제 글자는 보고에 넣지 않는다(테스트는 가짜 행으로).

겹침 종류 (Codex S64 ⑦: 고유 표현과 일반 표현을 나눠 센다)
- 고유: 성분 이름, 결과 문장의 긴 조각(GENERAL_TERMS를 지운 뒤 WINDOW자 이상),
  시험 대상 칸 전체(세포주처럼 흔한 모양은 일반), 한 행의 특징 숫자 2개 이상이 한 줄(근거 하나
  또는 답 한 줄)에 함께. 레코드 전체로 모으면 우연히 맞는 숫자가 많아 줄 단위로 본다
- 일반: GENERAL_TERMS(경피 수분 손실(TEWL) · HaCaT 등)가 함께 나온 것(정보로만 보고)

이 검사를 통과해도 17건은 개발 진단 표본이다(독립 평가가 아님).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from sllm import evidence_card as ec

DEFAULT_XLSX = Path("data/evidence_v3/6_sLLM_근거정리_예시17개_수정_1.xlsx")
EFFECTS_CONFIG = Path(__file__).parent / "trial_configs" / "evidence_effects_v2.json"
WINDOW = 12
# 흔한 말 · 일반 명칭(겹쳐도 실제 자료를 옮긴 것이 아님)
GENERAL_TERMS = (
    "경피 수분 손실(TEWL)", "경피 수분 손실", "TEWL", "활성산소종(ROS)", "활성산소(ROS)", "ROS",
    "사람 각질형성세포", "HaCaT", "B16", "Wistar", "BALB/c", "유의한 차이 없음",
    "유의한 변화가 없음",
    "유의하게", "차이 없음", "위약군", "적혀 있지 않음", "멜라닌 함량", "멜라닌", "크림", "세럼",
    "에멀전", "바르는 제품", "오일", "증가함", "감소함", "개선됨", "(차이 없음)",
)  # fmt: skip
# 흔한 숫자(농도 · 기간 · 대상 수에 자주 나옴): 특징 숫자에서 뺀다
COMMON_NUMBERS = frozenset(
    {str(x) for x in (*range(0, 13), 14, 16, 20, 24, 25, 28, 30, 40, 48, 50, 60, 72, 100, 200)}
    | {"0.1", "0.5", "0.05", "0.01", "0.001", "1.5", "2.5"}
)
# IL-22 · Fig-3처럼 이름에 붙은 숫자는 값이 아니라서 뺀다
_NUM = re.compile(r"(?<![0-9A-Za-z.])(?<![A-Za-z]-)\d+(?:\.\d+)?")
_SPLIT_NAME = re.compile(r"^(?P<ko>.+?)(?: \((?P<en>[^()]+)\))?$")


def load_rows(path: Path = DEFAULT_XLSX) -> list[ec.Row]:
    cfg = json.loads(EFFECTS_CONFIG.read_text(encoding="utf-8"))
    allowed = tuple(cfg["trained"]) + tuple(cfg.get("extra_allowed", []))
    return ec.read_any(path, allowed)


def _mask(text: str) -> str:
    for term in sorted(GENERAL_TERMS, key=len, reverse=True):
        text = text.replace(term, "\0")
    return text


def _names(row: ec.Row) -> list[str]:
    m = _SPLIT_NAME.match(row.ingredient)
    out = [row.ingredient]
    if m:
        out += [x for x in (m["ko"], m["en"]) if x]
    return [x for x in dict.fromkeys(out) if len(x) >= 2]


def _windows(text: str) -> set[str]:
    masked = _mask(text)
    return {masked[i : i + WINDOW] for i in range(len(masked) - WINDOW + 1)
            if "\0" not in masked[i : i + WINDOW] and masked[i : i + WINDOW].strip()}  # fmt: skip


_P_VALUE = re.compile(r"\bp\s*[<=>≤]\s*\d+(?:\.\d+)?", re.IGNORECASE)


def distinct_numbers(row: ec.Row) -> set[str]:
    """특징 숫자. p 값(p = 0.02 등)은 흔해서 뺀다(합성 글 쪽도 scan에서 뺀다)."""
    text = _P_VALUE.sub(" ", " ".join((row.subject, row.dose, row.duration, row.result)))
    return {n for n in _NUM.findall(text) if n not in COMMON_NUMBERS}


def _is_general_subject(subject: str) -> bool:
    return subject.startswith("세포(") and _mask(subject.removeprefix("세포(")).strip("\0, )") == ""


def scan(records: list[dict[str, Any]], rows: list[ec.Row]) -> dict[str, Any]:
    """레코드마다 모든 메시지 글을 17건과 비교한다. 반환은 개수와 행 번호 · 레코드 id만."""
    prepared = [
        (r.row, _names(r), _windows(r.result), r.subject, distinct_numbers(r)) for r in rows
    ]
    unique: Counter[str] = Counter()
    general: Counter[str] = Counter()
    hits: list[dict[str, Any]] = []
    for rec in records:
        text = "\n".join(m["content"] for m in rec["messages"][1:])
        line_nums = [set(_NUM.findall(_P_VALUE.sub(" ", line))) for line in text.splitlines()]
        for row_no, names, windows, subject, dnums in prepared:
            kinds = []
            if any(n in text for n in names):
                kinds.append("성분 이름")
            if any(w in text for w in windows):
                kinds.append("결과 문장 조각")
            if f"시험 대상: {subject}" in text:
                kinds.append(
                    "시험 대상 칸(일반)" if _is_general_subject(subject) else "시험 대상 칸"
                )
            if any(len(dnums & nums) >= 2 for nums in line_nums):
                kinds.append("특징 숫자 2개 이상")
            for k in kinds:
                (general if k.endswith("(일반)") else unique)[k] += 1
            if kinds:
                hits.append({"record": rec["id"], "row": row_no, "kinds": kinds})
        for term in GENERAL_TERMS:
            if term in text:
                general[f"일반 표현: {term}"] += 1
    unique_hits = [h for h in hits if any(not k.endswith("(일반)") for k in h["kinds"])]
    return {
        "rows": len(rows),
        "records": len(records),
        "unique": dict(unique),
        "unique_records": sorted({h["record"] for h in unique_hits}),
        "unique_hits": unique_hits,
        "general": dict(general),
    }


def report_md(result: dict[str, Any], source_sha: str | None) -> str:
    lines = [
        "# 예시 17건 겹침 검사",
        "",
        f"비교한 실제 행 {result['rows']}개 · 합성 레코드 {result['records']}건."
        " 실제 글자는 넣지 않고 개수 · 행 번호만 적는다.",
        f"엑셀 sha256: {source_sha or '(없음)'}",
        "17건은 개발 진단 표본이다. 이 검사를 통과해도 독립 평가가 되지는 않는다.",
        "",
        "## 고유 겹침 (0이어야 함)",
        "",
        "| 종류 | 건수 |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in sorted(result["unique"].items())] or ["| 없음 | 0 |"]
    if result["unique_hits"]:
        lines += ["", "| 레코드 | 행 | 종류 |", "|---|---|---|"]
        lines += [f"| {h['record']} | {h['row']} | {' · '.join(h['kinds'])} |"
                  for h in result["unique_hits"]]  # fmt: skip
    lines += ["", "## 일반 표현 겹침 (정보)", "", "| 종류 | 레코드 수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(result["general"].items())] or ["| 없음 | 0 |"]
    return "\n".join(lines) + "\n"
