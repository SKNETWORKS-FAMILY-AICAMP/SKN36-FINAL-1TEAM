"""규제 원문에 글로 적힌 최대 농도를 제품 종류별 숫자로 옮기는 표 (05_regulations.py 5-2에서 사용).

2026-12-23 추가. 원문을 (관할, 목록, 번호)마다 읽고 정했다. 성분마다가 아니라 원문 항목마다 한 번만 적는다.
값은 (남기는 제품 %, 씻어내는 제품 %, 기준 물질, 메모). None = 원문에 그 제품 종류의 숫자가 없음(한도 없음이 아님).
우리 제품(토너·세럼·크림 = 남기는, 클렌저 = 씻어내는)에 쓰는 한도만 옮기고 두발·염모·손톱·구강 전용 한도는 옮기지 않는다.
"""

import re

ALL3, EU_UK = ("ASEAN", "EU", "UK"), ("EU", "UK")
PARABEN = (0.4, 0.4, "acid", "단일 에스터 0.4 % · 에스터 혼합 합계 0.8 %")
PARABEN_MIX = (None, None, "", "0.8 %는 에스터 혼합 합계 한도라 숫자 칸에 넣지 않음 — 단일 에스터 0.4 %는 같은 성분의 6번 행")
PARABEN_LONG = (0.14, 0.14, "acid", "프로필·부틸파라벤 합계 0.14 % · 에스터 혼합 합계 0.8 %")
MIX_MCI = "MCI/MI 3:1 혼합물 기준"
CETRIMONIUM = "얼굴 제품 한도 · 세트리모늄·스테아트리모늄클로라이드 합계 · 두발 제품 별도"
BEHENTRIMONIUM = "얼굴 제품 한도 · 세트리모늄·스테아트리모늄·베헨트리모늄클로라이드 합계 · 두발 제품 별도"
AMINE_NOTE = (None, None, "", "최대 농도 한도 아님 — 2급 아민 불순물 기준만 있음")
ACRYLAMIDE_NOTE = (None, None, "", "최대 농도 한도 아님 — 잔류 아크릴아마이드 기준만 있음")
BORATE_NOTE = (None, None, "", "밀납·백납 유화 목적으로만 0.76 %(밀납·백납 양의 1/2 이하) · 다른 목적은 배합 금지")
PEANUT_NOTE = (None, None, "", "최대 농도 한도 아님 — 땅콩 단백질 불순물 기준만 있음")

# ASEAN III A6 '글라이콜릭·락틱애씨드와 흔한 염·단순 에스터'(#71). 05가 규제 행을 만들고 verify_outputs.py가 빠진 것을 찾는 데 함께 쓴다.
# 산과 단순한 금속·암모늄 염: 산으로 합쳐 10 %
AHA_LIMIT = (
    "GLYCOLIC ACID", "SODIUM GLYCOLATE", "AMMONIUM GLYCOLATE",
    "LACTIC ACID", "SODIUM LACTATE", "POTASSIUM LACTATE", "AMMONIUM LACTATE", "CALCIUM LACTATE",
    "MAGNESIUM LACTATE", "ZINC LACTATE", "ALUMINUM LACTATE",
)  # fmt: skip
# 원문에 이름이 없어 '흔한 염·단순 에스터'에 드는지 정하지 못한 것: 숫자를 비우고 '확인 필요'로 잇는다
AHA_CHECK = (
    # 알코올 하나와 산 하나로 된 에스터
    "METHYL LACTATE", "ETHYL LACTATE", "BUTYL LACTATE", "LAURYL LACTATE", "MYRISTYL LACTATE",
    "CETYL LACTATE", "STEARYL LACTATE", "ISOSTEARYL LACTATE", "OLEYL LACTATE",
    "OCTYLDODECYL LACTATE", "C12-13 ALKYL LACTATE", "C12-15 ALKYL LACTATE", "MENTHYL LACTATE",
    "CHOLESTERYL LACTATE", "GLYCERYL LACTATE", "ISOSTEARYL GLYCOLATE",
    # 유기 아민염·겹염
    "TEA-LACTATE", "SODIUM ALUMINUM LACTATE", "SODIUM ALUMINUM CHLOROHYDROXY LACTATE",
    "SODIUM LACTATE METHYLSILANOL", "NIACINAMIDE LACTATE", "NIACINAMIDE GLYCOLATE",
    "PHYTOSPHINGOSINE LACTATE", "PHYTOSPHINGOSINE GLYCOLATE", "ETHYL HYDROXY PICOLINIUM LACTATE",
    "METHYL HYDROXYCETYL GLUCAMINIUM LACTATE", "PEG-5 STEARYL AMMONIUM LACTATE",
    "DISOYAMIDOETHYL HYDROXYETHYL AMMONIUM LACTATE", "CHITOSAN LACTATE", "CHITOSAN GLYCOLATE",
    "BEHENAMIDOPROPYL DIMETHYLAMINE LACTATE", "COCAMIDOPROPYL DIMETHYLAMINE LACTATE",
    "COCAMIDOPROPYL MORPHOLINE LACTATE", "ISOSTEARAMIDOPROPYL DIMETHYLAMINE LACTATE",
    "ISOSTEARAMIDOPROPYL DIMETHYLAMINE GLYCOLATE", "ISOSTEARAMIDOPROPYL MORPHOLINE LACTATE",
    "OLEAMIDOPROPYL DIMETHYLAMINE LACTATE", "OLEAMIDOPROPYL DIMETHYLAMINE GLYCOLATE",
    "OLIVAMIDOPROPYL DIMETHYLAMINE LACTATE", "PALMITAMIDOPROPYL DIMETHYLAMINE LACTATE",
    "PALMITOLEAMIDOPROPYL DIMETHYLAMINE LACTATE", "RICINOLEAMIDOPROPYL DIMETHYLAMINE LACTATE",
    "STEARAMIDOPROPYL DIMETHYLAMINE LACTATE", "STEARAMIDOPROPYL MORPHOLINE LACTATE",
    "SUNFLOWERSEEDAMIDOPROPYL DIMETHYLAMINE LACTATE",
    "SUNFLOWERSEEDAMIDOPROPYL MORPHOLINE LACTATE",
    "WHEAT GERMAMIDOPROPYL DIMETHYLAMINE LACTATE",
    # 여러 산이 붙었거나 큰 분자에 붙은 에스터
    "GLYCERETH-5 LACTATE", "GLYCERETH-7 LACTATE", "GLYCERETH-7 GLYCOLATE",
    "GLYCERYL STEARATE LACTATE", "GLYCERYL PALMITATE LACTATE", "GLYCERYL COCOATE/CITRATE/LACTATE",
    "GLYCERYL CITRATE/LACTATE/LINOLEATE/OLEATE", "MONOGLYCERIDES LACTATE(JPN)",
    "HYDROGENATED TALLOW GLYCERIDE LACTATE", "POLYGLYCERYL-3 LACTATE/LAURATE",
    "MONOSACCHARIDE LACTATE CONDENSATE", "DIMETHICONOL LACTATE", "DIMETHICONE PEG-7 LACTATE",
    "CHITIN GLYCOLATE",
)  # fmt: skip
# 이름에 LACTATE·GLYCOLATE가 있지만 산이 그대로 염·에스터가 된 것이 아니라 잇지 않는 것
AHA_SKIP = {
    "LACTATE DEHYDROGENASE": "효소",
    "BUTYL PHTHALYL BUTYL GLYCOLATE": "프탈산이 붙은 가소제",
    "SODIUM ISOSTEAROYL LACTATE": "지방산이 붙은 락틸레이트 계열",
    "LAURYL LACTYL LACTATE": "락틱애씨드 두 개가 이어진 산의 에스터",
    "TRIMETHYLSILYL TRIMETHYLSILOXY LACTATE": "산의 하이드록시기까지 실릴로 막힌 것",
    "TRIMETHYLSILYL TRIMETHYLSILOXY GLYCOLATE": "산의 하이드록시기까지 실릴로 막힌 것",
}
AHA_NAME = re.compile(r"\b(?:LACTATE|GLYCOLATE)\b")  # THIOGLYCOLATE·THIOLACTATE는 다른 산이라 걸리지 않음
NEED_CHECK = "확인 필요"  # limit_note가 이 말로 시작하면 TL-04 판정은 status·conditions와 관계없이 '확인 필요'


def aha_raw_name(inci):
    """규제 행의 원문 이름 칸에 적을 표기(줄임말만 대문자)"""
    return re.sub(r"\b(?:tea|peg|jpn)\b", lambda m: m[0].upper(), inci.capitalize(), flags=re.I)


# (관할, 목록, 원문 번호) → 한도
BY_REF: dict[tuple[str, str, str], tuple] = {}


def _add(jurs, list_type, refs, value):
    for j in jurs:
        for ref in refs.split():
            key = (j, list_type, ref)
            if key in BY_REF:
                raise ValueError(f"한도표 중복 키: {key}")
            BY_REF[key] = value


# ── EU·영국·ASEAN 보존제 ──
_add(ALL3, "preservative", "12", PARABEN)
_add(ALL3, "preservative", "12a", PARABEN_LONG)
_add(ALL3, "preservative", "1a 3 14", (0.5, 0.5, "acid", ""))
_add(ALL3, "preservative", "2", (2, 2, "acid", ""))
_add(ALL3, "preservative", "4", (0.6, 0.6, "acid", ""))
_add(ALL3, "preservative", "18", (0.2, 0.2, "acid", ""))
_add(ALL3, "preservative", "7", (0.15, 0.2, "phenol", ""))
_add(ALL3, "preservative", "9", (0.2, 0.2, "free SO2", ""))
_add(ALL3, "preservative", "32", (0.2, None, "", "얼굴 크림 0.2 % · 두발·발 제품 별도 · 그 밖 제품은 원문에 없음"))
_add(ALL3, "preservative", "35", (0.5, 1, "", ""))
_add(ALL3, "preservative", "39", (None, 0.0015, "", f"씻어내는 제품만 · {MIX_MCI}"))
_add(ALL3, "preservative", "42", (0.3, 0.3, "chlorhexidine", ""))
_add(ALL3, "preservative", "52", (0.004, 0.004, "silver chloride", ""))
_add(ALL3, "preservative", "54", (0.1, 0.1, "benzalkonium chloride", ""))
_add(ALL3, "preservative", "58", (0.4, 0.4, "", "(b) 그 밖 제품 0.4 % · 구강청결제 별도"))
_add(ALL3, "preservative", "59", (0.2, 0.2, "", "구강·눈 제품 사용 금지"))
_add(EU_UK, "preservative", "24", (0.2, 0.2, "", "점막에 쓰는 제품 사용 금지"))
_add(EU_UK, "preservative", "53", (0.1, 0.1, "", "구강 제품 제외"))
_add(("EU",), "preservative", "23", (0.2, 0.2, "", "구강청결제 제외"))
_add(("ASEAN",), "preservative", "8", (None, 0.5, "", "씻어내는 제품만 · 두발 제품 1 % 별도"))
_add(("ASEAN",), "preservative", "25", (None, 0.3, "", "(a) 얼굴 클렌저 등 0.3 % · 남기는 얼굴 제품은 파우더·컨실러만"))
_add(("ASEAN",), "preservative", "55", (None, 0.15, "", "씻어내는 제품만"))
# ── EU·영국·ASEAN 자외선 차단 ──
_add(ALL3, "uv_filter", "22", (5, 5, "acid", ""))
_add(ALL3, "uv_filter", "7 24", (10, 10, "acid", ""))
_add(ALL3, "uv_filter", "6", (8, 8, "acid", ""))
_add(ALL3, "uv_filter", "9", (6, 6, "acid", ""))
_add(ALL3, "uv_filter", "4", (6, 6, "", "얼굴·손·입술 제품 6 %(분사형 제외) · 몸 제품 2.2 % · 그 밖 0.5 %"))
_add(("EU",), "uv_filter", "3", (7.34, 7.34, "", "얼굴 제품만 · 추진제 분사형 제외"))
# ── EU·영국·ASEAN 제한 성분 ──
_add(ALL3, "restricted", "24", (1, 1, "zinc", ""))
_add(ALL3, "restricted", "62", (2.5, None, "", "(a) 남기는 제품 2.5 % · (b) 씻어내는 제품은 숫자 한도 없음(조건만)"))
_add(ALL3, "restricted", "60 61", AMINE_NOTE)
_add(ALL3, "restricted", "66", ACRYLAMIDE_NOTE)
_add(ALL3, "restricted", "4", (6, 6, "NH3", ""))
_add(ALL3, "restricted", "54", (None, 2, "", "씻어내는 제품만"))
_add(ALL3, "restricted", "57", (2.1, 2.1, "strontium", "(b) 얼굴 제품·샴푸 2.1 % · 스트론튬 화합물 합계 · 구강 제품 별도"))
_add(ALL3, "restricted", "96", (0.03, 0.03, "", "(c) 그 밖 제품 0.03 % · 향수류 별도"))
_add(ALL3, "restricted", "97", (0.042, 0.042, "", "(c) 그 밖 제품 0.042 % · 향수류 별도"))
_add(("ASEAN",), "restricted", "286", (0.5, 0.5, "", CETRIMONIUM))
_add(("ASEAN",), "restricted", "287", (3, 3, "", BEHENTRIMONIUM))
_add(("ASEAN",), "restricted", "288", (None, 0.3, "", "얼굴 클렌저 등 0.3 % · 보존 외 목적 · 남기는 얼굴 제품은 파우더·컨실러만 · 싱가포르 사용 불가"))
_add(EU_UK, "restricted", "286", (0.5, None, "", CETRIMONIUM))
_add(EU_UK, "restricted", "287", (3, None, "", BEHENTRIMONIUM))
_add(("ASEAN",), "restricted", "313", (3, 4, "", ""))
_add(EU_UK, "restricted", "257", (3, 4, "", ""))
_add(("ASEAN",), "restricted", "324 325 327", (0.01, 0.1, "", ""))
_add(EU_UK, "restricted", "308 309", (0.01, 0.1, "", ""))
_add(("ASEAN",), "restricted", "322", PEANUT_NOTE)
_add(EU_UK, "restricted", "306", PEANUT_NOTE)
_add(("ASEAN",), "restricted", "102", (0.01, 0.01, "", "원문 100 mg/kg"))
_add(EU_UK, "restricted", "194", (0.01, 0.01, "", "원문 100 mg/kg"))
_add(("ASEAN",), "restricted", "339", (0.1, 0.2, "", ""))
_add(("EU",), "restricted", "323", (0.1, 0.2, "", ""))
_add(("UK",), "restricted", "321", (0.1, 0.2, "", ""))
_add(("ASEAN",), "restricted", "346", (1, 1, "", "(a) 얼굴(목)·손의 남기는 제품과 모든 씻어내는 제품 1 % · (b) 몸에 남기는 제품 0.2 %"))
_add(("EU",), "restricted", "375", (1, 1, "", "얼굴·손 제품만"))
_add(("UK",), "restricted", "323", (1, 1, "", "얼굴·손 제품만"))
_add(("ASEAN",), "restricted", "1a", (3, 3, "boric acid", "(c) 그 밖 제품 3 % · 탤크·구강 제품 별도 · 목욕·파마 제품 제외"))
_add(("ASEAN",), "restricted", "65", (0.1, 0.1, "benzalkonium chloride", "(b) 그 밖 제품 0.1 % · (a) 씻어내는 두발 제품 3 % 별도"))
_add(EU_UK, "restricted", "65", (None, None, "", "씻어내는 두발 제품 전용(3 %) — 우리 제품 해당 없음"))
_add(EU_UK, "restricted", "102", (0.0002, 0.001, "", "향수·향 크림 별도"))
_add(EU_UK, "restricted", "134", (2, None, "", "(a) 남기는 제품 2 % · 씻어내는 제품은 원문에 숫자 없음"))
_add(EU_UK, "restricted", "156", (0.4, None, "cumin oil", "(a) 남기는 제품 0.4 % · 씻어내는 제품은 원문에 숫자 없음"))
_add(EU_UK, "restricted", "157 158 160 161 162 163 165 73", (0.02, 0.02, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "166 178", (0.002, 0.002, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "169", (0.1, 0.1, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "173", (0.002, 0.002, "", "단독 사용 기준 · 메틸헵틴카보네이트와 합계 0.01 %"))
_add(EU_UK, "restricted", "89", (0.01, 0.01, "", "단독 사용 기준 · 메틸옥틴카보네이트와 합계 0.01 %"))
_add(EU_UK, "restricted", "174", (0.3, 0.3, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "175", (0.01, 0.01, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "177", (0.06, 0.06, "", "(b) 구강용 외 제품"))
_add(EU_UK, "restricted", "182", (0.1, 0.2, "", "향수·향 크림 별도 · 구강 제품 제외"))
_add(("EU",), "restricted", "324", (0.06, 0.06, "", "(a) 남기는 피부 제품 · (g) 씻어내는 피부 제품 · 만 6세 미만 제품 사용 금지"))
_add(("UK",), "restricted", "324", (0.06, 0.06, "", "(a)·(c) 만 1세 초과·성인용 0.06 % · 0.5~1세용 0.02 %"))
_add(("EU",), "restricted", "380", (0.3, 0.5, "", "(b) 씻어내는 0.5 % · (c) 남기는 0.3 % · 만 3세 미만용 별도"))
_add(("UK",), "restricted", "325", (0.3, 0.5, "", "(b) 씻어내는 0.5 % · (c) 남기는 0.3 % · 0~3세용 0.1 %"))
_add(("EU",), "restricted", "382", (0.1, 0.2, "", "(d) 남기는 0.1 % · (e) 씻어내는 0.2 % · 향수·데오드란트·색조 별도"))
_add(("EU",), "restricted", "376", (0.3, 0.3, "retinol equivalent", "(b) 그 밖 남기는·씻어내는 제품 0.3 % RE · (a) 바디로션 0.05 % RE"))
_add(("EU",), "restricted", "378", (7, None, "", "얼굴 크림만 · 그 밖 제품은 원문에 없음"))
# ── 멕시코 ──
_add(("MX",), "preservative", "1 6", (0.5, 0.5, "acid", ""))
_add(("MX",), "preservative", "2", (None, None, "", "확인 필요: 원문 0,60 %의 기준 물질이 'ácido acético'(아세트산)로 적혀 있어 숫자를 옮기지 않음"))
_add(("MX",), "preservative", "3", (0.5, 0.5, "formic acid", ""))
_add(("MX",), "preservative", "4", PARABEN)
_add(("MX",), "preservative", "5", (2, 2, "acid", ""))
_add(("MX",), "preservative", "7", (1, 1, "acid", ""))
_add(("MX",), "preservative", "8", (0.2, 0.2, "acid", ""))
_add(("MX",), "preservative", "11", (None, 0.15, "", "씻어내는 제품만"))
_add(("MX",), "preservative", "14 61 62", (None, 0.1, "", "씻어내는 제품만"))
_add(("MX",), "preservative", "18", (0.1, 0.1, "", "모든 제품 0.1 % · 씻어내는 두발 제품 3 % 별도"))
_add(("MX",), "preservative", "26", (0.004, 0.004, "silver chloride", ""))
_add(("MX",), "preservative", "27 40 54", (0.2, 0.2, "free formaldehyde", ""))
_add(("MX",), "preservative", "32", (0.3, 0.3, "chlorhexidine", ""))
_add(("MX",), "preservative", "36", (0.2, 0.2, "phenol", ""))
_add(("MX",), "preservative", "39", (None, 1, "", "씻어내는 제품만"))
_add(("MX",), "preservative", "48", (0.025, 0.025, "", "모든 제품 0.025 % · 두발 제품 0.1 % 별도"))
_add(("MX",), "preservative", "49", (0.0015, 0.0015, "", MIX_MCI))
_add(("MX",), "preservative", "52", (0.5, 1, "", ""))
_add(("MX",), "preservative", "55", (0.3, 0.3, "", "피부 관리 제품"))
_add(("MX",), "preservative", "56", (0.2, 0.2, "free SO2", ""))
_add(("MX",), "uv_filter", "1", (6, 6, "acid", ""))
_add(("MX",), "uv_filter", "2", (8, 8, "acid", ""))
_add(("MX",), "uv_filter", "3 12", (10, 10, "acid", ""))
_add(("MX",), "uv_filter", "9", (5, 5, "acid", ""))
_add(("MX",), "restricted", "4-2", (3, 3, "", "여러 제품(Productos varios) 3 % · 탤크 등 별도 · 만 3세 미만·상처 난 피부 사용 금지"))
_add(("MX",), "restricted", "5", (0.5, 0.5, "formic acid", ""))
_add(("MX",), "restricted", "6", PARABEN)
_add(("MX",), "restricted", "6-2", PARABEN_MIX)
_add(("MX",), "restricted", "6-3 6-4 6-5", (None, None, "", "같은 항목의 이어지는 줄 — 한도는 같은 번호 6·6-2 행"))
_add(("MX",), "restricted", "8", (2, 2, "acid", ""))
_add(("MX",), "restricted", "9-3", (2, 2, "acid", ""))
_add(("MX",), "restricted", "10", (1, 1, "acid", ""))
_add(("MX",), "restricted", "12", (0.2, 0.2, "acid", ""))
_add(("MX",), "restricted", "31", (0.1, 0.1, "", "그 밖 제품 0.1 % · 씻어내는 두발 제품 3 % 별도"))
_add(("MX",), "restricted", "38", (0.2, 0.2, "phenol", ""))
_add(("MX",), "restricted", "44", (0.3, 0.3, "chlorhexidine", ""))
_add(("MX",), "restricted", "47", (6, 6, "NH3", "pH 조절용"))
_add(("MX",), "restricted", "66-2", (4, 4, "", "피부 위생 제품"))
_add(("MX",), "restricted", "68", (0.5, 1, "", ""))
_add(("MX",), "restricted", "33 56", AMINE_NOTE)
_add(("MX",), "restricted", "84", (None, None, "", "씻어내는 제품 쪽 행 — 원문에 숫자 한도 없음 · 남기는 제품 2.5 %는 84-2번 행"))
_add(("MX",), "restricted", "84-2", (2.5, None, "", "남기는 제품 2.5 % · 씻어내는 제품은 숫자 한도 없음(조건만)"))
_add(("MX",), "restricted", "85", (None, 1.5, "", "씻어내는 제품만"))

# ── 한국: 번호가 없어 '사용한도' 글자로 찾는다(띄어쓰기와 가운뎃점을 없앤 뒤 처음부터 비교) ──
KR_TEXT = [
    ("preservative", r"0\.05%\(다만,제품의pH는6을", (0.05, 0.05, "", "제품 pH 6 초과일 때만")),
    ("preservative", r"0\.2%\(다만,원료중3,3',4,4'", (0.2, 0.2, "", "")),
    ("preservative", r"단일성분일경우0\.4%\(산으로서\)", PARABEN),
    ("preservative", r"사용후씻어내는제품에벤잘코늄클로라이드로서0\.1%기타제품에벤잘코늄클로라이드로서0\.05%",
     (0.05, 0.1, "benzalkonium chloride", "")),
    ("preservative", r"점막에사용하지않고씻어내는제품에클로헥시딘으로서0\.1%,기타제품에클로헥시딘으로서0\.05%",
     (0.05, 0.1, "chlorhexidine", "")),
    ("preservative", r"두발용제품류를제외한화장품에0\.1%$", (0.1, 0.1, "", "두발용 제품 제외")),
    ("preservative", r"디브로모헥사미딘으로서0\.1%$", (0.1, 0.1, "dibromohexamidine", "")),
    ("preservative", r"헥사미딘으로서0\.1%$", (0.1, 0.1, "hexamidine", "")),
    ("preservative", r"밀납,백납의유화의목적으로사용시0\.76%", BORATE_NOTE),
    ("preservative", r"사용후씻어내는제품에1\.0%,기타제품에0\.5%$", (0.5, 1, "", "")),
    ("preservative", r"사용후씻어내는인체세정용제품류,.*에0\.3%$", (None, 0.3, "", "인체 세정용 0.3 % · 남기는 제품은 데오드란트·파우더·컨실러만")),
    ("preservative", r"사용후씻어내는제품에0\.0015%", (None, 0.0015, "", f"씻어내는 제품만 · {MIX_MCI}")),
    ("preservative", r"사용후씻어내는제품에0\.15%$", (None, 0.15, "", "씻어내는 제품만")),
    ("preservative", r"사용후씻어내는제품에0\.1%", (None, 0.1, "", "씻어내는 제품만")),
    ("preservative", r"사용후씻어내는제품에0\.5%$", (None, 0.5, "", "씻어내는 제품만")),
    ("preservative", r"사용후씻어내는제품에1\.0%$", (None, 1, "", "씻어내는 제품만")),
    ("preservative", r"사용후씻어내는제품에산으로서0\.2%$", (None, 0.2, "acid", "씻어내는 제품만")),
    ("preservative", r"사용후씻어내는제품에허용$", (None, None, "", "씻어내는 제품에만 허용 · 원문에 숫자 한도 없음")),
    ("preservative", r"사용후씻어내지않는제품에0\.05%$", (0.05, None, "", "씻어내지 않는 제품만")),
    ("preservative", r"산으로서0\.5%\(다만,벤조익애씨드및그소듐염은", (0.5, 0.5, "acid", "")),
    ("preservative", r"살리실릭애씨드로서0\.5%$", (0.5, 0.5, "acid", "")),
    ("preservative", r"소르빅애씨드로서0\.6%$", (0.6, 0.6, "acid", "")),
    ("preservative", r"프로피오닉애씨드로서0\.9%$", (0.9, 0.9, "acid", "")),
    ("preservative", r"포믹애씨드로서0\.5%$", (0.5, 0.5, "formic acid", "")),
    ("preservative", r"유리SO2로0\.2%$", (0.2, 0.2, "free SO2", "")),
    ("preservative", r"페놀로서0\.15%$", (0.15, 0.15, "phenol", "")),
    ("uv_filter", r"2\.4%\(다만,얼굴,손및입술에사용되는제품에는5%\)$", (5, 5, "", "얼굴·손·입술 제품 5 % · 그 밖 제품 2.4 %")),
    ("uv_filter", r"산으로서10%$", (10, 10, "acid", "")),
    ("restricted", r"징크로서1%$", (1, 1, "zinc", "")),
    ("restricted", r"사용후씻어내지않는제품에2\.5%$", (2.5, None, "", "씻어내지 않는 제품 2.5 % · 씻어내는 제품은 원문에 숫자 없음")),
    ("restricted", r"사용후씻어내지않는제품에2%$", (2, None, "", "씻어내는 제품은 원문에 숫자 없음")),
    ("restricted", r"사용후씻어내지않는제품에쿠민오일로서0\.4%$", (0.4, None, "cumin oil", "씻어내는 제품은 원문에 숫자 없음")),
    ("restricted", r"사용후씻어내는제품류에0\.3%$", (None, 0.3, "", "기능성 유효성분 · 씻어내는 제품")),
    ("restricted", r"사용후씻어내는제품류에1\.5%$", (None, 1.5, "", "씻어내는 제품")),
    ("restricted", r"사용후씻어내는제품에0\.1%사용후씻어내지않는제품에0\.01%$", (0.01, 0.1, "", "")),
    ("restricted", r"사용후씻어내지않는제품0\.1%\(다만,하이드로알콜성.*사용후씻어내는제품0\.2%$", (0.1, 0.2, "", "향수·향 크림 별도")),
    ("restricted", r"0\.002%\(메칠2-옥티노에이트와병용시", (0.002, 0.002, "", "메칠 2-옥티노에이트와 합계 0.01 %")),
    ("restricted", r"0\.01%\(메칠옥틴카보네이트와병용시", (0.01, 0.01, "", "메칠옥틴카보네이트와 합계 0.01 %")),
    ("restricted", r"인체세정용제품류에살리실릭애씨드로서2%", (None, 2, "acid", "기능성 유효성분으로만 · 씻어내는 두발용 3 % 별도")),
    ("restricted", r"두발용제품류및두발염색용제품류에산으로서1\.5%인체세정용제품류에산으로서0\.2%$",
     (None, 0.2, "acid", "인체 세정용 0.2 % · 두발용 별도")),
    ("restricted", r"향수류향료원액을8%초과하여함유하는제품1\.4%.*기타제품에0\.042%$", (0.042, 0.042, "", "향수류 별도")),
    ("restricted", r"향수류향료원액을8%초과하여함유하는제품에1\.0%.*기타제품에0\.03%$", (0.03, 0.03, "", "향수류 별도")),
    ("restricted", r"사용후씻어내지않는바디화장품에잔류아크릴아마이드로서", ACRYLAMIDE_NOTE),
]
KR_TEXT = [(t, re.compile("^" + p), v) for t, p, v in KR_TEXT]
# 식약처 국가별 자료로 보충한 행(번호 없음): 조건 글자로 찾는다
MFDS_TEXT = [
    ("EU", re.compile(r"Maximum concentration in ready for use preparation : 1% \(as zinc\)"), (1, 1, "zinc", "")),
    ("EU", re.compile(r"Maximum concentration in ready for use preparation : 0\.1% \*.*EU 보존제 44번"), (0.1, 0.1, "", "보존제로 쓸 때")),
    ("ASEAN", re.compile(r"finished cosmetic product : 0\.1% \*.*ASEAN 보존제 44번"), (0.1, 0.1, "", "보존제로 쓸 때")),
    ("ASEAN", re.compile(r"finished cosmetic product : 0\.1% \*.*ASEAN 보존제 38번"), (0.1, 0.1, "", "")),
    ("ASEAN", re.compile(r"finished cosmetic product : Maximum secondary amine content: 0\.5%"), AMINE_NOTE),
]

# 한도가 얼굴 제품 등 일부 제품에만 적용되는 항목 → limit_scope 칸. 원문의 제품 범위를 옮긴 것(2026-12-23)
FACE, FACE_HAND, FACE_HAND_LIP = "얼굴 제품", "얼굴·손 제품", "얼굴·손·입술 제품"
FACE_CREAM, LEAVE_FACE_HAND = "얼굴 크림", "남기는 제품은 얼굴·손만"
SCOPE_BY_REF = {
    **{(j, "preservative", "32"): FACE_CREAM for j in ALL3},   # 클림바졸
    **{(j, "uv_filter", "3"): FACE for j in ("ASEAN", "EU")},   # 호모살레이트(영국은 제품 구분 없이 10 %)
    **{(j, "uv_filter", "4"): FACE_HAND_LIP for j in ALL3},   # 벤조페논-3
    **{(j, "restricted", ref): FACE for j in ALL3 for ref in ("57", "286", "287")},   # 스트론튬클로라이드 · 세트리모늄 · 베헨트리모늄
    ("ASEAN", "restricted", "346"): LEAVE_FACE_HAND,   # 코직애씨드: 씻어내는 제품은 부위 제한 없음
    ("EU", "restricted", "375"): FACE_HAND,
    ("UK", "restricted", "323"): FACE_HAND,
    ("EU", "restricted", "377"): FACE_CREAM,   # 알파-알부틴
    ("EU", "restricted", "378"): FACE_CREAM,   # 알부틴
}
KR_FACE_HAND_LIP = re.compile(r"얼굴,\s*손\s*및\s*입술에\s*사용되는\s*제품에는")   # 벤조페논-3


def scope(row):
    """이 행의 한도가 적용되는 제품 범위. 얼굴 전용 표시가 없으면 빈 글자. 표에 있는데 원문에 얼굴이라는 말이 없으면 오류."""
    found = SCOPE_BY_REF.get((row["jurisdiction_code"], row["list_type"], row["ref_no"]), "")
    if row["jurisdiction_code"] == "KR" and KR_FACE_HAND_LIP.search(row["conditions"]):
        found = FACE_HAND_LIP
    if found and not re.search(r"\bface\b|얼굴", f"{row['product_scope']} {row['conditions']}", re.I):
        raise ValueError(f"원문에 얼굴 제품 범위가 없음: {row['jurisdiction_code']} {row['list_type']} {row['ref_no']}")
    return found


def in_text(value, text):
    """원문에 이 숫자가 그대로 있는가. 소수점 쉼표와 뒤 0을 허용하고, 0.01 %는 100 mg/kg도 인정한다."""
    found = {float(n.replace(",", ".")) for n in re.findall(r"(?<![\d.,])\d+(?:[.,]\d+)?(?![\d])", text)}
    return float(value) in found or (value == 0.01 and re.search(r"\b100\s*mg/kg", text) is not None)


def lookup(row):
    """규제 표 한 행의 (남기는, 씻어내는, 기준 물질, 메모). 표에 없으면 None. 원문에 없는 숫자면 오류."""
    jur, list_type, text = row["jurisdiction_code"], row["list_type"], row["conditions"]
    hit = BY_REF.get((jur, list_type, row["ref_no"])) if row["ref_no"] else None
    if hit is None and jur == "KR":
        m = re.search(r"사용한도: ([^|]*)", text)
        plain = re.sub(r"[\s․·・]", "", m.group(1)) if m else ""
        hit = next((v for t, p, v in KR_TEXT if t == list_type and p.search(plain)), None)
    if hit is None and not row["ref_no"] and list_type == "restricted":
        hit = next((v for j, p, v in MFDS_TEXT if j == jur and p.search(text)), None)
    if hit is None and jur == "JP" and row["product_scope"] == "씻어내는 제품 이외" and row["max_conc_pct"]:
        hit = (float(row["max_conc_pct"]), None, "", "씻어내지 않는 제품 한도 · 씻어내는 제품은 이 행의 범위 밖")
    if hit is None:
        return None
    for v in hit[:2]:
        if v is not None and not in_text(v, text):
            raise ValueError(f"한도 {v}가 원문에 없음: {jur} {list_type} {row['ref_no']} {row['raw_name'][:40]} | {text[:300]}")
    return hit
