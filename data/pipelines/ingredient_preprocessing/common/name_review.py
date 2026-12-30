"""이름 검수의 정규화와 입력 변경 감지. 염·이성질체·위치 번호는 지우지 않는다."""

import hashlib
import json
import re
import unicodedata


def normalize_name(value):
    value = unicodedata.normalize("NFKC", value)
    value = value.translate(
        str.maketrans({"’": "'", "′": "'", "‐": "-", "‑": "-", "–": "-", "−": "-", "―": "-"})
    )
    return re.sub(r"\s", "", value).casefold()


def master_fingerprint(master, aliases):
    data = {
        "id": master["ingredient_id"],
        "name_en": normalize_name(master["name_en"]),
        "cas": sorted(re.findall(r"\d{2,7}-\d{2}-\d", master["cas_no"])),
        "aliases_en": sorted(
            {normalize_name(row["alias"]) for row in aliases if row["lang"] == "en"}
        ),
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def evaluate(master, aliases, evidence):
    names = {normalize_name(master["name_en"])}
    names.update(normalize_name(row["alias"]) for row in aliases if row["lang"] == "en")
    name_check = (
        "MATCH" if normalize_name(evidence["reference_name_en"]) in names else "NO_EXACT_ALIAS"
    )
    current = set(re.findall(r"\d{2,7}-\d{2}-\d", master["cas_no"]))
    reference = set(re.findall(r"\d{2,7}-\d{2}-\d", evidence["reference_cas"]))
    if not current:
        cas_check = "MASTER_CAS_MISSING"
    elif not reference:
        cas_check = "NOT_INDEPENDENTLY_CHECKED"
    elif evidence["identity_scope"] != "individual":
        cas_check = "FAMILY_REFERENCE_ONLY"
    else:
        cas_check = "MATCH" if current == reference else "CONFLICT"
    if master_fingerprint(master, aliases) != evidence["expected_master_fingerprint"]:
        result = "STALE_MASTER"
    elif name_check != "MATCH":
        result = "NAME_REVIEW_REQUIRED"
    elif cas_check == "CONFLICT":
        result = "CAS_CONFLICT"
    elif evidence["identity_scope"] != "individual":
        result = "SCOPE_REVIEW_REQUIRED"
    else:
        result = "NAME_CONFIRMED"
    return name_check, cas_check, result
