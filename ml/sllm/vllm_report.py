"""vllm-compare-v0.1 보고서. 판단은 쓰지 않고 숫자와 원문만 모은다.

- 모든 단계의 글자는 같은 HF 토크나이저로 decode한다(vLLM은 token_ids만 받아 둔다).
- 채점은 main-v0.2와 같은 main_report.judge(가상 44 통과 · 실제 15 형식).
- smoke에서는 단계마다 걸린 시간으로 full 예상 시간을 계산해 보여 주고 멈춘다.

사용(pod, env-hf): python -m sllm.vllm_report --mode smoke|full --run-dir <run>
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from sllm import main_report as mr
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm import vllm_bench as vb
from sllm import vllm_compare as vc

REPORT_MD = "vllm_report.md"
REPORT_JSON = "vllm_report.json"
ALL_STAGES = ("A", "B", "C", "D", "E", "F")
VLLM_NOTE = (
    "vLLM의 GPU 메모리는 --gpu-memory-utilization 설정만큼 미리 잡는 양이 대부분이다. "
    "실제 모델 가중치 · KV 캐시 크기는 아래 서버 로그 줄로 본다."
)
TIME_NOTE = (
    "transformers 시간은 generate 함수 안에서 잰 값, vLLM 시간은 HTTP 요청을 보낸 뒤 첫 토큰이 든 "
    "조각까지 · 마지막 조각까지의 값이다. '출력 토큰 ÷ 전체 시간'은 입력 처리를 포함하므로 "
    "순수 디코딩 속도가 아니다."
)
EVAL_NOTE = "probe-v0.2와 실제 근거 15건은 개발 중 반복해서 보는 진단 세트다. 독립 평가가 아니다."


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _rows(path: Path) -> list[dict[str, Any]]:
    return vb.read_jsonl(path) if path.exists() else []


# --- 단계 결과 읽기 -------------------------------------------------------------------


def finish_from_server(row: dict[str, Any]) -> str:
    reason = row.get("finish_reason_server")
    return reason if reason in ("stop", "length") else str(reason)


def with_text(row: dict[str, Any], tokenizer: Any, eos: set[int]) -> dict[str, Any]:
    """vLLM 줄에 HF와 같은 방식의 글자 · 종료 · 토큰 수를 붙인다."""
    if "error" in row or "text" in row and "finish_reason" in row:
        return row
    ids = row.get("token_ids") or []
    finish = finish_from_server(row)
    eos_in = bool(ids) and ids[-1] in eos
    return {
        **row,
        "text": tokenizer.decode(ids, skip_special_tokens=True).strip(),
        "finish_reason": finish,
        "eos_in_token_ids": eos_in,
        # HF 줄은 EOS까지 센다. vLLM이 EOS를 돌려주지 않았으면 1을 더해 맞춘 값도 둔다.
        "new_tokens_with_eos": len(ids) + (1 if finish == "stop" and not eos_in else 0),
    }


def stage_rows(run_dir: Path, stage: str, tokenizer: Any, eos: set[int]) -> dict[str, dict]:
    if stage in vc.HF_STAGES:
        path = run_dir / f"hf_{stage}.jsonl"
    else:
        path = run_dir / f"vllm_{stage}_c1.jsonl"
    return {r["key"]: with_text(r, tokenizer, eos) for r in _rows(path)}


def pass_rows(run_dir: Path, stage: str, name: str, tokenizer, eos) -> dict[str, dict]:
    return {
        r["key"]: with_text(r, tokenizer, eos)
        for r in _rows(run_dir / f"vllm_{stage}_{name}.jsonl")
    }


# --- 지표 ---------------------------------------------------------------------------


def judge_row(record: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    sample = {
        "text": row.get("text") or "",
        "finish_reason": row.get("finish_reason"),
        "generate_sec": row.get("total_sec"),
    }
    return mr.judge(record, sample)


def stage_metrics(
    rows: dict[str, dict],
    keys: list[str],
    records: dict[str, dict],
    prev: dict[str, dict],
    ref: dict[str, dict] | None,
) -> dict[str, Any]:
    """기존 답과 같은 수 · 새 A와 같은 수 · 가상 통과 · 실제 형식 · 512 잘림 · 실패."""
    ok = {k: r for k, r in rows.items() if "error" not in r}
    judged = {k: judge_row(records[k], r) for k, r in ok.items()}
    synth = [
        k
        for k in keys
        if k.startswith("probe:")
        and records[k]["meta"]["probe"]["source"] == "synthetic"
        and records[k]["meta"]["probe"]["in_pass_rate"]
    ]
    real = [k for k in keys if k.startswith("realF:")]
    rates = [r["new_tokens"] / r["total_sec"] for r in ok.values() if r.get("total_sec")]
    return {
        "items": len(keys),
        "done": len(ok),
        "failures": len(keys) - len(ok),
        "same_prev": sum(1 for k in keys if k in ok and ok[k]["text"] == prev[k]["text"]),
        "same_A": (
            sum(1 for k in keys if k in ok and k in ref and ok[k]["text"] == ref[k]["text"])
            if ref is not None
            else None
        ),
        "synth_total": len(synth),
        "synth_pass": sum(1 for k in synth if judged.get(k, {}).get("auto_pass") is True),
        "real_total": len(real),
        "real_format": sum(1 for k in real if judged.get(k, {}).get("format_ok") is True),
        "cut_512": sum(1 for r in ok.values() if r.get("finish_reason") == "length"),
        "ttft_sec": vb.stats([r.get("ttft_sec") for r in ok.values()]),
        "total_sec": vb.stats([r.get("total_sec") for r in ok.values()]),
        "tok_per_sec": vb.stats(rates),
        "output_tokens": sum(r["new_tokens"] for r in ok.values()),
    }


def same_count(a: dict[str, dict], b: dict[str, dict], field: str = "text") -> tuple[int, int]:
    both = [k for k in a if k in b and "error" not in a[k] and "error" not in b[k]]
    return sum(1 for k in both if a[k].get(field) == b[k].get(field)), len(both)


def chat_check(chat: dict, c1: dict, tokens: dict[str, dict]) -> dict[str, Any]:
    """채팅 경로: 서버가 만든 입력 토큰열이 우리 토큰열과 같은지 · 답 토큰이 같은지."""
    keys = [k for k in chat if "error" not in chat[k]]
    have = [k for k in keys if chat[k].get("prompt_token_ids") is not None]
    return {
        "items": len(chat),
        "prompt_ids_returned": len(have),
        "prompt_ids_same": sum(
            1 for k in have if chat[k]["prompt_token_ids"] == tokens[k]["prompt_ids"]
        ),
        "answer_same_as_completions": same_count(chat, c1, "token_ids")[0],
        "failures": len(chat) - len(keys),
    }


def estimate(
    smoke: dict[str, dict], hf_sum: dict, vllm_sum: dict, full_tokens: int, smoke_keys: int
) -> dict[str, Any]:
    """smoke에서 잰 '초 / 출력 토큰'에 full 출력 토큰 수(기존 답 기준)를 곱한다. 대략값."""
    rows, total = [], 0.0
    for stage in ALL_STAGES:
        m = smoke.get(stage)
        if not m or not m["output_tokens"]:
            rows.append({"stage": stage, "minutes": None, "note": "소량 실행 결과 없음"})
            continue
        per_tok = m["total_sec"]["mean"] * m["done"] / m["output_tokens"]
        one_pass = per_tok * full_tokens
        if stage in vc.HF_STAGES:
            info = hf_sum.get("stages", {}).get(stage, {})
            sec = one_pass + info.get("load_sec", 0) + info.get("merge_sec", 0)
            sec += info.get("save_sec", 0)
            note = "75건 한 번 + 불러오기"
        else:
            st = vllm_sum.get("stages", {}).get(stage, {})
            att = (st.get("attempts") or [{}])[-1]
            passes = 1 + (1 if stage in "DE" else 0)  # c1 + 채팅
            sec = one_pass * passes + one_pass * 2  # 동시 4 · 8은 한 건씩보다 짧다(위쪽 어림)
            if stage == "D":
                sec += one_pass + att.get("ready_sec", 0) + att.get("first_ok_sec", 0)
            sec += att.get("ready_sec", 0) + att.get("first_ok_sec", 0)
            note = "한 건씩 · 채팅 · 동시 4 · 8(+D 캐시 켬). 동시 실행은 위쪽 어림"
        total += sec
        rows.append({"stage": stage, "minutes": round(sec / 60, 1), "note": note})
    return {
        "rows": rows,
        "total_minutes": round(total / 60, 1),
        "full_output_tokens": full_tokens,
        "smoke_items": smoke_keys,
        "note": "설치 · 모델 내려받기는 이미 끝나 다시 하지 않는다(같은 Pod에서 full 실행 시).",
    }


# --- 표 ------------------------------------------------------------------------------


def _md(head: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join("-" if c is None else str(c) for c in r) + " |" for r in rows]
    return out + [""]


def _ratio(a: Any, b: Any) -> str:
    return "-" if a is None or not b else f"{a}/{b}"


def _med(s: dict[str, Any] | None) -> str:
    if not s or s.get("median") is None:
        return "-"
    return f"{s['median']:.2f} (p95 {s['p95']:.2f})"


def load_line(stage: str, hf_sum: dict, vllm_sum: dict) -> dict[str, Any]:
    if stage in vc.HF_STAGES:
        info = hf_sum.get("stages", {}).get(stage, {})
        return {
            "load": info.get("load_sec"),
            "mem_mib": info.get("memory", {}).get("observed_peak_mib"),
            "torch_gib": info.get("torch_max_allocated_gib"),
            "ok": info.get("ok"),
        }
    st = vllm_sum.get("stages", {}).get(stage, {})
    att = (st.get("attempts") or [{}])[-1]
    load = None
    if att.get("ready_sec") is not None:
        load = f"{att['ready_sec']} + 첫 응답 {att.get('first_ok_sec')}"
    return {
        "load": load,
        "mem_mib": att.get("memory", {}).get("observed_peak_mib"),
        "torch_gib": None,
        "ok": st.get("ok"),
        "failure": att.get("failure_kind") or st.get("skipped"),
        "error": att.get("error"),
    }


def build(run_dir: Path, mode: str, probe: Path, realf: Path, runs: Path, config: Path):
    from transformers import AutoTokenizer

    info = _read_json(run_dir / vb.RUN_INFO)
    hf_sum = _read_json(run_dir / "hf_summary.json")
    vllm_sum = _read_json(run_dir / "vllm_summary.json")
    _cfg, spec = tm2.load_config(config)
    items = vc.load_inputs(probe, realf, spec)
    records = {i["key"]: i["record"] for i in items}
    prev = vc.load_prev(runs)
    tokens = {r["key"]: r for r in _rows(run_dir / vb.TOKENS_FILE)}
    keys = info.get("keys") or list(tokens)
    tokenizer = AutoTokenizer.from_pretrained(info["model"], revision=info["revision"])
    eos = set(info.get("eos_ids") or hf_sum.get("eos_ids") or [])
    rows = {s: stage_rows(run_dir, s, tokenizer, eos) for s in ALL_STAGES}
    ref = rows["A"] if rows["A"] else None
    metrics = {
        s: stage_metrics(rows[s], keys, records, prev, None if s == "A" else ref)
        for s in ALL_STAGES
        if rows[s]
    }
    pairs = []
    for a, b, what in vc.PAIRS:
        same, n = same_count(rows[a], rows[b]) if rows[a] and rows[b] else (None, 0)
        pairs.append([f"{a} ↔ {b}", what, _ratio(same, n)])
    chats = {
        s: chat_check(pass_rows(run_dir, s, "chat", tokenizer, eos), rows[s], tokens)
        for s in ("D", "E")
        if (run_dir / f"vllm_{s}_chat.jsonl").exists()
    }
    lora = {}
    for s in ("E", "F"):
        no = pass_rows(run_dir, s, "no_adapter", tokenizer, eos)
        if no:
            diff = sum(
                1
                for k in no
                if k in rows[s] and no[k].get("token_ids") != rows[s][k].get("token_ids")
            )
            lora[s] = {"checked": len(no), "different_from_adapter": diff}
    conc = []
    for stage, st in vllm_sum.get("stages", {}).items():
        c1 = rows.get(stage[0]) if stage in ALL_STAGES else None
        for p in st.get("passes", []):
            if re.fullmatch(r"c\d+", p["pass"]):
                again = pass_rows(run_dir, stage, p["pass"], tokenizer, eos)
                same = same_count(again, c1, "token_ids") if c1 and p["pass"] != "c1" else None
                conc.append(
                    [
                        stage,
                        p["concurrency"],
                        p["items"],
                        p["wall_sec"],
                        p["output_tokens"],
                        p["throughput_tok_per_sec"],
                        p["failures"],
                        _ratio(*same) if same else "-",
                    ]
                )
    loads = {s: load_line(s, hf_sum, vllm_sum) for s in ALL_STAGES}
    report = {
        "version": vc.VERSION,
        "mode": mode,
        "keys": keys,
        "metrics": metrics,
        "pairs": pairs,
        "chat": chats,
        "lora_check": lora,
        "concurrency": conc,
        "loads": loads,
        "hf_stages": hf_sum.get("stages"),
        "vllm_settings": vllm_sum.get("settings"),
        "gpu_check": _read_json(run_dir / "gpu_check.json"),
        "download": _read_json(run_dir / "download.json"),
        "packages": info.get("packages"),
    }
    if mode == "smoke":
        full_tokens = sum(r.get("new_tokens", 0) for r in prev.values())
        report["estimate"] = estimate(metrics, hf_sum, vllm_sum, full_tokens, len(keys))
    md = render(report, rows, prev, records, vllm_sum, run_dir)
    return report, md, rows


def _vllm_version_all(path: Path) -> str:
    if not path.exists():
        return "-"
    want = ("vllm==", "vllm-bnb-plugin==", "torch==", "bitsandbytes==", "transformers==")
    lines = path.read_text(encoding="utf-8").splitlines()
    return " · ".join(ln for ln in lines if ln.lower().startswith(want)) or "-"


def render(report, rows, prev, records, vllm_sum, run_dir: Path) -> str:
    m = report["metrics"]
    out = [f"# {vc.VERSION} 보고서 ({report['mode']})", "", EVAL_NOTE, ""]
    gpu = report.get("gpu_check") or {}
    out += [
        f"- GPU 드라이버 {gpu.get('driver_version')} · CUDA {gpu.get('cuda_version')}",
        f"- transformers 환경: {report.get('packages')}",
        f"- vLLM 환경: {_vllm_version_all(run_dir / 'pip_freeze_vllm.txt')}",
        f"- 모델 내려받기: {report.get('download', {}).get('sec')}초",
        "",
    ]
    if report.get("estimate"):
        est = report["estimate"]
        out += ["## full 예상 시간 (소량 실행 기준, 대략값)", ""]
        out += _md(
            ["단계", "예상(분)", "포함"],
            [[r["stage"], r["minutes"], r["note"]] for r in est["rows"]],
        )
        out += [f"합계 약 **{est['total_minutes']}분**. {est['note']}", ""]
    out += ["## 단계별 결과", ""]
    head = [
        "단계",
        "엔진 · 가중치 · 어댑터",
        "완료",
        "기존 답과 같음",
        "새 A와 같음",
        "가상 통과",
        "실제 형식",
        "512 잘림",
    ]
    body = []
    for s in ALL_STAGES:
        st = vc.STAGES[s]
        x = m.get(s)
        desc = f"{st['engine']} · {st['weights']} · {st['adapter']}"
        if not x:
            fail = report["loads"][s].get("failure") or "실행 안 됨"
            body.append([s, desc, f"실패: {fail}", "-", "-", "-", "-", "-"])
            continue
        body.append(
            [
                s,
                desc,
                _ratio(x["done"], x["items"]),
                _ratio(x["same_prev"], x["items"]),
                _ratio(x["same_A"], x["items"]),
                _ratio(x["synth_pass"], x["synth_total"]),
                _ratio(x["real_format"], x["real_total"]),
                x["cut_512"],
            ]
        )
    out += _md(head, body)
    out += ["## 비교별로 달라진 것 (두 단계의 글자가 같은 건수)", ""]
    out += _md(["비교", "주로 확인하는 것", "같음"], report["pairs"])
    out += ["## 속도 · 메모리 (한 건씩)", "", TIME_NOTE, "", VLLM_NOTE, ""]
    head = [
        "단계",
        "불러오기(초)",
        "관측 GPU 최대(MiB)",
        "torch 최대(GiB)",
        "첫 토큰(초) 중앙값",
        "전체(초) 중앙값",
        "출력 토큰÷전체 시간 중앙값",
    ]
    body = []
    for s in ALL_STAGES:
        ld, x = report["loads"][s], m.get(s, {})
        body.append(
            [
                s,
                ld.get("load"),
                ld.get("mem_mib"),
                ld.get("torch_gib"),
                _med(x.get("ttft_sec")),
                _med(x.get("total_sec")),
                _med(x.get("tok_per_sec")),
            ]
        )
    out += _md(head, body)
    out += ["## 멘토링 숙제: 4bit 서비스 vs 16bit 서비스", ""]
    head = [
        "엔진",
        "방식",
        "단계",
        "불러오기(초)",
        "관측 GPU 최대(MiB)",
        "출력 토큰÷전체 시간",
        "첫 토큰(초)",
        "기존 답과 같음",
    ]
    plan = (
        ("transformers", "4bit", "A"),
        ("transformers", "16bit 어댑터 따로", "B"),
        ("transformers", "16bit 합침", "C"),
        ("vLLM", "16bit 합친 모델", "D"),
        ("vLLM", "16bit LoRA", "E"),
        ("vLLM", "4bit LoRA", "F"),
    )
    body = []
    for eng, how, s in plan:
        ld, x = report["loads"][s], m.get(s, {})
        body.append(
            [
                eng,
                how,
                s,
                ld.get("load"),
                ld.get("mem_mib"),
                _med(x.get("tok_per_sec")),
                _med(x.get("ttft_sec")),
                _ratio(x.get("same_prev"), x.get("items")),
            ]
        )
    out += _md(head, body)
    out += [
        "4bit 조건: A는 transformers bitsandbytes NF4 + double quant. F의 세부 설정은 아래 "
        "서버 로그 줄로만 확인한다. 같다고 확인되지 않으면 '같은 4bit 조건'으로 보지 않는다.",
        "",
    ]
    if report["concurrency"]:
        out += [
            "## vLLM 동시 처리 (프리픽스 캐시 끔. D_cache만 켬)",
            "",
            "처리량 = 출력 토큰 합 ÷ 전체 경과 시간.",
            "",
        ]
        out += _md(
            [
                "단계",
                "동시",
                "건수",
                "전체(초)",
                "출력 토큰",
                "처리량(토큰/초)",
                "실패",
                "한 건씩 답과 같음",
            ],
            report["concurrency"],
        )
    if report["chat"]:
        out += ["## 서비스 경로(채팅 · thinking 끔) 확인", ""]
        out += _md(
            ["단계", "건수", "입력 토큰열 받음", "입력 토큰열 같음", "답 토큰 같음", "실패"],
            [
                [
                    s,
                    c["items"],
                    c["prompt_ids_returned"],
                    c["prompt_ids_same"],
                    c["answer_same_as_completions"],
                    c["failures"],
                ]
                for s, c in report["chat"].items()
            ],
        )
    if report["lora_check"]:
        out += ["## 어댑터를 실제로 썼는지 (어댑터 없이 같은 입력)", ""]
        out += _md(
            ["단계", "확인 건수", "어댑터 답과 다름"],
            [
                [s, v["checked"], v["different_from_adapter"]]
                for s, v in report["lora_check"].items()
            ],
        )
    out += ["## vLLM 서버 기록", ""]
    for stage, st in (vllm_sum.get("stages") or {}).items():
        out.append(f"### {stage}")
        if st.get("skipped"):
            out += [f"- 건너뜀: {st['skipped']}", ""]
            continue
        for att in st.get("attempts", []):
            out.append(f"- 시도 {att['attempt']}: `vllm serve {' '.join(att['args'])}`")
            if att.get("error"):
                out += [
                    f"  - 실패: {att['error']} → 분류: {att.get('failure_kind')}",
                    "",
                    "```text",
                    att.get("log_tail", "")[-3000:],
                    "```",
                ]
            for name in ("memory_log_lines", "lora_log_lines", "quant_log_lines"):
                for line in att.get(name, [])[:12]:
                    out.append(f"  - `{line}`")
        out.append("")
    return "\n".join(out) + "\n"


def write_diffs(run_dir: Path, rows, prev, records, keys) -> list[str]:
    """기존 답과 다른 문항을 단계마다 나란히 저장한다(사람이 읽는 용도)."""
    written = []
    for s in ALL_STAGES:
        diff = [
            k
            for k in keys
            if k in rows[s] and "error" not in rows[s][k] and rows[s][k]["text"] != prev[k]["text"]
        ]
        if not diff:
            continue
        lines = [f"# {s} 단계: 기존 2차 1 epoch 답과 다른 문항 {len(diff)}건", "", EVAL_NOTE, ""]
        for k in diff:
            r = records[k]
            lines += [
                f"## {k} · {r['task']} · {r['behavior']}",
                "",
                f"기존 (종료 {prev[k].get('finish_reason')}):",
                "",
                "```text",
                prev[k]["text"],
                "```",
                "",
                f"{s} (종료 {rows[s][k].get('finish_reason')}):",
                "",
                "```text",
                rows[s][k]["text"],
                "```",
                "",
            ]
        name = f"diff_{s}_vs_prev.md"
        (run_dir / name).write_text("\n".join(lines), encoding="utf-8")
        written.append(name)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{vc.VERSION} 보고서")
    parser.add_argument("--mode", choices=("smoke", "full"), required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=tm2.CONFIG)
    parser.add_argument(
        "--probe", type=Path, default=Path("outputs/sllm/probe") / tm2.PROBE_NAME / "probe.jsonl"
    )
    parser.add_argument("--realf", type=Path, default=Path("outputs/sllm/probe") / tm2.REALF_NAME)
    parser.add_argument("--runs", type=Path, default=vc.RUNS_DIR)
    args = parser.parse_args(argv)
    report, md, rows = build(
        args.run_dir, args.mode, args.probe, args.realf, args.runs, args.config
    )
    _cfg, spec = tm2.load_config(args.config)
    records = {i["key"]: i["record"] for i in vc.load_inputs(args.probe, args.realf, spec)}
    report["diff_files"] = write_diffs(
        args.run_dir, rows, vc.load_prev(args.runs), records, report["keys"]
    )
    tt.write_json(args.run_dir / REPORT_JSON, report)
    (args.run_dir / REPORT_MD).write_text(md, encoding="utf-8")
    print(f"보고서: {args.run_dir / REPORT_MD}")
    if report.get("estimate"):
        est = report["estimate"]
        print("\n===== full 예상 시간 (소량 실행 기준, 대략값) =====")
        for r in est["rows"]:
            print(f"  {r['stage']}: {r['minutes']}분  ({r['note']})")
        print(f"  합계 약 {est['total_minutes']}분")
        print("계속하려면: bash run_vllm.sh full")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
