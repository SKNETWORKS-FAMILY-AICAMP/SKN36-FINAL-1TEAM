"""probe-v0.2-realC 보고(GPU 없음): 정리 칸 판 5건 비교와 반복 막기 시험.

- 문항마다 다섯 시점 × (영어 원문 F번호 판 | 정리 칸 판) 답을 나란히 둔다. 영어 판 답은 이번
  실행의 대조 5건이다(기존 답과 글자 비교 결과를 따로 적는다).
- 검사: 형식 · 없는 번호 · 근거 밖 숫자 · 512 잘림 · '받은 자료에 없' 문장 · 성분 이름 변형 의심
  · 문자 의심. 채점은 main_report.judge(main-v0.1 · v0.2 보고와 같은 잣대)다.
- '기대하는 답'과 맞는지는 사람이 쓴 판단 파일(claude_judgments.json)이 있으면 싣는다.
- 반복 막기: 2차 1 · 2 epoch × (설정 없음 · A · B) × 75 입력.
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from statistics import mean
from typing import Any

from sllm import base_real as br
from sllm import main_report as mr
from sllm import main_report_v02 as mr2
from sllm import probe_set_v2 as p2
from sllm import real_c_rerun as rc
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

STATE_KO = mr2.STATE_KO
ORDER = mr2.SIDE_ORDER
NOT_IN_DATA = mr2.NOT_IN_DATA
NAME_RATIO = 0.75
NAME_ALLOW = ("멜라닌",)  # 성분 이름과 비슷한 일반 낱말(색소 이름)
REPLACEMENT = "\ufffd"
REPORT_MD = "realC_report.md"
REPORT_JSON = "realC_report.json"
JUDGMENTS = "claude_judgments.json"
SETTING_KO = {
    rc.NONE: "설정 없음",
    "A": "A repetition_penalty 1.1",
    "B": "B no_repeat_ngram_size 6",
}
POOL = tuple(name for name, _iid in p2._ING)
_NUM = re.compile(r"\d+(?:\.\d+)?")
_LIT_NAME = re.compile(r"^(.+?)(?:\(([^()]*)\))?\s*관련 논문")
_PROFILE_NAME = re.compile(r"^([^()]+)")
_Q_NAME = re.compile(r"^([가-힣A-Za-z0-9]+?)(?:이랑|이|가|은|는|을|를|에|의|과|와|랑)?\s")
HEAD_NOTE = (
    "학습 없이 기존 어댑터로 다시 푼 결과다. 정리 칸 판은 번역 · 정보 정리 · 입력 길이가 함께 "
    "바뀐 입력이라, 차이가 나도 원인을 한 가지로 정할 수 없다. 5건은 원인 탐색용이고 전체 상담 "
    "성능으로 일반화하지 않는다. probe-v0.2 · 실제 근거 15건은 개발 중 반복해서 보는 진단 세트라 "
    "독립 평가가 아니다. '기대하는 답'은 모델 입력에 넣지 않았다(실행 전에 고정한 검토 기준)."
)
NAME_NOTE = (
    "이름 변형 의심: 문항의 성분 이름(근거의 성분 소개 · '○○ 관련 논문' 앞 이름 · 영문 별칭 · "
    "질문 첫 이름, 가상 문항은 가상 이름 12개)과 같은 길이 ±1 구간이 글자 비율 0.75 이상인데 "
    "글자가 다르고 정확한 이름 자리와 겹치지 않는 경우(입력 글에 나온 낱말과 '멜라닌'은 뺀다). "
    "띄어쓰기 차이도 잡힌다. 오류 확정이 "
    "아니라 사람이 볼 위치다. 문자 의심: 한글 · 라틴 · 그리스 문자 밖의 글자(한자 · 히브리 "
    "문자 등), 깨진 글자(U+FFFD), 사용자 정의 · 미할당 문자. µ · ± · 수학 기호는 세지 않는다."
)
NUM_NOTE = (
    "숫자는 글자에서 뽑은 값이라 단위 · 뜻까지 같다는 확인은 아니다. "
    "입력 토큰은 시스템 · 질문 · 근거 전체다."
)
REP_NOTE = (
    "A는 repetition_penalty 1.1(no_repeat_ngram_size 0), B는 no_repeat_ngram_size 6"
    "(repetition_penalty 1.0)이다. 설정 없음은 모델 기본값(1.0 · 0)과 같다. B의 6은 어절이 아니라 "
    "토큰 6개이고, 프롬프트 안 토큰도 반복 판단에 들어간다. 짧아졌다고 반복을 막았다는 뜻은 "
    "아니다. 실제 15건은 정답이 없어 형식 통과만 세며 정확도가 아니다."
)


class RealCReportError(ValueError):
    """결과가 모자라거나 겹쳐 보고서를 만들 수 없다."""


# --- 이름 · 문자 검사 ------------------------------------------------------------------


def names_for(record: dict[str, Any]) -> list[str]:
    """문항의 성분 이름과 별칭. 가상 문항은 가상 이름 12개 전체."""
    if record["meta"]["probe"]["source"] == "synthetic":
        return list(POOL)
    names: list[str] = []
    for fact in (record["meta"].get("facts") or {}).get("items", []):
        value = fact.get("value") or ""
        if fact["kind"] == rc.PROFILE and (m := _PROFILE_NAME.match(value)):
            names.append(m.group(1).strip())
        elif fact["kind"] == rc.LITERATURE and (m := _LIT_NAME.match(value)):
            names.append(m.group(1).strip())
            if m.group(2):
                names.append(m.group(2).strip())
    if m := _Q_NAME.match(record["meta"].get("question") or ""):
        if len(m.group(1)) >= 3:
            names.append(m.group(1))
    return [n for n in dict.fromkeys(names) if len(n) >= 3]


def input_text(record: dict[str, Any]) -> str:
    facts = (record["meta"].get("facts") or {}).get("items", [])
    return "\n".join([record["meta"].get("question") or "", *(f.get("value") or "" for f in facts)])


def _word(text: str, i: int, j: int) -> str:
    """구간을 띄어쓰기 · 문장부호 · 인용 괄호까지 넓힌 낱말."""
    stop = set(" \n\t.,!?;:()[]{}'\"/·")
    while i > 0 and text[i - 1] not in stop:
        i -= 1
    while j < len(text) and text[j] not in stop:
        j += 1
    return text[i:j]


def name_suspects(text: str, names: list[str], given: str = "") -> list[dict[str, str]]:
    """정식 이름과 비슷하지만 글자가 다른 구간. 입력 글에 있는 낱말 · NAME_ALLOW는 뺀다."""
    covered = set()
    for n in names:
        start = text.find(n)
        while start >= 0:
            covered |= set(range(start, start + len(n)))
            start = text.find(n, start + 1)
    found: list[dict[str, str]] = []
    taken: set[int] = set()
    for n in sorted(names, key=len, reverse=True):
        best: dict[tuple[int, int], float] = {}
        for size in (len(n) - 1, len(n), len(n) + 1):
            for i in range(0, max(len(text) - size + 1, 0)):
                span = set(range(i, i + size))
                if span & covered or span & taken:
                    continue
                w = text[i : i + size]
                if w[0].isspace() or w[-1].isspace() or "[" in w or "]" in w:
                    continue
                if w in given or any(a in w for a in NAME_ALLOW):
                    continue
                ratio = SequenceMatcher(None, n.lower(), w.lower()).ratio()
                if ratio >= NAME_RATIO and w.lower() != n.lower():
                    best[(i, size)] = ratio
        for (i, size), _r in sorted(best.items(), key=lambda kv: -kv[1]):
            span = set(range(i, i + size))
            if span & taken:
                continue
            taken |= span
            word = _word(text, i, i + size)
            if any(f["found"] == word and f["name"] == n for f in found):
                continue
            found.append({"name": n, "found": word, "around": text[max(0, i - 8) : i + size + 8]})
    return found


def char_suspects(text: str) -> list[str]:
    bad = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Co", "Cn") or ch == REPLACEMENT:
            bad.append(ch)
        elif cat.startswith("L"):
            name = unicodedata.name(ch, "")
            if not any(k in name for k in ("HANGUL", "LATIN", "GREEK")) and ch != "µ":
                bad.append(ch)
    return list(dict.fromkeys(bad))


def numbers(text: str) -> list[str]:
    return sorted(set(_NUM.findall(text)), key=lambda x: (float(x), x))


# --- 읽기 -----------------------------------------------------------------------


def load_state_rows(
    path: Path, ids: list[str], states: tuple[str, ...], label: str, setting: str | None = None
) -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in states}
    want = set(ids)
    for row in tt.read_jsonl(path):
        if row.get("id") not in want:
            continue
        if row.get("stage") == "generate" or "error" in row:
            raise RealCReportError(f"{label} {row.get('model')} {row['id']} 생성 오류가 있습니다")
        if setting is not None and row.get("setting", rc.NONE) != setting:
            raise RealCReportError(f"{label}: 설정 {row.get('setting')}이 {setting}이 아닙니다")
        state = row.get("model")
        if state not in out:
            raise RealCReportError(f"{label}: 모르는 시점 {state}")
        if row["id"] in out[state]:
            raise RealCReportError(f"{label} {state}에 {row['id']}가 두 번 있습니다")
        out[state][row["id"]] = row
    for state, rows in out.items():
        if set(rows) != want:
            raise RealCReportError(f"{label} {state}: {len(rows)}/{len(want)}건")
    return out


def speed_note(control_rows: dict[str, dict[str, dict]], v02_realf: Path) -> str:
    """같은 답인 대조 5건(2차)의 응답 시간을 이번 실행과 main-v0.2 실행에서 비교한다."""
    now = [r.get("generate_sec") or 0 for s in rc.REP_STATES for r in control_rows[s].values()]
    prev = [
        r.get("generate_sec") or 0
        for r in tt.read_jsonl(v02_realf)
        if r.get("id") in rc.IDS and r.get("model") in ("ep1", "ep2")
    ]
    if not now or not prev:
        return ""
    return (
        f"응답 시간 주의: 2차 대조 5건(설정 없음, 글자까지 같은 답)의 평균 응답 시간이 이번 실행 "
        f"{mean(now):.2f}초, main-v0.2 실행 {mean(prev):.2f}초다. pod마다 속도가 달라 '평균 초'는 "
        "재사용한 설정 없음과 A · B 사이에 비교하지 않는다."
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# --- 정리 칸 5건 ------------------------------------------------------------------------


def check_row(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    j = mr.judge(record, sample)
    text = sample.get("text") or ""
    nid = mr2.not_in_data(text, j)
    j["not_in_data"] = nid.get("sentences", []) if nid["hit"] else []
    j["name_suspects"] = name_suspects(text, names_for(record), input_text(record))
    j["char_suspects"] = char_suspects(text)
    j["repetition"] = br.repetition(text)
    return j


def card_table(judged: dict[str, dict[str, dict[str, dict]]]) -> list[list[str]]:
    rows = []
    for state in ORDER:
        for ver, ko in (("en", "영어 F판"), ("ko", "정리 칸 판")):
            items = list(judged[ver][state].values())
            n = len(items)
            rows.append(
                [
                    STATE_KO[state],
                    ko,
                    f"{sum(i['format_ok'] for i in items)}/{n}",
                    str(sum(bool(i["unknown_ids"]) for i in items)),
                    str(sum(bool(i.get("outside_numbers")) for i in items)),
                    str(sum(i["finish_reason"] == "length" for i in items)),
                    str(sum(bool(i["not_in_data"]) for i in items)),
                    str(sum(bool(i["name_suspects"]) for i in items)),
                    str(sum(bool(i["char_suspects"]) for i in items)),
                ]
            )
    return rows


def _warn(j: dict[str, Any]) -> str:
    w = []
    if j["finish_reason"] == "length":
        w.append("512 잘림")
    if not j["format_ok"]:
        w.append(f"형식 실패({j['error']})")
    if j["unknown_ids"]:
        w.append(f"없는 번호 {j['unknown_ids']}")
    if j.get("outside_numbers"):
        w.append(f"근거 밖 숫자 {[m['value'] for m in j['outside_numbers']]}")
    if j["not_in_data"]:
        w.append(f"'{NOT_IN_DATA}' {len(j['not_in_data'])}문장")
    if j["name_suspects"]:
        w.append(
            "이름 변형 의심 " + ", ".join(f"{s['found']}←{s['name']}" for s in j["name_suspects"])
        )
    if j["char_suspects"]:
        w.append(f"문자 의심 {j['char_suspects']}")
    return " · ".join(w) or "표시 없음"


def card_section(rec_en, rec_ko, samples, judged, expected, judgments) -> list[str]:
    rid = rec_ko["id"]
    lines = [
        f"### {rid[-5:]} · {rec_ko['behavior']}",
        "",
        f"질문: {rec_ko['meta']['question']}",
        "",
        f"기대하는 답(파일 원문): {expected['expected']}",
        "",
    ]
    lines += [f"> {n}" for n in expected.get("notes", [])]
    if expected.get("notes"):
        lines.append("")
    lines += ["'기대하는 답'과 맞는지 (Claude 판단 · 사람 확인 필요):", ""]
    lines += mr._md(
        ["시점", "영어 F판", "정리 칸 판"],
        [
            [
                STATE_KO[s],
                judgments.get(rid, {}).get(s, {}).get("en", "작성 전"),
                judgments.get(rid, {}).get(s, {}).get("ko", "작성 전"),
            ]
            for s in ORDER
        ],
    )
    lines.append("")
    for state in ORDER:
        lines.append(f"#### {STATE_KO[state]}")
        lines.append("")
        for ver, ko in (("en", "영어 F판"), ("ko", "정리 칸 판")):
            j = judged[ver][state][rid]
            lines.append(f"**{ko}** — {_warn(j)}")
            lines += mr._quote(samples[ver][state][rid].get("text"))
            lines += [f"> '{NOT_IN_DATA}' 문장: {s}" for s in j["not_in_data"]]
            lines.append("")
    return lines


def input_rows(keep, realc, prompt_tokens) -> list[list[str]]:
    """바꾼 근거마다 원문 숫자와 정리 칸 숫자, 입력 토큰."""
    rows = []
    by_id = {r["id"]: r for r in keep}
    for r in realc:
        old = {f["fact_id"]: f for f in by_id[r["id"]]["meta"]["facts"]["items"]}
        for f in r["meta"]["facts"]["items"]:
            if f["value"] == old[f["fact_id"]]["value"]:
                continue
            a, b = numbers(old[f["fact_id"]]["value"]), numbers(f["value"])
            only_a = [x for x in a if x not in b]
            only_b = [x for x in b if x not in a]
            tok = prompt_tokens.get(r["id"], {})
            rows.append(
                [
                    r["id"][-5:],
                    f["fact_id"],
                    " ".join(a) or "-",
                    " ".join(b) or "-",
                    " ".join(only_a) or "-",
                    " ".join(only_b) or "-",
                    f"{tok.get('f_keep', '기록 없음')} → {tok.get('realC', '기록 없음')}",
                ]
            )
    return rows


# --- 반복 막기 ------------------------------------------------------------------------


def rep_judge(records: list[dict], rows: dict[str, dict[str, dict]]) -> dict[str, dict[str, dict]]:
    return {s: {r["id"]: check_row(r, rows[s][r["id"]]) for r in records} for s in rows}


def rep_table(rep: dict[str, dict[str, dict[str, dict[str, dict]]]], probe, realf) -> list:
    """rep[setting][which][state][id] → judged."""
    synth = [
        r["id"]
        for r in probe
        if r["meta"]["probe"]["source"] == "synthetic" and r["meta"]["probe"]["in_pass_rate"]
    ]
    rows = []
    for state in rc.REP_STATES:
        for setting in (rc.NONE, *rc.REP):
            p, f = rep[setting]["probe"][state], rep[setting]["realF"][state]
            items = list(p.values()) + list(f.values())
            samples = rep[setting]["_samples"][state]
            rows.append(
                [
                    STATE_KO[state],
                    SETTING_KO[setting] + rep[setting]["_label"],
                    f"{sum(i['finish_reason'] == 'length' for i in items)}/{len(items)}",
                    f"{sum(i['finish_reason'] == 'stop' for i in items)}/{len(items)}",
                    f"{sum(i['repetition'] > 0.2 for i in items)}/{len(items)}",
                    f"{mean(s.get('new_tokens') or 0 for s in samples):.1f}",
                    f"{mean(s.get('generate_sec') or 0 for s in samples):.2f}",
                    f"{sum(bool(p[i]['auto_pass']) for i in synth)}/{len(synth)}",
                    f"{sum(i['format_ok'] for i in f.values())}/{len(f)}",
                    f"{sum(bool(i['name_suspects']) for i in items)}/{len(items)}",
                    f"{sum(bool(i['char_suspects']) for i in items)}/{len(items)}",
                ]
            )
    return rows


def _broke(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    why = []
    if before.get("auto_pass") and not after.get("auto_pass"):
        why.append(f"자동 검사 실패 {after['failed_checks']}")
    if before["format_ok"] and not after["format_ok"]:
        why.append(f"형식 실패({after['error']})")
    if before["finish_reason"] != "length" and after["finish_reason"] == "length":
        why.append("512 잘림")
    if not before["name_suspects"] and after["name_suspects"]:
        why.append("이름 변형 의심 " + ", ".join(s["found"] for s in after["name_suspects"]))
    if not before["char_suspects"] and after["char_suspects"]:
        why.append(f"문자 의심 {after['char_suspects']}")
    if not before["unknown_ids"] and after["unknown_ids"]:
        why.append(f"없는 번호 {after['unknown_ids']}")
    if not before.get("outside_numbers") and after.get("outside_numbers"):
        why.append("근거 밖 숫자")
    return why


def new_failures(rep, probe, realf) -> list[dict[str, Any]]:
    out = []
    for which, records in (("probe", probe), ("realF", realf)):
        for state in rc.REP_STATES:
            for setting in rc.REP:
                for r in records:
                    before = rep[rc.NONE][which][state][r["id"]]
                    after = rep[setting][which][state][r["id"]]
                    why = _broke(before, after)
                    if why:
                        out.append(
                            {
                                "which": which,
                                "state": state,
                                "setting": setting,
                                "record": r,
                                "why": why,
                            }
                        )
    return out


def check_counts(fails: list[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for state in rc.REP_STATES:
        for setting in rc.REP:
            sel = [f for f in fails if f["state"] == state and f["setting"] == setting]
            kinds: dict[str, int] = {}
            for f in sel:
                for w in f["why"]:
                    key = w.split("(")[0].split(" [")[0].split(" ")[0:2]
                    k = " ".join(key)
                    kinds[k] = kinds.get(k, 0) + 1
            rows.append(
                [
                    STATE_KO[state],
                    SETTING_KO[setting],
                    str(len(sel)),
                    ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "-",
                ]
            )
    return rows


# --- 만들기 ---------------------------------------------------------------------------


def build(
    run: Path, realc_dir: Path, realf_dir: Path, probe_path: Path, runs: Path, realf_runs: Path
) -> tuple[dict[str, Any], str]:
    _cfg, spec = tm2.load_config()
    summary = _read_json(run / "summary.json")
    config = _read_json(run / "config.json")
    manifest = _read_json(realc_dir / "manifest.json")
    realc = rc.load_realc(realc_dir, realf_dir, spec)
    keep = tm2.load_realf(realf_dir, spec)
    keep5 = [r for r in keep if r["id"] in rc.IDS]
    probe = tt.load_probe(probe_path, spec["probe_sha256"])
    ids5 = list(rc.IDS)
    samples = {
        "ko": load_state_rows(run / rc.SAMPLES_C, ids5, rc.STATES, "정리 칸"),
        "en": load_state_rows(run / rc.CONTROL_F, ids5, rc.STATES, "대조 영어 F판"),
    }
    prev = rc.load_prev(runs, realf_runs)
    control = {
        s: [i for i in ids5 if samples["en"][s][i].get("text") != prev[s][i]] for s in rc.STATES
    }
    judged = {
        "ko": {
            s: {r["id"]: check_row(r, samples["ko"][s][r["id"]]) for r in realc} for s in rc.STATES
        },
        "en": {
            s: {r["id"]: check_row(r, samples["en"][s][r["id"]]) for r in keep5} for s in rc.STATES
        },
    }
    judgments = _read_json(run / JUDGMENTS)

    # 반복 막기
    pids, fids = [r["id"] for r in probe], [r["id"] for r in keep]
    v02 = runs / rc.V02_RUN
    rep: dict[str, Any] = {}
    for setting in (rc.NONE, *rc.REP):
        part: dict[str, Any] = {"_samples": {}}
        label = ""
        for which, ids, recs in (("probe", pids, probe), ("realF", fids, keep)):
            path = run / rc.rep_file(setting, which)
            if setting == rc.NONE and not path.exists():
                src = v02 / (tm2.PROBE_SAMPLES if which == "probe" else tm2.REALF_SAMPLES)
                raw = load_state_rows(src, ids, ("ep1", "ep2"), f"main-v0.2 {which}")
                rows = {"v2_ep1": raw["ep1"], "v2_ep2": raw["ep2"]}
                label = " (main-v0.2 실행 답 재사용)"
            else:
                rows = load_state_rows(path, ids, rc.REP_STATES, f"{setting} {which}", setting)
                label = " (이번 실행에서 다시 생성)" if setting == rc.NONE else ""
            part[which] = rep_judge(recs, rows)
            for s in rc.REP_STATES:
                part["_samples"].setdefault(s, []).extend(rows[s].values())
            part.setdefault("_rows", {})[which] = rows
        part["_label"] = label
        rep[setting] = part
    fails = new_failures(rep, probe, keep)

    env = {
        "main-v0.2 실행": mr2._env(
            _read_json(v02 / "config.json"), _read_json(v02 / "summary.json")
        ),
        "realC 실행": mr2._env(config, summary),
    }
    gen = summary.get("generation_config", {}).get("model_generation_config") or {}

    lines = [
        "# probe-v0.2-realC 정리 칸 판 5건 · 반복 막기 시험 (학습 없음)",
        "",
        HEAD_NOTE,
        "",
        "## 실행 환경 · 대조",
        "",
    ]
    lines += mr._md(["항목", *env, "비교"], mr2.env_rows(env))
    lines += [
        "",
        f"모델 기본 생성 설정의 repetition_penalty: {gen.get('repetition_penalty')} · "
        f"no_repeat_ngram_size: {gen.get('no_repeat_ngram_size')} "
        "(null이면 1.0 · 0으로 동작 = 설정 없음).",
        "",
    ]
    lines += [
        "대조: 이번 실행에서 영어 F판 상담 5건을 다시 풀어 기존 답과 글자 비교 "
        "(학습 전 · 1차는 realF 실행, 2차는 main-v0.2 실행).",
        "",
    ]
    lines += mr._md(
        ["시점", "글자까지 같음", "다른 문항"],
        [
            [
                STATE_KO[s],
                f"{len(ids5) - len(control[s])}/{len(ids5)}",
                ", ".join(i[-5:] for i in control[s]) or "-",
            ]
            for s in ORDER
        ],
    )
    lines += [
        "",
        "## 입력: 바꾼 근거의 숫자 보존 · 입력 토큰",
        "",
        f"바꾼 literature 근거 {manifest.get('changed_count')}개. " + NUM_NOTE,
        "",
    ]
    lines += mr._md(
        [
            "문항",
            "근거",
            "원문 숫자",
            "정리 칸 숫자",
            "원문에만",
            "정리 칸에만",
            "입력 토큰(영어 → 정리 칸)",
        ],
        input_rows(keep, realc, summary.get("prompt_tokens", {})),
    )
    lines += ["", "## 정리 칸 5건 — 시점별 집계", "", NAME_NOTE, ""]
    lines += mr._md(
        [
            "시점",
            "판",
            "형식",
            "없는 번호",
            "근거 밖 숫자",
            "512 잘림",
            f"'{NOT_IN_DATA}'",
            "이름 변형 의심",
            "문자 의심",
        ],
        card_table(judged),
    )
    lines += ["", "## 정리 칸 5건 — 문항별 답 나란히", ""]
    by_en = {r["id"]: r for r in keep5}
    expected = manifest.get("expected", {})
    for r in realc:
        lines += card_section(
            by_en[r["id"]], r, samples, judged, expected.get(r["id"], {}), judgments
        )
    lines += [
        "## 반복 막기 시험 (2차 1 · 2 epoch, probe 60 + F번호 15 = 75 입력)",
        "",
        REP_NOTE,
        "",
    ]
    lines += mr._md(
        [
            "시점",
            "설정",
            "512 잘림",
            "EOS 종료",
            "반복 4-gram >0.2",
            "평균 출력 토큰",
            "평균 초",
            "가상 자동 검사 통과",
            "실제 15 형식",
            "이름 변형 의심",
            "문자 의심",
        ],
        rep_table(rep, probe, keep),
    )
    note = speed_note(samples["en"], v02 / tm2.REALF_SAMPLES)
    if note:
        lines += ["", note]
    lines += [
        "",
        "설정 없음 대비 A · B에서 새로 나빠진 입력 수와 종류(한 입력에 여러 종류 가능):",
        "",
    ]
    lines += mr._md(["시점", "설정", "새로 나빠진 입력", "종류"], check_counts(fails))
    lines += ["", "### 새로 나빠진 입력의 답 원문", ""]
    if not fails:
        lines += ["없음.", ""]
    for f in fails:
        r, s, which = f["record"], f["state"], f["which"]
        label = "probe-v0.2" if which == "probe" else "F번호 판"
        task = mr.TASK_KO.get(r["task"], r["task"])
        lines += [
            f"#### {label} {r['id'][-5:]} · {task} · {r['behavior']} · {STATE_KO[s]} · "
            f"{SETTING_KO[f['setting']]}",
            "",
            f"질문: {r['meta']['question']}",
            "",
            f"나빠진 점: {' · '.join(f['why'])}",
            "",
            "**설정 없음**",
        ]
        lines += mr._quote(rep[rc.NONE]["_rows"][which][s][r["id"]].get("text"))
        lines += ["", f"**{SETTING_KO[f['setting']]}**"]
        lines += mr._quote(rep[f["setting"]]["_rows"][which][s][r["id"]].get("text"))
        lines.append("")
    data = {
        "control": {
            s: {"same": len(ids5) - len(control[s]), "different": control[s]} for s in rc.STATES
        },
        "card_table": card_table(judged),
        "rep_table": rep_table(rep, probe, keep),
        "new_failures": [
            {
                "which": f["which"],
                "state": f["state"],
                "setting": f["setting"],
                "id": f["record"]["id"],
                "why": f["why"],
            }
            for f in fails
        ],
        "none_source": rep[rc.NONE]["_label"].strip(" ()") or "이번 실행",
    }
    return data, "\n".join(lines) + "\n"


def write(
    run: Path, realc_dir: Path, realf_dir: Path, probe: Path, runs: Path, realf_runs: Path
) -> dict[str, Any]:
    data, text = build(run, realc_dir, realf_dir, probe, runs, realf_runs)
    tt.write_json(run / REPORT_JSON, data)
    (run / REPORT_MD).write_text(text, encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="probe-v0.2-realC 보고(GPU 없음)")
    parser.add_argument("--run", type=Path, required=True, help="realC 결과 폴더")
    parser.add_argument("--realc", type=Path, default=rc.OUT_DIR)
    parser.add_argument("--realf", type=Path, default=rc.REALF_DIR)
    parser.add_argument("--probe", type=Path, default=rc.PROBE_DIR / "probe.jsonl")
    parser.add_argument("--runs", type=Path, default=rc.RUNS_DIR)
    parser.add_argument("--realf-runs", type=Path, default=rc.REALF_RUNS_DIR)
    args = parser.parse_args(argv)
    data = write(args.run, args.realc, args.realf, args.probe, args.runs, args.realf_runs)
    same = ", ".join(f"{s} {v['same']}/5" for s, v in data["control"].items())
    print(
        f"보고 저장: {args.run / REPORT_MD} · 대조 {same} · "
        f"반복 설정으로 새로 나빠진 입력 {len(data['new_failures'])}건"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
