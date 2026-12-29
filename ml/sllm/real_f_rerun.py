"""probe-v0.2-realF: 실제 근거 15건을 학습 데이터와 같은 F번호로 바꿔 다시 푼다 (12/29 사용자 요청).

학습은 하지 않는다. main-v0.1에서 저장한 어댑터 2개(1 epoch · 2 epoch)와 학습 전 4B로
15건만 생성한다.

판 3가지 (Codex S42 ①③):
- long: 원래 긴 ID 그대로(대조군 재실행). main-v0.1 결과와 글자 일치 수로 재현성을 본다.
- f_keep: 근거 순서는 그대로, 번호만 [F1] … 로 바꾼다(번호 효과만 보는 주 비교).
- f_shuffle: 학습 데이터처럼 순서를 섞은 뒤 F1부터 번호를 매긴다(사용자 요청 판).
F번호는 '학습 데이터와 같은 형식'이다. 현재 서비스는 긴 ID(paper:성분:논문:해시)를 그대로 넘긴다.

만들기 (로컬, GPU 없음):
    python -m sllm.real_f_rerun build --probe outputs/sllm/probe/probe-v0.2/probe.jsonl \
        --out outputs/sllm/probe/probe-v0.2-realF
업로드 zip (어댑터 포함):
    python -m sllm.real_f_rerun bundle --realf outputs/sllm/probe/probe-v0.2-realF \
        --main-run outputs/sllm/main_runs/<main-v0.1 결과 폴더> --out outputs/sllm/realF_bundle
RunPod: zip을 푼 폴더에서 bash run_realF.sh
보고 (로컬, GPU 없음):
    python -m sllm.real_f_rerun report --run <realF 결과 폴더> \
        --realf outputs/sllm/probe/probe-v0.2-realF --main-run <main-v0.1 결과 폴더>

지키는 것:
- 기존 probe-v0.2 · 가상 45건은 바꾸지 않는다. 새 폴더에 15건만 쓴다.
  대응표(mapping.json)는 로컬에만 두고 업로드 zip에 넣지 않는다. test.jsonl은 열지도 넣지도 않는다.
- 바꾼 판은 번호 · 순서 말고 글자가 같아야 한다(근거마다 일대일로 값 · 종류 · 출처 비교).
- 생성 설정은 main-v0.1과 같다(같은 설정 파일 · revision · 4bit · greedy · 최대 512토큰). 모델의
  generation_config는 기록만 한다.
- 실제 근거 15건은 정답이 없고 base-real · main-v0.1에서 이미 본 자료다. 형식 · 인용 오류와 경고만
  비교한다. 독립 평가가 아니다.
"""

from __future__ import annotations

import argparse
import copy
import gc
import hashlib
import json
import random
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import main_report as mr
from sllm import train_main as tm
from sllm import train_trial as tt

VERSION = "probe-v0.2-realF"
SOURCE_SHA256 = "ae32604e7f72f711d2f35c391f35cfc39cd6ee2e2511dbeb9fa27be651974a6c"
REAL_COUNT = 15
SEED = 42
VARIANTS = ("long", "f_keep", "f_shuffle")
VARIANT_KO = {
    "orig": "긴 ID · main-v0.1 원 결과",
    "long": "긴 ID · 이번 재실행",
    "f_keep": "F번호 · 원래 순서",
    "f_shuffle": "F번호 · 섞은 순서",
}
KEYS = ("orig", *VARIANTS)
STATES = tm.STATES
MAIN_RUN = "main-v0.1_synth-v0.2_seed42_20261229T070057Z"
ADAPTERS = {
    "ep1": ("adapter_ep1_step270",
            "e68f518da3d20aaf93f863b001f096694435a344a2aaf07218125f0f8489f80a"),
    "ep2": ("adapter_ep2_step540",
            "eeb9765102f4a9b26da6a5b5df1d0967e4eea6e75f723843b22552f85476c6ee"),
}  # fmt: skip
OPEN, CLOSE = "<data>\n", "\n</data>"
BUNDLE_NAME = "realF_bundle.zip"
REQUIRED_CHECKS = ("bundle", "inputs", "adapters", "adapter_reloaded_ep1",
                   "adapter_reloaded_ep2", "generated")  # fmt: skip
GEN_KEYS = ("do_sample", "temperature", "top_p", "top_k", "repetition_penalty",
            "no_repeat_ngram_size", "max_new_tokens", "eos_token_id", "pad_token_id")  # fmt: skip


class RealFError(ValueError):
    pass


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


# --- 만들기 (GPU 없음) -------------------------------------------------------------


def split_data(content: str) -> tuple[str, dict[str, Any], str]:
    """사용자 메시지를 (앞, <data> JSON, 뒤)로 나눈다. 다시 쓴 JSON이 원문과 같아야 한다."""
    a, b = content.find(OPEN), content.rfind(CLOSE)
    if a < 0 or b < a:
        raise RealFError("<data> 칸이 없습니다")
    raw = content[a + len(OPEN) : b]
    data = json.loads(raw)
    if _dump(data) != raw:
        raise RealFError("<data>를 다시 쓴 글자가 원문과 다릅니다(형식이 달라 바꿀 수 없음)")
    return content[: a + len(OPEN)], data, content[b:]


def fact_order(record: dict[str, Any], variant: str, ids: list[str]) -> list[str]:
    order = list(ids)
    if variant == "f_shuffle":
        random.Random(f"realF:{SEED}:{record['id']}").shuffle(order)
    return order


def _strip_id(fact: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in fact.items() if k != "fact_id"}


def _renamed(facts: list[dict[str, Any]], order: list[str], fmap: dict[str, str]) -> list[dict]:
    by_id = {f["fact_id"]: f for f in facts}
    return [{**by_id[old], "fact_id": fmap[old]} for old in order]


def rename(record: dict[str, Any], variant: str) -> tuple[dict[str, Any], dict[str, str]]:
    """한 문항을 판에 맞게 바꾼다. (새 문항, {F번호: 긴 ID}). long은 표시만 붙인다."""
    if variant not in VARIANTS:
        raise RealFError(f"모르는 판입니다: {variant}")
    new = copy.deepcopy(record)
    new["meta"]["probe"]["variant"] = variant
    new["meta"]["probe"]["variant_version"] = VERSION
    if variant == "long":
        return new, {}
    head, data, tail = split_data(record["messages"][1]["content"])
    ids = [f["fact_id"] for f in data["facts"]]
    if len(set(ids)) != len(ids):
        raise RealFError(f"{record['id']}: 근거 번호가 겹칩니다")
    order = fact_order(record, variant, ids)
    fmap = {old: f"F{k}" for k, old in enumerate(order, 1)}
    citable = set(data["citable_fact_ids"])
    data["facts"] = _renamed(data["facts"], order, fmap)
    data["citable_fact_ids"] = [fmap[old] for old in order if old in citable]
    new["messages"][1]["content"] = head + _dump(data) + tail
    items = new["meta"]["facts"]["items"]
    if sorted(f["fact_id"] for f in items) != sorted(ids):
        raise RealFError(f"{record['id']}: meta.facts와 메시지 근거가 다릅니다")
    new["meta"]["facts"]["items"] = _renamed(items, order, fmap)
    expected = new["meta"]["expected"]
    for key in ("allowed_fact_ids", "used_fact_ids"):
        if expected.get(key):
            expected[key] = [fmap[old] for old in expected[key]]
    problems = check_rename(record, new, fmap)
    if problems:
        raise RealFError(f"{record['id']} {variant}: {problems[0]}")
    return new, {f: old for old, f in fmap.items()}


def check_rename(old: dict[str, Any], new: dict[str, Any], fmap: dict[str, str]) -> list[str]:
    """번호 · 순서 말고 바뀐 글자가 없는지 본다(근거마다 일대일)."""
    problems = []
    if old["messages"][0] != new["messages"][0]:
        problems.append("system 메시지가 바뀌었습니다")
    oh, od, ot = split_data(old["messages"][1]["content"])
    nh, nd, nt = split_data(new["messages"][1]["content"])
    if (oh, ot) != (nh, nt):
        problems.append("<data> 밖 글자가 바뀌었습니다")
    if set(od) != set(nd):
        problems.append("<data> 칸 이름이 바뀌었습니다")
    pairs = [(od["facts"], nd["facts"]), (old["meta"]["facts"]["items"],
                                         new["meta"]["facts"]["items"])]  # fmt: skip
    for before, after in pairs:
        got = {f["fact_id"]: _strip_id(f) for f in after}
        for f in before:
            if got.get(fmap[f["fact_id"]]) != _strip_id(f):
                problems.append(f"{f['fact_id']} → {fmap[f['fact_id']]} 값이 다릅니다")
    if [f["fact_id"] for f in nd["facts"]] != [f"F{k}" for k in range(1, len(fmap) + 1)]:
        problems.append("F번호가 F1부터 차례가 아닙니다")
    dumped = json.dumps({"messages": new["messages"], "facts": new["meta"]["facts"],
                         "expected": new["meta"]["expected"]}, ensure_ascii=False)  # fmt: skip
    left = [old_id for old_id in fmap if old_id in dumped]
    if left:
        problems.append(f"긴 ID가 남았습니다: {left[0]}")
    old_rest = {k: v for k, v in old["meta"].items() if k not in ("facts", "expected", "probe")}
    new_rest = {k: v for k, v in new["meta"].items() if k not in ("facts", "expected", "probe")}
    if old_rest != new_rest:
        problems.append("meta의 다른 칸이 바뀌었습니다")
    return problems


def real_records(records: list[dict[str, Any]], count: int = REAL_COUNT) -> list[dict[str, Any]]:
    real = [r for r in records if r["meta"]["probe"]["source"] == "real"]
    if len(real) != count:
        raise RealFError(f"실제 근거 문항이 {count}건이 아닙니다: {len(real)}건")
    return real


def build(probe: Path, out_dir: Path, pinned: str | None = SOURCE_SHA256,
          count: int = REAL_COUNT) -> dict[str, Any]:  # fmt: skip
    records = tt.load_probe(probe, pinned)
    real = real_records(records, count)
    out_dir.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, dict[str, dict[str, str]]] = {}
    kept_order = 0
    files = {}
    for variant in VARIANTS:
        rows = []
        mapping[variant] = {}
        for r in real:
            new, fmap = rename(r, variant)
            rows.append(new)
            if fmap:
                mapping[variant][r["id"]] = fmap
            if variant == "f_shuffle":
                ids = [f["fact_id"] for f in split_data(r["messages"][1]["content"])[1]["facts"]]
                kept_order += fact_order(r, variant, ids) == ids
        path = out_dir / f"probe_{variant}.jsonl"
        path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows),
                        encoding="utf-8")  # fmt: skip
        files[path.name] = tt.sha256_file(path)
    mapping = {k: v for k, v in mapping.items() if v}
    tt.write_json(out_dir / "mapping.json", mapping)
    manifest = {
        "version": VERSION,
        "source": str(probe.name),
        "source_sha256": tt.sha256_file(probe),
        "items": len(real),
        "ids": [r["id"] for r in real],
        "variants": {v: VARIANT_KO[v] for v in VARIANTS},
        "files_sha256": files,
        "shuffle_seed": f"random.Random('realF:{SEED}:' + 문항 id)",
        "shuffle_kept_order": kept_order,
        "note": "F번호는 학습 데이터와 같은 형식이다. 현재 서비스는 긴 ID를 그대로 넘긴다. "
        "mapping.json(F번호 → 긴 ID)은 로컬에만 둔다. 가상 45건과 기존 probe-v0.2는 그대로다.",
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_variants(realf: Path) -> dict[str, list[dict[str, Any]]]:
    manifest = json.loads((realf / "manifest.json").read_text(encoding="utf-8"))
    out = {}
    for variant in VARIANTS:
        name = f"probe_{variant}.jsonl"
        out[variant] = tt.load_probe(realf / name, manifest["files_sha256"][name])
        if [r["id"] for r in out[variant]] != manifest["ids"]:
            raise RealFError(f"{name}의 문항 순서가 manifest와 다릅니다")
    return out


# --- 업로드 zip (GPU 없음) ---------------------------------------------------------


def run_script(main_run: str = MAIN_RUN) -> str:
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = "# probe-v0.2-realF 한 번에 실행: 설치 → 사전 점검 → 15건 × 3판 × 3시점 생성 → 결과 zip"
    head = head.replace(old, new + " (학습 없음)")
    return head + (
        "python -m sllm.real_f_rerun run --config sllm/trial_configs/main-v0.1_4b_2ep.json \\\n"
        f"  --realf outputs/sllm/probe/{VERSION} \\\n"
        f"  --main-run outputs/sllm/main_runs/{main_run} \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        "  --out outputs/sllm/realF_runs\n"
        "ls -la outputs/sllm/realF_runs\n"
    )


def bundle_files(realf: Path, main_run: Path) -> list[tuple[Path, str]]:
    """코드 · 설정 · 3판 질문 · 어댑터 2개. mapping.json · test.jsonl은 넣지 않는다."""
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    files.append((tm.CONFIG, f"ml/sllm/trial_configs/{tm.CONFIG.name}"))
    for name in [f"probe_{v}.jsonl" for v in VARIANTS] + ["manifest.json"]:
        files.append((realf / name, f"ml/outputs/sllm/probe/{VERSION}/{name}"))
    for folder, _sha in ADAPTERS.values():
        for p in sorted((main_run / folder).iterdir()):
            files.append((p, f"ml/outputs/sllm/main_runs/{main_run.name}/{folder}/{p.name}"))
    names = [Path(arc).name for _p, arc in files]
    if "test.jsonl" in names or "mapping.json" in names:
        raise RealFError("업로드 zip에 test.jsonl · mapping.json이 들어가면 안 됩니다")
    return files


def check_adapters(main_run: Path) -> dict[str, Any]:
    detail = {}
    for label, (folder, sha) in ADAPTERS.items():
        got = tt.sha256_file(main_run / folder / tt.ADAPTER_FILE)
        if got != sha:
            raise RealFError(f"{label} 어댑터 가중치 해시가 고정값과 다릅니다")
        config = json.loads((main_run / folder / "main_config.json").read_text(encoding="utf-8"))
        if config.get("main_version") != tm.MAIN_VERSION:
            raise RealFError(f"{label} 어댑터가 {tm.MAIN_VERSION}이 아닙니다")
        detail[label] = {
            "folder": folder,
            "weights_sha256": got,
            "adapter_config_sha256": tt.sha256_file(main_run / folder / "adapter_config.json"),
            "revision": config["settings"]["revision"],
            "chat_template_sha256": config["data"]["chat_template_sha256"],
        }
    return detail


def make_bundle(realf: Path, main_run: Path, out_dir: Path) -> Path:
    load_variants(realf)
    check_adapters(main_run)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(realf, main_run)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr("run_realF.sh", run_script(main_run.name))
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", _dump(listing))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


def verify_bundle(listing_path: Path) -> dict[str, Any]:
    """업로드 뒤 파일마다 해시를 다시 본다(어댑터 설정 · 가중치 포함)."""
    listing = json.loads(listing_path.read_text(encoding="utf-8"))
    root = listing_path.parent
    bad = [arc for arc, sha in listing.items() if tt.sha256_file(root / arc) != sha]
    if bad:
        raise RealFError(f"업로드 파일 해시가 다릅니다: {bad[0]}")
    return {"files": len(listing)}


# --- 생성 (GPU) ---------------------------------------------------------------------


def generation_config(model: Any, max_new_tokens: int) -> dict[str, Any]:
    full = model.generation_config.to_dict()
    return {"passed_by_code": {"max_new_tokens": max_new_tokens, "do_sample": False},
            "model_generation_config": {k: full.get(k) for k in GEN_KEYS},
            "full": full}  # fmt: skip


def _expected(adapter_dir: Path) -> dict[str, Any]:
    from safetensors.torch import load_file

    return {tt.lora_key(k): v for k, v in load_file(adapter_dir / tt.ADAPTER_FILE).items()}


def run_all(cfg, variants, main_run: Path, adapters: dict[str, Any], run_dir, log, summary):
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    device = torch.device("cuda")
    dtype = tt.resolve_dtype(cfg.compute_dtype)
    counts: dict[str, int] = {}

    def solve(model, state):
        for variant in VARIANTS:
            path = run_dir / f"samples_{variant}.jsonl"
            rows = tm.generate_all(model, tokenizer, variants[variant], cfg, device, state, path,
                                   log)  # fmt: skip
            counts[f"{state}/{variant}"] = len(rows)

    print("[1/4] 베이스 모델 불러오기 (4bit, main-v0.1과 같은 설정)")
    tokenizer, base = tt.load_base(cfg, dtype)
    base.eval()
    summary["generation_config"] = generation_config(base, cfg.max_new_tokens)
    template = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if template != adapters["ep1"]["chat_template_sha256"]:
        raise ValueError("토크나이저 채팅 템플릿이 main-v0.1 때와 다릅니다")
    print("[2/4] 학습 전 15건 × 3판")
    solve(base, "base")
    print("[3/4] 1 epoch 어댑터 15건 × 3판")
    folder = main_run / ADAPTERS["ep1"][0]
    tuned = tm._attach(base, folder, "ep1", _expected(folder), summary, log)
    solve(tuned, "ep1")
    del tuned, base
    gc.collect()
    torch.cuda.empty_cache()
    print("[4/4] 2 epoch 어댑터 15건 × 3판 (새 베이스)")
    _, base = tt.load_base(cfg, dtype)
    base.eval()
    folder = main_run / ADAPTERS["ep2"][0]
    tuned = tm._attach(base, folder, "ep2", _expected(folder), summary, log)
    solve(tuned, "ep2")
    want = {f"{s}/{v}": REAL_COUNT for s in STATES for v in VARIANTS}
    tt.set_check(summary, log, "generated", counts == want, counts)


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm.load_config(args.config)
    run_dir = args.out / f"realF_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬 실행)"
        tt.set_check(summary, log, "bundle", True, detail)
        variants = load_variants(args.realf)
        tt.set_check(summary, log, "inputs", True, {v: len(r) for v, r in variants.items()})
        adapters = check_adapters(args.main_run)
        same_rev = all(a["revision"] == cfg.revision for a in adapters.values())
        tt.set_check(summary, log, "adapters", same_rev, adapters)
        if not same_rev:
            raise RealFError("어댑터의 revision이 설정과 다릅니다")
        versions = tt.package_versions()
        tt.write_json(run_dir / "config.json", {
            "version": VERSION, "main_version": tm.MAIN_VERSION, "spec": spec,
            "settings": {"model": cfg.model, "revision": cfg.revision,
                         "max_new_tokens": cfg.max_new_tokens, "compute_dtype": cfg.compute_dtype,
                         "generation": "greedy · thinking off · 복구 없음(main-v0.1과 같음)"},
            "variants": VARIANT_KO, "adapters": adapters, "packages": versions,
            "packages_mismatch": tt.pin_mismatch(versions),
            "created_at": datetime.now(UTC).isoformat(),
        })  # fmt: skip
        run_all(cfg, variants, args.main_run, adapters, run_dir, log, summary)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        checks = summary["checks"]
        summary["passed"] = "error" not in summary and all(
            checks.get(n, {}).get("ok") is True for n in REQUIRED_CHECKS)  # fmt: skip
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
    return 0 if summary["passed"] else 1


# --- 보고 (GPU 없음) ----------------------------------------------------------------


def load_rows(path: Path, ids: list[str], label: str) -> dict[str, dict[str, dict[str, Any]]]:
    """{시점: {문항 id: 생성 줄}}. 시점마다 정확히 이 15건이어야 한다."""
    out: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in STATES}
    for row in tt.read_jsonl(path):
        if row.get("id") not in ids:
            continue
        if "error" in row:
            raise RealFError(f"{label} {row['model']} {row['id']} 생성 오류: {row['error']}")
        if row["id"] in out[row["model"]]:
            raise RealFError(f"{label} {row['model']} {row['id']}가 두 번 있습니다")
        out[row["model"]][row["id"]] = row
    for s in STATES:
        if sorted(out[s]) != sorted(ids):
            raise RealFError(f"{label} {s}가 {len(out[s])}건입니다({len(ids)}건이어야 함)")
    return out


def _flags(j: dict[str, Any]) -> str:
    bad = []
    if j["finish_reason"] == "length":
        bad.append("512 잘림")
    elif not j["format_ok"]:
        bad.append(f"형식({j['error']})")
    if j["unknown_ids"]:
        bad.append(f"없는 번호 {j['unknown_ids']}")
    if j["outside_numbers"]:
        bad.append(f"근거 밖 숫자 {[m['value'] for m in j['outside_numbers']]}")
    return " · ".join(bad) or "✓"


def _speed(rows: dict[str, dict[str, Any]]) -> str:
    tok = sum(r["new_tokens"] for r in rows.values())
    sec = sum(r["generate_sec"] for r in rows.values())
    return f"{tok / sec:.1f}" if sec else "-"


def build_report(run: Path, realf: Path, main_run: Path) -> tuple[dict[str, Any], dict[str, str]]:
    variants = load_variants(realf)
    ids = [r["id"] for r in variants["long"]]
    records = {"orig": variants["long"], **variants}
    samples = {"orig": load_rows(main_run / "probe_samples.jsonl", ids, "main-v0.1")}
    for v in VARIANTS:
        samples[v] = load_rows(run / f"samples_{v}.jsonl", ids, v)
    judged = {k: {s: {r["id"]: mr.judge(r, samples[k][s][r["id"]]) for r in records[k]}
                  for s in STATES} for k in KEYS}  # fmt: skip
    mapping = json.loads((realf / "mapping.json").read_text(encoding="utf-8"))
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    tasks = [t for t in mr.TASKS if any(r["task"] == t for r in records["long"])]

    def count(k, s, task, test):
        rows = [judged[k][s][r["id"]] for r in records["long"] if task in (None, r["task"])]
        return f"{sum(1 for j in rows if test(j))}/{len(rows)}"

    metrics = {
        "형식 통과": lambda j: j["format_ok"],
        "없는 번호 인용": lambda j: bool(j["unknown_ids"]),
        "근거 밖 숫자": lambda j: bool(j["outside_numbers"]),
        "512토큰 잘림": lambda j: j["finish_reason"] == "length",
    }
    lines = [
        f"# 실제 근거 15건 — 긴 ID와 F번호 비교 ({VERSION})",
        "",
        "학습 없음. main-v0.1 어댑터(1 epoch · 2 epoch)와 학습 전 4B로 15건만 다시 풀었다.",
        "생성 설정은 main-v0.1과 같다. F번호는 '학습 데이터와 같은 형식'이다",
        "(현재 서비스는 긴 ID를 넘긴다). 실제 근거 15건은 정답이 없고 이미 본 자료라",
        "독립 평가가 아니다. 형식 · 인용 오류와 경고만 센다. 같은 설정이라도 실행마다 글자가",
        "조금 다를 수 있다(긴 ID 재실행 열과 원 결과 열을 함께 본다).",
        "",
        "| 판 | 뜻 |",
        "|---|---|",
        *[
            f"| {VARIANT_KO[k]} | {d} |"
            for k, d in (
                ("orig", "main-v0.1 실행의 결과(probe-v0.2 원문)"),
                ("long", "같은 긴 ID를 이번 실행에서 다시 생성(대조군)"),
                ("f_keep", "근거 순서 그대로, 번호만 F1… (번호 효과)"),
                ("f_shuffle", "학습 데이터처럼 순서를 섞고 F1…"),
            )
        ],  # fmt: skip
        "",
    ]
    data: dict[str, Any] = {"tables": {}, "judged": judged, "mapping": mapping}
    for name, test in metrics.items():
        head = ["task", "시점", *[VARIANT_KO[k] for k in KEYS]]
        rows = [[mr.TASK_KO[t] if t else "전체", mr.STATE_KO[s],
                 *[count(k, s, t, test) for k in KEYS]]
                for t in (*tasks, None) for s in STATES]  # fmt: skip
        data["tables"][name] = rows
        lines += [f"## {name}", "", *mr._md(head, rows), ""]
    same = {s: sum(samples["orig"][s][i]["text"] == samples["long"][s][i]["text"] for i in ids)
            for s in STATES}  # fmt: skip
    data["reproduced"] = same
    lines += ["## 재현성 (긴 ID: 원 결과와 이번 재실행의 글자 일치)", "",
              *mr._md(["시점", "글자까지 같은 답"],
                      [[mr.STATE_KO[s], f"{same[s]}/{len(ids)}"] for s in STATES]), ""]  # fmt: skip
    lines += ["## 문항별 (✓ = 형식 통과 · 없는 번호 · 근거 밖 숫자 · 잘림 없음)", ""]
    head = ["문항", "task", "시점", *[VARIANT_KO[k] for k in KEYS]]
    rows = [[i[-5:], mr.TASK_KO[r["task"]], mr.STATE_KO[s],
             *[_flags(judged[k][s][i]) for k in KEYS]]
            for r in records["long"] for i in [r["id"]] for s in STATES]  # fmt: skip
    lines += [*mr._md(head, rows), ""]
    lines += ["## 1초당 출력 토큰 (출력 토큰 합 ÷ 생성 초 합, 프롬프트 읽는 시간 포함)", ""]
    speed = [[mr.STATE_KO[s], *[_speed(samples[k][s]) for k in KEYS]] for s in STATES]
    data["tokens_per_sec"] = speed
    lines += [*mr._md(["시점", *[VARIANT_KO[k] for k in KEYS]], speed), ""]
    gen = summary.get("generation_config", {})
    lines += ["## 생성 설정 (반복을 막는 값 확인)", "",
              "코드가 넘기는 값: max_new_tokens 512, do_sample False.",
              "아래는 모델 generation_config의 값이다",
              "(greedy라 temperature · top_p · top_k는 쓰이지 않는다. repetition_penalty · "
              "no_repeat_ngram_size는 greedy에서도 쓰인다).", "",
              *mr._md(["항목", "값"], [[k, json.dumps(v, ensure_ascii=False)] for k, v in
                                      gen.get("model_generation_config", {}).items()]),
              ""]  # fmt: skip
    consult = [r for r in records["long"] if r["task"] == "ingredient_consult"]
    lines += ["## 성분 상담 5건 (00046~00050) — F번호 판 세 시점 답 원문", ""]
    for r in consult:
        i = r["id"]
        lines += [f"### {i} · {r['meta']['probe']['real_kind']}", "",
                  f"질문: {r['meta']['question']}", ""]  # fmt: skip
        for v in ("f_keep", "f_shuffle"):
            pairs = ", ".join(f"{f}={old}" for f, old in mapping[v][i].items())
            lines += [f"**{VARIANT_KO[v]}** 대응표: {pairs}", ""]
            for s in STATES:
                j = judged[v][s][i]
                lines += [f"{mr.STATE_KO[s]} — {_flags(j)}", *mr._quote(samples[v][s][i]["text"]),
                          ""]  # fmt: skip
    files = {
        "realF_report.md": "\n".join(lines) + "\n",
        "real15_side_by_side_F_shuffle.md": _side(records, samples, judged, mapping, "f_shuffle"),
        "real15_side_by_side_F_keep.md": _side(records, samples, judged, mapping, "f_keep"),
    }
    return data, files


def _side(records, samples, judged, mapping, variant) -> str:
    body = mr.side_by_side(records[variant], samples[variant], judged[variant])
    head = (
        f"> {VARIANT_KO[variant]} 판({VERSION}). "
        "근거 번호 대응표(F번호 → 긴 ID)는 각 문항 아래에 적었다.\n\n"
    )
    for i, fmap in mapping[variant].items():
        table = ", ".join(f"{f}={old}" for f, old in fmap.items())
        marker = f"## {i} ·"
        at = body.find(marker)
        end = body.find("\n", at)
        body = body[: end + 1] + f"\n대응표: {table}\n" + body[end + 1 :]
    return head + body


def write_report(run: Path, realf: Path, main_run: Path) -> dict[str, Any]:
    data, files = build_report(run, realf, main_run)
    tt.write_json(run / "realF_report.json", data)
    for name, text in files.items():
        (run / name).write_text(text, encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="probe-v0.2-realF (학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build", help="F번호 판 만들기 (GPU 없음)")
    p.add_argument("--probe", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("bundle", help="RunPod 업로드 zip (어댑터 포함, GPU 없음)")
    p.add_argument("--realf", type=Path, required=True)
    p.add_argument("--main-run", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("run", help="15건 × 3판 × 3시점 생성 (GPU)")
    p.add_argument("--config", type=Path, default=tm.CONFIG)
    p.add_argument("--realf", type=Path, required=True)
    p.add_argument("--main-run", type=Path, required=True)
    p.add_argument("--bundle-files", type=Path)
    p.add_argument("--out", type=Path, default=Path("outputs/sllm/realF_runs"))
    p = sub.add_parser("report", help="긴 ID · F번호 비교 보고 (GPU 없음)")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--realf", type=Path, required=True)
    p.add_argument("--main-run", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "build":
        print(json.dumps(build(args.probe, args.out), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "bundle":
        print(make_bundle(args.realf, args.main_run, args.out))
        return 0
    if args.cmd == "report":
        write_report(args.run, args.realf, args.main_run)
        print(f"보고 저장: {args.run}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
