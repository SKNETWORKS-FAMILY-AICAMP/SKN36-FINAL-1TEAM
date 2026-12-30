"""공식 PMC XML의 논문 식별자·제목·저자·이용 조건을 검증해 읽는다."""

import hashlib
import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from .paths import ROOT, relative


def title_key(value):
    value = html.unescape(re.sub(r"<[^>]+>", "", value or ""))
    value = unicodedata.normalize("NFKC", value)
    value = re.sub("[‐‑‒–—]", "-", value)
    return " ".join(value.split()).casefold().rstrip(".")


def parse_metadata(content, pmcid, title):
    article = ET.fromstring(content)
    meta = article.find("./front/article-meta")
    if meta is None:
        raise ValueError("article-meta 없음")
    ids = {
        "".join(node.itertext()).strip().removeprefix("PMC")
        for node in meta.findall("article-id")
        if node.get("pub-id-type") in {"pmc", "pmcid"}
    }
    if pmcid.removeprefix("PMC") not in ids:
        raise ValueError("원문 PMCID 불일치")
    title_node = meta.find("title-group/article-title")
    if title_node is None or title_key("".join(title_node.itertext())) != title_key(title):
        raise ValueError("원문 논문 제목 불일치")
    authors = []
    for group in meta.findall("contrib-group"):
        for person in group.findall("contrib"):
            role = person.get("contrib-type") or group.get("content-type")
            if role not in {"author", "authors"}:
                continue
            name = person.find("name")
            if name is not None:
                parts = [
                    "".join(name.find(key).itertext()).strip()
                    for key in ("given-names", "surname")
                    if name.find(key) is not None
                ]
                value = " ".join(parts)
            else:
                node = person.find("collab")
                value = " ".join("".join(node.itertext()).split()) if node is not None else ""
            if value:
                authors.append(value)
    licenses = meta.findall("./permissions/license")
    urls = set()
    for node in licenses:
        for child in node.iter():
            for key, value in child.attrib.items():
                if key.endswith("}href") and value.startswith(("http://", "https://")):
                    urls.add(value)
    return {
        "authors_xml": "; ".join(authors),
        "license_urls": "|".join(sorted(urls)),
        "license_text_original": " ".join(
            " ".join("".join(node.itertext()).split()) for node in licenses
        ),
        "body_present": "Y" if article.find("body") is not None else "",
    }


def verified_metadata(papers):
    """수집 목록·공식 호스트·해시·PMCID·제목이 모두 맞는 XML만 사용한다."""
    found = {}
    for manifest in sorted((ROOT / "original_review_sources").glob("*/inventory.json")):
        for row in json.loads(manifest.read_text(encoding="utf-8")):
            key = row["paper_id"]
            if row["status"] != "FETCHED" or key not in papers:
                continue
            if urlparse(row["url"]).hostname not in {"www.ebi.ac.uk", "eutils.ncbi.nlm.nih.gov"}:
                raise ValueError("확인하지 않은 원문 호스트")
            path = (manifest.parent / row["file"]).resolve()
            if not path.is_relative_to(manifest.parent.resolve()):
                raise ValueError("원문 경로가 수집 폴더 밖임")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != row["sha256"]:
                raise ValueError("원문 해시 불일치")
            paper = papers[key]
            parsed = parse_metadata(content, paper.get("pmcid", ""), paper.get("title", ""))
            result = {
                **parsed,
                "source_file": relative(path),
                "source_sha256": row["sha256"],
                "source_url": row["url"],
            }
            if key in found and found[key]["authors_xml"] != result["authors_xml"]:
                raise ValueError("원문 버전별 저자 불일치")
            found[key] = result
    return found
