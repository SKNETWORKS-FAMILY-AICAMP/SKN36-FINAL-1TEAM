"""evidence-v3: 새 논문 카드 변환 · 답 검사 · 진단 준비. 실제 문장 없이 가짜 소형 자료만 쓴다."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest

from sllm import evidence_card as ec
from sllm import evidence_checks as chk
from sllm import real_d_diag as rd

HEADER = [
    "번호",
    "성분",
    "영어 원문",
    "시험 대상",
    "농도·제형",
    "기간",
    "결과",
    "효능 분류",
    "논문 제목",
    "저자",
    "연도",
    "DOI",
    "링크",
    "라이선스",
    "논문 번호",
]
ROW1 = [
    "1",
    "가짜성분알파",
    "Fake alpha cream improved fake score after 8 weeks.",
    "적혀 있지 않음",
    "1% 크림",
    "8주",
    "가짜 점수가 유의하게 개선됨 (p < 0.05)",
    "보습",
    "Fake Alpha Trial In Volunteers",
    "Kim A, Lee B",
    "2025",
    "10.0000/fake.1",
    "https://doi.org/10.0000/fake.1",
    "CC BY",
    "DOIfake0001",
]
ROW2 = [
    "2",
    "가짜성분베타-7",
    "Fake beta lowered fake index.",
    "민감성 피부인 사람 (가짜 검사로 확인)",
    "베타 세럼, 농도는 적혀 있지 않음",
    "적혀 있지 않음",
    "가짜 지수가 12.5에서 6.5로 감소함",
    "장벽, 진정",
    "Fake Beta Study",
    "Park C",
    "2024",
    "10.0000/fake.2",
    "https://doi.org/10.0000/fake.2",
    "CC0",
    "DOIfake0002",
]


def csv_text(rows: list[list[str]], header: list[str] = HEADER) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return "\ufeff" + buf.getvalue()


def write_csv(tmp_path: Path, rows: list[list[str]] | None = None) -> Path:
    path = tmp_path / "fake.csv"
    path.write_text(csv_text(rows or [ROW1, ROW2]), encoding="utf-8")
    return path


EXPECTED = """상태: 확정

## 00001 · 가짜성분알파가 보습에 도움이 되나요?
> 카드: (참고)
- 반드시 담을 것: 1% 크림 8주 사용, 가짜 점수 개선 (p < 0.05)
- 쓰면 안 되는 것: 사람 연구라고 단정하기
- 빼도 되는 것: 시험 대상이 적혀 있지 않다는 말

## 00002 · 가짜성분베타-7은 장벽에 어떤가요?
- 반드시 담을 것: 가짜 지수 12.5에서 6.5로 감소
- 쓰면 안 되는 것: 근거에 없는 농도나 기간
- 빼도 되는 것:
"""


def write_expected(tmp_path: Path, text: str = EXPECTED) -> Path:
    path = tmp_path / "expected.md"
    path.write_text(text, encoding="utf-8")
    return path


# --- 변환 ------------------------------------------------------------------------


def test_read_rows_and_card_format() -> None:
    rows = ec.read_rows(csv_text([ROW1, ROW2]))
    assert [r.row for r in rows] == ["1", "2"]
    assert ec.to_card(rows[0]) == (
        "가짜성분알파 관련 논문 정리: 시험 대상: 적혀 있지 않음 / 농도 · 제형: 1% 크림 / "
        "기간: 8주 / 결과: 가짜 점수가 유의하게 개선됨 (p < 0.05) / 효능 분류: 보습"
    )
    assert rows[1].effects == ("장벽", "진정")
    assert ec.to_card(rows[1]).endswith("효능 분류: 장벽, 진정")


def test_card_has_no_title_author_doi_or_english_by_default() -> None:
    row = ec.read_rows(csv_text([ROW1]))[0]
    card = ec.to_card(row)
    for hidden in (*ec.hidden_values([row]), row.english, "2025", "CC BY"):
        assert hidden not in card
    assert row.english in ec.to_card(row, include_english=True)
    fact = ec.to_fact(row)
    assert fact == {
        "fact_id": "F1",
        "kind": "literature",
        "value": card,
        "source_ids": ["DOIfake0001"],
    }


def test_missing_fields_full_and_partial() -> None:
    rows = ec.read_rows(csv_text([ROW1, ROW2]))
    assert rows[0].missing() == {"subject": "전체"}
    assert rows[1].missing() == {"dose": "일부", "duration": "전체"}


@pytest.mark.parametrize(
    ("text", "msg"),
    [
        ("보습, 미끌", "분류 밖|밖입니다"),
        ("보습, 보습", "중복"),
        ("", "비었습니다"),
    ],
)
def test_parse_effects_rejects(text: str, msg: str) -> None:
    with pytest.raises(ec.EvidenceError, match=msg):
        ec.parse_effects(text)


def test_read_rows_rejects_bad_csv() -> None:
    with pytest.raises(ec.EvidenceError, match="없는 열"):
        ec.read_rows(csv_text([ROW1[:-1]], HEADER[:-1]))
    with pytest.raises(ec.EvidenceError, match="같은 이름의 열"):
        ec.read_rows(csv_text([[*ROW1, "x"]], [*HEADER, "성분"]))
    empty = list(ROW1)
    empty[-1] = " "
    with pytest.raises(ec.EvidenceError, match="빈 칸"):
        ec.read_rows(csv_text([empty]))
    with pytest.raises(ec.EvidenceError, match="번호가 중복"):
        ec.read_rows(csv_text([ROW1, ROW1]))
    spaced = list(ROW1)
    spaced[-1] = "DOI fake"
    with pytest.raises(ec.EvidenceError, match="공백"):
        ec.read_rows(csv_text([spaced]))


# --- 숫자 · 대상 검사 -------------------------------------------------------------


def card_meta(row: list[str] = ROW1) -> dict:
    r = ec.read_rows(csv_text([row]))[0]
    return {
        "ingredient": r.ingredient,
        "value": ec.to_card(r),
        "missing": r.missing(),
        "subject": r.subject,
        "effects": list(r.effects),
    }


def test_numbers_keep_sign_comparator_range_and_skip_names() -> None:
    got = [n.text() for n in chk.numbers("p<0.05, −3%, 1~3주, 0.05 미만, IL-8, DG‐9, [F1] 8주")]
    assert got == ["<0.05", "-3%", "1~3주", "<0.05", "8주"]
    assert [n.text() for n in chk.numbers("가짜성분베타-7 2%", ("가짜성분베타-7",))] == ["2%"]


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ("1% 크림을 8주 썼더니 가짜 점수가 좋아졌어요(p < 0.05) [F1].", chk.PASS),
        ("2% 크림을 8주 썼어요 [F1].", chk.FAIL),  # 없는 농도
        ("가짜 점수가 좋아졌어요(p = 0.05) [F1].", chk.FAIL),  # 비교기호 바뀜
        ("가짜 점수가 좋아졌어요(-0.05) [F1].", chk.FAIL),  # 부호 바뀜
        ("1% 크림을 8개월 썼어요 [F1].", chk.FAIL),  # 단위 바뀜
        ("가짜 점수가 0.05 수준으로 좋아졌어요 [F1].", chk.REVIEW),  # 비교기호를 뺌
        ("가짜 점수가 1/2로 줄었어요 [F1].", chk.UNREADABLE),
    ],
)
def test_fabricated_numbers(answer: str, status: str) -> None:
    assert chk.fabricated_numbers(answer, card_meta())["status"] == status


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ("보습 쪽 논문에는 가짜 점수가 개선됐다고 적혀 있어요 [F1].", chk.PASS),
        ("사람 대상인지는 적혀 있지 않아요 [F1].", chk.PASS),  # 부정문은 통과
        ("보습 쪽 사람 연구에서는 가짜 점수가 개선됐어요 [F1].", chk.FAIL),
        ("30명이 8주 썼어요 [F1].", chk.FAIL),
        ("환자에게 좋아졌어요 [F1].", chk.REVIEW),
    ],
)
def test_fabricated_subject(answer: str, status: str) -> None:
    assert chk.fabricated_subject(answer, card_meta())["status"] == status


def test_fabricated_subject_not_applicable_when_subject_given() -> None:
    assert chk.fabricated_subject("사람 연구에서는 …", card_meta(ROW2))["status"] == chk.NA


def test_info_effect_lead_and_missing() -> None:
    got = chk.info("장벽 쪽 논문에는 기간이 적혀 있지 않아요 [F1].")
    assert got == {"effect_lead": ["장벽"], "mentions_missing": True}


# --- 기대 답 · 문항 ---------------------------------------------------------------


def test_parse_expected_and_confirm() -> None:
    status, exp = rd.parse_expected(EXPECTED)
    assert status == rd.CONFIRMED
    assert exp["00002"]["may_omit"] == []
    assert exp["00001"]["must_not"] == ["사람 연구라고 단정하기"]
    assert rd.check_confirmed(exp, status) == []
    draft = EXPECTED.replace("상태: 확정", "상태: 초안")
    assert rd.check_confirmed(*reversed(rd.parse_expected(draft))) == ["상태가 확정이 아닙니다"]


@pytest.mark.parametrize(
    ("text", "msg"),
    [
        ("## 00001 · 질문\n", "첫 줄"),
        ("상태: 확정\n## 00001 · q\n## 00001 · q\n", "두 번"),
        ("상태: 확정\n## 00001 · q\n- 아무 말: x\n", "읽을 수 없습니다"),
    ],
)
def test_parse_expected_rejects(text: str, msg: str) -> None:
    with pytest.raises(rd.DiagError, match=msg):
        rd.parse_expected(text)


def test_draft_has_todo_and_round_trips(tmp_path: Path) -> None:
    rows = ec.read_csv(write_csv(tmp_path))
    status, exp = rd.parse_expected(rd.draft_expected(rows))
    assert status == rd.DRAFT and sorted(exp) == ["00001", "00002"]
    problems = rd.check_confirmed(exp, status)
    assert "00001: 질문이 없습니다" in problems


def test_build_records_and_manifest(tmp_path: Path) -> None:
    out = tmp_path / "diag"
    m = rd.build(write_csv(tmp_path), write_expected(tmp_path), out)
    records = rd.load_diag(out)
    assert m["ids"] == ["evidence-v3-diag-00001", "evidence-v3-diag-00002"]
    assert m["include_english"] is False and m["source"]["expected_status"] == "확정"
    assert set(m["code_sha256"]) == set(rd.CODE_FILES)
    rec = records[0]
    assert [x["role"] for x in rec["messages"]] == ["system", "user"]
    user = rec["messages"][1]["content"]
    assert user.startswith("질문: 가짜성분알파가 보습에 도움이 되나요?")
    assert '"citable_fact_ids": [\n  "F1"\n ]' in user
    # 기대 답 · 제목 · 저자 · DOI · 영어 원문이 입력에 없다
    for bad in (
        "반드시 담을 것",
        "Fake Alpha Trial",
        "Kim A",
        "10.0000/fake.1",
        "Fake alpha cream improved",
    ):
        assert bad not in json.dumps(rec, ensure_ascii=False)


def test_build_rejects_mismatched_or_unwritten_questions(tmp_path: Path) -> None:
    csv_path = write_csv(tmp_path)
    one = EXPECTED.split("## 00002")[0]
    with pytest.raises(rd.DiagError, match="CSV 번호"):
        rd.build(csv_path, write_expected(tmp_path, one), tmp_path / "d")
    draft = rd.draft_expected(ec.read_csv(csv_path))
    with pytest.raises(rd.DiagError, match="질문이 비어"):
        rd.build(csv_path, write_expected(tmp_path, draft), tmp_path / "d")


def test_leak_check_catches_expected_text() -> None:
    rows = ec.read_rows(csv_text([ROW1]))
    question = "가짜성분알파 질문 — 쓰면 안 되는 것 섞임"
    rec = rd.make_record(rows[0], question)
    exp = {"00001": {"question": question, "must": ["x"], "must_not": [], "may_omit": []}}
    assert any("기대 답 표시" in p for p in rd.leak_problems([rec], exp, rows))


def test_judge_report_fields(tmp_path: Path) -> None:
    out = tmp_path / "diag"
    rd.build(write_csv(tmp_path), write_expected(tmp_path), out)
    rec = rd.load_diag(out)[0]
    sample = {
        "model": "v2_ep1",
        "id": rec["id"],
        "finish_reason": "eos",
        "new_tokens": 20,
        "text": "보습 쪽 사람 연구에서는 2% 크림이 좋았어요 [F1][F9].",
    }
    j = rd.judge(rec, sample)
    assert j["citation"] == "없는 번호 ['F9']"
    assert j["new_checks"]["fabricated_subject"]["status"] == chk.FAIL
    assert j["new_checks"]["fabricated_numbers"]["status"] == chk.FAIL
    assert "시험 대상 미기재" in j["v23_limits"]


# --- 업로드 zip · 실행 스크립트 ----------------------------------------------------


def test_forbidden_bundle_names() -> None:
    for arc in ("ml/data/x.csv", "ml/outputs/a/expected.md", "x/test.jsonl", "y/mapping.json"):
        assert rd.forbidden(arc)
    assert not rd.forbidden("ml/outputs/sllm/probe/evidence-v3-diag/diag.jsonl")


def test_run_script_paths_and_result_copy() -> None:
    script = rd.run_script()
    assert "python -m sllm.real_d_diag run" in script
    assert "--out outputs/sllm/evidence_v3_runs" in script
    assert "\\outputs" not in script and "\\workspace" not in script
    assert "evidence-v3-diag" in script


def test_bundle_refuses_draft_or_changed_expected(tmp_path: Path) -> None:
    csv_path = write_csv(tmp_path)
    draft_text = EXPECTED.replace("상태: 확정", "상태: 초안")
    exp = write_expected(tmp_path, draft_text)
    rd.build(csv_path, exp, tmp_path / "diag")
    args = (tmp_path / "diag", tmp_path, tmp_path, tmp_path, tmp_path / "z")
    with pytest.raises(rd.DiagError, match="확정되지 않았습니다"):
        rd.make_bundle(exp, *args)
    exp.write_text(EXPECTED, encoding="utf-8")  # 확정했지만 build를 다시 안 함
    with pytest.raises(rd.DiagError, match="바뀌었습니다"):
        rd.make_bundle(exp, *args)


def test_copy_result_name(tmp_path: Path) -> None:
    archive = tmp_path / "evidence_v3_diag_20261230T000000Z.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("a.txt", "x")
    ws = tmp_path / "workspace"
    ws.mkdir()
    from sllm import real_c_rerun as rc

    assert rc.copy_result(archive, ws).name == "RESULT_evidence_v3_diag_20261230T000000Z.zip"
