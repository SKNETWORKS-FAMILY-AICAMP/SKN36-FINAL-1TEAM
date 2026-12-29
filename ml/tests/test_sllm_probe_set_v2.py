"""probe-v0.2 테스트. 실제 근거 대신 가짜 소형 jsonl을 쓴다(실제 문장은 저장소에 넣지 않는다)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from sllm import probe_set as p1
from sllm import probe_set_v2 as p
from sllm import train_data as td
from sllm import train_data_v2 as v2
from sllm.schema import UNDERSTAND


def _fake_consult(k: int, behavior: str) -> dict:
    iid, name = f"FK{k:04d}", f"가짜원료{k:02d}"
    paper_id = f"FAKEP{k:04d}"
    facts = [
        {"fact_id": f"ingredient:{iid}", "kind": "ingredient_profile", "value": name,
         "source_ids": ["1"]},
        {"fact_id": f"paper:{iid}:{paper_id}:aa{k:02d}", "kind": "literature",
         "value": f"{name}(FAKE INGREDIENT {k}) 관련 논문: A fake cream with {k}% extract "
                  "improved hydration by 12% after 4 weeks.",
         "source_ids": [paper_id]},
    ]  # fmt: skip
    return {
        "id": f"real-v0.1-valid-{k:05d}",
        "task": "ingredient_consult",
        "behavior": behavior,
        "meta": {
            "question": f"{name}에 대해 가짜 근거 위주로 설명해 줘.",
            "facts": {"items": facts},
            "ingredient_ids": [iid],
            "question_ingredient": iid,
            "expected": {"status": "ok"},
            "evidence": [{"fact_id": facts[1]["fact_id"], "paper": {"paper_id": paper_id}}],
        },
    }


def _write_inputs(root: Path, r3_extra: list[str] = ()) -> tuple[Path, Path, Path]:
    real = root / "real"
    real.mkdir()
    recs = [_fake_consult(k, "consult_ok") for k in range(1, 31)]
    recs += [_fake_consult(k, "consult_distractor") for k in range(31, 33)]
    recs += [_fake_consult(k, "consult_insufficient") for k in range(33, 35)]
    (real / "valid.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8"
    )
    exposure = root / "exposure.json"
    exposure.write_text(
        json.dumps({"item_ids": [r["id"] for r in recs[:10]], "ingredient_ids": [],
                    "paper_ids": []}), encoding="utf-8",
    )  # fmt: skip
    r3 = root / "r3"
    r3.mkdir()
    questions = ["가짜 학습 질문이에요.", *r3_extra]
    for split in ("train", "test"):
        rows = [{"meta": {"question": q}} for q in (questions if split == "train" else ["테스트"])]
        (r3 / f"{split}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
    return real, exposure, r3


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    real, exposure, r3 = _write_inputs(tmp_path_factory.mktemp("in"))
    records, stats = p.build(real, exposure, r3, pinned=None)
    return records, stats


def _src(records, source):
    return [r for r in records if r["meta"]["probe"]["source"] == source]


def test_composition_matches_request(built):
    records, _ = built
    got = Counter(
        (r["task"], r["meta"]["probe"]["source"], r["meta"]["probe"]["category"]) for r in records
    )
    assert dict(got) == p.EXPECTED_CATEGORIES
    assert len(records) == 60
    assert set(Counter(r["task"] for r in records).values()) == {15}
    assert all([m["role"] for m in r["messages"]] == ["system", "user"] for r in records)


def test_required_types_present(built):
    records, _ = built
    behaviors = Counter(r["behavior"] for r in records)
    assert behaviors["consult_conflict"] == 2
    assert behaviors["note_experiment_c"] == 1
    assert behaviors[p.NO_FACTS] == 1
    assert behaviors["uq_out_of_scope"] == 3
    assert behaviors["uq_other"] == 2


def test_synthetic_references_pass_training_checks(built):
    records, _ = built
    for r in _src(records, "synthetic"):
        answer = {"role": "assistant", "content": r["meta"]["reference_answer"]}
        full = {**r, "messages": [*r["messages"], answer]}
        assert p._synth_problems(full) == [], r["id"]
        if r["task"] != UNDERSTAND:
            assert v2.answer_mode(full) == r["meta"]["probe"]["category"], r["id"]


def test_no_facts_item_is_raw_diagnostic(built):
    records, _ = built
    (r,) = [r for r in records if r["behavior"] == p.NO_FACTS]
    assert r["meta"]["facts"]["items"] == []
    probe = r["meta"]["probe"]
    assert probe["model_invoked"] is False
    assert probe["service_path"] == "code_insufficient"
    assert probe["diagnostic"] == "raw_diagnostic"
    assert probe["in_pass_rate"] is False
    assert r["meta"]["reference_answer"].startswith("[근거 부족]")


def test_real_items_have_no_gold_and_split_synthetic_ids(built):
    records, _ = built
    real = _src(records, "real")
    assert len(real) == 15
    assert all(r["gold"] is None and r["meta"]["reference_answer"] is None for r in real)
    kinds = Counter(r["meta"]["probe"]["real_kind"] for r in real)
    assert kinds == {p.REAL_KIND["consult"]: 5, p.REAL_KIND["synthetic"]: 6,
                     p.REAL_KIND["paper_only"]: 4}  # fmt: skip
    for r in real:
        items = r["meta"]["facts"]["items"]
        synth = [f for f in items if f["fact_id"].startswith("synthetic:")]
        assert all(f["source_ids"] == p.SYNTH_SOURCE for f in synth)
        assert bool(synth) == r["meta"]["probe"]["verdict_synthetic"]
        assert not any(f["kind"] == "literature" for f in synth)
    ids = [i for r in real for i in r["meta"]["ingredient_ids"]]
    assert len(ids) == len(set(ids)), "실제 성분이 문항끼리 겹치면 안 된다"


def test_real_exposure_flag(built):
    records, _ = built
    seen = {r["id"]: r["meta"]["probe"]["seen_in_base_real"] for r in _src(records, "real")}
    assert any(seen.values()) and not all(seen.values())


def test_reserved_lists_real_ids(built):
    records, _ = built
    res = p.reserved(records)
    real = _src(records, "real")
    assert set(res["ingredient_ids"]) == {i for r in real for i in r["meta"]["ingredient_ids"]}
    assert res["paper_ids"] and all(x.startswith("FAKEP") for x in res["paper_ids"])


def test_overlap_stats_zero(built):
    _, stats = built
    assert p.overlap_problems(stats) == []
    assert stats["synthetic_template_match"] == 0


def test_overlap_catches_copied_question(tmp_path, built):
    records, _ = built
    copied = next(r for r in records if r["behavior"] == "consult_ok")["meta"]["question"]
    real, exposure, r3 = _write_inputs(tmp_path, [copied])
    with pytest.raises(ValueError, match="exact_train"):
        p.build(real, exposure, r3, pinned=None)


def test_overlap_catches_same_frame_other_name(tmp_path, built):
    records, _ = built
    r = next(r for r in records if r["behavior"] == "consult_ok")
    name = next(i.name for i in p.INGREDIENTS if i.name in r["meta"]["question"])
    other = td.ingredient_pool()[0].name
    real, exposure, r3 = _write_inputs(tmp_path, [r["meta"]["question"].replace(name, other)])
    with pytest.raises(ValueError, match="normalized_exact_train"):
        p.build(real, exposure, r3, pinned=None)


def test_r3_pin_mismatch_stops(tmp_path):
    _, _, r3 = _write_inputs(tmp_path)
    with pytest.raises(ValueError, match="고정한 r3"):
        p.load_r3(r3)


def test_probe_ingredients_are_new():
    old = {i.name for i in td.ingredient_pool()} | {i.ingredient_id for i in td.ingredient_pool()}
    old |= v2.leak_tokens() | {n for n, _i, _x in p1.ING.values()}
    for ing in p.INGREDIENTS:
        assert ing.name not in old and ing.ingredient_id not in old
    assert len({i.name for i in p.INGREDIENTS}) == len(p.INGREDIENTS)


def test_real_names_josa():
    assert p.real_names("A", "베타인(보습)")["A_과"] == "베타인(보습)과"
    assert p.real_names("A", "세리신")["A_랑"] == "세리신이랑"


# --- 실제 근거 채점 함수 -------------------------------------------------------------

FACTS = {
    "items": [
        {"fact_id": "paper:X:1", "kind": "literature",
         "value": "가짜원료(FAKE ONE) 관련 논문: The cream with 2% extract improved hydration "
                  "by 15% after 4 weeks.", "source_ids": ["P1"]},
        {"fact_id": "paper:Y:2", "kind": "literature",
         "value": "다른원료(FAKE TWO) 관련 논문: Redness fell by 30% after 8 weeks.",
         "source_ids": ["P2"]},
    ]
}  # fmt: skip
RECORD = {"id": "probe-test", "meta": {"facts": FACTS}}


def test_score_real_clean_answer():
    s = p.score_real(RECORD, "가짜원료 2% 크림을 4주 썼을 때 보습이 15% 좋아졌어요 [paper:X:1].")
    assert s["format_error"] is None and s["korean_ok"]
    assert s["number_mismatches"] == [] and s["english_copy_warn"] == 0


def test_score_real_unknown_citation():
    s = p.score_real(RECORD, "보습이 좋아졌어요 [paper:Z:9].")
    assert s["unknown_citation"] and s["format_error"] == "unknown_citation"


def test_score_real_english_answer_not_korean():
    s = p.score_real(RECORD, "The cream with 2% extract improved hydration [paper:X:1].")
    assert not s["korean_ok"]
    assert s["english_copy_warn"] >= 1  # 숫자로 끊긴 구간은 따로 센다


def test_score_real_number_from_other_study():
    s = p.score_real(RECORD, "가짜원료 크림을 8주 썼을 때 보습이 30% 좋아졌어요 [paper:X:1].")
    values = {m["value"] for m in s["number_mismatches"]}
    assert values == {"8", "30"}
    assert all(m["cited"] for m in s["number_mismatches"])


def test_summarize_real_counts():
    scores = [
        p.score_real(RECORD, "보습이 15% 좋아졌어요 [paper:X:1]."),
        p.score_real(RECORD, "Redness fell by 30% [paper:Q:1]."),
    ]
    summary = p.summarize_real(scores)
    assert summary["items"] == 2 and summary["unknown_citation"] == 1


def test_write_refuses_existing(tmp_path, built):
    records, stats = built
    out = tmp_path / "probe"
    real, exposure, r3 = _write_inputs(tmp_path)
    inputs = {"exposure.json": exposure}
    manifest = p.write(records, stats, out, inputs)
    assert manifest["counts"]["total"] == 60
    assert {x.name for x in out.iterdir()} == {"probe.jsonl", "reserved.json", "report.md",
                                               "manifest.json"}  # fmt: skip
    with pytest.raises(FileExistsError):
        p.write(records, stats, out, inputs)
