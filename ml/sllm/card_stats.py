"""민지 님 시험 카드 파일을 모델에 넣기 전에 세는 도구(GPU 없음, 모델 호출 없음).

세는 것: 결과 방향별 장수 · 방향 칸 없는 비율, 결과 글 길이 분포, 비교 대상 말 종류,
카드 성분 이름과 후보 이름이 다른 장수, 입력 토큰 수(토크나이저가 있으면).

카드 글은 화면과 보고 파일에 옮기지 않는다. 숫자와 카드 번호만 적는다.
실행: PYTHONPATH=. python -m sllm.card_stats ml/data/.../카드.json [--tokens]
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

# 사다리 시험(card-shape-v1)과 같은 칸. 이번 시험 기준(확정 아님): 450자부터 p 누락, 600자부터 잘림.
LENGTH_BINS = ((150, "~150"), (300, "151~300"), (450, "301~450"), (600, "451~600"))
OVER_LAST = "601~"
# 민지 님 규칙: '일부 좋아짐' · '엇갈림'은 방향 칸을 빼고 넘긴다.
NO_FIELD = "(칸 없음)"
TRAIN_V03_NO_FIELD = (37, 260)  # 3차 학습 상담 카드: 방향 칸 없음 37 / 260

COMPARATOR = re.compile(
    r"(?:위약|기제|대조|비교|미처리|무처치)군|"
    r"(?:위약|기제|대조\s*제품?|아무것도)(?:을|를)?\s*(?:바른|바르지\s*않은|쓴|쓰지\s*않은)\s*(?:군|쪽)|"
    r"(?:처음|사용\s*전|시작\s*전)"
)
FIELD = re.compile(r"(?:^| / )([^:/]+?): ")
# p값 괄호: (p = 0.01) · (p < 0.1, 0.05 기준에는 못 미침). 그 밖의 괄호는 '남은 괄호'로 센다.
PAREN = re.compile(r"\(([^()]*)\)")
P_PAREN = re.compile(r"^\s*p\s*[=<>≤≥]")


def leftover_parens(text: str) -> list[str]:
    """결과 글에서 p값 괄호가 아닌 괄호 안의 말."""
    return [m.group(1) for m in PAREN.finditer(text) if not P_PAREN.match(m.group(1))]


def fields(value: str) -> dict[str, str]:
    """'칸: 값 / 칸: 값' 모양을 칸별로 나눈다. '○○ 관련 논문 정리: '는 '머리말'로 둔다."""
    out: dict[str, str] = {}
    if head := re.match(r"\s*(.+?관련 논문 정리):\s*", value):
        out["머리말"] = head.group(1)
        value = value[head.end() :]
    marks = list(FIELD.finditer(value))
    if marks and marks[0].start() > 0:
        out["머리말"] = value[: marks[0].start()]
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(value)
        out[m.group(1).strip()] = value[m.end() : end].strip()
    return out


def head_name(value: str) -> str | None:
    """'바쿠치올 관련 논문 정리: …'의 성분 이름."""
    m = re.match(r"\s*(.+?)\s*관련 논문 정리", value)
    return m.group(1) if m else None


def card_rows(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for i, card in enumerate(raw):
        req = card["모델에_보내는_요청"]
        src = card.get("서버만_보관하는_출처표", {})
        card_no = next((v.get("card_no") for v in src.values() if v.get("card_no")), f"#{i + 1}")
        cands = [c["name"] for c in req["context"]["ingredient_candidates"]]
        for item in req["facts"]["items"]:
            value = item["value"]
            f = fields(value)
            result = f.get("결과", "")
            head = head_name(value)
            form = f.get("농도 · 제형", "")
            rows.append({
                "card_no": card_no,
                "fact_id": item.get("fact_id"),
                "direction": f.get("결과 방향") or NO_FIELD,
                "result_chars": len(result),
                "leftover_parens": leftover_parens(result),
                "comparators": [re.sub(r"\s+", " ", m.group(0)) for m in
                                COMPARATOR.finditer(result)],
                "head_name": head,
                "candidates": cands,
                "head_not_candidate": head is not None and head not in cands,
                "candidate_not_in_form": not any(c in form for c in cands),
                "value": value,
            })  # fmt: skip
    return rows


def length_bin(n: int) -> str:
    for limit, label in LENGTH_BINS:
        if n <= limit:
            return label
    return OVER_LAST


def summarize(rows: list[dict[str, Any]], tokens: list[int] | None = None) -> dict[str, Any]:
    n = len(rows)
    directions = Counter(r["direction"] for r in rows)
    lengths = [r["result_chars"] for r in rows]
    comps = Counter(c for r in rows for c in r["comparators"])
    no_field = directions.get(NO_FIELD, 0)
    out: dict[str, Any] = {
        "cards": n,
        "direction": dict(directions.most_common()),
        "no_direction_field": no_field,
        "no_direction_field_pct": round(100 * no_field / n, 1) if n else None,
        "train_v03_no_field_pct": round(100 * TRAIN_V03_NO_FIELD[0] / TRAIN_V03_NO_FIELD[1], 1),
        "result_chars": {
            "min": min(lengths, default=None),
            "median": statistics.median(lengths) if lengths else None,
            "max": max(lengths, default=None),
            "bins": {
                label: sum(length_bin(x) == label for x in lengths)
                for label in [b[1] for b in LENGTH_BINS] + [OVER_LAST]
            },
        },  # fmt: skip
        "comparators": dict(comps.most_common()),
        "cards_without_comparator": [r["card_no"] for r in rows if not r["comparators"]],
        "head_not_candidate": [r["card_no"] for r in rows if r["head_not_candidate"]],
        "candidate_not_in_form": [r["card_no"] for r in rows if r["candidate_not_in_form"]],
        "over_450": [r["card_no"] for r in rows if r["result_chars"] > 450],
        "leftover_parens": {r["card_no"]: r["leftover_parens"] for r in rows
                            if r["leftover_parens"]},
    }  # fmt: skip
    if tokens is not None:
        out["input_tokens"] = {"min": min(tokens), "median": statistics.median(tokens),
                               "max": max(tokens)}  # fmt: skip
    return out


def input_tokens(raw: list[dict[str, Any]]) -> list[int]:
    """dev2 어댑터 → prompt-v5 메시지 → Qwen3-4B 채팅 틀 토큰 수(GPU 없음)."""
    from transformers import AutoTokenizer

    from sllm import dev2_adapter as da

    tok = AutoTokenizer.from_pretrained("Qwen/Qwen3-4B")
    counts = []
    for card in raw:
        adapted = da.adapt_request(card["모델에_보내는_요청"])
        text = tok.apply_chat_template(
            da.to_messages(adapted),
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        counts.append(len(tok(text)["input_ids"]))
    return counts


def adapter_warnings(raw: list[dict[str, Any]]) -> dict[str, list[str]]:
    """dev2 어댑터가 경고를 낸 카드(카드 번호 → 경고 코드)."""
    from sllm import dev2_adapter as da

    out = {}
    for i, card in enumerate(raw):
        adapted = da.adapt_request(card["모델에_보내는_요청"])
        if adapted.warnings:
            src = card.get("서버만_보관하는_출처표", {})
            no = next((v.get("card_no") for v in src.values() if v.get("card_no")), f"#{i + 1}")
            out[no] = list(adapted.warnings)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", type=Path)
    ap.add_argument("--tokens", action="store_true", help="입력 토큰 수도 센다")
    args = ap.parse_args()
    raw = json.loads(args.path.read_text(encoding="utf-8"))
    rows = card_rows(raw)
    summary = summarize(rows, input_tokens(raw) if args.tokens else None)
    summary["adapter_warnings"] = adapter_warnings(raw)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
