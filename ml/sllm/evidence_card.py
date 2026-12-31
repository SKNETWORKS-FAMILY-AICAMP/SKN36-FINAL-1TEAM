"""데이터 담당의 논문 근거 CSV 한 행 → 학습한 C 모양 근거 글(한국어 정리 칸).

C 모양(literature_v2.c_paper):
  "{성분} 관련 논문 정리: 시험 대상: … / 농도 · 제형: … / 기간: … / 결과: … / 효능 분류: …"

- 열 이름 대응은 COLUMNS 한 곳에 둔다. 데이터 담당 답에 따라 여기만 바꾼다.
- 논문 제목 · 저자 · 연도 · DOI · 링크 · 라이선스는 모델에 넘기지 않는다(제목에 시험 대상이
  있어도 모델이 추측하게 하지 않는다, 12/30 사용자). 논문 번호만 source_ids로 쓴다.
- 영어 원문은 기본으로 넘기지 않는다(include_english=False). 진단(real_d_diag)은 늘 끈다.
- 결과 칸의 p값은 CSV 그대로 둔다(따로 붙이지 않는다). 효능 분류 여러 개는 ", "로 잇는다.
- 실제 문장은 코드 · 테스트에 넣지 않는다. CSV는 git 제외 위치(ml/data/)에만 둔다.

12/31 예시 17건(새 열)
- 연구 종류(사람/동물/세포) · 결과 방향(좋아짐/차이 없음/나빠짐) 열이 있으면 값을 검사하고
  Row.kind · Row.direction에 둔다. 연구 종류는 시험 대상의 앞말과 같아야 한다.
- 카드 B(with_direction=True)만 "결과 방향: …"을 결과 뒤 · 효능 분류 앞에 넣는다.
  기본은 A(넣지 않음).
- 시험 대상 근거(영어) · 확인한 곳 · 문장 위치 · 비고는 모델에 넘기지 않는다(hidden).
- 효능 허용 목록은 부르는 쪽이 정한다(기본은 학습한 9개). 엑셀은 evidence_xlsx로 읽는다.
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
# 있으면 읽는 열(예시 17건부터)
OPTIONAL_COLUMNS = {"kind": "연구 종류", "direction": "결과 방향"}
KINDS = ("사람", "동물", "세포")
DIRECTIONS = ("좋아짐", "차이 없음", "나빠짐")
# 모델에 넘기지 않는 새 열(누출 검사에만 쓴다)
EXTRA_HIDDEN_COLUMNS = {
    "subject_basis": "시험 대상 근거 (영어)",
    "subject_where": "시험 대상을 확인한 곳",
    "dose_where": "농도·기간을 확인한 곳",
    "sentence_where": "문장 위치",
    "remark": "비고",
}
DIRECTION_LABEL = "결과 방향"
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
    kind: str = ""  # 연구 종류(열이 없으면 "")
    direction: str = ""  # 결과 방향(열이 없으면 "")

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


def parse_effects(text: str, allowed: tuple[str, ...] = EFFECT_CLASSES) -> tuple[str, ...]:
    """ "장벽, 진정" → ("장벽", "진정"). 허용 목록(기본 9개 분류) 밖이거나 중복이면 거부한다."""
    items = tuple(x for x in _EFFECT_SPLIT.split(_clean(text)) if x)
    if not items:
        raise EvidenceError("효능 분류가 비었습니다")
    unknown = [x for x in items if x not in allowed]
    if unknown:
        raise EvidenceError(f"효능 분류 {unknown}가 허용 분류 {list(allowed)} 밖입니다")
    if len(set(items)) != len(items):
        raise EvidenceError(f"효능 분류가 중복됩니다: {list(items)}")
    return items


def read_rows(text: str, allowed: tuple[str, ...] = EFFECT_CLASSES) -> list[Row]:
    """CSV 글(utf-8, BOM 허용) → 행 목록. 열 누락 · 중복 열 · 빈 필수 칸 · 중복 번호를 거부한다."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = next(reader)
    except StopIteration:
        raise EvidenceError("CSV가 비었습니다") from None
    return rows_from_table(header, reader, allowed)


def _optional(data: dict[str, str], key: str, allowed: tuple[str, ...], n: int) -> str:
    column = OPTIONAL_COLUMNS[key]
    if column not in data:
        return ""
    value = data[column]
    if value not in allowed:
        raise EvidenceError(f"{n}번째 줄의 {column} '{value}'가 {list(allowed)} 밖입니다")
    return value


def rows_from_table(header_cells, body, allowed: tuple[str, ...] = EFFECT_CLASSES) -> list[Row]:
    """머리글 + 행(CSV · 엑셀 공통) → 행 목록."""
    header = [_clean(h) for h in header_cells]
    dup = sorted({h for h in header if header.count(h) > 1})
    if dup:
        raise EvidenceError(f"CSV에 같은 이름의 열이 있습니다: {dup}")
    need = [COLUMNS[k] for k in (*REQUIRED, "english")]
    lost = [c for c in need if c not in header]
    if lost:
        raise EvidenceError(f"CSV에 없는 열: {lost}")
    rows: list[Row] = []
    for n, cells in enumerate(body, start=2):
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
        kind = _optional(data, "kind", KINDS, n)
        direction = _optional(data, "direction", DIRECTIONS, n)
        subject = data[COLUMNS["subject"]]
        if kind and not subject.startswith(f"{kind}("):
            raise EvidenceError(f"{n}번째 줄의 시험 대상이 연구 종류 '{kind}('로 시작하지 않습니다")
        hidden = {k: data[c] for k, c in META_COLUMNS.items() if data.get(c)}
        hidden |= {k: data[c] for k, c in EXTRA_HIDDEN_COLUMNS.items() if data.get(c)}
        rows.append(
            Row(
                row=data[COLUMNS["row"]],
                ingredient=data[COLUMNS["ingredient"]],
                subject=data[COLUMNS["subject"]],
                dose=data[COLUMNS["dose"]],
                duration=data[COLUMNS["duration"]],
                result=data[COLUMNS["result"]],
                effects=parse_effects(data[COLUMNS["effects"]], allowed),
                paper_id=data[COLUMNS["paper_id"]],
                english=data[COLUMNS["english"]],
                hidden=hidden,
                kind=kind,
                direction=direction,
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


def read_csv(path: Path, allowed: tuple[str, ...] = EFFECT_CLASSES) -> list[Row]:
    return read_rows(path.read_text(encoding="utf-8-sig"), allowed)


def read_xlsx(
    path: Path, sheet: str | None = None, allowed: tuple[str, ...] = EFFECT_CLASSES
) -> list[Row]:
    from sllm.evidence_xlsx import read_table

    _name, header, body = read_table(path, sheet)
    return rows_from_table(header, body, allowed)


def read_any(path: Path, allowed: tuple[str, ...] = EFFECT_CLASSES) -> list[Row]:
    """.xlsx면 엑셀, 아니면 CSV."""
    if path.suffix.lower() == ".xlsx":
        return read_xlsx(path, allowed=allowed)
    return read_csv(path, allowed)


def to_card(row: Row, include_english: bool = False, with_direction: bool = False) -> str:
    """C 모양 근거 글. 제목 · 저자 · DOI는 넣지 않는다. with_direction이면 카드 B."""
    parts = [f"{label}: {getattr(row, key)}" for key, label in CARD_FIELDS]
    parts.append(f"결과: {row.result}")
    if with_direction:
        if not row.direction:
            raise EvidenceError(f"번호 {row.row}에 결과 방향이 없어 카드 B를 만들 수 없습니다")
        parts.append(f"{DIRECTION_LABEL}: {row.direction}")
    parts.append(f"효능 분류: {', '.join(row.effects)}")
    card = f"{row.ingredient} 관련 논문 정리: " + " / ".join(parts)
    if include_english:
        card += f" / 영어 원문: {row.english}"
    return card


def to_fact(
    row: Row, include_english: bool = False, with_direction: bool = False
) -> dict[str, Any]:
    """서비스 사실 모양(schema.adapt_facts가 받는 항목)."""
    return {
        "fact_id": FACT_ID,
        "kind": KIND,
        "value": to_card(row, include_english, with_direction),
        "source_ids": [row.paper_id],
    }


def hidden_values(rows: list[Row]) -> list[str]:
    """모델 입력 · 출력 · 로그에 나오면 안 되는 값(제목 · 저자 · DOI · 링크). 연도 · 라이선스는
    짧고 흔한 값이라 뺀다."""
    keys = ("title", "authors", "doi", "link")
    return sorted({r.hidden[k] for r in rows for k in keys if r.hidden.get(k)}, key=len)


def long_hidden_values(rows: list[Row], min_len: int = 20) -> list[str]:
    """새 숨김 열 중 긴 글(영어 근거 · 비고). 짧은 값('초록' 등)은 카드와 겹칠 수 있어 뺀다."""
    keys = ("subject_basis", "remark")
    return sorted(
        {r.hidden[k] for r in rows for k in keys if len(r.hidden.get(k, "")) >= min_len}, key=len
    )
