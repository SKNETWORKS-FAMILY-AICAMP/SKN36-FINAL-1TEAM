"""Public metadata discovery and bounded downloads; HTTP success is not paper readiness."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import subprocess
import tempfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from ._io import QualityError, file_sha256, read_csv
from .review_views import new_output, write_rows

MAX_BYTES = 25_000_000
TIMEOUT_SECONDS = 20


def public_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise QualityError("인증정보 없는 HTTPS 공개 주소를 지정하세요.")
    return url


def native_download(url: str, target: Path) -> None:
    if os.name != "nt":
        raise QualityError("Windows 기본 HTTPS 클라이언트는 Windows에서만 사용할 수 있습니다.")
    command = (
        "Invoke-WebRequest -Uri '"
        + url.replace("'", "''")
        + "' -OutFile '"
        + str(target).replace("'", "''")
        + f"' -TimeoutSec {TIMEOUT_SECONDS} -UseBasicParsing"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS + 15,
    )
    if result.returncode:
        raise QualityError("Windows HTTPS 요청에 실패했습니다. 인증서 검증은 생략하지 않습니다.")


def download(url: str, output: Path, kind: str, *, windows_client: bool = False) -> dict:
    url = public_url(url)
    if kind not in {"pdf", "html", "json", "xml"}:
        raise QualityError("지원하지 않는 문서 형식입니다.")
    if any((p / ".git").exists() for p in (output, *output.parents)):
        raise QualityError("원문 캐시는 Git 밖에 저장하세요.")
    output.mkdir(parents=True, exist_ok=True)
    target = output / (hashlib.sha256(url.encode()).hexdigest() + "." + kind)
    if target.exists():
        raise QualityError("동일 URL의 이전 파일이 있습니다. 새 출력 폴더를 지정하세요.")
    fd, name = tempfile.mkstemp(prefix="download-", dir=output)
    os.close(fd)
    pending = Path(name)
    try:
        if windows_client:
            native_download(url, pending)
        else:
            context = ssl.create_default_context()
            with urllib.request.urlopen(url, context=context, timeout=TIMEOUT_SECONDS) as response:
                public_url(response.url)
                pending.write_bytes(response.read(MAX_BYTES + 1))
        size = pending.stat().st_size
        if not size or size > MAX_BYTES:
            raise QualityError("빈 응답 또는 수집 크기 제한 초과입니다.")
        blob = pending.read_bytes()
        status = "downloaded_requires_identity_and_licence_review"
        if kind == "pdf" and not blob.startswith(b"%PDF"):
            status = "not_pdf_or_access_page"
        if kind == "json":
            json.loads(blob)
        pending.replace(target)
        return {
            "url": url,
            "file": target.name,
            "sha256": file_sha256(target),
            "bytes": size,
            "status": status,
            "retrieved_at_utc": datetime.now(UTC).isoformat(),
            "production_ready": False,
        }
    finally:
        pending.unlink(missing_ok=True)


def discovery_url(row: dict) -> str:
    if row.get("doi"):
        external = "https://doi.org/" + row["doi"]
    elif row.get("pmid"):
        external = "pmid:" + row["pmid"]
    else:
        raise QualityError("DOI 또는 PMID가 필요합니다.")
    return (
        "https://api.openalex.org/works/"
        + quote(external, safe=":/")
        + "?select=id,doi,title,ids,open_access,best_oa_location,locations"
    )


def discover(records: Path, output: Path) -> dict:
    rows = read_csv(records)
    target = new_output(output, [records])
    logs, locations, fetched = [], [], {}
    for row in rows:
        record_id = row.get("collection_id") or row.get("paper_id") or ""
        try:
            url = discovery_url(row)
            if url not in fetched:
                fetched[url] = download(url, target, "json")
            log = {"record_id": record_id, **fetched[url]}
            data = json.loads((target / log["file"]).read_text(encoding="utf8"))
            if not data.get("id") or not data.get("title"):
                raise QualityError("논문 서지 응답이 아닙니다.")
            for location in data.get("locations", []):
                locations.append(
                    {
                        "record_id": record_id,
                        "index_id": data["id"],
                        "index_title": data["title"],
                        "index_doi": data.get("doi"),
                        **{
                            key: location.get(key)
                            for key in (
                                "is_oa",
                                "pdf_url",
                                "landing_page_url",
                                "license",
                                "version",
                            )
                        },
                        "fulltext_verified": False,
                    }
                )
            logs.append(log)
        except (QualityError, OSError, ValueError) as error:
            logs.append({"record_id": record_id, "status": "failed", "error": str(error)})
    write_rows(target / "attempts.csv", logs, ["record_id", "status"])
    write_rows(target / "locations.csv", locations, ["record_id", "pdf_url"])
    return {"records": len(rows), "candidate_locations": len(locations), "verified_fulltexts": 0}


def fetch_plan(plan: Path, output: Path, *, windows_client: bool = False) -> dict:
    rows = json.loads(plan.read_text(encoding="utf8"))
    target = new_output(output, [plan])
    logs, fetched = [], {}
    for row in rows:
        try:
            key = row["url"], row["kind"]
            if key not in fetched:
                fetched[key] = download(
                    row["url"], target, row["kind"], windows_client=windows_client
                )
            logs.append({"record_id": row["record_id"], **fetched[key]})
        except (QualityError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            logs.append({"record_id": row["record_id"], "status": "failed", "error": str(error)})
    write_rows(target / "attempts.csv", logs, ["record_id", "status"])
    return {"attempts": len(logs), "verified_fulltexts": 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    discovery = commands.add_parser("discover")
    discovery.add_argument("--records", type=Path, required=True)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("--plan", type=Path, required=True)
    fetch.add_argument("--windows-client", action="store_true")
    for command in (discovery, fetch):
        command.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = (
        discover(args.records, args.output_dir)
        if args.action == "discover"
        else fetch_plan(args.plan, args.output_dir, windows_client=args.windows_client)
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
