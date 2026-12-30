"""probe-v0.2-realC 테스트. 가짜 소형 probe · 가짜 정리 칸으로 돈다(GPU · 실제 데이터 없음)."""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from sllm import probe_set_v2 as p2
from sllm import real_c_report as rcr
from sllm import real_c_rerun as rc
from sllm import real_f_rerun as rf
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers_c", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)


def _cards(keep, edit=None):
    """keep 5건에서 literature만 바꾼 가짜 정리 칸 파일. edit로 일부러 틀리게 만든다."""
    lines = ["# 가짜 정리 칸", ""]
    for r in keep:
        if r["id"] not in rc.IDS:
            continue
        lines += [f"## {r['id'][-5:]} · {r['meta']['question']}", ""]
        for f in r["meta"]["facts"]["items"]:
            text = f["value"]
            tag = "그대로"
            if f["kind"] == rc.LITERATURE:
                text, tag = f"가짜원료 관련 논문 정리: 결과: 가짜 {f['fact_id']}", "정리 칸"
            if edit and edit[0] == r["id"] and edit[1] == f["fact_id"]:
                text = edit[2]
            lines += [f"- [{f['fact_id']}] ({f['kind']}) {tag}", "", "```text", text, "```", ""]
        lines += ["기대하는 답: 가짜 기대 답.", "", "---", ""]
    return "\n".join(lines)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("realc")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    probe = root / "probe.jsonl"
    probe.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                     encoding="utf-8")  # fmt: skip
    realf_dir = root / tm2.REALF_NAME
    rf.build(probe, realf_dir, pinned=None)
    keep = tt.read_jsonl(realf_dir / tm2.REALF_FILE)
    return {"root": root, "records": records, "keep": keep, "realf_dir": realf_dir}


@pytest.fixture()
def patched(world, monkeypatch):
    spec = {"realf_version": "probe-v0.2-realF", "realf_sha256": "fake", "probe_sha256": "p"}
    monkeypatch.setattr(tm2, "load_config", lambda *_a: (None, spec))
    monkeypatch.setattr(tm2, "load_realf", lambda *_a: world["keep"])
    return spec


def test_parse_cards_keeps_text(world):
    parsed = rc.parse_cards(_cards(world["keep"]))
    assert sorted(parsed) == ["00046", "00047", "00048", "00049", "00050"]
    card = parsed["00046"]
    assert card["facts"]["F2"] == (rc.LITERATURE, "가짜원료 관련 논문 정리: 결과: 가짜 F2")
    assert card["expected"] == "가짜 기대 답."


def test_build_changes_only_literature(world, patched, tmp_path):
    cards = tmp_path / "in.md"
    cards.write_text(_cards(world["keep"]), encoding="utf-8")
    m = rc.build(world["realf_dir"], cards, tmp_path / "out")
    assert m["changed_count"] == 5 and (tmp_path / "out" / rc.CARDS_NAME).exists()
    new = tt.read_jsonl(tmp_path / "out" / rc.REALC_FILE)
    old = {r["id"]: r for r in world["keep"]}
    for r in new:
        assert rc.check_replaced(old[r["id"]], r, ["F2"]) == []
        assert "가짜 F2" in r["messages"][1]["content"]
        assert r["meta"]["question"] == old[r["id"]]["meta"]["question"]
    assert rc.load_realc(tmp_path / "out", world["realf_dir"], patched)[0]["id"] == rc.IDS[0]


def test_build_refuses_changed_profile(world, patched, tmp_path):
    cards = tmp_path / "in.md"
    cards.write_text(_cards(world["keep"], (rc.IDS[0], "F1", "바뀐 성분 소개")), encoding="utf-8")
    with pytest.raises(rc.RealCError, match="그대로여야"):
        rc.build(world["realf_dir"], cards, tmp_path / "out")


def test_check_replaced_catches_other_change(world):
    old = world["keep"][0]
    new, changed = rc.replace_record(old, rc.parse_cards(_cards(world["keep"]))["00046"])
    new["meta"]["question"] = "다른 질문"
    assert any("허용 밖" in p for p in rc.check_replaced(old, new, changed))


def test_rep_settings_are_explicit():
    assert rc.REP["A"] == {"repetition_penalty": 1.1, "no_repeat_ngram_size": 0}
    assert rc.REP["B"] == {"repetition_penalty": 1.0, "no_repeat_ngram_size": 6}
    assert set(rc.ADAPTERS) == {"v1_ep1", "v1_ep2", "v2_ep1", "v2_ep2"}
    assert "adapter_reloaded_v2_ep2" in rc.required_checks()


def test_run_script_same_install_and_command():
    script = rc.run_script()
    assert "pip install transformers==5.27.1" in script
    assert "python -m sllm.real_c_rerun run" in script and "--realf-runs" in script


def test_bundle_excludes_cards_and_test(world, tmp_path):
    realc = tmp_path / rc.VERSION
    realc.mkdir()
    for name in (rc.REALC_FILE, "manifest.json", rc.CARDS_NAME):
        (realc / name).write_text("x", encoding="utf-8")
    runs, rruns = tmp_path / "runs", tmp_path / "rruns"
    for run, folder, _sha, _v in rc.ADAPTERS.values():
        (runs / run / folder).mkdir(parents=True, exist_ok=True)
        (runs / run / folder / "adapter_model.safetensors").write_bytes(b"0")
    for kind in rc.PREV:
        p = rc.prev_path(kind, runs, rruns)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("", encoding="utf-8")
    probe_dir = tmp_path / tm2.PROBE_NAME
    probe_dir.mkdir()
    for name in ("probe.jsonl", "manifest.json"):
        (probe_dir / name).write_text("x", encoding="utf-8")
    files = rc.bundle_files(realc, world["realf_dir"], probe_dir, runs, rruns)
    names = [Path(arc).name for _p, arc in files]
    assert rc.CARDS_NAME not in names and "test.jsonl" not in names
    assert "mapping.json" not in names
    assert sum(n == "adapter_model.safetensors" for n in names) == 4
    assert any(arc.endswith("realF_keep_samples.jsonl") for _p, arc in files)


def test_name_and_char_suspects(world):
    names = ["셀바딘펩타이드", "멜라토인"]  # 가짜 이름
    found = rcr.name_suspects("셀바딩펩타이드의 진정 효과 [F1]. 멜라닌이 줄었어요.", names)
    assert [f["found"] for f in found] == ["셀바딩펩타이드의"]
    assert rcr.name_suspects("멜라토인이 좋아요 [F2].", names) == []
    assert rcr.name_suspects("멜라톤인", names, given="멜라톤인 관련") == []
    assert rcr.char_suspects("가짜\ufffd이름 µg ± β1 가짜\u05df 甲") == [
        "\ufffd",
        "\u05df",
        "甲",
    ]
    rec = world["keep"][0]
    assert rec["meta"]["facts"]["items"][0]["value"] in rcr.names_for(rec)


def test_numbers_and_input_rows(world):
    assert rcr.numbers("24 h, 48 h, 0.77 ± 1 (2023)") == ["0.77", "1", "24", "48", "2023"]
    keep = world["keep"][:1]
    new, _ = rc.replace_record(keep[0], rc.parse_cards(_cards(world["keep"]))["00046"])
    rows = rcr.input_rows(keep, [new], {keep[0]["id"]: {"realC": 90, "f_keep": 100}})
    assert rows[0][1] == "F2" and rows[0][6] == "100 → 90"


def _row(model, rid, text, setting=None, reason="stop"):
    row = {"model": model, "id": rid, "text": text, "finish_reason": reason,
           "new_tokens": 5, "generate_sec": 1.0}  # fmt: skip
    if setting:
        row["setting"] = setting
    return row


def test_load_state_rows_refuses_bad(tmp_path):
    path = tmp_path / "s.jsonl"
    rows = [_row("v2_ep1", i, "답") for i in rc.IDS]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows + rows[:1]), encoding="utf-8")
    with pytest.raises(rcr.RealCReportError, match="두 번"):
        rcr.load_state_rows(path, list(rc.IDS), ("v2_ep1",), "t")
    path.write_text("".join(json.dumps(r) + "\n" for r in rows[1:]), encoding="utf-8")
    with pytest.raises(rcr.RealCReportError, match="4/5"):
        rcr.load_state_rows(path, list(rc.IDS), ("v2_ep1",), "t")
    rows = [_row("v2_ep1", i, "답", "A") for i in rc.IDS]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    with pytest.raises(rcr.RealCReportError, match="설정"):
        rcr.load_state_rows(path, list(rc.IDS), ("v2_ep1",), "t", "B")


def test_broke_lists_new_problems(world):
    rec = world["keep"][0]
    cite = rec["meta"]["facts"]["items"][0]["fact_id"]
    good = rcr.check_row(rec, _row("v2_ep1", rec["id"], f"가짜 근거를 정리했어요 [{cite}]."))
    bad = rcr.check_row(rec, _row("v2_ep1", rec["id"], "가짜 근거 [F9] 甲", reason="length"))
    why = rcr._broke(good, bad)
    assert any("512" in w for w in why) and any("없는 번호" in w for w in why)
    assert any("문자 의심" in w for w in why)
    assert rcr._broke(good, good) == []


def test_run_glue_without_gpu(world, patched, monkeypatch, tmp_path):
    cards = tmp_path / "in.md"
    cards.write_text(_cards(world["keep"]), encoding="utf-8")
    realc = tmp_path / rc.VERSION
    rc.build(world["realf_dir"], cards, realc)
    cfg = type("C", (), {"revision": "r", "model": "m", "max_new_tokens": 512,
                         "compute_dtype": "auto"})()  # fmt: skip
    monkeypatch.setattr(tm2, "load_config", lambda *_a: (cfg, patched))
    real_load = tt.load_probe
    monkeypatch.setattr(tt, "load_probe", lambda path, sha=None: real_load(path, sha)
                        if Path(path).name == rc.REALC_FILE else world["records"])  # fmt: skip
    monkeypatch.setattr(rc, "check_adapters", lambda *_a: {})
    monkeypatch.setattr(rc, "load_prev", lambda *_a: {})
    seen = {}

    def fake_run_all(cfg, inputs, prev, runs, adapters, run_dir, log, summary):
        seen.update({k: len(v) for k, v in inputs.items()})
        for name in [*rc.required_checks()]:
            if name not in summary["checks"]:
                tt.set_check(summary, log, name, True, "가짜")

    monkeypatch.setattr(rc, "run_all", fake_run_all)
    code = rc.main(["run", "--realc", str(realc), "--realf", str(world["realf_dir"]),
                    "--probe", "p.jsonl", "--out", str(tmp_path / "runs")])  # fmt: skip
    assert code == 0 and seen == {"realC": 5, "control": 5, "probe": 60, "realF": 15}
    zips = list((tmp_path / "runs").glob("realC_*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as z:
        assert any(n.endswith("summary.json") for n in z.namelist())


def test_copy_result_to_workspace(tmp_path):
    archive = tmp_path / "realC_20261230T000000Z.zip"
    archive.write_bytes(b"zip")
    assert rc.copy_result(archive, tmp_path / "없는 폴더") is None
    ws = tmp_path / "workspace"
    ws.mkdir()
    target = rc.copy_result(archive, ws)
    assert target == ws / "RESULT_realC_20261230T000000Z.zip" and target.read_bytes() == b"zip"
