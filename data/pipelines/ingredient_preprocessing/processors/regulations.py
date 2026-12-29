# ruff: noqa: E501  (긴 한국어 안내 문구)
"""CosIng 부속서, 식약처 사용제한 원료, 영국 부속서, 멕시코 고시, 미국 CFR을 규제 표로 만든다. 원본은 읽기만 한다.

  python -m data.pipelines.ingredient_preprocessing.processors.regulations --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.regulations           전처리/ 에 저장

ingredients.py 를 먼저 실행해야 한다.
일본 원문과 미국 M020(자외선 차단제)은 아직 들어 있지 않다. ASEAN 부속서는 regulation_asean.py 가 읽는다. 표에 없다고 허용이라는 뜻이 아니다.
성분 ID를 못 찾은 조항은 전처리/규제_미연결.csv 에 나온다. ingredient_id 칸을 채우고 다시 실행하면 연결한다.
"""

import collections
import json
import re
import sys

from ..common.dictionaries import annex_tables
from ..common.files import read_csv, write_csv
from ..common.normalization import CAS, norm, split_inci
from ..common.paths import OUT, ROOT, delivery_folder, latest, relative
from . import ingredients as master
from . import regulation_asean, regulation_gb_mx, regulation_us

EU = ["FR", "DE", "IT", "ES"]
MFDS_COUNTRY = {
    "EU": EU,
    "유럽": EU,
    "아세안": ["VN", "ID", "TH", "MY", "SG", "PH"],
    "일본": ["JP"],
    "미국": ["US"],
}
MFDS_TYPE = {
    "금지": ("banned", "금지"),
    "한도": ("restricted", "조건부 사용"),
    "한도/금지": ("restricted", "확인 필요"),
}
ANNEX_TYPE = {
    "II": ("banned", "금지"),
    "III": ("restricted", "조건부 사용"),
    "IV": ("allowed_list", "조건부 사용"),
    "V": ("allowed_list", "조건부 사용"),
    "VI": ("allowed_list", "조건부 사용"),
}
# 특정 용도만 금지하거나 예외가 있는 조항은 "금지"로 단정하지 않는다
QUALIFIED = re.compile(r"(?i)when used|except|with the exception|other than|unless|단서|제외")
HEADER = [
    "regulation_id",
    "ingredient_id",
    "country_code",
    "substance_name",
    "cas_no",
    "type",
    "judgement",
    "max_concentration",
    "product_scope",
    "conditions",
    "reference",
    "original_region",
    "match_method",
    "source_id",
    "source_file",
    "as_of",
    "review_status",
]


def clean(value):
    value = " ".join(str(value or "").split())
    return "" if value == "-" else value


def names_index():
    """성분명 → 성분 ID. 동의어 묶음 문자열(mixed)은 쓰지 않는다."""
    delivery = latest(OUT / "전달")
    main_names, aliases = collections.defaultdict(set), collections.defaultdict(set)
    for row in read_csv(delivery / "ingredient.csv"):
        if row["name_en"]:
            main_names[norm(row["name_en"])].add(row["ingredient_id"])
    for row in read_csv(delivery / "ingredient_alias.csv"):
        if row["lang"] == "en":
            aliases[norm(row["alias"])].add(row["ingredient_id"])
    return main_names, aliases


def find(names, main_names, aliases):
    """이름이 정확히 같고 후보가 하나일 때만 ID를 준다."""
    for method, table in (("name", main_names), ("alias", aliases)):
        found = set()
        for name in names:
            found |= table.get(norm(name), set())
        if len(found) == 1:
            return found.pop(), method
        if found:
            return "", "ambiguous"
    return "", "unmatched"


def from_cosing(main_names, aliases):
    folder = latest(ROOT / "CosIng")
    rows, skipped = [], []
    for path, annex, preamble, body, raw_column in annex_tables(folder):
        updated = re.search(
            r"(\d{2})/(\d{2})/(\d{4})", " ".join(sum(preamble, [])).split("Last update:")[-1]
        )
        as_of = f"{updated[3]}-{updated[2]}-{updated[1]}" if updated else ""
        kind, judgement = ANNEX_TYPE[annex]

        def column(line, word, raw_column=raw_column):
            return raw_column(line, word).strip()

        for line in body:
            if not line or not line[0].strip():
                continue
            chemical = clean(column(line, "Chemical name"))
            glossary = column(line, "Common Ingredients Glossary") or column(
                line, "Identified INGREDIENTS"
            )
            inci = [clean(n) for n in split_inci(glossary) if clean(n)]
            where = f"Annex {annex} #{line[0].strip()}"
            if not chemical and not inci or re.match(r"(?i)moved or deleted|deleted", chemical):
                skipped.append(["COSING", "EU", chemical or where, "삭제·이동된 번호"])
                continue
            targets = collections.OrderedDict()
            for name in inci:  # 한 조항에 묶인 성분은 각각 한 행
                ident, method = find([name], main_names, aliases)
                targets.setdefault(ident or f"?{name}", (name, ident, method))
            if not any(t[1] for t in targets.values()):
                ident, method = find([chemical], main_names, aliases)
                targets = {ident or "?": (chemical, ident, method)}
            value = judgement
            if annex == "II" and QUALIFIED.search(chemical):
                value = "확인 필요"
            conditions = " | ".join(
                filter(
                    None,
                    (clean(column(line, "Other")), clean(column(line, "Wording of conditions"))),
                )
            )
            for name, ident, method in targets.values():
                for country in EU:
                    rows.append(
                        [
                            ident,
                            country,
                            name or chemical,
                            "|".join(CAS.findall(column(line, "CAS Number"))),
                            kind,
                            value,
                            clean(column(line, "Maximum concentration")),
                            clean(column(line, "Product Type")),
                            conditions,
                            where,
                            "EU",
                            method,
                            "COSING",
                            relative(path),
                            as_of,
                            "auto",
                        ]
                    )
    return rows, skipped


def from_mfds():
    items, folder = master.load("식약처_사용제한원료")
    links = {(norm(r["name_ko"]), norm(r["name_en"])): r for r in read_csv(OUT / "연결결과.csv")}
    rows, skipped, seen = [], [], set()
    for item in items:
        region, name = master.text(item, "COUNTRY_NAME"), master.text(item, "INGR_STD_NAME")
        if region not in MFDS_COUNTRY:
            skipped.append(["MFDS_LIMIT", region, name, "대상 14개국 아님"])
            continue
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key in seen:
            skipped.append(["MFDS_LIMIT", region, name, "완전히 같은 중복 행"])
            continue
        seen.add(key)
        link = links.get((norm(name), norm(master.text(item, "INGR_ENG_NAME"))))
        if link is None:
            sys.exit(f"연결결과에 없는 물질: {name}. ingredients.py 를 다시 실행하세요.")
        kind, judgement = MFDS_TYPE[item["REGULATE_TYPE"]]
        notice = master.text(item, "NOTICE_INGR_NAME")
        provision = master.text(item, "PROVIS_ATRCL")
        if judgement == "금지" and QUALIFIED.search(f"{name} {notice} {provision}"):
            judgement = "확인 필요"
        conditions = " | ".join(filter(None, (master.text(item, "LIMIT_COND"), provision)))
        for country in MFDS_COUNTRY[region]:
            rows.append(
                [
                    link["ingredient_id"],
                    country,
                    notice or name,
                    "|".join(CAS.findall(master.text(item, "CAS_NO"))),
                    kind,
                    judgement,
                    "",
                    "",
                    conditions,
                    "",
                    region,
                    link["match_method"],
                    "MFDS_LIMIT",
                    folder,
                    "",
                    "auto",
                ]
            )
    return rows, skipped


def manual_links():
    """사람이 정한 연결: 규제_미연결.csv 의 ingredient_id, 멕시코_연결후보.csv 의 approve=Y."""
    links, typed = collections.defaultdict(list), {}
    path = OUT / "규제_미연결.csv"
    if path.exists():
        for r in read_csv(path):
            if r["ingredient_id"].strip():
                typed[(r["source_id"], r["substance_name"])] = r["ingredient_id"].strip()
                links[(r["source_id"], r["substance_name"])] += (
                    r["ingredient_id"].strip().split("|")
                )
    path = OUT / "멕시코_연결후보.csv"
    if path.exists():
        for r in read_csv(path):
            if r["approve"].strip().upper() == "Y" and r["candidate_id"]:
                links[("MX_DOF", r["substance_name"])].append(r["candidate_id"])
    known = {r["ingredient_id"] for r in read_csv(latest(OUT / "전달") / "ingredient.csv")}
    wrong = sorted({i for ids in links.values() for i in ids} - known)
    if wrong:
        sys.exit(f"연결 파일에 없는 성분 ID가 있습니다: {', '.join(wrong[:5])}")
    return links, typed


def apply_manual(rows, links):
    """한 조항에 성분을 여럿 승인하면 성분마다 한 행으로 늘린다."""
    result = []
    for row in rows:  # row: [ingredient_id, ..., match_method(11), source_id(12), ...]
        ids = sorted(set(links.get((row[12], row[2]), [])))
        if not ids:
            result.append(row)
        for ident in ids:
            result.append([ident, *row[1:11], "manual", *row[12:]])
    return result


def unmatched_list(rows, filled):
    listed = collections.OrderedDict()
    for row in rows:
        if not row[0] or row[11] == "manual":
            listed.setdefault(
                (row[12], row[2]),
                [row[12], row[2], row[4], row[3], filled.get((row[12], row[2]), "")],
            )
    return sorted(listed.values())


def summarize(rows):
    """성분×국가마다 가장 엄격한 판정. 출처끼리 다르면 확인 필요로 표시한다."""
    groups = collections.defaultdict(list)
    for row in rows:
        if row[1]:
            groups[(row[1], row[2])].append(row)
    result = []
    for (ident, country), group in sorted(groups.items()):
        kinds = {row[5] for row in group}
        sources = collections.defaultdict(set)
        for row in group:
            sources[row[13]].add("banned" if row[5] == "banned" else "other")
        differ = len(sources) > 1 and len({frozenset(v) for v in sources.values()}) > 1
        mixed = "banned" in kinds and len(kinds) > 1
        check = differ or mixed or any(row[6] == "확인 필요" for row in group)
        values = {row[6] for row in group}  # 용도 한정 금지는 "금지"로 올리지 않는다
        strictest = (
            "금지" if "금지" in values else "확인 필요" if "확인 필요" in values else "조건부 사용"
        )
        result.append(
            [
                ident,
                country,
                strictest,
                "Y" if check else "",
                "|".join(sorted(sources)),
                len(group),
                "auto",
            ]
        )
    return result


def main():
    main_names, aliases = names_index()
    cosing, skipped_cosing = from_cosing(main_names, aliases)
    mfds, skipped_mfds = from_mfds()
    finder = lambda names: find(names, main_names, aliases)  # noqa: E731
    uk, skipped_uk = regulation_gb_mx.uk(finder, ANNEX_TYPE)
    mexico, _ = regulation_gb_mx.mexico(finder)
    asean, skipped_asean = regulation_asean.asean(finder)
    us, _ = regulation_us.us(finder)
    links, filled = manual_links()
    cosing, mfds, uk, mexico, asean, us = (
        apply_manual(part, links) for part in (cosing, mfds, uk, mexico, asean, us)
    )
    rows = [
        [f"FC-REG-{n:06d}", *row]
        for n, row in enumerate(cosing + mfds + uk + mexico + asean + us, 1)
    ]
    summary = summarize(rows)
    for label, part in (
        ("CosIng", cosing),
        ("식약처", mfds),
        ("영국", uk),
        ("멕시코", mexico),
        ("ASEAN", asean),
        ("미국 CFR", us),
    ):
        empty = sum(not r[0] for r in part)
        print(
            f"{label}: {len(part):,}행 (성분 ID 없음 {empty:,})  "
            + " / ".join(
                f"{k} {v:,}" for k, v in collections.Counter(r[5] for r in part).most_common()
            )
        )
    print("국가별 행:", dict(sorted(collections.Counter(r[2] for r in rows).items())))
    print(
        f"성분×국가 판정 {len(summary):,}건, 그중 확인 필요 표시 {sum(bool(r[3]) for r in summary):,}"
    )
    if "--check" in sys.argv:
        return
    delivery = delivery_folder()
    ident_delivery = latest(OUT / "전달")
    write_csv(delivery / "regulation.csv", HEADER, rows)
    write_csv(
        OUT / "규제_판정요약.csv",
        [
            "ingredient_id",
            "country_code",
            "judgement",
            "needs_check",
            "sources",
            "row_count",
            "review_status",
        ],
        summary,
    )
    write_csv(
        OUT / "제외목록_규제.csv",
        ["source_id", "region", "name", "reason"],
        skipped_cosing + skipped_mfds + skipped_uk + skipped_asean,
    )
    write_csv(
        OUT / "규제_미연결.csv",
        ["source_id", "substance_name", "type", "cas_no", "ingredient_id"],
        unmatched_list(cosing + mfds + uk + mexico + asean + us, filled),
    )
    print(
        f"저장: {relative(delivery)}/regulation.csv (성분 표: {ident_delivery.name}), "
        "전처리/규제_판정요약.csv, 규제_미연결.csv, 제외목록_규제.csv"
    )


if __name__ == "__main__":
    main()
