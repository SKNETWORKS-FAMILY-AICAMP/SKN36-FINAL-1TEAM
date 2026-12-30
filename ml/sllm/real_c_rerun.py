"""probe-v0.2-realC: 실제 근거 성분 상담 5건의 literature 근거를 한국어 정리 칸으로 바꿔 다시 푼다.

학습은 하지 않는다. 사람이 쓴 정리 칸 파일(cards.md, git 제외 outputs/에만 둔다)을 읽어
probe-v0.2-realF의 F번호 원래 순서 판(f_keep) 00046~00050에서 literature 근거 글만 바꾼다.
질문 · 근거 순서 · F번호 · ingredient_profile · 시스템 프롬프트는 그대로다.

pod 실행 한 번에 두 가지를 푼다.
- 다섯 상태(학습 전 · 1차 1 · 2 epoch · 2차 1 · 2 epoch) × (정리 칸 5건 + 대조용 F번호 판 5건).
  대조 5건은 기존 답과 글자까지 같은지 보는 재현 확인이다.
- 반복 막기 시험: 2차 1 · 2 epoch × (A repetition_penalty 1.1 · B no_repeat_ngram_size 6) ×
  (probe-v0.2 60문항 + F번호 15건). 설정 없음 칸은 main-v0.2 실행 답을 다시 쓴다.

생성은 main-v0.1 · v0.2와 같다(greedy · thinking off · max_new_tokens 512 · 복구 없음).
A · B는 같은 생성 함수에 해당 인자 하나만 더한다. 실제 문장은 코드에 넣지 않는다.

사용:
  python -m sllm.real_c_rerun build    # 정리 칸 판 만들기(GPU 없음)
  python -m sllm.real_c_rerun bundle   # 업로드 zip(어댑터 4개 포함)
  python -m sllm.real_c_rerun run ...  # pod에서(GPU)
"""

from __future__ import annotations

import argparse
import copy
import gc
import hashlib
import json
import re
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

VERSION = "probe-v0.2-realC"
IDS = tuple(f"probe-v0.2-probe-{n:05d}" for n in range(46, 51))
CARDS_NAME = "cards.md"
REALC_FILE = "probe_realC.jsonl"
LITERATURE, PROFILE = "literature", "ingredient_profile"
STATES = ("base", "v1_ep1", "v1_ep2", "v2_ep1", "v2_ep2")
V01_RUN = "main-v0.1_synth-v0.2_seed42_20261229T070057Z"
V02_RUN = "main-v0.2_synth-v0.2-r4_seed42_20261230T000359Z"
# 상태: (실행 폴더, 어댑터 폴더, 가중치 sha256, main_version)
ADAPTERS = {
    "v1_ep1": (
        V01_RUN,
        "adapter_ep1_step270",
        "e68f518da3d20aaf93f863b001f096694435a344a2aaf07218125f0f8489f80a",
        "main-v0.1",
    ),
    "v1_ep2": (
        V01_RUN,
        "adapter_ep2_step540",
        "eeb9765102f4a9b26da6a5b5df1d0967e4eea6e75f723843b22552f85476c6ee",
        "main-v0.1",
    ),
    "v2_ep1": (
        V02_RUN,
        "adapter_ep1_step270",
        "a5fcbf488d30cd62375d16d6bf896c7804ef9c4be45a279899db6d19ecc923b9",
        "main-v0.2",
    ),
    "v2_ep2": (
        V02_RUN,
        "adapter_ep2_step540",
        "84d9a18cce46905474507310e8ad5eced19dc59f45a9e9d2be46744c998f3859",
        "main-v0.2",
    ),
}
REP_STATES = ("v2_ep1", "v2_ep2")
# 두 값을 모두 적어 섞이지 않게 한다. 설정 없음 = 모델 기본값(null → 1.0 · 0)과 같다.
REP = {
    "A": {"repetition_penalty": 1.1, "no_repeat_ngram_size": 0},
    "B": {"repetition_penalty": 1.0, "no_repeat_ngram_size": 6},
}
NONE = "none"
REP_SETS = ("probe", "realF")
SAMPLES_C = "samples_realC.jsonl"
CONTROL_F = "control_f_keep5.jsonl"
BUNDLE_NAME = "realC_bundle.zip"
SCRIPT_NAME = "run_realC.sh"
FORBIDDEN = ("test.jsonl", "mapping.json", CARDS_NAME)
OUT_DIR = Path("outputs/sllm/probe") / VERSION
REALF_DIR = Path("outputs/sllm/probe") / tm2.REALF_NAME
PROBE_DIR = Path("outputs/sllm/probe") / tm2.PROBE_NAME
RUNS_DIR = Path("outputs/sllm/main_runs")
WORKSPACE = Path("/workspace")
REALF_RUNS_DIR = Path("outputs/sllm/realF_runs")
REALF_RUN = "realF_20261229T084806Z"
# 대조 5건의 기존 답: 상태 → (파일 종류, 그 파일 안 model 값). 파일은 sha256을 고정한다.
PREV = {
    "realF": (
        f"{REALF_RUN}/samples_f_keep.jsonl",
        "4145c15cfa37792322d0c62d226b0e4e656cea57be8e3c7eb9730ab411ff6d5e",
    ),
    "v02": (
        f"{V02_RUN}/{tm2.REALF_SAMPLES}",
        "75c105404905874454355922c64761a96bec49673932b25a73f920a9dd4e1d3c",
    ),
}
PREV_STATE = {
    "base": ("realF", "base"),
    "v1_ep1": ("realF", "ep1"),
    "v1_ep2": ("realF", "ep2"),
    "v2_ep1": ("v02", "ep1"),
    "v2_ep2": ("v02", "ep2"),
}


class RealCError(ValueError):
    """정리 칸 파일 · 입력 · 어댑터가 예상과 달라 진행할 수 없다."""


def rep_file(setting: str, which: str) -> str:
    return f"rep_{setting}_{which}.jsonl"


def required_checks() -> tuple[str, ...]:
    return (
        "bundle",
        "inputs",
        "adapters",
        *(f"adapter_reloaded_{s}" for s in ADAPTERS),
        "generated",
    )


# --- 정리 칸 파일 읽기 (GPU 없음) ------------------------------------------------------

_HEAD = re.compile(r"^## (\d{5}) · (.+)$")
_FACT = re.compile(r"^- \[(F\d+)\] \((\w+)\)")
_EXPECT = "기대하는 답:"


def parse_cards(text: str) -> dict[str, dict[str, Any]]:
    """{끝 5자리: {question, facts: {F번호: (kind, 글)}, expected, notes}}. 글은 그대로 둔다."""
    out: dict[str, dict[str, Any]] = {}
    lines = text.splitlines()
    cur: dict[str, Any] | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        head = _HEAD.match(line)
        if head:
            cur = {"question": head.group(2).strip(), "facts": {}, "expected": None, "notes": []}
            if head.group(1) in out:
                raise RealCError(f"정리 칸 파일에 {head.group(1)}이 두 번 있습니다")
            out[head.group(1)] = cur
        elif cur is not None and (fact := _FACT.match(line)):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            if j >= len(lines) or lines[j].strip() != "```text":
                raise RealCError(f"[{fact.group(1)}] 다음에 ```text 블록이 없습니다")
            k = j + 1
            while k < len(lines) and lines[k].strip() != "```":
                k += 1
            if k >= len(lines):
                raise RealCError(f"[{fact.group(1)}] 블록이 닫히지 않았습니다")
            if fact.group(1) in cur["facts"]:
                raise RealCError(f"[{fact.group(1)}]이 한 문항에 두 번 있습니다")
            cur["facts"][fact.group(1)] = (fact.group(2), "\n".join(lines[j + 1 : k]))
            i = k
        elif cur is not None and line.startswith(_EXPECT):
            cur["expected"] = line[len(_EXPECT) :].strip()
        elif cur is not None and line.startswith("주의:"):
            cur["notes"].append(line.strip())
        i += 1
    return out


# --- 정리 칸 판 만들기 (GPU 없음) ------------------------------------------------------


def _facts_of(record: dict[str, Any]) -> list[dict[str, Any]]:
    return record["meta"]["facts"]["items"]


def replace_record(record: dict[str, Any], card: dict[str, Any]) -> tuple[dict, list[str]]:
    """literature 근거 글만 정리 칸 글로 바꾼 새 문항과 바꾼 F번호."""
    if card["question"] != record["meta"]["question"]:
        raise RealCError(f"{record['id']}: 정리 칸 파일의 질문이 문항과 다릅니다")
    facts = {f["fact_id"]: f for f in _facts_of(record)}
    if set(card["facts"]) != set(facts):
        raise RealCError(
            f"{record['id']}: 정리 칸의 F번호 {sorted(card['facts'])}가 "
            f"문항 {sorted(facts)}와 다릅니다"
        )
    new_values: dict[str, str] = {}
    for fid, (kind, text) in card["facts"].items():
        if kind != facts[fid]["kind"]:
            raise RealCError(f"{record['id']} {fid}: 종류 {kind} ≠ 문항 {facts[fid]['kind']}")
        if kind == LITERATURE:
            if not text.strip():
                raise RealCError(f"{record['id']} {fid}: 정리 칸 글이 비었습니다")
            new_values[fid] = text
        elif text != facts[fid]["value"]:
            raise RealCError(f"{record['id']} {fid}: 그대로여야 할 {kind} 글이 문항과 다릅니다")
    new = copy.deepcopy(record)
    for fact in _facts_of(new):
        if fact["fact_id"] in new_values:
            fact["value"] = new_values[fact["fact_id"]]
    user = next(m for m in new["messages"] if m["role"] == "user")
    head, data, tail = rf.split_data(user["content"])
    for fact in data["facts"]:
        if fact["fact_id"] in new_values:
            fact["value"] = new_values[fact["fact_id"]]
    user["content"] = head + rf._dump(data) + tail
    return new, sorted(new_values)


def _diff(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        keys = sorted(set(a) | set(b))
        return [d for k in keys for d in _diff(a.get(k), b.get(k), f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [
            d
            for n, (x, y) in enumerate(zip(a, b, strict=True))
            for d in _diff(x, y, f"{path}[{n}]")
        ]
    return [] if a == b else [path]


def check_replaced(old: dict[str, Any], new: dict[str, Any], changed: list[str]) -> list[str]:
    """바뀐 곳이 literature 근거 글(meta와 <data> 두 곳)뿐인지. 문제 목록을 돌려준다."""
    idx = [n for n, f in enumerate(_facts_of(old)) if f["fact_id"] in changed]
    ui = next(n for n, m in enumerate(old["messages"]) if m["role"] == "user")
    allowed = {f".meta.facts.items[{n}].value" for n in idx} | {f".messages[{ui}].content"}
    problems = [f"허용 밖 변경 {p}" for p in _diff(old, new) if p not in allowed]
    _h1, d_old, _t1 = rf.split_data(old["messages"][ui]["content"])
    _h2, d_new, _t2 = rf.split_data(new["messages"][ui]["content"])
    inner = {f".facts[{n}].value" for n in idx}
    problems += [f"<data> 안 허용 밖 변경 {p}" for p in _diff(d_old, d_new) if p not in inner]
    if _h1 != _h2 or _t1 != _t2:
        problems.append("<data> 밖 사용자 메시지가 바뀌었습니다")
    if [f["fact_id"] for f in _facts_of(old)] != [f["fact_id"] for f in _facts_of(new)]:
        problems.append("근거 순서 · F번호가 바뀌었습니다")
    lit = {f["fact_id"] for f in _facts_of(old) if f["kind"] == LITERATURE}
    if set(changed) != lit:
        problems.append(f"바뀐 F번호 {changed}가 literature 전체 {sorted(lit)}와 다릅니다")
    return problems


def build(realf_dir: Path, cards: Path, out_dir: Path) -> dict[str, Any]:
    """f_keep 5건을 정리 칸 판으로 바꿔 out_dir에 쓴다. cards는 out_dir/cards.md로 복사한다."""
    _cfg, spec = tm2.load_config()
    keep = {r["id"]: r for r in tm2.load_realf(realf_dir, spec)}
    parsed = parse_cards(cards.read_text(encoding="utf-8"))
    if sorted(parsed) != sorted(i[-5:] for i in IDS):
        raise RealCError(f"정리 칸 파일의 문항 {sorted(parsed)}가 00046~00050이 아닙니다")
    records, changed_all, expected = [], {}, {}
    for rid in IDS:
        card = parsed[rid[-5:]]
        if not card["expected"]:
            raise RealCError(f"{rid}: '기대하는 답'이 없습니다")
        new, changed = replace_record(keep[rid], card)
        problems = check_replaced(keep[rid], new, changed)
        if problems:
            raise RealCError(f"{rid}: {problems[0]}")
        records.append(new)
        changed_all[rid] = changed
        expected[rid] = {"expected": card["expected"], "notes": card["notes"]}
    out_dir.mkdir(parents=True, exist_ok=True)
    if cards.resolve() != (out_dir / CARDS_NAME).resolve():
        shutil.copyfile(cards, out_dir / CARDS_NAME)
    path = out_dir / REALC_FILE
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    manifest = {
        "version": VERSION,
        "note": "f_keep 00046~00050의 literature 근거 글만 사람이 쓴 한국어 정리 칸으로 바꿨다. "
        "질문 · 근거 순서 · F번호 · ingredient_profile · 시스템 프롬프트는 그대로다.",
        "ids": list(IDS),
        "source": {"realf_version": spec["realf_version"], "f_keep_sha256": spec["realf_sha256"]},
        "cards_sha256": tt.sha256_file(out_dir / CARDS_NAME),
        "files_sha256": {REALC_FILE: tt.sha256_file(path)},
        "changed_fact_ids": changed_all,
        "changed_count": sum(len(v) for v in changed_all.values()),
        "expected": expected,
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_realc(realc_dir: Path, realf_dir: Path, spec: dict[str, Any]) -> list[dict[str, Any]]:
    """manifest 해시 · 문항 순서 · 원본 대비 변경 범위를 다시 본다."""
    manifest = json.loads((realc_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION or manifest.get("ids") != list(IDS):
        raise RealCError("realC manifest의 버전 · 문항이 예상과 다릅니다")
    if manifest["source"]["f_keep_sha256"] != spec["realf_sha256"]:
        raise RealCError("realC의 원본 f_keep 해시가 설정과 다릅니다")
    records = tt.load_probe(realc_dir / REALC_FILE, manifest["files_sha256"][REALC_FILE])
    if [r["id"] for r in records] != list(IDS):
        raise RealCError("realC 문항 순서가 manifest와 다릅니다")
    keep = {r["id"]: r for r in tm2.load_realf(realf_dir, spec)}
    for r in records:
        problems = check_replaced(keep[r["id"]], r, manifest["changed_fact_ids"][r["id"]])
        if problems:
            raise RealCError(f"{r['id']}: {problems[0]}")
    return records


# --- 업로드 zip (GPU 없음) ---------------------------------------------------------


def run_script() -> str:
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = (
        "# probe-v0.2-realC 한 번에 실행: 설치 → 사전 점검 → 5상태 × 정리 칸 5건(+대조 5건) · "
        "반복 막기 A/B → 결과 zip (학습 없음)"
    )
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return head.replace(old, new) + run_command() + "ls -la outputs/sllm/realC_runs\n"


def run_command() -> str:
    return (
        f"python -m sllm.real_c_rerun run --config sllm/trial_configs/{tm2.CONFIG.name} \\\n"
        f"  --realc outputs/sllm/probe/{VERSION} \\\n"
        f"  --realf outputs/sllm/probe/{tm2.REALF_NAME} \\\n"
        f"  --probe outputs/sllm/probe/{tm2.PROBE_NAME}/probe.jsonl \\\n"
        "  --runs outputs/sllm/main_runs \\\n"
        "  --realf-runs outputs/sllm/realF_runs \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        "  --out outputs/sllm/realC_runs\n"
    )


def bundle_files(
    realc_dir: Path, realf_dir: Path, probe_dir: Path, runs: Path, realf_runs: Path = REALF_RUNS_DIR
) -> list[tuple[Path, str]]:
    """코드 · 설정 2개 · 정리 칸 판 · f_keep · probe · 어댑터 4개. cards.md는 넣지 않는다."""
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (tm2.V01_CONFIG, tm2.CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    for folder, names in (
        (realc_dir, (REALC_FILE, "manifest.json")),
        (realf_dir, (tm2.REALF_FILE, "manifest.json")),
        (probe_dir, ("probe.jsonl", "manifest.json")),
    ):
        for name in names:
            files.append((folder / name, f"ml/outputs/sllm/probe/{folder.name}/{name}"))
    for run, folder, _sha, _ver in ADAPTERS.values():
        for p in sorted((runs / run / folder).iterdir()):
            files.append((p, f"ml/outputs/sllm/main_runs/{run}/{folder}/{p.name}"))
    for kind, (name, _sha) in PREV.items():
        top = "realF_runs" if kind == "realF" else "main_runs"
        files.append((prev_path(kind, runs, realf_runs), f"ml/outputs/sllm/{top}/{name}"))
    bad = [arc for _p, arc in files if Path(arc).name in FORBIDDEN]
    if bad:
        raise RealCError(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    return files


def prev_path(kind: str, runs: Path, realf_runs: Path) -> Path:
    return (realf_runs if kind == "realF" else runs) / PREV[kind][0]


def load_prev(runs: Path, realf_runs: Path) -> dict[str, dict[str, str]]:
    """{상태: {문항 id: 기존 답}} — 대조 5건만. 파일 해시가 고정값과 달라야 멈춘다."""
    texts: dict[str, dict[str, str]] = {}
    for kind, (_name, sha) in PREV.items():
        path = prev_path(kind, runs, realf_runs)
        if tt.sha256_file(path) != sha:
            raise RealCError(f"기존 답 {path.name}이 고정 해시와 다릅니다")
        rows = [r for r in tt.read_jsonl(path) if r.get("id") in IDS]
        for state, (k, model) in PREV_STATE.items():
            if k == kind:
                texts[state] = {r["id"]: r.get("text") for r in rows if r.get("model") == model}
    if any(set(v) != set(IDS) for v in texts.values()) or set(texts) != set(STATES):
        raise RealCError("기존 답에 대조 5건이 모자랍니다")
    return texts


def check_adapters(runs: Path, revision: str | None = None) -> dict[str, Any]:
    detail = {}
    for state, (run, folder, sha, version) in ADAPTERS.items():
        path = runs / run / folder
        got = tt.sha256_file(path / tt.ADAPTER_FILE)
        if got != sha:
            raise RealCError(f"{state} 어댑터 가중치 해시가 고정값과 다릅니다")
        config = json.loads((path / "main_config.json").read_text(encoding="utf-8"))
        if config.get("main_version") != version:
            raise RealCError(f"{state} 어댑터가 {version}이 아닙니다")
        rev = config["settings"]["revision"]
        if revision is not None and rev != revision:
            raise RealCError(f"{state} 어댑터의 revision이 설정과 다릅니다")
        detail[state] = {
            "run": run,
            "folder": folder,
            "weights_sha256": got,
            "adapter_config_sha256": tt.sha256_file(path / "adapter_config.json"),
            "revision": rev,
            "chat_template_sha256": config["data"]["chat_template_sha256"],
        }
    return detail


def make_bundle(
    realc_dir: Path,
    realf_dir: Path,
    probe_dir: Path,
    runs: Path,
    out_dir: Path,
    realf_runs: Path = REALF_RUNS_DIR,
) -> Path:
    cfg, spec = tm2.load_config()
    load_realc(realc_dir, realf_dir, spec)
    tt.load_probe(probe_dir / "probe.jsonl", spec["probe_sha256"])
    check_adapters(runs, cfg.revision)
    load_prev(runs, realf_runs)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(realc_dir, realf_dir, probe_dir, runs, realf_runs)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 생성 (GPU) ---------------------------------------------------------------------


def generate_with(
    model, tokenizer, record, max_new_tokens: int, device, extra: dict[str, Any]
) -> dict[str, Any]:
    """tt.generate_one과 같은 greedy 생성에 반복 막기 인자(extra)만 더한다."""
    import torch

    ids = tt.prompt_ids(tokenizer, record)
    input_ids = torch.tensor([ids], dtype=torch.long, device=device)
    start = time.perf_counter()
    with torch.no_grad():
        output = model.generate(
            input_ids=input_ids,
            attention_mask=torch.ones_like(input_ids),
            max_new_tokens=max_new_tokens,
            do_sample=False,
            **extra,
        )
    new_tokens = output[0][len(ids) :].tolist()
    return {
        "text": tokenizer.decode(new_tokens, skip_special_tokens=True).strip(),
        "finish_reason": tt.finish_reason(new_tokens, tt.eos_ids(model, tokenizer), max_new_tokens),
        "new_tokens": len(new_tokens),
        "generate_sec": round(time.perf_counter() - start, 2),
    }


def generate_rep(model, tokenizer, records, cfg, device, label, setting, path, log) -> int:
    extra = REP[setting]
    for record in records:
        try:
            out = generate_with(model, tokenizer, record, cfg.max_new_tokens, device, extra)
        except Exception as exc:
            error = {
                "model": label,
                "setting": setting,
                "id": record["id"],
                "stage": "generate",
                "error": f"{type(exc).__name__}: {exc}"[:500],
            }
            tt.append_jsonl(path, error)
            log.write({"event": "generate_error", **error})
            raise
        tt.append_jsonl(
            path, {"model": label, "setting": setting, "extra": extra, "id": record["id"], **out}
        )
        print(f"  {label} {setting} {record['id']} {record['behavior']}: {out['finish_reason']}")
    return len(records)


def run_all(cfg, inputs, prev, runs: Path, adapters, run_dir: Path, log, summary) -> None:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    device = torch.device("cuda")
    dtype = tt.resolve_dtype(cfg.compute_dtype)
    counts: dict[str, int] = {}
    control: dict[str, Any] = {}
    summary["control"] = control

    def solve(model, state: str) -> None:
        for name, key in ((SAMPLES_C, "realC"), (CONTROL_F, "control")):
            rows = tm.generate_all(
                model, tokenizer, inputs[key], cfg, device, state, run_dir / name, log
            )
            counts[f"{state}/{key}"] = len(rows)
        diff = [r["id"] for r in rows if r.get("text") != prev[state][r["id"]]]
        control[state] = {"same": len(IDS) - len(diff), "total": len(IDS), "different": diff}
        print(f"  대조 {state}: 기존 답과 글자까지 같음 {len(IDS) - len(diff)}/{len(IDS)}")
        if state in REP_STATES and diff:
            print(f"  {state} 대조가 달라 설정 없음 75건을 다시 풉니다")
            for which in REP_SETS:
                rows = tm.generate_all(
                    model,
                    tokenizer,
                    inputs[which],
                    cfg,
                    device,
                    state,
                    run_dir / rep_file(NONE, which),
                    log,
                )
                counts[f"{state}/{NONE}/{which}"] = len(rows)
        if state in REP_STATES:
            for setting in REP:
                for which in REP_SETS:
                    n = generate_rep(
                        model,
                        tokenizer,
                        inputs[which],
                        cfg,
                        device,
                        state,
                        setting,
                        run_dir / rep_file(setting, which),
                        log,
                    )
                    counts[f"{state}/{setting}/{which}"] = n

    total = len(STATES)
    print(f"[1/{total}] 학습 전 (4bit, main-v0.1 · v0.2와 같은 설정)")
    tokenizer, base = tt.load_base(cfg, dtype)
    base.eval()
    summary["generation_config"] = rf.generation_config(base, cfg.max_new_tokens)
    summary["generation_config"]["repetition_settings"] = REP
    template = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if any(template != a["chat_template_sha256"] for a in adapters.values()):
        raise ValueError("토크나이저 채팅 템플릿이 어댑터 학습 때와 다릅니다")
    summary["prompt_tokens"] = {
        r["id"]: {
            "realC": len(tt.prompt_ids(tokenizer, r)),
            "f_keep": len(tt.prompt_ids(tokenizer, c)),
        }
        for r, c in zip(inputs["realC"], inputs["control"], strict=True)
    }
    config_path = run_dir / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["settings"]["compute_dtype_resolved"] = str(dtype).removeprefix("torch.")
    config["settings"]["quantization"] = "4bit NF4 + double quant"
    config["gpu"] = {"name": torch.cuda.get_device_name(0), "cuda": torch.version.cuda}
    tt.write_json(config_path, config)
    solve(base, "base")
    for n, state in enumerate(ADAPTERS, start=2):
        del base
        gc.collect()
        torch.cuda.empty_cache()
        print(f"[{n}/{total}] {state} 어댑터 (새 베이스)")
        _, base = tt.load_base(cfg, dtype)
        base.eval()
        run, folder, _sha, _ver = ADAPTERS[state]
        path = runs / run / folder
        tuned = tm._attach(base, path, state, rf._expected(path), summary, log)
        solve(tuned, state)
        del tuned
    want = {f"{s}/{k}": len(IDS) for s in STATES for k in ("realC", "control")}
    want |= {f"{s}/{a}/{w}": len(inputs[w]) for s in REP_STATES for a in REP for w in REP_SETS}
    want |= {
        f"{s}/{NONE}/{w}": len(inputs[w])
        for s in REP_STATES
        if control[s]["different"]
        for w in REP_SETS
    }
    tt.set_check(summary, log, "generated", counts == want, counts)


def load_inputs(realc: Path, realf: Path, probe: Path, spec: dict[str, Any]) -> dict[str, list]:
    keep = tm2.load_realf(realf, spec)
    by_id = {r["id"]: r for r in keep}
    return {
        "realC": load_realc(realc, realf, spec),
        "control": [by_id[i] for i in IDS],
        "probe": tt.load_probe(probe, spec["probe_sha256"]),
        "realF": keep,
    }


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm2.load_config(args.config)
    run_dir = args.out / f"realC_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        inputs = load_inputs(args.realc, args.realf, args.probe, spec)
        sizes = {k: len(v) for k, v in inputs.items()}
        ok = sizes == {"realC": 5, "control": 5, "probe": 60, "realF": 15}
        tt.set_check(summary, log, "inputs", ok, sizes)
        if not ok:
            raise RealCError(f"입력 수가 예상과 다릅니다: {sizes}")
        adapters = check_adapters(args.runs, cfg.revision)
        tt.set_check(summary, log, "adapters", True, adapters)
        prev = load_prev(args.runs, args.realf_runs)
        versions = tt.package_versions()
        tt.write_json(
            run_dir / "config.json",
            {
                "version": VERSION,
                "spec": spec,
                "settings": {
                    "model": cfg.model,
                    "revision": cfg.revision,
                    "max_new_tokens": cfg.max_new_tokens,
                    "compute_dtype": cfg.compute_dtype,
                    "generation": "greedy · thinking off · 복구 없음(main-v0.1 · v0.2와 같음)",
                    "repetition_settings": REP,
                    "repetition_states": list(REP_STATES),
                },
                "adapters": adapters,
                "packages": versions,
                "packages_mismatch": tt.pin_mismatch(versions),
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        run_all(cfg, inputs, prev, args.runs, adapters, run_dir, log, summary)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        checks = summary["checks"]
        summary["passed"] = "error" not in summary and all(
            checks.get(n, {}).get("ok") is True for n in required_checks()
        )
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
        copied = copy_result(Path(archive))
        if copied:
            print(f"★ 내려받을 결과 파일: {copied}")
    return 0 if summary["passed"] else 1


def copy_result(archive: Path, workspace: Path = WORKSPACE) -> Path | None:
    """pod에서 결과 zip을 /workspace/RESULT_…zip으로 복사한다(업로드 zip과 헷갈리지 않게)."""
    if not workspace.is_dir():
        return None
    target = workspace / f"RESULT_{archive.name}"
    shutil.copy2(archive, target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="probe-v0.2-realC 정리 칸 판 재실행(학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="정리 칸 판 만들기(GPU 없음)")
    b.add_argument("--cards", type=Path, required=True, help="사람이 쓴 정리 칸 파일")
    b.add_argument("--realf", type=Path, default=REALF_DIR)
    b.add_argument("--out", type=Path, default=OUT_DIR)
    z = sub.add_parser("bundle", help="업로드 zip(어댑터 4개 포함)")
    z.add_argument("--realc", type=Path, default=OUT_DIR)
    z.add_argument("--realf", type=Path, default=REALF_DIR)
    z.add_argument("--probe-dir", type=Path, default=PROBE_DIR)
    z.add_argument("--runs", type=Path, default=RUNS_DIR)
    z.add_argument("--realf-runs", type=Path, default=REALF_RUNS_DIR)
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/realC_bundle"))
    r = sub.add_parser("run", help="pod에서 생성(GPU)")
    r.add_argument("--config", type=Path, default=tm2.CONFIG)
    r.add_argument("--realc", type=Path, default=OUT_DIR)
    r.add_argument("--realf", type=Path, default=REALF_DIR)
    r.add_argument("--probe", type=Path, default=PROBE_DIR / "probe.jsonl")
    r.add_argument("--runs", type=Path, default=RUNS_DIR)
    r.add_argument("--realf-runs", type=Path, default=REALF_RUNS_DIR)
    r.add_argument("--bundle-files", type=Path, default=None)
    r.add_argument("--out", type=Path, default=Path("outputs/sllm/realC_runs"))
    args = parser.parse_args(argv)
    if args.cmd == "build":
        m = build(args.realf, args.cards, args.out)
        print(
            f"정리 칸 판 저장: {args.out} · 문항 {len(m['ids'])} · 바꾼 근거 {m['changed_count']}"
        )
        return 0
    if args.cmd == "bundle":
        path = make_bundle(
            args.realc, args.realf, args.probe_dir, args.runs, args.out, args.realf_runs
        )
        print(f"업로드 zip: {path} · sha256 {tt.sha256_file(path)}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
