"""성분 연결에 쓰는 두 사전을 읽는다. 원본은 읽기만 한다.

- 대한화장품협회 성분사전 PDF: 성분코드, 표준 한글·영문명, 구명칭 (pymupdf 필요)
- EU CosIng 부속서 CSV: CAS, 화학명, INCI명. 규제 대상 물질만 있고 전체 성분 목록이 아니다.
"""

import collections
import csv
import io
import sys

from .normalization import CAS, norm, split_inci
from .paths import ROOT, latest, relative


def kcia():
    """{성분코드: {"ko": {...}, "en": {...}, "standard": (한글, 영문)}} 과 원본 폴더."""
    try:
        import pymupdf
    except ImportError:
        sys.exit("pymupdf 가 필요합니다: python -m pip install pymupdf")
    folder = latest(ROOT / "성분사전_KCIA")
    entries = {}
    for pdf in sorted(
        folder.rglob("*.pdf"), key=lambda p: "표준화" not in p.name
    ):  # 표준화 목록을 먼저
        print(f"  성분사전 읽는 중: {pdf.name} (1~2분)", flush=True)
        for page in pymupdf.open(pdf):
            for table in page.find_tables().tables:
                for row in table.extract():
                    cells = [c or "" for c in row]
                    if len(cells) < 5 or not cells[0].strip().isdigit():
                        continue
                    entry = entries.setdefault(
                        cells[0].strip(), {"ko": set(), "en": set(), "standard": ("", "")}
                    )
                    # 칸 안 줄바꿈: 한글은 붙이고 영문은 띄운다
                    ko = [" ".join(v.replace("\n", "").split()) for v in (cells[1], cells[3])]
                    en = [" ".join(v.split()) for v in (cells[2], cells[4])]
                    if not entry["standard"][0]:
                        entry["standard"] = (ko[0], en[0])
                    entry["ko"].update(n.strip() for v in ko for n in v.split("|") if n.strip())
                    entry["en"].update(n.strip() for v in en for n in v.split("|") if n.strip())
    return entries, relative(folder)


def annex_tables(folder):
    """CosIng 부속서 파일마다 (파일, 부속서 번호, 머리글 앞 줄, 자료 줄, 열 읽기 함수)."""
    # 읽는 순서가 규제 번호를 정한다. Windows 와 Linux 에서 같도록 대소문자를 무시하고 정렬한다
    for path in sorted(folder.glob("*.txt"), key=lambda p: p.name.lower()):
        lines = list(
            csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig", errors="replace")))
        )
        start = next(i for i, line in enumerate(lines) if line and line[0] == "Reference Number")

        def column(line, word, header=lines[start]):
            return next(
                (line[i] for i, name in enumerate(header) if word in name and i < len(line)), ""
            )

        yield path, path.stem.split("_")[2], lines[:start], lines[start + 1 :], column


def cosing():
    """부속서 행 목록 [{"annex", "chemical": [...], "inci": [...], "cas": [...]}] 과 원본 폴더."""
    folder = latest(ROOT / "CosIng")
    rows = []
    for _, annex, _, body, column in annex_tables(folder):
        for line in body:
            names = column(line, "Common Ingredients Glossary") or column(
                line, "Identified INGREDIENTS"
            )
            rows.append(
                {
                    "annex": annex,
                    "chemical": [" ".join(column(line, "Chemical name").split())],
                    "inci": [n.strip() for n in split_inci(names) if n.strip(" -")],
                    "cas": CAS.findall(column(line, "CAS Number")),
                }
            )
    return rows, relative(folder)


def single_cas(rows):
    """INCI명이 하나뿐이고 CAS도 하나뿐인 행에서 {INCI명(소문자, 공백 제거): CAS}."""
    found = collections.defaultdict(set)
    for row in rows:
        if len(row["inci"]) == 1 and len(row["cas"]) == 1:
            found[norm(row["inci"][0])].add(row["cas"][0])
    return {name: next(iter(values)) for name, values in found.items() if len(values) == 1}
