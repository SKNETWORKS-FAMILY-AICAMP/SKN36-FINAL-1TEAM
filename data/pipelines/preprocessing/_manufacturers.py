# 09_manufacturers가 쓰는 순수 함수 — 데이터 없이 테스트할 수 있게 따로 둠
#   (tests/test_manufacturers.py)
# 2026-12-23 이슈 #40: 공식 홈페이지·식약처 명단으로 확인하고
#   데이터 담당이 승인한 결과를 자동 결과에 적용
import re

from _common import require

CONFIRM_COLS = [
    "업체",
    "처리",
    "이유",
    "사업자번호",
    "번호 출처",
    "공개 MOQ",
    "MOQ 조건",
    "가능 제형",
    "문의 URL",
    "확인일",
    "메모",
]
# 번호가 빈칸인 업체의 false는 '미등록'이 아니라 '모름' → 조건 칸 앞에 표시
UNCONFIRMED = (
    "[제조업 등록·CGMP 미확인: 홈페이지에 번호가 없어 "
    "식약처 명단과 같은 업체인지 확인 필요 · false는 모름] "
)


def apply_confirmation(rows, review, confirm, industries, cgmp_numbers):
    """확인 결과를 적용해 (유지 행, 검수 행, 제외 행)을 돌려줌.

    업체 목록이 자동 결과와 정확히 같아야 한다. 제조업 등록·CGMP는 확인 결과에 적지 않고
    식약처 명단으로 판정한다.
    """
    require(confirm and list(confirm[0]) == CONFIRM_COLS, "확인 결과 파일의 열이 다름")
    by_name = {c["업체"].strip(): c for c in confirm}
    names = [r["name"] for r in rows]
    require(len(by_name) == len(confirm), "확인 결과에 같은 업체가 두 번 있음")
    require(
        set(by_name) == set(names),
        ("확인 결과와 원본의 업체 목록이 다름", sorted(set(by_name) ^ set(names))),
    )
    kept, checked, excluded = [], [], []
    for row, rev in zip(rows, review, strict=True):
        c = {k: (v or "").strip() for k, v in by_name[row["name"]].items()}
        biz = c["사업자번호"]
        require(c["처리"] in ("유지", "제외"), ("처리 값은 유지·제외만", c["처리"]))
        require(re.fullmatch(r"\d{10}|", biz), "사업자번호는 숫자 10자리 또는 빈칸")
        if c["처리"] == "제외":
            require(c["이유"], "제외 이유가 없음")
            excluded.append(
                {
                    "업체": row["name"],
                    "원본 파일": rev["원본 파일"],
                    "사업자번호": biz,
                    "이유": c["이유"],
                    "확인일": c["확인일"],
                }
            )
            continue
        require(re.fullmatch(r"[1-9]\d*|", c["공개 MOQ"]), "공개 MOQ는 0보다 큰 숫자 또는 빈칸")
        require(c["번호 출처"], "번호 출처가 없음")
        registered = bool(biz) and "화장품제조" in industries.get(biz, set())
        require(registered or not biz, "유지 업체의 사업자번호가 식약처 화장품제조 명단에 없음")
        cgmp = bool(biz) and biz in cgmp_numbers
        kept.append(
            {
                **row,
                "biz_no": biz,
                "mfds_registered": str(registered).lower(),
                "cgmp": str(cgmp).lower(),
                "public_moq": c["공개 MOQ"],
                "moq_condition": ("" if biz else UNCONFIRMED) + c["MOQ 조건"],
                "formulations": c["가능 제형"],
                "official_inquiry_url": c["문의 URL"],
                "checked_at": c["확인일"],
            }
        )
        checked.append(
            {
                **rev,
                "사업자번호": biz,
                "번호 출처": c["번호 출처"],
                "제조업 등록": registered,
                "CGMP": cgmp,
                "공개 MOQ": c["공개 MOQ"] or "확인 필요",
                "확인 사항": c["메모"],
            }
        )
    return kept, checked, excluded
