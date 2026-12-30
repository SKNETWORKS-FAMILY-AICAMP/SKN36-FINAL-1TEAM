# ruff: noqa: E501  (긴 한국어 안내 문구)
"""광고 표현 규칙 초안을 만든다. 규칙과 인용문은 AI가 원문을 읽고 적은 것이다.

  python -m data.pipelines.ingredient_preprocessing.processors.ad_rules --check   인용문이 원문에 있는지만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.ad_rules           전처리/전달/<날짜>/ad_rule.csv 저장

approve 칸에 Y 를 쓴 규칙만 화면에 쓴다. 다시 실행해도 approve 는 유지된다.
대상: US, EU(FR DE IT ES), GB, JP, ASEAN, MY, TH, ID, MX, VN.
인도네시아 규정은 이미지 PDF라 인용문을 자동 대조하지 못한다. 적힌 쪽을 열어 사람이 확인한다.
"""

import collections
import csv
import html
import json
import logging
import re
import sys

from ..common.files import write_csv
from ..common.paths import CONFIG, OUT, ROOT, delivery_folder, latest, relative

# 규칙과 인용문은 config/ad_rules.json 에 있다
_CONFIG = json.loads((CONFIG / "ad_rules.json").read_text(encoding="utf-8"))
FILES, CONFLICTS = _CONFIG["files"], _CONFIG["conflicts"]
RULES = [tuple(rule.values()) for rule in _CONFIG["rules"]]
HEADER = [
    "rule_id",
    "country_codes",
    "category",
    "judgement",
    "summary_ko",
    "quote_original",
    "source_file",
    "quote_found",
    "needs_check",
    "note",
    "review_status",
    "approve",
]


def squash(value):
    return re.sub(r"\s", "", value)


def text_of(path):
    if path.suffix == ".pdf":
        from pypdf import PdfReader

        logging.disable(logging.CRITICAL)
        return "".join(page.extract_text() or "" for page in PdfReader(path).pages)
    raw = path.read_bytes().decode("utf-8", "replace")
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return html.unescape(re.sub(r"<[^>]+>", "", raw))


def main(*, check=False):
    folder = latest(ROOT / "광고표현")
    texts = {key: squash(text_of(folder / name)) for key, name in FILES.items()}
    delivery = delivery_folder()
    flat = OUT / "ad_rule.csv"
    previous = [flat] if flat.exists() else sorted(OUT.glob("전달/*/ad_rule.csv"))
    answers = {}  # 사람이 적은 Y·N
    if previous:
        with previous[-1].open(encoding="utf-8-sig", newline="") as file:
            answers = {
                (r["country_codes"], r["quote_original"]): r["approve"].strip().upper()
                for r in csv.DictReader(file)
            }
    rows, missing = [], []
    for number, (countries, source, category, judgement, summary, quote, *page) in enumerate(
        RULES, 1
    ):
        found = squash(quote) in texts[source]
        status = "Y" if found else f"이미지 {page[0]}쪽" if page else "N"
        if status == "N":
            missing.append(f"FC-AD-{number:04d} {source}: {quote}")
        rows.append(
            [
                f"FC-AD-{number:04d}",
                countries,
                category,
                judgement,
                summary,
                quote,
                relative(folder / FILES[source]),
                status,
                "Y" if quote in CONFLICTS else "",
                CONFLICTS.get(quote, ""),
                "approved" if answers.get((countries, quote)) == "Y" else "auto",
                answers.get((countries, quote), ""),
            ]
        )
    print(
        f"규칙 {len(rows)}개: "
        + " / ".join(f"{k} {v}" for k, v in collections.Counter(r[3] for r in rows).most_common())
    )
    image = sum(r[7].startswith("이미지") for r in rows)
    print(
        f"원문에서 인용문 자동 확인 {sum(r[7] == 'Y' for r in rows)} / 이미지라 사람 확인 {image} / 확인 안 됨 {len(missing)}"
    )
    for line in missing:
        print("  확인 안 됨:", line)
    if check:
        return
    delivery.mkdir(parents=True, exist_ok=True)
    write_csv(delivery / "ad_rule.csv", HEADER, rows)
    print(f"저장: {relative(delivery)}/ad_rule.csv")


if __name__ == "__main__":
    main(check="--check" in sys.argv)
