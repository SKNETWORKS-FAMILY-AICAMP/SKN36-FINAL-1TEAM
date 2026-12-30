# ruff: noqa: E501  (긴 한국어 검수 사유)
"""멕시코 후보를 DOF 원문·공식 이중 언어 표·PubChem 동의어와 대조한다.

EU 표는 명칭 대조용이며 멕시코의 허용·농도 조건을 바꾸지 않는다.
PubChem의 기탁 동의어는 보조 근거이고 승인·CAS 보정의 근거로 자동 사용하지 않는다.
"""

import collections
import contextlib
import io
import json
import re

from ..common.artifacts import artifact_path
from ..common.bilingual_ingredients import document_version, key, load
from ..common.files import read_csv, write_csv
from ..common.normalization import CAS
from ..common.paths import latest_delivery
from ..common.source_checks import verified_assets
from . import regulation_gb_mx as mx
from .erd_review import GROUP, fingerprint
from .mx_source_evidence import records


def classify(row, master_cas, eu_support, pubchem_support):
    if not row["candidate_id"]:
        return "NO_CANDIDATE"
    if row["substance_name"] == "Aceite de antraceno" and "120-12-7" in master_cas:
        return "CROSS_SOURCE_CAS_CONFLICT"
    if (
        GROUP.search(row["substance_name"])
        or row["note"]
        or re.search(r"\s+(?:o|y)\s+", row["substance_name"], re.I)
    ):
        return "GROUP_SCOPE_REQUIRED"
    supports = eu_support + pubchem_support
    if len(master_cas) == 1 and any(set(s["cas"]) == master_cas for s in eu_support):
        return "BILINGUAL_NAME_CAS_SUPPORTED"
    if len(master_cas) == 1 and any(master_cas == set(s["cas"]) for s in pubchem_support):
        return "PUBCHEM_SYNONYM_CAS_SUPPORTED"
    if not master_cas and supports:
        return "NAME_SUPPORTED_MASTER_CAS_MISSING"
    if supports:
        return "CAS_SCOPE_REVIEW_REQUIRED"
    return "IDENTITY_UNRESOLVED"


def main(*, check=False):
    assets = verified_assets(
        "mx_ad_review_sources",
        {
            "publications.europa.eu",
            "eur-lex.europa.eu",
            "www.npra.gov.my",
            "asean.org",
            "www.asa.org.uk",
            "www.pref.osaka.lg.jp",
            "www.mhlw.go.jp",
            "www.gob.mx",
            "cosmetic.fda.moph.go.th",
            "www.ftc.gov",
            "congbaocdn.chinhphu.vn",
            "standar-otskk.pom.go.id",
            "jdih.pom.go.id",
            "dof.gob.mx",
            "www.dof.gob.mx",
        },
    )
    pubchem = verified_assets("mx_pubchem_sources", {"pubchem.ncbi.nlm.nih.gov"})
    dof_copies = {row["original_file"]: row for row in assets.values() if row.get("group") == "dof"}
    if not {"EU_1223_ES.xhtml", "EU_1223_EN.xhtml"} <= assets.keys():
        print("EU 스페인어·영어 대조 원문이 없어 멕시코 원문 검수를 생략함")
        return
    spanish_version = document_version(assets["EU_1223_ES.xhtml"]["path"], "ES")
    english_version = document_version(assets["EU_1223_EN.xhtml"]["path"], "EN")
    es, en = load(assets["EU_1223_ES.xhtml"]["path"]), load(assets["EU_1223_EN.xhtml"]["path"])
    index = collections.defaultdict(set)
    for reference, row in es.items():
        for value in row["chemical"] + row["inci"]:
            index[key(value)].add(reference)
    folder = latest_delivery()
    master = {row["ingredient_id"]: row for row in read_csv(folder / "ingredient.csv")}
    aliases = collections.defaultdict(set)
    for row in read_csv(folder / "ingredient_alias.csv"):
        if row["lang"] == "en" and row["source_id"] == "KCIA_DICT":
            aliases[row["ingredient_id"]].add(key(row["alias"]))
    with contextlib.redirect_stdout(io.StringIO()):
        canonical, _ = mx.mexico(lambda names: ("", "unmatched"))
    dof = collections.defaultdict(list)
    for row in canonical:
        dof[row[9], row[2]].append(row)
    source_rows = records()
    results, evidence = [], []
    for row in read_csv(artifact_path("mx_match_candidates.csv")):
        identity = fingerprint(row)
        current = dof.get((row["reference"], row["substance_name"]), [])
        number = re.match(r"MX (\w+) #([^(]+)", row["reference"])
        original_rows = (
            source_rows.get((current[0][13], number[1], mx.clean(number[2])), [])
            if current and number
            else []
        )
        name_verified = any(
            key(item["declared_name"]) == key(row["substance_name"]) for item in original_rows
        )
        terms = {row["substance_name"]}
        if name_verified:
            terms.update(
                value
                for item in original_rows
                for value in item["chemical_blocks"]
                if len(key(value)) >= 4
            )
        target = master.get(row["candidate_id"], {})
        target_cas = set(CAS.findall(target.get("cas_no", "")))
        target_names = aliases[row["candidate_id"]] | {key(target.get("name_en", ""))}
        eu_support, pubchem_support = [], []
        refs = {reference for term in terms for reference in index.get(key(term), set())}
        for reference in sorted(refs):
            spanish, english = es[reference], en.get(reference)
            if not english or spanish["cas"] != english["cas"]:
                continue
            english_names = english["inci"] + english["chemical"]
            name_agrees = any(key(value) in target_names for value in english_names)
            matched = sorted(
                term
                for term in terms
                if key(term) in {key(value) for value in spanish["chemical"] + spanish["inci"]}
            )
            support = {"cas": spanish["cas"], "reference": reference, "matched_terms": matched}
            if name_agrees and len(spanish["cas"]) == 1:
                eu_support.append(support)
            evidence.append(
                {
                    "input_sha256": identity,
                    "evidence_type": "EU_BILINGUAL",
                    "reference": f"Annex {reference[0]} #{reference[1]}",
                    "matched_terms": json.dumps(matched, ensure_ascii=False),
                    "cas_reference": "|".join(spanish["cas"]),
                    "english_names": json.dumps(english_names, ensure_ascii=False),
                    "candidate_name_agrees": "Y" if name_agrees else "",
                    "source_file": assets["EU_1223_ES.xhtml"]["source_file"],
                    "source_sha256": assets["EU_1223_ES.xhtml"]["sha256"],
                    "paired_file": assets["EU_1223_EN.xhtml"]["source_file"],
                    "paired_sha256": assets["EU_1223_EN.xhtml"]["sha256"],
                    "review_status": "auto",
                }
            )
        asset = pubchem.get(row["english_guess"])
        if asset:
            infos = json.loads(asset["path"].read_bytes())["InformationList"]["Information"]
            for info in infos:
                synonyms = set(info.get("Synonym", []))
                syn_keys = {key(value) for value in synonyms}
                matched = sorted(term for term in terms if key(term) in syn_keys)
                if not matched:
                    continue
                cas = sorted(value for value in synonyms if CAS.fullmatch(value))
                name_agrees = bool(target_names & syn_keys)
                if len(infos) == 1 and name_agrees:
                    pubchem_support.append({"cas": cas, "matched_terms": matched})
                evidence.append(
                    {
                        "input_sha256": identity,
                        "evidence_type": "PUBCHEM_SYNONYM",
                        "reference": f"CID {info['CID']}",
                        "matched_terms": json.dumps(matched, ensure_ascii=False),
                        "cas_reference": "|".join(cas),
                        "english_names": row["english_guess"],
                        "candidate_name_agrees": "Y" if name_agrees else "",
                        "source_file": asset["source_file"],
                        "source_sha256": asset["sha256"],
                        "paired_file": "",
                        "paired_sha256": "",
                        "review_status": "auto",
                    }
                )
        result = (
            classify(row, target_cas, eu_support, pubchem_support)
            if name_verified
            else "DOF_SOURCE_NOT_VERIFIED"
        )
        if not current:
            result = "STALE_CANDIDATE"
        results.append(
            {
                **row,
                "input_sha256": identity,
                "master_sha256": fingerprint(target) if target else "",
                "source_check_result": result,
                "dof_name_verified": "Y" if name_verified else "",
                "dof_source_file": current[0][13] if current else "",
                "dof_source_sha256": original_rows[0]["source_sha256"] if original_rows else "",
                "dof_current_copy_identical": "Y"
                if current
                and original_rows
                and dof_copies.get(current[0][13], {}).get("sha256")
                == original_rows[0]["source_sha256"]
                else "N",
                "dof_item_rows": json.dumps(
                    [
                        {key: item[key] for key in ("item_index", "row_index", "cells")}
                        for item in original_rows
                    ],
                    ensure_ascii=False,
                ),
                "dof_conditions": json.dumps(
                    [{"max_concentration": item[6], "conditions": item[8]} for item in current],
                    ensure_ascii=False,
                ),
                "eu_spanish_version": spanish_version,
                "eu_english_version": english_version,
                "eu_support_rows": len(eu_support),
                "pubchem_support_rows": len(pubchem_support),
                "reuse_as_mx_regulation": "N",
                "review_status": "auto",
            }
        )
    print(
        "멕시코 원문 대조:",
        dict(collections.Counter(row["source_check_result"] for row in results)),
    )
    if check:
        return
    for name, rows in [("mx_source_review.csv", results), ("mx_source_evidence.csv", evidence)]:
        if rows:
            write_csv(artifact_path(name), list(rows[0]), [list(row.values()) for row in rows])
