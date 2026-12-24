"""제조사 확인 결과 적용(이슈 #40) 테스트. 업체명·번호는 모두 가짜 값."""

import pytest
from _common import CheckError
from _manufacturers import CONFIRM_COLS, UNCONFIRMED, apply_confirmation

MAKER, SELLER = "1111111111", "2222222222"
INDUSTRIES = {MAKER: {"화장품제조", "화장품책임판매"}, SELLER: {"화장품책임판매"}}


def base(*names):
    rows = [
        {
            "name": n,
            "biz_no": "",
            "mfds_registered": "false",
            "cgmp": "false",
            "public_moq": "100",
            "moq_condition": "전",
            "formulations": "",
            "official_inquiry_url": "https://old.test/",
            "checked_at": "2026-12-16",
        }
        for n in names
    ]
    return rows, [{"업체": n, "원본 파일": "a.csv"} for n in names]


def confirm(name, **values):
    row = dict.fromkeys(CONFIRM_COLS, "")
    row.update(
        {
            "업체": name,
            "처리": "유지",
            "사업자번호": MAKER,
            "번호 출처": "공식 홈페이지",
            "문의 URL": "https://new.test/",
            "확인일": "2026-12-23",
        }
    )
    return {**row, **values}


def run(names, confirmed, cgmp=()):
    return apply_confirmation(*base(*names), confirmed, INDUSTRIES, set(cgmp))


def test_confirmed_values_replace_and_registry_decides_flags():
    kept, review, excluded = run(
        ["업체 A"], [confirm("업체 A", **{"공개 MOQ": "500", "가능 제형": "토너"})], [MAKER]
    )
    assert kept[0]["biz_no"] == MAKER
    assert (kept[0]["mfds_registered"], kept[0]["cgmp"]) == ("true", "true")
    assert (kept[0]["public_moq"], kept[0]["formulations"]) == ("500", "토너")
    assert kept[0]["official_inquiry_url"] == "https://new.test/"
    assert kept[0]["checked_at"] == "2026-12-23"
    assert review[0]["제조업 등록"] is True and excluded == []


def test_excluded_company_is_removed_and_logged():
    kept, review, excluded = run(
        ["업체 A", "업체 B"],
        [confirm("업체 B", 처리="제외", 이유="중개", 사업자번호=SELLER), confirm("업체 A")],
    )
    assert [r["name"] for r in kept] == [r["업체"] for r in review] == ["업체 A"]
    assert [(r["업체"], r["이유"]) for r in excluded] == [("업체 B", "중개")]


def test_missing_number_is_marked_unknown_and_empty_moq_stays_empty():
    kept, review, _ = run(["업체 A"], [confirm("업체 A", 사업자번호="", **{"MOQ 조건": "협의"})])
    assert kept[0]["moq_condition"] == UNCONFIRMED + "협의"
    assert kept[0]["mfds_registered"] == "false" and kept[0]["public_moq"] == ""
    assert review[0]["공개 MOQ"] == "확인 필요"


@pytest.mark.parametrize(
    "confirmed",
    [
        [],
        [confirm("업체 B")],
        [confirm("업체 A"), confirm("업체 A")],
        [confirm("업체 A"), confirm("업체 B")],
        [confirm("업체 A", 처리="보류")],
        [confirm("업체 A", 처리="제외")],
        [confirm("업체 A", 사업자번호="111-11-11111")],
        [confirm("업체 A", 사업자번호=SELLER)],
        [confirm("업체 A", **{"공개 MOQ": "0"})],
        [confirm("업체 A", **{"번호 출처": ""})],
    ],
)
def test_bad_confirmation_stops(confirmed):
    with pytest.raises(CheckError):
        run(["업체 A"], confirmed)
