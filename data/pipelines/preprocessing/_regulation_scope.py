"""우리 제품(토너·세럼·크림·클렌저)에 쓰는 한도가 아닌 규제 행에 그 까닭을 적는다.

원문이 "두발용 5%, 기타 제품에는 사용금지"처럼 정해진 제품에만 쓰게 한 행은 한도 칸이 비어
있어 '확인 필요'로만 보였다(담당자 승인 2026-12-27). 설명(limit_note)만 적고 한도 숫자와
판정(status)은 바꾸지 않는다. 이미 설명이 있는 행도 그대로 둔다.
"""

import re

from _regulation_fixes import Row

OTHERS_BANNED = re.compile(r"기타\s*제품에는\s*사용\s*금지")
# (원문 말, 제품 이름) 위에서부터 봄. 한 행에 여러 용도가 있으면 모두 적음
KR_USES = (
    (r"염모제|탈염|탈색", "염모제"),
    (r"퍼머넌트|스트레이트너", "퍼머·스트레이트너"),
    (r"제모", "제모제"),
    (r"두발용\s*제품|샴푸|헤어로션", "두발용"),
    (r"손발톱|손톱", "손발톱용"),
    (r"속눈썹", "속눈썹·눈썹 착색용"),
    (r"외음부", "외음부 세정제"),
)
JP_HEAD_ONLY = re.compile(r"\[범위: 두부에만 쓰는 제품 이외\][^\[]*금지")
SOAP_ONLY = re.compile(r"화장 비누에만 사용")
NOT_OURS = "우리 제품 해당 없음"
OTHER_LIMIT = " · 보존제로 쓸 때의 한도는 이 성분의 다른 행에 있음"


def scope_note(row: Row) -> str:
    """이 행에 적을 설명. 해당하지 않는 행은 빈 글자"""
    text = row["conditions"]
    if row["jurisdiction_code"] == "KR" and OTHERS_BANNED.search(text):
        uses = [name for pattern, name in KR_USES if re.search(pattern, text)]
        if uses:
            return (
                f"원문에 정한 용도({' · '.join(uses)})에만 사용, 기타 제품 사용 금지 — {NOT_OURS}"
            )
    if row["jurisdiction_code"] == "JP" and JP_HEAD_ONLY.search(text):
        return f"머리에만 쓰는 제품 전용, 그 밖의 제품 사용 금지 — {NOT_OURS}"
    if row["jurisdiction_code"] == "KR" and SOAP_ONLY.search(text):
        return "화장 비누에만 사용 — 토너·세럼·크림에는 쓸 수 없음"
    return ""


def with_scope_notes(rows: list[Row]) -> list[Row]:
    """설명이 빈 제한·허용 행에 용도 설명을 적은 새 목록"""
    preservative = {
        (r["jurisdiction_code"], r["ingredient_id"])
        for r in rows
        if r["list_type"] == "preservative" and (r["leave_on_max_pct"] or r["rinse_off_max_pct"])
    }
    new = []
    for r in rows:
        note = scope_note(r) if r["status"] != "prohibited" and not r["limit_note"] else ""
        if (
            note
            and r["ingredient_id"]
            and (r["jurisdiction_code"], r["ingredient_id"]) in preservative
        ):
            note += OTHER_LIMIT
        new.append({**r, "limit_note": note or r["limit_note"]})
    return new


def missing_scope_notes(rows: list[Row]) -> list[str]:
    """다른 제품에는 금지라고 적혀 있는데 설명이 없는 행의 규제 번호 (verify_outputs.py가 멈춤)

    scope_note가 모르는 용도 이름이 새로 들어와도 걸리도록, 원문 말만 보고 찾는다.
    """
    return [
        r["reg_id"]
        for r in rows
        if r["status"] != "prohibited"
        and not r["limit_note"]
        and (OTHERS_BANNED.search(r["conditions"]) or scope_note(r))
    ]
