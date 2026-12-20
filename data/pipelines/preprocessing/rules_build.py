"""성분 pH·충돌 규칙표 (가공 데이터). 근거는 보유 원문·논문에서 자동 연결, 없으면 '미확인'.
출력: 성분효능/규칙표/ {ingredient_groups, ingredient_ph_ranges, ingredient_conflict_rules, formula_check_rules, rule_evidence_papers}.csv
"""
import csv, re, os, sys, html, itertools
from collections import defaultdict
csv.field_size_limit(10**9)
R = sys.argv[1]; OUT = os.path.join(R, '성분효능', '규칙표'); os.makedirs(OUT, exist_ok=True)
D = '2026-12-17'

# ---------- 1. 성분 그룹 (INCI 정규식, 대문자 매칭)
G = [
 ('AHA', '알파하이드록시애씨드(AHA)', r'GLYCOLIC ACID|LACTIC ACID|MANDELIC ACID|MALIC ACID|TARTARIC ACID|CITRIC ACID', 'C007;C008;C023', '각질 제거. 시트릭애씨드는 pH 조절제로 소량 쓰일 때가 많아 함량 확인 필요'),
 ('BHA', '베타하이드록시애씨드(BHA)', r'SALICYLIC ACID|BETAINE SALICYLATE|SODIUM SALICYLATE|CAPRYLOYL SALICYLIC ACID', 'C006', '각질 제거·피지'),
 ('PHA', '폴리하이드록시애씨드(PHA)', r'GLUCONOLACTONE|LACTOBIONIC ACID|GALACTOSE', 'C022', '저자극 각질 제거'),
 ('RETINOID', '레티노이드', r'RETINOL|RETINAL\b|RETINALDEHYDE|RETINYL (?:PALMITATE|ACETATE|PROPIONATE|RETINOATE)|HYDROXYPINACOLONE RETINOATE', 'C009;C047;C048', '주름. EU 2024/996로 농도 한도'),
 ('VITC_LAA', '순수 비타민C(L-아스코빅애씨드)', r'^ASCORBIC ACID$|L-ASCORBIC ACID', 'C010', '낮은 pH에서 안정·흡수'),
 ('VITC_DERIV', '비타민C 유도체', r'ASCORBYL GLUCOSIDE|SODIUM ASCORBYL PHOSPHATE|MAGNESIUM ASCORBYL PHOSPHATE|ETHYL ASCORBIC ACID|ASCORBYL TETRAISOPALMITATE|ASCORBYL PALMITATE', '', '유도체마다 적정 pH 다름(미확인)'),
 ('NIACINAMIDE', '나이아신아마이드', r'NIACINAMIDE|NICOTINAMIDE\b', 'C001', ''),
 ('BPO', '벤조일퍼옥사이드', r'BENZOYL PEROXIDE', 'C060', '한국·EU 화장품 금지(EU는 인조손톱 전문가용만)'),
 ('PEROXIDE', '과산화수소 등', r'HYDROGEN PEROXIDE|CARBAMIDE PEROXIDE', '', ''),
 ('COPPER_PEPTIDE', '구리펩타이드', r'COPPER TRIPEPTIDE-1|COPPER PEPTIDE', '', ''),
 ('PEPTIDE', '펩타이드', r'PALMITOYL (?:TRIPEPTIDE|TETRAPEPTIDE|PENTAPEPTIDE|OLIGOPEPTIDE)|ACETYL HEXAPEPTIDE|SH-OLIGOPEPTIDE|OLIGOPEPTIDE-1', 'C014;C051', ''),
 ('AZELAIC', '아젤라익애씨드', r'AZELAIC ACID', 'C020', ''),
 ('KOJIC', '코직애씨드', r'KOJIC ACID', 'C050', 'EU·ASEAN 얼굴 1% 한도'),
 ('ARBUTIN', '알부틴', r'ALPHA-ARBUTIN|^ARBUTIN$|BETA-ARBUTIN', 'C012', 'EU 알파 2%(얼굴)·베타 7%, 하이드로퀴논 미량 조건'),
 ('HYDROQUINONE', '하이드로퀴논', r'HYDROQUINONE', '', '화장품 금지(한국·EU 등)'),
 ('TXA', '트라넥사믹애씨드', r'TRANEXAMIC ACID', 'C011', ''),
 ('VITE', '비타민E', r'TOCOPHEROL|TOCOPHERYL ACETATE', 'C018', ''),
 ('FERULIC', '페룰릭애씨드', r'FERULIC ACID', '', ''),
 ('UV_ORGANIC', '유기 자외선차단제', r'BUTYL METHOXYDIBENZOYLMETHANE|AVOBENZONE|OCTOCRYLENE|ETHYLHEXYL METHOXYCINNAMATE|HOMOSALATE|ETHYLHEXYL SALICYLATE|BIS-ETHYLHEXYLOXYPHENOL|DIETHYLAMINO HYDROXYBENZOYL', '', ''),
 ('UV_MINERAL', '무기 자외선차단제', r'ZINC OXIDE|TITANIUM DIOXIDE', 'C058;C059', ''),
 ('ESSENTIAL_OIL', '정유(에센셜오일)', r'LEAF OIL|PEEL OIL|FLOWER OIL|MELALEUCA ALTERNIFOLIA', 'C024', '알레르기 유발 향료 성분 포함 가능'),
 ('DIMETHYL_OXAZOLIDINE', '디메틸옥사졸리딘(보존제)', r'DIMETHYL OXAZOLIDINE', '', 'pH 6 초과 제품만'),
 ('PH_ADJ_BASE', '알칼리 pH 조절제', r'POTASSIUM HYDROXIDE|SODIUM HYDROXIDE', '', 'pH 조정 목적 시 최종 pH 11 이하(KR 별표2)'),
]
groups = [dict(group_id=g, group_name=n, inci_regex=rx, core_ids=c, note=no) for g, n, rx, c, no in G]

# ---------- 2. pH 범위 (규제 조건 우선, 문헌은 참고, 근거 없는 값은 미확인)
SRC_KR = '「화장품 안전기준 등에 관한 규정」 제6조제6항 (규제원문/mfds_cosmetic_safety_rule_2026-19_full.pdf p.5)'
SRC_KR_FAQ = '식약처 2026 자주하는 질문집 Q119 (규제원문/식약처_2026_설명회/2026_자주하는질문집_화장품_안내서-1551-01.pdf p.128-129)'
SRC_ASEAN = 'ASEAN Cosmetic Directive Annex III A6 (규제원문/asean_annex_III_2026-06-22.pdf p.153, 주석 13 p.157)'
SRC_FR = '미국 관보 FR 2005-01-10 AHA 표시 가이던스 공고: CIR 결론 인용 (규제원문/us_FR_2005-01-10_AHA_labeling_guidance_notice.pdf)'
SRC_CIR = 'CIR Glycolic/Lactic Acid: IJT 17(S1) 1998, 2017 재검토 미개시 (성분효능/cir_core_status.csv)'
SRC_UK = '영국 Annex V 45 / EU Annex V (규제표/uk_annex_V_preservatives.csv)'
ph = [
 dict(scope='제품 전체', group_id='(전체)', condition='기초화장용 액·로션·크림 등 액상(물 미포함·씻어내는 제품, 메이크업 리무버 제외)', ph_min=3.0, ph_max=9.0, kind='규제 조건(한국)', source=SRC_KR + ' ; ' + SRC_KR_FAQ, grade='🟢', status='원문 확인'),
 dict(scope='성분', group_id='AHA', condition='글리콜릭·락틱애씨드 일반 소비자용, 산 합계 10% 이하', ph_min=3.5, ph_max='', kind='규제 조건(ASEAN) · 안전성 결론(CIR/FDA)', source=SRC_ASEAN + ' ; ' + SRC_FR + ' ; ' + SRC_CIR, grade='🟢', status='원문 확인'),
 dict(scope='성분', group_id='AHA', condition='글리콜릭·락틱애씨드 전문가용, 산 합계 10~20%', ph_min=3.0, ph_max='', kind='규제 조건(ASEAN)', source=SRC_ASEAN, grade='🟢', status='원문 확인'),
 dict(scope='성분', group_id='DIMETHYL_OXAZOLIDINE', condition='보존제로 사용 시', ph_min=6.0, ph_max='', kind='규제 조건(EU·영국·멕시코)', source=SRC_UK + ' ; 규제표/mx_2010_preservatives.csv ref 33', grade='🟢', status='원문 확인'),
 dict(scope='성분', group_id='PH_ADJ_BASE', condition='포타슘하이드록사이드를 pH 조정 목적으로 사용, 제품 pH 기준이 따로 없는 경우', ph_min='', ph_max=11.0, kind='규제 조건(한국)', source=SRC_KR_FAQ, grade='🟢', status='원문 확인'),
 dict(scope='성분', group_id='NIACINAMIDE', condition='논문 참고: pH 4 제형에서만 NGF 억제 효과 관찰(중성 pH에서는 미관찰)', ph_min='', ph_max='', kind='문헌 참고(효능)', source='PMC12608426 (논문/fulltext_xml)', grade='🟡', status='문장 1건 · 적정 pH 범위로 쓰려면 추가 근거 필요'),
 dict(scope='성분', group_id='VITC_LAA', condition='논문 참고: 공기·빛·높은 pH에서 쉽게 산화·분해', ph_min='', ph_max='', kind='문헌 참고(안정성)', source='PMC12275165 (논문/fulltext_xml)', grade='🟡', status='수치 없음 · 적정 pH 미확인'),
 dict(scope='성분', group_id='AHA', condition='논문 참고: 글리콜릭애씨드 pH 4로 조정 시 콜라겐·표피 재생(Narda 등 2021 인용)', ph_min='', ph_max='', kind='문헌 참고(효능)', source='PMC11977857, PMC12371607 (인용 문헌)', grade='🟡', status='원 논문 2021(범위 밖) · 인용 확인만'),
]
# 2026-12-17 CIR 보고서 확인 결과 (CIR 이용조건상 원문 문장은 저장하지 않고 한국어 요약·쪽·링크만).
# 시험 제형 pH는 권장 범위가 아니므로 ph_min/ph_max는 비움 (F02 pH 창 계산에 들어가지 않게).
CIR_U = 'https://cir-reports.cir-safety.org/cir-ingredient-status-report?id='
SAL = 'CIR Amended Safety Assessment of Salicylic Acid and Salicylates, IJT 44(Suppl 4), 2025 (' + CIR_U + '2e191a9d-7e93-4141-8e84-05e13026c871)'
CIR_KIND = '문헌 참고(CIR 안전성 보고서 시험 제형)'
CIR_NOTE = {
    'BHA': 'CIR 2025 보고서에 권장 pH 없음(시험 제형 pH만 → 아래 행). 적정 범위는 원료사 TDS·문헌 확인 필요',
    'PHA': 'CIR 2026 글리코락톤 보고서(IJT 45 Suppl 2) 확인: 화장품 제형 pH 정보 없음(식품 pH 조절제 용도만). 원료사 TDS 확인 필요',
    'AZELAIC': 'CIR 2012 디카복실산 보고서(IJT 31 Suppl 1) 확인: 기능을 pH 조절제로 분류한 것뿐, 제형 pH 없음',
    'PEPTIDE': 'CIR 2018 트라이펩타이드-1 보고서(IJT 37 Suppl 3, 보유 PDF) 확인: pH 언급 없음',
    'COPPER_PEPTIDE': 'CIR 2018 보고서(코퍼트라이펩타이드-1 포함, IJT 37 Suppl 3) 확인: pH 언급 없음',
    'ARBUTIN': 'CIR 보고서 없음(CIR 포털 검색 2026-12-17). 원료사 TDS 확인 필요',
    'TXA': 'CIR 보고서 없음(CIR 포털 검색 2026-12-17). 원료사 TDS 확인 필요',
    'KOJIC': 'CIR 2010 보고서(IJT 29 Suppl 4)·데이터시트 확인: 제형 pH 없음(자외선 흡수가 pH에 따라 달라진다는 언급만). 원료사 TDS 확인 필요',
    'VITC_DERIV': 'CIR 2025 아스코빌글루코사이드 보고서에 안정성 pH 언급(아래 행). SAP/MAP 2005 보고서에는 제형 pH 없음(염 원료 규격 pH만)',
    'RETINOID': 'CIR 2008 재검토 요약·2017 재검토 문서 확인: 레티놀 pH 없음. 1987 원보고서는 스캔 이미지라 글자 추출 불가. 원료사 TDS 확인 필요',
}
CIR_DONE = {'BHA', 'PHA', 'AZELAIC', 'PEPTIDE', 'COPPER_PEPTIDE', 'ARBUTIN', 'TXA', 'KOJIC', 'VITC_DERIV', 'RETINOID'}
for gid in ['BHA', 'PHA', 'RETINOID', 'VITC_DERIV', 'COPPER_PEPTIDE', 'PEPTIDE', 'AZELAIC', 'KOJIC', 'ARBUTIN', 'TXA']:
    ph.append(dict(scope='성분', group_id=gid, condition='적정·안정 pH', ph_min='', ph_max='', kind='미확인', source=CIR_NOTE[gid], grade='🔴',
                   status='CIR 확인함 · 수치 없음' if gid in CIR_DONE else '미확인'))
    if gid == 'BHA':
        ph += [
            dict(scope='성분', group_id='BHA', condition='CIR 시험 제형: 살리실릭애씨드 2% 계면활성제(씻어내는) 제품 pH 3.8 — 반복 첩포 시험', ph_min='', ph_max='', kind=CIR_KIND, source=SAL + ' p.31·47', grade='🟡', status='시험 제형 pH · 권장 범위 아님'),
            dict(scope='성분', group_id='BHA', condition='CIR 시험 제형: 살리실릭애씨드 0.5% 하이드로알코올 용액 pH 2.82 — 2주 매일 도포, 피부 자극 없음', ph_min='', ph_max='', kind=CIR_KIND, source=SAL + ' p.32·36·47', grade='🟡', status='시험 제형 pH · 권장 범위 아님'),
            dict(scope='성분', group_id='BHA', condition='CIR 시험 제형: 살리실릭애씨드 2% 비알코올 로션·보습제 pH 2.28 — 194명 가정 사용 시험에서 가려움·따끔거림·경미한 홍반·화끈거림', ph_min='', ph_max='', kind=CIR_KIND, source=SAL + ' p.32·47', grade='🟡', status='자극 사례 · 이만큼 낮은 pH는 주의'),
            dict(scope='성분', group_id='BHA', condition='CIR 보고서 인용 문헌: pH 2.5~2.8의 살리실릭애씨드 제형은 피부 자극 경향', ph_min='', ph_max='', kind='문헌 참고(CIR 보고서 인용)', source=SAL + ' p.43', grade='🟡', status='자극 경향 범위 · 원 문헌 확인 필요'),
        ]
    if gid == 'VITC_DERIV':
        ph.append(dict(scope='성분', group_id='VITC_DERIV', condition='CIR 보고서 인용: 아스코빌글루코사이드는 pH 6.4(55.3°C 조건)에서 가장 안정 · 일반 화장품 pH는 5.5~7.0으로 언급', ph_min='', ph_max='', kind='문헌 참고(CIR 보고서 인용 · 안정성)', source='CIR Safety Assessment of Ascorbyl Glucoside and Sodium Ascorbyl Glucoside, IJT 44(Suppl 1), 2025, p.2 (' + CIR_U + '49d62643-0ced-49c2-9a59-b61acbc4a694)', grade='🟡', status='안정성 최적점 · 권장 범위 아님'))
if True:
    VC = 'CIR Ascorbic Acid 재검토, IJT 45(Suppl 4), 2026, p.6 (' + CIR_U + '1249ceda-7ea1-4d7c-9f51-d90148a41dae)'
    ph.append(dict(scope='성분', group_id='VITC_LAA', condition='CIR 인용 시험(돼지 피부): 15% 아스코빅애씨드를 pH 2~5로 바꿔 보니 pH 3.5 미만에서만 피부 흡수 증가(pKa 4.2)', ph_min='', ph_max='', kind='문헌 참고(CIR 보고서 인용 · 흡수)', source=VC, grade='🟡', status='흡수 조건 · 안전 기준 아님'))
    ph.append(dict(scope='성분', group_id='VITC_LAA', condition='CIR 인용 시험(돼지 피부): pH 3.2에서 농도 20%까지는 흡수 증가, 20% 넘으면 오히려 감소', ph_min='', ph_max='', kind='문헌 참고(CIR 보고서 인용 · 흡수)', source=VC, grade='🟡', status='흡수 조건 · 안전 기준 아님'))
    ph.append(dict(scope='성분', group_id='VITC_LAA', condition='적정 pH(흔히 3.5 이하로 알려짐)', ph_min='', ph_max='', kind='미확인', source='CIR 2026 재검토의 흡수 시험(위 행)이 "3.5 미만" 근거. CIR 2005 보고서에는 제형 pH 없음. 안전 상한·하한은 원료사 TDS 확인 필요', grade='🔴', status='CIR 확인함 · 흡수 근거만'))
    ph.append(dict(scope='성분', group_id='NIACINAMIDE', condition='CIR 인용 시험: 나이아신아마이드 1·2.5·5·10% 수용액(pH 약 6.0~7.0)으로 따끔거림 시험', ph_min='', ph_max='', kind=CIR_KIND, source='CIR Final Report of Niacinamide and Niacin, IJT 24(Suppl 5), 2005, p.22 표7 (' + CIR_U + '2a9f266a-adc8-4012-8d02-6a8adb8fe55f)', grade='🟡', status='시험 용액 pH · 권장 범위 아님'))
    ph.append(dict(scope='성분', group_id='NIACINAMIDE', condition='안정 pH(낮은 pH에서 가수분해 우려가 알려짐)', ph_min='', ph_max='', kind='미확인', source='CIR 2005 보고서에 안정 pH 없음(시험 용액 pH만 → 위 행). 원료사 TDS 확인 필요', grade='🔴', status='CIR 확인함 · 수치 없음'))

# 2026-12-17 원료사 공개 TDS(로그인 없이 공개된 PDF, 1회 열람)의 권장 pH — 수치와 출처만 기록, PDF는 재배포 안 함.
# 원료사·제품마다 다른 값이라 '그 원료 기준' 참고값(🟡). 규제 기준(🟢)과 구분.
TK = '원료사 공개 TDS 권장(참고)'
AV = 'Avena Lab TDS '; AVU = 'https://www.avenalab.com/images/0001DOKUMENTACIJA/TDS/'
MCU = 'https://www.makingcosmetics.com/on/demandware.static/-/Sites-makingcosmetics-master/default/'
TDS = [
 ('NIACINAMIDE', '나이아신아마이드(일반 등급): 최종 제품 pH 6 권장 · 너무 높거나 낮으면 니코틴산으로 가수분해돼 자극 가능', 6.0, 6.0, 'MakingCosmetics Niacinamide fact sheet (' + MCU + 'dwbf16c3fa/fact-sheets/fact-sheet-niacinamide.pdf)'),
 ('NIACINAMIDE', '일반 나이아신아마이드는 pH 5.5 초과에서 사용(저pH용 특수 등급 설명 중 비교로 언급)', 5.5, '', 'MakingCosmetics Niacinamide PH fact sheet (' + MCU + 'dw385a76a4/fact-sheets/fact-sheet-niacinamide-ph.pdf)'),
 ('VITC_LAA', 'L-아스코빅애씨드: 안정성·효과를 위해 보통 pH 3.5 전후의 낮은 pH 필요 · 민감 피부엔 자극 가능', '', 3.5, AV + 'Vitamin C L-ascorbic acid (' + AVU + 'Vitamin_C_L-ascorbic_acid_TDS_ENG.pdf)'),
 ('VITC_DERIV', '아스코빌글루코사이드: pH 5~7에서 안정 · pH 2~4, 9~12 장시간 피하기 · 변색 방지엔 pH 6.5~6.8 권장', 5.0, 7.0, 'Selco/GfN Ascorbyl Glucoside TDS (https://media.knowde.com/image/upload/v1733488853/AscorbylGlucoside7268TDS03-2018.pdf20241206-1-e66k77.pdf)'),
 ('VITC_DERIV', '3-O-에틸아스코빅애씨드: 권장 pH 5.0~6.0', 5.0, 6.0, AV + '3-O-Ethyl Ascorbic Acid (' + AVU + 'Vitamin_C_3-O-Ethyl_Ascorbic_Acid_TDS_ENG.pdf)'),
 ('PHA', '글루코노락톤: pH 3~7 제형에서 안정', 3.0, 7.0, AV + 'Gluconolactone (' + AVU + 'Gluconolactone_TDS_ENG.pdf)'),
 ('COPPER_PEPTIDE', '코퍼트라이펩타이드-1: 최적 pH 5.0~7.0 (복합체 안정 · 구리 이온 분리 방지)', 5.0, 7.0, AV + 'Copper Tripeptide-1 1000 ppm (' + AVU + 'Copper_Tripeptide_-1_GHK-Cu_1000_ppm_TDS_ENG.pdf)'),
 ('PEPTIDE', '팔미토일테트라펩타이드-7 원료 용액 pH 4.5~6.5 (제형 권장값 아님)', '', '', AV + 'Palmitoyl Tetrapeptide-7 (' + AVU + 'Palmitoyl_Tetrapeptide-7_TDS_ENG.pdf)'),
 ('RETINOID', '캡슐화 레티놀 분말: 약산성~중성 pH 5.0~7.0 권장', 5.0, 7.0, AV + 'Vitamin A Retinol Powder encapsulated (' + AVU + 'Vitamin-A-Retinol-Powder-encapsulated-TDS-ENG.pdf)'),
 ('KOJIC', '코직애씨드: pH 4~5에서 최적 활성', 4.0, 5.0, AV + 'Kojic Acid (' + AVU + 'Kojic_Acid_TDS_ENG.pdf)'),
 ('ARBUTIN', '알파알부틴: 권장 pH 4.0~6.5', 4.0, 6.5, AV + 'Alpha-Arbutin (' + AVU + 'Alpha-Arbutin_TDS_ENG.pdf)'),
 ('BHA', '수용성 살리실릭애씨드 원료(WS SA50, 소듐폴리아크릴레이트 캡슐형)로 만든 제형은 pH 3~5 · 유기 용매 없이 녹음', 3.0, 5.0, 'Tagra Biotechnologies WS SA50 (Knowde 공개 제품 페이지 https://www.knowde.com/stores/tagra-biotechnologies-ltd/products/ws-sa50)'),
 ('AZELAIC', '포타슘아젤로일다이글리시네이트(PAD, 아젤라익 유도체) SkinBrite-30: 적용 pH 5.5~7.5 · 낮은 pH 제품엔 부적합 (원료 자체 pH 6.5~7.5)', 5.5, 7.5, 'McKinley Resources SkinBrite-30 (Knowde 공개 제품 페이지 https://www.knowde.com/stores/mckinley-resources-inc/products/mckinley-resources-inc-skinbrite-30)'),
 ('TXA', '트라넥삼산: 제형 권장 pH 4~7 (원료 5% 용액 자체는 pH 7~8)', 4.0, 7.0, 'Selco Wirkstoffe Tranexamic Acid TDS (https://www.cosmetic-business.com/files/cosmeticbusiness/products/43637509-fe07-4b6a-8992-8b3fa0e67a81.pdf)'),
]
for g, cond, lo, hi, src in TDS:
    ph.append(dict(scope='성분', group_id=g, condition=cond, ph_min=lo, ph_max=hi, kind=TK, source=src + ' · 2026-12-17 열람', grade='🟡', status='원료사·제품별 값 · 규제 기준 아님'))
_tds = {g for g, *_ in TDS}
for r in ph:
    if r['kind'] == '미확인':
        if r['group_id'] in _tds:
            r['status'] = r['status'] + ' · 원료사 공개 TDS 참고값 있음(🟡 행)'

# ---------- 3. 충돌·시너지 규칙 (쌍/그룹)
C = [
 ('X01', 'AHA', 'BHA', '누적 자극', '각질 제거 성분 2종 이상: 자극·햇볕 민감도 증가 가능', '주의', '규제 문구(AHA 햇볕 민감도) + 논문 검색'),
 ('X02', 'AHA', 'RETINOID', '누적 자극', '각질 제거 + 레티노이드: 자극 누적 가능', '주의', '논문 검색'),
 ('X03', 'BHA', 'RETINOID', '누적 자극', '각질 제거 + 레티노이드: 자극 누적 가능', '주의', '논문 검색'),
 ('X04', 'PHA', 'RETINOID', '누적 자극', 'PHA는 상대적 저자극이나 레티노이드와 함께면 자극 누적 가능', '참고', '논문 검색'),
 ('X05', 'AHA', 'PHA', '누적 자극', '각질 제거 성분 2종 이상', '참고', '논문 검색'),
 ('X06', 'BPO', 'RETINOID', '산화·불활성 + 규제', '벤조일퍼옥사이드는 레티노이드를 산화시킬 수 있음. 한국·EU 화장품에는 BPO 사용 불가', '경고', '규제(KR 별표1 금지원료) + 논문 검색'),
 ('X07', 'BPO', 'VITC_LAA', '산화', '과산화물은 비타민C를 산화시킬 수 있음', '주의', '논문 검색'),
 ('X08', 'PEROXIDE', 'VITC_LAA', '산화', '과산화물은 비타민C를 산화시킬 수 있음', '주의', '논문 검색'),
 ('X09', 'COPPER_PEPTIDE', 'VITC_LAA', '산화', '구리 이온은 아스코빅애씨드 산화를 촉진할 수 있음', '주의', '논문 검색'),
 ('X10', 'COPPER_PEPTIDE', 'AHA', 'pH 충돌', '낮은 pH 산 제형에서 구리펩타이드 안정성 저하 가능', '참고', '논문 검색'),
 ('X11', 'VITC_LAA', 'NIACINAMIDE', 'pH 충돌(논란)', '예전엔 함께 쓰면 안 된다고 알려졌으나 근거 논란. pH 차이에 따른 안정성만 확인', '참고', 'pH 범위표 + 논문 검색'),
 ('X12', 'AHA', 'NIACINAMIDE', 'pH 충돌(참고)', 'AHA 적정 pH(3.5 근처)와 나이아신아마이드 안정 pH가 다를 수 있음', '참고', 'pH 범위표'),
 ('X13', 'VITC_LAA', 'VITE', '시너지', '비타민C·E 함께: 항산화 상승 보고', '시너지', '논문(조합 근거표)'),
 ('X14', 'VITC_LAA', 'FERULIC', '시너지', '비타민C·페룰릭애씨드: 안정화·항산화 상승 보고', '시너지', '논문 검색'),
 ('X15', 'NIACINAMIDE', 'TXA', '시너지(미백)', '미백 성분 병용 보고', '시너지', '논문(조합 근거표)'),
 ('X16', 'ARBUTIN', 'HYDROQUINONE', '규제', '하이드로퀴논은 화장품 금지. 알부틴 제형은 하이드로퀴논 미량 조건', '경고', '규제(EU Annex III 377·378)'),
 ('X17', 'ESSENTIAL_OIL', 'AHA', '누적 자극', '정유 + 산: 민감 피부 자극 가능', '참고', '논문 검색'),
 ('X18', 'UV_ORGANIC', 'UV_MINERAL', '광안정성', '자외선차단 성분 조합에 따라 광안정성 차이(조합별 확인)', '참고', '논문 검색'),
]
conf = [dict(rule_id=i, group_a=a, group_b=b, type=t, message=m, severity=s, evidence_plan=e) for i, a, b, t, m, s, e in C]

# ---------- 4. 처방 전체 규칙 (성분 10개 이상도 적용)
F = [
 ('F01', '제품 pH 기준', '액상 기초화장품이면 최종 pH 3.0~9.0', '경고', SRC_KR),
 ('F02', 'pH 창 교집합', '들어간 성분 그룹들의 pH 하한 중 최댓값 > 상한 중 최솟값이면 pH 충돌. 범위가 미확인인 그룹은 "판단 불가"로 표시', '주의', 'ingredient_ph_ranges.csv'),
 ('F03', '각질 제거·레티노이드 개수', 'AHA·BHA·PHA·RETINOID 그룹 중 2개 이상 → 누적 자극 주의, 3개 이상 → 경고', '주의/경고', 'ingredient_conflict_rules.csv X01~X05'),
 ('F04', 'AHA 함량·pH', '글리콜릭+락틱 합계 ≤10% 이고 최종 pH ≥3.5 (일반용). 10~20%는 전문가용 pH ≥3.0', '경고', SRC_ASEAN + ' ; ' + SRC_FR),
 ('F05', 'AHA 햇볕 주의 문구', '글리콜릭·락틱 2.5% 이상이고 자외선차단 성분(UV_ORGANIC·UV_MINERAL) 없음 → Sunburn alert 문구 필수(ASEAN)', '표시 의무', SRC_ASEAN),
 ('F06', '모든 쌍 점검', '성분 N개면 N×(N-1)/2쌍 전부를 ingredient_conflict_rules·조합 근거표(논문)·제품 동시 출현(OBF)과 대조', '참고', '논문/combo_pair_summary.csv ; 시장_가격/OpenBeautyFacts/obf_ingredient_pair_cooccurrence.csv'),
 ('F07', '국가별 금지 성분', '판매 국가에서 금지된 성분이 하나라도 있으면 경고', '경고', '규제표/ingredient_country_matrix.csv ; 성분효능/식약처_API/mfds_restricted_ingredients.csv'),
 ('F08', '국가별 함량 한도', '한도 성분의 농도 > 국가별 한도 → 경고 (같은 계열은 합산: 예 살리실릭애씨드와 그 염류)', '경고', '규제표/reg_long.csv ; mfds_restricted_by_country.csv'),
 ('F09', '어린이 제품', '어린이·영유아 표시 제품에 살리실릭애씨드 → 금지(한국 0.5% 보존제 조항, EU·ASEAN 3세 미만)', '경고', '규제표/kr_annex2_restricted.csv ; EU/ASEAN Annex III 98'),
 ('F10', '실제 제품 사례', '입력 성분 조합이 실제 판매 제품에 함께 들어간 수(전체 N개 중 몇 개가 함께 쓰였는지)를 표시. 사례 많음 = 배합 실적 있음(안전 보증 아님)', '참고', '시장_가격/OpenBeautyFacts/obf_skincare_products.csv'),
]
form = [dict(rule_id=i, name=n, logic=l, severity=s, source=so) for i, n, l, s, so in F]

# ---------- 5. 근거 자동 연결 (논문 초록 + 본문 문장에서 두 그룹 동시 언급)
TERMS = {
 'AHA': r'glycolic acid|lactic acid|mandelic acid|alpha[- ]hydroxy acids?|\bAHAs?\b', 'BHA': r'salicylic acid|beta[- ]hydroxy acids?|\bBHA\b',
 'PHA': r'gluconolactone|lactobionic acid|poly[- ]?hydroxy acids?', 'RETINOID': r'retinol|retinal\b|retinaldehyde|retinoids?|retinyl|tretinoin|adapalene',
 'VITC_LAA': r'ascorbic acid|vitamin c\b', 'NIACINAMIDE': r'niacinamide|nicotinamide\b', 'BPO': r'benzoyl peroxide', 'PEROXIDE': r'hydrogen peroxide',
 'COPPER_PEPTIDE': r'copper peptides?|GHK-?Cu|copper tripeptide', 'VITE': r'tocopherol|vitamin e\b', 'FERULIC': r'ferulic acid', 'TXA': r'tranexamic acid',
 'ARBUTIN': r'arbutin', 'HYDROQUINONE': r'hydroquinone', 'ESSENTIAL_OIL': r'essential oils?|tea tree oil', 'UV_ORGANIC': r'avobenzone|octocrylene|butyl methoxydibenzoylmethane|homosalate',
 'UV_MINERAL': r'zinc oxide|titanium dioxide',
}
TR = {k: re.compile(v, re.I) for k, v in TERMS.items()}
SIG = re.compile(r'irritat|synerg|oxidi[sz]|degrad|destabil|stabili|inactivat|incompatib|potentiat|enhanc|photostab|tolerab|erythema|combination', re.I)
clean = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
docs = []
for f in ['논문/epmc_papers.csv', '논문/combo_papers_pmc.csv']:
    for r in csv.DictReader(open(os.path.join(R, f), encoding='utf-8-sig')):
        docs.append((r['pmcid'], r['year'], r['license'], r['url'], '초록', clean(r['title']) + '. ' + clean(r['abstract'])))
seen = {d[0] for d in docs}
ftd = os.path.join(R, '논문', 'fulltext_xml')
for fn in os.listdir(ftd):
    t = open(os.path.join(ftd, fn), encoding='utf-8', errors='ignore').read()
    body = re.sub(r'<ref-list.*?</ref-list>', ' ', t, flags=re.S)
    docs.append((fn[:-4], '', 'cc by/cc0', f'https://pmc.ncbi.nlm.nih.gov/articles/{fn[:-4]}/', '본문', clean(body)))
ev = []
for c in conf:
    a, b = TR.get(c['group_a']), TR.get(c['group_b'])
    if not a or not b: continue
    for pmc, yr, lic, url, part, text in docs:
        if not (a.search(text) and b.search(text)): continue
        for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text):
            if len(s) < 600 and a.search(s) and b.search(s) and SIG.search(s):
                ev.append(dict(rule_id=c['rule_id'], pmcid=pmc, year=yr, part=part, sentence=s, url=url, license=lic))
# 중복 문장 제거
uniq, ev2 = set(), []
for e in ev:
    k = (e['rule_id'], e['sentence'][:120])
    if k not in uniq: uniq.add(k); ev2.append(e)
n_ev = defaultdict(int); papers = defaultdict(set)
for e in ev2: n_ev[e['rule_id']] += 1; papers[e['rule_id']].add(e['pmcid'])
# 조합 근거표(논문)에서 그룹 대응 core 쌍 신호
summ = list(csv.DictReader(open(os.path.join(R, '논문', 'combo_pair_summary.csv'), encoding='utf-8-sig')))
cores = {g['group_id']: set(filter(None, g['core_ids'].split(';'))) for g in groups}
for c in conf:
    ca, cb = cores.get(c['group_a'], set()), cores.get(c['group_b'], set())
    hit = [s for s in summ if {s['pair'].split('+')[0], s['pair'].split('+')[1]} & ca and {s['pair'].split('+')[0], s['pair'].split('+')[1]} & cb and s['pair'].split('+')[0] != s['pair'].split('+')[1]]
    c['combo_table_pairs'] = '; '.join(f"{s['pair']}(논문{s['n_papers']}·시너지{s['n_synergy']}·주의{s['n_caution']})" for s in hit)
    c['paper_sentences'] = n_ev[c['rule_id']]
    c['paper_count'] = len(papers[c['rule_id']])
    reg = c['evidence_plan'].startswith('규제')
    c['grade'] = '🟢' if reg else ('🟡' if c['paper_count'] >= 2 or hit else '🔴')
    c['status'] = ('규제 부분은 원문 확인 · 화학 반응 주장은 미확인' if reg and c['group_a'] in ('BPO',) else ('규제 원문 근거' if reg else '')) + (f" · 관련 문장 후보 {c['paper_sentences']}개(논문 {c['paper_count']}편) — 규칙 내용을 직접 뒷받침하는지 검수 필요" if c['paper_count'] else (' · 논문 근거 후보 없음(미확인)' if not reg else ''))
    c['status'] = c['status'].strip(' ·')

def w(name, rows, cols):
    with open(os.path.join(OUT, name), 'w', newline='', encoding='utf-8-sig') as f:
        wr = csv.DictWriter(f, cols, extrasaction='ignore'); wr.writeheader(); wr.writerows(rows)
w('ingredient_groups.csv', groups, ['group_id', 'group_name', 'inci_regex', 'core_ids', 'note'])
w('ingredient_ph_ranges.csv', [dict(p, checked=D) for p in ph], ['scope', 'group_id', 'condition', 'ph_min', 'ph_max', 'kind', 'source', 'grade', 'status', 'checked'])
w('ingredient_conflict_rules.csv', conf, ['rule_id', 'group_a', 'group_b', 'type', 'message', 'severity', 'grade', 'status', 'paper_count', 'paper_sentences', 'combo_table_pairs', 'evidence_plan', 'review_result', 'reviewer'])
w('formula_check_rules.csv', form, ['rule_id', 'name', 'logic', 'severity', 'source'])
w('rule_evidence_papers.csv', ev2, ['rule_id', 'pmcid', 'year', 'part', 'sentence', 'url', 'license'])
open(os.path.join(OUT, 'README.txt'), 'w', encoding='utf-8').write(
'[가공 데이터] 성분 pH·충돌 규칙표 (FIT:CH 팀 작성, ' + D + ')\n'
'- 배합 안전성 판정이 아니라 참고용 경고·근거 표시입니다(요구사항 UI-20).\n'
'- 등급: 🟢 규제 원문 확인 · 🟡 관련 논문 문장 후보 있음(규칙을 직접 뒷받침하는지 사람 검수 필요) · 🔴 근거 없음(미확인)\n'
'- ingredient_groups: 성분 → 그룹 매칭(INCI 정규식)\n- ingredient_ph_ranges: 그룹별 pH 조건\n'
'- ingredient_conflict_rules: 그룹 쌍 규칙 + 논문 근거 수\n- formula_check_rules: 성분 10개 이상 처방 전체 점검 규칙\n'
'- rule_evidence_papers: 규칙별 근거 문장(논문 초록·본문, CC BY/CC0)\n'
'- 원본 근거: 규제원문/, 논문/, 성분효능/cir_core_status.csv\n')
print('groups', len(groups), 'ph', len(ph), 'conflict', len(conf), 'formula', len(form), 'evidence', len(ev2))
for c in conf: print(c['rule_id'], c['group_a'], c['group_b'], c['grade'], c['paper_count'], c['paper_sentences'], '|', c['combo_table_pairs'][:80])
