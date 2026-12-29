# ruff: noqa: E501  (긴 한국어 안내 문구)
"""수집 데이터를 훑어보고 HTML 보고서 하나를 만든다. 원본은 읽기만 한다.

python -m data.pipelines.ingredient_preprocessing.report_eda                 EDA/EDA_보고서.html 생성
python -m data.pipelines.ingredient_preprocessing.report_eda --out 폴더      다른 폴더에 생성
"""

import collections
import csv
import datetime
import gzip
import html
import json
import logging
import pathlib
import re
import statistics
import sys

from .common.normalization import CAS
from .common.paths import ROOT
from .common.settings import COUNTRIES, TYPES
from .processors import ingredients as master

BODY = []


def esc(value):
    return html.escape(str(value))


def title(name, note=""):
    BODY.append(f"<h2>{esc(name)}</h2>" + (f"<p class=note>{esc(note)}</p>" if note else ""))


def table(caption, header, rows):
    head = "".join(f"<th>{esc(h)}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>" for row in rows)
    BODY.append(
        f"<h3>{esc(caption)}</h3><div class=wrap><table><tr>{head}</tr>{body}</table></div>"
    )


def bars(caption, pairs, unit=""):
    """가로 막대그래프."""
    top = max((v for _, v in pairs), default=0) or 1
    lines = "".join(
        f"<div class=row><span>{esc(k)}</span><i style='width:{v / top * 55:.1f}%'></i>"
        f"<b>{v:,}{unit}</b></div>"
        for k, v in pairs
    )
    BODY.append(f"<h3>{esc(caption)}</h3>{lines}")


def percent(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "-"


def spread(values):
    if not values:
        return ["-"] * 4
    ordered = sorted(values)
    return [
        ordered[0],
        int(statistics.median(ordered)),
        ordered[int(len(ordered) * 0.95)],
        ordered[-1],
    ]


def mfds():
    title("1. 식약처", "빈 값 비율, CAS 형식, 원료성분과 연결되지 않는 사용제한 물질")
    for name in (
        "식약처_원료성분",
        "식약처_사용제한원료",
        "식약처_사용제한원료_나라별",
        "식약처_규제정보",
    ):
        items, _ = master.load(name)
        keys = sorted({k for x in items for k in x})
        table(
            f"{name} ({len(items):,}건) 빈 값",
            ["항목", "빈 값 비율", "예시"],
            [
                [
                    k,
                    percent(sum(not master.text(x, k) for x in items), len(items)),
                    next((master.text(x, k)[:80] for x in items if master.text(x, k)), ""),
                ]
                for k in keys
            ],
        )
        if "CAS_NO" in keys:
            filled = [master.text(x, "CAS_NO") for x in items if master.text(x, "CAS_NO")]
            table(
                f"{name} CAS 번호 형식",
                ["구분", "건수"],
                [
                    ["번호 1개", sum(len(CAS.findall(c)) == 1 for c in filled)],
                    ["번호 여러 개", sum(len(CAS.findall(c)) > 1 for c in filled)],
                    ["형식이 아닌 값", sum(not CAS.search(c) for c in filled)],
                ],
            )
    rows, links, _, _ = master.build()
    lost = [x for x in links if x["match_method"] == "unmatched"]
    bars(
        "사용제한 물질의 연결 방법 (대상 국가)",
        collections.Counter(x["match_method"] for x in links).most_common(),
    )
    table(
        "연결 안 된 물질의 특징",
        ["특징", "건수", "비율"],
        [
            [label, n, percent(n, len(lost))]
            for label, n in (
                ("CAS 번호 있음", sum(bool(x["cas_no"]) for x in lost)),
                (
                    "영문명이 '염·에스터·화합물' 묶음",
                    sum(
                        bool(re.search(r"(?i)salts|esters|compounds|derivatives", x["name_en"]))
                        for x in lost
                    ),
                ),
                ("영문명 40자 초과 (화학명일 가능성)", sum(len(x["name_en"]) > 40 for x in lost)),
                ("후보가 여럿", sum(bool(x["note"]) for x in lost)),
            )
        ],
    )
    step = max(1, len(lost) // 40)
    table(
        "연결 안 된 물질 표본 40개",
        ["한글명", "영문명", "CAS", "비고"],
        [
            [x["name_ko"][:60], x["name_en"][:80], x["cas_no"][:40], x["note"]]
            for x in lost[::step][:40]
        ],
    )


def products():
    title("2. Open Beauty Facts", "14개국, 세럼·토너·크림. 제품 분류 태그로 고른 결과")
    csv.field_size_limit(10**9)
    funnel = collections.Counter()
    matrix = collections.Counter()
    counts, separators, words = [], collections.Counter(), collections.Counter()
    non_latin = 0
    dump = ROOT / "OpenBeautyFacts" / "en.openbeautyfacts.org.products.csv.gz"
    with gzip.open(dump, "rt", encoding="utf-8", errors="replace", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            funnel["전체"] += 1
            tags = set((row.get("countries_tags") or "").split(","))
            countries = [code for name, code in COUNTRIES.items() if "en:" + name in tags]
            if not countries:
                continue
            funnel["14개국"] += 1
            category = (row.get("categories_tags") or "").lower()
            kinds = [kind for kind, pattern in TYPES.items() if re.search(pattern, category)]
            if not kinds:
                continue
            funnel["세럼·토너·크림"] += 1
            ingredients = (row.get("ingredients_text") or "").strip()
            matrix.update((c, k, bool(ingredients)) for c in countries for k in kinds)
            if not ingredients:
                continue
            funnel["전성분 있음"] += 1
            parts = [
                p.strip(" .*_").upper() for p in re.split(r"[,;•·]", ingredients) if p.strip(" .*_")
            ]
            counts.append(len(parts))
            words.update(set(parts))
            for label, sign in (
                ("쉼표", ","),
                ("세미콜론", ";"),
                ("가운뎃점", "•"),
                ("괄호", "("),
                ("줄표", " - "),
            ):
                separators[label] += sign in ingredients
            non_latin += bool(
                re.search(
                    r"[\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]",
                    ingredients,
                )
            )
    bars("조건을 적용할 때 남는 제품 수", list(funnel.items()), "개")
    table(
        "국가 × 유형 (전성분 있음 / 전체)",
        ["국가", *TYPES],
        [
            [
                c,
                *[
                    f"{matrix[c, k, True]} / {matrix[c, k, True] + matrix[c, k, False]}"
                    for k in TYPES
                ],
            ]
            for c in COUNTRIES.values()
        ],
    )
    table(
        "전성분 표기",
        ["항목", "값"],
        [
            ["제품당 성분 수 (최소 / 중앙 / 95% / 최대)", " / ".join(map(str, spread(counts)))],
            ["라틴 문자가 아닌 글자 포함", f"{non_latin}개"],
            *[[f"'{k}' 사용", percent(v, len(counts))] for k, v in separators.most_common()],
        ],
    )
    bars("자주 나오는 전성분 표기 30개", words.most_common(30), "개")
    singles = sum(v == 1 for v in words.values())
    BODY.append(
        f"<p>서로 다른 표기 {len(words):,}개 중 한 번만 나온 것 {singles:,}개 ({percent(singles, len(words))})</p>"
    )


def papers():
    title(
        "3. Europe PMC 논문",
        "넓은 범위와 성분별 수집을 합쳐 중복 제거. 시험 종류는 초록 단어로 어림한 것이라 정확하지 않다",
    )
    found = {}
    for path in (ROOT / "EuropePMC").glob("*/*.json"):
        for x in json.loads(path.read_bytes())["resultList"]["result"]:
            found[x["id"]] = x
    values = list(found.values())
    total = len(values)
    bars(
        "발행 연도",
        sorted(collections.Counter(x.get("pubYear", "?") for x in values).items()),
        "편",
    )
    abstracts = [x.get("abstractText") or "" for x in values]
    titles = [x.get("title") or "" for x in values]
    both = [t + " " + a for t, a in zip(titles, abstracts, strict=True)]
    types = [str(x.get("pubTypeList", "")).lower() for x in values]
    checks = [
        ("초록 없음", sum(not a for a in abstracts)),
        ("PMCID 없음 (본문을 못 받음)", sum(not x.get("pmcid") for x in values)),
        (
            "철회·정정",
            sum(
                bool(re.match(r"(?i)\s*(retract|correction|erratum|expression of concern)", t))
                or "retracted publication" in k
                for t, k in zip(titles, types, strict=True)
            ),
        ),
        ("종설", sum("review" in k for k in types)),
        (
            "피부·화장품 단어가 없음",
            sum(
                not re.search(r"(?i)skin|derm|cosmet|keratinocyte|fibroblast|melan|acne", s)
                for s in both
            ),
        ),
        (
            "질환 치료 단어 있음 (암·당뇨 등)",
            sum(bool(re.search(r"(?i)cancer|tumou?r|carcinoma|diabet", s)) for s in both),
        ),
    ]
    table(
        f"품질 (총 {total:,}편)",
        ["항목", "편수", "비율"],
        [[k, n, percent(n, total)] for k, n in checks],
    )
    study = [
        (
            "사람 대상",
            r"(?i)\b(participants|volunteers|subjects|patients|randomi[sz]ed|clinical trial)\b",
        ),
        ("동물", r"(?i)\b(mice|mouse|rats?|murine|rabbits?|in vivo)\b"),
        (
            "세포·시험관",
            r"(?i)\b(in vitro|cell line|keratinocytes?|fibroblasts?|melanocytes?|HaCaT|B16)\b",
        ),
    ]
    bars(
        "초록에 나온 시험 종류 단어 (중복 가능)",
        [(k, sum(bool(re.search(p, a)) for a in abstracts)) for k, p in study],
        "편",
    )
    table(
        "초록 길이(글자)",
        ["최소", "중앙", "95%", "최대"],
        [spread([len(a) for a in abstracts if a])],
    )
    per = {}
    for folder in (ROOT / "EuropePMC").glob("*_성분별"):
        for done in folder.glob("*.done"):
            per[done.stem[4:]] = int(done.read_text().split("/")[0])
    ranked = sorted(per.items(), key=lambda p: -p[1])
    bars("성분별 검색 건수 상위 20", ranked[:20], "편")
    table("0편인 성분", ["성분"], [[k] for k, v in ranked if v == 0])


def trends():
    title(
        "4. Google Trends",
        "0은 검색이 없다는 뜻이 아니라 너무 적다는 뜻. 다른 파일의 값과 비교하지 않는다",
    )
    rows = []
    folder = max(p for p in (ROOT / "GoogleTrends").iterdir() if p.is_dir())
    for path in sorted(folder.glob("timeseries_*.json")):
        series = collections.defaultdict(list)
        for week in json.loads(path.read_bytes())["interest_over_time"]["timeline_data"]:
            for value in week["values"]:
                series[value["query"]].append(int(value.get("extracted_value", 0)))
        for query, numbers in series.items():
            rows.append(
                [
                    path.stem.replace("timeseries_", ""),
                    query,
                    len(numbers),
                    percent(sum(n == 0 for n in numbers), len(numbers)),
                    f"{statistics.mean(numbers):.1f}",
                    max(numbers),
                ]
            )
    table("국가·검색어별", ["파일(국가_언어)", "검색어", "주 수", "0인 주", "평균", "최대"], rows)


def documents():
    title("5. 규제·광고 원문", "글자가 거의 없는 PDF는 스캔본이거나 읽을 수 없는 파일")
    try:
        from pypdf import PdfReader

        logging.disable(logging.CRITICAL)
    except ImportError:
        PdfReader = None
    rows = []
    for top in ("국가별규제", "광고표현"):
        for path in sorted((ROOT / top).rglob("*.*")):
            pages, note = "", ""
            if path.suffix.lower() == ".pdf" and PdfReader:
                try:
                    reader = PdfReader(path)
                    pages = len(reader.pages)
                    sample = "".join(
                        reader.pages[i].extract_text() or "" for i in range(min(3, pages))
                    )
                    note = "글자 없음 (OCR 필요)" if len(sample.strip()) < 100 else ""
                except Exception as error:  # 암호화 등 파일 하나 때문에 멈추지 않는다
                    note = f"읽기 실패: {type(error).__name__}"
            rows.append(
                [
                    top,
                    path.parent.name,
                    path.name,
                    f"{path.stat().st_size / 1024:,.0f} KB",
                    pages,
                    note,
                ]
            )
    table("파일 목록", ["구분", "국가", "파일", "크기", "쪽", "주의"], rows)


def main():
    out = (
        pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "EDA"
    )
    for number, step in enumerate((mfds, products, papers, trends, documents), 1):
        print(f"[{number}/5] {step.__name__} 분석 중...", flush=True)
        step()
    style = (
        "body{font-family:'Malgun Gothic',sans-serif;max-width:1000px;margin:auto;padding:20px;color:#222}"
        "h2{border-bottom:2px solid #333;margin-top:48px}.note{color:#666}.wrap{max-height:420px;overflow:auto}"
        "table{border-collapse:collapse;font-size:13px}td,th{border:1px solid #ddd;padding:4px 8px;text-align:left}"
        "th{background:#f2f2f2;position:sticky;top:0}.row{display:flex;gap:8px;align-items:center;font-size:13px}"
        ".row span{width:220px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}"
        ".row i{background:#4a78c2;height:12px;min-width:1px}.row b{font-weight:normal}"
    )
    page = (
        f"<!DOCTYPE html><html lang=ko><meta charset=utf-8><title>FIT:CH 데이터 EDA</title><style>{style}</style>"
        f"<h1>FIT:CH 수집 데이터 EDA</h1><p class=note>생성 {datetime.datetime.now():%Y-%m-%d %H:%M}. "
        f"원본을 읽기만 했다. 자동 집계이며 사람 검수가 아니다.</p>{''.join(BODY)}</html>"
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "EDA_보고서.html").write_text(page, encoding="utf-8")
    print(f"끝. {out / 'EDA_보고서.html'}")


if __name__ == "__main__":
    main()
