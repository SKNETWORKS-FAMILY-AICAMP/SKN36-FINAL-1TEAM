"""같은 통합 날짜의 EU 스페인어·영어 부속서를 명칭 대조용으로 읽는다."""

import re
import unicodedata
import xml.etree.ElementTree as ET


def document_version(path, language):
    text_value = " ".join(ET.parse(path).getroot().itertext())
    match = re.search(
        r"02009R1223\s*—\s*(ES|EN)\s*—\s*(\d{2}\.\d{2}\.\d{4})\s*—\s*([\d.]+)", text_value
    )
    if not match or match[1] != language or match[2] != "18.05.2026":
        raise ValueError("명칭 대조 문서의 법령·언어·통합 날짜 불일치")
    return match[0]


CAS = re.compile(r"\b\d{2,7}-\d{2}-\d\b")


def key(value):
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", "", value).translate(str.maketrans("‐‑‒–—", "-----"))


def text(e):
    return re.sub(r"[►▼][A-Z]+\d*", "", " ".join("".join(e.itertext()).split())).strip()


def grid(table):
    carry = {}
    for tr in table.iter():
        if tr.tag.split("}")[-1] != "tr":
            continue
        cells = [e for e in tr if e.tag.split("}")[-1] in {"td", "th"}]
        line = []
        col = 0
        while cells or any(k >= col for k in carry):
            if col in carry:
                value, left = carry.pop(col)
                line.append(value)
                if left > 1:
                    carry[col] = (value, left - 1)
                col += 1
                continue
            if not cells:
                line.append("")
                col += 1
                continue
            cell = cells.pop(0)
            value = text(cell)
            for _ in range(int(cell.get("colspan", 1))):
                line.append(value)
                if int(cell.get("rowspan", 1)) > 1:
                    carry[col] = (value, int(cell.get("rowspan")) - 1)
                col += 1
        yield line


def load(path):
    root = ET.parse(path).getroot()
    annex = None
    rows = {}
    for e in root.iter():
        tag = e.tag.split("}")[-1]
        if tag in {"p", "h1", "h2"}:
            match = re.fullmatch(r"(?:ANEXO|ANNEX)\s+([IVX]+)", text(e), re.I)
            if match:
                annex = match[1]
        if tag != "table" or annex not in {"II", "III", "IV", "V", "VI"}:
            continue
        if "CAS" not in text(e):
            continue
        for line in grid(e):
            if not line or not re.fullmatch(r"\d+[a-z]?", line[0]):
                continue
            number = line[0]
            chemical = line[1] if len(line) > 1 else ""
            inci = "" if annex == "II" else line[2] if len(line) > 2 else ""
            cas = line[2 if annex == "II" else 3] if len(line) > (2 if annex == "II" else 3) else ""
            entry = rows.setdefault(
                (annex, number),
                {
                    "annex": annex,
                    "reference": number,
                    "chemical": set(),
                    "inci": set(),
                    "cas": set(),
                },
            )
            if chemical:
                entry["chemical"].add(chemical)
            if inci:
                entry["inci"].add(inci)
            entry["cas"].update(CAS.findall(cas))
    return {
        k: {x: sorted(v) if isinstance(v, set) else v for x, v in r.items()}
        for k, r in rows.items()
    }
