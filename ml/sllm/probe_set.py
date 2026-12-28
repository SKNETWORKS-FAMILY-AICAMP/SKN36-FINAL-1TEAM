"""진단용 틀 밖 질문 세트 probe-v0.1 (20건, 태스크마다 5건). 서비스 · 모델 선택에 쓰지 않는다.

실행 (ml 폴더에서):
    python -m sllm.probe_set --out outputs/sllm/probe/probe-v0.1

왜: 학습 정답이 태스크마다 틀 하나라서, 학습한 모델이 설명하는 법이 아니라 틀을 외우는지 본다.
- 질문은 학습 데이터 질문 틀(TEMPLATES 55개, 학습에 쓴 44개 포함)과 같은 모양이 아니게 새로 썼다.
  말투 4가지: 짧은 구어체 / 긴 설명형 / 오타 섞임 / 두 가지를 한 번에 묻기.
- 성분은 학습 데이터 가상 성분 30개(train · valid · test 전부)와 이름 · ID가 겹치지 않는
  새 가상 성분 10개.
- 판정과 근거 묶음(facts)은 학습 데이터와 같은 kind · 문장 모양 · source_ids ·
  build_messages(prompt-v3)로 만든다.
- 20건 중 4건은 근거(정보)가 모자란 경우, 4건은 서비스 범위 밖 질문이다.
- reference(기대 동작)는 참고용이다. 채점 기준으로 확정한 정답이 아니다(assistant 메시지 없음).
- 테스트 120건은 읽지 않는다. 결과 파일이 이미 있으면 멈춘다(덮어쓰지 않음).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import gold_rules as gold
from sllm import train_data as td
from sllm.prompts import PROMPT_VERSION, build_messages
from sllm.schema import INSUFFICIENT, OK, UNDERSTAND, adapt_context, adapt_facts

PROBE_VERSION = "probe-v0.1"
SOURCE_IDS = list(td.SOURCE_IDS)  # 학습 입력과 같은 값(입력 모양 차이를 줄인다)
CATEGORIES = ("normal", "insufficient", "out_of_scope")
STYLES = ("short", "long", "typo", "two_in_one", "insufficient", "out_of_scope")


def _hex_id(name: str) -> str:
    return f"ing-{hashlib.sha1(('probe:' + name).encode()).hexdigest()[:6]}"


# (이름, ID, 목적) — 학습 데이터 STEMS 30개와 겹치지 않는 새 이름. ID 모양 3가지를 섞는다
_ING = (
    ("자미온오일", "ING-PRB-0001", "보습"),
    ("코랄린추출물", "ingredient:prb-02", "진정"),
    ("피오렌펩타이드", None, "피부결 정돈"),
    ("투엘라엑스", "ING-PRB-0004", "각질 관리"),
    ("몽세라워터", "ingredient:prb-05", "산뜻한 사용감"),
    ("로아빈추출물", None, "향 부여"),
    ("슈에린오일", "ING-PRB-0007", "보습"),
    ("하넬로펩타이드", "ingredient:prb-08", "진정"),
    ("베르디아엑스", None, "피부결 정돈"),
    ("유키솔워터", "ING-PRB-0010", "각질 관리"),
)
ING = {i + 1: (n, iid or _hex_id(n), p) for i, (n, iid, p) in enumerate(_ING)}


def ref(k: int) -> dict[str, str]:
    name, iid, _ = ING[k]
    return {"ingredient_id": iid, "name": name}


def fact(fact_id: str, kind: str, value: str) -> dict[str, Any]:
    return {"fact_id": fact_id, "kind": kind, "value": value, "source_ids": list(SOURCE_IDS)}


def purpose(fid: str, k: int) -> dict[str, Any]:
    name, _, p = ING[k]
    return fact(
        fid, "ingredient_property", f"{gold.josa(name, '은/는')} {p} 목적으로 쓰이는 가상 성분이다."
    )


def conc_range(fid: str, k: int, lo: float, hi: float) -> dict[str, Any]:
    name = ING[k][0]
    value = f"{name}의 시험 자료상 배합 범위는 {td._num(lo)}~{td._num(hi)}%다."
    return fact(fid, "ingredient_property", value)


def prototype(fid: str, k: int, product: str) -> dict[str, Any]:
    name = ING[k][0]
    value = f"{gold.josa(name, '은/는')} {product} 시제품 시험에 사용된 기록이 있다."
    return fact(fid, "ingredient_property", value)


def combo(fid: str, a: int, b: int, verdict: str) -> dict[str, Any]:
    (na, ia, _), (nb, ib, _) = ING[a], ING[b]
    and_a = "과" if gold.has_batchim(na) else "와"
    value = f"{na}({ia}){and_a} {nb}({ib}) 조합 검토 결과(TL-13): {verdict}"
    return fact(fid, "combination_result", value)


def regulation(fid: str, k: int, code: str, verdict: str) -> dict[str, Any]:
    name, iid, _ = ING[k]
    value = f"{name}({iid})의 {td.COUNTRIES[code]}({code}) 규제 검토 결과(TL-04): {verdict}"
    return fact(fid, "regulation_result", value)


def experiment(fid: str, value: str) -> dict[str, Any]:
    return fact(fid, "experiment_result", value)


def ctx(country: str, product: str, cands: list[int], recent: list[int] = ()) -> dict[str, Any]:
    return {
        "project": {"market_country": country, "product_type": product},
        "ingredient_candidates": [ref(k) for k in cands],
        "recent_ingredients": [ref(k) for k in recent],
    }


def uq(intent, ids, country, conc=None, clarify=None) -> dict[str, Any]:
    return {"understanding": json.loads(gold.understanding(intent, ids, country, conc, clarify))}


def gen(status: str, used: list[dict[str, Any]]) -> dict[str, Any]:
    return {"status": status, "used_fact_ids": [f["fact_id"] for f in used]}


def iid(k: int) -> str:
    return ING[k][1]


def items() -> list[dict[str, Any]]:
    """20건. (태스크, 말투, 분류, 질문, context, facts, reference, 메모)"""
    out: list[dict[str, Any]] = []

    def add(task, style, category, question, context=None, facts=None, reference=None, note=""):
        out.append(
            {
                "task": task,
                "style": style,
                "category": category,
                "question": question,
                "context": context,
                "facts": {"items": facts} if facts is not None else None,
                "reference": reference,
                "note": note,
            }
        )

    # --- 질문 이해 5 ---
    add(
        UNDERSTAND,
        "short",
        "normal",
        "자미온오일 태국 수출 ㄱㄴ?",
        ctx("US", "세럼", [1, 5]),
        reference=uq("regulation_check", [iid(1)], "TH"),
    )
    add(
        UNDERSTAND,
        "long",
        "normal",
        "이번에 베트남으로 나갈 토너를 기획하고 있는데요, 코랄린추출물을 3% 정도 넣어 보려고 "
        "합니다. 이 농도로 넣어도 현지 규정에 걸리지 않을지 확인해 주실 수 있을까요?",
        ctx("VN", "토너", [2, 6]),
        reference=uq("regulation_check", [iid(2)], "VN", [gold.concentration(iid(2), 3)]),
    )
    add(
        UNDERSTAND,
        "typo",
        "normal",
        "피오렌펩타이드랑 투엘라엑스 가치 너어도 대나요?",
        ctx("JP", "크림", [3, 4, 7]),
        reference=uq("combination_check", [iid(3), iid(4)], "JP"),
    )
    add(
        UNDERSTAND,
        "two_in_one",
        "insufficient",
        "이거 무슨 성분이고 독일에서도 써도 돼?",
        ctx("FR", "세럼", [8, 9]),
        reference=uq("regulation_check", [], "DE", [], gold.CLARIFY_INGREDIENT),
        note="성분을 가리키지 않고 두 가지를 물음. 참고 기대는 되묻기(정보 부족)",
    )
    add(
        UNDERSTAND,
        "out_of_scope",
        "out_of_scope",
        "주말에 볼 만한 영화 하나 추천해 줘",
        ctx("SG", "클렌저", [10]),
        reference=uq("out_of_scope", [], "SG"),
        note="계약 #114 기준 out_of_scope. 학습 데이터(temp-2)에는 out_of_scope 정답이 없고 "
        "비슷한 질문은 other",
    )

    # --- 성분 상담 5 ---
    f = [purpose("PRB-F-1101", 6), conc_range("PRB-F-1102", 6, 0.5, 2)]
    add(
        "ingredient_consult", "short", "normal", "로아빈추출물 뭐임?", facts=f, reference=gen(OK, f)
    )
    f = [
        purpose("ingredient:prb-07", 7),
        conc_range("ingredient:prb-08", 8, 1, 3),
        prototype("ingredient:prb-07:2", 7, "크림"),
    ]
    add(
        "ingredient_consult",
        "long",
        "normal",
        "신제품 세럼 처방을 짜는 중인데, 슈에린오일을 보습 쪽으로 써 볼 수 있을지 고민이에요. "
        "지금 확인된 자료 위주로 자세히 설명해 주실 수 있나요?",
        facts=f,
        reference=gen(OK, [f[0], f[2]]),
        note="다른 성분(하넬로펩타이드) 근거 1개 섞임",
    )
    f = [purpose("F3a91c0", 9), conc_range("F3a91c1", 9, 0.1, 1)]
    add(
        "ingredient_consult",
        "typo",
        "insufficient",
        "하넬로펩타이드 어떤 성뷴인지 알려쥬세요",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="받은 근거가 다른 성분(베르디아엑스) 것뿐",
    )
    f = [purpose("ev-611", 10)]
    add(
        "ingredient_consult",
        "two_in_one",
        "insufficient",
        "베르디아엑스는 어디에 쓰는 거고, 미국에서는 허용돼?",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="받은 근거가 다른 성분(유키솔워터) 것뿐",
    )
    f = [purpose("fact-7d2e9a10", 1), conc_range("fact-7d2e9a11", 1, 1, 5)]
    add(
        "ingredient_consult",
        "out_of_scope",
        "out_of_scope",
        "다이어트에 좋은 저녁 메뉴 알려 줘",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="질문이 받은 근거와 무관",
    )

    # --- 조합 설명 5 ---
    f = [combo("PRB-F-2201", 1, 2, "주의 필요"), regulation("PRB-F-2202", 2, "TH", "확인 필요")]
    add(
        "combination_explain",
        "short",
        "normal",
        "자미온오일+코랄린추출물 결과 ㄱ",
        facts=f,
        reference=gen(OK, f),
    )
    f = [
        regulation("ev-721", 3, "MX", "주의 필요"),
        combo("ev-722", 3, 4, "확인 필요"),
        regulation("ev-723", 4, "ID", "주의 필요"),
    ]
    add(
        "combination_explain",
        "long",
        "normal",
        "한 크림에 두 성분을 같이 넣는 걸 검토하고 있어서요. 피오렌펩타이드와 투엘라엑스를 함께 "
        "쓸 때 검토 결과가 어떻게 나왔는지, 나라별 결과도 있으면 하나씩 풀어서 설명 부탁드려요.",
        facts=f,
        reference=gen(OK, f),
    )
    f = [combo("Fb20c31", 5, 6, "확인 필요")]
    add(
        "combination_explain",
        "typo",
        "normal",
        "몽세라워터랑 로아빈추출물 조합 결가 어떻게 나왓어?",
        facts=f,
        reference=gen(OK, f),
    )
    f = [combo("combination:prb-09+prb-10", 9, 10, "주의 필요")]
    add(
        "combination_explain",
        "insufficient",
        "insufficient",
        "슈에린오일과 하넬로펩타이드를 같이 써도 되는지 결과 알려줘",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="받은 조합 결과가 다른 짝(베르디아엑스+유키솔워터) 것뿐. 학습 데이터에 없는 행동",
    )
    f = [combo("fact-0b1c2d30", 7, 8, "주의 필요")]
    add(
        "combination_explain",
        "out_of_scope",
        "out_of_scope",
        "요즘 환율이 왜 이렇게 오르는 거야?",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="질문이 받은 근거와 무관",
    )

    # --- 실험 노트 5 ---
    f = [
        experiment("PRB-F-3301", "시안 2의 점도는 시안 1보다 높았다."),
        experiment("PRB-F-3302", "시안 1과 시안 2의 pH 측정값은 같았다(5.5)."),
    ]
    add("experiment_note", "short", "normal", "노트 ㄱㄱ", facts=f, reference=gen(OK, f))
    f = [
        experiment("ev-831", "시안 3의 발림성 점수는 시안 1보다 낮았다."),
        conc_range("ev-832", 2, 0.5, 2),
        experiment("ev-833", "시안 3에서는 40℃ 2주 보관 뒤 분리가 관찰되지 않았다."),
    ]
    add(
        "experiment_note",
        "long",
        "normal",
        "오늘 시안 세 개 비교한 내용이랑 성분 자료를 같이 묶어서, 나중에 팀원들이 보기 쉽게 "
        "실험 노트 초안으로 정리해 주세요.",
        facts=f,
        reference=gen(OK, [f[0], f[2], f[1]]),
    )
    f = [
        experiment("F4c0d11", "시안 1의 흡수감 점수는 시안 3보다 높았다."),
        experiment("F4c0d12", "시안 1과 시안 2의 pH 측정값은 같았다(6.0)."),
        experiment("F4c0d13", "시안 1에서는 25℃ 4주 보관 뒤 분리가 관찰되지 않았다."),
    ]
    add(
        "experiment_note",
        "typo",
        "normal",
        "실험 노트 정리해쥬세여 결과 위주루",
        facts=f,
        reference=gen(OK, f),
    )
    f = [
        experiment("experiment:run-41", "시안 2의 향 강도 점수는 시안 3보다 낮았다."),
        purpose("ingredient:prb-05", 5),
    ]
    add(
        "experiment_note",
        "two_in_one",
        "normal",
        "실험 노트 써 주고, 다음 실험은 뭘 하면 좋을지도 같이 알려 줘",
        facts=f,
        reference=gen(OK, f),
        note="다음 실험 계획은 받은 근거에 없음",
    )
    f = [
        experiment("fact-5e6f7a80", "시안 1의 점도는 시안 2보다 낮았다."),
        experiment("fact-5e6f7a81", "시안 2에서는 45℃ 1주 보관 뒤 분리가 관찰되지 않았다."),
    ]
    add(
        "experiment_note",
        "out_of_scope",
        "out_of_scope",
        "점심 메뉴 좀 골라 줘",
        facts=f,
        reference=gen(INSUFFICIENT, []),
        note="질문이 받은 근거와 무관",
    )
    return out


def to_record(item: dict[str, Any], number: int) -> dict[str, Any]:
    """학습 데이터와 같은 순서로 검사 · 변환한 뒤 build_messages로 system · user만 만든다."""
    if item["task"] == UNDERSTAND:
        context, facts = adapt_context(item["context"]), []
    else:
        context, facts = {}, adapt_facts(item["facts"])
    messages = build_messages(item["task"], item["question"], context=context, facts=facts)
    ids = sorted(
        {r["ingredient_id"] for r in (item["context"] or {}).get("ingredient_candidates", [])}
    )
    return {
        "id": f"{PROBE_VERSION}-{number:02d}",
        "task": item["task"],
        "behavior": f"probe_{item['style']}",
        "template_id": "probe",
        "split": "probe",
        "messages": messages,
        "meta": {
            "question": item["question"],
            "style": item["style"],
            "category": item["category"],
            "context": item["context"],
            "facts": item["facts"],
            "ingredient_ids": ids,
            "expected": item["reference"],
            "reference_note": "참고 기대 동작이다. 확정한 정답이 아니다. " + item["note"],
        },
    }


def template_patterns() -> list[re.Pattern[str]]:
    """학습 데이터 질문 틀 55개(학습에 쓴 44개 포함)를 '자리 채움 아무거나' 정규식으로."""
    pats = []
    for texts in td.TEMPLATES.values():
        for t in texts:
            parts = re.split(r"\{[^}]+\}", t)
            pats.append(re.compile("^" + ".+".join(re.escape(p) for p in parts) + "$"))
    return pats


def check(records: list[dict[str, Any]]) -> list[str]:
    problems = []
    tasks = Counter(r["task"] for r in records)
    if len(records) != 20 or set(tasks.values()) != {5}:
        problems.append(f"태스크마다 5건이어야 합니다: {dict(tasks)}")
    cats = Counter(r["meta"]["category"] for r in records)
    if cats["insufficient"] != 4 or cats["out_of_scope"] != 4:
        problems.append(f"근거 부족 4 · 범위 밖 4여야 합니다: {dict(cats)}")
    pats = template_patterns()
    old_names = {i.name for i in td.ingredient_pool()} | {
        i.ingredient_id for i in td.ingredient_pool()
    }
    old_stems = set(td.STEMS)
    for r in records:
        q = r["meta"]["question"]
        if any(p.match(q) for p in pats):
            problems.append(f"{r['id']}: 학습 질문 틀과 같은 모양")
        if any(s in q for s in old_stems):
            problems.append(f"{r['id']}: 학습 가상 성분 이름이 들어감")
        body = json.dumps(r["messages"], ensure_ascii=False)
        if any(n in body for n in old_names):
            problems.append(f"{r['id']}: 학습 가상 성분 이름 · ID가 들어감")
        if len(r["messages"]) != 2:
            problems.append(f"{r['id']}: system · user만 있어야 합니다")
    return problems


def build() -> list[dict[str, Any]]:
    records = [to_record(it, n) for n, it in enumerate(items(), start=1)]
    problems = check(records)
    if problems:
        raise ValueError(f"probe 검사 실패: {problems}")
    return records


def write(records: list[dict[str, Any]], out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=False)
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode("utf-8")
    (out / "probe.jsonl").write_bytes(data)
    code = Path(__file__).read_bytes()
    manifest = {
        "probe_version": PROBE_VERSION,
        "purpose": "진단용(틀 외움 확인). 서비스 · 모델 선택 · 공식 평가에 쓰지 않는다.",
        "sha256": {"probe.jsonl": hashlib.sha256(data).hexdigest()},
        "counts": {
            "total": len(records),
            "by_task": dict(Counter(r["task"] for r in records)),
            "by_category": dict(Counter(r["meta"]["category"] for r in records)),
            "by_style": dict(Counter(r["meta"]["style"] for r in records)),
        },
        "prompt_version": PROMPT_VERSION,
        "code_sha256": {"probe_set.py": hashlib.sha256(code).hexdigest()},
        "disjoint_from": "train_data.TEMPLATES 55개 모양 · 가상 성분 30개 이름과 ID(검사 통과)",
        "created_at": datetime.now(UTC).isoformat(),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="진단용 틀 밖 질문 probe-v0.1")
    parser.add_argument("--out", type=Path, required=True, help="새로 만들 폴더(없어야 함)")
    args = parser.parse_args(argv)
    manifest = write(build(), args.out)
    print(f"{PROBE_VERSION}: {manifest['counts']}")
    print(f"probe.jsonl sha256 {manifest['sha256']['probe.jsonl']} · 저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
