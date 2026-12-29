"""synth-v0.2 r4 논문 근거 모양 (모두 가상). train_data_v2_r4가 부른다.

실제 성분명 · 실제 논문 문장은 없다. 성분은 train_data의 가상 성분 30개,
영어 문장은 아래 틀에 가상 값을 넣어 만든다. 세포주 이름(HaCaT · HDF · B16F10 · RAW 264.7)과
측정 · 시험 약어(TEWL · MI · EI · IC50 · DPPH · MMP-1 · ROS)는 일반 명칭이라 그대로 쓴다.

근거 종류 (서비스 backend evidence.py와 같은 이름)
- ingredient_profile: "성분명(효능·효능)" 또는 "성분명"만.
- literature: 세 모양을 1/3씩.
  A 기존 한국어 한 줄 "사람 연구(효능: 보습). 성분명 2% 크림을 4주 사용: …"
  B 영어 원문 "성분명(영어 INCI명) 관련 논문: <영어 문장> (연도)"
  C 한국어 정리 칸 "성분명 관련 논문 정리: 시험 대상: … / 농도 · 제형: … / 기간: … / 결과: … /
    효능 분류: …"

효능 9개(r4 수정, 12/29 사용자): 보습 · 피부결 · 피부 톤 · 진정 +
항산화 · 미백 · 주름 · 장벽 · 피지.

B 영어 틀의 모양(r4 수정): 기존 틀 30개(BASE_TEMPLATES) + 새 틀(NEW_TEMPLATES).
새 틀의 모양은 문장에서 자동으로 읽는다(template_tags). 한 틀이 여러 모양일 수 있다.
- no_subject: 시험 대상(사람 · 동물 · 세포)이 문장에 없음(IC50 · DPPH 소거율 · 효소 시험 등)
- no_condition: 농도나 기간이 없음
- speculation: 결론 · 추측 문장("These results suggest …", may · could · potential)
- abbrev: 성분을 약어로 부름(앞머리 INCI명과 다른 이름. 약어는 문장 안에서 정의한다)
- no_p: p값이 없음

정답 규칙 (r4, 12/29 사용자)
- 시험 대상은 "사람 연구" · "동물 시험" · "세포 시험"으로 밝힌다(SUBJECT_KO).
  시험 대상이 근거에 없으면 대상 말을 붙이지 않고 "논문에는 …라고 적혀 있어요"로 쓴다.
  세포 없이 한 화학 · 효소 시험(DPPH · 효소 시험)은 그 시험 이름까지만 쓴다(Codex S47).
- 추측 문장은 "…할 가능성이 있다고 적혀 있어요"로 옮긴다(단정하지 않음).
- 근거에 없는 조건(농도 · 기간 · 대상)을 채우지 않는다. 원문의 동사를 바꾸지 않는다(EN_KO_VERBS).
- 숫자 · 단위 · 기간 · ± 값 · p값(부등호 포함) · 음수 부호는 그대로 옮긴다. 영어 단위는
  UNIT_KO처럼 바꾼다(8 weeks → 8주). Figure · Table 번호와 연도는 옮기지 않는다.
  이 규칙은 이번 합성 데이터의 연습용이다(모든 실제 상담에 모든 통계값을 옮기라는 뜻은 아님).
- 영어 용어는 EN_KO_TERMS로 옮기고, 근거에 없는 용어 풀이(IC50의 뜻 등)를 덧붙이지 않는다.
  '통계적으로 뚜렷한 차이'는 원문에 significant가 있을 때만 쓴다(Codex S47).
"""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sllm import gold_checks_v23 as checks
from sllm import gold_rules as gold

SHAPES = ("A", "B", "C")
SUBJECT_KO = checks.SUBJECT_KO  # 사람 → 사람 연구, 동물 → 동물 시험, 세포 → 세포 시험
YEARS = (2008, 2024)

# 영어 단위 → 한국어(정답에 옮길 때). 숫자는 그대로 두고 단위만 바꾼다.
UNIT_KO = {
    "N weeks / week N": "N주",
    "N days / day N": "N일",
    "N h / N-h": "N시간",
    "N volunteers · subjects · participants": "N명",
    "N women": "여성 N명",
    "N per group · N rats": "N마리",
    "N-fold": "N배",
    "N1-N2 years": "N1~N2세",
}

# 고정 용어 표(영어 → 한국어). 정답은 이 표의 한국어만 쓴다(test가 틀마다 확인).
EN_KO_TERMS: dict[str, str] = {
    "randomized": "무작위로 나눠",
    "vehicle-controlled": "유효 성분을 뺀 제형과 비교한",
    "vehicle": "유효 성분을 뺀 제형(기제)",
    "placebo": "위약",
    "baseline": "처음",
    "positive control": "양성 대조군",
    "controls": "대조군",
    "control": "대조군",
    "untreated": "처리하지 않은",
    "twice daily": "하루 두 번",
    "twice-daily": "하루 두 번",
    "once daily": "하루 한 번",
    "dry skin": "건조한 피부",
    "sensitive skin": "민감한 피부",
    "oily skin": "지성 피부",
    "split-face": "얼굴 반쪽",
    "significantly": "통계적으로 뚜렷한",
    "significant": "통계적으로 뚜렷한",
    "stratum corneum hydration": "각질층 수분량",
    "hydration": "수분량",
    "TEWL": "경피 수분 손실(TEWL)",
    "impaired skin barrier": "손상된 피부 장벽",
    "barrier function": "장벽 기능",
    "barrier repair": "피부 장벽 회복",
    "ceramide content": "세라마이드 함량",
    "skin roughness (Ra)": "피부 거칠기(Ra)",
    "skin smoothness score": "피부 매끄러움 점수",
    "melanin index (MI)": "멜라닌 지수(MI)",
    "melanin index": "멜라닌 지수",
    "hyperpigmentation": "색소 침착",
    "brightening ingredient": "미백 성분",
    "ITA°": "ITA° 값",
    "erythema index (EI)": "홍반 지수(EI)",
    "soothing": "진정",
    "a* value": "a* 값",
    "L* value": "L* 값",
    "hairless mice": "털 없는 생쥐",
    "mice": "생쥐",
    "rats": "쥐(랫드)",
    "brown guinea pigs": "갈색 기니피그",
    "guinea pigs": "기니피그",
    "golden hamsters": "골든 햄스터",
    "flank organ": "옆구리 기관",
    "UVB": "자외선(UVB)",
    "UVA": "자외선(UVA)",
    "wrinkle score": "주름 점수",
    "wrinkle depth": "주름 깊이",
    "wrinkle formation": "주름 생성",
    "crow's-feet": "눈가",
    "anti-wrinkle ingredient": "주름 개선 성분",
    "epidermal thickness": "표피 두께",
    "ear swelling": "귀 부종",
    "irritant-induced": "자극 물질로 일으킨",
    "SDS-irritated": "SDS로 자극한",
    "dorsal skin": "등 피부",
    "forehead": "이마",
    "wound area": "상처 면적",
    "IL-6 levels": "IL-6 수치",
    "pg/mg protein": "pg/mg 단백질",
    "HaCaT keratinocytes": "HaCaT 각질형성세포",
    "keratinocytes": "각질형성세포",
    "HaCaT cells": "HaCaT 세포",
    "HDF cells": "HDF 세포",
    "B16F10 cells": "B16F10 세포",
    "RAW 264.7 macrophages": "RAW 264.7 대식세포",
    "melanocytes": "멜라닌세포",
    "fibroblasts": "섬유아세포",
    "sebocytes": "피지세포",
    "3D epidermal model": "3D 표피 모델",
    "AQP3 mRNA expression": "AQP3 mRNA 발현",
    "filaggrin": "필라그린",
    "loricrin": "로리크린",
    "type I procollagen synthesis": "I형 프로콜라겐 합성",
    "collagenase": "콜라게나아제",
    "collagen": "콜라겐",
    "elastase": "엘라스타아제",
    "elastin": "엘라스틴",
    "MMP-1": "MMP-1",
    "cell viability": "세포 생존율",
    "scratch assay": "스크래치 시험",
    "enzyme assay": "효소 시험",
    "α-MSH-stimulated": "α-MSH로 자극한",
    "melanin content": "멜라닌 함량",
    "DOPA-positive": "DOPA 양성",
    "tyrosinase activity": "티로시나아제 활성",
    "tyrosinase inhibition": "티로시나아제 억제",
    "tyrosinase": "티로시나아제",
    "hyaluronidase": "히알루로니다아제",
    "5α-reductase": "5α-환원효소",
    "dose-dependent": "농도에 따라",
    "IC50": "IC50",
    "DPPH": "DPPH",
    "radical scavenging": "라디칼 소거",
    "radicals": "라디칼",
    "oxidative stress": "산화 스트레스",
    "antioxidant ingredient": "항산화 성분",
    "intracellular": "세포 안",
    "ROS": "활성산소",
    "sebum output": "피지 분비량",
    "control sebum": "피지 조절",
    "sebum": "피지",
    "sebaceous gland size": "피지선 크기",
    "lipid accumulation": "지질 축적",
    "LPS-stimulated": "LPS로 자극한",
    "nitric oxide": "산화질소",
    "TNF-α-induced": "TNF-α로 자극한",
    "IL-8 secretion": "IL-8 분비량",
}

# 원문의 동사 → 정답의 동사(r4 수정, 12/29 사용자: 동사를 바꾸지 않는다).
# (표시용 영어, 영어 정규식, 표시용 한국어, 정답에서 찾을 한국어 정규식). test가 틀마다 확인한다.
EN_KO_VERBS: tuple[tuple[str, str, str, str], ...] = (
    ("given · administered", r"\b(?:given|administered)\b", "투여한", r"투여"),
    ("applied · application · topical", r"\b(?:applied|application|topical)\b", "바른",
     r"바르|바른|발라|발랐"),
    ("treated · treatment · pretreatment", r"\b(?:treated|treatment|pretreatment)\b", "처리한",
     r"처리"),
    ("exposure to", r"\bexposure to\b", "노출한", r"노출"),
    ("exposed · irradiated (자외선)", r"\b(?:exposed|irradiated)\b", "쬔", r"쬔|쬐"),
    ("used · use", r"\b(?:used|use)\b", "쓴", r"쓰|쓴|썼"),
    ("inhibited · suppressed · inhibition", r"\b(?:inhibited|suppressed|inhibition)\b", "억제한",
     r"억제"),
    ("scavenged · scavenging", r"\bscaveng(?:ed|ing)\b", "소거", r"소거"),
)  # fmt: skip

# 가상 성분(train_data.STEMS + SUFFIXES)의 가상 INCI명. 실제 INCI가 아니다.
INCI_STEMS = {
    "루미아": "Lumia", "벨로나": "Velona", "소리안": "Sorian", "하테라": "Hatera",
    "미르엔": "Miren", "다오린": "Daorin", "누베아": "Nubea", "가오텐": "Gaoten",
    "라비온": "Ravion", "보레아": "Borea", "새미르": "Saemir", "온다인": "Ondain",
    "이벨라": "Ivella", "한소렌": "Hansoren", "아르메": "Arme", "은솔린": "Eunsolin",
    "예나텔": "Yenatel", "나로엔": "Naroen", "초아린": "Choarin", "해솔바": "Haesolba",
    "별리안": "Byeolian", "단비엔": "Danbien", "가람솔": "Garamsol", "도담린": "Dodamrin",
    "모아렌": "Moaren", "시엘라": "Siela", "리베온": "Ribeon", "파로아": "Paroa",
    "케이렌": "Keiren", "티아솔": "Tiasol",
}  # fmt: skip
INCI_SUFFIX = {"추출물": "Extract", "오일": "Oil", "펩타이드": "Peptide", "엑스": "Extract",
               "워터": "Water"}  # fmt: skip
FORM_EN = {"크림": "cream", "세럼": "serum", "토너": "toner"}


def inci(name: str) -> str:
    """가상 성분 이름 → 가상 INCI명(예: 루미아추출물 → Lumia Extract)."""
    for suffix, en in INCI_SUFFIX.items():
        if name.endswith(suffix) and name[: -len(suffix)] in INCI_STEMS:
            return f"{INCI_STEMS[name[: -len(suffix)]]} {en}"
    raise ValueError(f"가상 INCI명이 없는 성분입니다: {name}")


def abbr(inci_name: str) -> str:
    """가상 INCI명의 약어(낱말 첫 글자. Lumia Extract → LE)."""
    return "".join(w[0] for w in inci_name.split())


def _jong(word: str) -> int | None:
    """끝 글자 받침 번호(한글이 아니면 None). 끝의 괄호 풀이 '(TEWL)'는 빼고 앞말로 본다."""
    base = re.sub(r"\([^()]*\)$", "", word).rstrip()
    last = base[-1]
    return (ord(last) - ord("가")) % 28 if "가" <= last <= "힣" else None


def josa_ko(word: str, pair: str) -> str:
    """괄호 풀이를 뺀 앞말로 조사를 고른다('경피 수분 손실(TEWL)이'). pair가 '으로/로'면
    ㄹ 받침도 '로'(피부결로)."""
    with_b, without = pair.split("/")
    jong = _jong(word)
    if pair == "으로/로":
        return word + (with_b if jong not in (None, 0, 8) else without)
    return word + (with_b if jong not in (None, 0) else without)


# --- B 영어 틀 -------------------------------------------------------------------


@dataclass(frozen=True)
class EnTemplate:
    """영어 틀 하나. ko = 정답 문장(인용 번호 앞까지), note = 실험 노트 '참고 논문' 줄(명사형).
    effect가 None이면 효능마다 쓰는 '차이 없음' 틀이다(metric 칸을 채운다).
    subject가 None이면 시험 대상이 문장에 없는 틀이다(r4 수정)."""

    tid: str
    effect: str | None
    subject: str | None
    improved: bool
    direction: str | None  # up: a > b, down: a < b, None: b · a를 쓰지 않음
    en: str
    ko: str
    note: str


BASE_TEMPLATES: tuple[EnTemplate, ...] = (
    # 사람 ---------------------------------------------------------------
    EnTemplate(
        "h1", "보습", "사람", True, "up",
        "In a randomized, vehicle-controlled trial, {n} volunteers applied {c}% {inci} {form_en} "
        "twice daily for {w} weeks; stratum corneum hydration increased from {b} ± {sb} to "
        "{a} ± {sa} AU ({p}) (Figure {fig}).",
        "무작위로 나눠 유효 성분을 뺀 제형과 비교한 사람 연구에서 {n}명이 "
        "{name} {c}% {form_을} 하루 두 번 {w}주 바르자 "
        "각질층 수분량이 {b} ± {sb}에서 {a} ± {sa} AU로 높아졌어요({p})",
        "{n}명, {name} {c}% {form} 하루 두 번 {w}주: "
        "각질층 수분량 {b} ± {sb} → {a} ± {sa} AU ({p})",
    ),
    EnTemplate(
        "h2", "보습", "사람", True, None,
        "TEWL decreased by {pct}% after {w} weeks of daily use of a {form_en} containing {c}% "
        "{inci} in {n} subjects with dry skin ({p}; Table {fig}).",
        "건조한 피부의 {n}명이 참여한 사람 연구에서 {name} {c}%가 든 {form_을} {w}주 매일 쓰자 "
        "경피 수분 손실(TEWL)이 {pct}% 줄었어요({p})",
        "건조한 피부 {n}명, {name} {c}% {form} 매일 {w}주: 경피 수분 손실(TEWL) {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "h3", "피부결", "사람", True, "down",
        "Skin roughness (Ra) fell from {b} ± {sb} μm to {a} ± {sa} μm after {w} weeks of "
        "twice-daily application of {c}% {inci} {form_en} in {n} participants ({p}) (Fig. {fig}B).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} 하루 두 번 {w}주 바른 뒤 피부 거칠기(Ra)가 "
        "{b} ± {sb} μm에서 {a} ± {sa} μm로 낮아졌어요({p})",
        "{n}명, {name} {c}% {form} 하루 두 번 {w}주: 피부 거칠기(Ra) {b} ± {sb} μm → "
        "{a} ± {sa} μm ({p})",
    ),
    EnTemplate(
        "h4", "피부결", "사람", True, None,
        "Among {n} women aged {age1}-{age2} years, {c}% {inci} {form_en} used for {w} weeks "
        "improved the skin smoothness score by {pct}% versus placebo ({p}).",
        "{age1}~{age2}세 여성 {n}명이 참여한 사람 연구에서 {name} {c}% {form_을} {w}주 쓰자 "
        "피부 매끄러움 점수가 위약보다 {pct}% 좋아졌어요({p})",
        "{age1}~{age2}세 여성 {n}명, {name} {c}% {form} {w}주: 피부 매끄러움 점수가 위약보다 "
        "{pct}% 좋아짐 ({p})",
    ),
    EnTemplate(
        "h5", "피부 톤", "사람", True, "down",
        "The melanin index (MI) decreased from {b} ± {sb} to {a} ± {sa} in {n} subjects after "
        "{w} weeks of {c}% {inci} {form_en} ({p}) (Figure {fig}).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} {w}주 쓴 뒤 멜라닌 지수(MI)가 "
        "{b} ± {sb}에서 {a} ± {sa}로 낮아졌어요({p})",
        "{n}명, {name} {c}% {form} {w}주: 멜라닌 지수(MI) {b} ± {sb} → {a} ± {sa} ({p})",
    ),
    EnTemplate(
        "h6", "피부 톤", "사람", True, None,
        "In a split-face study of {n} volunteers, the side treated with {c}% {inci} {form_en} "
        "showed an ITA° increase of {chg} ± {schg} at week {w} ({p}).",
        "{n}명을 대상으로 얼굴 반쪽을 비교한 사람 연구에서 {name} {c}% {form_으로} 처리한 쪽의 "
        "ITA° 값이 {w}주째 {chg} ± {schg} 올랐어요({p})",
        "{n}명 얼굴 반쪽 비교, {name} {c}% {form} 처리 쪽 {w}주째: ITA° 값 {chg} ± {schg} 상승 "
        "({p})",
    ),
    EnTemplate(
        "h7", "진정", "사람", True, None,
        "In {n} participants with sensitive skin, the erythema index (EI) fell by {pct}% from "
        "baseline after {w} weeks of {c}% {inci} {form_en} ({p}).",
        "민감한 피부의 {n}명이 참여한 사람 연구에서 {name} {c}% {form_을} {w}주 쓴 뒤 "
        "홍반 지수(EI)가 처음보다 {pct}% 낮아졌어요({p})",
        "민감한 피부 {n}명, {name} {c}% {form} {w}주: 홍반 지수(EI)가 처음보다 {pct}% 낮아짐 ({p})",
    ),
    EnTemplate(
        "h8", "진정", "사람", True, None,
        "After {w} weeks of {c}% {inci} {form_en}, the change in a* value was −{neg} ± {sneg} in "
        "{n} volunteers, compared with −{neg2} ± {sneg2} for vehicle ({p}) (Table {fig}).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} {w}주 쓴 뒤 a* 값 변화가 −{neg} ± {sneg}로, "
        "유효 성분을 뺀 제형(기제)의 −{neg2} ± {sneg2}보다 더 많이 줄었어요({p})",
        "{n}명, {name} {c}% {form} {w}주: a* 값 변화 −{neg} ± {sneg}, "
        "유효 성분을 뺀 제형(기제)은 −{neg2} ± {sneg2} ({p})",
    ),
    # 동물 ---------------------------------------------------------------
    EnTemplate(
        "a1", "보습", "동물", True, "down",
        "In hairless mice ({na} per group), topical application of {c}% {inci} for {w} weeks "
        "reduced TEWL from {b} ± {sb} to {a} ± {sa} g/m²/h ({p}) (Figure {fig}).",
        "동물 시험에서 털 없는 생쥐(그룹당 {na}마리)에 {name} {c}%를 {w}주 바르자 "
        "경피 수분 손실(TEWL)이 {b} ± {sb}에서 {a} ± {sa} g/m²/h로 줄었어요({p})",
        "털 없는 생쥐 그룹당 {na}마리, {name} {c}% {w}주 바름: 경피 수분 손실(TEWL) "
        "{b} ± {sb} → {a} ± {sa} g/m²/h ({p})",
    ),
    EnTemplate(
        "a2", "보습", "동물", True, None,
        "Dorsal skin of rats treated once daily with {c}% {inci} {form_en} for {d} days showed "
        "{pct}% higher hydration than the vehicle group ({p}).",
        "동물 시험에서 쥐(랫드)의 등 피부를 {name} {c}% {form_으로} 하루 한 번 {d}일 처리하자 "
        "수분량이 유효 성분을 뺀 제형(기제) 그룹보다 {pct}% 높았어요({p})",
        "쥐(랫드)의 등 피부, {name} {c}% {form} 하루 한 번 {d}일 처리: "
        "수분량이 유효 성분을 뺀 제형(기제) 그룹보다 {pct}% 높음 ({p})",
    ),
    EnTemplate(
        "a3", "피부결", "동물", True, None,
        "UVB-exposed mice to which {c}% {inci} {form_en} was applied at {amt} mg/cm² for {w} weeks "
        "had a {pct}% lower wrinkle score than controls ({p}; Fig. {fig}A).",
        "동물 시험에서 자외선(UVB)을 쬔 생쥐에 {name} {c}% {form_을} {amt} mg/cm²씩 {w}주 바르자 "
        "주름 점수가 대조군보다 {pct}% 낮았어요({p})",
        "자외선(UVB)을 쬔 생쥐, {name} {c}% {form} {amt} mg/cm² {w}주 바름: 주름 점수가 "
        "대조군보다 {pct}% 낮음 ({p})",
    ),
    EnTemplate(
        "a4", "피부결", "동물", True, "down",
        "Epidermal thickness decreased from {b} ± {sb} μm to {a} ± {sa} μm in {na} rats given "
        "{c}% {inci} for {w} weeks ({p}) (Figure {fig}C).",
        "동물 시험에서 {name} {c}%를 {w}주 투여한 쥐(랫드) {na}마리의 표피 두께가 "
        "{b} ± {sb} μm에서 {a} ± {sa} μm로 얇아졌어요({p})",
        "쥐(랫드) {na}마리, {name} {c}% {w}주 투여: 표피 두께 {b} ± {sb} μm → {a} ± {sa} μm "
        "({p})",
    ),
    EnTemplate(
        "a5", "피부 톤", "동물", True, None,
        "In UVB-irradiated ({uv} mJ/cm²) guinea pigs, {c}% {inci} applied for {w} weeks lowered "
        "the melanin index by {pct}% relative to vehicle ({p}) (Figure {fig}).",
        "동물 시험에서 자외선(UVB)을 {uv} mJ/cm² 쬔 기니피그에 {name} {c}%를 {w}주 바르자 "
        "멜라닌 지수가 유효 성분을 뺀 제형(기제)보다 {pct}% 낮아졌어요({p})",
        "자외선(UVB) {uv} mJ/cm² 쬔 기니피그, {name} {c}% {w}주 바름: 멜라닌 지수가 "
        "유효 성분을 뺀 제형(기제)보다 {pct}% 낮음 ({p})",
    ),
    EnTemplate(
        "a6", "피부 톤", "동물", True, "up",
        "Brown guinea pigs treated with {c}% {inci} {form_en} for {d} days had an L* value of "
        "{a} ± {sa}, versus {b} ± {sb} in the vehicle group ({p}).",
        "동물 시험에서 {name} {c}% {form_으로} {d}일 처리한 갈색 기니피그의 L* 값이 {a} ± {sa}로, "
        "유효 성분을 뺀 제형(기제) 그룹의 {b} ± {sb}보다 높았어요({p})",
        "갈색 기니피그, {name} {c}% {form} {d}일 처리: L* 값 {a} ± {sa}, "
        "유효 성분을 뺀 제형(기제) 그룹은 {b} ± {sb} ({p})",
    ),
    EnTemplate(
        "a7", "진정", "동물", True, None,
        "Irritant-induced ear swelling in mice ({na} per group) was reduced by {pct}% with {c}% "
        "{inci} ({p}; Table {fig}).",
        "동물 시험에서 자극 물질로 일으킨 생쥐(그룹당 {na}마리)의 귀 부종이 "
        "{name} {c}%로 {pct}% 줄었어요({p})",
        "자극 물질로 일으킨 귀 부종이 있는 생쥐 그룹당 {na}마리, {name} {c}%: "
        "부종 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "a8", "진정", "동물", True, "down",
        "Skin IL-6 levels fell from {b} ± {sb} to {a} ± {sa} pg/mg protein in mice treated with "
        "{c}% {inci} for {d} days ({p}) (Fig. {fig}D).",
        "동물 시험에서 {name} {c}%로 {d}일 처리한 생쥐의 피부 IL-6 수치가 {b} ± {sb}에서 "
        "{a} ± {sa} pg/mg 단백질로 낮아졌어요({p})",
        "생쥐, {name} {c}% {d}일 처리: 피부 IL-6 수치 {b} ± {sb} → {a} ± {sa} pg/mg 단백질 ({p})",
    ),
    # 세포 ---------------------------------------------------------------
    EnTemplate(
        "c1", "보습", "세포", True, None,
        "In HaCaT keratinocytes, {inci} ({dose} μg/mL, {h} h) increased AQP3 mRNA expression "
        "{fold}-fold versus untreated cells ({p}) (Figure {fig}).",
        "세포 시험에서 HaCaT 각질형성세포에 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 "
        "AQP3 mRNA 발현이 처리하지 않은 세포보다 {fold}배 높아졌어요({p})",
        "HaCaT 각질형성세포, {name} {dose} μg/mL {h}시간: AQP3 mRNA 발현 {fold}배 ({p})",
    ),
    EnTemplate(
        "c2", "보습", "세포", True, None,
        "Filaggrin protein levels in HaCaT cells rose by {pct}% after {h}-h exposure to {um} μM "
        "{inci} ({p}).",
        "세포 시험에서 HaCaT 세포를 {name}에 {um} μM 농도로 {h}시간 노출하자 필라그린 단백질 양이 "
        "{pct}% 늘었어요({p})",
        "HaCaT 세포, {name} {um} μM {h}시간 노출: 필라그린 단백질 {pct}% 증가 ({p})",
    ),
    EnTemplate(
        "c3", "피부결", "세포", True, None,
        "{inci} at {dose} μg/mL increased type I procollagen synthesis in HDF cells by {pct}% "
        "over {h} h (Figure {fig}A), with cell viability above {via}%.",
        "세포 시험에서 HDF 세포에 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 I형 프로콜라겐 "
        "합성이 {pct}% 늘었고, 세포 생존율은 {via}% 이상이었어요",
        "HDF 세포, {name} {dose} μg/mL {h}시간: I형 프로콜라겐 합성 {pct}% 증가, "
        "세포 생존율 {via}% 이상",
    ),
    EnTemplate(
        "c4", "피부결", "세포", True, None,
        "In a scratch assay, keratinocytes treated with {um} μM {inci} closed the wound area "
        "{pct}% faster than controls at {h} h ({p}).",
        "세포 시험(스크래치 시험)에서 {name_을} {um} μM 농도로 처리한 각질형성세포는 {h}시간째 "
        "대조군보다 {pct}% 빠르게 상처 면적을 메웠어요({p})",
        "각질형성세포 스크래치 시험, {name} {um} μM 처리, {h}시간째: 대조군보다 {pct}% 빠르게 "
        "상처 면적을 메움 ({p})",
    ),
    EnTemplate(
        "c5", "피부 톤", "세포", True, None,
        "In α-MSH-stimulated B16F10 cells, {inci} ({dose} μg/mL) reduced melanin content to "
        "{mc} ± {smc}% of control after {h} h ({p}) (Figure {fig}).",
        "세포 시험에서 α-MSH로 자극한 B16F10 세포에 {name_을} {dose} μg/mL 농도로 {h}시간 "
        "처리하자 멜라닌 함량이 대조군의 {mc} ± {smc}%로 줄었어요({p})",
        "α-MSH로 자극한 B16F10 세포, {name} {dose} μg/mL {h}시간: 멜라닌 함량이 대조군의 "
        "{mc} ± {smc}% ({p})",
    ),
    EnTemplate(
        "c6", "피부 톤", "세포", True, None,
        "{inci} lowered cellular tyrosinase activity in B16F10 cells in a dose-dependent manner "
        "(IC50 = {ic} ± {sic} μM; {h}-h treatment; Fig. {fig}B).",
        "세포 시험에서 {name_은} B16F10 세포의 티로시나아제 활성을 농도에 따라 낮췄고, "
        "IC50은 {ic} ± {sic} μM이었어요({h}시간 처리)",
        "B16F10 세포, {name} {h}시간 처리: 티로시나아제 활성 농도에 따라 감소, "
        "IC50 {ic} ± {sic} μM",
    ),
    EnTemplate(
        "c7", "진정", "세포", True, None,
        "In LPS-stimulated RAW 264.7 macrophages, {inci} ({dose} μg/mL) lowered nitric oxide "
        "production by {pct}% ({p}) (Figure {fig}).",
        "세포 시험에서 LPS로 자극한 RAW 264.7 대식세포에 {name_을} {dose} μg/mL 농도로 처리하자 "
        "산화질소 생성이 {pct}% 줄었어요({p})",
        "LPS로 자극한 RAW 264.7 대식세포, {name} {dose} μg/mL: 산화질소 생성 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "c8", "진정", "세포", True, "down",
        "TNF-α-induced IL-8 secretion in HaCaT cells was {a} ± {sa} pg/mL with {um} μM {inci}, "
        "versus {b} ± {sb} pg/mL without treatment ({p}).",
        "세포 시험에서 TNF-α로 자극한 HaCaT 세포의 IL-8 분비량이 {name} {um} μM 처리 때 "
        "{a} ± {sa} pg/mL로, 처리하지 않았을 때의 {b} ± {sb} pg/mL보다 낮았어요({p})",
        "TNF-α로 자극한 HaCaT 세포, {name} {um} μM 처리: IL-8 분비량 {a} ± {sa} pg/mL, "
        "처리 안 함 {b} ± {sb} pg/mL ({p})",
    ),
    # 차이 없음 (효능마다 metric 칸을 채움) --------------------------------
    EnTemplate(
        "nd_h", None, "사람", False, None,
        "In {n} volunteers, {w} weeks of {c}% {inci} {form_en} did not significantly change "
        "{metric_en} compared with vehicle ({pns}) (Figure {fig}).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} {w}주 썼지만 {metric_ko}에서는 "
        "유효 성분을 뺀 제형(기제)과 통계적으로 뚜렷한 차이가 없었어요({pns})",
        "{n}명, {name} {c}% {form} {w}주: {metric_이} 유효 성분을 뺀 제형(기제)과 차이 없음 "
        "({pns})",
    ),
    EnTemplate(
        "nd_a", None, "동물", False, None,
        "No significant difference in {metric_en} was found between hairless mice treated with "
        "{c}% {inci} for {w} weeks and the vehicle group ({na} per group; {pns}).",
        "동물 시험에서 털 없는 생쥐(그룹당 {na}마리)를 {name} {c}%로 {w}주 처리했지만 "
        "{metric_ko}에서는 유효 성분을 뺀 제형(기제) 그룹과 통계적으로 뚜렷한 차이가 없었어요"
        "({pns})",
        "털 없는 생쥐 그룹당 {na}마리, {name} {c}% {w}주 처리: "
        "{metric_이} 유효 성분을 뺀 제형(기제) 그룹과 차이 없음 ({pns})",
    ),
    EnTemplate(
        "nd_c", None, "세포", False, None,
        "{inci} ({dose} μg/mL, {h} h) did not significantly alter {metric_en} in {cell_en} "
        "compared with untreated cells ({pns}).",
        "세포 시험에서 {cell_ko}에 {name_을} {dose} μg/mL 농도로 {h}시간 처리했지만 "
        "{metric_ko}에서는 처리하지 않은 세포와 통계적으로 뚜렷한 차이가 없었어요({pns})",
        "{cell_ko}, {name} {dose} μg/mL {h}시간: "
        "{metric_이} 처리하지 않은 세포와 차이 없음 ({pns})",
    ),
    # 차이 없음 틀 두 번째(r4: 한 틀에 몰리지 않게 대상마다 2개)
    EnTemplate(
        "nd_h2", None, "사람", False, None,
        "Among {n} participants who applied {c}% {inci} {form_en} for {w} weeks, {metric_en} was "
        "not significantly different from placebo ({pns}).",
        "{n}명이 참여한 사람 연구에서 {name} {c}% {form_을} {w}주 바른 뒤에도 {metric_ko}에서는 "
        "위약과 통계적으로 뚜렷한 차이가 없었어요({pns})",
        "{n}명, {name} {c}% {form} {w}주 바름: {metric_이} 위약과 차이 없음 ({pns})",
    ),
    EnTemplate(
        "nd_a2", None, "동물", False, None,
        "In rats ({na} per group) treated with {c}% {inci} for {w} weeks, {metric_en} remained "
        "unchanged relative to vehicle ({pns}; Table {fig}).",
        "동물 시험에서 그룹당 {na}마리의 쥐(랫드)를 {name} {c}%로 {w}주 처리했지만 "
        "{metric_ko}에서는 유효 성분을 뺀 제형(기제)과 차이가 없었어요({pns})",
        "쥐(랫드) 그룹당 {na}마리, {name} {c}% {w}주 처리: "
        "{metric_이} 유효 성분을 뺀 제형(기제)과 차이 없음 ({pns})",
    ),
    EnTemplate(
        "nd_c2", None, "세포", False, None,
        "After {h}-h treatment with {dose} μg/mL {inci}, {metric_en} in {cell_en} remained similar "
        "to that of untreated controls ({pns}) (Figure {fig}).",
        "세포 시험에서 {cell_ko}에 {name_을} {dose} μg/mL 농도로 {h}시간 처리한 뒤에도 "
        "{metric_ko}에서는 처리하지 않은 대조군과 차이가 없었어요({pns})",
        "{cell_ko}, {name} {dose} μg/mL {h}시간 처리: "
        "{metric_이} 처리하지 않은 대조군과 차이 없음 ({pns})",
    ),
)  # fmt: skip

# r4 수정(12/29 사용자): 새 효능 5개의 기존 모양 틀 + 실제 논문에 가까운 새 모양 틀
NEW_TEMPLATES: tuple[EnTemplate, ...] = (
    # 새 효능 · 기존 모양 ----------------------------------------------------
    EnTemplate(
        "ao_h1", "항산화", "사람", True, None,
        "After {w} weeks of twice-daily application of {c}% {inci} {form_en}, UVA-induced skin "
        "oxidative stress markers in {n} volunteers were {pct}% lower than with vehicle ({p}) "
        "(Figure {fig}).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} 하루 두 번 {w}주 바른 뒤 자외선(UVA)으로 "
        "생긴 피부 산화 스트레스 지표가 유효 성분을 뺀 제형(기제)보다 {pct}% 낮았어요({p})",
        "{n}명, {name} {c}% {form} 하루 두 번 {w}주 바름: 자외선(UVA)으로 생긴 피부 산화 스트레스 "
        "지표가 유효 성분을 뺀 제형(기제)보다 {pct}% 낮음 ({p})",
    ),
    EnTemplate(
        "ao_a1", "항산화", "동물", True, "down",
        "In UVA-exposed hairless mice ({na} per group), {c}% {inci} applied for {w} weeks lowered "
        "skin ROS levels from {b} ± {sb} to {a} ± {sa} RFU ({p}).",
        "동물 시험에서 자외선(UVA)을 쬔 털 없는 생쥐(그룹당 {na}마리)에 {name} {c}%를 {w}주 "
        "바르자 피부 활성산소 수치가 {b} ± {sb}에서 {a} ± {sa} RFU로 낮아졌어요({p})",
        "자외선(UVA)을 쬔 털 없는 생쥐 그룹당 {na}마리, {name} {c}% {w}주 바름: 피부 활성산소 "
        "수치 {b} ± {sb} → {a} ± {sa} RFU ({p})",
    ),
    EnTemplate(
        "ao_c1", "항산화", "세포", True, None,
        "In HaCaT keratinocytes exposed to UVA, pretreatment with {inci} ({dose} μg/mL, {h} h) "
        "reduced intracellular ROS by {pct}% ({p}) (Figure {fig}).",
        "세포 시험에서 자외선(UVA)을 쬔 HaCaT 각질형성세포에 {name_을} {dose} μg/mL 농도로 "
        "{h}시간 미리 처리하자 세포 안 활성산소가 {pct}% 줄었어요({p})",
        "자외선(UVA)을 쬔 HaCaT 각질형성세포, {name} {dose} μg/mL {h}시간 미리 처리: "
        "세포 안 활성산소 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "wh_h1", "미백", "사람", True, "down",
        "In {n} women with facial hyperpigmentation, {c}% {inci} {form_en} applied twice daily "
        "for {w} weeks reduced the melanin index (MI) from {b} ± {sb} to {a} ± {sa} ({p}).",
        "사람 연구에서 얼굴에 색소 침착이 있는 여성 {n}명이 {name} {c}% {form_을} 하루 두 번 "
        "{w}주 바르자 멜라닌 지수(MI)가 {b} ± {sb}에서 {a} ± {sa}로 낮아졌어요({p})",
        "얼굴에 색소 침착이 있는 여성 {n}명, {name} {c}% {form} 하루 두 번 {w}주 바름: "
        "멜라닌 지수(MI) {b} ± {sb} → {a} ± {sa} ({p})",
    ),
    EnTemplate(
        "wh_a1", "미백", "동물", True, None,
        "In UVB-irradiated brown guinea pigs, {c}% {inci} applied for {w} weeks reduced the "
        "number of DOPA-positive melanocytes by {pct}% ({p}; Fig. {fig}C).",
        "동물 시험에서 자외선(UVB)을 쬔 갈색 기니피그에 {name} {c}%를 {w}주 바르자 "
        "DOPA 양성 멜라닌세포 수가 {pct}% 줄었어요({p})",
        "자외선(UVB)을 쬔 갈색 기니피그, {name} {c}% {w}주 바름: DOPA 양성 멜라닌세포 수 "
        "{pct}% 감소 ({p})",
    ),
    EnTemplate(
        "wh_c1", "미백", "세포", True, None,
        "{inci} ({dose} μg/mL, {h} h) showed {pct}% tyrosinase inhibition in melanocytes "
        "compared with untreated cells ({p}).",
        "세포 시험에서 멜라닌세포에 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 "
        "처리하지 않은 세포와 비교해 티로시나아제 억제율이 {pct}%였어요({p})",
        "멜라닌세포, {name} {dose} μg/mL {h}시간: 티로시나아제 억제율 {pct}% "
        "(처리하지 않은 세포와 비교, {p})",
    ),
    EnTemplate(
        "wr_h1", "주름", "사람", True, None,
        "{n} women aged {age1}-{age2} years applied {c}% {inci} {form_en} for {w} weeks; "
        "crow's-feet wrinkle depth decreased by {pct}% from baseline ({p}).",
        "사람 연구에서 {age1}~{age2}세 여성 {n}명이 {name} {c}% {form_을} {w}주 바르자 "
        "눈가 주름 깊이가 처음보다 {pct}% 줄었어요({p})",
        "{age1}~{age2}세 여성 {n}명, {name} {c}% {form} {w}주 바름: 눈가 주름 깊이가 "
        "처음보다 {pct}% 줄어듦 ({p})",
    ),
    EnTemplate(
        "wr_a1", "주름", "동물", True, None,
        "UVB-exposed hairless mice treated with {c}% {inci} for {w} weeks showed {pct}% lower "
        "skin MMP-1 expression than controls ({p}) (Figure {fig}).",
        "동물 시험에서 자외선(UVB)을 쬔 털 없는 생쥐를 {name} {c}%로 {w}주 처리하자 "
        "피부 MMP-1 발현이 대조군보다 {pct}% 낮았어요({p})",
        "자외선(UVB)을 쬔 털 없는 생쥐, {name} {c}% {w}주 처리: 피부 MMP-1 발현이 "
        "대조군보다 {pct}% 낮음 ({p})",
    ),
    EnTemplate(
        "wr_c1", "주름", "세포", True, None,
        "In fibroblasts, {inci} ({dose} μg/mL, {h} h) increased collagen synthesis by {pct}% and "
        "elastin expression {fold}-fold ({p}).",
        "세포 시험에서 섬유아세포에 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 콜라겐 합성이 "
        "{pct}% 늘고 엘라스틴 발현이 {fold}배 높아졌어요({p})",
        "섬유아세포, {name} {dose} μg/mL {h}시간: 콜라겐 합성 {pct}% 증가, "
        "엘라스틴 발현 {fold}배 ({p})",
    ),
    EnTemplate(
        "br_h1", "장벽", "사람", True, "down",
        "In a randomized, vehicle-controlled study of {n} volunteers with an impaired skin "
        "barrier, {c}% {inci} {form_en} applied twice daily for {w} weeks reduced TEWL from "
        "{b} ± {sb} to {a} ± {sa} g/m²/h ({p}).",
        "무작위로 나눠 유효 성분을 뺀 제형과 비교한 사람 연구에서 손상된 피부 장벽이 있는 "
        "{n}명이 {name} {c}% {form_을} 하루 두 번 {w}주 바르자 경피 수분 손실(TEWL)이 "
        "{b} ± {sb}에서 {a} ± {sa} g/m²/h로 줄었어요({p})",
        "손상된 피부 장벽이 있는 {n}명, {name} {c}% {form} 하루 두 번 {w}주 바름: "
        "경피 수분 손실(TEWL) {b} ± {sb} → {a} ± {sa} g/m²/h ({p})",
    ),
    EnTemplate(
        "br_a1", "장벽", "동물", True, None,
        "In SDS-irritated hairless mice ({na} per group), {c}% {inci} applied for {d} days "
        "increased skin ceramide content by {pct}% versus vehicle ({p}).",
        "동물 시험에서 SDS로 자극한 털 없는 생쥐(그룹당 {na}마리)에 {name} {c}%를 {d}일 바르자 "
        "피부 세라마이드 함량이 유효 성분을 뺀 제형(기제)보다 {pct}% 늘었어요({p})",
        "SDS로 자극한 털 없는 생쥐 그룹당 {na}마리, {name} {c}% {d}일 바름: 피부 세라마이드 "
        "함량이 유효 성분을 뺀 제형(기제)보다 {pct}% 높음 ({p})",
    ),
    EnTemplate(
        "br_c1", "장벽", "세포", True, None,
        "In a 3D epidermal model, {inci} ({dose} μg/mL, {h} h) increased filaggrin and loricrin "
        "expression {fold}-fold ({p}) (Figure {fig}).",
        "세포 시험(3D 표피 모델)에서 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 "
        "필라그린과 로리크린 발현이 {fold}배 높아졌어요({p})",
        "3D 표피 모델, {name} {dose} μg/mL {h}시간: 필라그린 · 로리크린 발현 {fold}배 ({p})",
    ),
    EnTemplate(
        "se_h1", "피지", "사람", True, "down",
        "Forehead sebum output in {n} participants with oily skin fell from {b} ± {sb} to "
        "{a} ± {sa} μg/cm² after {w} weeks of {c}% {inci} {form_en} ({p}).",
        "사람 연구에서 지성 피부의 {n}명이 {name} {c}% {form_을} {w}주 쓴 뒤 이마 피지 분비량이 "
        "{b} ± {sb}에서 {a} ± {sa} μg/cm²로 줄었어요({p})",
        "지성 피부 {n}명, {name} {c}% {form} {w}주: 이마 피지 분비량 {b} ± {sb} → "
        "{a} ± {sa} μg/cm² ({p})",
    ),
    EnTemplate(
        "se_a1", "피지", "동물", True, None,
        "In golden hamsters, {c}% {inci} applied to the flank organ for {d} days reduced "
        "sebaceous gland size by {pct}% ({p}).",
        "동물 시험에서 골든 햄스터의 옆구리 기관에 {name} {c}%를 {d}일 바르자 "
        "피지선 크기가 {pct}% 줄었어요({p})",
        "골든 햄스터 옆구리 기관, {name} {c}% {d}일 바름: 피지선 크기 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "se_c1", "피지", "세포", True, None,
        "In sebocytes, {inci} ({um} μM, {h} h) reduced lipid accumulation by {pct}% versus "
        "untreated cells ({p}).",
        "세포 시험에서 피지세포에 {name_을} {um} μM 농도로 {h}시간 처리하자 지질 축적이 "
        "처리하지 않은 세포보다 {pct}% 줄었어요({p})",
        "피지세포, {name} {um} μM {h}시간: 지질 축적이 처리하지 않은 세포보다 {pct}% 적음 ({p})",
    ),
    # 시험 대상 없음(subject None) ---------------------------------------------
    EnTemplate(
        "ns1", "항산화", None, True, None,
        "{inci} scavenged DPPH radicals with an IC50 of {ic} ± {sic} μg/mL (Figure {fig}).",
        "논문에는 {name}의 DPPH 라디칼 소거 IC50이 {ic} ± {sic} μg/mL라고 적혀 있어요",
        "{name}: DPPH 라디칼 소거 IC50 {ic} ± {sic} μg/mL",
    ),
    EnTemplate(
        "ns2", "항산화", None, True, None,
        "At {dose} μg/mL, {inci} showed {pct}% DPPH radical scavenging activity, similar to the "
        "positive control.",
        "논문에는 {name_이} {dose} μg/mL에서 DPPH 라디칼 소거 활성 {pct}%를 보여 "
        "양성 대조군과 비슷했다고 적혀 있어요",
        "{name} {dose} μg/mL: DPPH 라디칼 소거 활성 {pct}%, 양성 대조군과 비슷",
    ),
    EnTemplate(
        "ns3", "미백", None, True, None,
        "{inci} inhibited tyrosinase with an IC50 of {ic} ± {sic} μg/mL.",
        "논문에는 {name}의 티로시나아제 억제 IC50이 {ic} ± {sic} μg/mL라고 적혀 있어요",
        "{name}: 티로시나아제 억제 IC50 {ic} ± {sic} μg/mL",
    ),
    EnTemplate(
        "ns4", "주름", None, True, None,
        "In an enzyme assay, {inci} ({dose} μg/mL) inhibited elastase activity by {pct}% ({p}).",
        "논문에는 효소 시험에서 {name_이} {dose} μg/mL 농도로 엘라스타아제 활성을 {pct}% "
        "억제했다고 적혀 있어요({p})",
        "효소 시험, {name} {dose} μg/mL: 엘라스타아제 활성 {pct}% 억제 ({p})",
    ),
    EnTemplate(
        "ns5", "주름", None, True, None,
        "{inci} inhibited collagenase (IC50 = {ic} ± {sic} μg/mL), suggesting that it may help "
        "protect collagen.",
        "논문에는 {name}의 콜라게나아제 억제 IC50이 {ic} ± {sic} μg/mL였고, 콜라겐을 지키는 데 "
        "도움이 될 가능성이 있다고 적혀 있어요",
        "{name}: 콜라게나아제 억제 IC50 {ic} ± {sic} μg/mL, 콜라겐을 지키는 데 도움이 될 "
        "가능성이 있다고 적혀 있음",
    ),
    EnTemplate(
        "ns6", "피지", None, True, None,
        "{inci} at {um} μM reduced 5α-reductase activity by {pct}% ({p}).",
        "논문에는 {name_이} {um} μM 농도로 5α-환원효소 활성을 {pct}% 낮췄다고 적혀 있어요({p})",
        "{name} {um} μM: 5α-환원효소 활성 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "ns7", "진정", None, True, None,
        "{inci} inhibited hyaluronidase by {pct}% at {dose} μg/mL.",
        "논문에는 {name_이} {dose} μg/mL 농도로 히알루로니다아제를 {pct}% 억제했다고 적혀 있어요",
        "{name} {dose} μg/mL: 히알루로니다아제 {pct}% 억제",
    ),
    EnTemplate(
        "ns8", "미백", None, True, None,
        "Treatment with {c}% {inci} reduced melanin content by {pct}% ({p}).",
        "논문에는 {name} {c}%로 처리했을 때 멜라닌 함량이 {pct}% 줄었다고 적혀 있어요({p})",
        "{name} {c}% 처리: 멜라닌 함량 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "ns9", "보습", None, True, None,
        "{inci} increased skin hydration by {pct}% at week {w} ({p}).",
        "논문에는 {name_이} {w}주째 피부 수분량을 {pct}% 높였다고 적혀 있어요({p})",
        "{name}: {w}주째 피부 수분량 {pct}% 증가 ({p})",
    ),
    # 농도나 기간 없음 ----------------------------------------------------------
    EnTemplate(
        "nc1", "장벽", "사람", True, None,
        "Topical {inci} improved barrier function in {n} volunteers with dry skin, lowering TEWL "
        "by {pct}% ({p}).",
        "사람 연구에서 건조한 피부의 {n}명이 {name_을} 바르자 장벽 기능이 좋아지고 "
        "경피 수분 손실(TEWL)이 {pct}% 줄었어요({p})",
        "건조한 피부 {n}명, {name} 바름: 장벽 기능 개선, 경피 수분 손실(TEWL) {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "nc2", "주름", "동물", True, None,
        "{inci} reduced UVB-induced wrinkle formation in hairless mice ({na} per group; {p}) "
        "(Fig. {fig}).",
        "동물 시험에서 {name_은} 털 없는 생쥐(그룹당 {na}마리)에서 자외선(UVB)으로 생기는 "
        "주름 생성을 줄였어요({p})",
        "털 없는 생쥐 그룹당 {na}마리, {name}: 자외선(UVB)으로 생기는 주름 생성 감소 ({p})",
    ),
    EnTemplate(
        "nc3", "피지", "세포", True, None,
        "{inci} suppressed lipid accumulation in sebocytes ({p}) (Figure {fig}).",
        "세포 시험에서 {name_은} 피지세포의 지질 축적을 억제했어요({p})",
        "피지세포, {name}: 지질 축적 억제 ({p})",
    ),
    EnTemplate(
        "nc4", "항산화", "세포", True, None,
        "{inci} lowered UVA-induced ROS generation in HaCaT keratinocytes by {pct}% ({p}).",
        "세포 시험에서 {name_은} HaCaT 각질형성세포에서 자외선(UVA)으로 생기는 활성산소 생성을 "
        "{pct}% 낮췄어요({p})",
        "HaCaT 각질형성세포, {name}: 자외선(UVA)으로 생기는 활성산소 생성 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "nc5", "미백", "사람", True, None,
        "In {n} subjects, {inci} {form_en} reduced the melanin index (MI) by {pct}% ({p}).",
        "사람 연구에서 {n}명을 대상으로 {name} {form_이} 멜라닌 지수(MI)를 {pct}% 낮췄어요({p})",
        "{n}명, {name} {form}: 멜라닌 지수(MI) {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "nc6", "진정", "동물", True, None,
        "{inci} reduced ear swelling in mice ({p}; Table {fig}).",
        "동물 시험에서 {name_은} 생쥐의 귀 부종을 줄였어요({p})",
        "생쥐, {name}: 귀 부종 감소 ({p})",
    ),
    # 결론 · 추측 문장 ----------------------------------------------------------
    EnTemplate(
        "sp1", "미백", "사람", True, None,
        "In {n} women, {c}% {inci} {form_en} lowered the melanin index (MI) by {pct}% over {w} "
        "weeks ({p}); these results suggest its potential as a brightening ingredient.",
        "사람 연구에서 여성 {n}명에게 {name} {c}% {form_이} {w}주 동안 멜라닌 지수(MI)를 "
        "{pct}% 낮췄고({p}), 미백 성분으로 쓰일 가능성이 있다고 적혀 있어요",
        "여성 {n}명, {name} {c}% {form} {w}주: 멜라닌 지수(MI) {pct}% 감소 ({p}), "
        "미백 성분으로 쓰일 가능성이 있다고 적혀 있음",
    ),
    EnTemplate(
        "sp2", "항산화", "동물", True, None,
        "These findings in hairless mice ({na} per group) suggest that {inci} may protect the "
        "skin against UVA-induced oxidative stress.",
        "동물 시험에서 털 없는 생쥐(그룹당 {na}마리) 결과를 바탕으로 {name_이} 자외선(UVA)으로 "
        "생기는 산화 스트레스로부터 피부를 보호할 가능성이 있다고 적혀 있어요",
        "털 없는 생쥐 그룹당 {na}마리, {name}: 자외선(UVA)으로 생기는 산화 스트레스로부터 "
        "피부를 보호할 가능성이 있다고 적혀 있음",
    ),
    EnTemplate(
        "sp3", "주름", "세포", True, None,
        "{inci} ({dose} μg/mL) increased collagen synthesis in fibroblasts by {pct}% ({p}), "
        "indicating that it could be a candidate anti-wrinkle ingredient.",
        "세포 시험에서 섬유아세포에 {name_을} {dose} μg/mL 농도로 처리하자 콜라겐 합성이 "
        "{pct}% 늘었고({p}), 주름 개선 성분 후보가 될 가능성이 있다고 적혀 있어요",
        "섬유아세포, {name} {dose} μg/mL: 콜라겐 합성 {pct}% 증가 ({p}), 주름 개선 성분 후보가 "
        "될 가능성이 있다고 적혀 있음",
    ),
    EnTemplate(
        "sp4", "피지", "사람", True, None,
        "Based on a study of {n} participants over {w} weeks, {c}% {inci} {form_en} may help "
        "control sebum in oily skin ({p}).",
        "사람 연구({n}명, {w}주)에서 {name} {c}% {form_이} 지성 피부의 피지 조절에 도움이 될 "
        "가능성이 있다고 적혀 있어요({p})",
        "{n}명, {w}주, {name} {c}% {form}: 지성 피부의 피지 조절에 도움이 될 가능성이 있다고 "
        "적혀 있음 ({p})",
    ),
    EnTemplate(
        "sp5", "장벽", "세포", True, None,
        "In a 3D epidermal model, {inci} increased filaggrin expression {fold}-fold, suggesting "
        "a possible role in barrier repair.",
        "세포 시험(3D 표피 모델)에서 {name_은} 필라그린 발현을 {fold}배 높였고, "
        "피부 장벽 회복에 도움이 될 가능성이 있다고 적혀 있어요",
        "3D 표피 모델, {name}: 필라그린 발현 {fold}배, 피부 장벽 회복에 도움이 될 가능성이 "
        "있다고 적혀 있음",
    ),
    EnTemplate(
        "sp6", "항산화", None, True, None,
        "These results suggest that {inci} may have potential as an antioxidant ingredient.",
        "논문에는 {name_이} 항산화 성분으로 쓰일 가능성이 있다고 적혀 있어요",
        "{name}: 항산화 성분으로 쓰일 가능성이 있다고 적혀 있음",
    ),
    EnTemplate(
        "sp7", "진정", "사람", True, None,
        "In {n} volunteers with sensitive skin, {c}% {inci} {form_en} reduced the erythema index "
        "(EI) by {pct}% after {w} weeks ({p}), suggesting it might be useful for soothing "
        "sensitive skin.",
        "사람 연구에서 민감한 피부의 {n}명에게 {name} {c}% {form_이} {w}주 뒤 홍반 지수(EI)를 "
        "{pct}% 낮췄고({p}), 민감한 피부를 진정하는 데 도움이 될 가능성이 있다고 적혀 있어요",
        "민감한 피부 {n}명, {name} {c}% {form} {w}주: 홍반 지수(EI) {pct}% 감소 ({p}), "
        "민감한 피부 진정에 도움이 될 가능성이 있다고 적혀 있음",
    ),
    # 성분을 약어로 부름(약어는 문장 안에서 정의) ---------------------------------
    EnTemplate(
        "ab1", "보습", "사람", True, None,
        "{inci} ({abbr}) was tested in {n} volunteers: after {w} weeks of twice-daily use of "
        "{c}% {abbr} {form_en}, stratum corneum hydration rose by {pct}% ({p}).",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} 하루 두 번 {w}주 쓰자 각질층 수분량이 "
        "{pct}% 늘었어요({p})",
        "{n}명, {name} {c}% {form} 하루 두 번 {w}주: 각질층 수분량 {pct}% 증가 ({p})",
    ),
    EnTemplate(
        "ab2", "미백", "세포", True, None,
        "In B16F10 cells, {abbr} ({inci}; {dose} μg/mL, {h} h) reduced melanin content by "
        "{pct}% ({p}).",
        "세포 시험에서 B16F10 세포에 {name_을} {dose} μg/mL 농도로 {h}시간 처리하자 "
        "멜라닌 함량이 {pct}% 줄었어요({p})",
        "B16F10 세포, {name} {dose} μg/mL {h}시간: 멜라닌 함량 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "ab3", "진정", "동물", True, None,
        "{inci} ({abbr}) was applied to mice with irritant-induced ear swelling ({na} per group); "
        "{c}% {abbr} reduced swelling by {pct}% within {d} days ({p}).",
        "동물 시험에서 자극 물질로 일으킨 귀 부종이 있는 생쥐(그룹당 {na}마리)에 {name} {c}%를 "
        "바르자 {d}일 안에 부종이 {pct}% 줄었어요({p})",
        "자극 물질로 일으킨 귀 부종이 있는 생쥐 그룹당 {na}마리, {name} {c}% 바름: "
        "{d}일 안에 부종 {pct}% 감소 ({p})",
    ),
    EnTemplate(
        "ab4", "주름", "사람", True, None,
        "{n} women aged {age1}-{age2} years used {c}% {inci} ({abbr}) {form_en} for {w} weeks; "
        "{abbr} reduced wrinkle depth by {pct}% versus placebo ({p}).",
        "사람 연구에서 {age1}~{age2}세 여성 {n}명이 {name} {c}% {form_을} {w}주 쓰자 "
        "주름 깊이가 위약보다 {pct}% 줄었어요({p})",
        "{age1}~{age2}세 여성 {n}명, {name} {c}% {form} {w}주: 주름 깊이가 위약보다 {pct}% "
        "줄어듦 ({p})",
    ),
    EnTemplate(
        "ab5", "피지", "세포", True, None,
        "{inci} ({abbr}) was tested in sebocytes: {um} μM {abbr} reduced lipid accumulation by "
        "{pct}% after {h} h.",
        "세포 시험에서 피지세포에 {name_을} {um} μM 농도로 {h}시간 처리하자 지질 축적이 "
        "{pct}% 줄었어요",
        "피지세포, {name} {um} μM {h}시간: 지질 축적 {pct}% 감소",
    ),
    # p값 없음 -----------------------------------------------------------------
    EnTemplate(
        "np1", "장벽", "동물", True, None,
        "In hairless mice ({na} per group), {c}% {inci} applied for {w} weeks increased skin "
        "ceramide content by {pct}% compared with vehicle.",
        "동물 시험에서 털 없는 생쥐(그룹당 {na}마리)에 {name} {c}%를 {w}주 바르자 "
        "피부 세라마이드 함량이 유효 성분을 뺀 제형(기제)보다 {pct}% 늘었어요",
        "털 없는 생쥐 그룹당 {na}마리, {name} {c}% {w}주 바름: 피부 세라마이드 함량이 "
        "유효 성분을 뺀 제형(기제)보다 {pct}% 높음",
    ),
    EnTemplate(
        "np2", "항산화", "사람", True, None,
        "After {w} weeks of {c}% {inci} {form_en}, skin oxidative stress markers in {n} "
        "volunteers decreased by {pct}% from baseline.",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} {w}주 쓴 뒤 피부 산화 스트레스 지표가 "
        "처음보다 {pct}% 줄었어요",
        "{n}명, {name} {c}% {form} {w}주: 피부 산화 스트레스 지표가 처음보다 {pct}% 줄어듦",
    ),
    EnTemplate(
        "np3", "피부 톤", "사람", True, None,
        "The ITA° value of {n} subjects increased by {chg} ± {schg} after {w} weeks of {c}% "
        "{inci} {form_en}.",
        "사람 연구에서 {n}명이 {name} {c}% {form_을} {w}주 쓴 뒤 ITA° 값이 {chg} ± {schg} 올랐어요",
        "{n}명, {name} {c}% {form} {w}주: ITA° 값 {chg} ± {schg} 상승",
    ),
    EnTemplate(
        "np4", "미백", "동물", True, None,
        "In UVB-irradiated brown guinea pigs, {c}% {inci} applied for {d} days lowered the "
        "melanin index by {pct}%.",
        "동물 시험에서 자외선(UVB)을 쬔 갈색 기니피그에 {name} {c}%를 {d}일 바르자 "
        "멜라닌 지수가 {pct}% 낮아졌어요",
        "자외선(UVB)을 쬔 갈색 기니피그, {name} {c}% {d}일 바름: 멜라닌 지수 {pct}% 감소",
    ),
)  # fmt: skip
EN_TEMPLATES: tuple[EnTemplate, ...] = BASE_TEMPLATES + NEW_TEMPLATES
NEW_TIDS = frozenset(t.tid for t in NEW_TEMPLATES)

# 새 틀의 모양(문장에서 자동으로 읽음). 한 틀이 여러 모양일 수 있다.
TAG_KO = {
    "no_subject": "시험 대상 없음",
    "no_condition": "농도나 기간 없음",
    "speculation": "결론 · 추측 문장",
    "abbrev": "성분을 약어로 부름",
    "no_p": "p값 없음",
}
KIND_ORDER = ("no_subject", "speculation", "abbrev", "no_condition", "no_p")  # 주 모양 우선순위
SPECULATION_EN = checks.SPECULATION_EN
_CONC_SLOTS, _DUR_SLOTS = {"c", "dose", "um"}, {"w", "d", "h"}


def template_tags(tpl: EnTemplate) -> tuple[str, ...]:
    """틀의 모양(KIND_ORDER 순)."""
    slots = slots_of(tpl.en)
    tags = {
        "no_subject": tpl.subject is None,
        "no_condition": not (slots & _CONC_SLOTS) or not (slots & _DUR_SLOTS),
        "speculation": bool(SPECULATION_EN.search(tpl.en)),
        "abbrev": "abbr" in slots,
        "no_p": not slots & {"p", "pns"},
    }
    return tuple(k for k in KIND_ORDER if tags[k])


# 실제 논문에 가까운 새 모양 틀(새 틀 중 모양이 하나라도 있는 것). B 모양에서 이 틀을 먼저 고를
# 확률(r4 수정 임시 결정: 사용자가 '가장 중요'라고 한 모양이 학습 데이터에 충분히 나오게)
SHAPED_RATE = 0.6


def template_kind(tpl: EnTemplate) -> str:
    """주 모양 하나(우선순위 KIND_ORDER). 새 효능의 기존 모양 틀은 'standard'."""
    tags = template_tags(tpl)
    return tags[0] if tags else "standard"


# 차이 없음 틀의 측정 항목: (효능, 대상) → (영어, 한국어). 세포는 세포주도 함께.
ND_METRIC = {
    ("보습", "사람"): ("stratum corneum hydration", "각질층 수분량"),
    ("피부결", "사람"): ("skin roughness (Ra)", "피부 거칠기(Ra)"),
    ("피부 톤", "사람"): ("the melanin index (MI)", "멜라닌 지수(MI)"),
    ("진정", "사람"): ("the erythema index (EI)", "홍반 지수(EI)"),
    ("항산화", "사람"): ("skin oxidative stress markers", "피부 산화 스트레스 지표"),
    ("미백", "사람"): ("the melanin index (MI)", "멜라닌 지수(MI)"),
    ("주름", "사람"): ("wrinkle depth", "주름 깊이"),
    ("장벽", "사람"): ("TEWL", "경피 수분 손실(TEWL)"),
    ("피지", "사람"): ("sebum output", "피지 분비량"),
    ("보습", "동물"): ("TEWL", "경피 수분 손실(TEWL)"),
    ("피부결", "동물"): ("wrinkle score", "주름 점수"),
    ("피부 톤", "동물"): ("the melanin index", "멜라닌 지수"),
    ("진정", "동물"): ("skin IL-6 levels", "피부 IL-6 수치"),
    ("항산화", "동물"): ("skin ROS levels", "피부 활성산소 수치"),
    ("미백", "동물"): ("the number of DOPA-positive melanocytes", "DOPA 양성 멜라닌세포 수"),
    ("주름", "동물"): ("skin MMP-1 expression", "피부 MMP-1 발현"),
    ("장벽", "동물"): ("skin ceramide content", "피부 세라마이드 함량"),
    ("피지", "동물"): ("sebaceous gland size", "피지선 크기"),
    ("보습", "세포"): ("AQP3 mRNA expression", "AQP3 mRNA 발현"),
    ("피부결", "세포"): ("type I procollagen synthesis", "I형 프로콜라겐 합성"),
    ("피부 톤", "세포"): ("melanin content", "멜라닌 함량"),
    ("진정", "세포"): ("IL-8 secretion", "IL-8 분비량"),
    ("항산화", "세포"): ("intracellular ROS", "세포 안 활성산소"),
    ("미백", "세포"): ("tyrosinase activity", "티로시나아제 활성"),
    ("주름", "세포"): ("collagen synthesis", "콜라겐 합성"),
    ("장벽", "세포"): ("filaggrin expression", "필라그린 발현"),
    ("피지", "세포"): ("lipid accumulation", "지질 축적"),
}
CELL_LINE = {  # 효능 → (영어, 한국어)
    "보습": ("HaCaT keratinocytes", "HaCaT 각질형성세포"),
    "피부결": ("HDF cells", "HDF 세포"),
    "피부 톤": ("B16F10 cells", "B16F10 세포"),
    "진정": ("HaCaT cells", "HaCaT 세포"),
    "항산화": ("HaCaT keratinocytes", "HaCaT 각질형성세포"),
    "미백": ("melanocytes", "멜라닌세포"),
    "주름": ("fibroblasts", "섬유아세포"),
    "장벽": ("HaCaT keratinocytes", "HaCaT 각질형성세포"),
    "피지": ("sebocytes", "피지세포"),
}

# --- C 한국어 정리 칸 ------------------------------------------------------------
# (효능, 대상) → (결과 칸(근거 글), 정답 결과 문장, 방향, 노트 결과(None이면 결과 칸 그대로)).
# 근거 글은 전문 용어(기제)를 그대로 두고, 정답 · 노트는 쉬운 말로 쓴다.
# 차이 없음은 ND_METRIC의 한국어로 만든다.
C_RESULTS: dict[tuple[str, str], tuple[str, str, str | None, str | None]] = {
    ("보습", "사람"): ("각질층 수분량 {b} ± {sb} → {a} ± {sa} AU",
                     "각질층 수분량이 {b} ± {sb}에서 {a} ± {sa} AU로 높아졌어요", "up", None),
    ("보습", "동물"): ("경피 수분 손실(TEWL) {b} ± {sb} → {a} ± {sa} g/m²/h",
                     "경피 수분 손실(TEWL)이 {b} ± {sb}에서 {a} ± {sa} g/m²/h로 줄었어요", "down",
                     None),
    ("보습", "세포"): ("AQP3 mRNA 발현 {fold}배", "AQP3 mRNA 발현이 {fold}배 높아졌어요",
                     None, None),
    ("피부결", "사람"): ("피부 거칠기(Ra) {b} ± {sb} μm → {a} ± {sa} μm",
                      "피부 거칠기(Ra)가 {b} ± {sb} μm에서 {a} ± {sa} μm로 낮아졌어요", "down",
                      None),
    ("피부결", "동물"): ("주름 점수 대조군 대비 {pct}% 낮음",
                      "주름 점수가 대조군보다 {pct}% 낮았어요",
                      None, "주름 점수가 대조군보다 {pct}% 낮음"),
    ("피부결", "세포"): ("I형 프로콜라겐 합성 {pct}% 증가", "I형 프로콜라겐 합성이 {pct}% 늘었어요",
                      None, None),
    ("피부 톤", "사람"): ("멜라닌 지수(MI) {b} ± {sb} → {a} ± {sa}",
                       "멜라닌 지수(MI)가 {b} ± {sb}에서 {a} ± {sa}로 낮아졌어요", "down", None),
    ("피부 톤", "동물"): ("멜라닌 지수 기제 대비 {pct}% 낮음",
                       "멜라닌 지수가 유효 성분을 뺀 제형(기제)보다 {pct}% 낮았어요", None,
                       "멜라닌 지수가 유효 성분을 뺀 제형(기제)보다 {pct}% 낮음"),
    ("피부 톤", "세포"): ("멜라닌 함량 대조군의 {mc} ± {smc}%",
                       "멜라닌 함량이 대조군의 {mc} ± {smc}%로 줄었어요", None,
                       "멜라닌 함량이 대조군의 {mc} ± {smc}%"),
    ("진정", "사람"): ("홍반 지수(EI) 처음 대비 {pct}% 낮음",
                     "홍반 지수(EI)가 처음보다 {pct}% 낮아졌어요", None,
                     "홍반 지수(EI)가 처음보다 {pct}% 낮음"),
    ("진정", "동물"): ("피부 IL-6 수치 {b} ± {sb} → {a} ± {sa} pg/mg 단백질",
                     "피부 IL-6 수치가 {b} ± {sb}에서 {a} ± {sa} pg/mg 단백질로 낮아졌어요",
                     "down", None),
    ("진정", "세포"): ("IL-8 분비량 {b} ± {sb} → {a} ± {sa} pg/mL",
                     "IL-8 분비량이 {b} ± {sb}에서 {a} ± {sa} pg/mL로 줄었어요", "down", None),
    ("항산화", "사람"): ("피부 산화 스트레스 지표 {pct}% 감소",
                      "피부 산화 스트레스 지표가 {pct}% 낮아졌어요", None, None),
    ("항산화", "동물"): ("피부 활성산소 수치 {b} ± {sb} → {a} ± {sa} RFU",
                      "피부 활성산소 수치가 {b} ± {sb}에서 {a} ± {sa} RFU로 낮아졌어요", "down",
                      None),
    ("항산화", "세포"): ("세포 안 활성산소 {pct}% 감소", "세포 안 활성산소가 {pct}% 줄었어요", None,
                      None),
    ("미백", "사람"): ("멜라닌 지수(MI) {b} ± {sb} → {a} ± {sa}",
                     "멜라닌 지수(MI)가 {b} ± {sb}에서 {a} ± {sa}로 낮아졌어요", "down", None),
    ("미백", "동물"): ("DOPA 양성 멜라닌세포 수 {pct}% 감소",
                     "DOPA 양성 멜라닌세포 수가 {pct}% 줄었어요", None, None),
    ("미백", "세포"): ("티로시나아제 억제율 {pct}%", "티로시나아제 억제율이 {pct}%였어요",
                     None, None),
    ("주름", "사람"): ("눈가 주름 깊이 처음 대비 {pct}% 감소",
                     "눈가 주름 깊이가 처음보다 {pct}% 줄었어요", None,
                     "눈가 주름 깊이가 처음보다 {pct}% 줄어듦"),
    ("주름", "동물"): ("피부 MMP-1 발현 대조군 대비 {pct}% 낮음",
                     "피부 MMP-1 발현이 대조군보다 {pct}% 낮았어요", None,
                     "피부 MMP-1 발현이 대조군보다 {pct}% 낮음"),
    ("주름", "세포"): ("콜라겐 합성 {pct}% 증가", "콜라겐 합성이 {pct}% 늘었어요", None, None),
    ("장벽", "사람"): ("경피 수분 손실(TEWL) {b} ± {sb} → {a} ± {sa} g/m²/h",
                     "경피 수분 손실(TEWL)이 {b} ± {sb}에서 {a} ± {sa} g/m²/h로 줄었어요", "down",
                     None),
    ("장벽", "동물"): ("피부 세라마이드 함량 기제 대비 {pct}% 높음",
                     "피부 세라마이드 함량이 유효 성분을 뺀 제형(기제)보다 {pct}% 높았어요", None,
                     "피부 세라마이드 함량이 유효 성분을 뺀 제형(기제)보다 {pct}% 높음"),
    ("장벽", "세포"): ("필라그린 발현 {fold}배", "필라그린 발현이 {fold}배 높아졌어요", None, None),
    ("피지", "사람"): ("이마 피지 분비량 {b} ± {sb} → {a} ± {sa} μg/cm²",
                     "이마 피지 분비량이 {b} ± {sb}에서 {a} ± {sa} μg/cm²로 줄었어요", "down",
                     None),
    ("피지", "동물"): ("피지선 크기 {pct}% 감소", "피지선 크기가 {pct}% 줄었어요", None, None),
    ("피지", "세포"): ("지질 축적 {pct}% 감소", "지질 축적이 {pct}% 줄었어요", None, None),
}  # fmt: skip
C_ANIMALS = ("털 없는 생쥐", "랫드", "기니피그")
ANIMAL_KO = {"랫드": "쥐(랫드)"}  # 정답 · 노트에서 쉬운 말로(근거 글은 그대로)

# --- 숫자 칸(역할) ---------------------------------------------------------------
# 역할마다 (칸 이름들, 영어 근거에서 찾을 정규식, 한국어 근거(A · C)에서 찾을 글,
# 정답에 있어야 할 글).
# 정규식 · 글의 {칸}에는 값이 들어간다(정규식에는 re.escape한 값).
ROLE_SPECS: tuple[tuple[str, tuple[str, ...], str, str, str], ...] = (
    ("농도", ("c",), r"{c}% (?:{inci}|{abbr})", "{c}%", "{name} {c}%"),
    ("대상 수", ("n",), r"{n} (?:volunteers|subjects|participants|women)\b", "{n}명", "{n}명"),
    ("대상 수", ("na",), r"{na} (?:per group|rats)\b", "{na}마리", "{na}마리"),
    ("기간", ("w",), r"(?:{w} weeks|week {w})\b", "{w}주", "{w}주"),
    ("기간", ("d",), r"(?:{d} days|day {d})\b", "{d}일", "{d}일"),
    ("기간", ("h",), r"{h}(?:-h| h)\b", "{h}시간", "{h}시간"),
    ("농도", ("dose",), r"{dose} μg/mL", "{dose} μg/mL", "{dose} μg/mL"),
    ("농도", ("um",), r"{um} μM", "{um} μM", "{um} μM"),
    ("결과값", ("b", "sb"), r"{b} ± {sb}", "{b} ± {sb}", "{b} ± {sb}"),
    ("결과값", ("a", "sa"), r"{a} ± {sa}", "{a} ± {sa}", "{a} ± {sa}"),
    ("결과값", ("pct",), r"{pct}%", "{pct}%", "{pct}%"),
    ("결과값", ("fold",), r"{fold}-fold", "{fold}배", "{fold}배"),
    ("결과값", ("via",), r"{via}%", "{via}%", "{via}%"),
    ("결과값", ("ic", "sic"), r"{ic} ± {sic} μ(?:M|g/mL)", "{ic} ± {sic}", "{ic} ± {sic}"),
    ("결과값", ("mc", "smc"), r"{mc} ± {smc}%", "{mc} ± {smc}%", "{mc} ± {smc}%"),
    ("결과값", ("chg", "schg"), r"{chg} ± {schg}", "{chg} ± {schg}", "{chg} ± {schg}"),
    ("결과값", ("neg", "sneg"), r"−{neg} ± {sneg}", "−{neg} ± {sneg}", "−{neg} ± {sneg}"),
    ("결과값", ("neg2", "sneg2"), r"−{neg2} ± {sneg2}", "−{neg2} ± {sneg2}", "−{neg2} ± {sneg2}"),
    ("조건", ("uv",), r"{uv} mJ/cm²", "{uv} mJ/cm²", "{uv} mJ/cm²"),
    ("조건", ("amt",), r"{amt} mg/cm²", "{amt} mg/cm²", "{amt} mg/cm²"),
    ("대상", ("age1", "age2"), r"{age1}-{age2} years", "{age1}~{age2}세", "{age1}~{age2}세"),
    ("p값", ("p",), r"\({p}[;)]|; {p}\)", "({p})", "({p})"),
    ("p값", ("pns",), r"\({pns}[;)]|; {pns}\)", "({pns})", "({pns})"),
)
_SLOT = re.compile(r"\{(\w+)\}")


_NUM_RO = re.compile(r"(\d)로(?=[\s,.(]|$)")


def num_josa(text: str) -> str:
    """숫자 바로 뒤 '로'를 읽는 소리에 맞춘다.
    끝 숫자가 0 · 3 · 6(영 · 삼 · 육, 십 · 백)이면 '으로'."""
    return _NUM_RO.sub(lambda m: m.group(1) + ("으로" if m.group(1) in "036" else "로"), text)


def slots_of(text: str) -> set[str]:
    return set(_SLOT.findall(text))


SHAPED_TIDS = frozenset(t.tid for t in NEW_TEMPLATES if template_tags(t))


def _f(x: float) -> str:
    return f"{x:.1f}"


def make_slots(rng: random.Random, name: str, direction: str | None) -> dict[str, str]:
    """틀에 넣을 가상 값(쓰지 않는 칸도 만든다. 값을 뽑는 순서를 틀마다 같게 하려고)."""
    form = rng.choice(tuple(FORM_EN))
    base, delta = rng.uniform(20, 60), rng.uniform(3, 12)
    after = base + delta if direction == "up" else base - delta
    neg = rng.uniform(3, 8)
    s = {
        "name": name,
        "inci": inci(name),
        "abbr": abbr(inci(name)),
        "form": form,
        "form_en": FORM_EN[form],
        "form_을": gold.josa(form, "을/를"),
        "form_이": gold.josa(form, "이/가"),
        "form_으로": josa_ko(form, "으로/로"),
        "name_을": gold.josa(name, "을/를"),
        "name_은": gold.josa(name, "은/는"),
        "name_이": gold.josa(name, "이/가"),
        "n": str(rng.randrange(20, 62, 2)),
        "na": str(rng.choice((6, 8, 10, 12))),
        "c": rng.choice(("0.5", "1", "2", "3", "5")),
        "w": rng.choice(("4", "8", "12")),
        "d": rng.choice(("7", "14", "21", "28")),
        "h": rng.choice(("24", "48", "72")),
        "dose": rng.choice(("10", "25", "50", "100")),
        "um": rng.choice(("5", "10", "20", "40")),
        "b": _f(base),
        "sb": _f(rng.uniform(1, 6)),
        "a": _f(after),
        "sa": _f(rng.uniform(1, 6)),
        "pct": _f(rng.uniform(8, 35)),
        "p": rng.choice(("p < 0.05", "p < 0.01", "p < 0.001", "p = 0.003", "p = 0.02")),
        "pns": rng.choice(("p = 0.21", "p = 0.38", "p = 0.47", "p = 0.64")),
        "fig": str(rng.randint(1, 5)),
        "fold": rng.choice(("1.4", "1.8", "2.3", "2.9")),
        "via": rng.choice(("85", "90", "95")),
        "ic": _f(rng.uniform(10, 80)),
        "sic": _f(rng.uniform(1, 5)),
        "mc": _f(rng.uniform(55, 85)),
        "smc": _f(rng.uniform(2, 6)),
        "chg": _f(rng.uniform(3, 8)),
        "schg": _f(rng.uniform(0.5, 2.5)),
        "neg": _f(neg),
        "sneg": _f(rng.uniform(0.5, 2.0)),
        "neg2": _f(neg - rng.uniform(1.0, 2.5)),
        "sneg2": _f(rng.uniform(0.5, 2.0)),
        "uv": rng.choice(("50", "100", "150")),
        "amt": "2",
        "age1": rng.choice(("25", "28", "30", "35")),
        "age2": rng.choice(("45", "50", "55")),
        "year": str(rng.randint(*YEARS)),
    }
    return s


def roles(slots: dict[str, str], used: set[str], shape: str) -> list[dict[str, str]]:
    """근거에 나온 숫자 칸마다 {역할, 근거에서 찾을 정규식, 정답에 있어야 할 글}."""
    out = []
    esc = {k: re.escape(v) for k, v in slots.items()}
    for role, names, en_re, ko_fact, answer in ROLE_SPECS:
        if not set(names) <= used:
            continue
        if shape == "B":
            fact_re = en_re.format(**esc)
        else:
            fact_re = re.escape(ko_fact.format(**slots))
        if shape == "C" and names == ("c",):
            fact_re = re.escape(f"{slots['c']}% {slots['form']}")
        out.append({"role": role, "fact": fact_re, "answer": answer.format(**slots)})
    return out


def en_template(rng: random.Random, effect: str, subject: str | None, improved: bool,
                used: Counter[str] | None = None, mode: str = "fixed") -> EnTemplate:  # fmt: skip
    """맞는 틀 중 하나. used(틀 id별 사용 수)를 주면 덜 쓴 틀부터 고른다.

    mode: fixed = 그 시험 대상의 틀만, free = 시험 대상 없는 틀도 함께(시험 대상을 정하지 않은
    근거), none = 시험 대상 없는 틀만."""
    if not improved:
        pool = [t for t in EN_TEMPLATES if t.effect is None and t.subject == subject]
    else:
        same = [t for t in EN_TEMPLATES if t.effect == effect]
        if mode == "none":
            pool = [t for t in same if t.subject is None]
        else:
            pool = [t for t in same if t.subject == subject
                    or (mode == "free" and t.subject is None)]  # fmt: skip
    if not pool:
        raise ValueError(f"맞는 영어 틀이 없습니다: {effect} {subject} {improved} {mode}")
    if improved:  # r4 수정: 새 모양 틀(SHAPED_TIDS)을 SHAPED_RATE 확률로 먼저 고른다
        shaped = [t for t in pool if t.tid in SHAPED_TIDS]
        rest = [t for t in pool if t.tid not in SHAPED_TIDS]
        want = rng.random() < SHAPED_RATE
        pool = (shaped if want else rest) or pool
    if used is not None:
        least = min(used[t.tid] for t in pool)
        pool = [t for t in pool if used[t.tid] == least]
    tpl = rng.choice(pool)
    if used is not None:
        used[tpl.tid] += 1
    return tpl


def fill(tpl: EnTemplate, s: dict[str, str], effect: str) -> dict[str, str]:
    """차이 없음 틀의 metric · 세포주 칸을 채운다."""
    if tpl.effect is None:
        s["metric_en"], s["metric_ko"] = ND_METRIC[(effect, tpl.subject)]
        s["metric_이"] = josa_ko(s["metric_ko"], "이/가")
        s["cell_en"], s["cell_ko"] = CELL_LINE[effect]
    return s


def b_paper(rng: random.Random, name: str, effect: str, subject: str, improved: bool,
            used: Counter[str] | None = None, mode: str = "fixed"):  # fmt: skip
    """B 모양: (근거 글, 정답 문장(번호 앞), 노트 줄, 역할 목록, 틀 id, 시험 대상(None 가능))."""
    tpl = en_template(rng, effect, subject, improved, used, mode)
    s = fill(tpl, make_slots(rng, name, tpl.direction), effect)
    sentence = tpl.en.format(**s)
    value = f"{name}({s['inci']}) 관련 논문: {sentence} ({s['year']})"
    slots = slots_of(tpl.en)
    return (value, num_josa(tpl.ko.format(**s)), tpl.note.format(**s), roles(s, slots, "B"),
            tpl.tid, tpl.subject)  # fmt: skip


def c_paper(rng: random.Random, name: str, effect: str, subject: str, improved: bool):
    """C 모양: (근거 글, 정답 문장(번호 앞, 효능 분류로 시작), 노트 줄, 역할 목록)."""
    res, res_ko, direction, res_note = C_RESULTS[(effect, subject)]
    s = make_slots(rng, name, direction)
    p = s["p"] if improved else s["pns"]
    if not improved:
        metric = ND_METRIC[(effect, subject)][1]
        # r4 수정: 근거 글에 '대조군' · '유의한'이 없으니 정답에도 채우지 않는다
        res, res_ko = f"{metric} 차이 없음", f"{metric}에서는 차이가 없었어요"
        res_note = f"{josa_ko(metric, '이/가')} 차이 없음"
    res_note = res if res_note is None else res_note
    animal = rng.choice(C_ANIMALS)
    animal_ko = ANIMAL_KO.get(animal, animal)
    cell = CELL_LINE[effect][1]
    if subject == "사람":
        who, dose, dur = f"사람 {s['n']}명", f"{s['c']}% {s['form']}", f"{s['w']}주"
        how = f"{s['n']}명이 {name} {s['c']}% {s['form_을']} {s['w']}주 쓴 결과"
        bare = f"{s['n']}명"
        used = {"n", "c", "w"}
    elif subject == "동물":
        who, dose, dur = f"동물({animal} {s['na']}마리)", f"{s['c']}% {s['form']}", f"{s['w']}주"
        how = f"{animal_ko} {s['na']}마리에 {name} {s['c']}% {s['form_을']} {s['w']}주 쓴 결과"
        bare = f"{animal_ko} {s['na']}마리"
        used = {"na", "c", "w"}
    else:
        who, dose, dur = f"세포({cell})", f"{s['dose']} μg/mL", f"{s['h']}시간"
        how = f"{cell}에 {s['name_을']} {s['dose']} μg/mL 농도로 {s['h']}시간 처리한 결과"
        bare = cell
        used = {"dose", "h"}
    res, res_ko, res_note = res.format(**s), res_ko.format(**s), res_note.format(**s)
    used |= slots_of(C_RESULTS[(effect, subject)][0]) if improved else set()
    used.add("p" if improved else "pns")
    value = (
        f"{name} 관련 논문 정리: 시험 대상: {who} / 농도 · 제형: {dose} / 기간: {dur} / "
        f"결과: {res} ({p}) / 효능 분류: {effect}"
    )
    answer = num_josa(f"{effect} 쪽 {SUBJECT_KO[subject]}에서는 {how} {res_ko}({p})")
    note = f"{bare}, {name} {dose}, {dur}: {res_note} ({p})"
    return value, answer, note, roles(s, used, "C")


def term_hits(en: str) -> list[str]:
    """영어 글에 나온 용어 표 항목(긴 것부터, 겹치지 않게, 낱말 경계로: 'rose'의 ROS는 아님)."""
    text, hits = en, []
    for term in sorted(EN_KO_TERMS, key=len, reverse=True):
        pat = re.compile(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", re.I)
        m = pat.search(text)
        while m:
            hits.append(term)
            text = text[: m.start()] + " " * len(term) + text[m.end() :]
            m = pat.search(text)
    return list(dict.fromkeys(hits))


def verb_hits(en: str) -> list[tuple[str, str, str, str]]:
    """영어 글에 나온 동사 표 항목."""
    return [v for v in EN_KO_VERBS if re.search(v[1], en, re.I)]


def term_table_md() -> list[str]:
    lines = ["| 영어 | 한국어 |", "|---|---|"]
    lines += [f"| {en} | {ko} |" for en, ko in EN_KO_TERMS.items()]
    lines += ["", "| 영어 동사 | 한국어 |", "|---|---|"]
    lines += [f"| {en} | {ko} |" for en, _re, ko, _ko_re in EN_KO_VERBS]
    lines += ["", "| 영어 단위 | 한국어 |", "|---|---|"]
    lines += [f"| {en} | {ko} |" for en, ko in UNIT_KO.items()]
    return lines


def all_rendered(seed: int = 0) -> list[tuple[EnTemplate, str, str, str, str]]:
    """틀마다(차이 없음 틀은 효능마다) 한 번씩 채운 (틀, 효능, 영어, 정답, 노트). 테스트용."""
    rng = random.Random(seed)
    out = []
    for tpl in EN_TEMPLATES:
        for effect in [tpl.effect] if tpl.effect else list(CELL_LINE):
            s = fill(tpl, make_slots(rng, "루미아추출물", tpl.direction), effect)
            out.append((tpl, effect, tpl.en.format(**s), num_josa(tpl.ko.format(**s)),
                        tpl.note.format(**s)))  # fmt: skip
    return out


def shape_counter() -> dict[str, Any]:
    return {shape: 0 for shape in SHAPES}
