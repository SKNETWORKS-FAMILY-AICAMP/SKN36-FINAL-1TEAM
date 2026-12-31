"""evidence-v3-diag: 데이터 담당의 새 논문 카드 예시로 지금 모델을 점검한다(학습 없음, 12/30).

예시 CSV 행마다 C 모양 카드 1개([F1])와 사용자가 확정한 질문으로 성분 상담 문항을 만든다.
성분 소개(ingredient_profile)는 넣지 않는다(변수를 카드 하나로, Codex S58 ②).

pod 실행 한 번에:
- 학습 전 4B · 2차 1 epoch 어댑터(v2_ep1) × (예시 카드 문항 + 대조 realF f_keep 00046~00050)
- 대조 5건은 이전 답(해시 고정 파일)과 글자까지 같은지 본다. 같아도 환경 전체가 같다는 증명은
  아니고, 다르면 진단은 계속하되 차이를 카드 형식 탓으로 단정하지 않는다(Codex S58 ①).
- 생성은 main-v0.2와 같다(같은 설정 파일 · revision · 4bit NF4 · greedy · thinking off · 512).

순서 (사용자 조건 12/30)
1. draft: 기대 답 초안 틀(질문 · 반드시 담을 것 · 쓰면 안 되는 것 · 빼도 되는 것)을 만든다.
2. 사용자가 질문 · 기대 답을 확정하고 첫 줄을 "상태: 확정"으로 바꾼다(답을 보기 전에).
3. build → bundle(확정 · 해시가 맞아야 만든다) → pod에서 run → 로컬에서 report.

지키는 것
- CSV · 기대 답 · 문항 · 결과는 git 제외 위치(ml/data/, ml/outputs/)에만 둔다.
  실제 문장은 코드에 없다.
- 논문 제목 · 저자 · DOI · 링크와 영어 원문은 모델 입력에 넣지 않는다
  (include_english는 끈 채로 고정).
- 기대 답은 모델 입력에 섞이지 않는다(문항에 기대 답 글이 없는지 만들 때 검사).
- 업로드 zip에 CSV · 기대 답 · test.jsonl · mapping.json · cards.md를 넣지 않는다.
- 테스트 120건 · AI Hub는 열지도 쓰지도 않는다.

사용:
  python -m sllm.real_d_diag draft --csv ml/data/<예시>.csv            # 기대 답 틀
  python -m sllm.real_d_diag build --csv … --expected …               # 문항(GPU 없음)
  python -m sllm.real_d_diag bundle --expected … --runs … --realf … --realf-runs …
  RunPod: zip을 푼 폴더에서 bash run_evidence_v3.sh
  python -m sllm.real_d_diag report --run <결과 폴더> --csv … --expected …
"""

from __future__ import annotations

import argparse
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

from sllm import evidence_card as ec
from sllm import evidence_checks as chk
from sllm import gold_checks_v23 as g23
from sllm import real_c_rerun as rc
from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import adapt_facts

VERSION = "evidence-v3-diag"
TASK = "ingredient_consult"
STATES = ("base", "v2_ep1")
CONTROL_IDS = rc.IDS
RECORDS = "diag.jsonl"
SAMPLES = "samples_diag.jsonl"
CONTROL = "control_f_keep5.jsonl"
BUNDLE_NAME = "evidence_v3_bundle.zip"
SCRIPT_NAME = "run_evidence_v3.sh"
OUT_DIR = Path("outputs/sllm/probe") / VERSION
RUNS_OUT = Path("outputs/sllm/evidence_v3_runs")
FORBIDDEN_NAMES = ("test.jsonl", "mapping.json", rc.CARDS_NAME, "expected.md")
FORBIDDEN_SUFFIXES = (".csv",)
CODE_FILES = ("evidence_card.py", "evidence_checks.py", "real_d_diag.py", "prompts.py")

CONFIRMED, DRAFT = "확정", "초안"
LABELS = {"반드시 담을 것": "must", "쓰면 안 되는 것": "must_not", "빼도 되는 것": "may_omit"}
QUESTION_TODO = "(질문을 적어 주세요)"
_STATUS = re.compile(r"^상태:\s*(\S+)\s*$")
_HEAD = re.compile(r"^## (\d{5}) · (.+)$")
_ITEM = re.compile(r"^- ([^:]+):\s*(.*)$")


class DiagError(ValueError):
    """CSV · 기대 답 · 문항 · 어댑터가 예상과 달라 진행할 수 없다."""


# --- 기대 답 파일 -------------------------------------------------------------------


def key_of(row: ec.Row) -> str:
    if not row.row.isdigit():
        raise DiagError(f"번호 '{row.row}'가 숫자가 아닙니다")
    return f"{int(row.row):05d}"


def draft_expected(rows: list[ec.Row]) -> str:
    """기대 답 틀. '>' 줄은 참고(카드)이고 읽을 때 무시한다."""
    lines = [
        f"상태: {DRAFT}",
        "",
        "# evidence-v3-diag 기대 답 (답을 보기 전에 확정한다)",
        "# 확정하면 첫 줄을 '상태: 확정'으로 바꾼다. '>' 줄은 참고용이며 읽지 않는다.",
        "",
    ]
    for row in rows:
        lines += [
            f"## {key_of(row)} · {QUESTION_TODO}",
            f"> 카드: {ec.to_card(row)}",
            f"> 빈 칸: {row.missing() or '없음'}",
            *(f"- {label}: " for label in LABELS),
            "",
        ]
    return "\n".join(lines)


def parse_expected(
    text: str, labels: dict[str, str] = LABELS
) -> tuple[str, dict[str, dict[str, Any]]]:
    """(상태, {번호 5자리: {question, must, must_not, may_omit}}). labels로 항목을 늘릴 수 있다."""
    status = None
    out: dict[str, dict[str, Any]] = {}
    cur: dict[str, Any] | None = None
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.startswith(("#", ">")) and not line.startswith("## "):
            continue
        if status is None:
            m = _STATUS.match(line)
            if not m or m.group(1) not in (CONFIRMED, DRAFT):
                raise DiagError("기대 답 파일 첫 줄은 '상태: 확정' 또는 '상태: 초안'이어야 합니다")
            status = m.group(1)
            continue
        head = _HEAD.match(line)
        if head:
            key, question = head.group(1), head.group(2).strip()
            if key in out:
                raise DiagError(f"기대 답 파일에 {key}가 두 번 있습니다")
            cur = {"question": question, **{v: [] for v in labels.values()}}
            out[key] = cur
            continue
        item = _ITEM.match(line)
        if cur is None or not item or item.group(1).strip() not in labels:
            raise DiagError(f"기대 답 파일 {n}번째 줄을 읽을 수 없습니다")
        if item.group(2).strip():
            cur[labels[item.group(1).strip()]].append(item.group(2).strip())
    if status is None:
        raise DiagError("기대 답 파일이 비었습니다")
    return status, out


def check_confirmed(expected: dict[str, dict[str, Any]], status: str) -> list[str]:
    """확정 전에 고칠 것. 질문 틀이 남았거나 '반드시 담을 것'이 비면 문제."""
    problems = [] if status == CONFIRMED else ["상태가 확정이 아닙니다"]
    for key, e in expected.items():
        if e["question"] == QUESTION_TODO:
            problems.append(f"{key}: 질문이 없습니다")
        if not e["must"]:
            problems.append(f"{key}: '반드시 담을 것'이 비었습니다")
    return problems


# --- 문항 만들기 (GPU 없음) ---------------------------------------------------------


def make_record(row: ec.Row, question: str) -> dict[str, Any]:
    fact = ec.to_fact(row, include_english=False)
    items = adapt_facts({"items": [fact]})
    messages = build_messages(TASK, question, facts=items, prompt_version=PROMPT_V5)
    return {
        "id": f"{VERSION}-{key_of(row)}",
        "task": TASK,
        "behavior": "evidence_card",
        "template_id": VERSION,
        "split": "probe",
        "messages": messages,
        "meta": {
            "question": question,
            "facts": {"items": [fact]},
            "card": {
                "row": row.row,
                "ingredient": row.ingredient,
                "value": fact["value"],
                "subject": row.subject,
                "dose": row.dose,
                "duration": row.duration,
                "result": row.result,
                "effects": list(row.effects),
                "missing": row.missing(),
            },
        },
    }


def leak_problems(
    records: list[dict[str, Any]], expected: dict[str, dict[str, Any]], rows: list[ec.Row]
) -> list[str]:
    """모델 입력에 기대 답 · 제목 · 저자 · DOI · 영어 원문이 섞였는지."""
    problems = []
    hidden = ec.hidden_values(rows)
    english = {key_of(r): r.english for r in rows if r.english}
    for rec in records:
        key = rec["id"].rsplit("-", 1)[1]
        text = json.dumps(rec["messages"], ensure_ascii=False)
        for label in LABELS:
            if label in text:
                problems.append(f"{key}: 입력에 기대 답 표시 '{label}'가 있습니다")
        e = expected[key]
        for line in (*e["must_not"], *e["may_omit"]):
            if len(line) >= 12 and line in text:
                problems.append(f"{key}: 입력에 기대 답 글이 있습니다")
        if any(h in text for h in hidden):
            problems.append(f"{key}: 입력에 논문 제목 · 저자 · DOI · 링크가 있습니다")
        if english.get(key) and english[key] in text:
            problems.append(f"{key}: 입력에 영어 원문이 있습니다")
    return problems


def code_hashes() -> dict[str, str]:
    here = Path(__file__).parent
    return {name: tt.sha256_file(here / name) for name in CODE_FILES}


def build(csv_path: Path, expected_path: Path, out_dir: Path) -> dict[str, Any]:
    rows = ec.read_csv(csv_path)
    status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    keys = [key_of(r) for r in rows]
    if sorted(expected) != sorted(keys):
        raise DiagError(f"기대 답 번호 {sorted(expected)}가 CSV 번호 {sorted(keys)}와 다릅니다")
    if any(e["question"] == QUESTION_TODO for e in expected.values()):
        raise DiagError("기대 답 파일에 질문이 비어 있는 문항이 있습니다")
    records = [make_record(r, expected[key_of(r)]["question"]) for r in rows]
    problems = leak_problems(records, expected, rows)
    if problems:
        raise DiagError(problems[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / RECORDS
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    manifest = {
        "version": VERSION,
        "ids": [r["id"] for r in records],
        "files_sha256": {RECORDS: tt.sha256_file(path)},
        "source": {
            "csv_sha256": tt.sha256_file(csv_path),
            "expected_sha256": tt.sha256_file(expected_path),
            "expected_status": status,
        },
        "code_sha256": code_hashes(),
        "prompt_version": PROMPT_V5,
        "include_english": False,
        "facts_per_record": 1,
        "missing": {r["id"]: r["meta"]["card"]["missing"] for r in records},
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_diag(diag_dir: Path) -> list[dict[str, Any]]:
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION or manifest.get("include_english") is not False:
        raise DiagError("문항 manifest의 버전 · 영어 원문 설정이 예상과 다릅니다")
    records = tt.load_probe(diag_dir / RECORDS, manifest["files_sha256"][RECORDS])
    if [r["id"] for r in records] != manifest["ids"] or not records:
        raise DiagError("문항 순서가 manifest와 다릅니다")
    for r in records:
        if len(r["meta"]["facts"]["items"]) != 1:
            raise DiagError(f"{r['id']}: 근거가 카드 1개가 아닙니다")
    return records


# --- 업로드 zip (GPU 없음) ----------------------------------------------------------


def run_command() -> str:
    return (
        f"python -m sllm.real_d_diag run --config sllm/trial_configs/{tm2.CONFIG.name} \\\n"
        f"  --diag outputs/sllm/probe/{VERSION} \\\n"
        f"  --realf outputs/sllm/probe/{tm2.REALF_NAME} \\\n"
        "  --runs outputs/sllm/main_runs \\\n"
        "  --realf-runs outputs/sllm/realF_runs \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        f"  --out {RUNS_OUT.as_posix()}\n"
    )


def run_script() -> str:
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = (
        "# evidence-v3-diag 한 번에 실행: 설치 → 사전 점검 → 학습 전 · v2_ep1 × "
        "(카드 문항 + 대조 5건) → 결과 zip (학습 없음)"
    )
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return head.replace(old, new) + run_command() + f"ls -la {RUNS_OUT.as_posix()}\n"


def forbidden(arc: str) -> bool:
    name = Path(arc).name
    return name in FORBIDDEN_NAMES or name.endswith(FORBIDDEN_SUFFIXES)


def bundle_files(
    diag_dir: Path, realf_dir: Path, runs: Path, realf_runs: Path
) -> list[tuple[Path, str]]:
    """코드 · 설정 2개 · 카드 문항 · f_keep · v2_ep1 어댑터 · 대조 이전 답 2개."""
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (tm2.V01_CONFIG, tm2.CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    for folder, names in (
        (diag_dir, (RECORDS, "manifest.json")),
        (realf_dir, (tm2.REALF_FILE, "manifest.json")),
    ):
        for name in names:
            files.append((folder / name, f"ml/outputs/sllm/probe/{folder.name}/{name}"))
    run, folder, _sha, _ver = rc.ADAPTERS["v2_ep1"]
    for p in sorted((runs / run / folder).iterdir()):
        files.append((p, f"ml/outputs/sllm/main_runs/{run}/{folder}/{p.name}"))
    for kind in {rc.PREV_STATE[s][0] for s in STATES}:
        name = rc.PREV[kind][0]
        top = "realF_runs" if kind == "realF" else "main_runs"
        files.append((rc.prev_path(kind, runs, realf_runs), f"ml/outputs/sllm/{top}/{name}"))
    bad = [arc for _p, arc in files if forbidden(arc)]
    if bad:
        raise DiagError(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    return files


def check_adapter(runs: Path, revision: str | None = None) -> dict[str, Any]:
    run, folder, sha, version = rc.ADAPTERS["v2_ep1"]
    path = runs / run / folder
    got = tt.sha256_file(path / tt.ADAPTER_FILE)
    if got != sha:
        raise DiagError("v2_ep1 어댑터 가중치 해시가 고정값과 다릅니다")
    config = json.loads((path / "main_config.json").read_text(encoding="utf-8"))
    if config.get("main_version") != version:
        raise DiagError(f"v2_ep1 어댑터가 {version}이 아닙니다")
    rev = config["settings"]["revision"]
    if revision is not None and rev != revision:
        raise DiagError("v2_ep1 어댑터의 revision이 설정과 다릅니다")
    return {
        "v2_ep1": {
            "run": run,
            "folder": folder,
            "weights_sha256": got,
            "adapter_config_sha256": tt.sha256_file(path / "adapter_config.json"),
            "revision": rev,
            "chat_template_sha256": config["data"]["chat_template_sha256"],
        }
    }


def load_prev(runs: Path, realf_runs: Path) -> dict[str, dict[str, str]]:
    """{상태: {대조 id: 이전 답}}. 파일 해시가 고정값과 다르면 멈춘다."""
    texts: dict[str, dict[str, str]] = {}
    for state in STATES:
        kind, model = rc.PREV_STATE[state]
        path = rc.prev_path(kind, runs, realf_runs)
        if tt.sha256_file(path) != rc.PREV[kind][1]:
            raise DiagError(f"이전 답 {path.name}이 고정 해시와 다릅니다")
        rows = tt.read_jsonl(path)
        texts[state] = {
            r["id"]: r.get("text")
            for r in rows
            if r.get("id") in CONTROL_IDS and r.get("model") == model
        }
        if set(texts[state]) != set(CONTROL_IDS):
            raise DiagError(f"{state} 이전 답에 대조 5건이 모자랍니다")
    return texts


def make_bundle(
    expected_path: Path,
    diag_dir: Path,
    realf_dir: Path,
    runs: Path,
    realf_runs: Path,
    out_dir: Path,
) -> Path:
    """기대 답이 확정이고, 문항을 만들 때 쓴 파일과 해시가 같아야 만든다."""
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    problems = check_confirmed(expected, status)
    if problems:
        raise DiagError(f"기대 답이 확정되지 않았습니다: {problems[0]}")
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise DiagError("기대 답 파일이 문항을 만든 뒤 바뀌었습니다. build를 다시 하세요")
    if manifest["source"]["expected_status"] != CONFIRMED:
        raise DiagError("문항을 초안 기대 답으로 만들었습니다. 확정 뒤 build를 다시 하세요")
    cfg, spec = tm2.load_config()
    load_diag(diag_dir)
    tm2.load_realf(realf_dir, spec)
    check_adapter(runs, cfg.revision)
    load_prev(runs, realf_runs)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(diag_dir, realf_dir, runs, realf_runs)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 생성 (GPU) ---------------------------------------------------------------------


def required_checks() -> tuple[str, ...]:
    return ("bundle", "inputs", "adapters", "adapter_reloaded_v2_ep1", "generated")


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
        rows = tm.generate_all(
            model, tokenizer, inputs["diag"], cfg, device, state, run_dir / SAMPLES, log
        )
        counts[f"{state}/diag"] = len(rows)
        rows = tm.generate_all(
            model, tokenizer, inputs["control"], cfg, device, state, run_dir / CONTROL, log
        )
        counts[f"{state}/control"] = len(rows)
        diff = [r["id"] for r in rows if r.get("text") != prev[state][r["id"]]]
        n = len(CONTROL_IDS)
        control[state] = {"same": n - len(diff), "total": n, "different": diff}
        print(f"  대조 {state}: 이전 답과 글자까지 같음 {n - len(diff)}/{n}")

    print("[1/2] 학습 전 (4bit, main-v0.2와 같은 설정)")
    tokenizer, base = tt.load_base(cfg, dtype)
    base.eval()
    summary["generation_config"] = rf.generation_config(base, cfg.max_new_tokens)
    template = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if template != adapters["v2_ep1"]["chat_template_sha256"]:
        raise ValueError("토크나이저 채팅 템플릿이 어댑터 학습 때와 다릅니다")
    summary["prompt_tokens"] = {r["id"]: len(tt.prompt_ids(tokenizer, r)) for r in inputs["diag"]}
    config_path = run_dir / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["settings"]["compute_dtype_resolved"] = str(dtype).removeprefix("torch.")
    config["settings"]["quantization"] = "4bit NF4 + double quant"
    config["gpu"] = {"name": torch.cuda.get_device_name(0), "cuda": torch.version.cuda}
    tt.write_json(config_path, config)
    solve(base, "base")
    del base
    gc.collect()
    torch.cuda.empty_cache()
    print("[2/2] v2_ep1 어댑터 (새 베이스)")
    _, base = tt.load_base(cfg, dtype)
    base.eval()
    run, folder, _sha, _ver = rc.ADAPTERS["v2_ep1"]
    path = runs / run / folder
    tuned = tm._attach(base, path, "v2_ep1", rf._expected(path), summary, log)
    solve(tuned, "v2_ep1")
    want = {f"{s}/{k}": len(inputs[k]) for s in STATES for k in ("diag", "control")}
    tt.set_check(summary, log, "generated", counts == want, counts)


def load_inputs(diag: Path, realf: Path, spec: dict[str, Any]) -> dict[str, list]:
    by_id = {r["id"]: r for r in tm2.load_realf(realf, spec)}
    return {"diag": load_diag(diag), "control": [by_id[i] for i in CONTROL_IDS]}


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm2.load_config(args.config)
    run_dir = args.out / f"evidence_v3_diag_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        inputs = load_inputs(args.diag, args.realf, spec)
        sizes = {k: len(v) for k, v in inputs.items()}
        ok = sizes["diag"] > 0 and sizes["control"] == len(CONTROL_IDS)
        tt.set_check(summary, log, "inputs", ok, sizes)
        if not ok:
            raise DiagError(f"입력 수가 예상과 다릅니다: {sizes}")
        adapters = check_adapter(args.runs, cfg.revision)
        tt.set_check(summary, log, "adapters", True, adapters)
        prev = load_prev(args.runs, args.realf_runs)
        versions = tt.package_versions()
        diag_manifest = json.loads((args.diag / "manifest.json").read_text(encoding="utf-8"))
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
                    "generation": "greedy · thinking off · 복구 없음(main-v0.2와 같음)",
                    "states": list(STATES),
                },
                "diag_manifest": diag_manifest,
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
        copied = rc.copy_result(Path(archive))
        if copied:
            print(f"★ 내려받을 결과 파일: {copied}")
            print("다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate")
    return 0 if summary["passed"] else 1


# --- 보고 (GPU 없음) ----------------------------------------------------------------

V23_NOTE = (
    "기존 검사(gold-checks-v2.3)는 시험 대상을 첫 단어로만, 효능 분류를 하나로만 읽는다. "
    "대상 미기재 · 복수 효능 · '사람'이 맨 앞이 아닌 카드에서는 paper_subject · effect_class · "
    "paper_numbers가 맞지 않을 수 있어 종합 판단에서 뺀다(참고용)."
)
_CITE = re.compile(r"\[([^\[\]\s]+)\]")


def v23_limits(card: dict[str, Any]) -> list[str]:
    out = []
    if card["missing"].get("subject"):
        out.append("시험 대상 미기재")
    if not re.match(r"(사람|동물|세포)", card["subject"]):
        out.append("시험 대상이 사람 · 동물 · 세포로 시작하지 않음")
    if len(card["effects"]) > 1:
        out.append("효능 분류 여러 개")
    if card["missing"].get("dose") or card["missing"].get("duration"):
        out.append("농도 · 기간 미기재")
    return out


def citation_check(text: str) -> str:
    ids = _CITE.findall(text)
    if not ids:
        return "인용 없음"
    bad = sorted(set(ids) - {ec.FACT_ID})
    return f"없는 번호 {bad}" if bad else "통과"


def judge(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    text = sample.get("text") or ""
    card = record["meta"]["card"]
    facts = adapt_facts(record["meta"]["facts"])
    v23 = g23.run(text, facts)
    return {
        "id": record["id"],
        "model": sample.get("model"),
        "finish_reason": sample.get("finish_reason"),
        "new_tokens": sample.get("new_tokens"),
        "citation": citation_check(text),
        "new_checks": chk.run(text, card),
        "v23_reference": {k: v for k, v in v23.items() if v},
        "v23_limits": v23_limits(card),
    }


def hidden_hits(run_dir: Path, rows: list[ec.Row]) -> list[str]:
    """결과 폴더의 글 파일에 제목 · 저자 · DOI · 링크가 있는지(파일 이름만 돌려준다)."""
    hidden = ec.hidden_values(rows)
    hits = []
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".md", ".txt", ".log"):
            text = p.read_text(encoding="utf-8", errors="replace")
            if any(h in text for h in hidden):
                hits.append(p.name)
    return hits


def _status_cell(result: dict[str, Any]) -> str:
    items = "; ".join(result["items"])[:120]
    return f"{result['status']}" + (f" ({items})" if items else "")


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def build_report(
    run_dir: Path, diag_dir: Path, csv_path: Path, expected_path: Path
) -> tuple[str, dict[str, Any]]:
    records = load_diag(diag_dir)
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise DiagError("기대 답 파일이 문항을 만든 뒤 바뀌었습니다")
    if tt.sha256_file(csv_path) != manifest["source"]["csv_sha256"]:
        raise DiagError("CSV가 문항을 만든 뒤 바뀌었습니다")
    _status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    rows = ec.read_csv(csv_path)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    samples = tt.read_jsonl(run_dir / SAMPLES)
    by = {(s["model"], s["id"]): s for s in samples if "text" in s}
    judged = {
        (state, r["id"]): judge(r, by[(state, r["id"])])
        for r in records
        for state in STATES
        if (state, r["id"]) in by
    }
    lines = [
        f"# {VERSION} 보고서",
        "",
        "새 논문 카드 형식의 **사전 점검**이다(학습 없음, 문항 수가 적어 성능 평가가 아니다).",
        "새 검사를 통과해도 뜻이 맞다는 보장은 없다. 뜻은 아래 기대 답과 비교해 사람이 판정한다.",
        "",
        f"- 실행 통과: {summary.get('passed')} · 걸린 시간 {summary.get('total_sec')}초",
        f"- 문항 manifest 코드 해시: {manifest['code_sha256']}",
        f"- CSV sha256 {manifest['source']['csv_sha256'][:12]}… · "
        f"기대 답 sha256 {manifest['source']['expected_sha256'][:12]}… (확정)",
        "",
        "## 대조 5건 (realF f_keep 00046~00050, 이전 답과 글자 일치)",
        "",
        "같아도 환경 전체가 같다는 증명은 아니다. 다르면 차이를 카드 형식 탓으로 단정하지 않는다.",
        "",
        "| 상태 | 같음 | 다른 문항 |",
        "|---|---|---|",
    ]
    for state in STATES:
        c = summary.get("control", {}).get(state, {})
        lines.append(f"| {state} | {c.get('same')}/{c.get('total')} | {c.get('different')} |")
    lines += [
        "",
        "## 새 검사 요약",
        "",
        "| 문항 | 상태 | 끝 | 인용 | 대상 지어내기 | 숫자 | ○○ 쪽 | 빈 칸 언급 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in records:
        for state in STATES:
            j = judged.get((state, r["id"]))
            if not j:
                lines.append(f"| {r['id'][-5:]} | {state} | 답 없음 | | | | | |")
                continue
            n = j["new_checks"]
            lines.append(
                f"| {r['id'][-5:]} | {state} | {j['finish_reason']} | {j['citation']} | "
                f"{_md(_status_cell(n['fabricated_subject']))} | "
                f"{_md(_status_cell(n['fabricated_numbers']))} | "
                f"{', '.join(n['info']['effect_lead']) or '-'} | "
                f"{'예' if n['info']['mentions_missing'] else '아니오'} |"
            )
    lines += ["", "## 문항별 (사람 판정 칸은 비워 둔다)", ""]
    for r in records:
        key = r["id"][-5:]
        e = expected[key]
        card = r["meta"]["card"]
        lines += [
            f"### {key} · {e['question']}",
            "",
            f"- 입력 카드 [F1]: {card['value']}",
            f"- 빈 칸: {card['missing'] or '없음'}",
            *(f"- 반드시 담을 것: {x}" for x in e["must"]),
            *(f"- 쓰면 안 되는 것: {x}" for x in e["must_not"]),
            *(f"- 빼도 되는 것: {x}" for x in e["may_omit"]),
            "",
        ]
        for state in STATES:
            s = by.get((state, r["id"]))
            j = judged.get((state, r["id"]))
            lines += [f"**{state}** ({j['finish_reason'] if j else '답 없음'})", ""]
            lines += ["```text", (s or {}).get("text") or "", "```", ""]
            if j:
                lines.append(f"- 기존 검사(참고, 종합 제외): {j['v23_reference'] or '문제 없음'}")
                lines.append(f"- 기존 검사가 맞지 않을 수 있는 이유: {j['v23_limits'] or '없음'}")
            lines += ["- 사람 판정: ", ""]
    lines += ["## 참고", "", V23_NOTE, ""]
    hits = hidden_hits(run_dir, rows)
    lines.append(f"- 결과 파일에 제목 · 저자 · DOI · 링크: {hits or '없음'}")
    data = {
        "version": VERSION,
        "checks_version": chk.CHECKS_VERSION,
        "judged": {f"{s}/{i}": j for (s, i), j in judged.items()},
        "control": summary.get("control"),
        "hidden_hits": hits,
    }
    return "\n".join(lines) + "\n", data


def write_report(run_dir: Path, diag_dir: Path, csv_path: Path, expected_path: Path) -> Path:
    text, data = build_report(run_dir, diag_dir, csv_path, expected_path)
    path = run_dir / "report.md"
    path.write_text(text, encoding="utf-8")
    tt.write_json(run_dir / "report.json", data)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="evidence-v3-diag 새 논문 카드 점검(학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft", help="기대 답 틀 만들기")
    d.add_argument("--csv", type=Path, required=True)
    d.add_argument("--out", type=Path, default=OUT_DIR / "expected_draft.md")
    b = sub.add_parser("build", help="카드 문항 만들기(GPU 없음)")
    b.add_argument("--csv", type=Path, required=True)
    b.add_argument("--expected", type=Path, required=True)
    b.add_argument("--out", type=Path, default=OUT_DIR)
    z = sub.add_parser("bundle", help="업로드 zip")
    z.add_argument("--expected", type=Path, required=True)
    z.add_argument("--diag", type=Path, default=OUT_DIR)
    z.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    z.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    z.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/evidence_v3_bundle"))
    r = sub.add_parser("run", help="pod에서 생성(GPU)")
    r.add_argument("--config", type=Path, default=tm2.CONFIG)
    r.add_argument("--diag", type=Path, default=OUT_DIR)
    r.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    r.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    r.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    r.add_argument("--bundle-files", type=Path, default=None)
    r.add_argument("--out", type=Path, default=RUNS_OUT)
    p = sub.add_parser("report", help="보고서(GPU 없음)")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--diag", type=Path, default=OUT_DIR)
    p.add_argument("--csv", type=Path, required=True)
    p.add_argument("--expected", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "draft":
        rows = ec.read_csv(args.csv)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(draft_expected(rows), encoding="utf-8")
        print(f"기대 답 틀: {args.out} · 문항 {len(rows)}")
        return 0
    if args.cmd == "build":
        m = build(args.csv, args.expected, args.out)
        print(
            f"문항 저장: {args.out} · {len(m['ids'])}건 · 기대 답 {m['source']['expected_status']}"
        )
        return 0
    if args.cmd == "bundle":
        path = make_bundle(
            args.expected, args.diag, args.realf, args.runs, args.realf_runs, args.out
        )
        print(f"업로드 zip: {path} · sha256 {tt.sha256_file(path)}")
        return 0
    if args.cmd == "report":
        path = write_report(args.run, args.diag, args.csv, args.expected)
        print(f"보고서: {path}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
