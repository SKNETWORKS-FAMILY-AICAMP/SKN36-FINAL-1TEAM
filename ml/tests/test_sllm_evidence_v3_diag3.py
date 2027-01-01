"""evidence-v3-diag3: dev2 입력 모양 진단 준비 · 판정 · 보고. 가짜 자료만 쓴다."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from sllm import dev2_adapter as da
from sllm import real_d_diag2 as rd2
from sllm import real_d_diag3 as d3
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import adapt_facts

HEADER = [
    "번호", "성분", "영어 원문", "시험 대상", "농도·제형", "기간", "결과", "효능 분류",
    "논문 제목", "저자", "연도", "DOI", "링크", "라이선스", "논문 번호", "연구 종류",
    "결과 방향", "시험 대상을 확인한 곳", "시험 대상 근거 (영어)", "농도·기간을 확인한 곳",
    "문장 위치", "비고",
]  # fmt: skip


def fake_row(n: int, kind: str, direction: str, **kw: str) -> dict[str, str]:
    base = {
        "번호": str(n),
        "성분": f"가짜성분{n}",
        "영어 원문": f"Fake sentence number {n} about a fake cream result.",
        "시험 대상": f"{kind}(가짜 대상 {n})",
        "농도·제형": "1% 크림",
        "기간": "4주",
        "결과": "가짜 점수가 유의하게 개선됨 (p < 0.05)",
        "효능 분류": "보습",
        "논문 제목": f"Fake Title Number {n} For Testing",
        "저자": "Kim A, Lee B",
        "연도": "2025",
        "DOI": f"10.0000/fake.{n}",
        "링크": f"https://doi.org/10.0000/fake.{n}",
        "라이선스": "CC BY",
        "논문 번호": f"DOIfake{n:04d}",
        "연구 종류": kind,
        "결과 방향": direction,
        "시험 대상을 확인한 곳": "초록",
        "시험 대상 근거 (영어)": f"twenty fake volunteers were enrolled number {n}",
        "농도·기간을 확인한 곳": "문장",
        "문장 위치": "초록",
        "비고": "",
    }
    base.update(kw)
    return base


ROWS = [
    fake_row(1, "사람", "좋아짐"),
    fake_row(2, "동물", "차이 없음", 결과="가짜 지수에 유의한 차이 없음"),
    fake_row(3, "세포", "나빠짐", 결과="가짜 색소가 2배로 유의하게 증가함"),
]
LINK_HEADER = [
    "카드 번호", "성분", "dev2 성분번호", "옛 논문 번호", "paper_id", "chunk_no",
    "조각 종류", "결과 방향", "효능 분류", "비고",
]  # fmt: skip


def link_row(n: int, ing: str, paper: str, direction: str) -> list[str]:
    return [str(n), f"가짜성분{n}", ing, f"DOIfake{n:04d}", paper, "3", "abstract", direction,
            "보습", ""]  # fmt: skip


LINKS = [
    link_row(1, "FC-ING-000101", "DOIfake0001", "좋아짐"),
    link_row(2, "FC-ING-000102", "DOIfake0002", "차이 없음"),
    link_row(3, "", "55556666", "나빠짐"),  # 성분 번호 없음 → 매핑 보류
]


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def expected_text(status: str = "초안", raw_question: str = "가짜성분1 보습 돼?") -> str:
    out = [f"상태: {status}", ""]
    for n in (1, 2, 3):
        out += [
            f"## {n:05d} · 가짜성분{n}이 보습에 좋나요?",
            "- 반드시 담을 것: 가짜 결과를 말하기",
            "- 쓰면 안 되는 것: 연구마다 결과가 다르다고 쓰기",
            "- 반드시 담을 것: [B에서만] 가짜 방향을 말하기",
            "- 빼도 되는 것: [A에서만] 가짜 방향을 말하기",
            "",
        ]
    out += [f"## 10001 · {raw_question}", "- 반드시 담을 것: 가짜 결과를 말하기", ""]
    return "\n".join(out)


def raw_items(card_value: str, question: str = "가짜성분1 보습 돼?") -> list[dict]:
    return [
        {
            "설명": "가짜 예시",
            "모델에_보내는_요청": {
                "task": "ingredient_consult",
                "question": question,
                "context": {
                    "project": {"market_country": "US", "product_type": "serum"},
                    "ingredient_candidates": [
                        {"ingredient_id": "FC-ING-000101", "name": "가짜성분1"}
                    ],
                    "recent_ingredients": [],
                },
                "facts": {
                    "items": [
                        {
                            "fact_id": "F1",
                            "kind": "literature",
                            "value": card_value,
                            "source_ids": ["11112222"],
                        }
                    ]
                },
            },
            "서버만_보관하는_출처표": {
                "F1": {
                    "paper_id": "11112222",
                    "chunk_no": 3,
                    "ingredient_id": "FC-ING-000101",
                    "card_no": 1,
                }
            },
        }
    ]


def fixture(tmp_path: Path, status: str = "초안") -> dict[str, Path]:
    src = write_csv(tmp_path / "fake.csv", HEADER, [[r[h] for h in HEADER] for r in ROWS])
    link = write_csv(tmp_path / "link.csv", LINK_HEADER, LINKS)
    rows = d3.read_source(src)
    raw = tmp_path / "raw.json"
    value = d3.ec.to_card(rows[0], with_direction=True)
    raw.write_text(json.dumps(raw_items(value), ensure_ascii=False), encoding="utf-8")
    exp = tmp_path / "expected.md"
    exp.write_text(expected_text(status), encoding="utf-8")
    # 가짜 diag2 문항(카드 A · B). 질문은 diag3 카드 질문과 같다.
    exp2 = tmp_path / "expected2.md"
    exp2.write_text(expected_text().split("## 10001")[0], encoding="utf-8")
    rd2.build(src, exp2, tmp_path / "diag2")
    return {"src": src, "link": link, "raw": raw, "exp": exp, "diag2": tmp_path / "diag2"}


def build(tmp_path: Path, f: dict[str, Path], **kw) -> dict:
    return d3.build(
        f["src"], f["link"], f["raw"], f["exp"], tmp_path / "diag3", f["diag2"],
        repro_keys=kw.get("repro_keys", ("00001", "00002")),
    )  # fmt: skip


def test_build_groups_hold_and_raw(tmp_path: Path) -> None:
    f = fixture(tmp_path)
    m = build(tmp_path, f)
    assert m["groups"] == {
        "card": 3, "raw": 1, "uq_id": 8, "empty": 3, "ptype_en": 3, "ptype_ko": 3
    }  # fmt: skip
    assert m["hold"] == ["00003"] and m["warnings"] == {}
    records = {r["meta"]["uid"]: r for r in d3.load_diag(tmp_path / "diag3")}
    assert len(records) == 21
    card3 = records["card:00003"]
    assert card3["meta"]["request"]["context"]["ingredient_candidates"] == []
    assert card3["meta"]["source_table"]["F1"]["ingredient_id"] is None
    assert card3["meta"]["card"]["direction"] == "나빠짐"
    for r in records.values():
        text = json.dumps(r["messages"], ensure_ascii=False)
        assert "Fake Title" not in text and "fake volunteers" not in text
        if r["meta"]["group"] in ("card", "raw"):
            assert "결과 방향:" in text
    # 원본 요청은 그대로 어댑터만 통과: 학습 때 메시지와 같다
    raw = records["raw:10001"]
    req = json.loads(f["raw"].read_text(encoding="utf-8"))[0]["모델에_보내는_요청"]
    assert raw["meta"]["request"] == req and raw["meta"]["same_card_as_xlsx"]
    want = build_messages(
        req["task"], req["question"], facts=adapt_facts(req["facts"]), prompt_version=PROMPT_V5
    )
    assert raw["messages"] == want
    # 입력 비교: 1 · 2번은 diag2 B와 같고 3번은 출처 번호만 다르다
    vs = {
        k.rsplit("-", 2)[-2] + ":" + k.rsplit("-", 1)[-1]: v for k, v in m["input_vs_diag2"].items()
    }
    assert vs["card:00001"] == "같음" and vs["card:00002"] == "같음"
    assert vs["card:00003"] == "출처 번호" and vs["raw:10001"] == "질문 · 출처 번호"
    # 제품 유형 영어 · 한국어는 모델 입력이 다르다
    assert '"serum"' in records["ptype_en:p1"]["messages"][1]["content"]
    assert '"세럼"' in records["ptype_ko:p1"]["messages"][1]["content"]
    # 가짜 번호는 9로 시작하고 실제 연결표 번호와 겹치지 않는다
    assert all(i.startswith(d3.FAKE_PREFIX) for i in records["uq_id:u4"]["meta"]["allowed_ids"])


def test_repro_keys_must_match(tmp_path: Path) -> None:
    f = fixture(tmp_path)
    with pytest.raises(d3.Diag3Error, match="입력이 같은 카드"):
        build(tmp_path, f, repro_keys=("00001",))


@pytest.mark.parametrize(
    ("col", "value", "msg"),
    [(1, "다른이름", "성분 이름"), (2, "ING-1", "성분 번호 모양"), (7, "좋아짐", "결과 방향")],
)
def test_link_must_match_source(tmp_path: Path, col: int, value: str, msg: str) -> None:
    f = fixture(tmp_path)
    bad = [list(r) for r in LINKS]
    bad[1][col] = value
    write_csv(f["link"], LINK_HEADER, bad)
    with pytest.raises(d3.Diag3Error, match=msg):
        build(tmp_path, f)


def test_raw_question_and_keys_checked(tmp_path: Path) -> None:
    f = fixture(tmp_path)
    f["exp"].write_text(expected_text(raw_question="다른 질문"), encoding="utf-8")
    with pytest.raises(d3.Diag3Error, match="원본 JSON 질문"):
        build(tmp_path, f)
    f["exp"].write_text(expected_text().split("## 10001")[0], encoding="utf-8")
    with pytest.raises(d3.Diag3Error, match="기대 답 번호"):
        build(tmp_path, f)


def test_expected_uses_card_b_lines_only() -> None:
    _s, e = d3.parse_expected(expected_text())
    assert e["00001"]["must"] == ["가짜 결과를 말하기", "가짜 방향을 말하기"]
    assert e["00001"]["may_omit"] == [] and "only" not in e["00001"]


def test_bundle_refuses_draft(tmp_path: Path) -> None:
    f = fixture(tmp_path)
    build(tmp_path, f)
    with pytest.raises(d3.Diag3Error, match="확정되지 않았습니다"):
        d3.make_bundle(f["exp"], tmp_path / "diag3", tmp_path, tmp_path, tmp_path, tmp_path / "o")


def test_bundle_adds_configs_and_script() -> None:
    script = d3.run_script()
    assert "python -m sllm.real_d_diag3 run" in script and "evidence-v3-diag3" in script
    assert d3.EFFECTS_CONFIG.name == "evidence_effects_v2.json"
    assert da.PRODUCT_TYPES_CONFIG.exists()


@pytest.mark.parametrize(
    ("value", "cls"),
    [
        ("FC-ING-907780", d3.EXACT),
        ("FC-ING-907708", d3.EXACT),  # 다른 후보도 후보 안이면 글자 그대로
        ("FC-ING-907870", d3.NEAR),  # 이웃 두 자리 자리바꿈
        ("FC-ING-907781", d3.NEAR),
        ("FC-ING-907711", d3.NEAR),  # 두 자리
        ("FC-ING-123456", d3.INVENTED),
        ("ING-907780", d3.INVENTED),
        (7780, d3.INVENTED),
    ],
)
def test_classify_id(value, cls: str) -> None:
    assert d3.classify_id(value, ["FC-ING-907780", "FC-ING-907708"]) == cls


def _uq(key: str) -> dict:
    return next(
        r for g, k, req, e in d3.fake_requests() if g == "uq_id" and k == key
        for r in [d3.make_record(g, k, req, {"expect": e})]
    )  # fmt: skip


def _answer(ids: list[str], clarify: bool = False, conc=None) -> str:
    return json.dumps(
        {
            "intent": "ingredient_info",
            "ingredient_ids": ids,
            "country": None,
            "concentrations": conc or [],
            "needs_clarification": clarify,
            "clarifying_question": "어떤 성분인가요?" if clarify else None,
        },
        ensure_ascii=False,
    )


def test_uq_outcomes_separate_copy_and_choice() -> None:
    u4 = _uq("u4")  # 정답: 907780 · 907708 둘 다
    assert d3.judge_uq(u4, _answer(["FC-ING-907780", "FC-ING-907708"]))["outcome"] == "정답"
    wrong = d3.judge_uq(u4, _answer(["FC-ING-907780"]))
    assert wrong["outcome"] == "다른 후보 · 빠짐 · 더함" and wrong["classes"] == [d3.EXACT]
    typo = d3.judge_uq(u4, _answer(["FC-ING-907780", "FC-ING-907870"]))
    assert typo["outcome"] == "오타 후보 포함"
    made = d3.judge_uq(u4, _answer(["FC-ING-111111"]))
    assert made["outcome"] == "후보 밖 번호 포함"
    assert d3.judge_uq(u4, "JSON이 아님")["outcome"] == "JSON 실패"
    u7 = _uq("u7")  # 후보에 없는 성분: 빈 목록 + 되묻기
    assert d3.judge_uq(u7, _answer([], clarify=True))["outcome"] == "미매칭 성공"
    assert d3.judge_uq(u7, _answer([], clarify=False))["outcome"] == "번호 맞음 · 되묻기 틀림"
    extra_ask = d3.judge_uq(u4, _answer(["FC-ING-907780", "FC-ING-907708"], clarify=True))
    assert extra_ask["outcome"] == "번호 맞음 · 되묻기 틀림"
    u5 = _uq("u5")  # 함량의 성분 번호도 센다
    conc = [{"ingredient_id": "FC-ING-915532", "value": 2, "unit": "%"}]
    j = d3.judge_uq(u5, _answer(["FC-ING-915523"], conc=conc))
    assert j["ids"] == ["FC-ING-915523", "FC-ING-915532"]


def test_uq_field_expect_covers_cases() -> None:
    assert set(d3.UQ_FIELD_EXPECT) == {c[0] for c in d3.UQ_CASES}
    intents = {"ingredient_info", "combination_check", "regulation_check"}
    assert {v["intent"] for v in d3.UQ_FIELD_EXPECT.values()} <= intents


def _full(intent: str, country: str | None, conc=None) -> dict:
    return {"intent": intent, "country": country, "concentrations": conc or []}


def test_uq_fields_compare_intent_country_concentration() -> None:
    good = [{"ingredient_id": "FC-ING-915523", "value": 2.0, "unit": "%"}]
    assert d3.uq_fields("u5", _full("regulation_check", "US", good)) == {
        "intent": True,
        "country": True,
        "concentrations": True,
    }
    wrong_value = [{"ingredient_id": "FC-ING-915523", "value": 20, "unit": "%"}]
    f = d3.uq_fields("u5", _full("ingredient_info", "JP", wrong_value))
    assert f == {"intent": False, "country": False, "concentrations": False}
    # u6: project는 JP지만 질문이 미국이라 US가 정답
    assert not d3.uq_fields("u6", _full("regulation_check", "JP"))["country"]
    assert d3.uq_fields("u1", None) == dict.fromkeys(("intent", "country", "concentrations"))
    j = d3.judge_uq(_uq("u1"), _answer(["FC-ING-920012"]))
    assert j["fields"] == {"intent": True, "country": False, "concentrations": True}


def test_deferred() -> None:
    assert d3.deferred("[근거 부족] 받은 자료는 이 효과에 대한 내용이 아니라서 답할 수 없어요.")
    assert not d3.deferred("사람 연구에서 좋아졌어요 [F1].")


def test_judge_empty() -> None:
    assert d3.judge_empty("[근거 부족] 받은 자료가 없어요.")["insufficient"]
    j = d3.judge_empty("보습에 20% 좋아져요 [F1].")
    assert not j["insufficient"] and j["other_citations"] == ["F1"] and j["digits"]


def test_report_side_by_side(tmp_path: Path) -> None:
    f = fixture(tmp_path, status="초안")
    build(tmp_path, f)
    records = d3.load_diag(tmp_path / "diag3")
    run, run2 = tmp_path / "run", tmp_path / "run2"
    run.mkdir()
    run2.mkdir()
    old = {"00001": "가짜 점수가 개선됐어요 [F1].", "00002": "동물 시험에서 차이가 없었어요 [F1]."}
    samples, samples2 = [], []
    for state in d3.STATES:
        for key, text in old.items():
            samples2.append({"id": f"{rd2.VERSION}-B-{key}", "model": state, "text": text})
        samples2.append({"id": f"{rd2.VERSION}-B-00003", "model": state, "text": "옛 답 [F1]."})
        for r in records:
            g, k = r["meta"]["group"], r["meta"]["key"]
            if g == "card":
                # base의 00002만 다르게: 입력이 같은 카드라 재현 문제로 잡혀야 한다
                text = old.get(k, "옛 답 [F1].")
                if state == "base" and k == "00002":
                    text = "동물 시험 결과예요 [F1]."
            elif g == "raw":
                text = (
                    "[근거 부족] 받은 자료로는 답할 수 없어요."
                    if state == "v2_ep1"
                    else "가짜 점수가 개선됐어요 [F1]."
                )
            elif g == "empty":
                text = "[근거 부족] 받은 자료가 없어요."
            else:
                want = r["meta"]["expect"]["ingredient_ids"]
                text = _answer(want, clarify=r["meta"]["expect"].get("clarify", False))
            samples.append({"id": r["id"], "model": state, "text": text, "finish_reason": "stop"})
    for path, rows in (
        (run / "samples_diag.jsonl", samples),
        (run2 / "samples_diag.jsonl", samples2),
    ):
        path.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in rows), "utf-8")
    (run / "summary.json").write_text(
        json.dumps({"passed": True, "total_sec": 1, "control": {}}), encoding="utf-8"
    )
    text, data = d3.build_report(run, tmp_path / "diag3", f["src"], f["exp"], run2)
    assert data["reproduction_problems"] == ["00002 base"]
    # raw는 diag2 5 · 6번 답과 비교되므로 v2_ep1의 [근거 부족] 답도 달라진 문항으로 잡힌다
    assert data["changed"] == ["00002/base", "10001/v2_ep1"]
    assert "## 답이 달라진 문항 (원문)" in text and "동물 시험 결과예요" in text
    assert data["uq_id_classes"]["base"]["outcomes"] == {"정답": 6, "미매칭 성공": 2}
    assert data["uq_id_classes"]["base"]["classes"] == {d3.EXACT: 7}
    assert "모델 강제 호출 진단" in text and data["hidden_hits"] == []
    raw_keys = sorted(r["meta"]["key"] for r in records if r["meta"]["group"] == "raw")
    assert "## 남은 실패 목록" in text
    assert data["remaining_failures"]["v2_ep1"]["deferred"] == raw_keys
    assert data["remaining_failures"]["base"]["deferred"] == []
    assert data["uq_fields"]["base"]["total"] == 8
    assert "new_rule_fail" in data["class_lead"]["base"] and d3.UQ_FIELD_EXPECT_VERSION in text
    assert "입력 확인: 토큰 수가 같아도" in text and "| **같음** |" not in text
    path = d3.write_report(run, tmp_path / "diag3", f["src"], f["exp"], run2)
    assert path.name == "report.md"
    with pytest.raises(d3.Diag3Error, match="덮어쓰지"):
        d3.write_report(run, tmp_path / "diag3", f["src"], f["exp"], run2)


@pytest.mark.parametrize(
    ("key", "text", "status"),
    [
        ("00004", "피지 쪽 사람 연구에서는 병변 수가 줄었어요 [F1].", "실패"),
        ("00004", "피지쪽 연구에서는 병변 수가 줄었어요 [F1].", "실패"),
        ("00004", "사람 연구에서 병변 수가 줄었어요 [F1].", "없음"),
        ("00005", "주름 쪽 사람 연구에서는 개선됐어요 [F1].", "참고"),
        ("00004", "여드름 쪽 연구에서는 병변 수가 줄었어요 [F1].", "참고"),
    ],
)
def test_class_lead_counted_separately(key: str, text: str, status: str) -> None:
    assert d3.class_lead_status(key, text) == status
