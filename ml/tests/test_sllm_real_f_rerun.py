"""probe-v0.2-realF 테스트. 가짜 소형 probe와 가짜 답으로 돈다(GPU · 실제 데이터 없음)."""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from sllm import probe_set_v2 as p2
from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_trial as tt

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    root = tmp_path_factory.mktemp("probe")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    path = root / "probe.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                    encoding="utf-8")  # fmt: skip
    return records, path


@pytest.fixture(scope="module")
def realf(probe, tmp_path_factory):
    _records, path = probe
    out = tmp_path_factory.mktemp("realf") / rf.VERSION
    manifest = rf.build(path, out, pinned=None)
    return out, manifest


def _real(probe):
    return [r for r in probe[0] if r["meta"]["probe"]["source"] == "real"]


def _ids(record):
    return [f["fact_id"] for f in rf.split_data(record["messages"][1]["content"])[1]["facts"]]


def test_f_keep_renumbers_in_place(probe):
    for r in _real(probe):
        new, fmap = rf.rename(r, "f_keep")
        assert list(fmap) == [f"F{k}" for k in range(1, len(fmap) + 1)]
        assert list(fmap.values()) == _ids(r)  # 순서 그대로
        assert _ids(new) == list(fmap)
        assert new["messages"][0] == r["messages"][0]
        assert not any(old in json.dumps(new["messages"], ensure_ascii=False)
                       for old in fmap.values())  # fmt: skip
        allowed = r["meta"]["expected"].get("allowed_fact_ids") or []
        inverse = {old: f for f, old in fmap.items()}
        assert new["meta"]["expected"].get("allowed_fact_ids", []) == [inverse[a] for a in allowed]
        assert new["meta"]["probe"]["variant"] == "f_keep"


def test_f_shuffle_is_seeded_permutation(probe):
    for r in _real(probe):
        a, fa = rf.rename(r, "f_shuffle")
        b, fb = rf.rename(r, "f_shuffle")
        assert a == b and fa == fb
        assert sorted(fa.values()) == sorted(_ids(r))
        data = rf.split_data(a["messages"][1]["content"])[1]
        assert data["citable_fact_ids"] == [f["fact_id"] for f in data["facts"]]
        before = {f["fact_id"]: rf._strip_id(f) for f in r["meta"]["facts"]["items"]}
        after = {fa[f["fact_id"]]: rf._strip_id(f) for f in a["meta"]["facts"]["items"]}
        assert before == after  # 근거마다 일대일로 값 · 종류 · 출처가 같다


def test_long_variant_only_adds_label(probe):
    r = _real(probe)[0]
    new, fmap = rf.rename(r, "long")
    assert fmap == {} and new["messages"] == r["messages"]
    assert new["meta"]["facts"] == r["meta"]["facts"]


def test_split_data_rejects_changed_layout(probe):
    r = _real(probe)[0]
    content = r["messages"][1]["content"].replace('{\n "citable', '{"citable', 1)
    with pytest.raises(rf.RealFError):
        rf.split_data(content)


def test_check_rename_catches_value_change(probe):
    r = _real(probe)[0]
    new, fmap = rf.rename(r, "f_keep")
    inverse = {old: f for f, old in fmap.items()}
    new["meta"]["facts"]["items"][0]["value"] += " 바뀜"
    assert rf.check_rename(r, new, inverse)


def test_build_writes_three_variants_and_mapping(realf, probe):
    out, manifest = realf
    assert manifest["items"] == len(_real(probe))
    variants = rf.load_variants(out)
    assert set(variants) == set(rf.VARIANTS)
    mapping = json.loads((out / "mapping.json").read_text(encoding="utf-8"))
    assert set(mapping) == {"f_keep", "f_shuffle"}
    assert all(r["meta"]["probe"]["source"] == "real" for r in variants["f_shuffle"])


def test_build_rejects_wrong_count(probe, tmp_path):
    with pytest.raises(rf.RealFError):
        rf.build(probe[1], tmp_path / "x", pinned=None, count=3)


def _fake_main_run(root):
    run = root / rf.MAIN_RUN
    for label, (folder, _sha) in rf.ADAPTERS.items():
        d = run / folder
        d.mkdir(parents=True)
        (d / tt.ADAPTER_FILE).write_bytes(label.encode())
        (d / "adapter_config.json").write_text("{}", encoding="utf-8")
        (d / "main_config.json").write_text(json.dumps({
            "main_version": tm.MAIN_VERSION, "settings": {"revision": "r"},
            "data": {"chat_template_sha256": "t"}}), encoding="utf-8")  # fmt: skip
    return run


def test_bundle_has_adapters_without_mapping_or_test(realf, tmp_path, monkeypatch):
    out, _ = realf
    run = _fake_main_run(tmp_path)
    shas = {k: (f, tt.sha256_file(run / f / tt.ADAPTER_FILE)) for k, (f, _s) in rf.ADAPTERS.items()}
    monkeypatch.setattr(rf, "ADAPTERS", shas)
    path = rf.make_bundle(out, run, tmp_path / "bundle")
    names = zipfile.ZipFile(path).namelist()
    assert "run_realF.sh" in names and "BUNDLE_FILES.json" in names
    assert any(n.endswith("adapter_ep2_step540/adapter_model.safetensors") for n in names)
    assert not any(n.endswith(("mapping.json", "test.jsonl")) for n in names)
    extracted = tmp_path / "x"
    zipfile.ZipFile(path).extractall(extracted)
    assert rf.verify_bundle(extracted / "BUNDLE_FILES.json")["files"] == len(names) - 2
    target = next(extracted.rglob("probe_f_keep.jsonl"))
    target.write_text("바뀜", encoding="utf-8")
    with pytest.raises(rf.RealFError):
        rf.verify_bundle(extracted / "BUNDLE_FILES.json")


def test_check_adapters_rejects_wrong_hash(tmp_path):
    with pytest.raises(rf.RealFError):
        rf.check_adapters(_fake_main_run(tmp_path))


def test_run_script_reuses_install_and_runs_realf():
    script = rf.run_script()
    assert "torch==2.6.0 torchvision==0.21.0" in script and "USE_HUB_KERNELS=0" in script
    assert "사전 점검 통과" in script and "sllm.real_f_rerun run" in script
    assert "sllm.train_main run" not in script and "test.jsonl" not in script
    assert "--bundle-files ../BUNDLE_FILES.json" in script


def _answer(record, key, state):
    cite = record["meta"]["facts"]["items"][0]["fact_id"]
    if key == "f_shuffle" and state == "ep2":
        return "받은 자료를 정리했어요 [F99]."
    return f"받은 자료를 정리했어요 [{cite}]."


def _write_samples(path, records, key, cut=None, alter=None):
    lines = []
    for s in rf.STATES:
        for r in records:
            finish = "length" if cut == (s, r["id"]) else "stop"
            text = _answer(r, key, s) + (" 다름" if alter == (s, r["id"]) else "")
            lines.append(json.dumps({"model": s, "id": r["id"], "text": text,
                                     "finish_reason": finish, "new_tokens": 10,
                                     "generate_sec": 2.0}, ensure_ascii=False))  # fmt: skip
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_report_compares_long_and_f(realf, probe, tmp_path):
    out, _ = realf
    variants = rf.load_variants(out)
    main_run = tmp_path / "main"
    main_run.mkdir()
    first = variants["long"][0]["id"]
    _write_samples(
        main_run / "probe_samples.jsonl",
        variants["long"],
        "orig",
        cut=("ep1", first),
        alter=("ep2", first),
    )
    run = tmp_path / "run"
    run.mkdir()
    for v in rf.VARIANTS:
        _write_samples(run / f"samples_{v}.jsonl", variants[v], v)
    tt.write_json(
        run / "summary.json",
        {
            "generation_config": {
                "model_generation_config": {"repetition_penalty": None, "do_sample": True}
            }
        },
    )
    data = rf.write_report(run, out, main_run)
    n = len(variants["long"])
    whole = {name: rows[-3:] for name, rows in data["tables"].items()}  # 전체 행(세 시점)
    assert whole["없는 번호 인용"][2][2 + rf.KEYS.index("f_shuffle")] == f"{n}/{n}"
    assert whole["없는 번호 인용"][2][2 + rf.KEYS.index("f_keep")] == f"0/{n}"
    assert whole["512토큰 잘림"][1][2 + rf.KEYS.index("orig")] == f"1/{n}"
    assert data["reproduced"] == {"base": n, "ep1": n, "ep2": n - 1}
    report = (run / "realF_report.md").read_text(encoding="utf-8")
    assert "repetition_penalty" in report and "대응표" in report
    side = (run / "real15_side_by_side_F_shuffle.md").read_text(encoding="utf-8")
    assert "대응표: F1=" in side and "[F99]" in side


def test_load_rows_rejects_missing(realf, tmp_path):
    out, _ = realf
    records = rf.load_variants(out)["long"]
    path = tmp_path / "s.jsonl"
    _write_samples(path, records[1:], "long")
    with pytest.raises(rf.RealFError):
        rf.load_rows(path, [r["id"] for r in records], "long")


def test_flags_text():
    j = {"finish_reason": "length", "format_ok": False, "error": "incomplete_output",
         "unknown_ids": ["1"], "outside_numbers": [{"value": "12"}]}  # fmt: skip
    assert rf._flags(j) == "512 잘림 · 없는 번호 ['1'] · 근거 밖 숫자 ['12']"
