# 09_manufacturers가 쓰는 순수 함수 — 데이터 없이 테스트할 수 있게 따로 둠
#   (tests/test_manufacturers.py)
# 2026-12-23 이슈 #40: 공식 홈페이지·식약처 명단으로 확인하고
#   데이터 담당이 승인한 결과를 자동 결과에 적용
import re
import unicodedata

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
# 제조사로 확인되지 않은 곳의 MOQ는 확인 과정에서 다시 보지 않은 자동 수집 값
MOQ_UNCHECKED = "[MOQ는 확인 전 공개값] "
UNCONFIRMED = (
    "[제조업 등록·CGMP 미확인: 홈페이지에 번호가 없어 "
    "식약처 명단과 같은 업체인지 확인 필요 · false는 모름] "
)

# 확인 결과에서 '제외'였던 곳도 구분을 붙여 넣음(2026-12-23 사용자 결정).
# 제조사 추천에는 '제조사'만 쓰고, '중개·협업'은 파트너로 따로 보여 줌
VENDOR_TYPES = {
    "중개·협업 업체": "중개·협업",
    "식약처 명단상 제조업 아님": "제조업 아님",
    "사업자번호 미확인": "확인 필요",
}

LEGAL_FORMS = re.compile(r"\(주\)|주식회사|\(유\)|유한회사|농업회사법인")
# 공개 제형 '에센스'·'앰플'은 세럼으로 봄(10이 제품을 나누는 _matching.SERUM_NAME과 같은 기준)
SERUM_WORDS = {"에센스", "앰플"}


def company_key(name: str) -> str:
    """같은 회사의 표기 차이(법인 표기·공백·기호·전각·대소문자)를 없앤 비교용 이름."""
    plain = LEGAL_FORMS.sub("", unicodedata.normalize("NFKC", name or ""))
    return re.sub(r"[\W_]", "", plain).lower()


def add_serum(formulations: str) -> str:
    """에센스·앰플을 만드는 곳에 '세럼'을 더함. 제조사 추천이 낱말 '세럼'으로 찾기 때문."""
    names = [name.strip() for name in formulations.split("·")]
    if "세럼" in names or not SERUM_WORDS & set(names):
        return formulations
    return f"{formulations}·세럼"


def apply_confirmation(rows, review, confirm, industries, cgmp_numbers):
    """확인 결과를 적용해 (전체 행, 검수 행, 제조사로 확인되지 않은 곳)을 돌려줌.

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
            reason, _, official = c["이유"].partition(" · 공식 이름은 ")
            require(reason in VENDOR_TYPES, ("구분을 정할 수 없는 이유", c["이유"]))
            condition = re.sub(r"^\[제조업 등록·CGMP 미확인:[^\]]*\]\s*", "", row["moq_condition"])
            kept.append(
                {
                    **row,
                    "name": official or row["name"],
                    "vendor_type": VENDOR_TYPES[reason],
                    "biz_no": biz,
                    "mfds_registered": str("화장품제조" in industries.get(biz, set())).lower(),
                    "cgmp": str(biz in cgmp_numbers).lower(),
                    "moq_condition": ("" if biz else UNCONFIRMED)
                    + (MOQ_UNCHECKED if row["public_moq"] else "")
                    + condition,
                    "checked_at": c["확인일"],
                }
            )
            checked.append(
                {
                    **rev,
                    "업체": official or row["name"],
                    "사업자번호": biz,
                    "확인 사항": c["이유"],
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
                "vendor_type": "제조사",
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


def add_confirmed(
    rows: list[dict],
    review: list[dict],
    additions: list[dict[str, str]],
    origin: str,
    industries: dict[str, set[str]],
    cgmp_numbers: set[str],
) -> tuple[list[dict], list[dict]]:
    """공식 홈페이지로 확인한 새 제조사를 맨 뒤에 붙여 (전체 행, 검수 행)을 돌려줌.

    앞 업체의 순서(DB 자동 번호)는 바뀌지 않는다. 새 업체는 사업자번호가 꼭 있어야 하고,
    이미 있는 업체와 이름(표기 차이 무시)·번호가 겹치면 멈춘다.
    """
    require(all(a["처리"] == "유지" for a in additions), "추가 업체의 처리는 유지만")
    require(
        all((a["사업자번호"] or "").strip() for a in additions), "추가 업체에 사업자번호가 없음"
    )
    base = [{"name": a["업체"].strip()} for a in additions]
    origins = [{"업체": b["name"], "원본 파일": origin} for b in base]
    added, checked, _ = apply_confirmation(base, origins, additions, industries, cgmp_numbers)
    names = [company_key(r["name"]) for r in rows + added]
    numbers = [r["biz_no"] for r in rows + added if r["biz_no"]]
    for label, values in (("이름", names), ("사업자번호", numbers)):
        require(len(values) == len(set(values)), ("이미 있는 업체와 겹침", label))
    return rows + added, review + checked
