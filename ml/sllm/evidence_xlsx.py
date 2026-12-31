"""데이터 담당 근거 엑셀(.xlsx) → 표(머리글 + 행). 표준 라이브러리만 쓴다(openpyxl 없음, 12/31).

지원 범위를 좁게 둔다(Codex S61 ⑥). 아래가 아니면 조용히 읽지 않고 멈춘다.
- 시트 하나를 이름으로 고른다(이름을 안 주면 시트가 하나일 때만).
- 칸 종류: 공유 문자열(s) · 칸 안 문자열(inlineStr) · 숫자(n) · 빈 칸. 수식 · 오류 · 참거짓은 거부.
- 병합 셀 · 숨긴 열 · 숨긴 행은 거부(보이는 값과 읽는 값이 달라질 수 있다).
- 첫 행이 머리글이다. 머리글보다 오른쪽 칸에 값이 있으면 거부. 빈 칸은 ""로 채운다.
- 숫자 칸은 정수면 "12", 아니면 짧은 소수 표기("0.3")로 바꾼다.
- 공유 문자열의 읽는 법(rPh) 글자는 넣지 않는다.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

_M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
_REF = re.compile(r"^([A-Z]{1,3})(\d+)$")


class XlsxError(ValueError):
    """엑셀이 지원 범위 밖이라 읽지 않았다."""


def _q(tag: str) -> str:
    return f"{{{_M}}}{tag}"


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _si_text(si: ET.Element) -> str:
    """공유 문자열 하나: <t> 또는 <r><t>만 잇는다(rPh 읽는 법은 뺀다)."""
    parts = []
    for child in si:
        if child.tag == _q("t"):
            parts.append(child.text or "")
        elif child.tag == _q("r"):
            parts += [t.text or "" for t in child.findall(_q("t"))]
    return "".join(parts)


def _number(text: str) -> str:
    value = float(text)
    if value.is_integer():
        return str(int(value))
    return repr(value)


def _sheet_path(z: zipfile.ZipFile, sheet: str | None) -> tuple[str, str]:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels.findall(f"{{{_PR}}}Relationship")}
    sheets = [(s.get("name"), s.get(f"{{{_R}}}id")) for s in wb.iter(_q("sheet"))]
    if sheet is None:
        if len(sheets) != 1:
            raise XlsxError(f"시트가 {len(sheets)}개입니다. 시트 이름을 정해 주세요")
        name, rid = sheets[0]
    else:
        found = [s for s in sheets if s[0] == sheet]
        if not found:
            raise XlsxError(f"시트 '{sheet}'가 없습니다: {[s[0] for s in sheets]}")
        name, rid = found[0]
    target = targets.get(rid)
    if not target:
        raise XlsxError(f"시트 '{name}'의 파일을 찾을 수 없습니다")
    path = target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
    return name, posixpath.normpath(path)


def read_table(path: Path, sheet: str | None = None) -> tuple[str, list[str], list[list[str]]]:
    """(시트 이름, 머리글, 행들). 행은 머리글 길이에 맞춘다."""
    with zipfile.ZipFile(path) as z:
        name, sheet_file = _sheet_path(z, sheet)
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = [_si_text(si) for si in root.findall(_q("si"))]
        root = ET.fromstring(z.read(sheet_file))
    if root.find(_q("mergeCells")) is not None:
        raise XlsxError("병합 셀이 있습니다")
    for col in root.iter(_q("col")):
        if col.get("hidden") in ("1", "true"):
            raise XlsxError("숨긴 열이 있습니다")
    grid: dict[int, dict[int, str]] = {}
    for row in root.iter(_q("row")):
        if row.get("hidden") in ("1", "true"):
            raise XlsxError(f"숨긴 행이 있습니다({row.get('r')}행)")
        for c in row.findall(_q("c")):
            ref = _REF.match(c.get("r") or "")
            if not ref:
                raise XlsxError(f"칸 좌표 '{c.get('r')}'를 읽을 수 없습니다")
            if c.find(_q("f")) is not None:
                raise XlsxError(f"{ref.group(0)} 칸에 수식이 있습니다")
            kind = c.get("t") or "n"
            v = c.find(_q("v"))
            if kind == "s":
                value = shared[int(v.text)] if v is not None and v.text else ""
            elif kind == "inlineStr":
                is_ = c.find(_q("is"))
                value = _si_text(is_) if is_ is not None else ""
            elif kind == "n":
                value = _number(v.text) if v is not None and v.text else ""
            else:
                raise XlsxError(f"{ref.group(0)} 칸 종류 '{kind}'는 지원하지 않습니다")
            r, col_i = int(ref.group(2)), _col_index(ref.group(1))
            if col_i in grid.setdefault(r, {}):
                raise XlsxError(f"{ref.group(0)} 칸이 두 번 있습니다")
            grid[r][col_i] = value
    if not grid:
        raise XlsxError("시트가 비었습니다")
    first = min(grid)
    head = grid[first]
    width = max(head) + 1
    header = [head.get(i, "").strip() for i in range(width)]
    if any(not h for h in header):
        raise XlsxError("머리글에 빈 칸이 있습니다")
    rows = []
    for r in sorted(k for k in grid if k > first):
        cells = grid[r]
        extra = [i for i, v in cells.items() if i >= width and v.strip()]
        if extra:
            raise XlsxError(f"{r}행에 머리글보다 오른쪽 칸 값이 있습니다")
        rows.append([cells.get(i, "") for i in range(width)])
    return name, header, rows
