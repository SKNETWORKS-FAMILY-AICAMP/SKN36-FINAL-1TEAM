"""묶음 규제("…와 그 염류" 등)에 드는데 빠졌던 성분을 규제 표에 잇는다 (담당자 승인, 날짜는 표에).

apply_regulation_fixes.py 다음, 13_paper_effects.py 앞에 돌린다. 이을 성분과 이유는
regulation_links.csv에 있다. 규제 행을 본떠 성분별 행을 붙이고, 이름이 같은 물질이면(direct)
그 행에 바로 잇는다. 원문 단서에 맞으면 쓸 수 있는 금지(conditional)는 "조건부 금지"로
붙인다(05와 같은 형식: list_type은 prohibited, status는 restricted).
이미 있는 연결은 바꾸지 않고, 여러 번 돌려도 결과가 같다.
끝으로 다른 제품에는 금지인 행의 빈 설명을 적는다(_regulation_scope.py).
원문에 단서가 있고 판정이 바뀌지 않는 빈칸도 채운다(_clue_fill.py).
"""

import argparse
import os
import re

from _clue_fill import CAS_ADDED, with_cas, with_clues
from _common import paths, rd, require, write
from _regulation_fixes import PARENT_NAME_LENGTH, Row, linked_row, with_note
from _regulation_scope import with_scope_notes
from apply_regulation_fixes import MFDS_SOURCE, counts, linked, recounted

LINKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "regulation_links.csv")
APPROVED = "성분 연결: AI 판단·담당자 승인"  # 뒤에 줄마다 적힌 승인 날짜를 붙임
DIRECT = "direct"
CONDITIONAL = "conditional"


def approval(link: Row, note: str) -> str:
    return f"{APPROVED} {link['approved_on']} · {note}"


def member_conditions(row: Row, approved: str) -> str:
    """본뜬 행의 조건 글에 어느 묶음의 구성원인지와 이은 이유를 적는다"""
    text = re.sub(r"\(구성원은 식약처가[^)]*\)", "", row["conditions"])
    # 본뜬 성분의 이름만 적힌 용어명 칸은 새 성분에 맞지 않음
    own = re.escape(row["raw_name"])
    text = re.sub(rf"glossary_name: {own}[ ,]*\| ", "", text, flags=re.IGNORECASE)
    if not re.search("원문묶음:|원료명:|고시원문명:", text):
        title = f"{row['jurisdiction_code']} {row['ref_no'] or '(번호 없음)'}번"
        name = row["raw_name"][:PARENT_NAME_LENGTH]
        text = " | ".join(filter(None, (f"원문묶음: {title} '{name}'의 구성원", text)))
    return with_note(text, approved)


def conditional_ban(row: Row, link: Row) -> Row:
    """'예외 있는 금지' 행을 본떠, 이 성분은 조건에 걸릴 때만 금지로 적는다"""
    require(row["status"] == "prohibited", ("금지 행이 아님", row["reg_id"]))
    parts = member_conditions(row, approval(link, "원문 단서 적용")).split(" | ")
    parts = [p for p in parts if not p.startswith("예외 있는 금지:")]
    # 부모 행의 비고는 부모 행을 정리할 때의 확인 메모라 옮기지 않음
    conditions = " | ".join([f"조건부 금지: {link['note']}", *parts])
    return {"status": "restricted", "limit_note": "", "conditions": conditions}


def link_rows(rows: list[Row], links: list[Row], ingredients: list[Row]) -> list[Row]:
    """이을 성분을 붙인 새 규제 행 목록"""
    rows = [dict(r) for r in rows]
    by_id = {r["reg_id"]: r for r in rows}
    require(len(by_id) == len(rows), "규제 번호 중복")
    by_name = {i["name_ko"]: i for i in ingredients}
    for link in links:
        require(link["like_reg_id"] in by_id, ("본뜰 규제 행이 없음", link))
        require(link["name_ko"] in by_name, ("성분 사전에 없는 이름", link))
        row, ingredient = by_id[link["like_reg_id"]], by_name[link["name_ko"]]
        require(ingredient["inci_name"] == link["inci_name"], ("영문명이 다름", link))
        target = ingredient["ingredient_id"]
        if link["mode"] == DIRECT:
            require(row["ingredient_id"] in ("", target), ("다른 성분에 이어진 행", link))
            row["ingredient_id"] = target
            row["conditions"] = with_note(row["conditions"], approval(link, link["note"]))
            continue
        korean = row["jurisdiction_code"] == "KR" or row["source_id"] == MFDS_SOURCE
        name = link["name_ko"] if korean else link["inci_name"] or link["name_ko"]
        if link["mode"] == CONDITIONAL:
            changes = conditional_ban(row, link)
        else:
            changes = {"conditions": member_conditions(row, approval(link, link["note"]))}
        new = linked_row(row, target, name, **changes)
        old = by_id.get(new["reg_id"])
        require(old is None or old["ingredient_id"] == target, ("다른 성분에 이어진 행", link))
        if old is None:
            by_id[new["reg_id"]] = new
            rows.append(new)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="묶음 규제에 빠진 성분 잇기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="고칠 정리 폴더(또는 FITCH_OUT_DIR)")
    parser.parse_args()
    out = paths()["OUT"]
    names = ("regulations", "ingredients", "countries")
    files = {n: os.path.join(out, f"{n}.csv") for n in names}
    old = rd(files["regulations"])
    ingredients = rd(files["ingredients"])
    new = with_clues(with_scope_notes(link_rows(old, rd(LINKS), ingredients)))
    countries = rd(files["countries"])
    for country in countries:
        code = country["jurisdiction_code"]
        before, after = counts(old, code), counts(new, code)
        if before != after:
            country["reg_data_status"] = recounted(country["reg_data_status"], before, after)
    write(files["regulations"], new, list(old[0]))
    write(files["ingredients"], with_cas(ingredients, rd(CAS_ADDED)), list(ingredients[0]))
    write(files["countries"], countries, list(countries[0]))
    print(f"규제 {len(old)} → {len(new)}행 · 성분 연결 {linked(old)} → {linked(new)}행")


if __name__ == "__main__":
    main()
