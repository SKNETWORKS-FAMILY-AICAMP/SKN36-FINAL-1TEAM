"""진단 실험(diag-v0.1) 결과 표. 숫자와 원문만 적고 좋다 · 나쁘다 판단은 쓰지 않는다.

실행 (ml 폴더에서):
    python -m sllm.probe_report --run outputs/sllm/diag_runs/<결과 폴더> \
        --probe outputs/sllm/probe/probe-v0.1/probe.jsonl

읽는 파일: 결과 폴더의 probe_samples.jsonl · log.jsonl · summary.json · config.json, probe.jsonl.
쓰는 파일: 결과 폴더의 probe_report.md · probe_report.json.

지표(학습 전 base · 학습 후 adapter 각각, 20건 중 몇 건):
- 형식 통과: train_trial.score_output의 format_ok(서비스 검사와 같은 규칙).
- 없는 ID 인용: 생성 태스크는 [대괄호] 인용 중 받은 fact_id에 없는 것, 질문 이해는
  ingredient_ids 중 받은 후보에 없는 것이 하나라도 있으면 1건.
- 판정 일치: 받은 사실에 판정(TL-04 · TL-13 결과)이 있는 문항만 센다. 받은 판정어가 답에 모두 있고,
  받지 않은 판정 표현(VERDICT_WORDS)이 답에 없으면 일치.
- 학습 정답 틀 문구 사용: gold-rules-v0의 고정 문구(TEMPLATE_PHRASES)가 답에 하나라도 있으면 1건.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from sllm.schema import UNDERSTAND, adapt_context, adapt_facts

CITATION = re.compile(r"\[([^\[\]\s]+)\]")
VERDICT_IN_FACT = re.compile(r"검토 결과\(TL-\d+\): (.+)$")
# 판정 · 허용 여부를 나타내는 표현. 받은 판정에 없으면 '판정을 만든 것'으로 센다
VERDICT_WORDS = (
    "주의 필요", "확인 필요", "허용", "사용 가능", "문제 없", "문제없", "금지", "불가",
    "추천하지 않", "안전",
)  # fmt: skip
# gold-rules-v0 고정 문구(태스크별). 질문 이해는 정답이 JSON이라 키 순서 문자열로 본다
TEMPLATE_PHRASES: dict[str, tuple[str, ...]] = {
    UNDERSTAND: ('{"intent": ', "어떤 성분을 말씀하시는지 알려 주세요."),
    "ingredient_consult": ("에 대해 받은 근거는 다음과 같습니다.", "받은 근거에는 "),
    "combination_explain": (
        "의 검토 결과입니다.",
        "조합 검토(TL-13): ",
        "규제 검토(TL-04): ",
        "결과가 '확인 필요'인 항목은 출시 전 별도 확인이 필요합니다.",
    ),
    "experiment_note": (
        "실험 노트 초안",
        "참고한 성분 근거",
        "검토 대상 및 근거",
        "실험 결과: 받은 근거에 아직 없습니다.",
    ),
}
MODELS = ("base", "adapter")
LOSS_BIN = 10
TENDENCY_NOTE = "20건이라 경향만 볼 수 있다. 이 수치로 모델 · 설정의 좋고 나쁨을 판단하지 않는다."


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def given_verdicts(record: dict[str, Any]) -> list[str]:
    facts = (record["meta"].get("facts") or {}).get("items") or []
    found = []
    for f in facts:
        m = VERDICT_IN_FACT.search(str(f.get("value", "")))
        if m:
            found.append(m.group(1).strip())
    return found


def invented_ids(record: dict[str, Any], text: str) -> list[str]:
    if record["task"] == UNDERSTAND:
        allowed = adapt_context(record["meta"]["context"])["allowed_ids"]
        try:
            data = json.loads(text[text.find("{") : text.rfind("}") + 1])
        except ValueError:
            return []
        ids = data.get("ingredient_ids") if isinstance(data, dict) else None
        return [i for i in ids if i not in allowed] if isinstance(ids, list) else []
    fact_ids = {f["fact_id"] for f in adapt_facts(record["meta"]["facts"])}
    return [c for c in dict.fromkeys(CITATION.findall(text)) if c not in fact_ids]


def verdict_words(text: str) -> list[str]:
    return [w for w in VERDICT_WORDS if w in text]


def verdict_match(record: dict[str, Any], text: str) -> bool | None:
    """받은 판정이 없으면 None(세지 않음)."""
    given = set(given_verdicts(record))
    if not given:
        return None
    used = set(verdict_words(text))
    # "문제없" · "문제 없"처럼 겹치는 표현은 하나로 본다
    extra = {w for w in used - given if not any(w in g for g in given)}
    return given <= used and not extra


def phrases(record: dict[str, Any], text: str) -> list[str]:
    return [p for p in TEMPLATE_PHRASES[record["task"]] if p in text]


def judge(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    text = sample.get("text") or ""
    score = sample.get("score") or {}
    bad = invented_ids(record, text)
    used = phrases(record, text)
    return {
        "id": record["id"],
        "format_ok": bool(score.get("format_ok")),
        "error": score.get("error"),
        "status": score.get("status"),
        "invented_ids": bad,
        "verdict_match": verdict_match(record, text),
        "verdict_words": verdict_words(text),
        "template_phrases": used,
        "finish_reason": sample.get("finish_reason"),
        "new_tokens": sample.get("new_tokens"),
    }


def table(records: list[dict[str, Any]], judged: dict[str, dict[str, dict[str, Any]]]) -> dict:
    out = {}
    for model in MODELS:
        rows = [judged[model][r["id"]] for r in records if r["id"] in judged[model]]
        verdict_rows = [j for j in rows if j["verdict_match"] is not None]
        out[model] = {
            "n": len(rows),
            "format_ok": sum(j["format_ok"] for j in rows),
            "invented_ids": sum(1 for j in rows if j["invented_ids"]),
            "verdict_match": sum(1 for j in verdict_rows if j["verdict_match"]),
            "verdict_n": len(verdict_rows),
            "template_phrases": sum(1 for j in rows if j["template_phrases"]),
            "errors": _count(j["error"] for j in rows if j["error"]),
        }
    return out


def _count(values) -> dict[str, int]:
    result: dict[str, int] = {}
    for v in values:
        result[v] = result.get(v, 0) + 1
    return result


def loss_bins(log: list[dict[str, Any]], size: int = LOSS_BIN) -> list[dict[str, Any]]:
    """업데이트 size회마다 학습 손실 평균 · 최소 · 최대와 그 구간 끝 학습률."""
    train = [e for e in log if e.get("event") == "train" and e.get("update")]
    bins: dict[int, list[dict[str, Any]]] = {}
    for e in train:
        bins.setdefault((e["update"] - 1) // size, []).append(e)
    rows = []
    for k in sorted(bins):
        losses = [float(e["train_loss"]) for e in bins[k]]
        rows.append(
            {
                "updates": f"{k * size + 1}-{k * size + len(losses)}",
                "mean": round(sum(losses) / len(losses), 4),
                "min": round(min(losses), 4),
                "max": round(max(losses), 4),
                "lr_end": bins[k][-1]["lr"],
            }
        )
    return rows


def build_report(run: Path, probe: Path, pairs: int = 5) -> tuple[dict[str, Any], str]:
    records = read_jsonl(probe)
    by_id = {r["id"]: r for r in records}
    samples = [s for s in read_jsonl(run / "probe_samples.jsonl") if "text" in s]
    texts: dict[str, dict[str, str]] = {m: {} for m in MODELS}
    judged: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in MODELS}
    for s in samples:
        if s["model"] in texts and s["id"] in by_id:
            texts[s["model"]][s["id"]] = s["text"]
            judged[s["model"]][s["id"]] = judge(by_id[s["id"]], s)
    log = read_jsonl(run / "log.jsonl") if (run / "log.jsonl").exists() else []
    summary = _load(run / "summary.json")
    config = _load(run / "config.json")
    data = {
        "note": TENDENCY_NOTE,
        "gpu": (config.get("gpu") or {}).get("name"),
        "total_sec": summary.get("total_sec"),
        "train_sec": (summary.get("training") or {}).get("train_sec"),
        "table": table(records, judged),
        "loss_bins": loss_bins(log),
        "eval_loss": [
            {"update": e["update"], "eval_loss": e["eval_loss"]}
            for e in log
            if e.get("event") == "eval"
        ],
        "items": [
            {
                "id": r["id"],
                "task": r["task"],
                "style": r["meta"]["style"],
                "category": r["meta"]["category"],
                "question": r["meta"]["question"],
                **{m: judged[m].get(r["id"]) for m in MODELS},
            }
            for r in records
        ],
    }
    return data, render(data, records, texts, pairs)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _pair_ids(records: list[dict[str, Any]], n: int) -> list[str]:
    """태스크마다 normal 1건씩 + 근거 부족 1건(앞에서부터). 고르는 규칙은 고정이다."""
    picked: list[str] = []
    for task in TEMPLATE_PHRASES:
        for r in records:
            if r["task"] == task and r["meta"]["category"] == "normal":
                picked.append(r["id"])
                break
    for r in records:
        if r["meta"]["category"] == "insufficient" and r["task"] != UNDERSTAND:
            picked.append(r["id"])
            break
    return picked[:n]


def _quote(text: str | None) -> str:
    if text is None:
        return "(답 없음)"
    return "```\n" + text.replace("```", "'''") + "\n```"


def render(data: dict, records: list[dict], texts: dict[str, dict[str, str]], pairs: int) -> str:
    t = data["table"]
    lines = [
        "# 진단 실험 diag-v0.1 결과 (틀 밖 질문 probe-v0.1)",
        "",
        f"> {TENDENCY_NOTE}",
        "",
        f"GPU: {data['gpu']} · 전체 걸린 시간: {data['total_sec']}초 · "
        f"학습 시간: {data['train_sec']}초",
        "",
        "## 지표 (20건 중)",
        "",
        "| 지표 | 학습 전 4B | 진단 학습 4B |",
        "|---|---|---|",
    ]
    b, a = t["base"], t["adapter"]
    lines += [
        f"| 형식 통과 | {b['format_ok']} | {a['format_ok']} |",
        f"| 없는 ID 인용 | {b['invented_ids']} | {a['invented_ids']} |",
        f"| 판정 일치 (판정이 주어진 {a['verdict_n']}건 중) | "
        f"{b['verdict_match']} | {a['verdict_match']} |",
        f"| 학습 정답 틀 문구 사용 | {b['template_phrases']} | {a['template_phrases']} |",
        f"| 형식 오류 종류 | {_fmt(b['errors'])} | {_fmt(a['errors'])} |",
        "",
        "## 문항별",
        "",
        "| ID | 태스크 | 분류 | 말투 | 학습 전: 형식 · 상태 · 틀 문구 "
        "| 진단 학습: 형식 · 상태 · 틀 문구 |",
        "|---|---|---|---|---|---|",
    ]
    for item in data["items"]:
        lines.append(
            f"| {item['id'][-2:]} | {item['task']} | {item['category']} | {item['style']} | "
            f"{_cell(item['base'])} | {_cell(item['adapter'])} |"
        )
    for category, title in (
        ("insufficient", "근거 부족 4건"),
        ("out_of_scope", "서비스 범위 밖 4건"),
    ):
        lines += ["", f"## {title} 답 원문", ""]
        for r in records:
            if r["meta"]["category"] != category:
                continue
            lines += [f"### {r['id']} ({r['task']}) — 질문: {r['meta']['question']}", ""]
            for model, label in (("base", "학습 전"), ("adapter", "진단 학습")):
                lines += [f"{label}:", _quote(texts[model].get(r["id"])), ""]
    lines += ["", f"## 학습 전 · 후 답 비교 {pairs}쌍 (원문)", ""]
    by_id = {r["id"]: r for r in records}
    for pid in _pair_ids(records, pairs):
        r = by_id[pid]
        lines += [
            f"### {pid} ({r['task']} · {r['meta']['style']}) — 질문: {r['meta']['question']}",
            "",
        ]
        for model, label in (("base", "학습 전"), ("adapter", "진단 학습")):
            lines += [f"{label}:", _quote(texts[model].get(pid)), ""]
    lines += [
        "## 학습 손실 (업데이트 10회 단위)",
        "",
        "| 업데이트 | 평균 | 최소 | 최대 | 구간 끝 학습률 |",
    ]
    lines.append("|---|---|---|---|---|")
    for row in data["loss_bins"]:
        lines.append(
            f"| {row['updates']} | {row['mean']} | {row['min']} | {row['max']} "
            f"| {row['lr_end']:.2e} |"
        )
    lines += ["", "확인 손실(학습에 들어간 고정 10건, 참고): "]
    lines.append(" · ".join(f"{e['update']}회 {e['eval_loss']:.4f}" for e in data["eval_loss"]))
    return "\n".join(lines) + "\n"


def _fmt(counts: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "-"


def _cell(j: dict[str, Any] | None) -> str:
    if j is None:
        return "-"
    form = "통과" if j["format_ok"] else (j["error"] or "실패")
    status = j["status"] or "-"
    return f"{form} · {status} · {len(j['template_phrases'])}개"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="진단 실험 결과 표(숫자 · 원문만)")
    parser.add_argument("--run", type=Path, required=True, help="train_trial 결과 폴더")
    parser.add_argument("--probe", type=Path, required=True, help="probe.jsonl")
    args = parser.parse_args(argv)
    data, text = build_report(args.run, args.probe)
    (args.run / "probe_report.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.run / "probe_report.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
