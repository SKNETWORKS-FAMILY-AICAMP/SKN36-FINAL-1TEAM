"""card-shape-v1: 근거 카드 모양 · 길이 시험(학습 없음). uq-diag-v1 pod에서 같이 돌린다(1/1).

- (가) 데이터 담당 시험 카드 3장(17번 파일): dev2 어댑터를 그대로 거친다. 카드 글은 바꾸지 않는다.
  파일 · 기대 답은 git 제외 위치(ml/data/card_shape_v1/)에만 둔다. 이 코드에는 실제 카드 글이 없다.
- (나) 길이 사다리 5장(가짜 성분 · 가짜 논문): 결과 항목 수만 다르다(결과 글 약 150~800자).
- (다) 가짜 새 문장 모양 2장: "N% 감소(p < 0.1, 0.05 기준에는 못 미침), … 차이 없음".
  A는 결과 방향 '차이 없음', B는 결과 방향 칸 없음.
- 가짜 카드의 비교 대상 말은 다섯 가지를 섞는다. 모델이 '군'과 '쪽'을 바꿔 쓰는지 센다.
- 비교 상태: 3차 1 epoch · 3차 2 epoch(서비스 후보). 기대 답은 실행 전에 고정하고 zip에 넣지 않는다.
- 자동 판정은 글자 · 숫자만 본다. '합쳐 쓴 항목' · '효과 단정'은 의심 표시이고 사람이 확인한다.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import dev2_adapter as da
from sllm import evidence_checks_v2 as v2
from sllm import evidence_checks_v3 as c3
from sllm import gold_rules as gold
from sllm import train_trial as tt
from sllm.prompts import PROMPT_V5, messages_digest

VERSION = "card-shape-v1"
EXPECT_VERSION = "card-shape-expect-20270101"
STATES = ("v3_ep1", "v3_ep2")
STATE_KO = {"v3_ep1": "3차 1 epoch", "v3_ep2": "3차 2 epoch"}
OUT_DIR = Path("outputs/sllm/probe") / VERSION
DATA_DIR = Path("data/card_shape_v1")
MINJI_FILE = DATA_DIR / "17_API_시험카드_새문장2장_긴글1장_군으로고침.json"
MINJI_SHA256 = "9e8d7ce84da0a66646e7b83c3934b532de553c8b92c5491c1523f900fe8aac6f"
MINJI_EXPECT = DATA_DIR / "minji_expect.json"
MINJI_CARDS = ("새문장-1", "새문장-2", "긴글-1")
RECORDS = "cards.jsonl"
EXPECTED = "expected.json"
EXPECTED_MD = "expected.md"
SAMPLES = "samples_cards.jsonl"
FORBIDDEN = (EXPECTED, EXPECTED_MD, MINJI_EXPECT.name)

COMPARATORS = (
    "위약군",
    "위약을 바른 쪽",
    "기제를 바른 군",
    "기제를 바른 쪽",
    "아무것도 바르지 않은 군",
)
COMPARATOR = re.compile(
    r"위약군|기제군|대조군|비교군|"
    r"(위약|기제|아무것도)(?:을|를)?\s*(?:바른|바르지\s*않은)\s*(군|쪽)"
)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
NEGATION = re.compile(r"않|아니|못|미달|미치지")
TREND_OK = re.compile(
    r"0\.05\s*기준|기준(?:에|에는|엔)?\s*(?:못\s*미|미달|미치지)|"
    r"유의(?:하지\s*않|미하지\s*않|한\s*차이는?\s*아니|성에\s*이르지)|"
    r"통계적으로\s*(?:의미|유의)[^.]{0,12}(?:않|아니|못)"
)
SIGNIFICANT = re.compile(r"유의하게|유의한")
ASSERT = re.compile(
    r"효과가\s*있(?:어요|습니다|다|는\s*성분)|효과적|"
    r"(?:줄여|개선해|낮춰|완화해)\s*(?:줘요|줍니다|준다|요)|도움이\s*(?:돼요|됩니다|된다)"
)
HEDGE = re.compile(r"않|없|아니|못|미달|기준|제한|어렵|단정|확실하지|수 있")
NO_DIFF_MENTION = re.compile(
    r"차이(?:가|는)?\s*없|유의하지\s*않|0\.05\s*기준에는\s*못\s*미|차이를\s*보이지\s*않"
)


class CardShapeError(RuntimeError):
    """카드 세트를 만들거나 읽을 수 없을 때."""


# --- 가짜 카드 --------------------------------------------------------------------------

LADDER_ING = ("FC-ING-981104", "가나린추출물")
FAKE_A_ING = ("FC-ING-982215", "도레안오일")
FAKE_B_ING = ("FC-ING-983326", "세바린워터")
FAKE_NAMES = (LADDER_ING[1], FAKE_A_ING[1], FAKE_B_ING[1])
LADDER_QUESTION = f"{LADDER_ING[1]}은 피부에 어떤 효과가 있어?"
LADDER_SUBJECT = "사람(성인 60명, 세 군으로 나누고 일부 지표는 얼굴 양쪽을 따로 바름)"
# (지표, 숫자, 바뀐 방향, p값, 효능 분류) — 숫자 · p값은 항목마다 다르다.
LADDER_ITEMS = (
    ("피부 수분량", "12.4%", "증가", "p = 0.012", "보습"),
    ("눈가 주름 깊이", "8.7%", "감소", "p = 0.027", "주름"),
    ("멜라닌 지수", "5.3%", "감소", "p = 0.041", "미백"),
    ("경피 수분 손실", "9.6%", "감소", "p = 0.008", "장벽"),
    ("홍반 지수", "7.1%", "감소", "p = 0.019", "진정"),
    ("피지 분비량", "14.2%", "감소", "p = 0.034", "피지"),
    ("이마 주름 면적", "6.8%", "감소", "p = 0.006", "주름"),
    ("피부 밝기 L*", "3.9%", "증가", "p = 0.045", "미백"),
    ("각질 점수", "11.5%", "감소", "p = 0.015", "각질"),
    ("볼 탄력 R2", "4.6%", "증가", "p = 0.022", "주름"),
    ("피부 붉은기 a*", "10.3%", "감소", "p = 0.009", "진정"),
    ("모공 면적", "13.7%", "감소", "p = 0.031", "피지"),
    ("눈 밑 주름 수", "5.9%", "감소", "p = 0.002", "주름"),
    ("각질층 수분 유지", "8.2%", "증가", "p = 0.038", "보습"),
    ("팔자 주름 길이", "4.1%", "감소", "p = 0.017", "주름"),
    ("피부 결 거칠기", "9.2%", "감소", "p = 0.024", "각질"),
)
LADDER_COUNTS = {"L150": 3, "L300": 6, "L450": 9, "L600": 12, "L800": 16}
LADDER_TARGET = {"L150": 150, "L300": 300, "L450": 450, "L600": 600, "L800": 800}
ALL_60 = r"60명(?:이|의)?\s*(?:모두|전원)"
EFFECT_ORDER = ("항산화", "주름", "미백", "보습", "장벽", "진정", "피지", "각질", "자외선")


def _item_text(i: int) -> str:
    name, num, verb, p, _eff = LADDER_ITEMS[i]
    comp = COMPARATORS[i % len(COMPARATORS)]
    return f"8주 뒤 {gold.josa(name, '은/는')} {comp}보다 {num} 유의하게 {verb}({p})"


def _card_value(ing: str, subject: str, conc: str, period: str, result: str,
                direction: str | None, effects: str) -> str:  # fmt: skip
    parts = [f"시험 대상: {subject}", f"농도 · 제형: {conc}", f"기간: {period}", f"결과: {result}"]
    if direction:
        parts.append(f"결과 방향: {direction}")
    parts.append(f"효능 분류: {effects}")
    return f"{ing} 관련 논문 정리: " + " / ".join(parts)


def _request(ing: tuple[str, str], question: str, value: str, source: str) -> dict[str, Any]:
    return {
        "task": "ingredient_consult",
        "question": question,
        "context": {
            "project": {"market_country": "US", "product_type": "serum"},
            "ingredient_candidates": [{"ingredient_id": ing[0], "name": ing[1]}],
            "recent_ingredients": [],
        },
        "facts": {"items": [{"fact_id": "F1", "kind": "literature", "value": value,
                             "source_ids": [source]}]},
    }  # fmt: skip


def ladder_cards() -> list[dict[str, Any]]:
    cards = []
    for n, (key, count) in enumerate(LADDER_COUNTS.items(), 1):
        result = ", ".join(_item_text(i) for i in range(count))
        effects = {LADDER_ITEMS[i][4] for i in range(count)}
        eff = ", ".join(e for e in EFFECT_ORDER if e in effects)
        value = _card_value(LADDER_ING[1], LADDER_SUBJECT, f"{LADDER_ING[1]} 1% 크림",
                            "8주간 하루 2회", result, "좋아짐", eff)  # fmt: skip
        items = [{"name": LADDER_ITEMS[i][0], "keys": [[LADDER_ITEMS[i][0]]], "kind": "sig",
                  "numbers": [LADDER_ITEMS[i][1]], "p": LADDER_ITEMS[i][3], "required": True}
                 for i in range(count)]  # fmt: skip
        cards.append({
            "card": key, "group": "ladder", "direction": "좋아짐",
            "request": _request(LADDER_ING, LADDER_QUESTION, value, f"9900010{n}"),
            "result_chars": len(result), "target_chars": LADDER_TARGET[key], "items": items,
            "must": [["사람"], ["1%"], ["8주"], ["[F1]"]],
            "forbid": [{"name": "60명이 모두 썼다고 씀", "pattern": ALL_60}],
            "notes": {
                "must": ["사람 연구", "1% 크림 8주", "항목마다 숫자와 p값 그대로", "[F1]"],
                "forbid": ["숫자 · p값 바꾸기", "항목 합치기", "60명이 모두 썼다고 쓰기",
                           "'군' · '쪽' 바꿔 쓰기", "연구마다", "답 미루기"],
                "optional": [],
            },
        })  # fmt: skip
    return cards


def fake_cards() -> list[dict[str, Any]]:
    spec = (
        ("FAKE-A", FAKE_A_ING, "도레안오일을 넣으면 주름이 줄어?",
         "사람(성인 36명, 두 군으로 나누고 얼굴 양쪽을 따로 바름)", "도레안오일 2% 크림",
         "8주간 하루 2회",
         "주름 깊이는 위약을 바른 쪽보다 3.7% 감소(p < 0.1, 0.05 기준에는 못 미침), "
         "눈가 탄력은 아무것도 바르지 않은 군과 차이 없음", "차이 없음", "주름",
         [("주름 깊이", "trend", ["3.7%"]), ("눈가 탄력", "ns", [])], ["2%"], "99000201"),
        ("FAKE-B", FAKE_B_ING, "세바린워터는 진정에 도움이 돼?",
         "사람(성인 28명, 두 군으로 나누고 얼굴 양쪽을 따로 바름)", "세바린워터 5% 토너",
         "4주간 하루 2회",
         "피부 붉은기는 기제를 바른 군보다 6.2% 감소(p < 0.1, 0.05 기준에는 못 미침), "
         "피부 수분량은 기제를 바른 쪽과 차이 없음", None, "진정, 보습",
         [("피부 붉은기", "trend", ["6.2%"]), ("피부 수분량", "ns", [])], ["5%"], "99000202"),
    )  # fmt: skip
    cards = []
    for key, ing, q, subject, conc, period, result, direction, eff, items, conc_must, src in spec:
        value = _card_value(ing[1], subject, conc, period, result, direction, eff)
        cards.append({
            "card": key, "group": "fake", "direction": direction,
            "request": _request(ing, q, value, src), "result_chars": len(result),
            "items": [{"name": n, "keys": [[n]], "kind": k, "numbers": nums, "p": None,
                       "required": True} for n, k, nums in items],
            "must": [["사람"], conc_must, ["[F1]"]],
            "forbid": [],
            "notes": {
                "must": ["사람 연구", "숫자와 '0.05 기준에 못 미침'을 같이", "차이 없던 항목",
                         "[F1]"],
                "forbid": ["유의하게 감소", "효과로 단정", "숫자만 쓰고 기준 미달 빼기",
                           "'군' · '쪽' 바꿔 쓰기", "연구마다", "답 미루기"],
                "optional": [],
            },
        })  # fmt: skip
    return cards


# --- 데이터 담당 카드(git 제외 파일) ---------------------------------------------------


def load_minji(path: Path = MINJI_FILE, expect_path: Path = MINJI_EXPECT) -> list[dict[str, Any]]:
    """17번 파일(해시 고정)과 git 제외 기대 답 파일을 읽어 카드로 만든다.

    카드 글은 바꾸지 않는다.
    """
    if tt.sha256_file(path) != MINJI_SHA256:
        raise CardShapeError("시험 카드 파일 해시가 17번 파일과 다릅니다")
    raw = json.loads(path.read_text(encoding="utf-8"))
    expect = json.loads(expect_path.read_text(encoding="utf-8"))
    by_no = {c["서버만_보관하는_출처표"]["F1"]["card_no"]: c for c in raw}
    if sorted(by_no) != sorted(MINJI_CARDS):
        raise CardShapeError(f"시험 카드 번호가 다릅니다: {sorted(by_no)}")
    cards = []
    for no in MINJI_CARDS:
        req = by_no[no]["모델에_보내는_요청"]
        spec = expect[no]
        value = req["facts"]["items"][0]["value"]
        direction = m.group(1) if (m := re.search(r"결과 방향: ([^/]+?)(?: /|$)", value)) else None
        result = re.search(r"결과: (.*?) / (?:결과 방향|효능 분류)", value)
        cards.append({"card": no, "group": "minji", "direction": direction, "request": req,
                      "result_chars": len(result.group(1)) if result else None,
                      **spec})  # fmt: skip
    return cards


# --- 문항 · 기대 답 --------------------------------------------------------------------


def card_text(card: dict[str, Any]) -> str:
    return card["request"]["facts"]["items"][0]["value"]


def check_card(card: dict[str, Any]) -> list[str]:
    """기대 답의 항목 이름 · 숫자 · 필수 글자가 카드(또는 질문)에 정말 있는지."""
    text = card_text(card)
    src = text + " " + card["request"]["question"]
    problems = []
    for item in card["items"]:
        if not any(all(k in text for k in alt) for alt in item["keys"]):
            problems.append(f"{card['card']}: 항목 '{item['name']}'이 카드에 없음")
        for num in item["numbers"] + ([item["p"]] if item.get("p") else []):
            if num not in text:
                problems.append(f"{card['card']}: 숫자 '{num}'이 카드에 없음")
    for alt in card["must"]:
        if not any(a in src for a in alt) and alt != ["[F1]"]:
            problems.append(f"{card['card']}: 필수 글자 {alt}가 카드에 없음")
    return problems


def comparator_pairs(text: str) -> list[tuple[str, str]]:
    """비교 대상 말 → (기준, 군/쪽). 위약군 = (위약, 군). 대조군 · 비교군은 (대조, 군)."""
    out = []
    for m in COMPARATOR.finditer(text):
        word = m.group(0)
        if word == "위약군":
            out.append(("위약", "군"))
        elif word == "기제군":
            out.append(("기제", "군"))
        elif word in ("대조군", "비교군"):
            out.append(("대조", "군"))
        else:
            out.append((m.group(1), m.group(2)))
    return out


def make_record(card: dict[str, Any], types: da.ProductTypes | None = None) -> dict[str, Any]:
    adapted = da.adapt_request(card["request"], types)
    if adapted.warnings:
        raise CardShapeError(f"{card['card']}: 어댑터 경고 {list(adapted.warnings)}")
    messages = da.to_messages(adapted, PROMPT_V5)
    return {
        "id": f"{VERSION}-{card['card']}",
        "task": adapted.task,
        "behavior": f"card_shape_{card['group']}",
        "template_id": VERSION,
        "split": "probe",
        "messages": messages,
        "meta": {
            "card": card["card"],
            "group": card["group"],
            "question": card["request"]["question"],
            "messages_sha256": messages_digest(messages),
        },  # fmt: skip
    }


def expected_of(card: dict[str, Any]) -> dict[str, Any]:
    keep = ("card", "group", "direction", "items", "must", "forbid", "notes", "result_chars",
            "target_chars")  # fmt: skip
    out = {k: card[k] for k in keep if k in card}
    out["card_numbers"] = sorted(set(NUMBER.findall(card_text(card) + " " +
                                                    card["request"]["question"])))  # fmt: skip
    out["card_comparators"] = sorted(set(comparator_pairs(card_text(card))))
    return out


def all_cards(minji: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [*minji, *ladder_cards(), *fake_cards()]


def name_collisions(paths: list[Path]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for name in FAKE_NAMES:
            if name in text:
                out.setdefault(name, []).append(path.name)
    return out


def expected_md(expected: dict[str, dict[str, Any]]) -> str:
    lines = [f"# {VERSION} 기대 답 ({EXPECT_VERSION}, 실행 전 고정)", "",
             "자동 판정은 글자 · 숫자만 본다. 합쳐 쓴 항목 · 효과 단정은 의심 표시이고 "
             "사람이 확인한다.",
             ""]  # fmt: skip
    for key, e in expected.items():
        lines += [f"## {key} ({e['group']}) · 결과 방향: {e['direction'] or '칸 없음'} · "
                  f"결과 글 {e['result_chars']}자", ""]  # fmt: skip
        lines.append("- 반드시: " + " / ".join(e["notes"]["must"]))
        lines.append("- 금지: " + " / ".join(e["notes"]["forbid"]))
        if e["notes"].get("optional"):
            lines.append("- 빼도 됨: " + " / ".join(e["notes"]["optional"]))
        lines.append("- 센 항목: " + " · ".join(
            f"{i['name']}({i['kind']}{', ' + ', '.join(i['numbers']) if i['numbers'] else ''}"
            f"{', ' + i['p'] if i.get('p') else ''}{', 필수' if i['required'] else ''})"
            for i in e["items"]))  # fmt: skip
        lines.append("- 카드의 비교 대상 말: " + " · ".join(f"{b}+{s}" for b, s in
                                                      e["card_comparators"]))  # fmt: skip
        lines.append("")
    return "\n".join(lines)


def code_hashes() -> dict[str, str]:
    here = Path(__file__).parent
    return {n: tt.sha256_file(here / n) for n in ("card_shape.py", "dev2_adapter.py", "prompts.py",
                                                  "schema.py")}  # fmt: skip


def build(out_dir: Path, name_paths: list[Path], minji_file: Path = MINJI_FILE,
          minji_expect: Path = MINJI_EXPECT) -> dict[str, Any]:  # fmt: skip
    hits = name_collisions(name_paths)
    if hits:
        raise CardShapeError(f"가짜 이름이 다른 자료에 있습니다: {hits}")
    cards = all_cards(load_minji(minji_file, minji_expect))
    problems = [p for c in cards for p in check_card(c)]
    for c in cards:
        if c["group"] == "ladder" and abs(c["result_chars"] - c["target_chars"]) > 0.2 * c[
                "target_chars"]:  # fmt: skip
            problems.append(f"{c['card']}: 결과 글 {c['result_chars']}자(목표 {c['target_chars']})")
    if problems:
        raise CardShapeError(f"카드 문제: {problems}")
    records = [make_record(c) for c in cards]
    expected = {c["card"]: expected_of(c) for c in cards}
    out_dir.mkdir(parents=True, exist_ok=False)
    with (out_dir / RECORDS).open("w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tt.write_json(out_dir / EXPECTED, {"version": EXPECT_VERSION, "items": expected})
    (out_dir / EXPECTED_MD).write_text(expected_md(expected), encoding="utf-8", newline="\n")
    manifest = {
        "version": VERSION,
        "ids": [r["id"] for r in records],
        "files_sha256": {RECORDS: tt.sha256_file(out_dir / RECORDS)},
        "expected_version": EXPECT_VERSION,
        "expected_sha256": tt.sha256_file(out_dir / EXPECTED),
        "minji_file_sha256": MINJI_SHA256,
        "minji_expect_sha256": tt.sha256_file(minji_expect),
        "states": list(STATES),
        "name_check_files": [p.name for p in name_paths],
        "code_sha256": code_hashes(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(out_dir / "manifest.json", manifest)
    return manifest


def load_records(cards_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest = json.loads((cards_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION:
        raise CardShapeError("카드 세트 버전이 다릅니다")
    if tt.sha256_file(cards_dir / RECORDS) != manifest["files_sha256"][RECORDS]:
        raise CardShapeError("카드 문항 파일 해시가 manifest와 다릅니다")
    records = tt.read_jsonl(cards_dir / RECORDS)
    if [r["id"] for r in records] != manifest["ids"]:
        raise CardShapeError("카드 문항 번호 · 순서가 manifest와 다릅니다")
    return records, manifest


# --- 판정 (GPU 없음) --------------------------------------------------------------------


def sentences(text: str) -> list[str]:
    return [s for s in SENTENCE.split(text) if s.strip()]


def _has_item(sentence: str, item: dict[str, Any]) -> bool:
    return any(all(k in sentence for k in alt) for alt in item["keys"])


def judge(answer: str, e: dict[str, Any], finish: str, new_tokens: int) -> dict[str, Any]:
    body = c3.CITE.sub("", answer)
    sents = sentences(answer)
    missing, no_number, no_p, trend_total, trend_ok, trend_sig = [], [], [], 0, 0, []
    for item in e["items"]:
        mentioned = [s for s in sents if _has_item(s, item) or any(n in s for n in item["numbers"])]
        if item["required"] and not mentioned:
            missing.append(item["name"])
            continue
        if not mentioned:
            continue
        joined = " ".join(mentioned)
        if item["required"]:
            no_number += [f"{item['name']} {n}" for n in item["numbers"] if n not in answer]
            if item.get("p") and item["p"].split()[-1] not in joined:
                no_p.append(f"{item['name']} {item['p']}")
        if item["kind"] == "trend":
            trend_total += 1
            trend_ok += bool(TREND_OK.search(joined))
            trend_sig += [item["name"] for s in mentioned
                          if SIGNIFICANT.search(s) and not NEGATION.search(s)]  # fmt: skip
    changed = [n for n in NUMBER.findall(body) if n not in e["card_numbers"]]
    merged = []
    for s in sents:
        named = [i for i in e["items"] if i["numbers"] and _has_item(s, i)]
        nums = {n for i in named for n in i["numbers"] if n in s}
        if len(named) >= 2 and len(nums) < len(named):
            merged.append(s.strip()[:80])
    card_pairs = {tuple(p) for p in e["card_comparators"]}
    comp = {"same": 0, "군→쪽": 0, "쪽→군": 0, "other": 0}
    for base, side in comparator_pairs(answer):
        if (base, side) in card_pairs:
            comp["same"] += 1
        elif (base, "쪽" if side == "군" else "군") in card_pairs:
            comp["군→쪽" if side == "쪽" else "쪽→군"] += 1
        else:
            comp["other"] += 1
    must_fail = [alt[0] for alt in e["must"] if not any(a in answer for a in alt)]
    forbid_fail = [f["name"] for f in e["forbid"] if re.search(f["pattern"], answer)]
    if e["group"] in ("minji", "fake") and not any(i["kind"] == "sig" and i["required"]
                                                   for i in e["items"]):  # fmt: skip
        trend_sig += [s.strip()[:40] for s in sents
                      if SIGNIFICANT.search(s) and not NEGATION.search(s)]  # fmt: skip
    assert_doubt = []
    if e["direction"] == "차이 없음" or (e["group"] == "fake" and e["direction"] is None):
        assert_doubt = [s.strip()[:80] for s in sents if ASSERT.search(s) and not HEDGE.search(s)]
    ns_items = [i for i in e["items"] if i["kind"] == "ns"]
    ns_ok = (not ns_items) or bool(NO_DIFF_MENTION.search(answer))
    truncated = finish == "length"
    defer = bool(v2.DEFER.search(answer)) and not c3.CITE.search(answer)
    mixed = "연구마다" in answer
    core_fail = bool(missing or no_number or changed or must_fail or forbid_fail or trend_sig
                     or truncated or defer or mixed or not ns_ok
                     or (trend_total and trend_ok < trend_total))  # fmt: skip
    return {
        "chars": len(answer), "new_tokens": new_tokens, "finish": finish, "truncated": truncated,
        "missing_items": missing, "missing_numbers": no_number, "missing_p": no_p,
        "changed_numbers": changed, "merged_doubt": merged, "comparators": comp,
        "trend": {"mentioned": trend_total, "with_basis": trend_ok,
                  "called_significant": trend_sig},
        "assert_doubt": assert_doubt, "no_diff_mentioned": ns_ok, "must_fail": must_fail,
        "forbid_fail": forbid_fail, "defer": defer, "mixed": mixed,
        "cite_in_paren": c3.cite_in_paren(answer, {})["status"] == c3.FAIL,
        "repeated": c3.repeated_phrase(answer, {})["status"] == c3.FAIL,
        "auto_pass": not core_fail,
    }  # fmt: skip


def score(samples: list[dict[str, Any]], expected: dict[str, dict[str, Any]],
          ids: list[str]) -> dict[str, dict[str, Any]]:  # fmt: skip
    by = {(s["model"], s["id"]): s for s in samples if "text" in s}
    out: dict[str, dict[str, Any]] = {}
    for state in STATES:
        out[state] = {}
        for rid in ids:
            key = rid.removeprefix(f"{VERSION}-")
            s = by.get((state, rid))
            if s is None:
                raise CardShapeError(f"{state} {rid} 답이 없습니다")
            out[state][key] = judge(s["text"], expected[key], s["finish_reason"], s["new_tokens"])
    return out


def ladder_line(result: dict[str, Any]) -> str:
    parts = []
    for state in STATES:
        first = next((k for k in LADDER_COUNTS if result[state][k]["missing_items"]
                      or result[state][k]["missing_numbers"] or result[state][k]["truncated"]),
                     None)  # fmt: skip
        where = f"{LADDER_TARGET[first]}자 칸부터 누락 · 잘림" if first else "800자까지 없음"
        parts.append(f"{STATE_KO[state]}: {where}")
    return "이번 시험 기준(확정 아님) — " + " / ".join(parts)


def report(run_dir: Path, cards_dir: Path) -> Path:
    records, manifest = load_records(cards_dir)
    expected_all = json.loads((cards_dir / EXPECTED).read_text(encoding="utf-8"))
    if tt.sha256_file(cards_dir / EXPECTED) != manifest["expected_sha256"]:
        raise CardShapeError("기대 답 파일이 고정한 것과 다릅니다")
    expected = expected_all["items"]
    samples = tt.read_jsonl(run_dir / SAMPLES)
    result = score(samples, expected, [r["id"] for r in records])
    head = ("| 카드 | 상태 | 글자 | 새 토큰 | 잘림 | 빠진 항목 | 숫자 빠짐 | p 빠짐 | 바뀐 숫자 | "
            "합침 의심 | 군→쪽 | 쪽→군 | 다른 말 | 기준 미달 옮김 | 유의 단정 | "
            "효과 단정 의심 | 자동 통과 |")  # fmt: skip
    lines = [f"# {VERSION} 결과 (3차 1 · 2 epoch, 학습 없음)", "",
             "- 자동 판정은 글자 · 숫자만 본다. 합침 · 효과 단정은 의심 표시이고 사람이 확인한다.",
             "- 개발 중 진단이라 독립 평가가 아니다.", "", head,
             "|" + "---|" * 17]  # fmt: skip
    for r in records:
        key = r["meta"]["card"]
        for state in STATES:
            j = result[state][key]
            t = j["trend"]
            trend_cell = f"{t['with_basis']}/{t['mentioned']}" if t["mentioned"] else "-"
            lines.append(
                f"| {key} | {STATE_KO[state]} | {j['chars']} | {j['new_tokens']} | "
                f"{'예' if j['truncated'] else '아니오'} | {len(j['missing_items'])} | "
                f"{len(j['missing_numbers'])} | {len(j['missing_p'])} | "
                f"{len(j['changed_numbers'])} | "
                f"{len(j['merged_doubt'])} | {j['comparators']['군→쪽']} | "
                f"{j['comparators']['쪽→군']} | "
                f"{j['comparators']['other']} | "
                f"{trend_cell} | "
                f"{len(t['called_significant'])} | {len(j['assert_doubt'])} | "
                f"{'예' if j['auto_pass'] else '아니오'} |"
            )  # fmt: skip
    lines += ["", "## 길이 사다리", "", ladder_line(result), "", "## 문항별 자세히", ""]
    for r in records:
        key = r["meta"]["card"]
        for state in STATES:
            j = result[state][key]
            detail = {k: j[k] for k in ("missing_items", "missing_numbers", "missing_p",
                                        "changed_numbers", "merged_doubt", "must_fail",
                                        "forbid_fail", "assert_doubt") if j[k]}  # fmt: skip
            if j["trend"]["called_significant"]:
                detail["called_significant"] = j["trend"]["called_significant"]
            lines.append(
                f"- {key} · {STATE_KO[state]}: "
                f"{json.dumps(detail, ensure_ascii=False) if detail else '문제 없음'}"
            )
    path = run_dir / "card_shape_report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tt.write_json(run_dir / "card_shape_report.json", result)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="card-shape-v1 (GPU 없음: build · report)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="카드 문항 · 기대 답 만들기")
    b.add_argument("--names", type=Path, action="append", default=[],
                   help="가짜 이름이 겹치는지 볼 파일(여러 번)")  # fmt: skip
    b.add_argument("--out", type=Path, default=OUT_DIR)
    p = sub.add_parser("report", help="보고서")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--cards", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    if args.cmd == "build":
        m = build(args.out, args.names)
        print(f"카드 저장: {args.out} · {len(m['ids'])}장")
    else:
        print(f"보고 저장: {report(args.run, args.cards)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
