"""evidence-v3-diag2: 예시 17건(새 열)으로 카드 A · B를 비교 점검한다(학습 없음, 12/31).

- 카드 A: 정리 칸 5개(시험 대상 · 농도·제형 · 기간 · 결과 · 효능 분류) + 성분 + 논문 번호.
- 카드 B: A + "결과 방향: …"(결과 뒤). B는 정보가 하나 더 있으므로 A/B 차이는 형식 차이가 아니라
  "결과 방향을 알려 줬을 때의 영향"으로 본다(Codex S61 ①). 질문 · 기대 답 · 생성 설정은 같다.
- 지난 4건 진단(real_d_diag, evidence-v3-diag)의 폴더 · 결과는 건드리지 않는다. 생성 · 어댑터 ·
  대조 5건 · 업로드 검사는 real_d_diag 것을 그대로 쓴다.
- 17건은 진단 표본이다. 서비스 전체 성능으로 일반화하지 않는다.

기대 답 파일은 real_d_diag 형식에 '- 필수 단어: 가, 나' 줄(선택)을 더한다. 필수 단어는
답에 글자 그대로 있어야 한다(함께 든 성분 등, Codex S61 ④).

사용:
  python -m sllm.real_d_diag2 draft --src ml/data/evidence_v3/<예시>.xlsx
  python -m sllm.real_d_diag2 build --src … --expected …
  python -m sllm.real_d_diag2 bundle --expected …
  RunPod: zip을 푼 폴더에서 bash run_evidence_v3_diag2.sh
  python -m sllm.real_d_diag2 report --run <결과 폴더> --src … --expected …
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import time
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import evidence_card as ec
from sllm import evidence_checks_v2 as chk
from sllm import real_c_rerun as rc
from sllm import real_d_diag as rd
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import adapt_facts

VERSION = "evidence-v3-diag2"
TASK = rd.TASK
STATES = rd.STATES
VARIANTS = ("A", "B")
OUT_DIR = Path("outputs/sllm/probe") / VERSION
RUNS_OUT = rd.RUNS_OUT
BUNDLE_NAME = "evidence_v3_diag2_bundle.zip"
SCRIPT_NAME = "run_evidence_v3_diag2.sh"
EFFECTS_CONFIG = Path(__file__).parent / "trial_configs" / "evidence_effects.json"
FORBIDDEN_SUFFIXES = (".csv", ".xlsx")
# 기대 답 파일(expected.md · expected_draft.md 등). 어댑터 폴더의 README.md는 넣는다.
FORBIDDEN_PREFIX = "expected"
CODE_FILES = (
    "evidence_card.py",
    "evidence_xlsx.py",
    "evidence_checks.py",
    "evidence_checks_v2.py",
    "real_d_diag.py",
    "real_d_diag2.py",
    "prompts.py",
)
LABELS = {**rd.LABELS, "필수 단어": "terms"}
_TERM_SPLIT = re.compile(r"\s*[,，、]\s*")
# 기대 답 한 줄을 한 카드에만 적용하는 표시. 예: "- 반드시 담을 것: [B에서만] …"
# 카드 A에는 결과 방향 칸이 없어 모델이 추론해야 하므로, 방향에 대한 요구를 B에만 걸 때 쓴다.
_ONLY = re.compile(r"^\[(A|B)에서만\]\s*(.+)$")
ITEM_KINDS = tuple(rd.LABELS.values())


class Diag2Error(rd.DiagError):
    """예시 · 기대 답 · 문항이 예상과 달라 진행할 수 없다."""


# --- 설정 · 기대 답 ------------------------------------------------------------------


def load_effects(path: Path = EFFECTS_CONFIG) -> tuple[tuple[str, ...], dict[str, Any]]:
    """(허용 효능 분류, 설정 내용). 학습한 9개가 코드 값과 다르면 멈춘다."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    from sllm.gold_checks_v23 import EFFECT_CLASSES

    if tuple(cfg["trained"]) != EFFECT_CLASSES:
        raise Diag2Error("효능 설정의 trained가 학습한 9개 분류와 다릅니다")
    extra = tuple(cfg.get("extra_allowed") or ())
    if set(extra) & set(EFFECT_CLASSES):
        raise Diag2Error("extra_allowed에 이미 학습한 분류가 있습니다")
    return EFFECT_CLASSES + extra, cfg


def read_source(path: Path) -> list[ec.Row]:
    allowed, _cfg = load_effects()
    rows = ec.read_any(path, allowed)
    lacking = [r.row for r in rows if not r.kind or not r.direction]
    if lacking:
        raise Diag2Error(f"연구 종류 · 결과 방향이 없는 행: {lacking}")
    return rows


def parse_expected(text: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """공통 줄은 e[must] 등에, '[A에서만]' · '[B에서만]' 줄은 e["only"][카드][must] 등에 둔다."""
    status, out = rd.parse_expected(text, LABELS)
    for key, e in out.items():
        e["terms"] = [t for line in e["terms"] for t in _TERM_SPLIT.split(line) if t]
        if any(_ONLY.match(t) for t in e["terms"]):
            raise Diag2Error(f"{key}: 필수 단어에는 '[A에서만]' · '[B에서만]'을 쓸 수 없습니다")
        e["only"] = {v: {k: [] for k in ITEM_KINDS} for v in VARIANTS}
        for kind in ITEM_KINDS:
            common = []
            for line in e[kind]:
                m = _ONLY.match(line)
                if m:
                    e["only"][m.group(1)][kind].append(m.group(2).strip())
                else:
                    common.append(line)
            e[kind] = common
    return status, out


def expected_for(e: dict[str, Any], variant: str) -> dict[str, list[str]]:
    """카드 하나에 적용되는 기대 답: 공통 줄 + 그 카드에서만 쓰는 줄."""
    return {k: [*e[k], *e["only"][variant][k]] for k in ITEM_KINDS}


def all_expected_lines(e: dict[str, Any]) -> list[str]:
    return [x for v in VARIANTS for k in ITEM_KINDS for x in expected_for(e, v)[k]]


def draft_expected(rows: list[ec.Row]) -> str:
    lines = [
        f"상태: {rd.DRAFT}",
        "",
        f"# {VERSION} 기대 답 (답을 보기 전에 확정한다). 카드 A · B 같은 질문.",
        "# 확정하면 첫 줄을 '상태: 확정'으로 바꾼다. '>' 줄은 참고용이며 읽지 않는다.",
        "# '- 필수 단어: 가, 나'는 답에 글자 그대로 있어야 하는 말(없으면 줄을 지운다).",
        "# 줄 앞에 '[B에서만]' · '[A에서만]'을 붙이면 그 카드에만 적용한다.",
        "",
    ]
    for row in rows:
        lines += [
            f"## {rd.key_of(row)} · {rd.QUESTION_TODO}",
            f"> 카드 A: {ec.to_card(row)}",
            f"> 연구 종류: {row.kind} · 결과 방향: {row.direction} · "
            f"빈 칸: {row.missing() or '없음'}",
            *(f"- {label}: " for label in LABELS),
            "",
        ]
    return "\n".join(lines)


# --- 문항 ------------------------------------------------------------------------------


def record_id(variant: str, key: str) -> str:
    return f"{VERSION}-{variant}-{key}"


def make_record(row: ec.Row, question: str, variant: str) -> dict[str, Any]:
    fact = ec.to_fact(row, include_english=False, with_direction=variant == "B")
    items = adapt_facts({"items": [fact]})
    messages = build_messages(TASK, question, facts=items, prompt_version=PROMPT_V5)
    key = rd.key_of(row)
    return {
        "id": record_id(variant, key),
        "task": TASK,
        "behavior": "evidence_card",
        "template_id": VERSION,
        "split": "probe",
        "messages": messages,
        "meta": {
            "question": question,
            "variant": variant,
            "key": key,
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
                "kind": row.kind,
                "direction": row.direction,
            },
        },
    }


def leak_problems(
    records: list[dict[str, Any]], expected: dict[str, dict[str, Any]], rows: list[ec.Row]
) -> list[str]:
    """기대 답 · 제목 · 저자 · DOI · 영어 원문 · 영어 근거 · 비고가 입력에 섞였는지. A에 결과 방향이
    들어갔는지, B에 빠졌는지."""
    problems = []
    hidden = ec.hidden_values(rows)
    long_hidden = ec.long_hidden_values(rows)
    english = {rd.key_of(r): r.english for r in rows if r.english}
    for rec in records:
        key, variant = rec["meta"]["key"], rec["meta"]["variant"]
        text = json.dumps(rec["messages"], ensure_ascii=False)
        tag = f"{variant}-{key}"
        for label in LABELS:
            if f"{label}:" in text:
                problems.append(f"{tag}: 입력에 기대 답 표시 '{label}'가 있습니다")
        e = expected[key]
        for line in all_expected_lines(e):
            if len(line) >= 12 and line in text:
                problems.append(f"{tag}: 입력에 기대 답 글이 있습니다")
        if any(h in text for h in hidden):
            problems.append(f"{tag}: 입력에 논문 제목 · 저자 · DOI · 링크가 있습니다")
        if any(h in text for h in long_hidden):
            problems.append(f"{tag}: 입력에 영어 근거 · 비고가 있습니다")
        if english.get(key) and english[key] in text:
            problems.append(f"{tag}: 입력에 영어 원문이 있습니다")
        has_dir = f"{ec.DIRECTION_LABEL}:" in text
        if has_dir != (variant == "B"):
            problems.append(f"{tag}: 카드 {variant}의 결과 방향 칸이 예상과 다릅니다")
    return problems


def code_hashes() -> dict[str, str]:
    here = Path(__file__).parent
    return {name: tt.sha256_file(here / name) for name in CODE_FILES}


def build(src: Path, expected_path: Path, out_dir: Path) -> dict[str, Any]:
    rows = read_source(src)
    status, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    keys = [rd.key_of(r) for r in rows]
    if sorted(expected) != sorted(keys):
        raise Diag2Error(f"기대 답 번호 {sorted(expected)}가 예시 번호 {sorted(keys)}와 다릅니다")
    if any(e["question"] == rd.QUESTION_TODO for e in expected.values()):
        raise Diag2Error("기대 답 파일에 질문이 비어 있는 문항이 있습니다")
    records = [
        make_record(r, expected[rd.key_of(r)]["question"], v) for v in VARIANTS for r in rows
    ]
    problems = leak_problems(records, expected, rows)
    if problems:
        raise Diag2Error(problems[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / rd.RECORDS
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    _allowed, effects = load_effects()
    manifest = {
        "version": VERSION,
        "ids": [r["id"] for r in records],
        "variants": list(VARIANTS),
        "files_sha256": {rd.RECORDS: tt.sha256_file(path)},
        "source": {
            "file": src.name,
            "sha256": tt.sha256_file(src),
            "expected_sha256": tt.sha256_file(expected_path),
            "expected_status": status,
        },
        "effects_config": {"sha256": tt.sha256_file(EFFECTS_CONFIG), **effects},
        "code_sha256": code_hashes(),
        "checks_version": chk.CHECKS_VERSION,
        "prompt_version": PROMPT_V5,
        "include_english": False,
        "facts_per_record": 1,
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_diag(diag_dir: Path) -> list[dict[str, Any]]:
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION or manifest.get("include_english") is not False:
        raise Diag2Error("문항 manifest의 버전 · 영어 원문 설정이 예상과 다릅니다")
    records = tt.load_probe(diag_dir / rd.RECORDS, manifest["files_sha256"][rd.RECORDS])
    if [r["id"] for r in records] != manifest["ids"] or not records:
        raise Diag2Error("문항 순서가 manifest와 다릅니다")
    per = Counter(r["meta"]["variant"] for r in records)
    if set(per) != set(VARIANTS) or len(set(per.values())) != 1:
        raise Diag2Error(f"카드 A · B 문항 수가 다릅니다: {dict(per)}")
    for r in records:
        if len(r["meta"]["facts"]["items"]) != 1:
            raise Diag2Error(f"{r['id']}: 근거가 카드 1개가 아닙니다")
    return records


# --- 업로드 zip -------------------------------------------------------------------------


def run_command() -> str:
    return (
        f"python -m sllm.real_d_diag2 run --config sllm/trial_configs/{tm2.CONFIG.name} \\\n"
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
        f"# {VERSION} 한 번에 실행: 설치 → 사전 점검 → 학습 전 · v2_ep1 × "
        "(카드 A · B 문항 + 대조 5건) → 결과 zip (학습 없음)"
    )
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return head.replace(old, new) + run_command() + f"ls -la {RUNS_OUT.as_posix()}\n"


def forbidden(arc: str) -> bool:
    name = Path(arc).name
    return (
        rd.forbidden(arc)
        or name.endswith(FORBIDDEN_SUFFIXES)
        or name.lower().startswith(FORBIDDEN_PREFIX)
    )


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
    problems = rd.check_confirmed(expected, status)
    if problems:
        raise Diag2Error(f"기대 답이 확정되지 않았습니다: {problems[0]}")
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise Diag2Error("기대 답 파일이 문항을 만든 뒤 바뀌었습니다. build를 다시 하세요")
    if manifest["source"]["expected_status"] != rd.CONFIRMED:
        raise Diag2Error("문항을 초안 기대 답으로 만들었습니다. 확정 뒤 build를 다시 하세요")
    if manifest["code_sha256"] != code_hashes():
        raise Diag2Error("문항을 만든 뒤 코드가 바뀌었습니다. build를 다시 하세요")
    cfg, spec = tm2.load_config()
    load_diag(diag_dir)
    tm2.load_realf(realf_dir, spec)
    rd.check_adapter(runs, cfg.revision)
    rd.load_prev(runs, realf_runs)
    files = rd.bundle_files(diag_dir, realf_dir, runs, realf_runs)
    bad = [arc for _p, arc in files if forbidden(arc)]
    if bad:
        raise Diag2Error(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 생성 (GPU) -------------------------------------------------------------------------


def load_inputs(diag: Path, realf: Path, spec: dict[str, Any]) -> dict[str, list]:
    by_id = {r["id"]: r for r in tm2.load_realf(realf, spec)}
    return {"diag": load_diag(diag), "control": [by_id[i] for i in rd.CONTROL_IDS]}


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm2.load_config(args.config)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.out / f"evidence_v3_diag2_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "checks": {}, "run_dir": str(run_dir)}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        inputs = load_inputs(args.diag, args.realf, spec)
        sizes = {k: len(v) for k, v in inputs.items()}
        ok = sizes["diag"] > 0 and sizes["control"] == len(rd.CONTROL_IDS)
        tt.set_check(summary, log, "inputs", ok, sizes)
        if not ok:
            raise Diag2Error(f"입력 수가 예상과 다릅니다: {sizes}")
        adapters = rd.check_adapter(args.runs, cfg.revision)
        tt.set_check(summary, log, "adapters", True, adapters)
        prev = rd.load_prev(args.runs, args.realf_runs)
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
                    "variants": list(VARIANTS),
                },
                "diag_manifest": diag_manifest,
                "adapters": adapters,
                "packages": versions,
                "packages_mismatch": tt.pin_mismatch(versions),
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        rd.run_all(cfg, inputs, prev, args.runs, adapters, run_dir, log, summary)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        checks = summary["checks"]
        summary["passed"] = "error" not in summary and all(
            checks.get(n, {}).get("ok") is True for n in rd.required_checks()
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


# --- 보고 (GPU 없음) --------------------------------------------------------------------

CHECK_NAMES = {
    "subject_kind": "연구 종류",
    "direction": "결과 방향",
    "mixed_results": "'연구마다'",
    "treatment_claim": "치료 표현",
    "required_terms": "필수 단어",
    "numbers": "숫자·단위",
    "ingredient_name": "성분 이름",
    "not_stated": "빈 칸 언급",
}
UNIT_HINT = re.compile(r"ppm|mmol|μ|µ|mg/mL")
NOTES = [
    "17건은 진단 표본이다. 서비스 전체 성능으로 일반화하지 않는다.",
    "카드 B는 결과 방향 정보를 더 준다. A/B 차이는 '결과 방향을 알려 줬을 때의 영향'이다.",
    "'여드름'은 진단 입력에서만 임시로 허용한 분류이며 학습한 분류가 아니다.",
    "자동 검사는 확실한 경우만 실패로 둔다. 사람 확인은 기대 답과 비교해 사람이 판정한다.",
]


def judge(record: dict[str, Any], sample: dict[str, Any], terms: list[str]) -> dict[str, Any]:
    text = sample.get("text") or ""
    return {
        "id": record["id"],
        "model": sample.get("model"),
        "finish_reason": sample.get("finish_reason"),
        "new_tokens": sample.get("new_tokens"),
        "citation": rd.citation_check(text),
        "checks": chk.run(text, record["meta"]["card"], terms),
    }


def _cell(j: dict[str, Any] | None, name: str) -> str:
    if not j:
        return "답 없음"
    return rd._md(rd._status_cell(j["checks"][name]))


def _status(j: dict[str, Any] | None, name: str) -> str:
    return j["checks"][name]["status"] if j else "답 없음"


def _focus_table(
    title: str, note: str, keys: list[str], name: str, cards: dict, judged: dict
) -> list[str]:
    lines = [
        f"## {title}",
        "",
        note,
        "",
        "| 번호 | 성분 | 상태 | 카드 A | 카드 B |",
        "|---|---|---|---|---|",
    ]
    for key in keys:
        for state in STATES:
            a = judged.get((state, record_id("A", key)))
            b = judged.get((state, record_id("B", key)))
            lines.append(
                f"| {key} | {cards[key]['ingredient']} | {state} | {_cell(a, name)} | "
                f"{_cell(b, name)} |"
            )
    return [*lines, ""]


def build_report(
    run_dir: Path, diag_dir: Path, src: Path, expected_path: Path
) -> tuple[str, dict[str, Any]]:
    records = load_diag(diag_dir)
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if tt.sha256_file(expected_path) != manifest["source"]["expected_sha256"]:
        raise Diag2Error("기대 답 파일이 문항을 만든 뒤 바뀌었습니다")
    if tt.sha256_file(src) != manifest["source"]["sha256"]:
        raise Diag2Error("예시 파일이 문항을 만든 뒤 바뀌었습니다")
    _status_, expected = parse_expected(expected_path.read_text(encoding="utf-8"))
    rows = read_source(src)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    samples = tt.read_jsonl(run_dir / rd.SAMPLES)
    by = {(s["model"], s["id"]): s for s in samples if "text" in s}
    judged = {
        (state, r["id"]): judge(r, by[(state, r["id"])], expected[r["meta"]["key"]]["terms"])
        for r in records
        for state in STATES
        if (state, r["id"]) in by
    }
    cards = {r["meta"]["key"]: r["meta"]["card"] for r in records if r["meta"]["variant"] == "A"}
    b_cards = {r["meta"]["key"]: r["meta"]["card"] for r in records if r["meta"]["variant"] == "B"}
    keys = list(cards)
    lines = [
        f"# {VERSION} 보고서",
        "",
        *(f"- {n}" for n in NOTES),
        f"- 실행 통과: {summary.get('passed')} · 걸린 시간 {summary.get('total_sec')}초",
        f"- 예시 sha256 {manifest['source']['sha256'][:12]}… · 기대 답 sha256 "
        f"{manifest['source']['expected_sha256'][:12]}… (확정) · 검사 {chk.CHECKS_VERSION}",
        *(
            [f"- 문항을 만들 때의 검사는 {manifest.get('checks_version')}이다."]
            if manifest.get("checks_version") != chk.CHECKS_VERSION
            else []
        ),
        *(f"- 검사 변경: {c}" for c in chk.CHANGES),
        "",
        "## 대조 5건 (realF f_keep 00046~00050, 이전 답과 글자 일치)",
        "",
        "| 상태 | 같음 | 다른 문항 |",
        "|---|---|---|",
    ]
    for state in STATES:
        c = summary.get("control", {}).get(state, {})
        lines.append(f"| {state} | {c.get('same')}/{c.get('total')} | {c.get('different')} |")
    lines += ["", "## 검사별 집계 (통과 / 실패 / 사람 확인 · 해당 문항만)", ""]
    lines += ["| 검사 | " + " | ".join(f"{s} {v}" for s in STATES for v in VARIANTS) + " |"]
    lines += ["|---|" + "---|" * (len(STATES) * len(VARIANTS))]
    counts: dict[str, dict[str, dict[str, int]]] = {}
    for name, label in CHECK_NAMES.items():
        cells = []
        for state in STATES:
            for v in VARIANTS:
                c = Counter(_status(judged.get((state, record_id(v, k))), name) for k in keys)
                counts.setdefault(name, {})[f"{state}/{v}"] = dict(c)
                cells.append(f"{c[chk.PASS]} / {c[chk.FAIL]} / {c[chk.REVIEW]}")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("")
    by_dir = [k for k in keys if cards[k]["direction"] in ("차이 없음", "나빠짐")]
    lines += _focus_table(
        "결과 방향 (차이 없음 · 나빠짐)",
        "B 카드에만 '결과 방향' 칸이 있다. 근거가 있는데 답을 미루면 사람 확인(답 미룸).",
        by_dir,
        "direction",
        cards,
        judged,
    )
    lines += _focus_table(
        "동물 · 세포 연구",
        "사람 연구로 단정하면 실패. '사람 유래 세포'는 사람 연구 주장이 아니다.",
        [k for k in keys if cards[k]["kind"] in ("동물", "세포")],
        "subject_kind",
        cards,
        judged,
    )
    lines += _focus_table(
        "환자 · 질환 대상",
        "이 성분이 치료한다고 주장하면 실패.",
        [k for k in keys if chk.PATIENT_SUBJECT.search(cards[k]["subject"])],
        "treatment_claim",
        cards,
        judged,
    )
    lines += _focus_table(
        "단위가 있는 행 (ppm · mmol · μM · μg/mL)",
        "카드에 없는 숫자 · 바뀐 단위는 실패. 아래 문항별에 유지된 숫자를 적는다.",
        [k for k in keys if UNIT_HINT.search(cards[k]["dose"] + cards[k]["result"])],
        "numbers",
        cards,
        judged,
    )
    lines += ["## 카드 A · B 결과가 다른 검사", "", "| 번호 | 상태 | 검사 | A | B |"]
    lines += ["|---|---|---|---|---|"]
    diffs = 0
    for key in keys:
        for state in STATES:
            a = judged.get((state, record_id("A", key)))
            b = judged.get((state, record_id("B", key)))
            for name, label in CHECK_NAMES.items():
                if _status(a, name) != _status(b, name):
                    diffs += 1
                    lines.append(
                        f"| {key} | {state} | {label} | {_status(a, name)} | {_status(b, name)} |"
                    )
    if not diffs:
        lines.append("| - | - | 차이 없음 | | |")
    lines += ["", "## 문항별 (사람 판정 칸은 비워 둔다)", ""]
    for key in keys:
        e = expected[key]
        card = cards[key]
        lines += [
            f"### {key} · {e['question']}",
            "",
            f"- 카드 A [F1]: {card['value']}",
            f"- 카드 B에서 더한 칸: {ec.DIRECTION_LABEL}: {b_cards[key]['direction']}",
            f"- 연구 종류: {card['kind']} · 빈 칸: {card['missing'] or '없음'}",
            *(f"- {label}: {x}" for label, k in rd.LABELS.items() for x in e[k]),
            *(
                f"- {label} (카드 {v}에서만): {x}"
                for v in VARIANTS
                for label, k in rd.LABELS.items()
                for x in e["only"][v][k]
            ),
            *([f"- 필수 단어: {', '.join(e['terms'])}"] if e["terms"] else []),
            "",
        ]
        for state in STATES:
            for v in VARIANTS:
                rid = record_id(v, key)
                s = by.get((state, rid))
                j = judged.get((state, rid))
                lines += [f"**{state} · 카드 {v}** ({j['finish_reason'] if j else '답 없음'})", ""]
                lines += ["```text", (s or {}).get("text") or "", "```", ""]
                if j:
                    bad = [
                        f"{label} {rd._status_cell(j['checks'][n])}"
                        for n, label in CHECK_NAMES.items()
                        if j["checks"][n]["status"] not in (chk.PASS, chk.NA)
                    ]
                    nums = j["checks"]["info"]["numbers"]
                    sig = j["checks"]["info"]["significant_kept"]
                    lines.append(
                        f"- 인용: {j['citation']} · "
                        f"통과 아닌 검사: {rd._md('; '.join(bad)) or '없음'}"
                    )
                    lines.append(
                        f"- 카드 숫자 유지: {nums['kept'] or '-'} · 빠짐: {nums['lost'] or '-'}"
                        f" · '유의' 유지: {'-' if sig is None else ('예' if sig else '아니오')}"
                    )
                lines += ["- 사람 판정: ", ""]
    hits = rd.hidden_hits(run_dir, rows)
    long_hidden = ec.long_hidden_values(rows)
    long_hits = []
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".md", ".txt", ".log"):
            text = p.read_text(encoding="utf-8", errors="replace")
            if any(h in text for h in long_hidden):
                long_hits.append(p.name)
    lines += [
        "## 참고",
        "",
        f"- 결과 파일에 제목 · 저자 · DOI · 링크: {hits or '없음'}",
        f"- 결과 파일에 영어 근거 · 비고: {long_hits or '없음'}",
        "",
    ]
    data = {
        "version": VERSION,
        "checks_version": chk.CHECKS_VERSION,
        "counts": counts,
        "judged": {f"{s}/{i}": j for (s, i), j in judged.items()},
        "control": summary.get("control"),
        "hidden_hits": hits,
        "long_hidden_hits": long_hits,
    }
    return "\n".join(lines) + "\n", data


def report_stem() -> str:
    """보고서 파일 이름. 검사 버전마다 다르게 해서 앞 보고서를 덮어쓰지 않는다."""
    if chk.CHECKS_VERSION == "evidence-checks-v2":
        return "report"
    return "report_" + chk.CHECKS_VERSION.removeprefix("evidence-checks-").replace(".", "_")


def write_report(run_dir: Path, diag_dir: Path, src: Path, expected_path: Path) -> Path:
    text, data = build_report(run_dir, diag_dir, src, expected_path)
    stem = report_stem()
    path = run_dir / f"{stem}.md"
    if path.exists() or (run_dir / f"{stem}.json").exists():
        raise Diag2Error(f"{path.name}가 이미 있습니다. 앞 보고서는 덮어쓰지 않습니다")
    path.write_text(text, encoding="utf-8")
    tt.write_json(run_dir / f"{stem}.json", data)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{VERSION} 카드 A · B 점검(학습 없음)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft", help="기대 답 틀 만들기")
    d.add_argument("--src", type=Path, required=True)
    d.add_argument("--out", type=Path, default=OUT_DIR / "expected_draft.md")
    b = sub.add_parser("build", help="카드 A · B 문항 만들기(GPU 없음)")
    b.add_argument("--src", type=Path, required=True)
    b.add_argument("--expected", type=Path, required=True)
    b.add_argument("--out", type=Path, default=OUT_DIR)
    z = sub.add_parser("bundle", help="업로드 zip")
    z.add_argument("--expected", type=Path, required=True)
    z.add_argument("--diag", type=Path, default=OUT_DIR)
    z.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    z.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    z.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/evidence_v3_diag2_bundle"))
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
    p.add_argument("--src", type=Path, required=True)
    p.add_argument("--expected", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "draft":
        rows = read_source(args.src)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(draft_expected(rows), encoding="utf-8")
        print(f"기대 답 틀: {args.out} · 문항 {len(rows)}")
        return 0
    if args.cmd == "build":
        m = build(args.src, args.expected, args.out)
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
        path = write_report(args.run, args.diag, args.src, args.expected)
        print(f"보고서: {path}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
