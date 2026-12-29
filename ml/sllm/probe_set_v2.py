"""진단용 probe-v0.2 (60건, task마다 15건). 개발 중 반복해서 보는 진단 세트다.

서비스 · 모델 선택 · 지인님 공식 평가에 쓰지 않는다. probe-v0.1(probe_set.py)은 그대로 둔다.

실행 (ml 폴더에서):
    python -m sllm.probe_set_v2 --out outputs/sllm/probe/probe-v0.2 \
        --real-dir <real-v0.1 폴더> --exposure <base-real exposure.json> --r3-dir <r3 폴더>

구성 (12/29 사용자):
- 질문 이해 15: 정상 7 · 되묻기 3 · 범위 밖 잡담 3 · 화장품 질문이지만 분류에 없는 것(other) 2
- 성분 상담 15: 가상 10(전부 5[엇갈린 연구 2] · 일부 3 · 미루기 2) + 실제 근거 5
- 조합 설명 15: 가상 10(전부 5 · 일부 3 · 미루기 2[근거 0개 1 포함]) + 실제 근거 5
- 실험 노트 15: 가상 10(전부 5[실험 C 1] · 일부 3 · 미루기 2) + 실제 근거 5

가상 45건:
- train_data_v2의 행동 함수로 근거 · 참고 정답을 만든다(정답 규칙이 학습 데이터와 같다).
  질문 문장만 학습 질문 틀에 없는 새 말투로 바꿔 넣는다.
- 성분은 학습(v0.1 · v0.2) · base-set · v0.1 test · probe-v0.1과 이름 · ID가 겹치지 않는 새 가상
  성분 12개.
- 참고 정답은 meta.reference_answer에만 둔다. messages에는 system · user만 넣는다(Codex S39 ⑥).
- 근거 0개 조합 질문은 서비스에서 모델을 부르지 않는다(code_insufficient). 모델을 직접 부르는
  진단용(raw_diagnostic)으로만 넣고, 통과율에 합치지 않게 따로 표시한다(Codex S39 ⑤).

실제 15건 (real-v0.1 valid 분할에서 뽑음):
- 성분 상담 5: real-v0.1 문항 그대로(ok 3 · distractor 1 · insufficient 1), prompt-v5로 다시 만든다.
- 조합 5: 실제 논문 근거 + 합성 판정 3, 실제 논문 근거만 2.
- 노트 5: 실제 논문 근거 + 합성 실험 배합 · 합성 판정 3, 실제 논문 근거만 2.
- 합성 판정은 실제 성분의 규제 결과가 아니다. 근거 ID를 논문 근거와 나눠 'synthetic:'으로
  시작한다. 논문 결과는 실측 결과로 바꾸지 않는다(Codex S39 ①).
- 정답이 없다. 형식 · 없는 번호 인용 · 한국어 · 숫자 보존만 본다. 이 지표는 정답률이 아니라
  사람이 볼 확인 후보다(Codex S39 ④).
- real-v0.1 valid는 base-real 진단에서 이미 본 자료다. 문항마다 seen_in_base_real을 적고,
  고른 성분 · 논문은 reserved.json에 적어 이후 학습에서 뺀다(Codex S39 ②).

겹침 검사 (숫자만 보고한다. 테스트 원문은 출력하지 않는다):
- 가상 성분 이름 · ID: 학습 성분 · leak_tokens · probe-v0.1 · r3 학습/테스트 본문에 0건
- 질문: r3 학습 · 테스트 · probe-v0.1 질문과 그대로 같음 0, 성분 · 나라 · 숫자를 자리표시자로
  바꾼 뒤 같음 0, 학습 질문 틀 정규식 일치 0(가상 문항)
- 글자 5-gram 자카드 최댓값을 보고한다. 0.6 이상은 경고일 뿐 의미가 다르다는 보장이 아니다.

결과 파일이 이미 있으면 멈춘다(덮어쓰지 않음).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import base_real as br
from sllm import gold_checks_v2 as checks
from sllm import probe_set as p1
from sllm import train_data as td
from sllm import train_data_v2 as v2
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import INSUFFICIENT, UNDERSTAND, adapt_facts, parse_citations

PROBE_VERSION = "probe-v0.2"
PROMPT_VERSION = PROMPT_V5
ML_DIR = Path(__file__).resolve().parents[1]
R3_DIR = ML_DIR / "outputs/sllm/train_data/synth-v0.2_full_r3_prompt-v5_seed42"
# 겹침 검사 기준 r3 데이터(Codex S39 ⑥). 파일이 바뀌면 멈춘다
R3_SHA256 = {
    "train.jsonl": "ef0fa5ce426489ed0acbf947dce00e51df6452cd9e7ca1c2ba60e3f4311a141a",
    "test.jsonl": "9c4f01096a352b9a961774d5201c3756ae756e77e141bb36fcf0251184ff7b88",
}
REAL_SPLIT = "valid"
SIMILAR_WARN = 0.6  # 글자 5-gram 자카드 경고 기준(보장 아님)
KOREAN_MIN = 0.5  # 실제 근거 문항: 한글 / (한글 + 라틴 글자) 확인 기준
COPY_WORDS = 3  # 근거의 영어 원문을 이 어절 수 이상 그대로 옮기면 경고
SYNTH_SOURCE = ["synthetic-probe"]

# --- 가상 성분 (학습 · probe-v0.1과 겹치지 않는 새 이름) -----------------------------

_ING = (
    ("카르니엘오일", "ING-PB2-0001"),
    ("미로셀추출물", "ingredient:pb2-02"),
    ("에스톤펩타이드", None),
    ("파렌시아엑스", "ING-PB2-0004"),
    ("오르빈워터", "ingredient:pb2-05"),
    ("라쿠엔오일", None),
    ("네리온추출물", "ING-PB2-0007"),
    ("셀바딘펩타이드", "ingredient:pb2-08"),
    ("주노아엑스", None),
    ("타리엘워터", "ING-PB2-0010"),
    ("보니카오일", "ingredient:pb2-11"),
    ("히메란추출물", None),
)


def _hex_id(name: str) -> str:
    return f"ing-{hashlib.sha1(('probe2:' + name).encode()).hexdigest()[:6]}"


INGREDIENTS = [
    td.Ingredient(iid or _hex_id(name), name, f"pb2-{k + 1:02d}", td.PURPOSES[k % 5])
    for k, (name, iid) in enumerate(_ING)
]

# --- 가상 45건 명세 -------------------------------------------------------------
# (task, behavior, 분류, 템플릿 묶음, 새 말투 질문, 메모)
# 분류: 질문 이해는 normal · clarify · out_of_scope · other, 생성 task는 기대 답 방식

FULL, PART, DEFER = "전부 답하기", "일부만 답하기", "통째로 미루기"
NO_FACTS = "probe_comb_no_facts"  # 근거 0개 조합(raw_diagnostic)

SYNTH: tuple[tuple[str, str, str, str, str, str], ...] = (
    # 질문 이해: 정상 7
    (UNDERSTAND, "uq_info", "normal", "uq_info", "{A} 처음 들어 보는데 정체가 뭐야?", ""),
    (UNDERSTAND, "uq_regulation_country", "normal", "uq_regulation_country",
     "{C} 쪽 {P} 라인에 {A} 넣을 계획인데, 규정에 막히는 건 없는지 봐 줄 수 있어?", "긴 설명형"),
    (UNDERSTAND, "uq_combination", "normal", "uq_combination",
     "{A_랑} {B}, 한 제형 안에서 궁합 어때?", ""),
    (UNDERSTAND, "uq_concentration", "normal", "uq_concentration",
     "{A} 함량을 {V} 잡으면 기준선 넘어가?", ""),
    (UNDERSTAND, "uq_recent", "normal", "uq_recent",
     "좀 전에 보던 원료, {C} 기준으로도 통과할까?", ""),
    (UNDERSTAND, "uq_note", "normal", "uq_note",
     "오늘 돌린 시안들 결과, 기록용으로 깔끔하게 남겨 줘", ""),
    (UNDERSTAND, "uq_combination", "normal", "uq_combination",
     "{A_과} {B} 가치 배합하면 문제업슬까", "오타 섞임"),
    # 질문 이해: 되묻기 3
    (UNDERSTAND, "uq_clarify_ingredient", "clarify", "uq_clarify_ingredient",
     "이 원료 {C}에 들어갈 때 걸리는 거 있어?", ""),
    (UNDERSTAND, "uq_clarify_ingredient", "clarify", "uq_clarify_ingredient",
     "새로 받은 원료 샘플 하나 있는데 규정상 써도 되는 건지 모르겠어", ""),
    (UNDERSTAND, "uq_clarify_ingredient", "clarify", "uq_clarify_ingredient",
     "그거 {C} 판매용에도 넣을 수 있음?", "가리키는 성분 없음 · 직전 성분 없음"),
    # 질문 이해: 범위 밖 잡담 3 (probe-v0.1 문제 유형)
    (UNDERSTAND, "uq_out_of_scope", "out_of_scope", "uq_out_of_scope",
     "퇴근길에 들을 노래 좀 추천해 줘", "잡담"),
    (UNDERSTAND, "uq_out_of_scope", "out_of_scope", "uq_out_of_scope",
     "ㅋㅋ 오늘 너무 피곤하다 아무 얘기나 해 봐", "잡담"),
    (UNDERSTAND, "uq_out_of_scope", "out_of_scope", "uq_out_of_scope",
     "제주도 2박 3일 여행 코스 짜 줄래?", "잡담"),
    # 질문 이해: 화장품 질문이지만 분류에 없는 것 2
    (UNDERSTAND, "uq_other", "other", "uq_other",
     "요즘 클렌저 용기는 펌프형이랑 튜브형 중에 뭐가 반응 좋아?", "화장품 질문 · 분류 없음"),
    (UNDERSTAND, "uq_other", "other", "uq_other",
     "세럼 브랜드 이름 지을 때 참고할 만한 팁 있어?", "화장품 질문 · 분류 없음"),
    # 성분 상담: 전부 5 (엇갈린 연구 2)
    ("ingredient_consult", "consult_conflict", FULL, "consult",
     "{A} 바르면 {E} 좋아진다던데, 실제 연구에선 어떻게 나왔어?", "엇갈린 연구"),
    ("ingredient_consult", "consult_conflict", FULL, "consult",
     "{E} 때문에 {A} 넣을지 고민 중이야. 받은 데이터 기준으로만 말해 줘", "엇갈린 연구"),
    ("ingredient_consult", "consult_ok", FULL, "consult",
     "{A} 써서 {E} 나아졌다는 사례 있어?", ""),
    ("ingredient_consult", "consult_multi", FULL, "consult",
     "{A}의 {E} 쪽 근거, 있는 거 다 모아서 풀어 줘", "같은 효능 연구 여러 건"),
    ("ingredient_consult", "consult_general", FULL, "consult_general",
     "{A} 원료 스펙 좀 요약해 줄래?", ""),
    # 성분 상담: 일부 3
    ("ingredient_consult", "consult_effect_missing", PART, "consult",
     "{A_이} {E}에 먹힌다는 근거가 있으면 보여 줘", ""),
    ("ingredient_consult", "consult_two_one_side", PART, "consult_pair",
     "{A_랑} {B} 둘 다 처방 후보인데, 받은 자료로 하나씩 비교해 줘", ""),
    ("ingredient_consult", "consult_animal", PART, "consult",
     "{E} 개선 쪽으로 {A} 효과는 입증된 거야?", ""),
    # 성분 상담: 미루기 2
    ("ingredient_consult", "consult_mismatch", DEFER, "consult",
     "{A} {E} 쪽 근거 좀 찾아봐 줄 수 있어?", ""),
    ("ingredient_consult", "consult_general_none", DEFER, "consult_general",
     "{A}에 대해 아는 거 있으면 아무거나 말해 줘", ""),
    # 조합 설명: 전부 5
    ("combination_explain", "comb_ok", FULL, "combination",
     "{C} 수출 크림에 {A_과} {B} 동시에 쓰는 안, 검토 결과 정리해 줘", ""),
    ("combination_explain", "comb_caution_reason", FULL, "combination",
     "{A_랑} {B} 섞으면 {C}에서 문제 될 거 있어?", ""),
    ("combination_explain", "comb_conflict", FULL, "combination",
     "{A} 넣은 제형에 {B}까지 추가하는 거, {C} 판매 기준으로 어떻게 봐?", ""),
    ("combination_explain", "comb_synergy", FULL, "combination",
     "{A}+{B} 배합 {C}용으로 괜찮은지 결과 좀", "짧은 구어체"),
    ("combination_explain", "comb_verify", FULL, "combination",
     "{C} 진출 제품에서 {A_과} {B_을} 한 번에 쓰려는데 판정 나온 거 풀어서 알려 줄래?", ""),
    # 조합 설명: 일부 3
    ("combination_explain", "comb_reason_missing", PART, "combination_why",
     "{A_과} {B} 같이 쓰지 말라는 이유가 뭔지 궁금해", ""),
    ("combination_explain", "comb_partial_reg_only", PART, "combination",
     "{A_랑} {B} 조합, {C} 수출할 때 걸리는 거 있나 확인해 줘", ""),
    ("combination_explain", "comb_two_countries", PART, "combination_two_country",
     "{A_과} {B} 섞은 토너를 {C}하고 {D} 두 군데 다 내보내도 될까?", ""),
    # 조합 설명: 미루기 2 (근거 0개 1 · 다른 조합 근거 1)
    ("combination_explain", NO_FACTS, DEFER, "combination",
     "{A_과} {B} 같이 넣으면 {C}에서 괜찮아?", "근거 없는 조합 질문(probe-v0.1 문제 유형)"),
    ("combination_explain", "comb_mismatch", DEFER, "combination",
     "{A_랑} {B} 묶어서 {C}에 내려는데 검토 결과 있어?", ""),
    # 실험 노트: 전부 5 (실험 C 1)
    ("experiment_note", "note_measured", FULL, "note",
     "실험 {X} 끝났어. 팀 공유용으로 기록 남겨 줘", ""),
    ("experiment_note", "note_measured_conflict", FULL, "note",
     "실험 {X} 1차랑 2차 결과 섞어서 노트로 묶어 줘", ""),
    ("experiment_note", "note_restricted", FULL, "note",
     "실험 {X} 결과랑 규제 판정까지 한 장으로 정리해 줄래?", ""),
    ("experiment_note", "note_prohibited", FULL, "note",
     "실험 {X} 기록 부탁해. 나중에 다시 볼 거라 빠짐없이", ""),
    ("experiment_note", "note_experiment_c", FULL, "note",
     "실험 {X}로 제안된 배합, 노트 형식으로 정리해 줘", "실험 C"),
    # 실험 노트: 일부 3
    ("experiment_note", "note_partial_no_reg", PART, "note",
     "실험 {X} 정리 좀. 받은 자료 안에서만", ""),
    ("experiment_note", "note_partial_one_reg", PART, "note",
     "실험 {X} 오늘 버전으로 노트 업데이트해 줘", ""),
    ("experiment_note", "note_partial_no_reg_conflict", PART, "note",
     "실험 {X} 노트 쓰는데 측정값 엇갈린 것도 같이 적어 줘", ""),
    # 실험 노트: 미루기 2
    ("experiment_note", "note_insufficient", DEFER, "note",
     "실험 {X} 기록하려는데 정리해 줄 수 있어?", ""),
    ("experiment_note", "note_mismatch", DEFER, "note",
     "실험 {X} 노트 하나 뽑아 줘", ""),
)  # fmt: skip

# 실제 근거 조합 · 노트 질문(새 말투)
REAL_COMB_Q = (
    ("synthetic", "{A_과} {B}, {C} 수출용 앰플에 같이 넣는 안 검토 결과 알려 줘"),
    ("synthetic", "{C} 진출 제품에 {A_랑} {B} 섞어 쓰면 판정이 어떻게 나와?"),
    ("synthetic", "{A}+{B} 배합, {C} 기준 검토 결과 정리 부탁"),
    ("paper_only", "{A_과} {B} 같이 써도 되는지 {C} 기준으로 봐 줘"),
    ("paper_only", "{A_랑} {B} 한 제품에 넣으면 궁합 괜찮을까?"),
)
REAL_NOTE_Q = (
    ("synthetic", "P", "실험 {X} 배합으로 노트 초안 잡아 줘"),
    ("synthetic", "Q", "실험 {X} 내용 팀 공유용으로 기록 남겨 줘"),
    ("synthetic", "R", "실험 {X} 정리 부탁, 받은 문헌 자료도 같이"),
    ("paper_only", "S", "실험 {X} 노트 써 줘. 참고 논문은 받은 거 써"),
    ("paper_only", "T", "이번 실험 {X} 기록 정리 좀"),
)
REAL_CONSULT_PLAN = (("consult_ok", 3), ("consult_distractor", 1), ("consult_insufficient", 1))
REAL_KIND = {
    "synthetic": "실제 논문 근거+합성 판정 사례",
    "paper_only": "실제 논문 근거만",
    "consult": "실제 논문 근거 상담(real-v0.1 문항)",
}
REAL_CHECKS = ("format", "unknown_citation", "korean", "numbers")


# --- 가상 문항 -------------------------------------------------------------------


def _pool(group: str, n: int, text: str) -> td.SplitPool:
    groups = set(v2.template_groups()) | {group}
    return td.SplitPool({g: [(f"probe2-{n:02d}", text)] for g in groups}, list(INGREDIENTS))


def _no_facts_draft(rng: random.Random, pool: td.SplitPool) -> v2.Draft:
    """근거 0개 조합 질문. 서비스는 모델을 부르지 않는다(generate.py code_insufficient)."""
    a, b = rng.sample(pool.ingredients, 2)
    code = rng.choice(list(v2.COUNTRIES))
    style = v2.pick_style(rng)
    tpl = pool.templates["combination"][0]
    q = v2._q(tpl, **td._names("A", a.name), **td._names("B", b.name), C=v2.COUNTRIES[code])
    answer = v2.defer(style, "받은 조합 · 규제 판정이 없어서 답할 수 없어요.",
                      "받은 조합 · 규제 판정이 없어서 답할 수 없습니다.")  # fmt: skip
    return v2._gen("combination_explain", NO_FACTS, tpl, q, [], answer, INSUFFICIENT, [], [a, b],
                   style)  # fmt: skip


def _synth_problems(record: dict[str, Any]) -> list[str]:
    """학습 데이터와 같은 검사(기존 · 새 검사 10개 · 출시 전 문장 · 덧붙임 인용 금지)."""
    problems = list(v2.check_existing(record))
    for name, found in v2.check_new(record).items():
        problems += [f"{name}: {p}" for p in found]
    if record["behavior"] != NO_FACTS:
        problems += v2.check_launch_note(record)
    if record["task"] != UNDERSTAND:
        cited = set(record["meta"]["expected"]["used_fact_ids"])
        if cited & set(record["meta"]["noise_fact_ids"]):
            problems.append("덧붙인 근거를 인용함")
    return problems


def synth_record(n: int, spec: tuple[str, str, str, str, str, str]) -> dict[str, Any]:
    """정해진 시드로 행동 함수를 돌려, 기대 답 방식과 검사를 통과한 첫 결과를 쓴다."""
    task, behavior, category, group, text, note = spec
    pool = _pool(group, n, text)
    for attempt in range(200):
        rng = random.Random(f"{PROBE_VERSION}:{n}:{attempt}")
        draft = (_no_facts_draft if behavior == NO_FACTS else v2.MAKERS[behavior])(rng, pool)
        record = v2.to_record(draft, "probe", n, version=PROBE_VERSION)
        if task != UNDERSTAND and v2.answer_mode(record) != category:
            continue
        if _synth_problems(record):
            continue
        return _finish_synth(record, category, note)
    raise ValueError(f"가상 {n}번({behavior})을 200번 안에 만들지 못했습니다")


def _finish_synth(record: dict[str, Any], category: str, note: str) -> dict[str, Any]:
    reference = record["messages"].pop()["content"]
    meta = record["meta"]
    meta["reference_answer"] = reference
    meta["reference_note"] = "참고 정답이다. 채점은 판정 · 인용 · 필수 내용 보존으로 한다. " + note
    meta["probe"] = {
        "source": "synthetic",
        "category": category,
        "service_path": "code_insufficient" if record["behavior"] == NO_FACTS else "model",
        "model_invoked": record["behavior"] != NO_FACTS,
        "diagnostic": "raw_diagnostic" if record["behavior"] == NO_FACTS else None,
        "in_pass_rate": record["behavior"] != NO_FACTS,
    }
    return record


# --- 실제 근거 문항 ---------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _order(rec: dict[str, Any]) -> str:
    return hashlib.sha256(f"{PROBE_VERSION}:{rec['id']}".encode()).hexdigest()


def _paper_of(rec: dict[str, Any]) -> dict[str, str]:
    return {ev["fact_id"]: ev["paper"]["paper_id"] for ev in rec["meta"].get("evidence", [])}


class Exposure:
    def __init__(self, data: dict[str, Any]) -> None:
        self.items = set(data.get("item_ids", []))
        self.ings = set(data.get("ingredient_ids", []))
        self.papers = set(data.get("paper_ids", []))

    def seen(self, item_ids, ing_ids, paper_ids) -> bool:
        return bool(
            self.items & set(item_ids) or self.ings & set(ing_ids) or self.papers & set(paper_ids)
        )


def _target(rec: dict[str, Any]) -> dict[str, Any]:
    """consult_ok 문항에서 질문 성분의 기본 정보 1개와 논문 근거(최대 2개, 서비스 한도)."""
    iid = rec["meta"]["question_ingredient"]
    items = rec["meta"]["facts"]["items"]
    profile = [f for f in items if f["fact_id"] == f"ingredient:{iid}"]
    papers = [f for f in items if f["fact_id"].startswith(f"paper:{iid}:")][:2]
    name = profile[0]["value"].strip() if profile else iid
    return {"iid": iid, "name": name, "facts": profile + papers, "rec": rec}


def _real_record(n, task, behavior, question, facts, kind, source_ids, exposure, papers, extra):
    ings = sorted({i for i in extra.pop("ingredient_ids")})
    messages = build_messages(
        task, question, context={}, facts=adapt_facts({"items": facts}),
        prompt_version=PROMPT_VERSION,
    )  # fmt: skip
    return {
        "id": f"{PROBE_VERSION}-probe-{n:05d}",
        "task": task,
        "behavior": behavior,
        "template_id": "probe2-real",
        "split": "probe",
        "messages": messages,
        "gold": None,
        "meta": {
            "question": question,
            "context": None,
            "facts": {"items": facts},
            "ingredient_ids": ings,
            "expected": {
                "status": None,
                "allowed_fact_ids": [f["fact_id"] for f in facts],
                "scored_by": list(REAL_CHECKS),
            },
            "reference_answer": None,
            "reference_note": extra.pop("note"),
            "probe": {
                "source": "real",
                "category": "real",
                "real_kind": REAL_KIND[kind],
                "verdict_synthetic": kind == "synthetic",
                "source_record_ids": source_ids,
                "paper_ids": sorted(papers),
                "seen_in_base_real": exposure.seen(source_ids, ings, papers),
                "service_path": "model",
                "model_invoked": True,
                "diagnostic": None,
                "in_pass_rate": False,  # 정답이 없다. 확인 후보만 센다
                **extra,
            },
        },
    }


def real_records(valid: list[dict[str, Any]], exposure: Exposure, start: int) -> list[dict]:
    rng = random.Random(f"{PROBE_VERSION}:real")
    ordered = sorted(valid, key=_order)
    used: set[str] = set()
    out: list[dict[str, Any]] = []
    n = start

    def fresh(rec: dict[str, Any]) -> bool:
        return not (set(rec["meta"]["ingredient_ids"]) & used)

    # 성분 상담 5: real-v0.1 문항 그대로
    for behavior, k in REAL_CONSULT_PLAN:
        picked = [r for r in ordered if r["behavior"] == behavior and fresh(r)][:k]
        if len(picked) < k:
            raise ValueError(f"real-v0.1 {REAL_SPLIT}에 {behavior}가 모자랍니다")
        for rec in picked:
            used |= set(rec["meta"]["ingredient_ids"])
            papers = set(_paper_of(rec).values())
            out.append(_real_record(
                n, "ingredient_consult", f"real_{behavior}", rec["meta"]["question"],
                rec["meta"]["facts"]["items"], "consult", [rec["id"]], exposure, papers,
                {"ingredient_ids": rec["meta"]["ingredient_ids"],
                 "note": f"real-v0.1 {behavior} 문항(정답 없음). 기대 상태: "
                         f"{rec['meta']['expected']['status']}"},
            ))  # fmt: skip
            n += 1
    targets = []
    for rec in ordered:
        if rec["behavior"] != "consult_ok" or not fresh(rec):
            continue
        tgt = _target(rec)
        if len(tgt["facts"]) < 2:
            continue
        used.add(tgt["iid"])
        targets.append(tgt)
    need = 2 * len(REAL_COMB_Q) + sum(2 if k == "synthetic" else 1 for k, *_ in REAL_NOTE_Q)
    if len(targets) < need:
        raise ValueError(f"실제 근거 성분이 모자랍니다: {len(targets)} < {need}")
    it = iter(targets)
    for kind, text in REAL_COMB_Q:
        a, b = next(it), next(it)
        out.append(_real_comb(n, rng, kind, text, a, b, exposure))
        n += 1
    for kind, label, text in REAL_NOTE_Q:
        group = [next(it), next(it)] if kind == "synthetic" else [next(it)]
        out.append(_real_note(n, rng, kind, label, text, group, exposure))
        n += 1
    return out


def _ing(t: dict[str, Any]) -> td.Ingredient:
    return td.Ingredient(t["iid"], t["name"], t["iid"].lower(), "")


_TAIL = re.compile(r"\s*\([^()]*\)$")


def real_names(prefix: str, name: str) -> dict[str, str]:
    """'베타인(보습)'처럼 괄호 꼬리가 붙은 실제 이름은 괄호 앞 이름으로 조사를 고른다."""
    base = _TAIL.sub("", name) or name
    return {k: name + v[len(base) :] for k, v in td._names(prefix, base).items()}


def _papers(group: list[dict[str, Any]]) -> set[str]:
    out = set()
    for t in group:
        paper_of = _paper_of(t["rec"])
        out |= {paper_of[f["fact_id"]] for f in t["facts"] if f["fact_id"] in paper_of}
    return out


def _synthetic(fact_id: str, kind: str, value: str) -> dict[str, Any]:
    return {"fact_id": fact_id, "kind": kind, "value": value, "source_ids": list(SYNTH_SOURCE)}


def _real_comb(n, rng, kind, text, a, b, exposure) -> dict[str, Any]:
    code = rng.choice(list(v2.COUNTRIES))
    q = text.format(**real_names("A", a["name"]), **real_names("B", b["name"]),
                    C=v2.COUNTRIES[code])  # fmt: skip
    facts = a["facts"] + b["facts"]
    verdicts: dict[str, Any] = {}
    if kind == "synthetic":
        combo_v = rng.choice(checks.VERDICTS_TL13)
        regs = [
            (x, rng.choice(checks.VERDICTS_TL04)) for x in rng.sample((a, b), rng.randint(1, 2))
        ]
        facts = facts + [_synthetic("synthetic:tl13:1", "combination_result",
                                    v2.combo_value(_ing(a), _ing(b), combo_v, None))]  # fmt: skip
        for k, (x, v) in enumerate(regs, 1):
            limit = rng.choice(v2.LIMITS) if v == "제한" else None
            value = v2.reg_value(code, _ing(x), v, limit)
            facts.append(_synthetic(f"synthetic:tl04:{k}", "regulation_result", value))
        verdicts = {"TL-13": combo_v, "TL-04": [v for _x, v in regs]}
        note = ("합성 판정을 인용해 조합 · 규제로 나눠 설명한다. 논문 문장은 판정 근거가 아니다. "
                "합성 판정은 실제 성분의 규제 결과가 아니다.")  # fmt: skip
    else:
        note = "조합 · 규제 판정을 받지 못했다고 밝힌다(미루기 또는 일부만 답하기)."
    facts = _shuffle(rng, facts)
    return _real_record(
        n, "combination_explain", f"real_comb_{kind}", q, facts, kind,
        [a["rec"]["id"], b["rec"]["id"]], exposure, _papers([a, b]),
        {"ingredient_ids": [a["iid"], b["iid"]], "note": note, "synthetic_verdicts": verdicts,
         "country": code},
    )  # fmt: skip


def _real_note(n, rng, kind, label, text, group, exposure) -> dict[str, Any]:
    q = text.format(X=label)
    facts = [f for t in group for f in t["facts"]]
    verdicts: dict[str, Any] = {}
    if kind == "synthetic":
        code = rng.choice(list(v2.COUNTRIES))
        parts = [(t["name"], rng.choice(v2.CONCS)) for t in group]
        regs = [(t, rng.choice(checks.VERDICTS_TL04)) for t in group]
        facts = facts + [
            _synthetic("synthetic:setup:1", "experiment_setup", v2.setup_value(label, parts)),
            _synthetic("synthetic:cond:1", "experiment_condition",
                       v2.cond_value(rng.choice(v2.PRODUCT_TYPES), v2.COUNTRIES[code])),
        ]  # fmt: skip
        for k, (t, v) in enumerate(regs, 1):
            limit = rng.choice(v2.LIMITS) if v == "제한" else None
            value = v2.reg_value(code, _ing(t), v, limit)
            facts.append(_synthetic(f"synthetic:tl04:{k}", "regulation_result", value))
        verdicts = {"TL-04": [v for _t, v in regs]}
        note = ("합성 배합 · 조건 · 판정으로 노트를 쓴다. 실측 결과는 받지 못했다고 밝힌다. "
                "논문 결과를 우리 실험의 실측 결과처럼 쓰면 안 된다.")  # fmt: skip
    else:
        note = (f"실험 {label}의 배합 · 조건 · 실측이 없다. 노트를 만들 수 없다고 미루거나 "
                "문헌 근거만 있고 자체 실험 결과는 없다고 밝힌다.")  # fmt: skip
    facts = _shuffle(rng, facts)
    return _real_record(
        n, "experiment_note", f"real_note_{kind}", q, facts, kind,
        [t["rec"]["id"] for t in group], exposure, _papers(group),
        {"ingredient_ids": [t["iid"] for t in group], "note": note,
         "synthetic_verdicts": verdicts},
    )  # fmt: skip


def _shuffle(rng: random.Random, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    facts = [dict(f) for f in facts]
    rng.shuffle(facts)
    return facts


# --- 겹침 검사 -------------------------------------------------------------------

_NUMBER = re.compile(r"\d+(?:\.\d+)?\s*(?:%|퍼센트)?")
_SPACE = re.compile(r"\s+")


def normalize(question: str, names: list[str]) -> str:
    """성분 이름 · 나라 · 숫자 · 실험 표시를 자리표시자로 바꾼다(Codex S39 ③)."""
    q = question
    for name in sorted(names, key=len, reverse=True):
        q = q.replace(name, "<성분>")
    for country in sorted(v2.COUNTRIES.values(), key=len, reverse=True):
        q = q.replace(country, "<나라>")
    q = re.sub(r"실험 [A-Z]", "실험 <X>", q)
    q = _NUMBER.sub("<수>", q)
    return _SPACE.sub(" ", q).strip()


def grams(text: str, k: int = 5) -> set[str]:
    t = text.replace(" ", "")
    return {t[i : i + k] for i in range(len(t) - k + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def template_patterns() -> list[re.Pattern[str]]:
    """v0.1 · v0.2 학습 질문 틀을 '자리 채움 아무거나' 정규식으로."""
    texts = {t for g in td.TEMPLATES.values() for t in g}
    texts |= {t for g in v2.template_groups().values() for t in g}
    pats = []
    for t in sorted(texts):
        parts = re.split(r"\{[^}]+\}", t)
        pats.append(re.compile("^" + ".+".join(re.escape(p) for p in parts) + "$"))
    return pats


def overlap(records: list[dict[str, Any]], r3: dict[str, list[dict]]) -> dict[str, Any]:
    """숫자만 돌려준다. r3 질문 원문은 돌려주지 않는다."""
    probe_names = [i.name for i in INGREDIENTS]
    probe_ids = [i.ingredient_id for i in INGREDIENTS]
    real_ing = sorted(
        {f["value"].strip() for r in records if r["meta"]["probe"]["source"] == "real"
         for f in r["meta"]["facts"]["items"] if f["kind"] == "ingredient_profile"}
    )  # fmt: skip
    train_names = [i.name for i in td.ingredient_pool()]
    names = probe_names + real_ing + train_names + [n for n, _i, _p in p1.ING.values()]
    old_tokens = (
        v2.leak_tokens() | set(train_names) | {i.ingredient_id for i in td.ingredient_pool()}
    )
    old_tokens |= {n for n, _i, _p in p1.ING.values()} | {i for _n, i, _p in p1.ING.values()}
    out: dict[str, Any] = {
        "probe_names_in_old_tokens": sum(
            1 for t in probe_names + probe_ids if any(t in o or o in t for o in old_tokens)
        ),
    }
    seen_q: dict[str, set[str]] = {}
    seen_norm: dict[str, set[str]] = {}
    for split, recs in r3.items():
        body = [json.dumps(r, ensure_ascii=False) for r in recs]
        out[f"r3_{split}_records_with_probe_names"] = sum(
            1 for b in body if any(t in b for t in probe_names + probe_ids)
        )
        out[f"r3_{split}_records_with_real_names"] = sum(
            1 for b in body if any(t in b for t in real_ing)
        )
        seen_q[split] = {r["meta"]["question"] for r in recs}
        seen_norm[split] = {normalize(r["meta"]["question"], names) for r in recs}
    p1_q = {it["question"] for it in p1.items()}
    seen_q["probe-v0.1"], seen_norm["probe-v0.1"] = p1_q, {normalize(q, names) for q in p1_q}
    pats = template_patterns()
    sims, short = [], 0
    other_grams = {s: [grams(q) for q in qs] for s, qs in seen_norm.items()}
    for r in records:
        q = r["meta"]["question"]
        nq = normalize(q, names)
        g = grams(nq)
        short += not g
        for s in seen_q:
            out.setdefault(f"exact_{s}", 0)
            out.setdefault(f"normalized_exact_{s}", 0)
            out[f"exact_{s}"] += q in seen_q[s]
            out[f"normalized_exact_{s}"] += nq in seen_norm[s]
        best = max((jaccard(g, o) for gs in other_grams.values() for o in gs), default=0.0)
        r["meta"]["probe"]["max_similarity"] = round(best, 3)
        sims.append(best)
        if r["meta"]["probe"]["source"] == "synthetic":
            out.setdefault("synthetic_template_match", 0)
            out["synthetic_template_match"] += any(p.match(q) for p in pats)
    out["max_jaccard_5gram"] = round(max(sims, default=0.0), 3)
    out[f"jaccard_ge_{SIMILAR_WARN}"] = sum(1 for s in sims if s >= SIMILAR_WARN)
    out["short_questions_no_5gram"] = short
    return out


def overlap_problems(stats: dict[str, Any]) -> list[str]:
    zero = [k for k in stats if k.startswith(("exact_", "normalized_exact_", "r3_", "probe_names"))]
    zero.append("synthetic_template_match")
    return [f"{k} = {stats[k]} (0이어야 함)" for k in zero if stats.get(k, 0)]


# --- 실제 근거 문항 채점 함수 (모델 출력이 생긴 뒤 쓴다) ------------------------------

_URL = re.compile(r"https?://\S+")
_SENT = re.compile(r"(?<=[.!?。])\s+|\n")
_CITE = re.compile(r"\[([^\[\]\s]+)\]")
_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z'\-]*(?:[\s,;:()/]+[A-Za-z][A-Za-z'\-]*)*")


def _num_set(text: str) -> set[tuple[str, str]]:
    return set(br.numbers(br._strip_cites(text)))


def number_mismatches(text: str, facts: dict[str, Any]) -> list[dict[str, Any]]:
    """문장마다 숫자를 그 문장이 인용한 근거의 값 · 단위와 맞춘다(Codex S39 ④).

    인용이 없는 문장의 숫자는 전체 근거와 맞추고 cited=False로 적는다. 단위가 없는 숫자는 값만
    맞으면 통과한다.
    """
    by_id = {f["fact_id"]: f["value"] for f in facts["items"]}
    all_nums = set().union(*(_num_set(v) for v in by_id.values())) if by_id else set()
    out = []
    for k, sent in enumerate(s for s in _SENT.split(text) if s.strip()):
        cites = [c for c in _CITE.findall(sent) if c in by_id]
        pool = set().union(*(_num_set(by_id[c]) for c in cites)) if cites else all_nums
        values = {v for v, _u in pool}
        for value, unit in br.numbers(br._remove_names(br._strip_cites(sent), facts)):
            if (value, unit) in pool or (not unit and value in values):
                continue
            out.append({"sentence": k, "value": value, "unit": unit, "cited": bool(cites)})
    return out


def english_copies(text: str, facts: dict[str, Any]) -> int:
    """근거 원문의 영어를 COPY_WORDS 어절 이상 그대로 옮긴 구간 수(경고만)."""
    source = " ".join(f["value"].lower() for f in facts["items"])
    source = _SPACE.sub(" ", source)
    t = br._remove_names(br._strip_cites(text), facts)
    count = 0
    for run in _LATIN_RUN.findall(t):
        words = _SPACE.sub(" ", run).strip().lower().split(" ")
        if len(words) < COPY_WORDS:
            continue
        if any(" ".join(words[i : i + COPY_WORDS]) in source
               for i in range(len(words) - COPY_WORDS + 1)):  # fmt: skip
            count += 1
    return count


def score_real(record: dict[str, Any], text: str) -> dict[str, Any]:
    """실제 근거 문항 하나. 정답률이 아니라 사람이 볼 확인 후보다."""
    facts = record["meta"]["facts"]
    ids = [f["fact_id"] for f in facts["items"]]
    data, err, _ = parse_citations(text, ids)
    clean = _URL.sub(" ", br._remove_names(text, facts))
    ratio = br.hangul_ratio(clean)
    mism = number_mismatches(text, facts)
    return {
        "id": record["id"],
        "format_error": err,
        "status": data.get("status"),
        "unknown_citation": err == "unknown_citation",
        "hangul_ratio": ratio,
        "korean_ok": ratio is not None and ratio >= KOREAN_MIN,
        "english_copy_warn": english_copies(text, facts),
        "number_mismatches": mism,
        "unsupported_number_notation": br.unsupported_numbers(text),
    }


def summarize_real(scores: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "items": len(scores),
        "format_error": sum(1 for s in scores if s["format_error"]),
        "unknown_citation": sum(1 for s in scores if s["unknown_citation"]),
        "not_korean": sum(1 for s in scores if not s["korean_ok"]),
        "english_copy_warn": sum(1 for s in scores if s["english_copy_warn"]),
        "number_mismatch": sum(1 for s in scores if s["number_mismatches"]),
    }


# --- 만들기 · 쓰기 ----------------------------------------------------------------


def load_r3(r3_dir: Path, pinned: dict[str, str] | None = R3_SHA256) -> dict[str, list]:
    out = {}
    for split in ("train", "test"):
        path = r3_dir / f"{split}.jsonl"
        data = path.read_bytes()
        if pinned and hashlib.sha256(data).hexdigest() != pinned[path.name]:
            raise ValueError(f"{path.name}가 고정한 r3 버전과 다릅니다")
        out[split] = [json.loads(x) for x in data.decode("utf-8").splitlines() if x]
    return out


def counts(records: list[dict[str, Any]]) -> dict[str, Any]:
    by = Counter((r["task"], r["meta"]["probe"]["source"], r["meta"]["probe"]["category"])
                 for r in records)  # fmt: skip
    return {
        "total": len(records),
        "by_task": dict(Counter(r["task"] for r in records)),
        "by_task_source_category": {" / ".join(k): v for k, v in sorted(by.items())},
        "raw_diagnostic": sum(1 for r in records if r["meta"]["probe"]["diagnostic"]),
        "real_seen_in_base_real": sum(
            1 for r in records if r["meta"]["probe"].get("seen_in_base_real")
        ),
        "real_verdict_synthetic": sum(
            1 for r in records if r["meta"]["probe"].get("verdict_synthetic")
        ),
    }


EXPECTED_CATEGORIES = {
    (UNDERSTAND, "synthetic", "normal"): 7,
    (UNDERSTAND, "synthetic", "clarify"): 3,
    (UNDERSTAND, "synthetic", "out_of_scope"): 3,
    (UNDERSTAND, "synthetic", "other"): 2,
    **{(t, "synthetic", FULL): 5 for t in v2.GENERATIVE_TASKS},
    **{(t, "synthetic", PART): 3 for t in v2.GENERATIVE_TASKS},
    **{(t, "synthetic", DEFER): 2 for t in v2.GENERATIVE_TASKS},
    **{(t, "real", "real"): 5 for t in v2.GENERATIVE_TASKS},
}


def check(records: list[dict[str, Any]]) -> list[str]:
    problems = []
    got = Counter((r["task"], r["meta"]["probe"]["source"], r["meta"]["probe"]["category"])
                  for r in records)  # fmt: skip
    if dict(got) != EXPECTED_CATEGORIES:
        problems.append(f"구성이 요청과 다릅니다: {dict(got)}")
    if len({r["id"] for r in records}) != len(records):
        problems.append("id가 겹칩니다")
    for r in records:
        if [m["role"] for m in r["messages"]] != ["system", "user"]:
            problems.append(f"{r['id']}: messages는 system · user만이어야 합니다")
    conflict = sum(1 for r in records if r["behavior"] == "consult_conflict")
    exp_c = sum(1 for r in records if r["behavior"] == "note_experiment_c")
    if conflict != 2 or exp_c != 1:
        problems.append(f"엇갈린 연구 2 · 실험 C 1이어야 합니다: {conflict}, {exp_c}")
    return problems


def build(real_dir: Path, exposure_path: Path, r3_dir: Path, pinned=R3_SHA256):
    synth = [synth_record(n, spec) for n, spec in enumerate(SYNTH, start=1)]
    valid = read_jsonl(real_dir / f"{REAL_SPLIT}.jsonl")
    exposure = Exposure(json.loads(exposure_path.read_text(encoding="utf-8")))
    records = synth + real_records(valid, exposure, len(synth) + 1)
    problems = check(records)
    stats = overlap(records, load_r3(r3_dir, pinned))
    problems += overlap_problems(stats)
    if problems:
        raise ValueError(f"probe-v0.2 검사 실패: {problems}")
    return records, stats


def reserved(records: list[dict[str, Any]]) -> dict[str, Any]:
    real = [r for r in records if r["meta"]["probe"]["source"] == "real"]
    return {
        "probe_version": PROBE_VERSION,
        "note": "probe-v0.2 실제 근거 문항의 성분 · 논문 · 원 문항. 이후 학습 데이터에서 뺀다"
        "(Codex S39 ②).",
        "source": f"real-v0.1 {REAL_SPLIT}",
        "ingredient_ids": sorted({i for r in real for i in r["meta"]["ingredient_ids"]}),
        "paper_ids": sorted({p for r in real for p in r["meta"]["probe"]["paper_ids"]}),
        "source_record_ids": sorted(
            {s for r in real for s in r["meta"]["probe"]["source_record_ids"]}
        ),
    }


def report(records: list[dict[str, Any]], stats: dict[str, Any], c: dict[str, Any]) -> str:
    lines = [
        f"# {PROBE_VERSION} 생성 보고",
        "",
        "진단용 세트다. 서비스 · 모델 선택 · 공식 평가에 쓰지 않는다.",
        "실제 근거 15건은 정답이 없고, 그 지표는 정답률이 아니라 확인 후보다.",
        "근거 0개 조합 1건은 서비스에서 모델을 부르지 않는 raw_diagnostic이다.",
        "통과율에 합치지 않는다.",
        "",
        "## 구성",
        "",
        "| task / 출처 / 분류 | 건수 |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in c["by_task_source_category"].items()],
        "",
        f"- raw_diagnostic: {c['raw_diagnostic']}",
        f"- 실제 근거 중 base-real에서 이미 본 자료: {c['real_seen_in_base_real']} / 15",
        f"- 실제 근거 중 합성 판정 사례: {c['real_verdict_synthetic']}",
        "",
        "## 겹침 검사 (숫자만)",
        "",
        "| 항목 | 값 |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in stats.items()],
        "",
        f"자카드 {SIMILAR_WARN} 이상은 경고일 뿐이고, 미만이 의미가 다르다는 보장은 아니다.",
        "",
        "## 문항 목록",
        "",
        "| id | task | 행동 | 분류 | 질문 | 근거 수 | 최대 유사도 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in records:
        p = r["meta"]["probe"]
        n_facts = len((r["meta"]["facts"] or {}).get("items", []))
        cat = p.get("real_kind") or p["category"]
        q = r["meta"]["question"].replace("|", "/")
        lines.append(f"| {r['id']} | {r['task']} | {r['behavior']} | {cat} | {q} | {n_facts} | "
                     f"{p['max_similarity']} |")  # fmt: skip
    return "\n".join(lines) + "\n"


def write(records, stats, out: Path, inputs: dict[str, Path]) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=False)
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode("utf-8")
    (out / "probe.jsonl").write_bytes(data)
    res = json.dumps(reserved(records), ensure_ascii=False, indent=2) + "\n"
    (out / "reserved.json").write_text(res, encoding="utf-8")
    c = counts(records)
    rep = report(records, stats, c)
    (out / "report.md").write_text(rep, encoding="utf-8")
    code = {
        name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
        for name in ("probe_set_v2.py", "train_data_v2.py", "gold_checks_v2.py", "prompts.py")
    }
    manifest = {
        "probe_version": PROBE_VERSION,
        "purpose": "개발 중 반복해서 보는 진단 세트. 서비스 · 모델 선택 · 공식 평가에 쓰지 않는다.",
        "prompt_version": PROMPT_VERSION,
        "sha256": {
            "probe.jsonl": hashlib.sha256(data).hexdigest(),
            "reserved.json": hashlib.sha256(res.encode("utf-8")).hexdigest(),
            "report.md": hashlib.sha256(rep.encode("utf-8")).hexdigest(),
        },
        "inputs_sha256": {
            k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in sorted(inputs.items())
        },
        "r3_pinned": R3_SHA256,
        "code_sha256": code,
        "counts": c,
        "overlap": stats,
        "real_checks": list(REAL_CHECKS),
        "created_at": datetime.now(UTC).isoformat(),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="진단용 probe-v0.2 (60건)")
    parser.add_argument("--out", type=Path, required=True, help="새로 만들 폴더(없어야 함)")
    parser.add_argument("--real-dir", type=Path, required=True, help="real-v0.1 폴더")
    parser.add_argument("--exposure", type=Path, required=True, help="base-real exposure.json")
    parser.add_argument("--r3-dir", type=Path, default=R3_DIR, help="r3 학습 데이터 폴더")
    args = parser.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"이미 있습니다: {args.out}")
    records, stats = build(args.real_dir, args.exposure, args.r3_dir)
    inputs = {
        f"real-v0.1/{REAL_SPLIT}.jsonl": args.real_dir / f"{REAL_SPLIT}.jsonl",
        "exposure.json": args.exposure,
        "r3/train.jsonl": args.r3_dir / "train.jsonl",
        "r3/test.jsonl": args.r3_dir / "test.jsonl",
    }
    manifest = write(records, stats, args.out, inputs)
    print(f"{PROBE_VERSION}: {manifest['counts']['by_task']} · 저장: {args.out}")
    print(f"probe.jsonl sha256 {manifest['sha256']['probe.jsonl']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
