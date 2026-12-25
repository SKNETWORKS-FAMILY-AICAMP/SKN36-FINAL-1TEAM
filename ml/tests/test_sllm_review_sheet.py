"""근거 검수표 v1 테스트. 실제 논문 문장 없이 가짜 소형 데이터로 확인한다."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from sllm import review_sheet as rs

LABEL_COLS = [
    "evidence_type",
    "ingredient_id",
    "effect_code",
    "sentence",
    "in_evidence_csv",
    "evidence_rank",
    "test_subject",
    "test_condition",
    "result_direction",
    "finding_type",
]


def cand(iid, sentence, fold, sid, ev, *, deferred=False, paper="P1", value=None):
    return {
        "ingredient_id": iid,
        "name": f"성분{iid}",
        "fold": fold,
        "service_deferred": deferred,
        "fact": {"fact_id": ev, "value": sentence},
        "service_fact": {
            "fact_id": sid,
            "kind": "literature",
            "value": value or f"{sentence} (2024)",
            "source_ids": [paper],
        },
    }


def label(
    iid, sentence, rank, effect="보습", subject="세포·시험관", condition="", direction="좋음"
):
    return {
        "evidence_type": "efficacy",
        "ingredient_id": iid,
        "effect_code": effect,
        "sentence": sentence,
        "in_evidence_csv": "true",
        "evidence_rank": rank,
        "test_subject": subject,
        "test_condition": condition,
        "result_direction": direction,
        "finding_type": "직접 결과",
    }


def write_csv(path, rows, cols):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)


def make_data(tmp_path, cands, labels, old=()):
    d = tmp_path / "data"
    d.mkdir()
    (d / "evidence_candidates.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cands), encoding="utf-8"
    )
    write_csv(d / "evidence_neo4j.csv", labels, LABEL_COLS)
    ings = [{"ingredient_id": i, "inci_name": f"ALPHA{i}", "aliases": ""} for i in "ABCDEFGH"]
    write_csv(d / "ingredients.csv", ings, ["ingredient_id", "inci_name", "aliases"])
    write_csv(d / "근거문장_검수표.csv", list(old), ["fact_id", "근거로 맞음(O/X)", "메모"])
    return d


S = {k: f"Sentence {k} improved hydration in cells." for k in "abcdefgh"}


def base_data(tmp_path):
    cands = [
        cand("A", S["a"], 1, "paper:A:P1:1", "EV-a"),  # train, rank 1·2
        cand("B", S["b"], 4, "paper:B:P1:1", "EV-b"),  # valid
        cand("C", S["c"], 5, "paper:C:P1:1", "EV-c"),  # test
        cand("D", S["d"], 2, "paper:D:P1:1", "EV-d", deferred=True),  # 뒤로 미룸 → 제외
        cand("E", S["e"], 2, "paper:E:PMC12571181:1", "EV-e", paper="PMC12571181"),  # 버전 미확인
        cand("F", S["f"], 3, "paper:F:P1:1", "EV-f"),  # rank 4만 → 제외
        cand("G", S["g"], 3, "paper:G:P1:1", "EV-g"),  # 2/9 섞임 → 사용, 효능 좁힘
        cand("A", S["a"], 1, "paper:A:P1:1", "EV-a2"),  # 같은 서비스 ID · 같은 내용 → 병합
    ]
    labels = [
        label("A", S["a"], "2"),
        label("B", S["b"], "1", subject="사람"),
        label("C", S["c"], "2"),
        label("D", S["d"], "2"),
        label("E", S["e"], "2"),
        label("F", S["f"], "4"),
        label("G", S["g"], "2", effect="진정"),
        label("G", S["g"], "9", effect="주름"),
    ]
    return make_data(tmp_path, cands, labels, old=[{"fact_id": "EV-a2", "메모": "확인"}])


def test_selection_rules(tmp_path):
    rows, info = rs.build(base_data(tmp_path))
    ids = {r["service_fact_id"] for r in rows}
    assert ids == {"paper:A:P1:1", "paper:B:P1:1", "paper:C:P1:1", "paper:G:P1:1"}
    assert info["merge"]["service_deferred"] == 1
    assert info["merge"]["merged"] == [
        {"service_fact_id": "paper:A:P1:1", "ev_ids": ["EV-a", "EV-a2"]}
    ]
    assert info["dropped"] == {"CC BY 버전 미확인 논문": 1, "rank 1·2 아님": 1}
    g = next(r for r in rows if r["service_fact_id"] == "paper:G:P1:1")
    assert g["효능(rank 1·2)"] == "진정" and g["evidence_rank"] == "2/9"
    assert "rank 섞임" in g["자동 표시"]
    a = next(r for r in rows if r["service_fact_id"] == "paper:A:P1:1")
    assert a["EV ID"] == "EV-a EV-a2" and "메모=확인" in a["기존 검수표"]
    assert info["counts"]["carried_from_old_sheet"] == 1


def test_conflicting_duplicate_stops(tmp_path):
    cands = [
        cand("A", S["a"], 1, "paper:A:P1:1", "EV-a"),
        cand("A", S["a"], 1, "paper:A:P1:1", "EV-a2", value="다른 내용 (2024)"),
    ]
    data = make_data(tmp_path, cands, [label("A", S["a"], "2")])
    with pytest.raises(ValueError, match="내용이 다릅니다"):
        rs.build(data)


def test_unlinked_candidate_stops(tmp_path):
    data = make_data(tmp_path, [cand("A", S["a"], 1, "paper:A:P1:1", "EV-a")], [])
    with pytest.raises(ValueError, match="연결되지 않는"):
        rs.build(data)


def test_review_target_test_valid_all_and_train_flagged(tmp_path):
    rows, _ = rs.build(base_data(tmp_path))
    by = {r["service_fact_id"]: r for r in rows}
    assert by["paper:B:P1:1"]["검수 대상"] == "필수"  # valid
    assert by["paper:C:P1:1"]["검수 대상"] == "필수"  # test
    assert by["paper:G:P1:1"]["검수 대상"] == "필수"  # train + 표시
    assert by["paper:A:P1:1"]["검수 대상"] in {"표본", rs.NOT_TARGET}  # train 미표시
    assert all(r["학습 사용 상태"] == "미검수" for r in rows)  # 비대상도 승인이 아니다
    stages = [rs.STAGES.index(r["검수 단계"]) for r in rows]
    assert stages == sorted(stages)
    assert [r["순번"] for r in rows] == list(range(1, len(rows) + 1))


def test_train_sample_is_fixed_and_sized():
    rows = [{"분할": "train", "자동 표시": [], "service_fact_id": f"id-{i:02d}"} for i in range(30)]
    rows += [{"분할": "train", "자동 표시": ["잘림"], "service_fact_id": "flag"}]
    rs.assign_review(rows, seed=42, rate=0.2)
    first = {r["service_fact_id"] for r in rows if r["검수 대상"] == "표본"}
    assert len(first) == 6 and next(r for r in rows if r["service_fact_id"] == "flag")[
        "검수 대상"
    ] == ("필수")
    rows2 = [{**r, "검수 대상": None} for r in rows][::-1]  # 입력 순서가 달라도 같다
    rs.assign_review(rows2, seed=42, rate=0.2)
    assert {r["service_fact_id"] for r in rows2 if r["검수 대상"] == "표본"} == first


def test_flags():
    used = [
        label("A", "x", "2", subject="화학·이론", condition="여러 성분을 섞은 제품·추출물의 결과")
    ]
    assert rs.flags_of("Treatment improved melasma in patients", used, used) == [
        "의약품 표현",
        "화학·이론 시험",
        "제형·복합",
        "잘림",
    ]
    plain = [label("A", "x", "1", subject="사람")]
    assert rs.flags_of("It improved hydration.", plain, plain) == []
    mixed = [label("A", "x", "2", direction="섞임")]
    assert rs.flags_of("It improved hydration.", mixed, mixed) == ["결과 섞임"]


def test_english_name_visibility(tmp_path):
    cands = [cand("A", "The ALPHAA cream helped.", 1, "s1", "e1")]
    cands += [cand("B", "EAA helped the skin.", 1, "s2", "e2")]
    labels = [label("A", "The ALPHAA cream helped.", "2")]
    labels += [label("B", "EAA helped the skin.", "2")]
    rows, info = rs.build(make_data(tmp_path, cands, labels))
    assert {r["service_fact_id"]: r["영문명 보임"] for r in rows} == {"s1": "예", "s2": "아니오"}
    assert info["counts"]["english_name_missing"] == 1


def test_write_outputs_and_refuses_overwrite(tmp_path, monkeypatch):
    rows, info = rs.build(base_data(tmp_path))
    out = rs.write(tmp_path / "out", rows, info)
    raw = (out / "검수표_v1.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # 엑셀용 BOM
    with (out / "검수표_v1.csv").open(encoding="utf-8-sig", newline="") as file:
        table = list(csv.DictReader(file))
    assert list(table[0]) == rs.COLUMNS and len(table) == len(rows)
    assert all(t[c] == "" for t in table for c in rs.REVIEW_COLUMNS)  # 검수 열은 빈칸
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["rows"] == len(rows) and "사람 검수 전" in manifest["note"]
    assert set(manifest["input_sha256"]) == {"candidates", "labels", "ingredients", "old_sheet"}
    assert (out / "검수_안내.md").read_text(encoding="utf-8").startswith("# 근거 검수 안내")

    class Fixed:
        @staticmethod
        def now(tz=None):
            from datetime import datetime

            return datetime(2026, 12, 25, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(rs, "datetime", Fixed)
    rs.write(tmp_path / "out2", rows, info)
    with pytest.raises(FileExistsError):
        rs.write(tmp_path / "out2", rows, info)


REAL_SHA = {
    "candidates": "df30cb05d92ce2ce61f453ac7266e87219f7be0902f38a15d8a1e097f56fb106",
    "labels": "39367da967aa9e09ccafec1eab3f2afcb4328fa748903670d140f6b2e709b623",
}


def _real_inputs_match() -> bool:
    files = {"candidates": "evidence_candidates.jsonl", "labels": "evidence_neo4j.csv"}
    paths = {k: rs.DEFAULT_DATA / v for k, v in files.items()}
    return all(p.exists() for p in paths.values()) and all(
        rs.sha256(paths[k]) == REAL_SHA[k] for k in paths
    )


@pytest.mark.skipif(not _real_inputs_match(), reason="실제 근거 데이터가 없거나 12/25 버전과 다름")
def test_real_data_counts():
    rows, info = rs.build(rs.DEFAULT_DATA)
    assert info["rules"]["flags"] == "flags-v1" and info["rules"]["criteria"] == "criteria-v1"
    assert info["dropped"] == {"CC BY 버전 미확인 논문": 6, "rank 1·2 아님": 727}
    assert info["counts"]["rows"] == 623
    assert info["counts"]["split"] == {"test": 97, "valid": 157, "train": 369}
    review = info["counts"]["review"]
    assert review["test/필수"] == 97 and review["valid/필수"] == 157
    assert review["train/필수"] + review["train/표본"] == 173


def test_main_runs(tmp_path, capsys):
    data = base_data(tmp_path)
    rs.main(["--data", str(data), "--out", str(tmp_path / "o")])
    assert '"rows": 4' in capsys.readouterr().out
    assert len(list((tmp_path / "o").iterdir())) == 1
    assert isinstance(rs.DEFAULT_DATA, Path)


def test_same_effect_rank_conflict_is_held(tmp_path):
    cands = [cand("A", S["a"], 1, "paper:A:P1:1", "EV-a")]
    labels = [label("A", S["a"], "2", effect="보습"), label("A", S["a"], "4", effect="보습")]
    rows, info = rs.build(make_data(tmp_path, cands, labels))
    assert rows[0]["학습 사용 상태"] == "보류" and "같은 효능 rank 충돌" in rows[0]["자동 표시"]
    assert rows[0]["검수 대상"] == "필수" and info["counts"]["train_use"] == {"보류": 1}
    assert (
        rs.rank_conflicts(
            [label("A", "x", "2", effect="진정"), label("A", "x", "9", effect="주름")]
        )
        == []
    )


def test_calibration_stage_uses_train_only():
    rows = [
        {"분할": "train", "자동 표시": ["잘림"], "service_fact_id": f"t{i:02d}"} for i in range(25)
    ]
    rows += [{"분할": "valid", "자동 표시": [], "service_fact_id": f"v{i}"} for i in range(5)]
    rows += [{"분할": "test", "자동 표시": [], "service_fact_id": f"s{i}"} for i in range(5)]
    rs.assign_review(rows, seed=42, rate=0.2)
    calib = [r for r in rows if r["검수 단계"] == rs.STAGES[0]]
    assert len(calib) == rs.CALIBRATION_N and {r["분할"] for r in calib} == {"train"}
    assert {r["검수 단계"] for r in rows if r["분할"] == "test"} == {rs.STAGES[2]}
    assert {r["검수 단계"] for r in rows if r["분할"] == "valid"} == {rs.STAGES[1]}


def test_guide_has_answer_checks(tmp_path):
    rows, info = rs.build(base_data(tmp_path))
    out = rs.write(tmp_path / "g", rows, info)
    guide = (out / "검수_안내.md").read_text(encoding="utf-8")
    for phrase in [
        "사람의 효과처럼 쓰지 않는다",
        "성분 단독 효과로 바꾸지 않는다",
        "비대상은 학습 승인이 아니다",
        "test를 보면서 기준을 다듬지 않는다",
        "criteria-v1",
    ]:
        assert phrase in guide
