"""자동으로 뽑은 논문 문장 중 근거로 쓸 수 없는 문장을 가려낸다.

수집 단계는 이름의 일부만 맞아도 문장을 뽑는다. 그래서 고분자 PLGA(lactic-co-glycolic acid)가
글라이콜릭애씨드의 근거로 들어오는 식의 오탐이 있다. 근거는 한 문장씩
따로 전달되므로, 앞 문장을 봐야 어떤 성분인지 알 수 있는 문장('It also…')도 함께 빠진다.
사람 검수를 대신하지 않으며, 남은 문장이 정확하다는 뜻도 아니다.
"""

import re
from dataclasses import dataclass

# 논문 본문이 아니라 키워드 줄이나 표를 한 줄로 이어 붙인 것
NOT_PROSE = re.compile(r"\bkeywords?\s*:|(?:[−–+-]\s+){5,}", re.IGNORECASE)
# 제조·측정 방법 설명. 'hydration'이 보습으로 잡히지만 효능 근거가 아니다.
METHOD_ONLY = re.compile(
    r"\b(?:film|layer)\W+hydration\b|\bhydration\W+(?:method|technique|solvent)\b"
    r"|\brequiring washout\b",
    re.IGNORECASE,
)
# 선크림은 서비스 범위 밖이라 선크림·자외선 차단 필터를 다룬 문장은 지우지 않고 뒤로 미룬다.
# 세럼·크림 성분이 자외선 손상을 줄이는 기능(UV_CARE)은 미루지 않는다.
SUNSCREEN = re.compile(
    r"\bsun[-‐‑ ]?(?:screen|block)|\bSPF\s?\d*\b|\bsun[-‐‑ ]protection[-‐‑ ](?:factor|cream)"
    r"|\bUV[AB]?[-‐‑ ]filter",
    re.IGNORECASE,
)
# 선크림이 나와도 그 성분의 이야기인 표현. 지운 뒤에도 선크림이 남으면 선크림 문장으로 본다.
SUNSCREEN_ASIDE = re.compile(
    r"\balong with (?:a )?sunscreen|\s\+ sunscreen"
    r"|\bUV filters cannot|\bsunscreen[-‐‑]compatible",
    re.IGNORECASE,
)
# 자외선으로 생긴 손상을 줄이는 기능. 자료의 '자외선' 분류는 대부분 선크림 문장이라 글에서 찾는다.
UV_CARE = re.compile(
    r"\b(?:UV[AB]?|ultraviolet)\b.{0,20}?\b(?:induced|protect\w*|damag\w*)"
    r"|\bphoto[-‐‑]?(?:ag(?:e?ing|ed)|damag\w*|protect\w*)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NameRule:
    """`other`(이름이 비슷한 다른 물질)를 지운 뒤에도 `name`이 남아야 그 성분의 문장이다."""

    name: re.Pattern[str]
    other: re.Pattern[str] | None = None


def _rule(name: str, other: str | None = None) -> NameRule:
    return NameRule(
        name=re.compile(name, re.IGNORECASE),
        other=re.compile(other, re.IGNORECASE) if other else None,
    )


# INCI → 규칙. 전체 문장에서 오탐을 확인한 성분만 둔다. 없는 성분은 이름을 검사하지 않는다.
# 논문마다 하이픈 글자가 달라(‐, ‑, -) 이름 사이는 \W로 비교한다.
NAME_RULES = {
    # PLLA(필러 고분자)·PLGA·유산균
    "LACTIC ACID": _rule(
        r"\blactic acid\b|\blactates?\b",
        r"\bpoly\W*(?:[dl]\W*){0,2}lactic\W+acid|\blactic acid bacteri\w*",
    ),
    "GLYCOLIC ACID": _rule(r"\bglycolic acid\b|\bglycolate\b", r"\bco\W*glycolic\W+acid"),
    # 같은 PHA 계열이지만 다른 성분인 락토바이오닉애씨드 문장이 대부분이다. GCL은 논문의 줄임말
    "GLUCONOLACTONE": _rule(r"\bgluconolactone\b|\bGCL\b"),
    # 세정제에 쓰는 계면활성제
    "BETAINE": _rule(r"\bbetaine\b", r"\b(?:coc|laur)\w*\W+betaine"),
    # 몸속 신호 물질·수용체 이야기는 바르는 아데노신의 근거가 아니다
    "ADENOSINE": _rule(
        r"\badenosine\b",
        r"\badenosine\W+(?:(?:mono|di|tri)phosphate|A\W?[123]\w?\b|receptor|signal\w*|pathway"
        r"|deaminase)|\bA\W?2\W?A\W+adenosine|\(methylthio\)\W?adenosine",
    ),
    # 몸속 효소
    "GLUTATHIONE": _rule(
        r"\bglutathione\b",
        r"\bglutathione\W+(?:S\W+)?(?:peroxid\w*|reductase|transferase|synth\w*)",
    ),
    "GLYCERIN": _rule(r"\bglycerin\w?\b|\bglycerol\b", r"\bpoly\W*glycerol"),
    # 피부 지질이 아닌 다른 콜레스테롤 화합물과 혈중 콜레스테롤
    "CHOLESTEROL": _rule(
        r"\bcholesterol\b",
        r"\bglucosyl\W+cholesterol|\bcholesterol(?:\W+sul(?:ph|f)ate|[-‐‑]free)"
        r"|\b(?:total|serum|blood|plasma|[LH]DL|lipoprotein)\W+cholesterol"
        r"|\b(?:serum|blood|plasma)\W+levels?\W+of\W+cholesterol",
    ),
    "RETINOL": _rule(r"\bretinol\b|\bvitamin A\b", r"\bretinol\W+(?:propionate|palmitate|acetate)"),
    # 알부틴과 알파-알부틴은 다른 성분
    "ARBUTIN": _rule(r"\barbutin\b", r"(?:α|\balpha)\W*arbutin"),
    "ALPHA-ARBUTIN": _rule(r"(?:α|\balpha)\W*arbutin"),
    # 같은 감초에서 얻지만 다른 물질인 글라브리딘·감초추출물 문장이 대부분이다
    "DIPOTASSIUM GLYCYRRHIZATE": _rule(r"\bdipotassium\W+glycyrrhi\w+"),
    # 보습인자(NMF)·유산균 배양물 일반 이야기, 다른 아연 성분
    "SODIUM PCA": _rule(
        r"\bsodium\WPCA\b|\bpyrrolidone\W+carboxylic", r"\bzinc\W+pyrrolidone\W+carboxylic"
    ),
    "ZINC PCA": _rule(r"\bzinc\WPCA\b|\bzinc\W+pyrrolidone\W+carboxylic"),
    # 아세틸헥사펩타이드-8, 팔미토일펜타펩타이드-4 등 다른 펩타이드
    "PALMITOYL TRIPEPTIDE-1": _rule(r"\bpalmitoyl\W+tripeptide\W?1\b|\bpal\W?GHK\b"),
    # 개똥쑥(A. annua)·황해쑥(A. argyi) 등 다른 종. mugwort는 여러 종을 함께 불러 쓰지 않는다
    "ARTEMISIA VULGARIS EXTRACT": _rule(r"\b(?:artemisia|A\.)\W+vulgaris\b"),
    "LACTOBACILLUS FERMENT LYSATE": _rule(
        # 2020년에 이름이 나뉜 속(Lactiplantibacillus 등)과 줄임 표기도 같은 유산균이다
        r"\blact\w*bacillus\b|\bL\. (?:plantarum|rhamnosus|casei|paracasei|reuteri|acidophilus)\b"
    ),
}


def is_about_sunscreen(sentence: str) -> bool:
    return SUNSCREEN.search(SUNSCREEN_ASIDE.sub(" ", sentence)) is not None


def is_usable(inci: str, sentence: str) -> bool:
    """본문 문장이고, 이름이 비슷한 다른 물질이 아니라 그 성분을 말하는 문장인가."""
    if not sentence or NOT_PROSE.search(sentence):
        return False
    rule = NAME_RULES.get(inci.strip().upper())
    if rule is None:
        return True
    text = rule.other.sub(" ", sentence) if rule.other else sentence
    return rule.name.search(text) is not None
