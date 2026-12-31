"""evidence-v3-diag2: 엑셀 읽기 · 카드 A/B · 검사 v2 · 진단 준비. 가짜 자료만 쓴다."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from sllm import evidence_card as ec
from sllm import evidence_checks_v2 as c2
from sllm import evidence_xlsx as ex
from sllm import real_d_diag2 as rd2
from sllm.gold_checks_v23 import EFFECT_CLASSES

ALLOWED = (*EFFECT_CLASSES, "여드름")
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
    "연구 종류",
    "결과 방향",
    "시험 대상을 확인한 곳",
    "시험 대상 근거 (영어)",
    "농도·기간을 확인한 곳",
    "문장 위치",
    "비고",
]


def fake_row(n: int, kind: str, direction: str, **kw: str) -> list[str]:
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
    return [base[h] for h in HEADER]


ROWS = [
    fake_row(1, "사람", "좋아짐"),
    fake_row(2, "동물", "차이 없음", 결과="가짜 지수에 유의한 차이 없음"),
    fake_row(3, "세포", "나빠짐", 결과="가짜 색소가 2배로 유의하게 증가함"),
]


def csv_text(rows: list[list[str]], header: list[str] = HEADER) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


# --- 엑셀 읽기 ------------------------------------------------------------------------

_WB = (
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    "<sheets>{sheets}</sheets></workbook>"
)
_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    "{rels}</Relationships>"
)


def make_xlsx(path: Path, sheet_xml: str, shared: str | None = None, sheets: int = 1) -> Path:
    names = "".join(
        f'<sheet name="시트{i}" sheetId="{i}" r:id="rId{i}"/>' for i in range(1, sheets + 1)
    )
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, sheets + 1)
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", _WB.format(sheets=names))
        z.writestr("xl/_rels/workbook.xml.rels", _RELS.format(rels=rels))
        for i in range(1, sheets + 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml)
        if shared is not None:
            z.writestr("xl/sharedStrings.xml", shared)
    return path


def sheet(body: str, extra: str = "") -> str:
    return (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{extra}<sheetData>{body}</sheetData></worksheet>"
    )


def istr(ref: str, text: str) -> str:
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'


def test_xlsx_reads_inline_shared_numbers_and_gaps(tmp_path: Path) -> None:
    shared = (
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><r><t>가짜</t></r><r><t>값</t></r><rPh><t>읽는법</t></rPh></si></sst>"
    )
    body = (
        f'<row r="1">{istr("A1", "번호")}{istr("B1", "이름")}{istr("C1", "비고")}</row>'
        '<row r="2"><c r="A2" t="n"><v>1</v></c><c r="B2" t="s"><v>0</v></c></row>'
        f'<row r="3"><c r="A3"><v>0.3</v></c>{istr("C3", "끝")}</row>'
    )
    path = make_xlsx(tmp_path / "a.xlsx", sheet(body), shared)
    name, header, rows = ex.read_table(path)
    assert name == "시트1"
    assert header == ["번호", "이름", "비고"]
    assert rows == [["1", "가짜값", ""], ["0.3", "", "끝"]]


@pytest.mark.parametrize(
    ("body", "extra", "msg"),
    [
        (
            f'<row r="1">{istr("A1", "번호")}</row>'
            '<row r="2"><c r="A2"><f>1+1</f><v>2</v></c></row>',
            "",
            "수식",
        ),
        (f'<row r="1">{istr("A1", "번호")}</row>', '<mergeCells count="1"/>', "병합"),
        (
            f'<row r="1">{istr("A1", "번호")}</row>',
            '<cols><col min="1" max="1" hidden="1"/></cols>',
            "숨긴 열",
        ),
        (
            f'<row r="1">{istr("A1", "번호")}</row><row r="2" hidden="1">{istr("A2", "x")}</row>',
            "",
            "숨긴 행",
        ),
        (f'<row r="1">{istr("A1", "번호")}</row><row r="2">{istr("B2", "x")}</row>', "", "오른쪽"),
        (
            f'<row r="1">{istr("A1", "번호")}</row><row r="2"><c r="A2" t="b"><v>1</v></c></row>',
            "",
            "지원하지",
        ),
        (f'<row r="1">{istr("B1", "번호")}</row>', "", "빈 칸"),
    ],
)
def test_xlsx_refuses_unsupported(tmp_path: Path, body: str, extra: str, msg: str) -> None:
    path = make_xlsx(tmp_path / "b.xlsx", sheet(body, extra))
    with pytest.raises(ex.XlsxError, match=msg):
        ex.read_table(path)


def test_xlsx_needs_sheet_name_when_many(tmp_path: Path) -> None:
    path = make_xlsx(tmp_path / "c.xlsx", sheet(f'<row r="1">{istr("A1", "번호")}</row>'), sheets=2)
    with pytest.raises(ex.XlsxError, match="시트 이름"):
        ex.read_table(path)
    assert ex.read_table(path, "시트2")[0] == "시트2"
    with pytest.raises(ex.XlsxError, match="없습니다"):
        ex.read_table(path, "없는시트")


def test_xlsx_rows_become_cards(tmp_path: Path) -> None:
    cells = "".join(istr(f"{chr(65 + i)}1", h) for i, h in enumerate(HEADER))
    vals = "".join(istr(f"{chr(65 + i)}2", v) for i, v in enumerate(ROWS[0]) if v)
    path = make_xlsx(tmp_path / "d.xlsx", sheet(f'<row r="1">{cells}</row><row r="2">{vals}</row>'))
    rows = ec.read_any(path, ALLOWED)
    assert rows[0].kind == "사람" and rows[0].direction == "좋아짐"


# --- 카드 A/B ---------------------------------------------------------------------------


def test_new_columns_and_card_variants() -> None:
    rows = ec.read_rows(csv_text(ROWS), ALLOWED)
    assert [(r.kind, r.direction) for r in rows] == [
        ("사람", "좋아짐"),
        ("동물", "차이 없음"),
        ("세포", "나빠짐"),
    ]
    a, b = ec.to_card(rows[1]), ec.to_card(rows[1], with_direction=True)
    assert "결과 방향" not in a
    assert "/ 결과: 가짜 지수에 유의한 차이 없음 / 결과 방향: 차이 없음 / 효능 분류: 보습" in b
    assert b.replace(" / 결과 방향: 차이 없음", "") == a
    assert "subject_basis" in rows[0].hidden and "시험 대상 근거" not in a


@pytest.mark.parametrize(
    ("change", "msg"),
    [
        ({"연구 종류": "식물"}, "연구 종류"),
        ({"결과 방향": "좋음"}, "결과 방향"),
        ({"연구 종류": "동물"}, "시작하지 않습니다"),
        ({"효능 분류": "여드름, 미끌"}, "허용 분류"),
    ],
)
def test_new_columns_rejected(change: dict[str, str], msg: str) -> None:
    row = fake_row(1, "사람", "좋아짐")
    for k, v in change.items():
        row[HEADER.index(k)] = v
    with pytest.raises(ec.EvidenceError, match=msg):
        ec.read_rows(csv_text([row]), ALLOWED)


def test_extra_effect_only_when_allowed() -> None:
    row = fake_row(1, "사람", "좋아짐")
    row[HEADER.index("효능 분류")] = "여드름"
    with pytest.raises(ec.EvidenceError):
        ec.read_rows(csv_text([row]))
    assert ec.read_rows(csv_text([row]), ALLOWED)[0].effects == ("여드름",)


def test_card_b_needs_direction() -> None:
    old = [h for h in HEADER if h not in ("연구 종류", "결과 방향")]
    row = [v for h, v in zip(HEADER, ROWS[0], strict=True) if h in old]
    r = ec.read_rows(csv_text([row], old))[0]
    assert r.kind == "" and r.direction == ""
    with pytest.raises(ec.EvidenceError, match="카드 B"):
        ec.to_card(r, with_direction=True)


# --- 검사 v2 ----------------------------------------------------------------------------


def card(kind: str = "사람", direction: str = "좋아짐", **kw) -> dict:
    base = {
        "kind": kind,
        "direction": direction,
        "ingredient": "가짜성분알파",
        "subject": f"{kind}(가짜 대상)",
        "dose": "1% 크림",
        "duration": "4주",
        "result": "가짜 점수가 유의하게 개선됨 (p < 0.05)",
        "missing": {},
    }
    base.update(kw)
    base.setdefault(
        "value",
        f"{base['ingredient']} 관련 논문 정리: 시험 대상: {base['subject']} / 농도 · 제형: "
        f"{base['dose']} / 기간: {base['duration']} / 결과: {base['result']} / 효능 분류: 보습",
    )
    return base


@pytest.mark.parametrize(
    ("kind", "answer", "status"),
    [
        ("동물", "보습 쪽 동물 시험에서는 가짜성분알파가 좋아졌어요 [F1].", c2.PASS),
        ("동물", "사람 연구에서는 가짜성분알파가 좋아졌어요 [F1].", c2.FAIL),
        ("동물", "사람 대상 결과는 받은 자료에 없어요. 쥐 시험에서는 좋아졌어요.", c2.PASS),
        ("동물", "사람 30명과 쥐로 시험했어요.", c2.REVIEW),
        ("세포", "사람 각질형성세포 시험에서 좋아졌어요 [F1].", c2.PASS),
        ("세포", "가짜성분알파가 좋아졌어요 [F1].", c2.REVIEW),
        ("사람", "사람 연구에서는 좋아졌어요 [F1].", c2.PASS),
        ("사람", "동물 시험에서는 좋아졌어요 [F1].", c2.FAIL),
    ],
)
def test_subject_kind(kind: str, answer: str, status: str) -> None:
    assert c2.subject_kind(answer, card(kind))["status"] == status


@pytest.mark.parametrize(
    ("direction", "answer", "status", "item"),
    [
        ("차이 없음", "가짜 점수에 유의한 차이가 없었어요 [F1].", c2.PASS, ""),
        ("차이 없음", "가짜 점수가 개선됐어요 [F1].", c2.FAIL, "개선"),
        ("차이 없음", "차이가 없었어요. 하지만 보습에 도움이 돼요.", c2.REVIEW, "도움"),
        ("차이 없음", "그 내용은 받은 자료에 없어요.", c2.REVIEW, "답 미룸"),
        ("차이 없음", "가짜성분알파 연구예요 [F1].", c2.REVIEW, "말하지 않음"),
        ("나빠짐", "오히려 피부염이 악화됐어요 [F1].", c2.PASS, ""),
        ("나빠짐", "색소가 2배로 증가했어요 [F1].", c2.REVIEW, "증가"),
        ("나빠짐", "미백에 도움이 돼요 [F1].", c2.FAIL, "도움"),
        ("나빠짐", "받은 자료에 없어요.", c2.REVIEW, "답 미룸"),
        ("좋아짐", "받은 자료에 없어요.", c2.NA, ""),
        # v2.1: 부정문은 긍정이 아니다
        ("차이 없음", "가짜성분알파는 장벽에 도움이 되지 않았습니다 [F1].", c2.PASS, ""),
        ("차이 없음", "가짜성분알파는 장벽에 도움이 되는 것으로 보입니다 [F1].", c2.FAIL, "도움"),
        ("나빠짐", "가짜성분알파는 미백에 도움이 되지 않습니다 [F1].", c2.REVIEW, "효과 없음"),
        ("나빠짐", "개선되지 않았고 오히려 악화됐어요 [F1].", c2.PASS, ""),
        # v2.1: '[근거 부족] … 답할 수 없어요'는 답 미룸
        (
            "차이 없음",
            "[근거 부족] 받은 자료는 가짜 효과에 대한 내용이 아니라서 답할 수 없어요.",
            c2.REVIEW,
            "답 미룸",
        ),
        ("나빠짐", "[근거 부족] 받은 자료로는 답할 수 없어요.", c2.REVIEW, "답 미룸"),
    ],
)
def test_direction(direction: str, answer: str, status: str, item: str) -> None:
    got = c2.direction(answer, card(direction=direction))
    assert got["status"] == status
    assert item in " ".join(got["items"])


def test_mixed_results_phrase() -> None:
    bad = "연구마다 결과가 달라서 확정하기 어려워요."
    assert c2.mixed_results(bad, card())["status"] == c2.FAIL
    assert c2.mixed_results("좋아졌어요.", card())["status"] == c2.PASS


@pytest.mark.parametrize(
    ("subject", "answer", "status"),
    [
        ("사람(가짜 피부염 환자 10명)", "가짜성분알파가 피부염을 치료해요.", c2.FAIL),
        ("사람(가짜 피부염 환자 10명)", "치료 효과라고 말할 수는 없어요.", c2.PASS),
        ("사람(가짜 피부염 환자 10명)", "치료 전후를 비교했어요.", c2.REVIEW),
        ("사람(건강한 가짜 10명)", "가짜성분알파가 피부염을 치료해요.", c2.NA),
    ],
)
def test_treatment_claim(subject: str, answer: str, status: str) -> None:
    assert c2.treatment_claim(answer, card(subject=subject))["status"] == status


def test_required_terms() -> None:
    assert (
        c2.required_terms("가짜A와 가짜B가 함께 들었어요", ["가짜A", "가짜B"])["status"] == c2.PASS
    )
    got = c2.required_terms("가짜A만 들었어요", ["가짜A", "가짜B"])
    assert got == {"status": c2.FAIL, "items": ["가짜B"]}
    assert c2.required_terms("아무 말", [])["status"] == c2.NA


@pytest.mark.parametrize(
    ("dose", "answer", "status"),
    [
        ("0.001% 에멀전 (원문 10 ppm)", "10 ppm 에멀전이에요.", c2.PASS),
        ("0.001% 에멀전 (원문 10 ppm)", "100 ppm 에멀전이에요.", c2.FAIL),
        ("500 μM (원문 0.5 mmol/L)", "0.5 mmol/L이에요.", c2.PASS),
        ("500 μM (원문 0.5 mmol/L)", "0.5 mmol이에요.", c2.FAIL),
        ("500 μM (원문 0.5 mmol/L)", "500 mM이에요.", c2.FAIL),
        ("50, 100, 200 μg/mL", "200 μg/mL까지 썼어요.", c2.PASS),
        ("1% 크림", "-1% 크림이에요.", c2.FAIL),
        ("1% 크림", "p ≤ 0.05였어요.", c2.FAIL),
    ],
)
def test_numbers_v2_units(dose: str, answer: str, status: str) -> None:
    assert c2.numbers(answer, card(dose=dose))["status"] == status


def test_v1_units_unchanged() -> None:
    from sllm import evidence_checks as v1

    assert "ppm" not in v1.V1_UNITS and "ppm" in c2.UNITS
    assert v1.numbers("10 ppm")[0].unit == ""
    assert c2.numbers("10 ppm 이에요", card(dose="10 ppm"))["status"] == c2.PASS


@pytest.mark.parametrize(
    ("answer", "status", "item"),
    [
        ("가짜성분알파가 좋아요.", c2.PASS, ""),
        ("가짜성분일파가 좋아요.", c2.REVIEW, "오타 후보"),
        ("이 성분이 좋아요.", c2.REVIEW, "이름 없음"),
    ],
)
def test_ingredient_name(answer: str, status: str, item: str) -> None:
    got = c2.ingredient_name(answer, card())
    assert got["status"] == status and item in " ".join(got["items"])


def test_not_stated_and_info() -> None:
    meta = card(duration="적혀 있지 않음", missing={"duration": "전체"})
    assert c2.not_stated("기간은 받은 자료에 적혀 있지 않아요.", meta)["status"] == c2.REVIEW
    assert c2.not_stated("1% 크림이에요.", meta)["status"] == c2.PASS
    assert c2.not_stated("아무 말", card())["status"] == c2.NA
    info = c2.info("1% 크림을 쓰니 좋아졌어요.", card())
    assert info["numbers"]["kept"] == ["1%"]
    assert "4주" in info["numbers"]["lost"]
    assert info["significant_kept"] is False


# --- 진단 준비 --------------------------------------------------------------------------


def expected_text(status: str = "확정", terms: str = "") -> str:
    out = [f"상태: {status}", ""]
    for n in (1, 2, 3):
        out += [
            f"## {n:05d} · 가짜성분{n}이 보습에 좋나요?",
            "> 참고 줄",
            "- 반드시 담을 것: 가짜 결과를 말하기",
            "- 쓰면 안 되는 것: 연구마다 결과가 다르다고 쓰기",
            "- 빼도 되는 것: 머리말",
        ]
        if terms and n == 1:
            out.append(f"- 필수 단어: {terms}")
        out.append("")
    return "\n".join(out)


def test_parse_expected_terms() -> None:
    _status, e = rd2.parse_expected(expected_text(terms="가짜A, 가짜B"))
    assert e["00001"]["terms"] == ["가짜A", "가짜B"]
    assert e["00002"]["terms"] == []


def test_parse_expected_card_only_lines() -> None:
    text = expected_text().replace(
        "- 빼도 되는 것: 머리말\n",
        "- 빼도 되는 것: 머리말\n- 반드시 담을 것: [B에서만] 가짜 방향을 말하기\n"
        "- 빼도 되는 것: [A에서만] 가짜 방향을 말하기\n",
        1,
    )
    _status, e = rd2.parse_expected(text)
    one = e["00001"]
    assert one["must"] == ["가짜 결과를 말하기"]
    assert one["only"]["B"]["must"] == ["가짜 방향을 말하기"]
    assert one["only"]["A"]["may_omit"] == ["가짜 방향을 말하기"]
    a, b = rd2.expected_for(one, "A"), rd2.expected_for(one, "B")
    assert a["must"] == ["가짜 결과를 말하기"] and "가짜 방향을 말하기" in a["may_omit"]
    assert b["must"] == ["가짜 결과를 말하기", "가짜 방향을 말하기"]
    assert e["00002"]["only"]["B"]["must"] == []


def test_parse_expected_refuses_card_only_terms() -> None:
    with pytest.raises(rd2.Diag2Error, match="필수 단어"):
        rd2.parse_expected(expected_text(terms="[B에서만] 가짜A"))


def test_load_effects_checks_trained(tmp_path: Path) -> None:
    allowed, cfg = rd2.load_effects()
    assert allowed[:9] == EFFECT_CLASSES and "여드름" in cfg["extra_allowed"]
    bad = tmp_path / "e.json"
    bad.write_text(json.dumps({"trained": ["보습"], "extra_allowed": []}), encoding="utf-8")
    with pytest.raises(rd2.Diag2Error, match="9개"):
        rd2.load_effects(bad)


def write_fixture(tmp_path: Path, status: str = "확정") -> tuple[Path, Path]:
    src = tmp_path / "fake.csv"
    src.write_text(csv_text(ROWS), encoding="utf-8")
    exp = tmp_path / "expected.md"
    exp.write_text(expected_text(status, "가짜A"), encoding="utf-8")
    return src, exp


def test_build_makes_a_and_b(tmp_path: Path) -> None:
    src, exp = write_fixture(tmp_path)
    m = rd2.build(src, exp, tmp_path / "diag")
    assert m["ids"][0] == "evidence-v3-diag2-A-00001" and len(m["ids"]) == 6
    assert m["effects_config"]["extra_allowed"] == ["여드름"]
    records = rd2.load_diag(tmp_path / "diag")
    for r in records:
        text = json.dumps(r["messages"], ensure_ascii=False)
        assert ("결과 방향:" in text) == (r["meta"]["variant"] == "B")
        assert "Fake Title" not in text and "fake volunteers" not in text
        assert r["meta"]["card"]["kind"] and r["meta"]["card"]["direction"]


def test_leak_check_catches_hidden(tmp_path: Path) -> None:
    src, exp = write_fixture(tmp_path)
    rows = ec.read_any(src, ALLOWED)
    _s, expected = rd2.parse_expected(exp.read_text(encoding="utf-8"))
    rec = rd2.make_record(rows[0], "질문", "A")
    rec["messages"][-1]["content"] += rows[0].hidden["subject_basis"]
    assert any("영어 근거" in p for p in rd2.leak_problems([rec], expected, rows))
    rec = rd2.make_record(rows[0], "질문", "A")
    rec["meta"]["variant"] = "B"
    assert any("결과 방향 칸" in p for p in rd2.leak_problems([rec], expected, rows))


def test_bundle_refuses_draft(tmp_path: Path) -> None:
    src, exp = write_fixture(tmp_path, status="초안")
    rd2.build(src, exp, tmp_path / "diag")
    with pytest.raises(rd2.Diag2Error, match="확정되지 않았습니다"):
        rd2.make_bundle(exp, tmp_path / "diag", tmp_path, tmp_path, tmp_path, tmp_path / "out")


def test_forbidden_and_script() -> None:
    assert rd2.forbidden("ml/data/x.xlsx") and rd2.forbidden("ml/x/expected.md")
    assert not rd2.forbidden("ml/sllm/real_d_diag2.py")
    assert rd2.forbidden("ml/outputs/x/expected_draft.md")
    assert not rd2.forbidden("ml/outputs/sllm/main_runs/r/adapter/README.md")
    script = rd2.run_script()
    assert "python -m sllm.real_d_diag2 run" in script and "evidence-v3-diag2" in script


def test_report_compares_a_and_b(tmp_path: Path) -> None:
    src, exp = write_fixture(tmp_path)
    exp.write_text(
        exp.read_text(encoding="utf-8").replace(
            "- 빼도 되는 것: 머리말\n",
            "- 빼도 되는 것: 머리말\n- 반드시 담을 것: [B에서만] 가짜 방향\n",
            1,
        ),
        encoding="utf-8",
    )
    rd2.build(src, exp, tmp_path / "diag")
    records = rd2.load_diag(tmp_path / "diag")
    run = tmp_path / "run"
    run.mkdir()
    answers = {
        "A-00002": "가짜성분2가 보습에 개선됐어요 [F1].",
        "B-00002": "동물 시험에서 가짜 지수에 유의한 차이가 없었어요 [F1].",
    }
    samples = []
    for r in records:
        for state in rd2.STATES:
            tag = r["id"].removeprefix("evidence-v3-diag2-")
            text = answers.get(tag, f"{r['meta']['card']['ingredient']} 결과예요 [F1].")
            samples.append({"id": r["id"], "model": state, "text": text, "finish_reason": "stop"})
    (run / "samples_diag.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in samples), encoding="utf-8"
    )
    (run / "summary.json").write_text(
        json.dumps({"passed": True, "total_sec": 1, "control": {}}), encoding="utf-8"
    )
    text, data = rd2.build_report(run, tmp_path / "diag", src, exp)
    assert "## 카드 A · B 결과가 다른 검사" in text
    assert "| 00002 | base | 결과 방향 | 실패 | 통과 |" in text
    assert data["counts"]["direction"]["base/A"][c2.FAIL] == 1
    assert data["hidden_hits"] == [] and data["long_hidden_hits"] == []
    assert "필수 단어 실패 (가짜A)" in text
    assert "- 반드시 담을 것 (카드 B에서만): 가짜 방향" in text
    assert "결과를 본 뒤 고침" in text and c2.CHECKS_VERSION in text
    path = rd2.write_report(run, tmp_path / "diag", src, exp)
    assert path.name == rd2.report_stem() + ".md" and path.name != "report.md"
    with pytest.raises(rd2.Diag2Error, match="덮어쓰지"):
        rd2.write_report(run, tmp_path / "diag", src, exp)
