"""제조사 확인 결과 적용(이슈 #40) 테스트. 업체명·번호는 모두 가짜 값."""

import pytest
from _common import CheckError
from _manufacturers import (
    CONFIRM_COLS,
    MOQ_UNCHECKED,
    UNCONFIRMED,
    add_confirmed,
    add_serum,
    apply_confirmation,
)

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


def test_unconfirmed_companies_stay_with_their_type():
    kept, review, others = run(
        ["업체 A", "업체 B", "업체 C"],
        [
            confirm(
                "업체 B",
                처리="제외",
                이유="중개·협업 업체 · 공식 이름은 업체 D",
                사업자번호=SELLER,
            ),
            confirm("업체 A"),
            confirm("업체 C", 처리="제외", 이유="사업자번호 미확인", 사업자번호=""),
        ],
    )
    assert [(r["name"], r["vendor_type"], r["mfds_registered"]) for r in kept] == [
        ("업체 A", "제조사", "true"),
        ("업체 D", "중개·협업", "false"),
        ("업체 C", "확인 필요", "false"),
    ]
    assert kept[1]["moq_condition"] == MOQ_UNCHECKED + "전"
    assert kept[2]["moq_condition"] == UNCONFIRMED + MOQ_UNCHECKED + "전"
    assert [r["업체"] for r in review] == ["업체 A", "업체 D", "업체 C"]
    assert [r["업체"] for r in others] == ["업체 B", "업체 C"]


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
        [confirm("업체 A", 처리="제외", 이유="모르는 이유")],
        [confirm("업체 A", 사업자번호="111-11-11111")],
        [confirm("업체 A", 사업자번호=SELLER)],
        [confirm("업체 A", **{"공개 MOQ": "0"})],
        [confirm("업체 A", **{"번호 출처": ""})],
    ],
)
def test_bad_confirmation_stops(confirmed):
    with pytest.raises(CheckError):
        run(["업체 A"], confirmed)


def add(existing, additions):
    rows = [{"name": n, "biz_no": b} for n, b in existing]
    return add_confirmed(
        rows, [{"업체": n} for n, _ in existing], additions, "b.csv", INDUSTRIES, {MAKER}
    )


def test_added_makers_go_last_with_registry_flags():
    rows, review = add([("업체 A", SELLER)], [confirm("업체 B", **{"MOQ 조건": "문의 필요"})])
    assert [r["name"] for r in rows] == ["업체 A", "업체 B"]
    added = rows[1]
    assert (added["vendor_type"], added["mfds_registered"], added["cgmp"]) == (
        "제조사",
        "true",
        "true",
    )
    assert (added["public_moq"], added["moq_condition"]) == ("", "문의 필요")
    assert review[1]["원본 파일"] == "b.csv"


@pytest.mark.parametrize(
    ("existing", "added"),
    [
        (("업체 A", ""), confirm("업체 A")),
        (("업체 A", MAKER), confirm("업체 B")),
        (("업체 A", ""), confirm("업체 B", 사업자번호="")),
        (("업체 A", ""), confirm("업체 B", 사업자번호="  ")),
        (("업체 A", ""), confirm("업체 B", 사업자번호=SELLER)),
        (("업체 A", ""), confirm("업체 B", 처리="제외", 이유="중개·협업 업체")),
    ],
)
def test_bad_addition_stops(existing, added):
    with pytest.raises(CheckError):
        add([existing], [added])


@pytest.mark.parametrize(
    "name",
    ["(주)업체 A", "주식회사 업체 A", "㈜업체A", "업체\u3000Ａ", "업체-A", "업체 a", "업체 A (유)"],
)
def test_same_company_in_another_spelling_stops(name):
    with pytest.raises(CheckError):
        add([("업체 A", "")], [confirm(name)])


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("토너·에센스·크림", "토너·에센스·크림·세럼"),
        ("앰플", "앰플·세럼"),
        ("에센스·세럼", "에센스·세럼"),
        ("토너·크림", "토너·크림"),
        ("앰플 마스크", "앰플 마스크"),
        ("", ""),
    ],
)
def test_essence_and_ampoule_makers_are_also_serum_makers(before, after):
    assert add_serum(before) == after
