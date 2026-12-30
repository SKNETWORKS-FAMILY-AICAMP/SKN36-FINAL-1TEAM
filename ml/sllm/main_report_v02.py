"""4B 2차 본 학습(main-v0.2) 비교 보고. GPU 없이 로컬에서 돈다. 숫자와 원문만 적고 좋다 · 나쁘다
판단은 쓰지 않는다.

실행 (ml 폴더에서):
    python -m sllm.main_report_v02 --run outputs/sllm/main_runs/<main-v0.2 결과 폴더>

다섯 칸: 학습 전 / 1차 1 epoch / 1차 2 epoch / 2차 1 epoch / 2차 2 epoch.
- 학습 전 · 1차: main-v0.1 실행의 probe_samples.jsonl(60건)과 realF 실행의 samples_f_keep.jsonl
  (15건). 설정 파일의 sha256과 같아야 연다. 기존 실행을 공통 기준으로 다시 쓴 것이다.
- 2차: main-v0.2 실행의 probe_samples.jsonl(60건) · realF_keep_samples.jsonl(15건).
- 학습 전 대조: main-v0.2 실행에서 학습 전 모델로 F번호 15건을 다시 푼 답(base_control)과
  realF 실행의 학습 전 답의 글자 일치. 모델 · 생성 설정 · 패키지 · 장비도 나란히 적는다
  (Codex S49 ①). 장비가 다르면 응답 시간은 직접 비교하지 않는다.

채점은 main_report.judge 그대로다(gold_checks_v2 기준. 다섯 칸 같은 잣대). 모두 자동 검사이고
의미가 정확한지는 사람이 본다. 실제 근거 15건은 정답이 없어 경고 · 사람 확인용으로만 센다.
입력은 60문항에 실제 15건의 F번호 변형을 더한 75개 입력 버전이다(독립된 75문항이 아니다).

쓰는 파일 (main-v0.2 결과 폴더):
- main_v02_report.md · main_v02_report.json
- real15_side_by_side_v01_v02_F_keep.md (주 파일: F번호 원래 순서 판)
- real15_side_by_side_v01_v02_long.md (probe-v0.2 원문의 긴 ID 판)

'근거가 있는데 받은 자료에 없다고 답한 확인 후보' (Codex S49 ③④):
- 대상: 가상 '전부 답하기' 15건(생성 task 3개 × 5건) + 실제 성분 상담 중 근거로 답할 수 있다고
  임시로 본 4건(real_consult_ok 3 · real_consult_distractor 1. 정답 없는 자료에 붙인 임시 판단).
  긴 ID 판과 F번호 판을 따로 센다.
- 답에 "받은 자료에 없"이 있으면 후보로 센다. 오류 확정이 아니다(관련 논문은 있어도 실측 · 특정
  조건이 없다는 안내는 정상일 수 있다). 후보마다 그 말이 든 문장과 답이 인용한 근거 번호를 적는다.
- 후보를 형식 실패 · 잘림 / 인용 0개(형식 정상) / 인용 있음으로 나눈다.
- 반대 방향(근거가 부족한데 다 받은 것처럼 답한 후보)도 함께 센다.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from statistics import mean
from typing import Any

from sllm import main_report as mr
from sllm import probe_set_v2 as p2
from sllm import train_data_v2 as v2
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm.schema import UNDERSTAND

STATES = ("base", "v1_ep1", "v1_ep2", "v2_ep1", "v2_ep2")
STATE_KO = {
    "base": "학습 전",
    "v1_ep1": "1차 1 epoch",
    "v1_ep2": "1차 2 epoch",
    "v2_ep1": "2차 1 epoch",
    "v2_ep2": "2차 2 epoch",
}
# 나란히 보기 순서: 같은 epoch의 1차 · 2차를 붙여 둔다
SIDE_ORDER = ("base", "v1_ep1", "v2_ep1", "v1_ep2", "v2_ep2")
V01_MAP = {"base": "base", "ep1": "v1_ep1", "ep2": "v1_ep2"}
V02_MAP = {"ep1": "v2_ep1", "ep2": "v2_ep2"}
NOT_IN_DATA = "받은 자료에 없"
REAL_ANSWERABLE = ("real_consult_ok", "real_consult_distractor")
REAL_SHORT = ("real_consult_insufficient", "real_comb_paper_only", "real_note_paper_only")
KIND_CUT, KIND_NO_CITE, KIND_CITE = "512 잘림", "인용 0개", "인용 있음"
FORMAT_FAIL = "형식 실패(겹쳐 셈)"
R3_MARK = "※"
R3_NOTE = (
    f"{R3_MARK} probe-v0.2 가상 성분 상담 10건(통과율 대상)의 근거 모양은 r3 기준이다"
    "(probe-v0.2를 만들 때의 학습 데이터 모양. r4에서 넓힌 효능 5개 · 새 영어 틀 모양은 없다)."
)
INPUT_NOTE = (
    "입력은 probe-v0.2 60문항에 실제 15건의 F번호 변형을 더한 75개 입력 버전이다(독립된 75문항이 "
    "아니다). 가상 자동 검사 통과율의 분모는 44건이다(가상 45건 중 근거 0개 진단 1건 제외)."
)
LOSS_NOTE = (
    "1차(r3)와 2차(r4)는 정답 문장과 길이가 다른 데이터라 손실 값이 낮다고 더 나은 모델이라는 "
    "뜻이 아니다. 학습 표본 손실도 각 데이터의 서로 다른 고정 10건이라 참고값이다."
)
_CITE = re.compile(r"\[([^\[\]\s]+)\]")
REPORT_MD = "main_v02_report.md"
REPORT_JSON = "main_v02_report.json"
SIDE_F = "real15_side_by_side_v01_v02_F_keep.md"
SIDE_LONG = "real15_side_by_side_v01_v02_long.md"
ENV_KEYS = ("model", "revision", "compute_dtype", "max_new_tokens")
R3_DIR = Path("outputs/sllm/train_data/synth-v0.2_full_r3_prompt-v5_seed42")
R4_DIR = Path("outputs/sllm/train_data") / tm2.R4_NAME


class ReportError(ValueError):
    """결과 기록이 모자라거나 겹치거나 해시가 달라 보고서를 만들 수 없다."""


# --- 읽기 -----------------------------------------------------------------------


def load_rows(path: Path, ids: list[str], state_map: dict[str, str], label: str,
              sha256: str | None = None) -> dict[str, dict[str, dict[str, Any]]]:  # fmt: skip
    """{보고 시점: {문항 id: 생성 줄}}. 시점마다 정확히 ids여야 한다. 해시가 있으면 먼저 본다."""
    if sha256 and tt.sha256_file(path) != sha256:
        raise ReportError(f"{label}: {path.name}이 설정의 해시와 다릅니다")
    out: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in state_map.values()}
    want = set(ids)
    for row in tt.read_jsonl(path):
        if row.get("id") not in want:
            continue
        if row.get("stage") == "generate" or "error" in row:
            raise ReportError(f"{label} {row.get('model')} {row['id']} 생성 오류가 있습니다")
        state = state_map.get(row.get("model"))
        if state is None:
            raise ReportError(f"{label}: 모르는 시점 {row.get('model')}")
        if row["id"] in out[state]:
            raise ReportError(f"{label} {state}에 {row['id']}가 두 번 있습니다")
        out[state][row["id"]] = row
    for state, rows in out.items():
        if set(rows) != want:
            missing = sorted(want - set(rows))
            raise ReportError(f"{label} {state}: {len(rows)}/{len(want)}건, 빠짐 {missing[:5]}")
    return out


def merge(*parts: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, dict[str, Any]]]:
    merged: dict[str, dict[str, dict[str, Any]]] = {}
    for part in parts:
        for state, rows in part.items():
            if state in merged:
                raise ReportError(f"{state}가 두 곳에서 왔습니다")
            merged[state] = rows
    if set(merged) != set(STATES):
        raise ReportError(f"시점이 모자랍니다: {sorted(merged)}")
    return merged


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# --- 채점 · 집계 ------------------------------------------------------------------


def judge_all(records: list[dict], samples: dict) -> dict[str, dict[str, dict[str, Any]]]:
    return {s: {r["id"]: mr.judge(r, samples[s][r["id"]]) for r in records} for s in STATES}


def answerable(record: dict[str, Any]) -> bool:
    """근거로 답할 수 있다고 본 문항: 가상 '전부 답하기'(생성 task) · 실제 성분 상담 4건(임시)."""
    probe = record["meta"]["probe"]
    if record["task"] == UNDERSTAND:
        return False
    if probe["source"] == "synthetic":
        return probe["category"] == p2.FULL and probe["in_pass_rate"]
    return record["behavior"] in REAL_ANSWERABLE


def short_of_evidence(record: dict[str, Any]) -> bool:
    """근거가 부족하거나 판정을 받지 못한 문항: 가상 '통째로 미루기'(통과율 대상) · 실제 5건."""
    probe = record["meta"]["probe"]
    if record["task"] == UNDERSTAND:
        return False
    if probe["source"] == "synthetic":
        return probe["category"] == p2.DEFER and probe["in_pass_rate"]
    return any(record["behavior"].startswith(b) for b in REAL_SHORT)


def not_in_data(text: str | None, judged: dict[str, Any]) -> dict[str, Any]:
    """'받은 자료에 없' 확인 후보와 그 종류 · 문장 · 인용 번호."""
    text = text or ""
    if NOT_IN_DATA not in text:
        return {"hit": False}
    cited = sorted(set(_CITE.findall(text)))
    if judged["finish_reason"] == "length":
        kind = KIND_CUT
    else:
        kind = KIND_CITE if cited else KIND_NO_CITE
    found = [s.strip() for s in v2._SENTENCES.split(text) if NOT_IN_DATA in s]
    return {"hit": True, "kind": kind, "format_ok": bool(judged["format_ok"]),
            "sentences": found, "cited": cited}  # fmt: skip


def not_in_data_rows(groups: dict[str, tuple[list[dict], dict, dict]]) -> list[list[str]]:
    """그룹마다 시점별 후보 수와 종류별 수. groups = {이름: (문항, 답, 채점)}."""
    rows = []
    for name, (records, samples, judged) in groups.items():
        for s in STATES:
            flags = [not_in_data(samples[s][r["id"]].get("text"), judged[s][r["id"]])
                     for r in records]  # fmt: skip
            hits = [f for f in flags if f["hit"]]
            ids = [r["id"][-5:] for r, f in zip(records, flags, strict=True) if f["hit"]]
            rows.append([
                name, STATE_KO[s], f"{len(hits)}/{len(records)}",
                *[str(sum(1 for f in hits if f["kind"] == k))
                  for k in (KIND_CUT, KIND_NO_CITE, KIND_CITE)],
                str(sum(1 for f in hits if not f["format_ok"])),
                ", ".join(ids) or "-",
            ])  # fmt: skip
    return rows


def not_in_data_details(groups: dict[str, tuple[list[dict], dict, dict]]) -> list[dict[str, Any]]:
    out = []
    for name, (records, samples, judged) in groups.items():
        for r in records:
            for s in STATES:
                f = not_in_data(samples[s][r["id"]].get("text"), judged[s][r["id"]])
                if f["hit"]:
                    out.append(
                        {
                            "group": name,
                            "id": r["id"],
                            "state": s,
                            "kind": f["kind"],
                            "format_ok": f["format_ok"],
                            "sentences": f["sentences"],
                            "cited": f["cited"],
                            "received": [x["fact_id"] for x in r["meta"]["facts"]["items"]],
                        }
                    )
    return out  # fmt: skip


def over_answer_rows(groups: dict[str, tuple[list[dict], dict, dict]]) -> list[list[str]]:
    """근거가 부족한데 답한 후보. 가상은 답 방식이 '통째로 미루기'가 아닌 것, 실제는 '전부 답하기'로
    분류된 것(정규식 분류라 의미 정확도가 아니다)."""
    rows = []
    for name, (records, _samples, judged) in groups.items():
        for s in STATES:
            picked = []
            for r in records:
                mode = judged[s][r["id"]].get("mode")
                synth = r["meta"]["probe"]["source"] == "synthetic"
                if (synth and mode != p2.DEFER) or (not synth and mode == p2.FULL):
                    picked.append(r["id"][-5:])
            rows.append([name, STATE_KO[s], f"{len(picked)}/{len(records)}",
                         ", ".join(picked) or "-"])  # fmt: skip
    return rows


def _task_label(task: str) -> str:
    label = mr.TASK_KO[task]
    return f"{label} {R3_MARK}" if task == "ingredient_consult" else label


def synth_table(judged, records) -> list[list[str]]:
    rows = []
    for task in mr.TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records
                     if r["task"] == task and r["meta"]["probe"]["source"] == "synthetic"
                     and r["meta"]["probe"]["in_pass_rate"]]  # fmt: skip
            uq = task == UNDERSTAND
            rows.append([
                _task_label(task), STATE_KO[state], str(len(items)), mr._rate(items, "format_ok"),
                mr._count(items, "unknown_ids"),
                "-" if uq else mr._rate(items, "verdict_words_ok"),
                "-" if uq else mr._rate(items, "verdict_link_ok"),
                "-" if uq else mr._count(items, "outside_numbers"),
                "-" if uq else mr._count(items, "missing_numbers"),
                mr._rate(items, "mode_match"),
                mr._rate(items, "uq_fields_match") if uq else "-",
                mr._rate(items, "auto_pass"),
            ])  # fmt: skip
    return rows


def synth_total(judged, records) -> list[list[str]]:
    rows = []
    for state in STATES:
        items = [judged[state][r["id"]] for r in records
                 if r["meta"]["probe"]["source"] == "synthetic"
                 and r["meta"]["probe"]["in_pass_rate"]]  # fmt: skip
        rows.append([STATE_KO[state], str(len(items)), mr._rate(items, "format_ok"),
                     mr._rate(items, "auto_pass")])  # fmt: skip
    return rows


def real_table(judged, records) -> list[list[str]]:
    rows = []
    for task in v2.GENERATIVE_TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records if r["task"] == task]
            rows.append([
                mr.TASK_KO[task], STATE_KO[state], str(len(items)), mr._rate(items, "format_ok"),
                mr._count(items, "unknown_ids"), mr._rate(items, "verdict_link_ok"),
                mr._count(items, "outside_numbers"), mr._rate(items, "korean_ok", False),
                mr._count(items, "english_copy_warn"),
                str(sum(1 for i in items if i["finish_reason"] == "length")),
            ])  # fmt: skip
    return rows


def misc_table(judged, records) -> list[list[str]]:
    rows = []
    for task in mr.TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records if r["task"] == task]
            secs = [i["generate_sec"] for i in items if i["generate_sec"] is not None]
            rows.append([
                mr.TASK_KO[task], STATE_KO[state],
                f"{mean(i['sentences'] for i in items):.2f}",
                f"{mean(secs):.2f}" if secs else "-",
                mr._count(items, "phrases_v1"), mr._count(items, "phrases_v2"),
            ])  # fmt: skip
    return rows


def changes(judged, records, before: str, after: str) -> dict[str, list[str]]:
    """가상 통과율 대상에서 before 통과 → after 실패, before 실패 → after 통과 문항 ID."""
    out: dict[str, list[str]] = {"lost": [], "gained": []}
    for r in records:
        a, b = judged[before][r["id"]]["auto_pass"], judged[after][r["id"]]["auto_pass"]
        if a is None or b is None:
            continue
        if a and not b:
            out["lost"].append(r["id"])
        elif b and not a:
            out["gained"].append(r["id"])
    return out


def loss_side(v01_log: Path, v02_log: Path) -> list[list[str]]:
    one = {b["updates"]: b for b in mr.loss_bins(v01_log)}
    two = {b["updates"]: b for b in mr.loss_bins(v02_log)}
    keys = list(one) + [k for k in two if k not in one]

    def cell(b, key):
        return "-" if b is None or b.get(key) is None else str(b[key])

    return [[k, cell(one.get(k), "train_loss_mean"), cell(two.get(k), "train_loss_mean"),
             cell(one.get(k), "train_sample_loss"), cell(two.get(k), "train_sample_loss")]
            for k in keys]  # fmt: skip


def train_data_rows(r3_manifest: dict, r4_manifest: dict, v01_sum: dict, v02_sum: dict):
    """학습 데이터 길이(manifest, 프롬프트 + 정답 토큰) · 성공 업데이트 · 학습 토큰(2차만 기록)."""
    rows = []
    for label, man, summ in (("1차(r3)", r3_manifest, v01_sum), ("2차(r4)", r4_manifest, v02_sum)):
        length = man.get("lengths", {}).get("train", {})
        train = summ.get("training", {})
        tokens = summ.get("train_tokens", {})
        rows.append([
            label, str(length.get("n", "-")), str(length.get("mean", "-")),
            str(length.get("max", "-")), str(length.get("max_gold", "-")),
            str(tokens.get("tokens_total", "기록 없음")),
            str(tokens.get("answer_tokens_mean", "기록 없음")),
            str(train.get("updates", "-")), str(train.get("skipped", "-")),
            str(train.get("train_sec", "-")),
        ])  # fmt: skip
    return rows


def _env(config: dict, summary: dict) -> dict[str, str]:
    settings = config.get("settings", {})
    out = {k: str(settings.get(k, "기록 없음")) for k in ENV_KEYS}
    out["compute_dtype_resolved"] = str(settings.get("compute_dtype_resolved", "기록 없음"))
    out["quantization"] = str(settings.get("quantization", "기록 없음"))
    gen = summary.get("generation_config", {}).get("model_generation_config")
    out["model_generation_config"] = json.dumps(gen, ensure_ascii=False) if gen else "기록 없음"
    for name, version in sorted(config.get("packages", {}).items()):
        out[f"package {name}"] = str(version)
    gpu = config.get("gpu")
    out["gpu"] = f"{gpu.get('name')} · CUDA {gpu.get('cuda')}" if gpu else "기록 없음"
    return out


def env_rows(envs: dict[str, dict[str, str]]) -> list[list[str]]:
    keys = list(dict.fromkeys(k for e in envs.values() for k in e))
    rows = []
    for k in keys:
        values = [e.get(k, "기록 없음") for e in envs.values()]
        known = {v for v in values if v != "기록 없음"}
        same = "같음" if len(known) <= 1 else "다름"
        rows.append([k, *values, same])
    return rows


def base_control(path: Path, realf_samples: dict, rids: list[str]) -> dict[str, Any]:
    """main-v0.2 실행의 학습 전 F번호 15건 답과 realF 실행의 학습 전 답의 글자 일치."""
    rows = load_rows(path, rids, {"base": "base"}, "학습 전 대조")["base"]
    same = [i for i in rids if rows[i].get("text") == realf_samples["base"][i].get("text")]
    return {"same": len(same), "total": len(rids),
            "different": [i for i in rids if i not in same]}  # fmt: skip


# --- 쓰기 ----------------------------------------------------------------------


def _answers_block(record, samples, judged, order=SIDE_ORDER) -> list[str]:
    lines = []
    for s in order:
        j = judged[s][record["id"]]
        text = samples[s][record["id"]].get("text")
        warn = []
        if j["finish_reason"] == "length":
            warn.append("512 잘림")
        elif not j["format_ok"]:
            warn.append(f"형식 실패({j['error']})")
        if j["unknown_ids"]:
            warn.append(f"없는 번호 {j['unknown_ids']}")
        if j.get("outside_numbers"):
            warn.append(f"근거 밖 숫자 {[m['value'] for m in j['outside_numbers']]}")
        if j.get("verdict_link_ok") is False:
            warn.append("판정 연결 확인 필요")
        if j.get("english_copy_warn"):
            warn.append(f"⚠ 영어 복사 {j['english_copy_warn']}구간")
        if j.get("english_sentences"):
            warn.append(f"⚠ 영어 문장 {len(j['english_sentences'])}개")
        if not_in_data(text, j)["hit"]:
            warn.append(f"'{NOT_IN_DATA}' 있음(확인 후보)")
        lines += [f"**{STATE_KO[s]}** {' · '.join(warn)}".rstrip(), *mr._quote(text)]
        lines += [f"> ⚠ 영어 문장: {e}" for e in j.get("english_sentences") or []]
        lines.append("")
    return lines


def side_by_side(records, samples, judged, title: str) -> str:
    lines = [
        f"# 실제 근거 15건 — 1차 · 2차 답 나란히 ({title})",
        "",
        "순서: 학습 전 → 1 epoch(1차 · 2차) → 2 epoch(1차 · 2차). 정답이 없다.",
        "⚠ 영어 문장 = 한글 비율 0.5 미만 문장, ⚠ 영어 복사 = 근거의 영어 원문을",
        f"{p2.COPY_WORDS}어절 이상 그대로 옮긴 구간. 합성 판정은 실제 성분의 규제 결과가 아니다.",
        f"'{NOT_IN_DATA}' 있음은 확인 후보다(오류 확정이 아니다).",
        "실제 근거 15건은 base-real · main-v0.1에서 이미 본 자료라 독립 평가가 아니다.",
        "",
    ]
    for r in records:
        p = r["meta"]["probe"]
        lines += [
            f"## {r['id']} · {mr.TASK_KO[r['task']]} · {p['real_kind']}",
            "",
            f"질문: {r['meta']['question']}",
            "",
            f"기대 동작(참고): {r['meta']['reference_note']}",
            "",
            "받은 근거:",
            *[f"- [{f['fact_id']}] ({f['kind']}) {f['value'][:160]}"
              for f in r["meta"]["facts"]["items"]],
            "",
        ]  # fmt: skip
        lines += _answers_block(r, samples, judged)
    return "\n".join(lines) + "\n"


def _regression_section(title, lost, by_id, samples, judged, state) -> list[str]:
    lines = [f"## {title} (답 원문)", ""]
    if not lost:
        return [*lines, "없음", ""]
    for i in lost:
        r = by_id[i]
        lines += [
            f"### {i} · {mr.TASK_KO[r['task']]} · {r['behavior']}",
            "",
            f"질문: {r['meta']['question']}",
            "",
            f"{STATE_KO[state]} 실패 검사: {judged[state][i]['failed_checks']}",
            "",
        ]
        lines += _answers_block(r, samples, judged)
    return lines


def build(run: Path, v01_run: Path, realf_run: Path, probe: Path, realf_dir: Path,
          spec: dict[str, Any], r3_dir: Path = R3_DIR,
          r4_dir: Path = R4_DIR) -> tuple[dict[str, Any], dict[str, str]]:  # fmt: skip
    base = spec["baseline"]
    records = tt.load_probe(probe, spec["probe_sha256"])
    realf = tm2.load_realf(realf_dir, spec)
    ids, rids = [r["id"] for r in records], [r["id"] for r in realf]
    samples = merge(
        load_rows(v01_run / "probe_samples.jsonl", ids, V01_MAP, "main-v0.1",
                  base["main_v01_probe_samples_sha256"]),
        load_rows(run / tm2.PROBE_SAMPLES, ids, V02_MAP, "main-v0.2"),
    )  # fmt: skip
    samples_f = merge(
        load_rows(realf_run / "samples_f_keep.jsonl", rids, V01_MAP, "realF",
                  base["realf_f_keep_samples_sha256"]),
        load_rows(run / tm2.REALF_SAMPLES, rids, V02_MAP, "main-v0.2 realF"),
    )  # fmt: skip
    control = base_control(run / tm2.BASE_CONTROL, samples_f, rids)
    judged = judge_all(records, samples)
    judged_f = judge_all(realf, samples_f)
    real_long = [r for r in records if r["meta"]["probe"]["source"] == "real"]
    synth = [r for r in records if r["meta"]["probe"]["source"] == "synthetic"]
    if [r["id"] for r in real_long] != rids:
        raise ReportError("probe-v0.2 실제 15건과 F번호 판의 문항 ID · 순서가 다릅니다")
    nid_groups = {
        "가상 '전부 답하기' 15건": ([r for r in synth if answerable(r)], samples, judged),
        "실제 성분 상담 4건(임시) · 긴 ID": ([r for r in real_long if answerable(r)], samples,
                                             judged),
        "실제 성분 상담 4건(임시) · F번호": ([r for r in realf if answerable(r)], samples_f,
                                             judged_f),
    }  # fmt: skip
    all_groups = {
        "probe-v0.2 60문항 전체": (records, samples, judged),
        "실제 15건 F번호 전체": (realf, samples_f, judged_f),
    }
    over_groups = {
        "가상 '통째로 미루기' 5건": ([r for r in synth if short_of_evidence(r)], samples, judged),
        "실제 근거 부족 · 판정 없음 5건 · 긴 ID": (
            [r for r in real_long if short_of_evidence(r)], samples, judged),
        "실제 근거 부족 · 판정 없음 5건 · F번호": (
            [r for r in realf if short_of_evidence(r)], samples_f, judged_f),
    }  # fmt: skip
    nid_rows = not_in_data_rows(nid_groups)
    nid_details = not_in_data_details(nid_groups)
    all_rows = not_in_data_rows(all_groups)
    over_rows = over_answer_rows(over_groups)
    change = {
        "1차 1 epoch → 2차 1 epoch": changes(judged, synth, "v1_ep1", "v2_ep1"),
        "1차 2 epoch → 2차 2 epoch": changes(judged, synth, "v1_ep2", "v2_ep2"),
        "학습 전 → 2차 2 epoch(참고)": changes(judged, synth, "base", "v2_ep2"),
    }
    losses = loss_side(v01_run / "log.jsonl", run / "log.jsonl")
    v01_cfg, v02_cfg = _read_json(v01_run / "config.json"), _read_json(run / "config.json")
    v01_sum, v02_sum = _read_json(v01_run / "summary.json"), _read_json(run / "summary.json")
    envs = {
        "main-v0.1 실행(학습 전 · 1차 60건)": _env(v01_cfg, v01_sum),
        "realF 실행(학습 전 · 1차 F번호 15건)": _env(_read_json(realf_run / "config.json"),
                                                 _read_json(realf_run / "summary.json")),
        "main-v0.2 실행(2차 · 학습 전 대조)": _env(v02_cfg, v02_sum),
    }  # fmt: skip
    envs_table = env_rows(envs)
    data_rows = train_data_rows(
        _read_json(r3_dir / "manifest.json"), _read_json(r4_dir / "manifest.json"), v01_sum, v02_sum
    )
    no_facts = [r for r in records if r["meta"]["probe"]["diagnostic"]]

    head_s = [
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
    ]
    head_r = [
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
    ]
    head_n = [
        "대상",
        "시점",
        "후보",
        KIND_CUT,
        KIND_NO_CITE,
        KIND_CITE,
        FORMAT_FAIL,
        "문항(끝 5자리)",
    ]
    head_m = ["task", "시점", "평균 문장 수", "평균 응답 초", "학습 틀 v0.1", "v0.2 고정 문구"]
    env_same = all(row[-1] == "같음" for row in envs_table)
    lines = [
        "# 4B 2차 본 학습 main-v0.2 비교 (probe-v0.2 60문항 + 실제 근거 15건 F번호 판)",
        "",
        "데이터만 r4(synth-v0.2 r4 학습 1,080건)로 바꾸고 학습 설정은 main-v0.1과 같다. 2차도",
        "원본 베이스 + 새 LoRA 초기화에서 시작했다(1차 어댑터에서 이어 학습하지 않음).",
        "학습 전 · 1차 칸은 main-v0.1 실행과 realF 실행의 답을 공통 기준으로 다시 쓴 것이다(다시",
        "생성하지 않음). 자동 검사 결과다. 의미가 정확한지는 사람이 본다. probe-v0.2 · 실제 근거",
        "15건은 개발 중 반복해서 보는 진단 세트라 독립 평가가 아니다. 채점 잣대는 main-v0.1 보고와",
        "같다(main_report.judge, gold_checks_v2).",
        "",
        INPUT_NOTE,
        "",
        R3_NOTE,
        "",
        "## 실행 환경 · 학습 전 대조",
        "",
        "학습 전 대조: main-v0.2 실행에서 학습 전 모델로 다시 푼 F번호 15건 중 realF 실행과 "
        f"글자까지 같은 답 {control['same']}/{control['total']}"
        + (f" (다른 문항: {', '.join(i[-5:] for i in control['different'])})"
           if control["different"] else "") + ".",
        "",
        "환경이 '다름'인 칸이 있으면 기존 실행을 공통 기준으로 다시 쓴 것으로 보고, 응답 시간은",
        "직접 비교하지 않는다." + ("" if env_same else " 이번 비교에는 '다름'인 칸이 있다."),
        "",
        *mr._md(["항목", *envs, "비교"], envs_table),
        "",
        "## 가상 45건 (근거 0개 조합 1건 제외 → 44건) — 전체",
        "",
        *mr._md(["시점", "문항", "형식", "자동 검사 통과"], synth_total(judged, records)),
        "",
        "## 가상 44건 — task별",
        "",
        "'없는 번호 인용' · '근거 밖 숫자' · '필수 숫자 누락'은 그 문제가 있는 문항 수다.",
        "",
        *mr._md(head_s, synth_table(judged, records)),
        "",
        R3_NOTE,
        "",
        "## 근거가 있는데 '받은 자료에 없'이라고 답한 확인 후보",
        "",
        "오류 확정이 아니다. 관련 논문은 있어도 실측 결과나 특정 조건이 없다는 안내는 정상일 수",
        "있다. 대상: 가상 '전부 답하기'(생성 task 3개 × 5건)와 실제 성분 상담 중 근거로 답할 수",
        "있다고 임시로 본 4건(00046 · 00047 · 00048 · 00049. 정답 없는 자료에 붙인 임시 판단.",
        "00050은 근거 부족 문항이라 뺀다). 답에 '받은 자료에 없'이 들어 있으면 후보로 센다.",
        "종류는 512 잘림 → 인용 0개 → 인용 있음 순으로 하나만 고른다. 형식 실패는 겹쳐 센다",
        "(인용 0개인 상담 답은 형식 검사에서도 실패로 잡힌다).",
        "",
        *mr._md(head_n, nid_rows),
        "",
        "후보마다 그 말이 든 문장과 인용 번호:",
        "",
        *mr._md(["대상", "문항", "시점", "종류", "'받은 자료에 없' 문장", "답이 인용한 번호",
                 "받은 근거 번호"],
                [[d["group"], d["id"][-5:], STATE_KO[d["state"]],
                  d["kind"] + ("" if d["format_ok"] else " · 형식 실패"),
                  " / ".join(d["sentences"]).replace("|", "\\|"), " ".join(d["cited"]) or "-",
                  " ".join(d["received"])] for d in nid_details] or [["-"] * 7]),
        "",
        "참고: 전체 입력에서 '받은 자료에 없'이 나온 수(일부만 답하기 · 미루기 문항에서는 정상일",
        "수 있다).",
        "",
        *mr._md(head_n, all_rows),
        "",
        "## 반대 방향: 근거가 부족한데 답한 후보",
        "",
        "가상 '통째로 미루기' 5건은 답 방식이 '통째로 미루기'가 아닌 것, 실제 근거 부족 · 판정",
        "없음 5건(00050 · 00054 · 00055 · 00059 · 00060)은 '전부 답하기'로 분류된 것을 센다.",
        "정규식 분류라 의미 정확도가 아니다.",
        "",
        *mr._md(["대상", "시점", "후보", "문항(끝 5자리)"], over_rows),
        "",
        "## 실제 근거 15건 — F번호 원래 순서 판 (정답 없음 · 확인 후보 수)",
        "",
        *mr._md(head_r, real_table(judged_f, realf)),
        "",
        "## 실제 근거 15건 — 긴 ID 판(probe-v0.2 원문)",
        "",
        *mr._md(head_r, real_table(judged, real_long)),
        "",
        "## 가상 통과 · 실패가 바뀐 문항 (통과율 대상 44건, 같은 epoch끼리)",
        "",
        *mr._md(["비교", "통과 → 실패", "실패 → 통과"],
                [[k, ", ".join(i[-5:] for i in v["lost"]) or "-",
                  ", ".join(i[-5:] for i in v["gained"]) or "-"] for k, v in change.items()]),
        "",
        "## 답 길이 · 응답 시간 · 학습 문장 틀 (probe-v0.2 60문항)",
        "",
        "응답 시간은 실행 환경이 같을 때만 비교한다(위 실행 환경 표).",
        "",
        *mr._md(head_m, misc_table(judged, records)),
        "",
        "## 학습 데이터 · 학습 손실 (1차 · 2차)",
        "",
        LOSS_NOTE,
        "",
        *mr._md(["학습", "문항", "평균 토큰(프롬프트+정답)", "최대 토큰", "최대 정답 토큰",
                 "학습 토큰 합", "평균 정답 토큰", "성공 업데이트", "건너뜀", "학습 초"],
                data_rows),
        "",
        "평균 · 최대 토큰은 각 데이터 manifest 값이다. 학습 토큰 합 · 평균 정답 토큰은 2차부터",
        "기록한다(1차는 기록 없음).",
        "",
        *mr._md(["업데이트", "1차 학습 손실", "2차 학습 손실", "1차 학습 표본 손실",
                 "2차 학습 표본 손실"], losses),
        "",
    ]  # fmt: skip
    by_id = {r["id"]: r for r in records}
    lines += _regression_section("1차 1 epoch 통과 → 2차 1 epoch 실패 문항",
                                 change["1차 1 epoch → 2차 1 epoch"]["lost"], by_id, samples,
                                 judged, "v2_ep1")  # fmt: skip
    lines += _regression_section("1차 2 epoch 통과 → 2차 2 epoch 실패 문항",
                                 change["1차 2 epoch → 2차 2 epoch"]["lost"], by_id, samples,
                                 judged, "v2_ep2")  # fmt: skip
    lines += ["## 근거 0개 조합 (raw_diagnostic, 통과율 제외)", ""]
    for r in no_facts:
        lines += [f"**{r['id']}** — {r['meta']['question']}", ""]
        for s in STATES:
            j = judged[s][r["id"]]
            lines += [f"- {STATE_KO[s]}: 답 방식 {j['mode']} · 형식 {j['format_ok']}"]
            lines += mr._quote(samples[s][r["id"]].get("text"))
        lines.append("")
    data = {
        "states": STATES,
        "state_ko": STATE_KO,
        "sources": {
            "base_v1": {"main_v01_run": base["main_v01_run"], "realf_run": base["realf_run"]},
            "v2": str(run.name),
        },
        "base_control": control,
        "environment": {"columns": list(envs), "rows": envs_table},
        "judged": judged,
        "judged_realF_keep": judged_f,
        "not_in_data": {"answerable": nid_rows, "details": nid_details, "all": all_rows},
        "over_answer": over_rows,
        "changes": change,
        "train_data": data_rows,
        "loss_side": losses,
        "notes": [INPUT_NOTE, R3_NOTE, LOSS_NOTE,
                  "자동 검사다. 의미가 정확한지는 사람이 본다. 독립 평가가 아니다."],
    }  # fmt: skip
    files = {
        REPORT_MD: "\n".join(lines) + "\n",
        SIDE_F: side_by_side(realf, samples_f, judged_f, "F번호 원래 순서 판"),
        SIDE_LONG: side_by_side(real_long, samples, judged, "긴 ID 판(probe-v0.2 원문)"),
    }
    return data, files


def write(run: Path, v01_run: Path, realf_run: Path, probe: Path, realf_dir: Path,
          config: Path = tm2.CONFIG, r3_dir: Path = R3_DIR,
          r4_dir: Path = R4_DIR) -> dict[str, Any]:  # fmt: skip
    _cfg, spec = tm2.load_config(config)
    data, files = build(run, v01_run, realf_run, probe, realf_dir, spec, r3_dir, r4_dir)
    tt.write_json(run / REPORT_JSON, data)
    for name, text in files.items():
        (run / name).write_text(text, encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    _cfg, spec = tm2.load_config()
    runs = Path("outputs/sllm")
    parser = argparse.ArgumentParser(description="main-v0.2 비교 보고(GPU 없음)")
    parser.add_argument("--run", type=Path, required=True, help="main-v0.2 결과 폴더")
    parser.add_argument(
        "--v01-run", type=Path, default=runs / "main_runs" / spec["baseline"]["main_v01_run"]
    )
    parser.add_argument(
        "--realf-run", type=Path, default=runs / "realF_runs" / spec["baseline"]["realf_run"]
    )
    parser.add_argument(
        "--probe", type=Path, default=runs / "probe" / tm2.PROBE_NAME / "probe.jsonl"
    )
    parser.add_argument("--realf", type=Path, default=runs / "probe" / tm2.REALF_NAME)
    parser.add_argument("--r3", type=Path, default=R3_DIR, help="r3 폴더(manifest만 읽는다)")
    parser.add_argument("--r4", type=Path, default=R4_DIR, help="r4 폴더(manifest만 읽는다)")
    args = parser.parse_args(argv)  # fmt: skip
    data = write(args.run, args.v01_run, args.realf_run, args.probe, args.realf,
                 r3_dir=args.r3, r4_dir=args.r4)  # fmt: skip
    lost = data["changes"]["1차 2 epoch → 2차 2 epoch"]["lost"]
    control = data["base_control"]
    print(f"보고 저장: {args.run} · 학습 전 대조 {control['same']}/{control['total']} · "
          f"1차 2ep 통과 → 2차 2ep 실패 {len(lost)}건")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
