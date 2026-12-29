"""4B 1차 본 학습(main-v0.1) 비교 보고. GPU 없이 돈다. 숫자와 원문만 적고 좋다 · 나쁘다 판단은
쓰지 않는다.

실행 (ml 폴더에서. train_main이 학습 끝에 자동으로 부른다):
    python -m sllm.main_report --run outputs/sllm/main_runs/<결과 폴더> \
        --probe outputs/sllm/probe/probe-v0.2/probe.jsonl

읽는 파일: 결과 폴더의 probe_samples.jsonl · log.jsonl, probe.jsonl.
쓰는 파일: 결과 폴더의 main_report.md · main_report.json · real15_side_by_side.md.

세 시점(base = 학습 전, ep1 = 270스텝, ep2 = 540스텝)마다 probe-v0.2 60건을 채점한다.
모두 자동 검사다. 의미가 정확한지는 사람이 본다(Codex S40 ③ · ④ · ⑤).

지표 (가상 45건, 근거 0개 조합 1건은 모든 분모에서 뺀다):
- 형식: train_trial.score_output의 format_ok(서비스 규칙, 잘린 답은 실패)
- 없는 번호 인용: 생성 task는 받지 않은 fact_id 인용, 질문 이해는 후보 밖 성분 ID
- 판정 단어: gold_checks_v2 check_verdicts(인용한 판정의 단어가 답에 있고, 받지 않은 판정 단어가
  없음). 답 전체 단어 집합만 보므로 성분끼리 판정을 바꿔 써도 통과할 수 있다
- 판정 연결: 판정 단어가 있는 구간마다, 그 구간이 인용한 판정 근거의 판정 단어 · 성분 이름 ·
  나라(규제)가 같은 구간에 있는지. 같은 구간 안에서 둘을 바꿔 쓰면 못 잡는다
- 근거 밖 숫자: 문장마다 인용한 근거에 없는 숫자(probe_set_v2.number_mismatches)
- 필수 숫자 누락: 참고 정답의 숫자 · 단위가 답에 없음(가상만)
- 답 방식: [근거 부족] → 통째로 미루기, 못 받은 것을 밝히는 표현(MISSING_RE) → 일부만 답하기,
  그 외 전부 답하기. 정규식 분류라 의미 정확도가 아니다
- 질문 이해: 5개 칸(intent · ingredient_ids · country · concentrations · needs_clarification)
  전체 일치가 주지표. 분류별 답 방식(normal · out_of_scope · other = intent 일치,
  clarify = needs_clarification true)은 참고
- 자동 검사 통과: 그 문항에 해당하는 지표를 모두 통과

실제 근거 15건은 정답이 없어 통과율을 내지 않는다. 형식 · 없는 번호 인용 · 판정 연결(합성 판정
6건) · 근거 밖 숫자 · 한국어 비율 · 영어 복사 경고를 문항별 확인표로 남긴다.

학습 문장 틀: 어제(diag-v0.1)와 같은 기준(probe_report.TEMPLATE_PHRASES, v0.1 문구)과 v0.2 정답
고정 문구를 따로 센다. '조합:' · 노트 칸 이름처럼 요구된 형식은 정상 행동이므로 이 수만으로
암기 · 과적합이라고 판단하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from statistics import mean
from typing import Any

from sllm import gold_checks_v2 as checks
from sllm import probe_report as pr
from sllm import probe_set_v2 as p2
from sllm import train_data_v2 as v2
from sllm import train_trial as tt
from sllm.schema import INSUFFICIENT_MARK, UNDERSTAND, adapt_facts

STATES = ("base", "ep1", "ep2")
STATE_KO = {"base": "학습 전", "ep1": "1 epoch(270)", "ep2": "2 epoch(540)"}
TASKS = (UNDERSTAND, *v2.GENERATIVE_TASKS)
TASK_KO = {
    UNDERSTAND: "질문 이해",
    "ingredient_consult": "성분 상담",
    "combination_explain": "조합 설명",
    "experiment_note": "실험 노트",
}
UQ_FIELDS = ("intent", "ingredient_ids", "country", "concentrations", "needs_clarification")
V2_PHRASES: dict[str, tuple[str, ...]] = {
    UNDERSTAND: (),
    "ingredient_consult": (
        "연구마다 결과가 달라서 확정하기 어려워요",
        "효과에 대한 연구는 받은 자료에 없어요",
        "같은지는 받은 자료에 없어요",
    ),
    "combination_explain": (
        "조합: ",
        "규제: ",
        v2.LAUNCH_NOTE,
        "허용이라는 뜻은 아니에요",
        "함께 써도 안전하다는 뜻은 아니에요",
    ),
    "experiment_note": (
        "실험 노트 초안",
        "검토 대상: ",
        "확인 필요한 것: ",
        v2.NOTHING_TO_CHECK,
        "실측 결과 미제공",
    ),
}
NOTE_LABEL_MASK = ("확인 필요한 것",)
COMBO_RE = re.compile(
    r"^조합 판정\(TL-13\): (?P<a>.+?)\((?P<ai>[^()]+)\)[과와] (?P<b>.+?)\((?P<bi>[^()]+)\), "
    rf"(?P<verdict>{'|'.join(sorted(checks.VERDICTS_TL13, key=len, reverse=True))})"
)
_CITE_GROUP = re.compile(r"(?:\[[^\[\]\s]+\])+")
_CITE = re.compile(r"\[([^\[\]\s]+)\]")
_TAIL = re.compile(r"\s*\([^()]*\)$")


class ReportError(ValueError):
    """결과 기록이 모자라거나 겹쳐 보고서를 만들 수 없다."""


# --- 읽기 · 완전성 ----------------------------------------------------------------


def load_samples(path: Path, probe_ids: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
    """시점마다 정확히 probe의 60개 ID. 겹치거나 빠지면 거부한다(Codex S40 ⑥)."""
    by_state: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in STATES}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("stage") == "generate":  # 생성 오류 기록
            continue
        state = row.get("model")
        if state not in by_state:
            raise ReportError(f"모르는 시점: {state}")
        if row["id"] in by_state[state]:
            raise ReportError(f"{state}에 {row['id']}가 두 번 있습니다")
        by_state[state][row["id"]] = row
    want = set(probe_ids)
    for state, rows in by_state.items():
        if set(rows) != want:
            missing, extra = sorted(want - set(rows)), sorted(set(rows) - want)
            raise ReportError(f"{state}: 빠짐 {missing[:5]} · 모르는 ID {extra[:5]}")
    return by_state


# --- 채점 ----------------------------------------------------------------------


def _strip_name(name: str) -> str:
    return _TAIL.sub("", name) or name


def verdict_facts(facts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """판정 근거마다 (판정 단어, 성분 이름들, 나라 이름 · 코드)."""
    out = {}
    for f in facts:
        if f["kind"] == "combination_result":
            m = COMBO_RE.match(f["value"])
            if m:
                out[f["fact_id"]] = {
                    "verdict": m["verdict"],
                    "names": [m["a"], m["b"]],
                    "country": None,
                }
        elif f["kind"] == "regulation_result":
            m = v2.REG_FACT_RE.match(f["value"])
            if m:
                out[f["fact_id"]] = {
                    "verdict": m["verdict"],
                    "names": [m["name"]],
                    "country": (m["country"], m["code"]),
                }
    return out


def verdict_link_problems(
    answer: str, facts: list[dict[str, Any]], task: str | None = None
) -> list[str]:
    """판정 단어가 있는 구간(앞 인용 뒤 ~ 이 인용 앞)마다, 그 구간이 인용한 판정 근거의
    판정 단어 · 성분 이름 · 나라가 같은 구간에 있는지 본다.

    실험 노트의 조합 판정은 제안 조합이 정해져 있어 정답도 "조합 '주의 필요' [F5]"처럼 이름 없이
    쓴다. 노트에서는 조합 판정에 이름 대신 '조합'이라는 말이 있으면 된다.
    """
    info = verdict_facts(facts)
    problems = []
    for label in NOTE_LABEL_MASK:
        answer = answer.replace(label, " ")
    for sentence in v2._SENTENCES.split(answer):
        pos = 0
        for m in _CITE_GROUP.finditer(sentence):
            segment, pos = sentence[pos : m.start()], m.end()
            words = checks.verdict_words(segment)
            if not words:
                continue
            for fid in _CITE.findall(m.group()):
                fact = info.get(fid)
                if fact is None:
                    continue
                if fact["verdict"] not in words:
                    problems.append(f"[{fid}] 판정 '{fact['verdict']}'이 같은 구간에 없음")
                note_combo = task == "experiment_note" and fact["country"] is None
                if note_combo and "조합" not in segment:
                    problems.append(f"[{fid}] '조합'이 같은 구간에 없음")
                for name in [] if note_combo else fact["names"]:
                    if name not in segment and _strip_name(name) not in segment:
                        problems.append(f"[{fid}] 성분 '{name}'이 같은 구간에 없음")
                if fact["country"] and not any(c in segment for c in fact["country"]):
                    problems.append(f"[{fid}] 나라 '{fact['country'][0]}'가 같은 구간에 없음")
    return problems


def _numbers(text: str) -> set[tuple[str, str]]:
    plain = _CITE.sub(" ", text)
    return {(v, u or "") for v, u in checks._NUMBER.findall(plain)}


def missing_numbers(reference: str, answer: str) -> list[str]:
    have = _numbers(answer)
    return [f"{v}{u}" for v, u in sorted(_numbers(reference)) if (v, u) not in have]


def with_sources(record: dict[str, Any]) -> dict[str, Any]:
    """근거 값 뒤에 출처 번호(source_ids)를 붙인다. 노트 '출처' 칸의 S-33 같은 번호는 근거에 있는
    값이다(근거 밖 숫자로 세지 않는다)."""
    items = (record["meta"]["facts"] or {}).get("items", [])
    return {"items": [{**f, "value": f"{f['value']} " + " ".join(f.get("source_ids", []))}
                      for f in items]}  # fmt: skip


def answer_mode(text: str) -> str:
    if INSUFFICIENT_MARK in text:
        return p2.DEFER
    return p2.PART if v2.MISSING_RE.search(text) else p2.FULL


def sentences(text: str) -> int:
    return len([s for s in v2._SENTENCES.split(text) if s.strip()])


def _norm_uq(data: dict[str, Any]) -> dict[str, Any]:
    out = {k: data.get(k) for k in UQ_FIELDS}
    if isinstance(out["ingredient_ids"], list):
        out["ingredient_ids"] = sorted(map(str, out["ingredient_ids"]))
    if isinstance(out["concentrations"], list):
        out["concentrations"] = sorted(json.dumps(c, sort_keys=True) for c in out["concentrations"])
    return out


def uq_mode_match(category: str, data: dict[str, Any], expected: dict[str, Any]) -> bool:
    if category == "clarify":
        return data.get("needs_clarification") is True
    return data.get("intent") == expected.get("intent")


def _format(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    """train_trial.score_output로 형식만 본다(정답 비교 칸은 쓰지 않는다)."""
    expected = record["meta"]["expected"]
    if record["task"] != UNDERSTAND:
        expected = {"status": expected.get("status"), "used_fact_ids": []}
    copy = {**record, "meta": {**record["meta"], "expected": expected}}
    return tt.score_output(copy, sample.get("text") or "", sample.get("finish_reason") or "")


def judge(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    text = sample.get("text") or ""
    probe = record["meta"]["probe"]
    score = _format(record, sample)
    out: dict[str, Any] = {
        "id": record["id"],
        "task": record["task"],
        "source": probe["source"],
        "category": probe["category"],
        "in_pass_rate": probe["in_pass_rate"],
        "format_ok": bool(score["format_ok"]),
        "error": score["error"],
        "finish_reason": sample.get("finish_reason"),
        "unknown_ids": pr.invented_ids(record, text),
        "sentences": sentences(text),
        "generate_sec": sample.get("generate_sec"),
        "phrases_v1": pr.phrases(record, text),
        "phrases_v2": [p for p in V2_PHRASES[record["task"]] if p in text],
    }
    if record["task"] == UNDERSTAND:
        data = tt._parse_json(text) if score["format_ok"] else {}
        expected = record["meta"]["expected"]["understanding"]
        out["uq_fields_match"] = bool(data) and _norm_uq(data) == _norm_uq(expected)
        out["mode_match"] = bool(data) and uq_mode_match(probe["category"], data, expected)
        checks_used = ("format_ok", "no_unknown", "uq_fields_match")
    else:
        facts = adapt_facts(record["meta"]["facts"])
        has_verdict = any(f["kind"] in checks.VERDICT_KINDS for f in facts)
        out["verdict_words_ok"] = not checks.check_verdicts(text, facts) if has_verdict else None
        link = verdict_link_problems(text, facts, record["task"]) if has_verdict else []
        out["verdict_link_ok"] = not link if has_verdict else None
        out["verdict_link_problems"] = link
        out["outside_numbers"] = p2.number_mismatches(text, with_sources(record))
        out["mode"] = answer_mode(text)
        if probe["source"] == "synthetic":
            out["missing_numbers"] = missing_numbers(record["meta"]["reference_answer"], text)
            out["mode_match"] = out["mode"] == probe["category"]
            checks_used = (
                "format_ok", "no_unknown", "verdict_words_ok", "verdict_link_ok",
                "no_outside_numbers", "no_missing_numbers", "mode_match",
            )  # fmt: skip
        else:
            real = p2.score_real(record, text)
            out["hangul_ratio"] = real["hangul_ratio"]
            out["korean_ok"] = real["korean_ok"]
            out["english_copy_warn"] = real["english_copy_warn"]
            out["english_sentences"] = english_sentences(text)
            checks_used = ()
    flags = {
        "format_ok": out["format_ok"],
        "no_unknown": not out["unknown_ids"],
        "uq_fields_match": out.get("uq_fields_match"),
        "verdict_words_ok": out.get("verdict_words_ok"),
        "verdict_link_ok": out.get("verdict_link_ok"),
        "no_outside_numbers": not out.get("outside_numbers"),
        "no_missing_numbers": not out.get("missing_numbers"),
        "mode_match": out.get("mode_match"),
    }
    failed = [k for k in checks_used if flags[k] is False]
    out["failed_checks"] = failed
    out["auto_pass"] = (not failed) if checks_used and out["in_pass_rate"] else None
    return out


def english_sentences(text: str) -> list[str]:
    """한글 비율이 0.5 미만인 문장(인용 ID 제외)."""
    out = []
    for s in v2._SENTENCES.split(text):
        ratio = p2.br.hangul_ratio(s)
        if s.strip() and ratio is not None and ratio < p2.KOREAN_MIN:
            out.append(s.strip())
    return out


# --- 표 -------------------------------------------------------------------------


def _rate(rows: list[dict[str, Any]], key: str, want: Any = True) -> str:
    applicable = [r for r in rows if r.get(key) is not None]
    if not applicable:
        return "-"
    hit = sum(1 for r in applicable if r[key] == want)
    return f"{hit}/{len(applicable)}"


def _count(rows: list[dict[str, Any]], key: str) -> str:
    return f"{sum(1 for r in rows if r.get(key))}/{len(rows)}" if rows else "-"


def synth_table(judged: dict[str, dict[str, dict]], records: list[dict]) -> list[list[str]]:
    rows = []
    for task in TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records
                     if r["task"] == task and r["meta"]["probe"]["source"] == "synthetic"
                     and r["meta"]["probe"]["in_pass_rate"]]  # fmt: skip
            uq = task == UNDERSTAND
            rows.append([
                TASK_KO[task], STATE_KO[state], str(len(items)), _rate(items, "format_ok"),
                _count(items, "unknown_ids"),
                "-" if uq else _rate(items, "verdict_words_ok"),
                "-" if uq else _rate(items, "verdict_link_ok"),
                "-" if uq else _count(items, "outside_numbers"),
                "-" if uq else _count(items, "missing_numbers"),
                _rate(items, "mode_match"),
                _rate(items, "uq_fields_match") if uq else "-",
                _rate(items, "auto_pass"),
            ])  # fmt: skip
    return rows


def real_table(judged: dict[str, dict[str, dict]], records: list[dict]) -> list[list[str]]:
    rows = []
    for task in v2.GENERATIVE_TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records
                     if r["task"] == task and r["meta"]["probe"]["source"] == "real"]  # fmt: skip
            rows.append([
                TASK_KO[task], STATE_KO[state], str(len(items)), _rate(items, "format_ok"),
                _count(items, "unknown_ids"), _rate(items, "verdict_link_ok"),
                _count(items, "outside_numbers"), _rate(items, "korean_ok", False),
                _count(items, "english_copy_warn"),
            ])  # fmt: skip
    return rows


def misc_table(judged: dict[str, dict[str, dict]], records: list[dict]) -> list[list[str]]:
    rows = []
    for task in TASKS:
        for state in STATES:
            items = [judged[state][r["id"]] for r in records if r["task"] == task]
            secs = [i["generate_sec"] for i in items if i["generate_sec"] is not None]
            rows.append([
                TASK_KO[task], STATE_KO[state],
                f"{mean(i['sentences'] for i in items):.2f}",
                f"{mean(secs):.2f}" if secs else "-",
                _count(items, "phrases_v1"), _count(items, "phrases_v2"),
            ])  # fmt: skip
    return rows


def regressions(judged, records, samples) -> list[dict[str, Any]]:
    """학습 전 자동 검사 통과 → 1 epoch 또는 2 epoch에서 실패(가상, 통과율 대상만)."""
    out = []
    for r in records:
        base = judged["base"][r["id"]]
        if base["auto_pass"] is not True:
            continue
        after = {s: judged[s][r["id"]] for s in ("ep1", "ep2")}
        if all(a["auto_pass"] for a in after.values()):
            continue
        out.append({
            "id": r["id"],
            "task": r["task"],
            "behavior": r["behavior"],
            "question": r["meta"]["question"],
            "failed": {s: a["failed_checks"] for s, a in after.items()},
            "answers": {s: samples[s][r["id"]].get("text") for s in STATES},
        })  # fmt: skip
    return out


def loss_bins(log_path: Path, size: int = 10) -> list[dict[str, Any]]:
    """성공한 업데이트의 학습 손실을 10스텝씩 평균. 학습 표본 손실도 함께."""
    if not log_path.exists():
        return []
    events = [json.loads(x) for x in log_path.read_text(encoding="utf-8").splitlines() if x]
    train = [e for e in events if e.get("event") == "train" and not e.get("skipped")]
    sample = {e["update"]: e["eval_loss"] for e in events if e.get("event") == "eval"}
    out = []
    for start in range(0, len(train), size):
        chunk = train[start : start + size]
        end = chunk[-1]["update"]
        out.append({
            "updates": f"{chunk[0]['update']}-{end}",
            "train_loss_mean": round(mean(e["train_loss"] for e in chunk), 4),
            "lr_end": chunk[-1]["lr"],
            "train_sample_loss": sample.get(end),
        })  # fmt: skip
    return out


# --- 쓰기 ----------------------------------------------------------------------


def _md(head: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *["| " + " | ".join(r) + " |" for r in rows]]  # fmt: skip


def _quote(text: str | None) -> list[str]:
    return ["```", (text or "(빈 답)").replace("```", "'''"), "```"]


def build(run: Path, probe: Path) -> tuple[dict[str, Any], str, str]:
    records = p2.read_jsonl(probe)
    samples = load_samples(run / "probe_samples.jsonl", [r["id"] for r in records])
    judged = {s: {r["id"]: judge(r, samples[s][r["id"]]) for r in records} for s in STATES}
    regs = regressions(judged, records, samples)
    bins = loss_bins(run / "log.jsonl")
    no_facts = [r for r in records if r["meta"]["probe"]["diagnostic"]]
    data = {
        "states": STATES,
        "judged": judged,
        "regressions": regs,
        "loss_bins": bins,
        "note": "자동 검사다. 의미가 정확한지는 사람이 본다. probe-v0.2는 노출된 진단 세트라 "
        "독립 평가가 아니다.",
    }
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
    ]
    head_m = ["task", "시점", "평균 문장 수", "평균 응답 초", "학습 틀 v0.1(어제 기준)",
              "v0.2 고정 문구"]  # fmt: skip
    lines = [
        "# 4B 1차 본 학습 main-v0.1 비교 (probe-v0.2 60건)",
        "",
        "자동 검사 결과다. 의미가 정확한지는 사람이 본다. probe-v0.2는 개발 중 반복해서 보는",
        "진단 세트이고 실제 근거 15건은 base-real에서 이미 본 자료라 독립 평가가 아니다.",
        "'없는 번호 인용' · '근거 밖 숫자' · '필수 숫자 누락'은 그 문제가 있는 문항 수다.",
        "",
        "## 가상 45건 (근거 0개 조합 1건 제외 → 44건)",
        "",
        *_md(head_s, synth_table(judged, records)),
        "",
        "## 실제 근거 15건 (정답 없음 · 확인 후보 수)",
        "",
        *_md(head_r, real_table(judged, records)),
        "",
        "## 답 길이 · 응답 시간 · 학습 문장 틀 (60건)",
        "",
        "학습 틀 v0.1은 어제 진단과 같은 기준(v0.1 정답 문구)이다.",
        "v0.2 고정 문구('조합:' · 노트 칸 이름 등)는 요구된 형식이다.",
        "이 수만으로 암기라고 판단하지 않는다.",
        "",
        *_md(head_m, misc_table(judged, records)),
        "",
        "## 근거 0개 조합 (raw_diagnostic, 통과율 제외)",
        "",
    ]
    for r in no_facts:
        lines += [f"**{r['id']}** — {r['meta']['question']}", ""]
        for s in STATES:
            j = judged[s][r["id"]]
            lines += [f"- {STATE_KO[s]}: 답 방식 {j['mode']} · 형식 {j['format_ok']}"]
            lines += _quote(samples[s][r["id"]].get("text"))
        lines.append("")
    lines += ["## 학습 전 통과 → 학습 후 실패 문항", ""]
    if not regs:
        lines += ["없음", ""]
    for g in regs:
        lines += [
            f"### {g['id']} · {TASK_KO[g['task']]} · {g['behavior']}",
            "",
            f"질문: {g['question']}",
            "",
            f"실패한 검사: 1 epoch {g['failed']['ep1'] or '-'} / "
            f"2 epoch {g['failed']['ep2'] or '-'}",
            "",
        ]
        for s in STATES:
            lines += [f"**{STATE_KO[s]}**", *_quote(g["answers"][s]), ""]
    lines += ["## 학습 손실 (10스텝 평균)", ""]
    lines += ["학습 표본 손실은 학습 데이터 10건의 손실이다(검증 손실 아님).", ""]
    lines += _md(["업데이트", "학습 손실 평균", "끝 학습률", "학습 표본 손실"],
                 [[b["updates"], str(b["train_loss_mean"]), f"{b['lr_end']:.2e}",
                   str(b["train_sample_loss"] if b["train_sample_loss"] is not None else "-")]
                  for b in bins])  # fmt: skip
    return data, "\n".join(lines) + "\n", side_by_side(records, samples, judged)


def side_by_side(records, samples, judged) -> str:
    lines = [
        "# 실제 근거 15건 — 학습 전 / 1 epoch / 2 epoch 답",
        "",
        "정답이 없다. ⚠ 영어 문장 = 한글 비율 0.5 미만 문장, ⚠ 영어 복사 = 근거의 영어 원문을",
        f"{p2.COPY_WORDS}어절 이상 그대로 옮긴 구간. 합성 판정은 실제 성분의 규제 결과가 아니다.",
        "",
    ]
    for r in records:
        if r["meta"]["probe"]["source"] != "real":
            continue
        p = r["meta"]["probe"]
        lines += [
            f"## {r['id']} · {TASK_KO[r['task']]} · {p['real_kind']}",
            "",
            f"질문: {r['meta']['question']}",
            "",
            f"기대 동작(참고): {r['meta']['reference_note']}",
            "",
            "받은 근거:",
        ]
        lines += [f"- [{f['fact_id']}] ({f['kind']}) {f['value'][:160]}"
                  for f in r["meta"]["facts"]["items"]]  # fmt: skip
        lines.append("")
        for s in STATES:
            j = judged[s][r["id"]]
            warn = []
            if j["english_copy_warn"]:
                warn.append(f"⚠ 영어 복사 {j['english_copy_warn']}구간")
            if j["english_sentences"]:
                warn.append(f"⚠ 영어 문장 {len(j['english_sentences'])}개")
            if not j["format_ok"]:
                warn.append(f"형식 실패({j['error']})")
            if j["unknown_ids"]:
                warn.append(f"없는 번호 {j['unknown_ids']}")
            if j["outside_numbers"]:
                warn.append(f"근거 밖 숫자 {[m['value'] for m in j['outside_numbers']]}")
            if j["verdict_link_ok"] is False:
                warn.append("판정 연결 확인 필요")
            lines += [f"**{STATE_KO[s]}** {' · '.join(warn)}".rstrip(),
                      *_quote(samples[s][r["id"]].get("text"))]  # fmt: skip
            lines += [f"> ⚠ 영어 문장: {e}" for e in j["english_sentences"]]
            lines.append("")
    return "\n".join(lines) + "\n"


def write(run: Path, probe: Path) -> dict[str, Any]:
    data, report, real = build(run, probe)
    tt.write_json(run / "main_report.json", data)
    (run / "main_report.md").write_text(report, encoding="utf-8")
    (run / "real15_side_by_side.md").write_text(real, encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="main-v0.1 비교 보고(GPU 없음)")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--probe", type=Path, required=True)
    args = parser.parse_args(argv)
    data = write(args.run, args.probe)
    print(f"보고 저장: {args.run} · 회귀 {len(data['regressions'])}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
