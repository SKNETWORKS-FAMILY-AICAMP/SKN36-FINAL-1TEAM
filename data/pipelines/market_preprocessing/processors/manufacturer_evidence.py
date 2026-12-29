import re

from ..common.inventory import unique_sources
from ..common.provenance import safe_url
from ..common.readers import json_data, text


def website_evidence(run, registrations):
    urls = {}
    for _, path in unique_sources(
        run, lambda s: s["format"] == ".json" and "제조사" in s["relative_path"]
    ):
        data = json_data(path)
        if isinstance(data, dict):
            urls.update({k: safe_url(v) for k, v in data.items() if isinstance(v, str)})
    rows = []
    for source, path in unique_sources(
        run, lambda s: s["format"] == ".html" and "제조사" in s["relative_path"]
    ):
        body = text(path)
        body = re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S | re.I)
        body = re.sub(r"<[^>]+>", " ", body)
        numbers = {s.replace("-", "") for s in re.findall(r"\b\d{3}-\d{2}-\d{5}\b", body)}
        matching = sorted(
            {r["business_number"] for r in registrations if r["business_number"] in numbers}
        )
        rows.append(
            {
                "source_id": source["source_id"],
                "source_url": urls.get(path.stem),
                "text_character_count": len(body),
                "business_number_matches": matching,
                "has_moq_statement": bool(re.search(r"MOQ|최소.{0,8}수량|소량", body, re.I)),
                "has_cgmp_claim": bool(re.search("CGMP", body, re.I)),
                "validation_status": "WARNING_SNAPSHOT_CLAIM_NOT_CURRENT_CERTIFICATION",
            }
        )
    run.table(
        "manufacturer_website_evidence",
        rows,
        keys=["source_id"],
        notes="Snapshot IDs/MOQ/CGMP wording checked; claims are not official current facts",
    )
    return rows
