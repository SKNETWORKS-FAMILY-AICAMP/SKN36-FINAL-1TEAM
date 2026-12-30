"""일본 화장품기준 표를 PDF 좌표로 분리한다. 판정·승인은 하지 않는다.

여러 성분·농도가 하나의 PDF 셀에 묶인 경우 첫 수치 열의 세로 위치로 정렬한다.
빈칸과 ○, 합계량, 국제단위, 제품 범위, 각주를 각각 보존한다.
"""

import collections
import hashlib
import json
import re
import sys
import unicodedata

import pymupdf

from ..common.artifacts import artifact_path, resolve_read_path
from ..common.files import read_csv, write_csv
from ..common.paths import ROOT, latest, relative

HEADER = [
    "candidate_id",
    "country_code",
    "annex",
    "section_original",
    "substance_name_original",
    "scope_original",
    "value_original",
    "value_kind",
    "amount_original",
    "unit_original",
    "is_group_total",
    "notes_original",
    "source_file",
    "source_sha256",
    "page",
    "table_index",
    "logical_row",
    "scope_column",
    "name_bbox_json",
    "value_bbox_json",
    "verification_status",
    "review_status",
    "approve",
]
AUDIT_HEADER = [
    "page",
    "table_index",
    "annex",
    "source_name_lines",
    "assigned_name_lines",
    "source_value_lines",
    "assigned_value_lines",
    "substance_groups",
    "output_rows",
    "status",
]
ANCHOR = re.compile(r"^(?:合計量として\s*)?\d+(?:[.,]\d+)?|^[○〇]|^配合不可")


def normalized(text):
    return unicodedata.normalize("NFKC", text).strip()


def lines_in(page, rect):
    """셀 경계로 분리하므로 한 PDF 줄의 성분과 농도가 섞이지 않는다."""
    lines = []
    for block in page.get_text("dict", clip=pymupdf.Rect(rect))["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            if text.strip():
                lines.append(
                    {
                        "text": text,
                        "bbox": line["bbox"],
                        "y": (line["bbox"][1] + line["bbox"][3]) / 2,
                    }
                )
    return sorted(lines, key=lambda line: (line["y"], line["bbox"][0]))


def value_fields(raw, default_unit):
    value = normalized(raw).replace("\n", "")
    if not value:
        return "blank_in_source", "", "", ""
    if re.fullmatch(r"[○〇](?:\(注\d+\))*", value):
        return "circle_in_source", "", "", ""
    if value == "配合不可":
        return "prohibited_in_source", "", "", ""
    total = "Y" if value.startswith("合計量として") else ""
    match = re.match(r"(?:合計量として\s*)?(\d+(?:\.\d+)?)", value)
    if not match:
        raise ValueError(f"읽을 수 없는 농도 표기: {raw}")
    unit = "international_units_per_100g" if "国際単位" in value else default_unit
    return "amount_in_source", match[1], unit, total


def align_cell(name_lines, value_columns, scoped):
    """수치 위치를 기준으로 줄바꿈된 이름을 묶고, 행·좌표가 맞지 않으면 중단한다."""
    anchors = [line for line in value_columns[0] if ANCHOR.match(normalized(line["text"]))]
    if not anchors:
        raise ValueError("첫 값 열에 기준 행이 없습니다")
    scope = []
    if scoped:
        first = next((i for i, line in enumerate(name_lines) if line["text"][:1].isspace()), None)
        if first is None:
            raise ValueError("적용 범위와 들여쓴 성분명을 분리할 수 없습니다")
        scope, name_lines = name_lines[:first], name_lines[first:]
    if scoped:
        names = []
        for line in name_lines:
            if not names or line["text"][:1].isspace():
                names.append([])
            names[-1].append(line)
    else:
        # 줄바꿈된 성분명의 위·아래 좌표 중심과 수치의 중심이 맞는 유일한 분할만 사용한다.
        states = {0: [[]]}
        for anchor in anchors:
            following = {}
            for start, partitions in states.items():
                for end in range(start + 1, len(name_lines) + 1):
                    center = (name_lines[start]["bbox"][1] + name_lines[end - 1]["bbox"][3]) / 2
                    if center > anchor["y"] + 3:
                        break
                    if abs(center - anchor["y"]) <= 3:
                        options = following.setdefault(end, [])
                        for partition in partitions:
                            if len(options) < 2:
                                options.append([*partition, name_lines[start:end]])
            states = following
        possibilities = states.get(len(name_lines), [])
        if len(possibilities) != 1:
            raise ValueError("성분명·값의 좌표가 일치하는 유일한 행 분할을 찾지 못했습니다")
        names = possibilities[0]
    if len(names) != len(anchors):
        raise ValueError(f"성분 묶음 {len(names)}개와 값 기준 {len(anchors)}개가 다릅니다")
    values = [[[] for _ in value_columns] for _ in anchors]

    def closest(y):
        distances = sorted((abs(y - line["y"]), i) for i, line in enumerate(anchors))
        if len(distances) > 1 and abs(distances[0][0] - distances[1][0]) < 0.5:
            raise ValueError("인접한 두 행 중 위치를 결정할 수 없는 텍스트가 있습니다")
        return distances[0][1]

    for column, lines in enumerate(value_columns):
        for line in lines:
            values[closest(line["y"])][column].append(line)
    for name, anchor in zip(names, anchors, strict=True):
        if (
            not name
            or not min(line["bbox"][1] for line in name) - 3
            <= anchor["y"]
            <= max(line["bbox"][3] for line in name) + 3
        ):
            raise ValueError("성분명과 농도의 세로 위치가 맞지 않습니다")
    return names, values, "".join(line["text"].strip() for line in scope)


def extract(path, source):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    rows, audits = [], []
    with pymupdf.open(path) as doc:
        if len(doc) != 12:
            raise ValueError("일본 원문의 쪽수가 달라졌습니다. 표 구조를 확인하세요.")
        notes = {}
        for annex, page_number in [(2, 6), (3, 9), (4, 12)]:
            page = doc[page_number - 1]
            bottom = max(table.bbox[3] for table in page.find_tables().tables)
            notes[annex] = page.get_text(
                clip=pymupdf.Rect(0, bottom, page.rect.width, page.rect.height)
            ).strip()
        scope_headers = {}
        for page_number in range(4, 13):
            page = doc[page_number - 1]
            annex = 2 if page_number <= 6 else 3 if page_number <= 9 else 4
            previous_bottom = 0
            for index, table in enumerate(page.find_tables().tables, 1):
                texts = table.extract()
                intro = page.get_text(
                    clip=pymupdf.Rect(0, previous_bottom, page.rect.width, table.bbox[1])
                ).strip()
                previous_bottom = table.bbox[3]
                columns = len(table.rows[0].cells)
                for text in texts:
                    if text[0] is None and columns == 4:
                        scope_headers[annex] = [
                            (value or "").replace("\n", "") for value in text[1:]
                        ]
                source_names = assigned_names = source_values = assigned_values = groups = (
                    table_rows
                ) = 0
                logical = 0
                for cells, text in zip(table.rows, texts, strict=True):
                    if (
                        cells.cells[0] is None
                        or normalized(text[0] or "").replace(" ", "") == "成分名"
                    ):
                        continue
                    if any(rect is None for rect in cells.cells):
                        raise ValueError(f"지원하지 않는 병합 셀: page {page_number}")
                    name_lines = lines_in(page, cells.cells[0])
                    value_columns = [lines_in(page, rect) for rect in cells.cells[1:]]
                    scoped = (page_number == 4 and index == 2) or page_number == 5
                    try:
                        names, values, row_scope = align_cell(name_lines, value_columns, scoped)
                    except ValueError as error:
                        raise ValueError(
                            f"page={page_number}, table={index}, cell={text}: {error}"
                        ) from error
                    name_count = sum(len(name) for name in names)
                    scope_count = len(name_lines) - name_count
                    source_names += len(name_lines) - scope_count
                    assigned_names += name_count
                    source_values += sum(len(column) for column in value_columns)
                    assigned_values += sum(len(value) for item in values for value in item)
                    groups += len(names)
                    for name, value_set in zip(names, values, strict=True):
                        logical += 1
                        name_text = "".join(line["text"].strip() for line in name)
                        name_bbox = [
                            min(line["bbox"][0] for line in name),
                            min(line["bbox"][1] for line in name),
                            max(line["bbox"][2] for line in name),
                            max(line["bbox"][3] for line in name),
                        ]
                        for column, value_lines in enumerate(value_set, 1):
                            raw = "\n".join(line["text"].strip() for line in value_lines)
                            kind, amount, unit, total = value_fields(raw, "g_per_100g")
                            scope = (
                                scope_headers[annex][column - 1]
                                if columns == 4
                                else row_scope or intro
                            )
                            key = f"{digest}|{page_number}|{index}|{logical}|{column}"
                            rows.append(
                                [
                                    hashlib.sha256(key.encode()).hexdigest()[:20],
                                    "JP",
                                    annex,
                                    intro,
                                    name_text,
                                    scope,
                                    raw,
                                    kind,
                                    amount,
                                    unit,
                                    total,
                                    notes[annex],
                                    source,
                                    digest,
                                    page_number,
                                    index,
                                    logical,
                                    column,
                                    json.dumps(name_bbox),
                                    json.dumps(cells.cells[column]),
                                    "geometry_checked",
                                    "auto",
                                    "",
                                ]
                            )
                            table_rows += 1
                if source_names != assigned_names or source_values != assigned_values:
                    raise ValueError(f"텍스트 누락·중복: page {page_number}, table {index}")
                audits.append(
                    [
                        page_number,
                        index,
                        annex,
                        source_names,
                        assigned_names,
                        source_values,
                        assigned_values,
                        groups,
                        table_rows,
                        "PASS",
                    ]
                )
    if len(audits) != 11:
        raise ValueError("일본 원문의 11개 표를 모두 찾지 못했습니다.")
    return rows, audits


def main(*, check=False):
    path = latest(ROOT / "국가별규제") / "JP/MHLW_cosmetic_standard.pdf"
    rows, audits = extract(path, relative(path))
    output = artifact_path("jp_regulation_candidates.csv")
    if resolve_read_path(output).exists():
        previous = {r["candidate_id"]: r["approve"] for r in read_csv(output)}
        for row in rows:
            row[-1] = previous.get(row[0], "")
    block_path = artifact_path("regulation_table_blocks.csv")
    blocks = []
    if resolve_read_path(block_path).exists():
        blocks = read_csv(block_path)
        covered = {(str(row[0]), str(row[1])) for row in audits}
        digest = rows[0][13]
        matched = 0
        for block in blocks:
            key = (block["page"], block["table_index"])
            if block["source_sha256"] == digest and key in covered:
                block["needs_manual_split"] = "N"
                matched += 1
        if matched != len(audits):
            raise ValueError("원형 표 블록과 분리 결과의 출처가 맞지 않습니다")
    print(f"일본 규제표 {len(audits)}블록 → 성분·범위 {len(rows)}행 / 검증 {len(audits)}건 통과")
    print("원문 값:", dict(collections.Counter(row[7] for row in rows)))
    if not check:
        write_csv(output, HEADER, rows)
        write_csv(artifact_path("jp_regulation_extraction_audit.csv"), AUDIT_HEADER, audits)
        if blocks:
            fields = list(blocks[0])
            write_csv(block_path, fields, [[block[field] for field in fields] for block in blocks])


if __name__ == "__main__":
    main(check="--check" in sys.argv)
