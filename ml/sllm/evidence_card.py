"""데이터 담당의 논문 근거 CSV 한 행 → 학습한 C 모양 근거 글(한국어 정리 칸).

C 모양(literature_v2.c_paper):
  "{성분} 관련 논문 정리: 시험 대상: … / 농도 · 제형: … / 기간: … / 결과: … / 효능 분류: …"

- 열 이름 대응은 COLUMNS 한 곳에 둔다. 데이터 담당 답에 따라 여기만 바꾼다.
- 논문 제목 · 저자 · 연도 · DOI · 링크 · 라이선스는 모델에 넘기지 않는다(제목에 시험 대상이
  있어도 모델이 추측하게 하지 않는다, 12/30 사용자). 논문 번호만 source_ids로 쓴다.
- 영어 원문은 기본으로 넘기지 않는다(include_english=False). 진단(real_d_diag)은 늘 끈다.
- 결과 칸의 p값은 CSV 그대로 둔다(따로 붙이지 않는다). 효능 분류 여러 개는 ", "로 잇는다.
- 실제 문장은 코드 · 테스트에 넣지 않는다. CSV는 git 제외 위치(ml/data/)에만 둔다.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sllm.gold_checks_v23 import EFFECT_CLASSES

# 역할 → CSV 열 이름
COLUMNS = {
    "row": "번호",
    "ingredient": "성분",
    "english": "영어 원문",
    "subject": "시험 대상",
    "dose": "농도·제형",
    "duration": "기간",
    "result": "결과",
    "effects": "효능 분류",
    "paper_id": "논문 번호",
}
# 모델에 넘기지 않는 열(출력 · 로그에 들어가면 안 되는 값을 찾을 때 쓴다)
META_COLUMNS = {
    "title": "논문 제목",
    "authors": "저자",
    "year": "연도",
    "doi": "DOI",
    "link": "링크",
    "license": "라이선스",
}
# 비어 있으면 안 되는 역할. "적혀 있지 않음"은 값이므로 비어 있는 것이 아니다.
REQUIRED = ("row", "ingredient", "subject", "dose", "duration", "result", "effects", "paper_id")
# 카드에 들어가는 칸(이 순서로 쓴다)
CARD_FIELDS = (("subject", "시험 대상"), ("dose", "농도 · 제형"), ("duration", "기간"))
NOT_STATED = "적혀 있지 않음"
_NOT_STATED_PART = "적혀 있지 않"
_EFFECT_SPLIT = re.compile(r"\s*[,，、]\s*")
_SPACES = re.compile(r"\s+")
KIND = "literature"
FACT_ID = "F1"


class EvidenceError(ValueError):
    """CSV가 예상한 모양이 아니라 카드를 만들 수 없다."""


@dataclass(frozen=True)
class Row:
    row: str
    ingredient: str
    subject: str
    dose: str
    duration: str
    result: str
    effects: tuple[str, ...]
    paper_id: str
    english: str
    hidden: dict[str, str]  # 모델에 넘기지 않는 값(제목 · 저자 · DOI 등)

    def missing(self) -> dict[str, str]:
        """{역할: "전체" | "일부"} — "적혀 있지 않음"이 칸 전체인지 일부인지."""
        out = {}
        for key, _label in CARD_FIELDS:
            value = getattr(self, key)
            if value == NOT_STATED:
                out[key] = "전체"
            elif _NOT_STATED_PART in value:
                out[key] = "일부"
        return out


def _clean(value: str | None) -> str:
    return _SPACES.sub(" ", value or "").strip()


def parse_effects(text: str) -> tuple[str, ...]:
    """ "장벽, 진정" → ("장벽", "진정"). 9개 분류 밖이거나 중복이면 거부한다."""
    items = tuple(x for x in _EFFECT_SPLIT.split(_clean(text)) if x)
    if not items:
        raise EvidenceError("효능 분류가 비었습니다")
    unknown = [x for x in items if x not in EFFECT_CLASSES]
    if unknown:
        raise EvidenceError(f"효능 분류 {unknown}가 9개 분류 {list(EFFECT_CLASSES)} 밖입니다")
    if len(set(items)) != len(items):
        raise EvidenceError(f"효능 분류가 중복됩니다: {list(items)}")
    return items


def read_rows(text: str) -> list[Row]:
    """CSV 글(utf-8, BOM 허용) → 행 목록. 열 누락 · 중복 열 · 빈 필수 칸 · 중복 번호를 거부한다."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = [_clean(h) for h in next(reader)]
    except StopIteration:
        raise EvidenceError("CSV가 비었습니다") from None
    dup = sorted({h for h in header if header.count(h) > 1})
    if dup:
        raise EvidenceError(f"CSV에 같은 이름의 열이 있습니다: {dup}")
    need = [COLUMNS[k] for k in (*REQUIRED, "english")]
    lost = [c for c in need if c not in header]
    if lost:
        raise EvidenceError(f"CSV에 없는 열: {lost}")
    rows: list[Row] = []
    for n, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) != len(header):
            raise EvidenceError(
                f"{n}번째 줄의 칸 수 {len(cells)}가 머리글 {len(header)}과 다릅니다"
            )
        data = {h: _clean(c) for h, c in zip(header, cells, strict=True)}
        empty = [COLUMNS[k] for k in REQUIRED if not data[COLUMNS[k]]]
        if empty:
            raise EvidenceError(f"{n}번째 줄의 빈 칸: {empty}")
        rows.append(
            Row(
                row=data[COLUMNS["row"]],
                ingredient=data[COLUMNS["ingredient"]],
                subject=data[COLUMNS["subject"]],
                dose=data[COLUMNS["dose"]],
                duration=data[COLUMNS["duration"]],
                result=data[COLUMNS["result"]],
                effects=parse_effects(data[COLUMNS["effects"]]),
                paper_id=data[COLUMNS["paper_id"]],
                english=data[COLUMNS["english"]],
                hidden={k: data[c] for k, c in META_COLUMNS.items() if data.get(c)},
            )
        )
    if not rows:
        raise EvidenceError("CSV에 행이 없습니다")
    numbers = [r.row for r in rows]
    if len(set(numbers)) != len(numbers):
        raise EvidenceError(
            f"번호가 중복됩니다: {sorted({x for x in numbers if numbers.count(x) > 1})}"
        )
    bad_ids = [r.row for r in rows if re.search(r"[\s\[\]]", r.paper_id)]
    if bad_ids:
        raise EvidenceError(f"논문 번호에 공백 · 대괄호가 있습니다(번호 {bad_ids})")
    return rows


def read_csv(path: Path) -> list[Row]:
    return read_rows(path.read_text(encoding="utf-8-sig"))


def to_card(row: Row, include_english: bool = False) -> str:
    """C 모양 근거 글. 제목 · 저자 · DOI는 넣지 않는다."""
    parts = [f"{label}: {getattr(row, key)}" for key, label in CARD_FIELDS]
    parts += [f"결과: {row.result}", f"효능 분류: {', '.join(row.effects)}"]
    card = f"{row.ingredient} 관련 논문 정리: " + " / ".join(parts)
    if include_english:
        card += f" / 영어 원문: {row.english}"
    return card


def to_fact(row: Row, include_english: bool = False) -> dict[str, Any]:
    """서비스 사실 모양(schema.adapt_facts가 받는 항목)."""
    return {
        "fact_id": FACT_ID,
        "kind": KIND,
        "value": to_card(row, include_english),
        "source_ids": [row.paper_id],
    }


def hidden_values(rows: list[Row]) -> list[str]:
    """모델 입력 · 출력 · 로그에 나오면 안 되는 값(제목 · 저자 · DOI · 링크). 연도 · 라이선스는
    짧고 흔한 값이라 뺀다."""
    keys = ("title", "authors", "doi", "link")
    return sorted({r.hidden[k] for r in rows for k in keys if r.hidden.get(k)}, key=len)
