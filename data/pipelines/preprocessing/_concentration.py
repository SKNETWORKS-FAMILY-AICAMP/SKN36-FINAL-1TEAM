"""논문 문장에서 '성분 바로 옆에 적힌 배합 농도'만 뽑는 규칙 (12_evidence.py가 씀, 2026-12-23 사용자 승인)

수집 단계의 농도 문장에는 개선율·사용률·순도·신뢰구간 같은 다른 %가 섞여 있어, 성분 이름과 숫자가 바로 붙은 것만 쓴다.
결과는 '논문에서 쓴 농도'이며 권장량이나 규제 한도가 아니다.
"""

import re

# 문장에 쓰이는 다른 이름(정규식). 없는 성분은 INCI 이름 그대로 찾음
SYNONYMS = {
    'SODIUM HYALURONATE': 'hyaluronic acid|sodium hyaluronate|hyaluronate', 'ASCORBIC ACID': r'(?:l\W?)?ascorbic acid|vitamin c',
    'TOCOPHEROL': 'tocopherol|vitamin e', 'PANTHENOL': r'(?:d\W?|dex)?panthenol', 'NIACINAMIDE': 'niacinamide|nicotinamide|vitamin b3',
    'GLYCERIN': 'glycerine?|glycerol', 'CENTELLA ASIATICA EXTRACT': 'centella asiatica(?: extract)?', 'ECTOIN': 'ectoine?',
    'SODIUM DNA (PDRN)': 'PDRN|polydeoxyribonucleotide', 'ALOE BARBADENSIS LEAF EXTRACT': 'aloe vera(?: extract| gel)?',
    'BUTYROSPERMUM PARKII (SHEA) BUTTER': 'shea butter', 'PROPOLIS EXTRACT': 'propolis(?: extract)?', 'RETINAL': 'retinaldehyde',
    'HYDROLYZED COLLAGEN': 'hydrolyzed collagen|collagen peptides?', 'BISABOLOL': r'(?:α\W*|alpha\W*)?(?:\(-\)\W?)?bisabolol',
    'CAMELLIA SINENSIS LEAF EXTRACT': 'green tea(?: extract)?',
}
UNIT = r'(?:\s*\(?\s*(?:w|v|wt)\s*/\s*(?:w|v|wt)\s*\)?|\s*wt)?'
PERCENT = r'(?<![\d.,–-])(\d{1,2}(?:\.\d+)?)\s*%' + UNIT
MAX_PCT = 50
# 배합 농도가 아닌 %나 바르는 제품이 아닌 시험이 함께 나오는 문장
NOT_CONC = re.compile(
    r'\b(?:purity|yield|inhibit\w*|viabilit\w*|efficiency|CI\b|confidence|agreed|respondents|participants reported|frequently used|most used'
    r'|commonest|ingredients used by|of (?:the )?(?:patients|participants|subjects|users|products|volunteers|women)|recover\w*|theoretical'
    r'|solution to adjust|cryoprotect\w*|cell culture|zebrafish|E\. coli|HaCaT|diet\w*|oral\w*|inject\w*|mesotherapy|intradermal)', re.I)
TOPICAL = re.compile(
    r'\b(?:creams?|serums?|gels?|lotions?|topical\w*|moisturi[sz]er\w*|emulsions?|formulations?|essence|cleansers?|toners?|peels?|peeling'
    r'|vehicle|split\W?face|skincare|ointment|applied|application|emollient|cosmetic)\b', re.I)
NOT_SENTENCE = re.compile(r'^PMC\d+ PMC\d+|\bis-in-collection-domain\b')   # 논문 번호·제목·저자 정보가 한 줄로 붙은 글자
# 2026-12-23 후보를 모두 읽고 뺀 것: (논문, INCI, 농도) → 이유. 규칙으로는 가를 수 없음
READ_OUT = {
    ('PMC11356291', 'NIACINAMIDE', 5.0): 'DNA 증폭 시험의 처리 농도',
    ('PMC13304830', 'SALICYLIC ACID', 10.0): '항암제(5-FU)와 섞은 처방약',
    ('PMC12925082', 'LACTIC ACID', 10.0): '따가움을 일으키려고 쓴 자극 시험액',
    ('PMC13238566', 'RETINOL', 24.9): '피부 투과율',
    ('PMC13302659', 'RETINOL', 0.1): '레티놀 복합체 전체의 농도',
    ('PMC13406509', 'RETINOL', 0.1): '레티놀 복합체 전체의 농도',
    ('PMC13860497', 'RETINOL', 0.05): '법적 한도(규제표로 봐야 함)',
    ('PMC13858891', 'SODIUM DNA (PDRN)', 2.0): '나노입자 전체의 농도',
    ('PMC13594501', 'AZELAIC ACID', 50.0): '나노섬유의 약물 담지량',
    ('PMC10749724', 'ALOE BARBADENSIS LEAF EXTRACT', 5.0): '두 추출물을 섞은 것의 농도',
    # 2026-12-23 한국어 검토 파일을 만들며 추가로 찾은 것(사용자 승인)
    ('PMC11769384', 'CHOLESTEROL', 0.15): '종양 안에 넣는 약물 입자의 처방',
    ('PMC12300825', 'SODIUM HYALURONATE', 0.1): '주사로 넣는 물질의 농도',
    ('PMC13419302', 'AZELAIC ACID', 5.0): '젖소에게 쓴 농도',
    ('PMC13735108', 'PROPOLIS EXTRACT', 16.0): '반려동물 피부 치료 이야기',
    # 2026-12-23 PR #47 검토에서 본문과 대조해 찾은 것(사용자 승인)
    ('PMC13803801', 'SODIUM DNA (PDRN)', 0.5): '생쥐 시험의 농도',
    ('PMC13803801', 'SODIUM DNA (PDRN)', 1.0): '생쥐 시험의 농도',
    ('PMC13803801', 'ASCORBIC ACID', 1.0): '생쥐 시험의 비교 물질 농도',
    ('PMC10487427', 'CENTELLA ASIATICA EXTRACT', 1.0): '쥐 상처 모델에 쓴 연고의 농도',
    ('PMC9959823', 'ALOE BARBADENSIS LEAF EXTRACT', 0.5): '동물 상처 모델에 쓴 젤의 농도',
    ('PMC13184438', 'ARBUTIN', 0.05): '배양한 3D 피부 모델에 처리한 농도',
    ('PMC11344648', 'RETINOL', 2.0): '본문은 두 제형의 농도가 같다면서 0.2%와 2%로 적어 값을 믿을 수 없음',
    # 2026-12-23 (#58): 같은 이유로 알부틴 0.05 %(PMC13184438)를 뺀 것과 맞춤
    ('PMC13306382', 'RETINOL', 0.3): '배양한 인공 피부의 상처에 쓴 농도',
    ('PMC13306382', 'RETINAL', 0.3): '배양한 인공 피부의 상처에 쓴 농도',
}


def find(inci, sentence):
    """문장에서 그 성분의 배합 농도(%)를 작은 순서로. 없거나 바르는 제품 이야기가 아니면 빈 목록"""
    if NOT_SENTENCE.search(sentence) or NOT_CONC.search(sentence) or not TOPICAL.search(sentence): return []
    name = SYNONYMS.get(inci) or re.escape(re.sub(r'\s*\(.*?\)', '', inci)).replace('\\ ', '[ -]')
    name = f'(?:{name})'
    sentence = re.sub('[\u2010-\u2012]', '-', sentence)   # 논문의 하이픈 글자는 여러 가지
    patterns = (PERCENT + r'\s+(?:of\s+|topical\s+|pure\s+|encapsulated\s+|stabilized\s+)?' + name + r'\b(?!\W?(?:derivative|free))',
                r'\b' + name + r'\s*\(\s*(?:at\s+)?' + PERCENT + r'\s*[),;]',
                r'\b' + name + r'\s+(?:at\s+(?:a\s+concentrations?\s+of\s+)?)' + PERCENT,
                # 'alpha-arbutin 5% and kojic acid 2%'. 쉼표가 끼거나('5% A, 1% B') 앞에 이미 %가 있으면('5% A 1% B') 숫자가 다른 성분 것일 수 있어 뺌
                r'(?<![\w-])(?<!% )' + name + r'\s+' + PERCENT + r'(?!\s*(?:increase|decrease|reduction|improvement|higher|lower|more|less|of)\b)')
    return sorted({v for p in patterns for v in map(float, re.findall(p, sentence, re.I)) if 0 < v <= MAX_PCT})
