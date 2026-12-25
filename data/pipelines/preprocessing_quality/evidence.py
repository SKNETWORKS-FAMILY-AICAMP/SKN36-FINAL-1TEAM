"""Offline quality transformations; original facts and unresolved states are preserved."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from ._io import (
    BuildContext,
    QualityError,
    file_sha256,
    normalize_text,
    stable_id,
    tag_name,
)


def evidence_gates(ctx: BuildContext, data: dict) -> None:
    output = []
    excluded = []
    candidates = []
    references = []
    counter_evidence = []
    for e in data["neo"]:
        r = dict(e)
        rank = e["evidence_rank"]
        reason = e["exclude_reason"]
        if e["review_status"] == "오탐 제외" or rank == "9":
            gate = "excluded_from_default_retrieval"
            why = reason or "기존 rank9/오탐 제외"
        elif e["evidence_type"] == "efficacy" and rank in ("1", "2", "3", "4") and (not reason):
            gate = "context_candidate_human_review_pending"
            why = "기존 근거 순위 보존; 직접성/연구조건/검수 상태 함께 전달"
        elif reason or e["relation"] in ("본문 아님", "이름 확인 필요", "논문 제목"):
            gate = "excluded_from_default_retrieval"
            why = reason or e["relation"]
        else:
            gate = "reference_only_context_required"
            why = "효능 추천 후보가 아님; 농도·수치·조합의 적용 조건 확인 필요"
        r.update(
            retrieval_gate=gate,
            gate_reason=why,
            human_review_complete=False,
            automatic_grade_update=False,
        )
        output.append(r)
        if reason == "효과 없음·나빠짐":
            counter_evidence.append(
                {
                    **r,
                    "review_role": "반대 결과; 삭제/무시하지 않음",
                    "must_consider_after_scope_match": True,
                    "scope_check": "동일 물질·효능·사용경로·직접성 대조 후 긍정 근거와 함께 검토",
                }
            )
        (
            excluded
            if gate.startswith("excluded")
            else candidates
            if gate.startswith("context")
            else references
        ).append(r)
    ctx.write_csv("02_기존근거/evidence_with_gates.csv", output)
    ctx.write_csv("02_기존근거/retrieval_context_candidates.csv", candidates)
    ctx.write_csv("02_기존근거/reference_values_context_required.csv", references)
    ctx.write_csv("02_기존근거/counter_evidence_review.csv", counter_evidence)
    ctx.write_csv("08_검수대기/evidence_default_exclusions.csv", excluded)
    ctx.counts["evidence_gates"] = {
        "all": len(output),
        "context_candidates": len(candidates),
        "reference_only": len(references),
        "default_exclusions": len(excluded),
        "counter_evidence_preserved_separately": len(counter_evidence),
        "new_efficacy_rows_added": 0,
        "human_review_completed": 0,
    }


def article_blocks(ctx: BuildContext, r: dict) -> tuple[list[dict], list[dict]]:
    pid = r["paper_id"]
    path = ctx.source_file(r["fulltext_file"])
    root = ET.fromstring(path.read_bytes())
    source_digest = file_sha256(path)
    blocks = []
    removed = []

    def add(kind, text, loc, section="", part="body", table_group=""):
        if kind == "table":
            text = "\n".join(
                "\t".join(normalize_text(c) for c in line.split("\t"))
                for line in text.splitlines()
                if line.strip()
            )
        else:
            text = normalize_text(text)
        if not text:
            return
        blocks.append(
            {
                "block_id": stable_id("BLK-", pid, loc),
                "paper_id": pid,
                "block_type": kind,
                "text": text,
                "source_locator": loc,
                "section": section,
                "part": part,
                "table_group_id": table_group,
                "source_file": r["fulltext_file"],
                "source_sha256": source_digest,
                "source_url": r["url"],
                "doi": r["doi"],
                "authors": r["authors"],
                "year": r["year"],
                "license": "CC BY 4.0",
                "license_url": r["license_url"],
                "study_scope": r["study_scope"],
                "disposition": r["disposition"],
                "candidate_ingredient_ids": r["candidate_ingredient_ids"],
                "use_limit": r["review_note"],
                "review_status": "기계 정제·AI 범위검토; 사람 검수 전",
                "production_ready": False,
            }
        )

    if root.find(".//passage") is not None:
        for index, p in enumerate(root.findall(".//passage"), 1):
            info = {e.get("key"): e.text or "" for e in p.findall("infon")}
            typ = info.get("type", "")
            sec = info.get("section_type", "")
            if typ in ("paragraph", "abstract") and sec not in (
                "REF",
                "SUPPL",
                "ACK_FUND",
                "COMP_INT",
                "AUTH_CONT",
                "ABBR",
            ):
                add(
                    "paragraph",
                    p.findtext("text", ""),
                    f"BioC/passage[{index}]/text",
                    sec,
                    "abstract" if typ == "abstract" else "body",
                )
            elif typ == "table":
                add(
                    "table",
                    p.findtext("text", ""),
                    f"BioC/passage[{index}]/text",
                    sec,
                    table_group=info.get("id", info.get("file", "")),
                )
            elif typ in ("table_caption", "table_footnote"):
                add(
                    "table_note",
                    p.findtext("text", ""),
                    f"BioC/passage[{index}]/text",
                    sec,
                    table_group=info.get("id", info.get("file", "")),
                )
            else:
                removed.append(
                    {
                        "paper_id": pid,
                        "locator": f"BioC/passage[{index}]",
                        "reason": "非본문/참고문헌/제목/그림·표설명/메타데이터: " + sec + "/" + typ,
                    }
                )
    else:
        parents = {c: p for p in root.iter() for c in p}

        def ancestors(e):
            result = []
            while e in parents:
                e = parents[e]
                result.append(e)
            return result

        for i, p in enumerate(root.findall(".//front/article-meta/abstract//p"), 1):
            add(
                "paragraph",
                " ".join(p.itertext()),
                f"JATS/front/article-meta/abstract//p[{i}]",
                "Abstract",
                "abstract",
            )
        for i, p in enumerate(root.findall(".//body//p"), 1):
            anc = ancestors(p)
            if any(
                tag_name(a) in ("table-wrap", "fig", "fn", "supplementary-material") for a in anc
            ):
                removed.append(
                    {
                        "paper_id": pid,
                        "locator": f"JATS/body//p[{i}]",
                        "reason": "표·그림·각주·부록 내 단락; 표는 별도 보존",
                    }
                )
                continue
            headings = []
            for a in reversed(anc):
                if tag_name(a) == "sec":
                    h = a.find("title")
                    if h is not None:
                        headings.append(normalize_text(" ".join(h.itertext())))
            section = " > ".join(headings)
            if re.search(
                (
                    "^(?:References|Acknowledg|Author Contributions|Conflict of Interest|"
                    "Funding|Data Availability)"
                ),
                section,
                re.I,
            ):
                removed.append(
                    {
                        "paper_id": pid,
                        "locator": f"JATS/body//p[{i}]",
                        "reason": "본문 뒤 메타데이터 섹션: " + section,
                    }
                )
                continue
            add("paragraph", " ".join(p.itertext()), f"JATS/body//p[{i}]", section)
        for i, t in enumerate(root.findall(".//body//table-wrap"), 1):
            caption = t.find("caption")
            label = t.findtext("label", "")
            table = t.find("table")
            if table is None:
                table = t.find(".//table")
            rows = []
            if table is not None:
                for tr in table.findall(".//tr"):
                    cells = [
                        normalize_text(" ".join(c.itertext()))
                        for c in tr
                        if tag_name(c) in ("td", "th")
                    ]
                    if cells:
                        rows.append(" | ".join(cells))
            foot = t.find("table-wrap-foot")
            footnotes = normalize_text(" ".join(foot.itertext())) if foot is not None else ""
            text = "\n".join(
                [
                    label,
                    normalize_text(" ".join(caption.itertext())) if caption is not None else "",
                    *rows,
                    footnotes,
                ]
            )
            add(
                "table",
                text,
                'JATS/table-wrap[@id="' + t.get("id", "") + '"]'
                if t.get("id")
                else f"JATS/body//table-wrap[{i}]",
                "Table",
                table_group=t.get("id", ""),
            )
    seen = {}
    dedup = []
    for b in blocks:
        key = (b["block_type"], b["text"])
        if key in seen:
            seen[key]["duplicate_source_locators"].append(b["source_locator"])
            removed.append(
                {
                    "paper_id": pid,
                    "locator": b["source_locator"],
                    "reason": "동일 논문·동일 종류의 완전 동일 텍스트",
                }
            )
            continue
        b["duplicate_source_locators"] = []
        seen[key] = b
        dedup.append(b)
    if not any(b["block_type"] == "paragraph" for b in dedup):
        raise QualityError("원문에서 지원되는 본문을 찾지 못했습니다: " + pid)
    return (dedup, removed)


def rag_cleaning(ctx: BuildContext, data: dict) -> None:
    blocks = []
    removals = []
    docs = []
    chunks = []
    for r in data["newpapers"]:
        paperblocks, removed = article_blocks(ctx, r)
        blocks.extend(paperblocks)
        removals.extend(removed)
        if r["disposition"] != "검토 후보":
            continue
        body = [b for b in paperblocks if b["block_type"] == "paragraph"]
        docs.append(
            {
                "document_id": "paper:" + r["paper_id"],
                "paper_id": r["paper_id"],
                "title": r["title"],
                "doi": r["doi"],
                "authors": r["authors"],
                "year": r["year"],
                "block_ids": [b["block_id"] for b in body],
                "table_block_ids": [
                    b["block_id"] for b in paperblocks if b["block_type"] == "table"
                ],
                "table_note_block_ids": [
                    b["block_id"] for b in paperblocks if b["block_type"] == "table_note"
                ],
                "candidate_ingredient_ids": r["candidate_ingredient_ids"].split(";"),
                "study_scope": r["study_scope"],
                "use_limit": r["review_note"],
                "human_review_complete": False,
                "production_ready": False,
                "license": "CC BY 4.0",
                "source_url": r["url"],
            }
        )
        for b in body:
            start = 0
            while start < len(b["text"]):
                end = min(start + ctx.config.chunk_chars, len(b["text"]))
                if end < len(b["text"]):
                    boundary = b["text"].rfind(" ", start + ctx.config.chunk_chars // 2, end)
                    if boundary > start:
                        end = boundary
                if end <= start:
                    raise ValueError("chunk did not advance")
                chunks.append(
                    {
                        "chunk_id": stable_id("PREVIEW-", b["block_id"], start, end),
                        "paper_id": b["paper_id"],
                        "block_id": b["block_id"],
                        "text": b["text"][start:end],
                        "char_start": start,
                        "char_end": end,
                        "source_locator": b["source_locator"],
                        "source_file": b["source_file"],
                        "source_sha256": b["source_sha256"],
                        "source_url": b["source_url"],
                        "section": b["section"],
                        "study_scope": b["study_scope"],
                        "candidate_ingredient_ids": b["candidate_ingredient_ids"].split(";"),
                        "use_limit": b["use_limit"],
                        "license": b["license"],
                        "license_url": b["license_url"],
                        "authors": b["authors"],
                        "doi": b["doi"],
                        "config_version": ctx.config.version + "-char-preview",
                        "retrieval_evaluated": False,
                        "human_review_complete": False,
                        "production_ready": False,
                    }
                )
                if end == len(b["text"]):
                    break
                start = max(start + 1, end - ctx.config.overlap_chars)
    ctx.write_jsonl("06_문헌정제/clean_blocks.jsonl", blocks)
    ctx.write_jsonl("06_문헌정제/rag_document_candidates.jsonl", docs)
    ctx.write_jsonl("06_문헌정제/chunk_preview_NOT_PRODUCTION.jsonl", chunks)
    ctx.write_csv(
        "06_문헌정제/removed_or_separate_blocks.csv", removals, ["paper_id", "locator", "reason"]
    )
    ctx.write_json(
        "06_문헌정제/chunk_preview_config.json",
        {
            "version": ctx.config.version,
            "unit": "unicode_characters",
            "max_chars": ctx.config.chunk_chars,
            "overlap_chars": ctx.config.overlap_chars,
            "boundary": "paragraph first; whitespace if splitting long paragraph",
            "table_policy": "separate blocks; excluded from chunk preview",
            "source_locator_policy": "original XML passage index or JATS p/table locator",
            "production_ready": False,
            "retrieval_evaluated": False,
            "note": (
                "T-06 설정이 인계되지 않아 미리보기만 생성. "
                "최종 청킹·임베딩·검색평가 완료를 뜻하지 않음."
            ),
        },
    )
    ctx.counts["rag"] = {
        "papers_with_clean_blocks": len({b["paper_id"] for b in blocks}),
        "clean_blocks": len(blocks),
        "paragraph_blocks": sum(b["block_type"] == "paragraph" for b in blocks),
        "table_blocks": sum(b["block_type"] == "table" for b in blocks),
        "table_note_blocks": sum(b["block_type"] == "table_note" for b in blocks),
        "removed_or_duplicate_records": len(removals),
        "document_candidates": len(docs),
        "held_papers_not_in_preview": len(data["newpapers"]) - len(docs),
        "preview_chunks": len(chunks),
        "production_ready": False,
    }


def training_checks(ctx: BuildContext, data: dict) -> None:
    path = ctx.baseline / "4_sLLM학습후보/evidence_candidates.jsonl"
    rows = [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
    papers = {r["paper_id"]: r for r in data["papers"]}
    iids = {r["ingredient_id"] for r in data["ingredients"]}
    folds = defaultdict(set)
    facts = Counter(r["fact"]["fact_id"] for r in rows)
    for r in rows:
        for pid in r["fact"]["source_ids"]:
            folds[pid].add(r["fold"])
    normalized = []
    review = []
    hold = []
    for r in rows:
        errors = []
        if r["ingredient_id"] not in iids:
            errors.append("성분ID 미연결")
        for pid in r["fact"]["source_ids"]:
            if pid not in papers:
                errors.append("논문ID 미연결:" + pid)
            elif papers[pid]["license"] != "CC BY":
                errors.append("기존 논문 라이선스 대조 필요:" + pid)
            if len(folds[pid]) > 1:
                errors.append("동일 논문 여러fold:" + pid)
        if facts[r["fact"]["fact_id"]] > 1:
            errors.append("중복 fact_id")
        if r["service_deferred"]:
            errors.append("서비스 사실 계약 연결 보류")
        state = "보류 사유 확인 필요" if errors else "사람 내용검수 대기"
        normalized.append(
            {
                **r,
                "preprocessing_checks": {
                    "state": state,
                    "flags": errors,
                    "source_fk_valid": not any("미연결" in s for s in errors),
                    "paper_fold_leakage": any("여러fold" in s for s in errors),
                    "human_review_complete": False,
                    "training_ready": False,
                    "automatic_answer_generated": False,
                },
            }
        )
        rr = {
            "fact_id": r["fact"]["fact_id"],
            "ingredient_id": r["ingredient_id"],
            "name": r["name"],
            "effects": ";".join(r["effects"]),
            "fact_text": r["fact"]["value"],
            "paper_ids": ";".join(r["fact"]["source_ids"]),
            "fold": r["fold"],
            "service_deferred": r["service_deferred"],
            "preprocessing_state": state,
            "flags": ";".join(errors),
            "human_verdict": "",
            "human_note": "",
        }
        review.append(rr)
        if errors:
            hold.append(rr)
    ctx.write_jsonl("09_학습검수/existing_candidates_checked_NOT_TRAIN_READY.jsonl", normalized)
    ctx.write_csv("09_학습검수/human_review_queue.csv", review)
    ctx.write_csv(
        "08_검수대기/training_contract_or_integrity_holds.csv",
        hold,
        list(review[0]) if review else None,
    )
    ctx.counts["training"] = {
        "existing_candidates": len(rows),
        "human_review_queue": len(review),
        "contract_or_integrity_holds": len(hold),
        "service_deferred": sum(r["service_deferred"] for r in rows),
        "paper_fold_leakage": sum(len(v) > 1 for v in folds.values()),
        "unique_source_papers": len(folds),
        "duplicate_fact_ids": sum(v > 1 for v in facts.values()),
        "training_ready_rows": 0,
        "new_answers_generated": 0,
    }
