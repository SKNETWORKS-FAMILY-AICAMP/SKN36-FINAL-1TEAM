"""영국 부속서(XML)와 멕시코 고시(HTML)를 규제 행으로 읽는다. 원본은 읽기만 한다.

regulations.py 가 부른다. 행 순서는 regulations.HEADER 에서 regulation_id 를 뺀 것과 같다.
"""

import collections
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from ..common.normalization import CAS, split_inci
from ..common.paths import ROOT, latest, relative

GONE = re.compile(r"(?i)^[.\s…]*$|^(moved|deleted)")
QUALIFIED_EN = re.compile(r"(?i)when used|except|with the exception|other than|unless")
QUALIFIED_ES = re.compile(r"(?i)\bexcepto\b|\bsalvo\b|\bcuando\b")


def clean(value):
    return " ".join(str(value or "").split())


def folder(country):
    return latest(ROOT / "국가별규제") / country


# ---------- 영국 ----------


def _tag(element):
    return element.tag.split("}")[-1]


def _cell_text(element):
    """문단 사이는 줄바꿈, 문장 안 개정 표시는 이어 붙인다."""
    parts = []

    def walk(node):
        block = _tag(node) in ("Para", "P", "ListItem")
        if block:
            parts.append("\n")
        parts.append(node.text or "")
        for child in node:
            walk(child)
            parts.append(child.tail or "")
        if block:
            parts.append("\n")

    walk(element)
    return "\n".join(filter(None, (" ".join(line.split()) for line in "".join(parts).split("\n"))))


def _grid(table):
    """rowspan·colspan 을 펼쳐 행마다 같은 열 위치를 갖게 한다."""
    carry = {}
    for tr in (e for e in table.iter() if _tag(e) == "tr"):
        cells = [c for c in tr if _tag(c) in ("td", "th")]
        line, column = [], 0
        while cells or any(k >= column for k in carry):
            if column in carry:
                text, left = carry.pop(column)
                line.append(text)
                if left > 1:
                    carry[column] = (text, left - 1)
                column += 1
                continue
            if not cells:
                line.append("")
                column += 1
                continue
            cell = cells.pop(0)
            text = _cell_text(cell)
            for _ in range(int(cell.get("colspan", 1))):
                line.append(text)
                if int(cell.get("rowspan", 1)) > 1:
                    carry[column] = (text, int(cell.get("rowspan")) - 1)
                column += 1
        yield line


# 열 번호: 화학명, INCI명, CAS, 제품 유형, 최대 농도, 기타, 주의 문구
UK_COLUMNS = {
    "II": (1, None, 2, None, None, None, None),
    "III": (1, 2, 3, 5, 6, 7, 8),
    "IV": (1, 2, 3, 6, 7, 8, 9),
    "V": (1, 2, 3, 5, 6, 7, 8),
    "VI": (1, 2, 3, 5, 6, 7, 8),
}


def uk(find, annex_type):
    rows, skipped = [], []
    for path in sorted(folder("GB").glob("UK_1223_annex_*.xml")):
        annex = path.stem.split("_")[-1]
        root = ET.parse(path).getroot()
        as_of = root.get("RestrictStartDate", "")
        entries = collections.OrderedDict()
        for table in (e for e in root.iter() if _tag(e) == "table"):
            for line in _grid(table):
                if len(line) > 2 and re.fullmatch(r"\d+[a-z]?", line[0].strip()):
                    entries.setdefault(line[0].strip(), []).append(line)
        kind, judgement = annex_type[annex]
        for number, lines in entries.items():

            def column(index, rows=lines):
                if index is None:
                    return ""
                values = collections.OrderedDict(
                    (row[index], None) for row in rows if index < len(row) and row[index]
                )
                return "\n".join(values)

            chemical_i, inci_i, cas_i, scope_i, max_i, other_i, wording_i = UK_COLUMNS[annex]
            chemical, where = clean(column(chemical_i)), f"UK Annex {annex} #{number}"
            if GONE.search(chemical):
                skipped.append(["UK_LEGIS", "GB", chemical or where, "삭제·이동된 번호"])
                continue
            inci = [clean(n) for n in split_inci(column(inci_i)) if clean(n).strip(" -—")]
            targets = collections.OrderedDict()
            for name in inci:
                ident, method = find([name])
                targets.setdefault(ident or f"?{name}", (name, ident, method))
            if not any(t[1] for t in targets.values()):
                ident, method = find([chemical])
                targets = {ident or "?": (chemical, ident, method)}
            value = "확인 필요" if annex == "II" and QUALIFIED_EN.search(chemical) else judgement
            conditions = " | ".join(
                filter(None, (clean(column(other_i)), clean(column(wording_i))))
            )
            for name, ident, method in targets.values():
                rows.append(
                    [
                        ident,
                        "GB",
                        name,
                        "|".join(CAS.findall(column(cas_i))),
                        kind,
                        value,
                        clean(column(max_i)),
                        clean(column(scope_i)),
                        conditions,
                        where,
                        "GB",
                        method,
                        "UK_LEGIS",
                        relative(path),
                        as_of,
                        "auto",
                    ]
                )
    return rows, skipped


# ---------- 멕시코 ----------


class _Page(HTMLParser):
    """문단과 표를 문서 순서대로 모은다. 첫 번째 표는 화면 배치용이라 문단처럼 읽는다."""

    def __init__(self):
        super().__init__()
        self.items, self.stack, self.buffer, self.cell, self.skip = [], [], [], None, 0

    def flush(self):
        text = clean("".join(self.buffer))
        self.buffer = []
        if text and len(self.stack) <= 1:
            self.items.append(("p", text))

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "table":
            if len(self.stack) <= 1:
                self.flush()
            table = []
            if self.stack:
                self.items.append(("table", table))
            self.stack.append(table)
        elif tag == "tr" and len(self.stack) > 1:
            self.stack[-1].append([])
        elif tag in ("td", "th") and len(self.stack) > 1 and self.stack[-1]:
            self.cell = []
            self.stack[-1][-1].append(self.cell)
        if tag in ("p", "div", "br", "tr"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
        elif tag == "table" and self.stack:
            self.stack.pop()
        elif tag in ("td", "th"):
            self.cell = None
        if tag in ("p", "div", "tr"):
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            (self.cell if self.cell is not None else self.buffer).append(data)


def load_page(path):
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    page = _Page()
    page.feed(text)
    page.flush()
    return [
        (kind, value if kind == "p" else [[clean("".join(c)) for c in row] for row in value])
        for kind, value in page.items
    ]


SECTIONS = (
    ("banned", r"SEGUNDO\. No se podr"),
    ("restricted", r"TERCERO\. El empleo"),
    ("preservative", r"CUARTO\. Se permite"),
    ("uv", r"QUINTO\. S[oó]lo se permite"),
    ("colorant", r"SEXTO\. En la elaboraci"),
    (None, r"SEPTIMO\."),
)
NUMBER = re.compile(r"^(\d+(?:\s*bis(?:\s*\d+)?)?)\s*\.?(?:\s+|$)(.*)$", re.I)


def _entries_2010(items):
    """{(구역, 번호): [(이름, CI번호, 최대농도, 조건)]}"""
    entries, section, last = collections.OrderedDict(), None, None
    for kind, value in items:
        if kind == "p":
            for name, pattern in SECTIONS:
                if re.match(pattern, value, re.I):
                    section, last = name, None
            match = NUMBER.match(value)
            if section == "banned" and match:
                entries[(section, match[1])] = [(match[2], "", "", "")]
            continue
        if section in (None, "banned"):
            continue
        for row in value:
            if not row or re.match(
                r"(?i)nombre com|no\. c\.?i", row[0] or (row[1] if len(row) > 1 else "")
            ):
                continue
            if section == "colorant":
                match = NUMBER.match(row[0])
                if not match or len(row) < 3:
                    continue
                last = (section, match[1])
                entries.setdefault(last, []).append(
                    (row[2], row[1], "", row[-1] if len(row) > 3 else "")
                )
                continue
            match = NUMBER.match(row[0])
            if match:
                last = (section, match[1])
                name = match[2]
            else:
                name = row[0]
            if last is None:
                continue
            cells = row + [""] * 4
            condition = cells[3] if len(row) > 3 else ""
            entries.setdefault(last, []).append((name, "", cells[2], condition))
    return entries


def _amend(entries, items):
    """2014 개정: bis 는 추가, Derogado 는 삭제, 나머지 번호는 새 내용으로 바꾼다."""
    section, changes, partial, last = None, collections.OrderedDict(), set(), None
    for kind, value in items:
        if kind == "p":
            article = re.match(r"(?i)ART.{0,2}CULO (\w+)", value)
            if article:  # 셋째: 금지, 넷째: 제한, 다섯째: 색소, 여섯째: 구강용(대상 밖)
                section = {"TERCERO": "banned", "CUARTO": "restricted", "QUINTO": "colorant"}.get(
                    article[1].upper()
                )
                last = None
            continue
        if section is None:
            continue
        for row in value:
            if not row:
                continue
            first = row[0]
            if first and not NUMBER.match(first) and not re.match(r"^\d", first):
                continue  # 머리글
            if re.match(r"^\d+\.?\s*a\s*\d+", first):
                last = None  # "1. a 8." 는 바뀌지 않은 구간
                continue
            match = NUMBER.match(first)
            if match:
                last = (section, clean(match[1]))
                rest = match[2]
            else:
                rest = first
            if last is None:
                continue
            cells = [c for c in row]
            if any(re.fullmatch(r"[.…]{2,}", c) for c in cells[1:]) and not match:
                partial.add(last)
                continue
            if (
                match
                and all(re.fullmatch(r"[.…\s]*", c) for c in cells[1:])
                and re.fullmatch(r"[.…\s]*", rest)
            ):
                last = None
                continue
            changes.setdefault(last, [])
            if any(re.match(r"(?i)derogado", c) for c in cells + [rest]):
                continue  # 빈 목록 = 삭제
            cells += [""] * 5
            if section == "banned":
                changes[last].append((rest or cells[1], "", "", ""))
            elif section == "colorant":
                changes[last].append((cells[2], cells[1], "", cells[4]))
            else:
                changes[last].append((rest or cells[1], "", cells[3], cells[4]))
    for key, rows in changes.items():
        if key in partial:  # 일부만 바뀐 항목은 옛 행도 남기고 표시한다
            rows = entries.get(key, []) + rows
        if rows:
            entries[key] = [
                r + ("2014 개정" + (" (일부 변경, 확인 필요)" if key in partial else ""),)
                for r in rows
            ]
        else:
            entries.pop(key, None)
    return changes


def mexico(find):
    base = folder("MX")
    original, amendment = base / "DOF_2010_acuerdo.html", base / "DOF_2014_modificacion.html"
    entries = _entries_2010(load_page(original))
    before = collections.Counter(section for section, _ in entries)
    changes = _amend(entries, load_page(amendment))
    rows = []
    kinds = {"banned": "banned", "restricted": "restricted"}
    for (section, number), lines in entries.items():
        kind = kinds.get(section, "allowed_list")
        heading = next((row[0] for row in lines if row[0]), "")
        for name, ci, maximum, condition, *note in lines:
            name = name or heading
            if not name:
                continue
            value = "금지" if kind == "banned" else "조건부 사용"
            if note and "확인 필요" in note[0] or kind == "banned" and QUALIFIED_ES.search(name):
                value = "확인 필요"
            ident, method = find([f"CI {ci}"] if ci.isdigit() else [name])
            source = amendment if note else original
            rows.append(
                [
                    ident,
                    "MX",
                    name,
                    "",
                    kind,
                    value,
                    maximum,
                    "",
                    condition,
                    f"MX {section} #{number}" + (f" ({note[0]})" if note else ""),
                    "MX",
                    method,
                    "MX_DOF",
                    relative(source),
                    "2014" if note else "2010",
                    "auto",
                ]
            )
    after = collections.Counter(section for section, _ in entries)
    print(
        "  멕시코 항목 수 (2010 → 개정 반영): "
        + ", ".join(f"{k} {before[k]}→{after[k]}" for k in before)
        + f" / 2014에서 바뀐 항목 {len(changes)}"
    )
    return rows, []
