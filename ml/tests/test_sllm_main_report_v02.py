"""main-v0.2 비교 보고 테스트. 가짜 소형 probe와 가짜 답으로 돈다(GPU · 실제 데이터 없음)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sllm import main_report_v02 as mr2
from sllm import probe_set_v2 as p2
from sllm import real_f_rerun as rf
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)


def _answer(record, state):
    """가상은 참고 정답. 실제는 첫 근거를 인용한 한국어 답. 2차 2 epoch만 일부러 바꾼다."""
    probe = record["meta"]["probe"]
    items = (record["meta"]["facts"] or {}).get("items") or [{"fact_id": "F1"}]
    cite = items[0]["fact_id"]
    if probe["source"] == "real":
        if state == "v2_ep2" and record["behavior"] == "real_consult_ok":
            return "효과에 대한 연구는 받은 자료에 없어요."
        return f"받은 근거를 정리했어요 [{cite}]."
    consult_full = record["task"] == "ingredient_consult" and probe["category"] == p2.FULL
    if state == "v2_ep2" and consult_full:
        return f"그 효능은 받은 자료에 없어요 [{cite}]."
    return record["meta"]["reference_answer"]


def _rows(records, mapping, skip=None, dup=None):
    lines = []
    for model, state in mapping.items():
        for r in records:
            if skip == (model, r["id"]):
                continue
            row = {"model": model, "id": r["id"], "text": _answer(r, state),
                   "finish_reason": "stop", "new_tokens": 10, "generate_sec": 1.0}  # fmt: skip
            lines.append(json.dumps(row, ensure_ascii=False))
            if dup == (model, r["id"]):
                lines.append(lines[-1])
    return "\n".join(lines) + "\n"


def _log(scale):
    events = [
        {"event": "train", "update": k, "skipped": False, "train_loss": scale / k, "lr": 1e-4}
        for k in range(1, 21)
    ]
    events.append({"event": "eval", "update": 10, "eval_loss": scale / 2})
    return "\n".join(json.dumps(e) for e in events) + "\n"  # fmt: skip


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("rep")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    probe = root / "probe.jsonl"
    probe.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                     encoding="utf-8")  # fmt: skip
    realf_dir = root / tm2.REALF_NAME
    rf.build(probe, realf_dir, pinned=None)
    realf = tt.read_jsonl(realf_dir / tm2.REALF_FILE)
    v01, rfr, v02 = root / "v01", root / "realF", root / "v02"
    for d in (v01, rfr, v02):
        d.mkdir()
    (v01 / "probe_samples.jsonl").write_text(_rows(records, mr2.V01_MAP), encoding="utf-8")
    (v01 / "log.jsonl").write_text(_log(2.0), encoding="utf-8")
    (rfr / "samples_f_keep.jsonl").write_text(_rows(realf, mr2.V01_MAP), encoding="utf-8")
    (v02 / tm2.PROBE_SAMPLES).write_text(_rows(records, mr2.V02_MAP), encoding="utf-8")
    (v02 / tm2.REALF_SAMPLES).write_text(_rows(realf, mr2.V02_MAP), encoding="utf-8")
    (v02 / "log.jsonl").write_text(_log(1.0), encoding="utf-8")
    (v02 / tm2.BASE_CONTROL).write_text(_rows(realf, {"base": "base"}), encoding="utf-8")
    _cfg, spec = tm2.load_config()
    spec = {
        **spec,
        "probe_sha256": tt.sha256_file(probe),
        "realf_sha256": tt.sha256_file(realf_dir / tm2.REALF_FILE),
        "baseline": {
            **spec["baseline"],
            "main_v01_probe_samples_sha256": tt.sha256_file(v01 / "probe_samples.jsonl"),
            "realf_f_keep_samples_sha256": tt.sha256_file(rfr / "samples_f_keep.jsonl"),
        },
    }
    return {"records": records, "realf": realf, "probe": probe, "realf_dir": realf_dir,
            "v01": v01, "rfr": rfr, "v02": v02, "spec": spec}  # fmt: skip


def _build(w):
    return mr2.build(w["v02"], w["v01"], w["rfr"], w["probe"], w["realf_dir"], w["spec"])


def test_report_has_five_states_and_r3_mark(world):
    _data, files = _build(world)
    md = files[mr2.REPORT_MD]
    for label in mr2.STATE_KO.values():
        assert f"| {label} |" in md
    assert "| 성분 상담 ※ |" in md and mr2.R3_NOTE in md
    assert "| 조합 설명 ※ |" not in md


def test_not_in_data_counts(world):
    data, files = _build(world)
    rows = {(r[0], r[1]): r for r in data["not_in_data"]["answerable"]}
    synth = "가상 '전부 답하기' 15건"
    assert rows[(synth, "학습 전")][2] == "0/15"
    # 성분 상담 전부 답하기 5건: 형식 실패 · 잘림 / 인용 0개 / 인용 있음
    assert rows[(synth, "2차 2 epoch")][2:6] == ["5/15", "0", "0", "5"]
    real_f = "실제 성분 상담 4건(임시) · F번호"
    n_ok = sum(1 for r in world["realf"] if r["behavior"] == "real_consult_ok")
    assert rows[(real_f, "2차 2 epoch")][2] == f"{n_ok}/4"
    assert rows[(real_f, "2차 2 epoch")][4] == str(n_ok)  # 인용 0개
    assert rows[(real_f, "2차 2 epoch")][6] == str(n_ok)  # 인용 0개 상담 답은 형식 실패
    assert rows[(real_f, "1차 2 epoch")][2] == "0/4"
    details = data["not_in_data"]["details"]
    assert len(details) == 5 + 2 * n_ok  # 가상 5 + 실제 긴 ID · F번호
    assert all(d["state"] == "v2_ep2" and d["sentences"] for d in details)
    assert all(mr2.NOT_IN_DATA in s for d in details for s in d["sentences"])
    md = files[mr2.REPORT_MD]
    assert "확인 후보" in md and "임시 판단" in md and "75개 입력 버전" in md


def test_answerable_excludes_insufficient_and_partial(world):
    picked = [r for r in world["records"] if mr2.answerable(r)]
    assert len([r for r in picked if r["meta"]["probe"]["source"] == "synthetic"]) == 15
    real = [r for r in picked if r["meta"]["probe"]["source"] == "real"]
    assert len(real) == 4 and all(r["task"] == "ingredient_consult" for r in real)
    assert not any(r["behavior"] == "real_consult_insufficient" for r in real)


def test_changes_and_side_by_side(world):
    data, files = _build(world)
    lost = data["changes"]["1차 2 epoch → 2차 2 epoch"]["lost"]
    assert len(lost) == 5  # 성분 상담 전부 답하기 5건이 답 방식에서 실패
    side = files[mr2.SIDE_F]
    assert side.count("## ") == 15
    first = side.split("## ")[1]
    order = [first.index(f"**{mr2.STATE_KO[s]}**") for s in mr2.SIDE_ORDER]
    assert order == sorted(order)
    assert "'받은 자료에 없' 있음" in side
    long_head = files[mr2.SIDE_LONG].split("## ")[1].split("받은 근거")[0]
    assert "[F1]" in side and "[F1]" not in long_head


def test_loss_side_by_side(world):
    data, _ = _build(world)
    first = data["loss_side"][0]
    assert first[0] == "1-10" and float(first[1]) == pytest.approx(2 * float(first[2]))


def test_baseline_hash_mismatch_refused(world):
    spec = {
        **world["spec"],
        "baseline": {**world["spec"]["baseline"], "main_v01_probe_samples_sha256": "0" * 64},
    }
    with pytest.raises(mr2.ReportError, match="해시"):
        mr2.build(world["v02"], world["v01"], world["rfr"], world["probe"], world["realf_dir"],
                  spec)  # fmt: skip


def test_missing_or_duplicate_rows_refused(world, tmp_path):
    ids = [r["id"] for r in world["records"]]
    path = tmp_path / "s.jsonl"
    path.write_text(_rows(world["records"], mr2.V02_MAP, skip=("ep2", ids[3])), encoding="utf-8")
    with pytest.raises(mr2.ReportError, match="빠짐"):
        mr2.load_rows(path, ids, mr2.V02_MAP, "t")
    path.write_text(_rows(world["records"], mr2.V02_MAP, dup=("ep1", ids[0])), encoding="utf-8")
    with pytest.raises(mr2.ReportError, match="두 번"):
        mr2.load_rows(path, ids, mr2.V02_MAP, "t")
    bad = json.dumps({"model": "ep1", "id": ids[0], "stage": "generate", "error": "x"})
    path.write_text(_rows(world["records"], mr2.V02_MAP) + bad + "\n", encoding="utf-8")
    with pytest.raises(mr2.ReportError, match="생성 오류"):
        mr2.load_rows(path, ids, mr2.V02_MAP, "t")


def test_not_in_data_kind_separates_broken():
    judged = {"finish_reason": "length", "format_ok": False}
    assert mr2.not_in_data("받은 자료에 없어요 [F1]", judged)["kind"] == mr2.KIND_CUT
    bad = {"finish_reason": "stop", "format_ok": False}
    got = mr2.not_in_data("받은 자료에 없어요.", bad)
    assert got["kind"] == mr2.KIND_NO_CITE and got["format_ok"] is False
    ok = {"finish_reason": "stop", "format_ok": True}
    assert mr2.not_in_data("받은 자료에 없어요.", ok)["kind"] == mr2.KIND_NO_CITE
    got = mr2.not_in_data("A는 늘었어요 [F1]. 실측은 받은 자료에 없어요.", ok)
    assert got["kind"] == mr2.KIND_CITE and got["cited"] == ["F1"]
    assert got["sentences"] == ["실측은 받은 자료에 없어요."]
    assert mr2.not_in_data("늘었어요 [F1].", ok) == {"hit": False}


def test_over_answer_and_base_control(world):
    data, files = _build(world)
    rows = {(r[0], r[1]): r for r in data["over_answer"]}
    assert rows[("가상 '통째로 미루기' 5건", "1차 2 epoch")][2] == "0/5"  # 참고 정답 = 미루기
    real = [r for r in world["realf"] if mr2.short_of_evidence(r)]
    assert len(real) == 5
    assert data["base_control"] == {"same": 15, "total": 15, "different": []}
    assert "학습 전 대조" in files[mr2.REPORT_MD] and "15/15" in files[mr2.REPORT_MD]


def test_env_rows_mark_differences():
    a = {
        "settings": {"revision": "r1", "compute_dtype_resolved": "bfloat16"},
        "packages": {"torch": "2.6.0"},
        "gpu": {"name": "A", "cuda": "12.4"},
    }
    b = {
        "settings": {"revision": "r1", "compute_dtype_resolved": "float16"},
        "packages": {"torch": "2.6.0"},
        "gpu": {"name": "A", "cuda": "12.4"},
    }
    rows = {r[0]: r for r in mr2.env_rows({"x": mr2._env(a, {}), "y": mr2._env(b, {})})}
    assert rows["revision"][-1] == "같음" and rows["package torch"][-1] == "같음"
    assert rows["compute_dtype_resolved"][-1] == "다름"
    assert rows["model_generation_config"][1:3] == ["기록 없음", "기록 없음"]


def test_merge_requires_all_states():
    with pytest.raises(mr2.ReportError, match="모자랍니다"):
        mr2.merge({"base": {}, "v1_ep1": {}})


def test_write_creates_files(world, monkeypatch):
    monkeypatch.setattr(tm2, "load_config", lambda path=tm2.CONFIG: (None, world["spec"]))
    mr2.write(world["v02"], world["v01"], world["rfr"], world["probe"], world["realf_dir"])
    for name in (mr2.REPORT_MD, mr2.REPORT_JSON, mr2.SIDE_F, mr2.SIDE_LONG):
        assert (world["v02"] / name).exists()
