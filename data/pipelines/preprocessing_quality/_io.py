"""File contracts and isolated build state for the offline quality command."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .schemas import EMPTY_OUTPUT_HEADERS

VERSION = "non-fastmoss-quality-v1"


class QualityError(ValueError):
    """An input contract or data-preservation check failed."""


@dataclass(frozen=True)
class QualityConfig:
    baseline: Path
    supplement: Path
    output: Path
    papers_manifest: Path | None = None
    chunk_chars: int = 1200
    overlap_chars: int = 150
    version: str = VERSION

    def __post_init__(self) -> None:
        for attr in ("baseline", "supplement", "output"):
            object.__setattr__(self, attr, Path(getattr(self, attr)).resolve())
        if not 0 <= self.overlap_chars < self.chunk_chars:
            raise QualityError("겹침 문자는 0 이상이며 청크 크기보다 작아야 합니다.")

    def manifest_path(self) -> Path:
        if self.papers_manifest is not None:
            path = self.papers_manifest
            if not path.is_absolute():
                path = self.supplement / path
            return contained_file(self.supplement, path)
        matches = list(self.supplement.glob("논문_신규*_검토정리.csv"))
        if len(matches) != 1:
            raise QualityError(
                "신규 논문 목록을 하나로 찾을 수 없습니다. --papers-manifest를 지정하세요."
            )
        return contained_file(self.supplement, matches[0])

    def validate_output(self, *, building: bool) -> None:
        for source in (self.baseline, self.supplement):
            if self.output.is_relative_to(source) or source.is_relative_to(self.output):
                raise QualityError("출력은 입력 폴더와 겹치지 않는 별도 경로여야 합니다.")
        if any((p / ".git").exists() for p in (self.output, *self.output.parents)):
            raise QualityError("원천·가공 결과는 Git 저장소 밖에 저장하세요.")
        if self.output.exists() and not self.output.is_dir():
            raise QualityError("출력 경로가 폴더가 아닙니다.")
        if building and self.output.exists() and any(self.output.iterdir()):
            raise QualityError(
                "기존 결과를 덮어쓰지 않습니다. 비어 있는 새 출력 폴더를 지정하세요."
            )


def contained_file(root: Path, path: Path | str) -> Path:
    root = root.resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise QualityError(f"입력 폴더 밖을 가리키는 원문 경로입니다: {candidate.name}")
    if not resolved.is_file():
        raise QualityError(f"입력 파일이 없습니다: {resolved.name}")
    return resolved


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise QualityError(f"CSV 열 수가 맞지 않습니다: {path.name}")
    return rows


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def file_sha256(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize_name(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s\-‐‑–—()\[\],./·'’]+", "", text)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(unicodedata.normalize("NFC", text))).strip()


def normalize_doi(text: str) -> str:
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text.strip().casefold())


def parse_pg_array(value: str) -> list[str]:
    if not value or value == "{}":
        return []
    if not (value.startswith("{") and value.endswith("}")):
        raise QualityError("PostgreSQL 배열 문자열의 형식이 다릅니다.")
    return next(csv.reader([value[1:-1]], escapechar="\\"))


def stable_id(prefix: str, *parts: Any) -> str:
    return prefix + hashlib.sha256("\x1f".join(map(str, parts)).encode()).hexdigest()[:20]


def tag_name(element: Any) -> str:
    return element.tag.rsplit("}", 1)[-1]


@dataclass
class BuildContext:
    config: QualityConfig
    counts: dict[str, Any] = field(default_factory=dict)
    input_paths: list[Path] = field(default_factory=list)

    @property
    def baseline(self) -> Path:
        return self.config.baseline

    @property
    def supplement(self) -> Path:
        return self.config.supplement

    @property
    def output(self) -> Path:
        return self.config.output

    def source_file(self, relative: str) -> Path:
        return contained_file(self.supplement, relative)

    def target(self, name: str) -> Path:
        path = (self.output / name).resolve()
        if not path.is_relative_to(self.output):
            raise QualityError("출력 폴더 밖을 가리키는 경로입니다.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def write_csv(self, name: str, rows: list[dict], fields: Iterable[str] | None = None) -> None:
        fieldnames = (
            list(fields) if fields is not None else list(dict.fromkeys(k for r in rows for k in r))
        )
        if not fieldnames:
            fieldnames = list(EMPTY_OUTPUT_HEADERS[name])
        with self.target(name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="raise")
            writer.writeheader()
            writer.writerows(rows)

    def write_json(self, name: str, data: Any) -> None:
        self.target(name).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
        )

    def write_jsonl(self, name: str, rows: Iterable[dict]) -> None:
        with self.target(name).open("w", encoding="utf8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
