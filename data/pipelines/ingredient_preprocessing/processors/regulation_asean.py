"""ASEAN 화장품 지침 부속서(PDF 표)를 6개국 규제 행으로 읽는다. 원본은 읽기만 한다.

regulations.py 가 부른다. 행 순서는 regulations.HEADER 에서 regulation_id 를 뺀 것과 같다.
- Annex II(금지)·III(제한): asean.org 에서 받은 파일
- Annex IV(색소)·VI(보존제)·VII(자외선 차단제): 전체 부속서 파일
표 읽기에 1분쯤 걸린다. PDF에서 뽑은 글이라 줄이 나뉜 단어·CAS 번호가 있을 수 있다.
"""

import collections
import re
import sys

from ..common.normalization import CAS
from ..common.paths import ROOT, latest, relative

COUNTRIES = ["VN", "ID", "TH", "MY", "SG", "PH"]
MEMBER = re.compile(
    r"(?i)except\s+(?:for\s+|in\s+)?(Indonesia|Singapore|Thailand|Viet\s?nam|Malaysia|Philippines)"
)
QUALIFIED = re.compile(r"(?i)when used|except|with the exception|other than|unless")
FIELDS = {
    1: "all products",
    2: "not near eyes",
    3: "not in contact with mucous membranes",
    4: "brief skin contact only",
}
REF = re.compile(r"^A?\d+[a-z]?$")


def clean(value):
    return " ".join(str(value or "").split())


def join_cas(text):
    """줄바꿈으로 끊긴 CAS 번호를 잇는다."""
    return "|".join(
        dict.fromkeys(CAS.findall(re.sub(r"(?<=\d-)\s+(?=\d)|(?<=\d)\s+(?=-\d)", "", text or "")))
    )


def _cell_words(words, box):
    """가운데 점이 칸 안에 있는 낱말. 칸 선에 걸친 글자가 잘리지 않는다."""
    x0, y0, x1, y1 = box
    lines = collections.OrderedDict()  # (블록, 줄) → [위, 아래, 낱말들]
    for wx0, wy0, wx1, wy1, word, block, line, _ in words:
        if x0 <= (wx0 + wx1) / 2 < x1 and y0 <= (wy0 + wy1) / 2 < y1:
            lines.setdefault((block, line), [wy0, wy1, []])[2].append(word)
    text, bottom = "", None
    for top, low, found in lines.values():  # 눈에 보이는 빈 줄은 빈 줄로 남긴다
        if bottom is not None:
            text += "\n\n" if top - bottom > 0.6 * (low - top) else "\n"
        text += " ".join(found)
        bottom = low
    return text


def tables(path, first=1):
    """(쪽 번호, 표의 행들). 합쳐진 칸의 뒷부분은 None."""
    try:
        import pymupdf
    except ImportError:
        sys.exit("pymupdf 가 필요합니다: python -m pip install pymupdf")
    document = pymupdf.open(path)
    for number in range(first, len(document) + 1):
        page = document[number - 1]
        words = page.get_text("words")
        for table in page.find_tables().tables:
            yield (
                number,
                [
                    [None if box is None else _cell_words(words, box) for box in row.cells]
                    for row in table.rows
                ],
            )


def _distinct(cells):
    return list(dict.fromkeys(c.strip() for c in cells if c and c.strip()))


def banned(path):
    """Annex II: 이름 | CAS | 번호 (칸이 3개씩 쪼개져 읽힌다)."""
    entries = []
    for page, table in tables(path):
        for row in table:
            if len(row) != 9:
                continue
            name, cas, ref = _distinct(row[0:3]), _distinct(row[3:6]), _distinct(row[6:9])
            if name[:1] == ["Substances"]:
                continue
            number = clean(ref[0]) if ref else ""
            if REF.match(number):
                entries.append({"ref": number, "name": name[:1], "cas": cas, "page": page})
            elif entries and not ref:  # 쪽이나 칸이 나뉜 이어지는 줄
                entries[-1]["name"] += name[:1]
                entries[-1]["cas"] += cas
    return entries


def columns(path, letters, first=1):
    """머리글에 a b c … 줄이 있는 표(III·VI·VII). 번호가 빈 줄은 앞 항목에 붙인다."""
    entries, starts = [], {}
    for page, table in tables(path, first):
        width = len(table[0])
        for row in table:
            marks = [clean(c).lower() for c in row]
            if [m for m in marks if m] == letters:
                starts[width] = [i for i, m in enumerate(marks) if m]
        if width not in starts:
            continue
        edges = starts[width] + [width]
        for row in table:
            cells = ["\n".join(_distinct(row[a:b])) for a, b in zip(edges, edges[1:], strict=False)]
            head = clean(cells[0])
            if (
                [clean(c).lower() for c in cells] == letters
                or head.startswith("Ref")
                or (not head and re.match(r"(?i)field of|maximum", clean(cells[2])))
            ):
                continue
            match = re.match(r"(A?\d+[a-z]?)\b", head)
            if match:
                entries.append({"ref": match[1], "cells": [[c] for c in cells[1:]], "page": page})
            elif entries and not head:
                for target, value in zip(entries[-1]["cells"], cells[1:], strict=False):
                    target.append(value)
    for entry in entries:
        entry["cells"] = ["\n".join(v for v in column if v) for column in entry["cells"]]
    return entries


def colorants(path, first):
    """Annex IV: 색소 번호 | 색 | 적용 범위 1~4 | 그 밖의 조건."""
    entries = []
    for page, table in tables(path, first):
        for row in table:
            if len(row) != 7:
                continue
            index, color = clean(row[0]), clean(row[1])
            marks = [i for i in range(1, 5) if clean(row[1 + i]).upper() == "X"]
            if not color or not marks:
                continue
            number = re.match(r"(\d{5})\b", index)
            entries.append(
                {
                    "name": f"CI {number[1]}" if number else index,
                    "scope": marks,
                    "condition": clean(row[6]),
                    "page": page,
                }
            )
    return entries


def substance_names(text):
    """성분표와 맞춰 볼 이름: 문단마다, 그리고 ';' 로 묶인 것마다.

    쉼표에서는 나누지 않는다. "Benzoic acid, 2-hydroxy-"(살리실산)가 벤조산이 되기 때문이다.
    """
    head = re.split(r"(?i)\bCAS\b|\bwith the exception\b|\bexcept\b", text)[0]
    head = re.sub(r"\(\s*\d{2,7}-\d{2}-\d\s*\)|\[\d+\]|\(INN\)", " ", head)
    names = []
    for part in [clean(head)] + [clean(v) for v in re.split(r"\n\s*\n|;", head)]:
        part = re.split(r"(?i),?\s+and (?:its|their) ", part)[0].rstrip(" ,;:(")
        if part and not part.endswith("-") and part not in names:
            names.append(part)
    return names or [clean(head)]


def asean(find):
    """(규제 행, 제외 행)."""
    folder = latest(ROOT / "국가별규제") / "ASEAN"
    full = folder / "ASEAN_annexes_all.pdf"
    second, third = folder / "ASEAN_annex_II.pdf", folder / "ASEAN_annex_III.pdf"
    import pymupdf

    titles = [page.get_text()[:120] for page in pymupdf.open(full)]
    start = next(i for i, t in enumerate(titles, 1) if "ANNEX IV" in t)
    rows, skipped = [], []

    def add(path, annex, ref, text, cas, kind, judgement, maximum, scope, conditions, page, as_of):
        name = clean(text)
        if not name or re.match(r"(?i)^(moved|deleted)", name):
            skipped.append(
                ["ASEAN_ACD", "ASEAN", name or f"Annex {annex} #{ref}", "삭제·이동된 번호"]
            )
            return
        targets = collections.OrderedDict()
        candidates = substance_names(text)
        ident, method = find(candidates[:1])
        if ident:
            targets[ident] = (candidates[0], ident, method)
        else:  # 한 칸에 묶인 성분은 각각 한 행
            for part in candidates[1:]:
                found, how = find([part])
                if found:
                    targets[found] = (part, found, how)
        if not targets:
            targets["?"] = (candidates[0] or name, "", method)
        if MEMBER.search(f"{text} {conditions}"):
            judgement = "확인 필요"
        for label, ident, method in targets.values():
            for country in COUNTRIES:
                rows.append(
                    [
                        ident,
                        country,
                        label,
                        cas,
                        kind,
                        judgement,
                        clean(maximum),
                        clean(scope),
                        clean(conditions),
                        f"ASEAN Annex {annex} #{ref} (p.{page})",
                        "ASEAN",
                        method,
                        "ASEAN_ACD",
                        relative(path),
                        as_of,
                        "auto",
                    ]
                )

    for e in banned(second):
        text = " ".join(e["name"])
        add(
            second,
            "II",
            e["ref"],
            text,
            join_cas(" ".join(e["cas"])),
            "banned",
            "확인 필요" if QUALIFIED.search(text) else "금지",
            "",
            "",
            "",
            e["page"],
            "2026-06-22",
        )
    for e in columns(third, list("abcdef")):
        substance, scope, maximum, other, warning = e["cells"]
        add(
            third,
            "III",
            e["ref"],
            substance,
            join_cas(substance),
            "restricted",
            "조건부 사용",
            maximum,
            scope,
            " | ".join(filter(None, (clean(other), clean(warning)))),
            e["page"],
            "2026-06-22",
        )
    for e in colorants(full, start):
        add(
            full,
            "IV",
            e["name"],
            e["name"],
            "",
            "allowed_list",
            "조건부 사용",
            "",
            ", ".join(FIELDS[i] for i in e["scope"]),
            e["condition"],
            e["page"],
            "2026-06-22",
        )
    for e in columns(full, list("abcde"), start):  # VI 과 VII 은 표 모양이 같아 쪽 제목으로 가른다
        substance, maximum, other, warning = e["cells"]
        annex, as_of = (
            ("VII", "2025-12-12") if "Annex VII" in titles[e["page"] - 1] else ("VI", "2026-06-22")
        )
        add(
            full,
            annex,
            e["ref"],
            substance,
            join_cas(substance),
            "allowed_list",
            "조건부 사용",
            maximum,
            "",
            " | ".join(filter(None, (clean(other), clean(warning)))),
            e["page"],
            as_of,
        )
    return rows, skipped
