"""Compare both delivered versions; URL presence is never proof of an official event."""

import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date

from ..common.calendar_rules import rule_check
from ..common.manifest import counts, json_write
from ..common.normalization import country
from ..common.provenance import stable_id
from ..common.readers import json_data, matrix, records

HOLIDAY = "공휴일"
ALL_CHANNELS = "ALL"  # The source names no single platform.
OCCURRENCE_KEY = ["event_key", "country", "platform", "year", "occurrence_no"]
UNDATED = {
    "미발표": "NOT_ANNOUNCED",
    "미참여": "NOT_PARTICIPATING_CLAIM",
    "자료 없음": "NO_SOURCE_DATA",
}
UI_STATUS = {
    "OFFICIAL_RANGE_PAST": "confirmed",
    "OFFICIAL_RANGE_UPCOMING": "confirmed",
    "RECURRING_RULE_NOT_OFFICIAL": "season",
    "THIRD_PARTY_HOLIDAY_UNVERIFIED": "season",
    "ESTIMATED_NOT_CONFIRMED": "plan",
    "THIRD_PARTY_HOLIDAY_ESTIMATED": "plan",
}


def event_key(value, category=None):
    value = unicodedata.normalize("NFKC", value).casefold()
    if category == HOLIDAY:
        # A public holiday and a sale that shares its name are different events.
        return "holiday:" + re.sub(r"\s+", " ", value).strip()
    aliases = [
        ("prime_big", ["prime big deal", "프라임 빅딜", "프라임 감사제"]),
        ("prime_day", ["prime day", "프라임데이"]),
        ("black_friday", ["black friday", "블랙프라이데이"]),
        ("cyber_monday", ["cyber monday", "사이버먼데이"]),
        ("hot_sale", ["hot sale", "핫세일"]),
        ("buen_fin", ["el buen fin", "엘 부엔 핀"]),
        ("harbolnas", ["harbolnas", "하르볼나스"]),
        ("boxing_day", ["boxing day", "박싱데이"]),
        ("winter_soldes", ["d’hiver", "d'hiver", "겨울 정기"]),
        ("summer_soldes", ["d’été", "d'ete", "여름 정기"]),
    ]
    for key, terms in aliases:
        if any(t in value for t in terms):
            return key
    return re.sub(r"\s+", " ", value).strip()


def platform_set(value):
    if value.startswith(("전체", "온라인", "여러 쇼핑몰")):
        return []  # all channels, not 14 countries and not a generated platform list.
    return sorted({v.strip() for v in re.split(r"[·;,]", value) if v.strip()})


def wide_dates(value, year):
    pairs = re.findall(r"(\d{1,2})/(\d{1,2})", value)
    if not pairs:
        return None, None, UNDATED.get(value.strip(), "UNRECOGNIZED_UNDATED_VALUE")
    start = date(year, int(pairs[0][0]), int(pairs[0][1]))
    if len(pairs) == 1 and ("~" in value or "종료" in value):
        return str(start), None, "END_UNKNOWN"
    end = date(year, int(pairs[-1][0]), int(pairs[-1][1]))
    boundary = end < start
    if boundary:
        end = date(year + 1, end.month, end.day)
    return str(start), str(end), "YEAR_BOUNDARY_FROM_EXPLICIT_MONTHS" if boundary else "PARSED"


def urls(value):
    return sorted(set(re.findall(r"https?://[^\s;]+", value or "")))


def evidence_for(row, country_code, ledger, scope="FULL_RANGE"):
    """Match an official statement to this country, platform and date. START_ONLY proves no end."""
    for proof in ledger.get("bindings", []):
        if (
            proof.get("scope", "FULL_RANGE") == scope
            and country_code in proof["countries"]
            and proof["start"] == row["start"]
            and (scope == "START_ONLY" or proof["end"] == row["end"])
            and proof["event_key"] == row["event_key"]
            and proof["platform"] in row["platforms"]
        ):
            return proof
    return None


def press_mentions(row, ledger):
    """Literal start and end dates plus the year in one fetched press page. Not confirmation."""
    if not row["start"] or not row["end"]:
        return []
    days, years = ledger.get("press_date_index", {}), ledger.get("press_years", {})
    return [
        url
        for url in row["source_urls"]
        if {row["start"][5:], row["end"][5:]} <= set(days.get(url, []))
        and str(row["year"]) in years.get(url, [])
    ]


def state(row, proof, start_proof, press, as_of):
    if row["start"] is None:
        return row["parse_status"]
    if proof:
        return "OFFICIAL_RANGE_PAST" if row["end"] < as_of else "OFFICIAL_RANGE_UPCOMING"
    if start_proof:
        return "OFFICIAL_START_ONLY_END_UNVERIFIED"
    if "예상" in row["source_claim"]:
        return "ESTIMATED_NOT_CONFIRMED"
    if "시즌 규칙" in row["source_claim"] or "날짜 규칙" in row["source_claim"]:
        return "RECURRING_RULE_NOT_OFFICIAL"
    if row["event_category"] == HOLIDAY:
        if "(estimated)" in row["event_name"].casefold():
            return "THIRD_PARTY_HOLIDAY_ESTIMATED"
        return "THIRD_PARTY_HOLIDAY_UNVERIFIED"
    return "PRESS_DATES_MENTIONED_NOT_OFFICIAL" if press else "SOURCE_UNVERIFIED"


def scope_class(row):
    if row["event_category"] == HOLIDAY:
        return "national_public_holiday"
    if row["platforms"] == ["Amazon"]:
        return "global_platform_event"
    if {"Shopee", "Lazada"} & set(row["platforms"]):
        return "regional_platform_event"
    if row["platforms"]:
        return "single_country_platform_event"
    return "season_or_multi_shop_event"


def finalize(row, countries, ledger, as_of, related=(), unresolved=()):
    """Attach a status with its evidence. Every country in the row must share the evidence."""
    proofs = [evidence_for(row, c, ledger) for c in countries]
    starts = [evidence_for(row, c, ledger, "START_ONLY") for c in countries]
    proof = proofs[0] if all(proofs) else None
    start_proof = starts[0] if all(starts) else None
    press = press_mentions(row, ledger)
    status = state(row, proof, start_proof, press, as_of)
    if unresolved and not proof:
        status = "CONFLICT_UNRESOLVED"
    evidence = proof or start_proof
    confirmed = status in {"OFFICIAL_RANGE_PAST", "OFFICIAL_RANGE_UPCOMING"}
    return {
        **row,
        "countries": list(countries),
        "event_id": stable_id(
            list(countries), row["platforms"], row["event_key"], row["year"], row["start"]
        ),
        "state": status,
        "scope_class": scope_class(row),
        "official_date_verified": confirmed,
        "official_source_url": evidence["url"] if evidence else None,
        "official_evidence_scope": evidence.get("scope", "FULL_RANGE") if evidence else None,
        "press_mention_urls": press,
        "date_rule_check": rule_check(row)
        if status == "RECURRING_RULE_NOT_OFFICIAL"
        else "NOT_APPLICABLE",
        "country_participation_verified": bool(evidence),
        "checked_at": evidence["checked_at"][:10] if evidence else None,
        "display_as_confirmed": confirmed,
        "ui_status_candidate": UI_STATUS.get(status, "not_displayable_until_reviewed"),
        "related_observation_ids": sorted({r["observation_id"] for r in related}),
        "conflicting_ranges": [
            {"start": w["start"], "end": w["end"], "observation_id": w["observation_id"]}
            for w in unresolved
        ],
    }


def observation(source, line, year, raw, is_wide, countries):
    if is_wide:
        start, end, parse_status = wide_dates(raw[f"{year}년"], year)
    else:
        start, end = (str(date.fromisoformat(raw[k])) for k in ("start", "end"))
        parse_status = "PARSED"
    if end and start and end < start:
        raise ValueError("reversed dates")
    name = raw["행사"] if is_wide else raw["event"]
    return {
        "observation_id": stable_id(source["source_id"], line, year),
        "event_name": name.strip(),
        "event_key": event_key(name, raw.get("category")),
        "year": year,
        "countries": countries,
        "country_scope": "explicit_single_country"
        if len(countries) == 1
        else "explicit_multi_country",
        "platforms": platform_set(raw["쇼핑몰"] if is_wide else raw["platform"]),
        "start": start,
        "end": end,
        "parse_status": parse_status,
        "event_category": raw.get("category"),
        "source_claim": raw.get("날짜 확인 상태", raw.get("tier", "")),
        "source_institution": raw.get("source", ""),
        "source_urls": urls(raw["출처"] if is_wide else raw["source_url"]),
        "prep_hint": raw.get("준비 안내", raw.get("prep_hint")) or None,
        "checked_at": None,
        "collected_at": None,
        "product_type": None,
        "source_id": source["source_id"],
        "source_row": line,
        "source_version": "wide" if is_wide else "long",
    }


def read_observations(run, paths, stats):
    """One observation per CSV row and year. The wide file has one date column per year."""
    observations, source_counts, headers = [], {}, {}
    for path in paths:
        source = next(s for s in run.inventory if s["path"] == str(path))
        table = matrix(path)
        header = headers[path.name] = table[0]
        source_counts[path.name] = len(table) - 1
        header_years = [int(h[:4]) for h in header if re.fullmatch(r"\d{4}년", h)]
        is_wide = bool(header_years) and "나라" in header
        for line, raw in enumerate(records(path), 2):
            years = header_years if is_wide else [int(raw["start"][:4])]
            named = re.split(r"[·;,]", raw["나라"]) if is_wide else [raw["iso3"]]
            countries = sorted({country(c) for c in named if country(c)})
            for year in years:
                stats["input"] += 1
                reason = None if countries else "country_out_of_scope"
                try:
                    if countries:
                        row = observation(source, line, year, raw, is_wide, countries)
                        observations.append(row)
                except (ValueError, KeyError):
                    reason = "invalid_date_or_structure"
                if reason:
                    stats["review" if countries else "excluded"] += 1
                    run.reject("marketing_calendar", source["source_id"], line, reason)
    return observations, source_counts, headers


def compare_versions(observations, ledger, as_of):
    """Match the two files per country, platform, event and year, never row by row."""
    wide = [r for r in observations if r["source_version"] == "wide"]
    long = [r for r in observations if r["source_version"] == "long"]
    wide_index = defaultdict(list)
    for r in wide:
        for c in r["countries"]:
            for platform in r["platforms"] or ["ALL_CHANNELS"]:
                wide_index[(c, platform, r["event_key"], r["year"])].append(r)
    comparisons, candidates, covered_wide = [], [], set()
    summary = Counter()
    for row in long:
        c = row["countries"][0]
        comparable = []
        for platform in row["platforms"] or ["ALL_CHANNELS"]:
            comparable.extend(wide_index.get((c, platform, row["event_key"], row["year"]), []))
        # Multi-platform rules keep their original platform set, not three invented events.
        comparable = list({r["observation_id"]: r for r in comparable}.values())
        differing = [w for w in comparable if (w["start"], w["end"]) != (row["start"], row["end"])]
        same = [w for w in comparable if w not in differing]
        unresolved = [w for w in differing if w["start"] is not None]
        event = finalize(row, [c], ledger, as_of, comparable, unresolved)
        proof = event["official_date_verified"]
        if comparable:
            summary["long_observations_matching_event_identity"] += 1
            summary["date_equal"] += bool(same)
            summary["date_changed"] += bool(unresolved)
            summary["date_missing_in_wide"] += any(w["start"] is None for w in differing)
            summary["url_added_on_long"] += any(
                set(row["source_urls"]) - set(w["source_urls"]) for w in comparable
            )
            for w in comparable:
                covered_wide.add((w["observation_id"], c))
                comparisons.append(
                    {
                        "wide_observation_id": w["observation_id"],
                        "long_observation_id": row["observation_id"],
                        "country": c,
                        "platforms": row["platforms"],
                        "dates_equal": w in same,
                        "wide_start": w["start"],
                        "wide_end": w["end"],
                        "long_start": row["start"],
                        "long_end": row["end"],
                        "long_new_urls": sorted(set(row["source_urls"]) - set(w["source_urls"])),
                        "decision": "verified_official_range"
                        if proof
                        else "conflict_held"
                        if unresolved
                        else "same_or_missing",
                    }
                )
        else:
            summary["long_only_observations"] += 1
        candidates.append(event)
    for row in wide:
        remaining = [c for c in row["countries"] if (row["observation_id"], c) not in covered_wide]
        if not remaining:
            continue
        summary["wide_only_scope_observations"] += 1
        # Never let one verified country lend its evidence to the others in the same row.
        split = defaultdict(list)
        for c in remaining:
            full, first = (evidence_for(row, c, ledger, s) for s in ("FULL_RANGE", "START_ONLY"))
            split["full" if full else "start" if first else "none"].append(c)
        for part in split.values():
            candidates.append(finalize(row, part, ledger, as_of))
    return candidates, comparisons, summary


def merge_events(candidates):
    groups = defaultdict(list)
    for row in candidates:
        signature = (
            tuple(row["countries"]),
            tuple(row["platforms"]),
            row["event_key"],
            row["year"],
            row["start"],
            row["end"],
        )
        groups[signature].append(row)
    events = []
    for group in groups.values():
        # Same identity/range must also agree on all semantics to count as an exact duplicate.
        unique = {}
        for row in group:
            fingerprint = stable_id(
                {
                    k: v
                    for k, v in row.items()
                    if k not in {"source_id", "source_row", "observation_id", "event_id"}
                }
            )
            unique.setdefault(fingerprint, row)
        events.extend(unique.values())
    return events


def occurrences(events, ledger, as_of):
    """One row per country and platform. An official date counts only for its own platform."""
    rows, numbers = [], Counter()
    for event in events:
        for c in event["countries"]:
            for platform in event["platforms"] or [ALL_CHANNELS]:
                row = event
                if len(event["platforms"]) > 1 and event["official_source_url"]:
                    row = finalize({**event, "platforms": [platform]}, [c], ledger, as_of)
                rows.append(
                    {
                        "event_key": row["event_key"],
                        "event_name": row["event_name"],
                        "country": c,
                        "platform": platform,
                        "year": row["year"],
                        "event_category": row["event_category"],
                        "start": row["start"],
                        "end": row["end"],
                        "state": row["state"],
                        "ui_status_candidate": row["ui_status_candidate"],
                        "official_source_url": row["official_source_url"],
                        "source_urls": row["source_urls"],
                        "checked_at": row["checked_at"],
                        "prep_hint": row["prep_hint"],
                        "event_id": event["event_id"],
                        "source_id": row["source_id"],
                        "source_row": row["source_row"],
                    }
                )
    # One holiday name can fall on several days of a year, so the day order is part of the key.
    rows.sort(key=lambda r: (r["start"] or "9999", r["end"] or "9999", r["event_id"]))
    for row in rows:
        key = tuple(row[k] for k in OCCURRENCE_KEY[:-1])
        numbers[key] += 1
        row["occurrence_no"] = numbers[key]
    return rows


def source_registry(observations, ledger):
    all_urls = sorted({url for row in observations for url in row["source_urls"]})
    access = {r["url"]: r for r in ledger.get("access_checks", [])}
    return [
        {
            "url": u,
            "source_tier": access.get(u, {}).get("source_tier", "NOT_CLASSIFIED"),
            "access_status": access.get(u, {}).get("status", "NOT_VERIFIED"),
            "event_date_bindings": sum(b["url"] == u for b in ledger.get("bindings", [])),
        }
        for u in all_urls
    ]


def process(run, paths, evidence_path=None):
    stats = counts()
    ledger = json_data(evidence_path) if evidence_path else {"bindings": [], "access_checks": []}
    observations, source_counts, headers = read_observations(run, paths, stats)
    # The evidence date, not the wall clock, decides past/upcoming so reruns stay identical.
    as_of = ledger.get("as_of") or run.started[:10]
    candidates, comparisons, summary = compare_versions(observations, ledger, as_of)
    events = merge_events(candidates)
    # Accounting refers to normalized input observations; canonical rows are a derived projection.
    stats["clean"] = len(observations)
    stats["aggregate"] = len(events)
    run.table(
        "calendar_source_observations",
        observations,
        keys=["observation_id"],
        notes="Two versions kept separately; products are not replicated",
    )
    run.table(
        "marketing_calendar_events",
        events,
        keys=["event_id"],
        notes="Only display_as_confirmed=true may be presented as official; other states explicit",
    )
    run.table(
        "marketing_event_occurrences",
        occurrences(events, ledger, as_of),
        keys=OCCURRENCE_KEY,
        notes="The same events, one row per country and platform; nothing is added",
    )
    run.table(
        "calendar_version_comparison",
        comparisons,
        keys=["wide_observation_id", "long_observation_id", "country"],
        notes="Country expansion here is comparison only, not new event generation",
    )
    registry = source_registry(observations, ledger)
    run.table(
        "calendar_source_verification",
        registry,
        keys=["url"],
        notes="Unchecked and third-party URLs are not official confirmation",
    )
    run.evidence["marketing_calendar"] = {
        "input_csv_rows": source_counts,
        "input_headers": headers,
        "comparison_summary": dict(summary),
        "state_counts": dict(Counter(r["state"] for r in events)),
        "official_event_observations": sum(r["official_date_verified"] for r in events),
        "state_counts_by_year": {
            str(y): dict(Counter(r["state"] for r in events if r["year"] == y))
            for y in sorted({r["year"] for r in events})
        },
        "date_rule_checks": dict(Counter(r["date_rule_check"] for r in events)),
        "as_of": as_of,
        "raw_tier_is_not_verified": True,
        "different_definitions": "wide mall/year table vs expanded holidays and season rules",
        "url_count": len(registry),
        "unverified_url_count": sum(r["access_status"] == "NOT_VERIFIED" for r in registry),
    }
    json_write(run.output / "calendar_evidence_ledger.json", ledger)
    run.finish_dataset(
        "marketing_calendar",
        stats,
        "WARNING",
        "Structural staging and explicit status; only externally verified bindings confirmed",
    )
