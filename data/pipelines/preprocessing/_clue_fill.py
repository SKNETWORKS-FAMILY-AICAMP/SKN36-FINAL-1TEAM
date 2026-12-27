"""데이터 안의 단서로 채워도 규제 판정이 바뀌지 않는 칸만 채운다 (담당자 요청 2026-12-27).

apply_regulation_links.py가 끝에 부른다. 이미 값이 있는 칸, 한도 숫자, status, 성분 연결은
바꾸지 않는다.
- limit_note: 한도 숫자를 옮기지 못한 까닭과 원문 용도. 원문에는 불순물 기준처럼 한도가 아닌
  숫자도 섞여 있어 숫자는 옮기지 않는다
- product_scope: 식약처 API 글에 적힌 사용 범위
- cas_no: ingredient_cas_added.csv의 번호. 규제 원문에 하나만 적혀 있고, 검사 숫자가 맞고, 다른
  성분과 겹치지 않는 것만 넣었다. 05는 CAS로 규제를 이으므로 이 번호를 빼고 읽는다
"""

import os
import re

from _blank_hints import LIMIT, LIMITS
from _common import require
from _regulation_fixes import Row

CAS_ADDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ingredient_cas_added.csv")
FIELD = re.compile(r"Field of application and/or use\s*:\s*(.*?)\s*(?:\*|\||$)")
# 조건 글에서 용도가 적힌 부분만 봄(주의 문구의 'eyes' 등을 용도로 읽지 않게)
USE_TEXT = re.compile(
    r"(?:사용한도|구분|condiciones|Product Type, body parts|고시원문명)\s*:\s*([^|*]*)"
)
NOT_PERMITTED = re.compile(r"Use for dyeing eyelashes and eyebrows is not permitted", re.IGNORECASE)
USES = (
    (r"hair dye|염모|염색|탈색|tinte|coloración|colou?ring agents", "염모"),
    (r"waving|straighten|alaciad|permanentes|퍼머", "퍼머·스트레이트너"),
    (r"depilat|제모", "제모"),
    (r"perspir|desodor|deodor", "지한·탈취"),
    (r"nail|uñas|손톱", "손발톱"),
    (r"tooth|mouth|\boral\b|dental|bucal|구강", "구강"),
    (r"eyelash|pestañas", "속눈썹"),
    (r"eye (?:products|shadow)|maquillaje de ojos|desmaquillantes de ojos", "눈 화장"),
    (r"hair(?!\s*(?:dye|wav|straight))|두발용|cabello|capilar", "두발"),
)
NOTE = "제품·합계·환산 등 조건이 붙은 원문 한도라 숫자 칸에 옮기지 않음 — conditions 확인"


def uses(row: Row) -> list[str]:
    text = row["product_scope"] or " ".join(USE_TEXT.findall(row["conditions"]))
    text = NOT_PERMITTED.sub("", text)
    return [name for pattern, name in USES if re.search(pattern, text, re.IGNORECASE)]


def limit_reason(row: Row) -> str:
    """한도 숫자가 있는데 옮기지 못한 행에 적을 설명. 해당하지 않으면 빈 글자"""
    if (
        row["status"] == "prohibited"
        or any(row[c] for c in (*LIMITS, "limit_note"))
        or not LIMIT.search(row["conditions"])
    ):
        return ""
    names = uses(row)
    return f"원문 용도에 {' · '.join(names)} 포함 · {NOTE}" if names else NOTE


def with_clues(rows: list[Row]) -> list[Row]:
    """빈 적용 제품과 한도 설명을 적은 새 규제 목록"""
    new = []
    for r in rows:
        field = FIELD.search(r["conditions"])
        if not r["product_scope"] and field and field[1]:
            r = {**r, "product_scope": field[1]}
        new.append({**r, "limit_note": r["limit_note"] or limit_reason(r)})
    return new


def valid_cas(number: str) -> bool:
    digits = number.replace("-", "")
    total = sum(int(d) * i for i, d in enumerate(reversed(digits[:-1]), 1))
    return total % 10 == int(digits[-1])


def with_cas(ingredients: list[Row], added: list[Row]) -> list[Row]:
    """표의 CAS 번호로 빈 cas_no를 채운 새 성분 목록. 여러 번 돌려도 같다"""
    numbers = {(a["name_ko"], a["inci_name"]): a["cas_no"] for a in added}
    require(len(numbers) == len(added), "CAS 추가 표에 같은 성분이 두 번 있음")
    used = {n for i in ingredients for n in i["cas_no"].split(", ")}
    new = []
    for i in ingredients:
        number = numbers.pop((i["name_ko"], i["inci_name"]), "")
        if number and i["cas_no"] != number:
            require(not i["cas_no"], ("CAS가 이미 있는 성분", i["name_ko"], i["cas_no"]))
            require(valid_cas(number) and number not in used, ("CAS가 틀렸거나 겹침", number))
            used.add(number)
            i = {**i, "cas_no": number}
        new.append(i)
    require(not numbers, ("성분 사전에 없는 이름", sorted(numbers)[:3]))
    return new


def without_added_cas(ingredients: list[Row], added: list[Row]) -> list[Row]:
    """규제를 성분에 잇는 05에서 쓸 목록. 나중에 채운 번호로는 잇지 않게 다시 비운다"""
    filled = {(a["name_ko"], a["inci_name"], a["cas_no"]) for a in added}
    return [
        {**i, "cas_no": ""} if (i["name_ko"], i["inci_name"], i["cas_no"]) in filled else i
        for i in ingredients
    ]
