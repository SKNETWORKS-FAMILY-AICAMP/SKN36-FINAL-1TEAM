# ruff: noqa: E501  (조항 표와 안내 문구)
"""미국 연방규정(21 CFR) XML을 규제 행으로 읽는다. 원본은 읽기만 한다.

regulations.py 가 부른다. 행 순서는 regulations.HEADER 에서 regulation_id 를 뺀 것과 같다.

- 금지·제한: Part 700, 250.250. 조항이 문장이라 물질 이름과 판정은 아래 표에 사람이 읽고 적었고,
  조건 문구는 XML 원문을 그대로 넣는다. 이름이 그 조항에 없으면 멈춘다.
- 색소: Part 73·74 의 화장품 절(73.2xxx, 74.2xxx). 절 제목과 "Uses and restrictions" 를 읽는다.
일반의약품(M020 자외선 차단제, Part 310)은 읽지 않는다. 표에 없다고 허용이라는 뜻이 아니다.
"""

import re
import sys
import xml.etree.ElementTree as ET

from ..common.paths import ROOT, latest, relative

# 조항 → (종류, 판정, 최대 농도, 제품 범위, [물질 이름])
RULES = {
    "250.250": (
        "restricted",
        "조건부 사용",
        "0.1 %",
        "점막에 쓰지 않는 화장품의 보존제",
        ["Hexachlorophene"],
    ),
    "700.11": ("banned", "금지", "", "", ["Bithionol"]),
    "700.13": (
        "restricted",
        "확인 필요",
        "65 ppm",
        "눈가용 화장품의 보존제 (수은 기준)",
        ["Mercury"],
    ),
    "700.14": ("banned", "확인 필요", "", "에어로졸 제품", ["Vinyl chloride"]),
    "700.15": (
        "banned",
        "금지",
        "",
        "",
        ["Tribromsalan", "Dibromsalan", "Metabromsalan", "3,3′,4,5′-tetrachlorosalicylanilide"],
    ),
    "700.16": ("banned", "확인 필요", "", "에어로졸 제품", ["Zirconium"]),
    "700.18": ("banned", "확인 필요", "", "", ["Chloroform"]),
    "700.19": ("banned", "금지", "", "", ["Methylene chloride"]),
    "700.23": ("banned", "확인 필요", "", "자가 분사 용기의 분사제", ["Chlorofluorocarbon"]),
    "700.27": ("restricted", "확인 필요", "", "", ["Prohibited cattle materials"]),
}
COSMETIC_COLOR = re.compile(r"7[34]\.2\d{3}[a-z]?")


def _text(element):
    return " ".join("".join(element.itertext()).split())


def _sections():
    base = latest(ROOT / "국가별규제") / "US"
    for path in sorted(base.glob("21cfr_*.xml")):
        as_of = re.search(r"\d{4}-\d{2}-\d{2}", path.name)[0]
        for section in ET.parse(path).getroot().iter("DIV8"):
            yield section.get("N"), section, path, as_of


def _uses(section):
    """'Uses and restrictions' 문단부터 표시·인증 문단 전까지. 없으면 절 전체."""
    blocks = [_text(e) for e in section if e.tag not in ("HEAD", "CITA")]
    start = next(
        (i for i, t in enumerate(blocks) if re.match(r"\([a-z]\)\s*Uses? and restrictions?", t)),
        None,
    )
    if start is None:
        return " ".join(blocks)
    taken = [blocks[start]]
    for text in blocks[start + 1 :]:
        if re.match(r"\([a-z]\)\s*(Label|Certification|Exemption|Identity|Specifications)", text):
            break
        taken.append(text)
    return " ".join(taken)


def us(find):
    rows, done = [], set()
    for number, section, path, as_of in _sections():
        where = f"21 CFR {number}"
        if number in RULES:
            kind, judgement, maximum, scope, names = RULES[number]
            body = _text(section)
            if number == "250.250":  # 화장품 문단만 조건으로 남긴다
                body = next(
                    t
                    for t in (_text(p) for p in section.iter("P"))
                    if t.startswith("(e) Cosmetics")
                )
            for name in names:
                if name.split()[-1].casefold() not in _text(section).casefold():
                    sys.exit(f"{where} 에 '{name}' 이(가) 없습니다. 원문이 바뀌었는지 확인하세요.")
            done.add(number)
        elif COSMETIC_COLOR.fullmatch(number):
            kind, judgement, maximum, scope = "allowed_list", "조건부 사용", "", "색소"
            names = [re.sub(r"^§\s*\S+\s*|\.\s*$", "", _text(section.find("HEAD")))]
            body = _uses(section)
        else:
            continue
        for name in names:
            # "Iron oxides"는 색소 여러 종의 묶음 이름인데 별칭이 산화철(II) 하나에 걸려 자동 연결하지 않는다
            ident, method = ("", "unmatched") if name == "Iron oxides" else find([name])
            rows.append(
                [
                    ident,
                    "US",
                    name,
                    "",
                    kind,
                    judgement,
                    maximum,
                    scope,
                    body,
                    where,
                    "US",
                    method,
                    "US_CFR",
                    relative(path),
                    as_of,
                    "auto",
                ]
            )
    if set(RULES) - done:
        sys.exit(f"원문에서 찾지 못한 조항: {', '.join(sorted(set(RULES) - done))}")
    return rows, []
