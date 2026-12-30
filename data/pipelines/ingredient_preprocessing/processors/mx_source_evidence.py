"""DOF 행의 위치와 화학명 블록을 보존한다. 기존 규제 판정 파서는 바꾸지 않는다."""

import collections
import hashlib
import re
import unicodedata

from ..common.paths import relative
from . import regulation_gb_mx as mx


class EvidencePage(mx._Page):
    def handle_starttag(self, tag, attrs):
        if self.cell is not None and tag in {"br", "div", "p"}:
            self.cell.append("\n")
        super().handle_starttag(tag, attrs)


def source_items(path):
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    page = EvidencePage()
    page.feed(text)
    page.flush()
    return [
        (
            kind,
            value
            if kind == "p"
            else [
                [
                    "\n".join(
                        " ".join(line.split())
                        for line in "".join(cell).splitlines()
                        if line.strip()
                    )
                    for cell in row
                ]
                for row in value
            ],
        )
        for kind, value in page.items
    ]


def records():
    result = collections.defaultdict(list)
    for amended, name in [(False, "DOF_2010_acuerdo.html"), (True, "DOF_2014_modificacion.html")]:
        path = mx.folder("MX") / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        section, number = None, None
        for item_index, (kind, value) in enumerate(source_items(path)):
            if kind == "p":
                if amended:
                    plain = "".join(
                        c
                        for c in unicodedata.normalize("NFKD", value)
                        if not unicodedata.combining(c)
                    )
                    match = re.match(r"(?i)ART.{0,2}CULO (\w+)", plain)
                    if match:
                        section = {
                            "TERCERO": "banned",
                            "CUARTO": "restricted",
                            "QUINTO": "colorant",
                        }.get(match[1].upper())
                        number = None
                else:
                    for scope, pattern in mx.SECTIONS:
                        if re.match(pattern, value, re.I):
                            section, number = scope, None
                    match = mx.NUMBER.match(value)
                    if section == "banned" and match:
                        result[(relative(path), section, mx.clean(match[1]))].append(
                            {
                                "source_file": relative(path),
                                "source_sha256": digest,
                                "item_index": item_index,
                                "row_index": "",
                                "declared_name": match[2],
                                "chemical_blocks": [],
                                "cells": [value],
                            }
                        )
                continue
            if section is None or not amended and section == "banned":
                continue
            for row_index, cells in enumerate(value):
                if not cells:
                    continue
                if re.match(r"^\d+\.?\s*a\s*\d+", cells[0]):
                    number = None
                    continue
                match = mx.NUMBER.match(mx.clean(cells[0]))
                if match:
                    number = mx.clean(match[1])
                    declared = match[2]
                elif number is None:
                    continue
                else:
                    declared = cells[0]
                if amended and not declared and len(cells) > 1:
                    declared = cells[1]
                chemical_index = 2 if amended else 1
                chemical = (
                    cells[chemical_index]
                    if section != "banned" and len(cells) > chemical_index
                    else ""
                )
                result[(relative(path), section, number)].append(
                    {
                        "source_file": relative(path),
                        "source_sha256": digest,
                        "item_index": item_index,
                        "row_index": row_index,
                        "declared_name": mx.clean(declared),
                        "chemical_blocks": [line for line in chemical.splitlines() if line.strip()],
                        "cells": cells,
                    }
                )
    return result
