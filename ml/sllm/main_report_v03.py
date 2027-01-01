"""4B 3차 본 학습(main-v0.3) 비교 보고. GPU 없이 로컬에서 돈다. 숫자와 원문만 적는다.

실행 (ml 폴더에서):
    python -m sllm.main_report_v03 --run outputs/sllm/main_runs/<main-v0.3 결과 폴더> \
        --v02-root ../../sllm-train-data-v02/ml/outputs/sllm \
        --diag3-run outputs/sllm/evidence_v3_diag3_runs/<diag3 결과 폴더> \
        --src data/evidence_v3/<예시 xlsx> \
        --expected outputs/sllm/probe/evidence-v3-diag3/expected.md

다섯 칸(probe · 실제 근거): 학습 전 / 2차 1 epoch / 2차 2 epoch / 3차 1 epoch / 3차 2 epoch.
- 학습 전: main-v0.1 실행(probe 60) · realF 실행(F번호 15). 2차: main-v0.2 실행. 해시를 먼저 본다.
- 채점은 main_report.judge 그대로(main-v0.2 보고와 같은 잣대). 가상 통과율 분모는 44건.
- 학습 전 대조: main-v0.3 실행의 학습 전 F번호 15건과 realF 실행의 학습 전 답의 글자 일치.

diag3 네 칸: 학습 전 / 2차 1 epoch(diag3 실행) / 3차 1 epoch / 3차 2 epoch.
- 같은 기대 답(expected.md, 해시 확인)으로 real_d_diag3.build_report를 그대로 쓴다. 네 칸을 한
  samples 파일로 모은 폴더(diag3_compare/)를 만들어 넘긴다. 시점 이름만 v3_ep1 · v3_ep2로 바꾼다.
- diag3 카드는 3차 데이터 설계에 참고했다(노출된 진단 세트). 독립 평가가 아니다.

probe-v0.2 · 실제 근거 15건도 개발 중 반복해서 보는 진단 세트라 독립 평가가 아니다.
쓰는 파일(main-v0.3 결과 폴더, git 제외): main_v03_report.md · main_v03_report.json ·
diag3_compare/(samples · summary · report.md · report.json).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sllm import evidence_checks_v3 as c3
from sllm import main_report as mr
from sllm import main_report_v02 as m2
from sllm import real_d_diag as rd
from sllm import real_d_diag3 as rd3
from sllm import train_main_v02 as tm2
from sllm import train_main_v03 as tm3
from sllm import train_trial as tt

STATES = ("base", "v2_ep1", "v2_ep2", "v3_ep1", "v3_ep2")
STATE_KO = {
    "base": "학습 전",
    "v2_ep1": "2차 1 epoch",
    "v2_ep2": "2차 2 epoch",
    "v3_ep1": "3차 1 epoch",
    "v3_ep2": "3차 2 epoch",
}
DIAG_STATES = ("base", "v2_ep1", "v3_ep1", "v3_ep2")
V02_MAP = {"ep1": "v2_ep1", "ep2": "v2_ep2"}
V03_MAP = {"ep1": "v3_ep1", "ep2": "v3_ep2"}
REPORT_MD = "main_v03_report.md"
REPORT_JSON = "main_v03_report.json"
DIAG_DIR = "diag3_compare"
LIMITS = (
    "영어 원문 모양은 3차 상담에서 43.1% → 13.9%로 줄었고, 46 · 47 · 48번 퇴보는 서비스 경로 밖"
    "(서비스는 정리 카드만 넘기고 카드가 없으면 모델을 부르지 않는다). "
    "상담 근거 중 영어 원문 문장형 문항: r4 93/216 → v3 30/216.",
    "자동 검사는 모양과 숫자만 본다. 의미 · 문장 자연스러움은 사람 판정으로 따로 적었다"
    "(diag3 v3 상태만 판정).",
    "질문 이해 데이터 432건은 r4와 같은데도 3차에서 나라 값이 바뀐 문항(diag3 u3 US → DE)과 "
    "의도가 바뀐 문항(probe 00007, 3차 2 epoch만 regulation_check)이 있다. "
    "질문 이해 확대 진단(uq-diag-v1)으로 따로 본다.",
    "3차 2 epoch는 후보이고 확정이 아니다. 같은 진단 세트를 반복해서 본 결과라 독립 평가가 아니다.",
)


class ReportError(ValueError):
    """결과 기록이 모자라거나 해시가 달라 보고서를 만들 수 없다."""


@contextmanager
def states_of(module: Any, states: tuple[str, ...], ko: dict[str, str] | None = None) -> Iterator:
    """보고 함수들이 모듈의 STATES(· STATE_KO)를 읽으므로 잠시 바꿨다가 되돌린다."""
    old = (module.STATES, getattr(module, "STATE_KO", None))
    module.STATES = states
    if ko is not None:
        module.STATE_KO = ko
    try:
        yield
    finally:
        module.STATES = old[0]
        if ko is not None:
            module.STATE_KO = old[1]


def _merge(*parts: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, dict[str, Any]]]:
    merged: dict[str, dict[str, dict[str, Any]]] = {}
    for part in parts:
        for state, rows in part.items():
            if state in merged:
                raise ReportError(f"{state}가 두 곳에서 왔습니다")
            merged[state] = rows
    if set(merged) != set(STATES):
        raise ReportError(f"시점이 모자랍니다: {sorted(merged)}")
    return merged


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(r) + " |" for r in rows),
        "",
    ]


def base_only(path: Path, ids: list[str], label: str, sha256: str) -> dict[str, dict]:
    """학습 전 답만 고른다(1차 ep1 · ep2 줄은 건너뜀).

    해시 · 빠짐 · 중복 · 오류는 load_rows와 같게 본다."""
    if tt.sha256_file(path) != sha256:
        raise ReportError(f"{label}: {path.name}이 설정의 해시와 다릅니다")
    want, out = set(ids), {}
    for row in tt.read_jsonl(path):
        if row.get("id") not in want or row.get("model") != "base":
            continue
        if row.get("stage") == "generate" or "error" in row:
            raise ReportError(f"{label} base {row['id']} 생성 오류가 있습니다")
        if row["id"] in out:
            raise ReportError(f"{label} base에 {row['id']}가 두 번 있습니다")
        out[row["id"]] = row
    if set(out) != want:
        raise ReportError(f"{label} base: {len(out)}/{len(want)}건")
    return {"base": out}


def probe_part(run: Path, v02_root: Path, spec: dict[str, Any]) -> tuple[list[str], dict]:
    base = tm2.load_config()[1]["baseline"]  # 학습 전 답의 위치 · 해시는 main-v0.2 설정에 있다
    v01_run = v02_root / "main_runs" / base["main_v01_run"]
    realf_run = v02_root / "realF_runs" / base["realf_run"]
    v02_run = v02_root / "main_runs" / spec["baseline"]["main_v02_run"]
    records = tt.load_probe(v02_root / "probe" / tm2.PROBE_NAME / "probe.jsonl",
                            spec["probe_sha256"])  # fmt: skip
    realf = tm2.load_realf(v02_root / "probe" / tm2.REALF_NAME, spec)
    ids, rids = [r["id"] for r in records], [r["id"] for r in realf]
    samples = _merge(
        base_only(v01_run / "probe_samples.jsonl", ids, "main-v0.1",
                  base["main_v01_probe_samples_sha256"]),
        m2.load_rows(v02_run / tm2.PROBE_SAMPLES, ids, V02_MAP, "main-v0.2"),
        m2.load_rows(run / tm2.PROBE_SAMPLES, ids, V03_MAP, "main-v0.3"),
    )  # fmt: skip
    samples_f = _merge(
        base_only(realf_run / "samples_f_keep.jsonl", rids, "realF",
                  base["realf_f_keep_samples_sha256"]),
        m2.load_rows(v02_run / tm2.REALF_SAMPLES, rids, V02_MAP, "main-v0.2 realF"),
        m2.load_rows(run / tm2.REALF_SAMPLES, rids, V03_MAP, "main-v0.3 realF"),
    )  # fmt: skip
    synth = [r for r in records if r["meta"]["probe"]["source"] == "synthetic"]
    with states_of(m2, STATES, STATE_KO):
        control = m2.base_control(run / tm2.BASE_CONTROL, samples_f, rids)
        judged = m2.judge_all(records, samples)
        judged_f = m2.judge_all(realf, samples_f)
        total = m2.synth_total(judged, records)
        per_task = m2.synth_table(judged, records)
        real = m2.real_table(judged_f, realf)
        nid = m2.not_in_data_rows({
            "가상 '전부 답하기' 15건": ([r for r in synth if m2.answerable(r)], samples, judged),
            "실제 성분 상담 4건(임시) · F번호": ([r for r in realf if m2.answerable(r)],
                                                 samples_f, judged_f),
        })  # fmt: skip
        over = m2.over_answer_rows({
            "가상 '통째로 미루기' 5건": ([r for r in synth if m2.short_of_evidence(r)], samples,
                                         judged),
            "실제 근거 부족 · 판정 없음 5건 · F번호": (
                [r for r in realf if m2.short_of_evidence(r)], samples_f, judged_f),
        })  # fmt: skip
        change = {
            "2차 1 epoch → 3차 1 epoch": m2.changes(judged, synth, "v2_ep1", "v3_ep1"),
            "2차 2 epoch → 3차 2 epoch": m2.changes(judged, synth, "v2_ep2", "v3_ep2"),
            "2차 1 epoch → 3차 2 epoch": m2.changes(judged, synth, "v2_ep1", "v3_ep2"),
        }
    by_id = {r["id"]: r for r in records}
    lines = [
        "## 학습 전 대조 (F번호 15건, realF 실행과 글자 일치)",
        "",
        f"{control['same']}/{control['total']} 같음 · 다른 문항: {control['different'] or '없음'}",
        "",
        "## 가상 44건 — 전체 (근거 0개 진단 1건 제외)",
        "",
        *_table(["시점", "문항", "형식", "자동 검사 통과"], total),
        "## 가상 44건 — task별",
        "",
        "'없는 번호 인용' · '근거 밖 숫자' · '필수 숫자 누락'은 그 문제가 있는 문항 수다. "
        f"{m2.R3_NOTE}",
        "",
        *_table(
            [
                "task",
                "시점",
                "문항",
                "형식",
                "없는 번호 인용",
                "판정 단어",
                "판정 연결",
                "근거 밖 숫자",
                "필수 숫자 누락",
                "답 방식",
                "질문 이해 5칸",
                "자동 검사 통과",
            ],
            per_task,
        ),  # fmt: skip
        "## 가상 통과 문항이 바뀐 것",
        "",
    ]
    for name, c in change.items():
        lines.append(f"- {name}: 통과 → 실패 {len(c['lost'])}건 {c['lost'] or ''} · "
                     f"실패 → 통과 {len(c['gained'])}건 {c['gained'] or ''}")  # fmt: skip
    lines += [
        "",
        "## 실제 근거 15건 (F번호) — 정답 없음, 경고 · 사람 확인용",
        "",
        *_table(
            [
                "task",
                "시점",
                "문항",
                "형식",
                "없는 번호 인용",
                "판정 연결(합성 판정)",
                "근거 밖 숫자",
                "한국어 아님",
                "영어 복사 경고",
                "512 잘림",
            ],
            real,
        ),  # fmt: skip
        "## '받은 자료에 없다' 확인 후보 (근거가 있는 문항)",
        "",
        *_table(
            [
                "대상",
                "시점",
                "후보",
                m2.KIND_CUT,
                m2.KIND_NO_CITE,
                m2.KIND_CITE,
                m2.FORMAT_FAIL,
                "문항(끝 5자리)",
            ],
            nid,
        ),  # fmt: skip
        "## 근거가 부족한데 답한 후보",
        "",
        *_table(["대상", "시점", "후보", "문항(끝 5자리)"], over),
    ]
    lost_blocks = []
    for name in ("2차 1 epoch → 3차 1 epoch", "2차 2 epoch → 3차 2 epoch"):
        after = "v3_ep1" if "3차 1" in name else "v3_ep2"
        before = "v2_ep1" if "2차 1" in name else "v2_ep2"
        for i in change[name]["lost"]:
            lost_blocks += [
                f"### {i[-5:]} · {name} 통과 → 실패 · {mr.TASK_KO[by_id[i]['task']]}",
                f"- 실패 검사: {failed_checks(judged[after][i])}",
                f"{STATE_KO[before]}:",
                "```text", samples[before][i].get("text") or "", "```",
                f"{STATE_KO[after]}:",
                "```text", samples[after][i].get("text") or "", "```", "",
            ]  # fmt: skip
    if lost_blocks:
        lines += ["## 2차 통과 → 3차 실패 문항 (원문)", "", *lost_blocks]
    data = {"base_control": control, "synth_total": total, "per_task": per_task,
            "changes": change, "real": real, "not_in_data": nid, "over_answer": over}  # fmt: skip
    return lines, data


def failed_checks(j: dict[str, Any]) -> str:
    keys = ("format_ok", "verdict_words_ok", "verdict_link_ok", "mode_match", "uq_fields_match")
    bad = [k for k in keys if j.get(k) is False]
    for k in ("unknown_ids", "outside_numbers", "missing_numbers"):
        if j.get(k):
            bad.append(f"{k} {j[k]}")
    return ", ".join(bad) or "없음"


def _keys(items: list[str]) -> list[str]:
    """'00006(필수 단어)' → '00006'."""
    return list(dict.fromkeys(i.split("(")[0] for i in items))


def failure_table(records: list[dict], samples: list[dict], data: dict,
                  human: dict | None) -> tuple[list[str], dict]:  # fmt: skip
    """카드 17 · 원본 2의 실패 수: 자동(v2.1) · 보강(v3.0) · 사람 판정을 따로 센다."""
    text = {(s["model"], s["id"]): s.get("text") or "" for s in samples}
    cards = [r for r in records if r["meta"]["group"] in ("card", "raw")]
    judged = set((human or {}).get("judged_states", []))
    rows, detail, out = [], [], {}
    for state in DIAG_STATES:
        auto = _keys(data["remaining_failures"].get(state, {}).get("check_fail", []))
        new = {r["meta"]["key"]: c3.failed_new(text[(state, r["id"])], r["meta"]["card"])
               for r in cards}  # fmt: skip
        new = {k: v for k, v in new.items() if v}
        hum = (human or {}).get("failures", {}).get(state, {}) if state in judged else None
        caught = sorted(set(hum or {}) & set(new)) if hum is not None else []
        rows.append([
            state, f"{len(auto)} {auto or ''}", f"{len(new)} {sorted(new) or ''}",
            "판정 안 함" if hum is None else f"{len(hum)} {sorted(hum) or ''}",
            "-" if hum is None else f"{len(caught)}/{len(hum)}",
            "-" if hum is None else str(sorted(set(new) - set(hum)) or "없음"),
        ])  # fmt: skip
        for k, v in sorted(new.items()):
            detail.append(f"- {state} · {k}: {', '.join(v)}")
        out[state] = {"auto_v21": auto, "new_v30": new, "human": hum, "human_caught": caught}
    lines = [
        "### 실패 수: 자동 검사 · 보강 검사 · 사람 판정 (카드 17 · 원본 2)",
        "",
        f"보강 검사({c3.CHECKS_VERSION})는 3차 답을 사람이 읽은 뒤 만든 검사라 3차에서 잡히는 것은 "
        f"당연하다. 자동 검사({c3.BASE_VERSION}) 점수는 바꾸지 않는다. 사람 판정은 "
        f"{sorted(judged) or '없음'}만 했다.",
        "",
        *_table(
            [
                "시점",
                f"자동 실패({c3.BASE_VERSION})",
                f"보강 실패({c3.CHECKS_VERSION})",
                "사람 판정 실패",
                "사람 실패 중 보강이 잡음",
                "보강만 잡음",
            ],
            rows,
        ),  # fmt: skip
        *detail,
        "",
    ]
    return lines, out


def diag3_part(run: Path, diag3_run: Path, diag_dir: Path, src: Path, expected: Path,
               human: dict | None = None) -> tuple[list[str], dict]:  # fmt: skip
    """diag3 실행(학습 전 · 2차 1 epoch)과 3차 실행(1 · 2 epoch)을 한 폴더로 모은다.

    같은 기대 답 · 같은 검사로 본다."""
    old = [s for s in tt.read_jsonl(diag3_run / rd.SAMPLES) if s.get("id", "").startswith(
        f"{rd3.VERSION}-")]  # fmt: skip
    new = []
    for s in tt.read_jsonl(run / tm3.DIAG3_SAMPLES):
        if s.get("model") not in V03_MAP:
            raise ReportError(f"diag3: 모르는 시점 {s.get('model')}")
        new.append({**s, "model": V03_MAP[s["model"]]})
    ids = {r["id"] for r in rd3.load_diag(diag_dir)}
    for state in DIAG_STATES:
        got = {s["id"] for s in old + new if s["model"] == state}
        if got != ids:
            raise ReportError(f"diag3 {state}: {len(got)}/{len(ids)}건")
    out = run / DIAG_DIR
    out.mkdir(exist_ok=False)
    with (out / rd.SAMPLES).open("w", encoding="utf-8", newline="\n") as f:
        for s in old + new:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    summary = json.loads((diag3_run / "summary.json").read_text(encoding="utf-8"))
    tt.write_json(out / "summary.json", {
        "passed": summary.get("passed"), "total_sec": summary.get("total_sec"),
        "control": summary.get("control", {}),
        "note": "학습 전 · v2_ep1은 diag3 실행, v3_ep1 · v3_ep2는 main-v0.3 실행의 답",
    })  # fmt: skip
    with states_of(rd3, DIAG_STATES):
        path = rd3.write_report(out, diag_dir, src, expected, None)
    data = json.loads((out / "report.json").read_text(encoding="utf-8"))
    lines = ["## diag3 36건 (같은 기대 답 · 같은 검사, 자세한 것은 diag3_compare/report.md)", ""]
    rows = []
    for state in DIAG_STATES:
        rem = data["remaining_failures"].get(state, {})
        uq = data["uq_id_classes"].get(state, {}).get("outcomes", {})
        fields = data["uq_fields"].get(state, {})
        lead = data["class_lead"].get(state, {})
        rows.append([
            state, ", ".join(rem.get("check_fail", [])) or "없음",
            ", ".join(rem.get("deferred", [])) or "없음",
            ", ".join(lead.get("fail", [])) or "없음", str(len(lead.get("new_rule_fail", []))),
            ", ".join(f"{k} {v}" for k, v in uq.items()) or "-",
            f"{fields.get('all', '-')}/{fields.get('total', '-')}",
        ])  # fmt: skip
    lines += _table(["시점", "자동 검사 실패(카드 17 · 원본 2)", "미룸(근거 있는데 안 답함)",
                     "'피지 쪽' 실패(4번)", "'○○ 쪽' 수(새 기준)", "질문 이해 번호 8건",
                     "질문 이해 3칸"], rows)  # fmt: skip
    f_lines, f_data = failure_table(rd3.load_diag(diag_dir), old + new, data, human)
    lines += [*f_lines, f"- 보고서: {path}", ""]
    data["failure_counts"] = f_data
    return lines, data


def build(args: argparse.Namespace) -> Path:
    _cfg, spec = tm3.load_config(args.config)
    summary = json.loads((args.run / "summary.json").read_text(encoding="utf-8"))
    if not summary.get("passed"):
        raise ReportError("main-v0.3 실행이 통과가 아닙니다")
    p_lines, p_data = probe_part(args.run, args.v02_root, spec)
    human = json.loads(args.human.read_text(encoding="utf-8")) if args.human else None
    d_lines, d_data = diag3_part(args.run, args.diag3_run, args.diag, args.src, args.expected,
                                 human)  # fmt: skip
    tr = summary["training"]
    lines = [
        "# 4B 3차 본 학습 main-v0.3 비교 (probe-v0.2 · 실제 근거 15건 · diag3 36건)",
        "",
        "- 데이터만 synth-v0.3(상담 240 새로 · 상담 외 960은 r4와 바이트까지 같음)으로 바꾸고 "
        "학습 설정은 main-v0.2와 같다. 원본 베이스 + 새 LoRA에서 시작했다.",
        "- 자동 검사 결과다. 의미가 정확한지는 사람이 본다. probe-v0.2 · 실제 근거 15건 · diag3는 "
        "개발 중 반복해서 보는 진단 세트라 독립 평가가 아니다. diag3 카드는 3차 설계에 참고했다.",
        f"- {m2.INPUT_NOTE}",
        f"- 실행: 통과 {summary['passed']} · 전체 {summary['total_sec']}초 · 학습 "
        f"{tr['train_sec']}초 · 업데이트 {tr['updates']} · 건너뜀 {tr['skipped']}",
        "",
        *p_lines,
        *d_lines,
        "## 한계",
        "",
        *[f"- {x}" for x in LIMITS],
    ]
    (args.run / REPORT_MD).write_text("\n".join(lines) + "\n", encoding="utf-8")
    tt.write_json(args.run / REPORT_JSON, {"probe": p_data, "diag3": {
        k: d_data[k] for k in ("remaining_failures", "uq_id_classes", "uq_fields", "class_lead",
                               "control", "checks_version", "failure_counts")}})  # fmt: skip
    return args.run / REPORT_MD


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="main-v0.3 비교 보고(GPU 없음)")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=tm3.CONFIG)
    parser.add_argument("--v02-root", type=Path, required=True, help="v02 작업 폴더 outputs/sllm")
    parser.add_argument("--diag3-run", type=Path, required=True)
    parser.add_argument("--diag", type=Path, default=rd3.OUT_DIR)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--human", type=Path, default=None, help="사람 판정 JSON(git 제외)")
    args = parser.parse_args(argv)
    print(f"보고 저장: {build(args)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
