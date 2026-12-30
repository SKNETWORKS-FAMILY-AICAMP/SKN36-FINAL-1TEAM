# ruff: noqa: E501  (긴 한국어 안내 문구)
"""성분 마스터를 만든다. 원본은 읽기만 하고 결과는 전처리/ 폴더에 쓴다.

  python -m data.pipelines.ingredient_preprocessing.processors.ingredients --check   결과 건수만 확인 (파일을 쓰지 않음)
  python -m data.pipelines.ingredient_preprocessing.processors.ingredients           전처리/ 에 저장

기준: README.md
- 식약처 원료성분 전체 + 사용제한 원료 중 대상 국가에 걸린 물질
- 자동 연결은 이름이 같을 때만: 한글명 → 영문명 → 협회 성분사전(구명칭 포함).
- CAS·CosIng 으로 찾은 것은 다른 물질일 수 있어 합치지 않고 전처리/ingredient_match_candidates.csv 에 후보로 남긴다.
  그 파일의 approve 칸에 Y 를 쓰고 다시 실행하면 연결한다.
- 후보가 둘 이상이면 연결하지 않는다. 비슷한 이름은 합치지 않는다.
- CAS가 빈 원료성분은 CosIng에서 INCI명·CAS가 하나씩인 경우에만 채우고 cas_source 에 표시한다.
- 한 번 준 ID는 전처리/ingredient_id_registry.csv 에 남겨 다음 실행에도 그대로 쓴다.
"""

import collections
import json
import sys

from ..common import dictionaries
from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.normalization import CAS, norm
from ..common.paths import ROOT, delivery_folder, latest, relative

TARGET = {"EU", "유럽", "아세안", "일본", "미국"}  # 대상 14개국에 해당하는 식약처 국가 표기


def load(name):
    """가장 최근 수집 폴더의 모든 쪽을 읽는다."""
    folder = latest(ROOT / name)
    items = []
    for page in sorted(folder.glob("page_*.json")):
        body = json.loads(page.read_bytes())["body"]
        items += [x.get("item", x) for x in body["items"]]
    if len(items) != int(body["totalCount"]):
        sys.exit(f"{name}: 건수 불일치 {len(items)} / {body['totalCount']}")
    return items, relative(folder)


def text(item, key):
    value = " ".join(str(item.get(key) or "").split())
    return "" if value == "-" else value


def index(rows, values):
    found = collections.defaultdict(set)
    for number, row in enumerate(rows):
        for value in values(row):
            found[value].add(number)
    return found


def read_approved():
    """ingredient_match_candidates.csv 에서 사람이 Y 로 승인한 것."""
    path = artifact_path("ingredient_match_candidates.csv")
    if not resolve_read_path(path).exists():
        return set()
    return {
        (norm(r["name_ko"]), norm(r["name_en"]), r["candidate_key"])
        for r in read_csv(path)
        if r["approve"].strip().upper() == "Y"
    }


def build():
    approved = read_approved()
    raw, raw_path = load("식약처_원료성분")
    limit, limit_path = load("식약처_사용제한원료")
    nation, nation_path = load("식약처_사용제한원료_나라별")

    rows = []
    for item in raw:
        rows.append(
            {
                "key": "raw:" + norm(text(item, "INGR_KOR_NAME")),
                "name_ko": text(item, "INGR_KOR_NAME"),
                "name_en": text(item, "INGR_ENG_NAME"),
                "cas": CAS.findall(text(item, "CAS_NO")),
                "origin_note": text(item, "ORIGIN_MAJOR_KOR_NAME"),
                "synonym": text(item, "INGR_SYNONYM"),
                "source_id": "MFDS_INGR",
                "match_status": "master",
                "codes": set(),
                "kcia": set(),
                "cas_source": "MFDS" if CAS.search(text(item, "CAS_NO")) else "",
            }
        )

    words, words_path = dictionaries.kcia()
    annex, annex_path = dictionaries.cosing()
    supplement = dictionaries.single_cas(annex)
    for row in rows:
        if not row["cas"] and norm(row["name_en"]) in supplement:
            row["cas"], row["cas_source"] = [supplement[norm(row["name_en"])]], "CosIng"
    by_ko = index(rows, lambda r: [norm(r["name_ko"])])
    by_en = index(rows, lambda r: [norm(r["name_en"])] if r["name_en"] else [])
    by_cas = index(rows, lambda r: r["cas"])

    # 협회 성분사전: 한글명(현재·구명칭), 없으면 영문명으로 원료성분 하나에 정해질 때만 코드를 붙인다
    dict_ko, dict_en, aliases = collections.defaultdict(set), collections.defaultdict(set), []
    for code, entry in words.items():
        found = (
            set().union(*[by_ko.get(norm(n), set()) for n in entry["ko"]]) if entry["ko"] else set()
        )
        if not found:
            found = (
                set().union(*[by_en.get(norm(n), set()) for n in entry["en"]])
                if entry["en"]
                else set()
            )
        if len(found) != 1:
            continue
        number = next(iter(found))
        rows[number]["kcia"].add(code)
        for lang, names in (("ko", entry["ko"]), ("en", entry["en"])):
            for name in names:
                dict_ko[norm(name)].add(number) if lang == "ko" else dict_en[norm(name)].add(number)
                aliases.append((number, name, lang, "KCIA_DICT", "kcia"))
    annex_cas, annex_name = collections.defaultdict(set), collections.defaultdict(set)
    for entry in annex:  # CosIng 행의 CAS·화학명 → 그 행의 INCI명 → 원료성분
        if len(entry["inci"]) != 1:  # 여러 물질을 묶은 행은 어느 것인지 알 수 없어 쓰지 않는다
            continue
        found = by_en.get(norm(entry["inci"][0]), set())
        for cas_no in entry["cas"]:
            annex_cas[cas_no] |= found
        for name in entry["chemical"] + entry["inci"]:
            annex_name[norm(name)] |= found

    groups = collections.defaultdict(list)
    for item in limit:
        if text(item, "COUNTRY_NAME") in TARGET:
            groups[(norm(text(item, "INGR_STD_NAME")), norm(text(item, "INGR_ENG_NAME")))].append(
                item
            )

    links, notice_to_row = [], collections.defaultdict(set)
    for (ko, en), items in sorted(groups.items()):
        first = items[0]
        cas = sorted({c for x in items for c in CAS.findall(text(x, "CAS_NO"))})
        by_name = [
            ("kor", by_ko.get(ko, set())),
            ("eng", by_en.get(en, set()) if en else set()),
            ("kcia", dict_ko.get(ko, set()) | (dict_en.get(en, set()) if en else set())),
        ]
        by_number = [
            ("cas", set().union(*[by_cas.get(c, set()) for c in cas]) if cas else set()),
            (
                "cosing",
                set().union(
                    annex_name.get(en, set()) if en else set(),
                    *[annex_cas.get(c, set()) for c in cas],
                ),
            ),
        ]
        method, target, note, suggestion = "unmatched", None, "", None
        for name, found in by_name:
            if len(found) == 1:
                method, target = name, next(iter(found))
                break
            if len(found) > 1:
                note = f"{name} 후보 {len(found)}개"
        if target is None:
            for name, found in by_number:
                if len(found) == 1:
                    suggestion = (next(iter(found)), name)
                    break
                if len(found) > 1:
                    note = f"{name} 후보 {len(found)}개"
            if suggestion and (ko, en, rows[suggestion[0]]["key"]) in approved:
                target, method = suggestion[0], suggestion[1] + "_approved"
                suggestion = None
        if target is None:
            target = len(rows)
            rows.append(
                {
                    "key": f"limit:{ko}|{en}",
                    "name_ko": text(first, "INGR_STD_NAME"),
                    "name_en": text(first, "INGR_ENG_NAME"),
                    "cas": cas,
                    "origin_note": "",
                    "synonym": "",
                    "source_id": "MFDS_LIMIT",
                    "match_status": "unmatched",
                    "codes": set(),
                    "kcia": set(),
                    "cas_source": "MFDS" if cas else "",
                }
            )
        links.append(
            {
                "row": target,
                "name_ko": text(first, "INGR_STD_NAME"),
                "name_en": text(first, "INGR_ENG_NAME"),
                "cas_no": "|".join(cas),
                "match_method": method,
                "note": note,
                "suggestion": suggestion,
            }
        )
        for item in items:
            notice = text(item, "NOTICE_INGR_NAME")
            if notice:
                notice_to_row[norm(notice)].add(target)
                aliases.append((target, notice, "en", "MFDS_LIMIT", method))
        aliases.append((target, text(first, "INGR_STD_NAME"), "ko", "MFDS_LIMIT", method))

    for item in nation:  # 나라별 자료의 성분 코드는 고시 성분명이 정확히 같을 때만 붙인다
        for number in notice_to_row.get(norm(text(item, "NOTICE_INGR_NAME")), ()):
            if text(item, "INGR_CODE"):
                rows[number]["codes"].add(text(item, "INGR_CODE"))
    return rows, links, aliases, [raw_path, limit_path, nation_path, words_path, annex_path]


def assign_ids(rows):
    registry = artifact_path("ingredient_id_registry.csv")
    known = (
        {r["key"]: r["ingredient_id"] for r in read_csv(registry)}
        if resolve_read_path(registry).exists()
        else {}
    )
    last = max((int(i.rsplit("-", 1)[1]) for i in known.values()), default=0)
    for row in rows:
        if row["key"] not in known:
            last += 1
            known[row["key"]] = f"FC-ING-{last:06d}"
        row["ingredient_id"] = known[row["key"]]
    return known


def main(*, check=False):
    rows, links, aliases, paths = build()
    methods = collections.Counter(link["match_method"] for link in links)
    english = collections.Counter(
        norm(r["name_en"]) for r in rows if r["source_id"] == "MFDS_INGR" and r["name_en"]
    )
    duplicated = {name for name, count in english.items() if count > 1}
    print(
        f"성분 {len(rows):,}개 (원료성분 {sum(r['source_id'] == 'MFDS_INGR' for r in rows):,} "
        f"+ 사용제한에만 있음 {methods['unmatched']:,})"
    )
    print(
        f"사용제한 물질 {len(links):,}개 연결: 한글명 {methods['kor']:,} / 영문명 {methods['eng']:,} / "
        f"CAS {methods['cas']:,} / 성분사전 {methods['kcia']:,} / 승인된 후보 {methods['cas_approved'] + methods['cosing_approved']:,} / "
        f"연결 안 됨 {methods['unmatched']:,}"
    )
    print(f"사람이 확인할 연결 후보 {sum(bool(link['suggestion']) for link in links):,}")
    print(
        f"후보가 여럿이라 연결하지 않음 {sum(bool(link['note']) and link['match_method'] == 'unmatched' for link in links):,}, "
        f"영문명이 겹치는 원료성분 {len(duplicated):,}종, 성분 코드가 붙은 성분 {sum(bool(r['codes']) for r in rows):,}"
    )
    print(
        f"협회 코드가 붙은 성분 {sum(bool(r['kcia']) for r in rows):,}, "
        f"CosIng으로 CAS를 채운 성분 {sum(r['cas_source'] == 'CosIng' for r in rows):,}"
    )
    if check:
        return

    known = assign_ids(rows)
    delivery = delivery_folder()
    write_csv(
        artifact_path("ingredient_id_registry.csv"),
        ["key", "ingredient_id"],
        sorted(known.items(), key=lambda pair: pair[1]),
    )
    write_csv(
        delivery / "ingredient.csv",
        [
            "ingredient_id",
            "name_ko",
            "name_en",
            "cas_no",
            "cas_source",
            "mfds_regl_code",
            "kcia_code",
            "origin_note",
            "source_id",
            "match_status",
            "name_en_duplicated",
        ],
        [
            [
                r["ingredient_id"],
                r["name_ko"],
                r["name_en"],
                "|".join(r["cas"]),
                r["cas_source"],
                "|".join(sorted(r["codes"])),
                "|".join(sorted(r["kcia"])),
                r["origin_note"],
                r["source_id"],
                r["match_status"],
                "Y" if norm(r["name_en"]) in duplicated else "",
            ]
            for r in rows
        ],
    )
    for number, row in enumerate(rows):
        if row["synonym"]:  # 화학명 안에 쉼표가 있어 동의어 문자열은 나누지 않고 그대로 둔다
            aliases.append((number, row["synonym"], "mixed", row["source_id"], "synonym"))
    write_csv(
        delivery / "ingredient_alias.csv",
        ["ingredient_id", "alias", "lang", "source_id", "match_method"],
        sorted(
            {
                (rows[n]["ingredient_id"], alias, lang, source, method)
                for n, alias, lang, source, method in aliases
                if alias
            }
        ),
    )
    write_csv(
        delivery / "source.csv",
        ["source_id", "name", "file_path"],
        [
            ["MFDS_INGR", "식약처 화장품 원료성분", paths[0]],
            ["MFDS_LIMIT", "식약처 사용제한 원료", paths[1]],
            ["MFDS_LIMIT_NATION", "식약처 사용제한 원료 나라별", paths[2]],
            ["KCIA_DICT", "대한화장품협회 성분사전", paths[3]],
            ["COSING", "EU CosIng 부속서", paths[4]],
            ["UK_LEGIS", "영국 1223/2009 부속서 (legislation.gov.uk)", "국가별규제"],
            ["MX_DOF", "멕시코 DOF 2010 고시와 2014 개정", "국가별규제"],
            ["US_CFR", "미국 21 CFR (eCFR XML)", "국가별규제"],
            ["ASEAN_ACD", "ASEAN 화장품 지침 부속서", "국가별규제"],
            ["GOOGLE_TRENDS", "Google Trends (SerpApi)", "GoogleTrends"],
            ["OBF", "Open Beauty Facts", "OpenBeautyFacts"],
            ["EUROPEPMC", "Europe PMC 논문", "EuropePMC"],
        ],
    )
    write_csv(
        artifact_path("ingredient_matches.csv"),
        ["ingredient_id", "name_ko", "name_en", "cas_no", "match_method", "note", "review_status"],
        [
            [
                rows[link["row"]]["ingredient_id"],
                link["name_ko"],
                link["name_en"],
                link["cas_no"],
                link["match_method"],
                link["note"],
                "approved" if link["match_method"].endswith("_approved") else "auto",
            ]
            for link in links
        ],
    )
    candidates = []
    for link in links:
        ok = link["match_method"].endswith("_approved")
        if ok or link["suggestion"]:
            number, method = (
                (link["row"], link["match_method"].split("_")[0]) if ok else link["suggestion"]
            )
            other = rows[number]
            candidates.append(
                [
                    link["name_ko"],
                    link["name_en"],
                    link["cas_no"],
                    method,
                    other["ingredient_id"],
                    other["name_ko"],
                    other["name_en"],
                    other["key"],
                    "Y" if ok else "",
                ]
            )
    write_csv(
        artifact_path("ingredient_match_candidates.csv"),
        [
            "name_ko",
            "name_en",
            "cas_no",
            "method",
            "candidate_id",
            "candidate_name_ko",
            "candidate_name_en",
            "candidate_key",
            "approve",
        ],
        candidates,
    )
    print(
        f"저장: {relative(delivery)}/ (ingredient, ingredient_alias, source), 전처리/ingredient_matches.csv, ingredient_match_candidates.csv, ingredient_id_registry.csv"
    )


if __name__ == "__main__":
    main(check="--check" in sys.argv)
