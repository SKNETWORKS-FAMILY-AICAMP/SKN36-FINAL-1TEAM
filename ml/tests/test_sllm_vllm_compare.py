"""vllm-compare-v0.1 테스트. 가짜 소형 probe · 가짜 스트림 줄로 돈다(GPU · vLLM 없음)."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import pytest

from sllm import probe_set_v2 as p2
from sllm import real_f_rerun as rf
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm import vllm_bench as vb
from sllm import vllm_compare as vc
from sllm import vllm_report as vr

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers_vllm", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)

HELP = "usage: vllm serve ... --enable-prefix-caching, --no-enable-prefix-caching ..."


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("vllm")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    probe = root / "probe.jsonl"
    probe.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    realf_dir = root / tm2.REALF_NAME
    rf.build(probe, realf_dir, pinned=None)
    keep = tt.read_jsonl(realf_dir / tm2.REALF_FILE)
    return {"root": root, "records": records, "keep": keep, "probe": probe, "realf": realf_dir}


@pytest.fixture()
def items(world, monkeypatch):
    monkeypatch.setattr(tt, "load_probe", lambda *_a: world["records"])
    monkeypatch.setattr(tm2, "load_realf", lambda *_a: world["keep"])
    monkeypatch.setattr(
        vc, "SET_SIZES", {"probe": len(world["records"]), "realF": len(world["keep"])}
    )
    return vc.load_inputs(world["probe"], world["realf"], {"probe_sha256": "p"})


def test_keys_separate_sets_with_same_ids(items):
    keys = [i["key"] for i in items]
    assert len(keys) == len(set(keys))
    shared = {i["id"] for i in items if i["set"] == "probe"} & {
        i["id"] for i in items if i["set"] == "realF"
    }
    assert shared, "가짜 데이터에도 같은 ID가 두 묶음에 있어야 이 검사가 뜻이 있다"
    assert all(i["key"] == f"{i['set']}:{i['id']}" for i in items)


def test_input_size_mismatch_stops(world, monkeypatch):
    monkeypatch.setattr(tt, "load_probe", lambda *_a: world["records"][:3])
    monkeypatch.setattr(tm2, "load_realf", lambda *_a: world["keep"])
    with pytest.raises(vc.CompareError, match="입력 수"):
        vc.load_inputs(world["probe"], world["realf"], {"probe_sha256": "p"})


def test_smoke_keys_fixed_one_per_task_plus_realf(items):
    keys = vc.smoke_keys(items)
    assert keys == vc.smoke_keys(items)
    tasks = {i["record"]["task"] for i in items if i["set"] == "probe"}
    assert len(keys) == len(tasks) + 1 and keys[-1].startswith("realF:")
    assert [i["key"] for i in vc.pick(items, "smoke")] == keys
    assert len(vc.pick(items, "full")) == len(items)


def test_bundle_forbids_test_file(tmp_path, monkeypatch):
    src = tmp_path / "ml"
    adapter = src / vc.RUNS_DIR / vc.V02_RUN / vc.ADAPTER_FOLDER
    adapter.mkdir(parents=True)
    (adapter / "test.jsonl").write_text("{}", encoding="utf-8")
    with pytest.raises(vc.CompareError, match="test.jsonl"):
        vc.bundle_files(src)


def test_run_script_has_smoke_full_stop_and_result_copy():
    script = vc.run_script()
    assert "bash run_vllm.sh smoke" in script and "trap finish EXIT" in script
    assert f"cuda-check --min {vc.MIN_CUDA}" in script and "|| exit 3" in script
    assert f'"vllm=={vc.VLLM_VERSION}"' in script and "--torch-backend=cu132" in script
    assert f'"vllm-bnb-plugin=={vc.VLLM_BNB_PLUGIN}"' in script
    assert "/workspace/env-hf/.ok" in script and "/workspace/env-vllm/.ok" in script
    assert "HF_TOKEN" not in script
    assert "--merged-dir /workspace/merged_v2_ep1 " in script and "\\workspace" not in script


def test_cuda_version_parse():
    text = "| NVIDIA-SMI 580.95   Driver Version: 580.95   CUDA Version: 13.2 |"
    assert vb.parse_cuda_version(text) == (13, 2)
    assert vb.parse_driver_version(text) == "580.95"
    assert vb.parse_cuda_version("CUDA Version: 12.4") < (13, 2)
    assert vb.parse_cuda_version("없음") is None


def test_server_args_per_stage(tmp_path):
    common = {
        "model": "Qwen/Qwen3-4B",
        "revision": "r",
        "merged_dir": tmp_path / "m",
        "adapter_dir": tmp_path / "a",
        "help_text": HELP,
    }  # noqa: E501
    d = vb.server_args("D", **common)
    assert d[0] == str(tmp_path / "m") and "--enable-lora" not in d
    assert "--no-enable-prefix-caching" in d and "--revision" not in d
    e = vb.server_args("E", **common)
    assert e[0] == "Qwen/Qwen3-4B" and f"{vb.LORA_NAME}={tmp_path / 'a'}" in e
    assert "--quantization" not in e and e[e.index("--max-lora-rank") + 1] == "16"
    f = vb.server_args("F", **common)
    assert f[f.index("--quantization") + 1] == "bitsandbytes" and "--load-format" not in f
    assert "--load-format" in vb.server_args("F", load_format=True, **common)
    cache = vb.server_args("D_cache", prefix_cache=True, **common)
    assert "--enable-prefix-caching" in cache and "--no-enable-prefix-caching" not in cache
    for args in (d, e, f):
        assert args[args.index("--generation-config") + 1] == "vllm"
        assert args[args.index("--max-model-len") + 1] == str(4096 + 512)


def test_prefix_flag_uses_help_names():
    assert vb.prefix_flag("--disable-prefix-caching", False) == "--disable-prefix-caching"
    with pytest.raises(vb.BenchError):
        vb.prefix_flag("아무것도 없음", False)


def _sse(*chunks):
    return [(t, "data: " + json.dumps(c) + "\n") for t, c in chunks] + [(9.0, "data: [DONE]\n")]


def test_parse_stream_skips_metadata_chunk_for_first_token():
    events = _sse(
        (1.0, {"choices": [{"index": 0, "text": "", "prompt_token_ids": [1, 2, 3]}]}),
        (2.0, {"choices": [{"text": "가", "token_ids": [10, 11]}]}),
        (
            3.0,
            {
                "choices": [
                    {"text": "나", "token_ids": [12], "finish_reason": "stop", "stop_reason": None}
                ]
            },
        ),
        (3.5, {"choices": [], "usage": {"completion_tokens": 3}}),
    )
    out = vb.parse_stream(events, start=0.5)
    assert out["ttft_sec"] == 1.5 and out["token_ids"] == [10, 11, 12]
    assert out["prompt_token_ids"] == [1, 2, 3] and out["finish_reason_server"] == "stop"
    assert out["new_tokens"] == 3 and out["server_text"] == "가나"
    assert out["total_sec"] == 8.5 and out["usage"] == {"completion_tokens": 3}


def test_parse_stream_chat_delta():
    events = _sse(
        (
            1.0,
            {
                "choices": [
                    {"delta": {"content": "다"}, "token_ids": [7], "finish_reason": "length"}
                ]
            },
        )
    )
    out = vb.parse_stream(events, start=0.0)
    assert out["server_text"] == "다" and out["finish_reason_server"] == "length"


def test_parse_stream_error_chunk_raises():
    events = _sse((1.0, {"error": {"message": "boom", "code": 500}}))
    with pytest.raises(vb.BenchError, match="서버 오류"):
        vb.parse_stream(events, start=0.0)
    events = _sse((1.0, {"object": "error", "message": "bad"}))
    with pytest.raises(vb.BenchError, match="서버 오류"):
        vb.parse_stream(events, start=0.0)


def test_parse_stream_cut_without_finish_raises():
    events = [(1.0, "data: " + json.dumps({"choices": [{"text": "가", "token_ids": [1]}]}))]
    with pytest.raises(vb.BenchError, match="불완전한 스트림"):
        vb.parse_stream(events, start=0.0)


def test_classify_failure():
    assert vb.classify_failure("torch.OutOfMemoryError: CUDA out of memory") == "메모리 부족(OOM)"
    assert vb.classify_failure("", timed_out=True) == "준비 시간 초과"
    assert vb.classify_failure("ModuleNotFoundError: No module named 'x'").startswith("설치")
    assert vb.classify_failure("bitsandbytes with LoRA is not supported").startswith("지원 안 함")
    assert vb.classify_failure("ValueError: bad arg").startswith("설정 오류")


def test_gpu_watch_keeps_peak():
    values = iter([100, 300, 200, None, 250, 150])
    watch = vb.GpuWatch(interval=0.01, reader=lambda: next(values, 120))
    for _ in range(6):
        watch.read_once()
    assert watch.result()["observed_peak_mib"] == 300 and watch.samples == 5


def test_stats_median_p95():
    s = vb.stats([float(x) for x in range(1, 21)])
    assert s["n"] == 20 and s["median"] == 10.5 and s["p95"] == 19.0
    assert vb.stats([])["median"] is None


class _Tok:
    def decode(self, ids, skip_special_tokens=True):
        return " ".join(str(i) for i in ids if not (skip_special_tokens and i == 99)) + " "


def test_with_text_eos_accounting():
    row = {"key": "probe:x", "token_ids": [1, 2], "finish_reason_server": "stop"}
    out = vr.with_text(row, _Tok(), {99})
    assert out["text"] == "1 2" and out["finish_reason"] == "stop"
    assert out["eos_in_token_ids"] is False and out["new_tokens_with_eos"] == 3
    row2 = {"key": "k", "token_ids": [1, 99], "finish_reason_server": "stop"}
    assert vr.with_text(row2, _Tok(), {99})["new_tokens_with_eos"] == 2
    cut = vr.with_text(
        {"key": "k", "token_ids": [1] * 4, "finish_reason_server": "length"}, _Tok(), {99}
    )
    assert cut["finish_reason"] == "length" and cut["new_tokens_with_eos"] == 4


def test_stage_metrics_counts(items, monkeypatch):
    monkeypatch.setattr(
        vr, "judge_row", lambda rec, row: {"auto_pass": row["text"] == "ok", "format_ok": True}
    )
    keys = [i["key"] for i in items]
    records = {i["key"]: i["record"] for i in items}
    prev = {k: {"text": "ok"} for k in keys}
    rows = {
        k: {
            "text": "ok",
            "finish_reason": "stop",
            "new_tokens": 10,
            "total_sec": 2.0,
            "ttft_sec": 0.1,
        }
        for k in keys
    }
    first = keys[0]
    rows[first] = {**rows[first], "text": "다름", "finish_reason": "length"}
    rows.pop(keys[1])
    m = vr.stage_metrics(rows, keys, records, prev, ref=rows)
    assert m["failures"] == 1 and m["same_prev"] == len(keys) - 2
    assert m["same_A"] == len(keys) - 1 and m["cut_512"] == 1
    assert m["real_total"] == sum(1 for k in keys if k.startswith("realF:"))
    assert m["tok_per_sec"]["median"] == 5.0


def test_estimate_scales_by_tokens():
    smoke = {s: {"output_tokens": 100, "done": 5, "total_sec": {"mean": 2.0}} for s in "ABCDEF"}
    hf_sum = {"stages": {"A": {"load_sec": 30}, "C": {"merge_sec": 10, "save_sec": 20}}}
    vllm_sum = {"stages": {"D": {"attempts": [{"ready_sec": 60, "first_ok_sec": 1}]}}}
    est = vr.estimate(smoke, hf_sum, vllm_sum, full_tokens=1000, smoke_keys=5)
    a = next(r for r in est["rows"] if r["stage"] == "A")
    assert a["minutes"] == round((0.1 * 1000 + 30) / 60, 1)
    assert est["total_minutes"] > 0 and est["full_output_tokens"] == 1000


def test_copy_result_to_workspace(tmp_path):
    archive = tmp_path / "vllm_smoke_x.zip"
    archive.write_bytes(b"z")
    ws = tmp_path / "ws"
    ws.mkdir()
    assert vb.copy_result(archive, ws) == ws / "RESULT_vllm_smoke_x.zip"
    assert vb.copy_result(archive, tmp_path / "없음") is None


def _bench_dir(tmp_path):
    (tmp_path / vb.RUN_INFO).write_text(
        json.dumps({"eos_ids": [1], "model": "m", "revision": "r"}), encoding="utf-8"
    )
    (tmp_path / vb.TOKENS_FILE).write_text(
        json.dumps({"key": "probe:a", "set": "probe", "id": "a", "prompt_ids": [1]}) + "\n",
        encoding="utf-8",
    )
    merged = tmp_path / "merged"
    merged.mkdir()
    (merged / "config.json").write_text("{}", encoding="utf-8")
    args = argparse.Namespace(
        run_dir=tmp_path,
        mode="full",
        vllm_bin="vllm",
        merged_dir=merged,
        adapter_dir=tmp_path / "a",
        stages="D,E,F",
    )
    return args


def test_bench_stops_after_gpu_not_freed(tmp_path, monkeypatch):
    args = _bench_dir(tmp_path)
    monkeypatch.setattr(vb, "vllm_help", lambda _b: HELP)
    monkeypatch.setattr(vb, "gpu_used_mib", lambda: 500)
    calls = []

    def fake_stage(stage, ctx, rows):
        calls.append(stage)
        return {"stage": stage, "ok": True, "gpu_not_freed": stage == "D"}

    monkeypatch.setattr(vb, "run_stage", fake_stage)
    assert vb.bench(args) == 1
    summary = json.loads((tmp_path / "vllm_summary.json").read_text(encoding="utf-8"))
    assert calls == ["D"] and "반환되지 않아" in summary["stopped"]
    assert summary["stages"]["E"]["skipped"] == summary["stopped"]


def test_bench_refuses_busy_gpu(tmp_path, monkeypatch):
    args = _bench_dir(tmp_path)
    monkeypatch.setattr(vb, "vllm_help", lambda _b: HELP)
    monkeypatch.setattr(vb, "gpu_used_mib", lambda: 9000)
    monkeypatch.setattr(vb, "run_stage", lambda *_a: pytest.fail("서버를 띄우면 안 된다"))
    assert vb.bench(args) == 1
