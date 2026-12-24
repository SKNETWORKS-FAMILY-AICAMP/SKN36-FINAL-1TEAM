"""논문 문장을 나눌 때 쓰는 영어 표현 모음(_paper_text.py·_paper_extract.py가 씀)

고르는 규칙이 아니라 후보를 모으는 규칙이다. 채택은 문장을 읽고 evidence_collected.csv에 적는다.
오탐·누락 사례는 tests/test_paper_extract.py에 둔다.
"""

import re


def _find(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# 효능 코드 → 그 효능을 말하는 표현
EFFECT_WORDS = {
    "보습": _find(r"hydrat(?:ion|ing|ed)\b|moistur|humectan|water content|skin dryness|xerosis"),
    "진정": _find(
        r"sooth|anti-?inflam|calming|(?:reduc|decreas|alleviat|improv|attenuat|suppress|"
        r"inhibit)\w* (?:[\w\-]+ ){0,4}(?:erythema|redness|irritation|inflammation|"
        r"inflammatory)"
    ),
    "장벽": _find(
        r"(?:skin|epidermal|cutaneous|permeability|stratum corneum|barrier) (?:barrier|"
        r"function|repair|integrity)|barrier|TEWL|trans-?epidermal water|filaggrin|loricrin"
    ),
    "항산화": _find(
        r"antioxid|oxidative (?:stress|damage)|free radical|\bROS\b|reactive oxygen|\bDPPH\b"
    ),
    "각질": _find(r"exfoliat|keratolytic|desquam|chemical peel|\bpeeling"),
    "미백": _find(
        r"pigment|melasma|melanin|melanogen|whiten|skin lighten|brighten|tyrosinase|dark spot"
    ),
    "주름": _find(
        r"wrinkle|elasticity|photo-?ag(?:e)?ing|collagen (?:synthesis|production|expression|"
        r"I\b|type)|procollagen|firmness|anti-?ag(?:e)?ing|MMP-?1\b"
    ),
    "피지": _find(r"sebum|sebaceous|\bpores?\b(?! size)|\bacne|comedo"),
    "자외선": _find(r"\bUV[AB]? ?(?:filter|protecti|absorb)|sunscreen|\bSPF\b|photoprotect"),
}
# 제목에 있으면 바르는 화장품 논문이 아닌 주제
OFF_TOPICS = {
    "철회·정정": _find(r"^\s*(?:retract|correction|corrigendum|erratum|expression of concern)"),
    "암 연구": _find(r"melanoma cells|carcinoma|cancer|tumou?r|metasta"),
    "상처 치료": _find(r"wound|burns?\b|\bulcer|scaffold|tissue engineering|dressing"),
    "주사·필러·시술": _find(
        r"inject|filler|intradermal|botulinum|surg|laser|threads?\b|mesotherapy|implant"
    ),
    "먹는 제품": _find(
        r"\boral(?:ly)?\b|dietary|ingest|nutraceutical|food supplement|gut|intestin|diet\b|"
        r"gavage"
    ),
    "구강·눈·모발": _find(r"dental|periodont|ocular|cornea|retina(?!l)|hair|alopecia|scalp"),
    "분석법·공정": _find(
        r"quantification|chromatograph|biosensor|electrochemical|extraction optimi|"
        r"biosynthesis|fermentation process"
    ),
    "질환 치료": _find(r"psoriasis|diabet|leishmania|vitiligo|scleroderma|lupus|epidermolysis"),
}
# 효과가 있었다고 말할 때 쓰는 동사
CHANGE_VERB = _find(
    r"\b(?:improv|enhanc|increas|reduc|decreas|inhibit|suppress|attenuat|alleviat|"
    r"ameliorat|restor|promot|upregulat|up-regulat|downregulat|down-regulat|prevent|"
    r"protect|stimulat|boost|lower|scaveng|mitigat|strengthen|lighten|exhibit|show|"
    r"demonstrat|accelerat|effective|efficac|superior|greater|higher|diminish|counteract|"
    r"abolish|block|elevat|activat|reliev|strengthen|repair)\w*"
)
# 차이가 없었다는 표현
NO_DIFFERENCE = _find(
    r"\bno (?:statistically )?(?:significant|notable|marked|measurable|clear|additional|"
    r"synergistic) |\bnot (?:statistically )?(?:significant|differ|improve|affect|reduce|"
    r"increase|enhance|inhibit|alter|change|show|effective|observed)|\bdid not\b|"
    r"\bfailed to\b|\bno (?:effect|difference|improvement|change)|"
    r"without (?:any )?(?:significant )?(?:effect|improvement)|\bn\.?s\.?\b|\bineffective"
)
# 자극·불안정 등 나쁜 결과
HARM = _find(
    r"irritat\w*|incompatib\w*|antagonis\w*|instab\w*|destabili\w*|sensiti[sz]ation|"
    r"contact dermatitis|allergic|cytotoxic\w*|pro-?oxidant|adverse (?:event|effect|"
    r"reaction)s?|burning|stinging|worsen\w*|exacerbat\w*|discolou?r\w*"
)
# 나쁜 결과를 줄였다는 앞말(이때는 나쁜 결과로 세지 않음)
HARM_NEGATED_BEFORE = _find(
    r"(?:reduc\w*|less|low\w*|minimal\w*|mild|without|\bno\b|\bnon|\bnot\b|decreas\w*|"
    r"alleviat\w*|sooth\w*|anti|prevent\w*|protect\w*|attenuat\w*|mitigat\w*|inhibit\w*|"
    r"suppress\w*|against|improv\w*|free of|absence of|neither|nor|counteract\w*|"
    r"minimi[sz]\w*|reliev\w*|avoid\w*|slow\w*|stabili\w*|treat\w*|ameliorat\w*|any|"
    r"UV\w*[ -]induced|SLS[ -]induced)[\s-]+(?:[\w/\-]+[\s,]+){0,4}$"
)
# 함께 썼다는 표현
COMBINED_USE = _find(
    r"\bcombin\w+|\bco-?(?:treat|administ|appl|deliver|formulat|encapsul|load|incub|"
    r"suppl)\w*|\btogether\b|\bplus\b|\bmixture\b|\bsynerg\w*|\bjointly\b|\bblend\w*|"
    r"\bin conjunction\b|\bconcomitant\w*|\+(?!\s?\d)|\bformul\w+ (?:containing|with)|"
    r"\bcontaining\b"
)
# 단독보다 낫다는 표현
BETTER_THAN_ALONE = _find(
    r"synerg|additive effect|(?:greater|higher|stronger|better|more (?:effective|potent|"
    r"pronounced|efficient)|superior|outperform\w*|exceed\w*)[^.;]{0,90}\b(?:alone|either|"
    r"each|individual\w*|single|monotherapy|mono-?treatment|separately)\b|"
    r"(?:compared (?:to|with)|than|versus|vs\.?)[^.;]{0,60}\b(?:alone|either|"
    r"individual (?:component|treatment|compound|ingredient)s?|single (?:component|"
    r"treatment|compound|agent)s?)\b"
)
# 시너지라고 직접 적은 말
SYNERGY_WORD = _find(r"synergis|synergy|synerget")
# 추측·목적을 말하는 표현(결과로 세지 않음)
HEDGED = _find(
    r"\bmay\b|\bmight\b|\bcould\b|\bpotential|\bsuggest|\bpossib|\bhypothes|\baim|"
    r"\bwhether\b|\bto (?:evaluate|investigate|assess|explore|examine|determine)|"
    r"\bexpected|\bpromis|\blikely\b|\bwould\b|designed|\bno synerg|not synerg|antagonis"
)
# 비교 대상을 소개하는 앞말
COMPARED_WITH = _find(
    r"positive control|reference (?:standard|drug|compound|substance)|"
    r"as (?:a )?(?:standard|control|reference|comparator)|(?:compar\w+ (?:to|with)|than|"
    r"versus|vs\.?|similar to|close to|differ\w* from|different from|comparable (?:to|"
    r"with)|equivalent to|relative to|outperform\w*|unlike) (?:that of |those of |"
    r"the (?:standard|control|reference)[\w ]{0,20} )?(?:[\w%./µμ()\-]+ ){0,5}$|"
    r"equivalents?\b"
)
# 여러 성분이 든 제품으로 시험
PRODUCT_CONTAINING = _find(
    r"\b(?:cream|serum|formula|formulation|lotion|gel|product|moisturi[sz]er|mask|essence|"
    r"toner|cleanser|emulsion|regimen|ointment|patch|peel)s?\b[^.;]{0,60}\b(?:containing|"
    r"with|compris\w+|combining|composed|consist\w+|enriched|based on|including)"
)
# 목적·방법 문장
STUDY_AIM = _find(
    r"\b(?:we|this study|this research|the (?:aim|purpose|objective|goal)|study) (?:aim|"
    r"was to|were to|is to|sought|investigat|evaluat|assess|explor|examin|review)|"
    r"\b(?:aimed to|aims to|objective was|were (?:evaluated|assessed|measured|determined|"
    r"purchased)|was (?:evaluated|assessed|measured|determined|purchased)|in order to)\b"
)
# 이 논문 자신의 결과를 가리키는 말
OWN_STUDY = _find(
    r"\b(?:our|we|this study|present study|current study|these (?:results|findings|data)|"
    r"in this work|herein)\b"
)
# 시험 대상
HUMAN = _find(
    r"\b(?:volunteers?|participants?|patients?|subjects|women|men|clinical (?:trial|study|"
    r"efficacy|evaluation)|split-face|randomi[sz]ed|double-blind|in vivo human|"
    r"human skin in vivo)\b"
)
ANIMAL = _find(
    r"\b(?:mice|mouse|murine|rats?|rabbits?|guinea pigs?|zebrafish|porcine|pigs?|"
    r"animal model|C\. elegans|dogs?)\b"
)
CELL = _find(
    r"\b(?:HaCaT|keratinocytes?|fibroblasts?|B16\w*|melanocytes?|HDFs?|NHEKs?|HEKa?|"
    r"RAW ?264\.7|macrophages|in vitro|cell (?:line|viability|culture)s?|cells|ex vivo|"
    r"reconstructed|skin explants?|3D skin|DPPH|ABTS|FRAP)\b"
)
# 바르는 화장품을 다루는 논문의 말
COSMETIC_TOPIC = _find(
    r"cosmetic|cosmeceutic|skin ?care|topical|moisturi|serum|cream|emulsion|sunscreen|"
    r"photoag|skin ag(?:e)?ing|wrinkle|hyperpigment|melasma|melanogen|whiten|brighten|"
    r"acne|skin barrier|epidermal barrier|stratum corneum|transdermal|dermal delivery|"
    r"skin permeation|dermatolog|hydrat|sensitive skin|atopic|irritation|keratinocyte|"
    r"fibroblast"
)
# 농도(%)
PERCENT = _find(r"(?<![\d.])\d{1,2}(?:\.\d+)?\s?%(?:\s?\(?w/[wv]\)?)?")
# 피부와 다른 분야
OTHER_FIELD = _find(
    r"cardi|heart|lung|pulmon|arthrit|kidney|renal\b|liver|hepat|\bbone|osteo|"
    r"neuro(?!cosm|sens)|brain|muscle|gingiv|vagin|menopaus|reproduct|testic|ovar|"
    r"endotheli|vascular|obes|colitis|asthma|sepsis|plant growth|seedling|\bsoil|"
    r"fruit quality|postharvest|broiler|poultry|\bfish\b|cattle|dairy|sheep|\brice plants|"
    r"virus|COVID"
)
SKIN_WORD = _find(
    r"\bskin|cutaneous|epiderm|dermal|dermat|cosmetic|cosmeceut|keratinocyte|melano|acne|"
    r"topical"
)
# 먹는 시험
ORAL = _find(
    r"\boral(?:ly)?\b|\bintake\b|ingest|supplementation|gavage|dietary|\bdrink|"
    r"capsules?\b|tablets?\b"
)
TOPICAL = _find(
    r"topical|\bcream|serum\b(?! level)|lotion|\bgel\b|moisturi|appl(?:y|ied|"
    r"ication) (?:to|on)|formulation|emulsion|cosmetic"
)
# 바른 성분이 아니라 몸속 물질을 잰 문장: 이름 앞말·뒷말
MEASURED_BEFORE = _find(
    r"(?:expression|levels?|contents?|amounts?|synthesis|production|concentrations?|"
    r"accumulation|secretion|biosynthesis|endogenous|intracellular|cellular|epidermal|"
    r"stratum corneum|depletion|loss|activity|activities|quantified|abundance|composition|"
    r"ratio)(?: of| in)?(?: the)?(?: \w+){0,3}[ ,(]*$"
)
MEASURED_AFTER = _find(
    r"[\s)]*(?:levels?|contents?|synthesis|production|biosynthesis|metabolism|expression|"
    r"depletion|species|profile|composition|concentrations? in|subclass|chain|signal+ing|"
    r"pathway|receptor|peroxidase|bioavailab)"
)
# 이름이 잡히지 않은 다른 물질과 함께 썼을 수 있음
WITH_OTHER = _find(
    r"\bcombin(?:ed|ation|ing)\b|\bmixtures?\b|\bco-(?:treat|admin|appl|deliver|encapsul|"
    r"load)\w*|\bin conjunction\b|\bplus\b|\bsynerg"
)
# 실제로 관찰한 결과(과거형)
PAST_RESULT = _find(
    r"\b(?:improved|enhanced|increased|reduced|decreased|inhibited|suppressed|attenuated|"
    r"alleviated|ameliorated|restored|promoted|upregulated|up-regulated|downregulated|"
    r"down-regulated|prevented|protected|stimulated|boosted|lowered|scavenged|mitigated|"
    r"strengthened|lightened|exhibited|showed|shown|demonstrated|revealed|led|resulted|"
    r"achieved|had|was|were|displayed|induced|caused|produced|remained|outperformed|"
    r"exerted|provided|maintained|confirmed|indicated|suggested|activated|elevated|"
    r"reached|observed|found)\b|\b(?:our|these) (?:results|findings|data)|\bp\s?[<=]|"
    r"\bin (?:this|the present) study\b"
)
# 효능 성분이 아니라 운반체·제형 재료로 쓰임
CARRIER = _find(
    r"\b(?:liposom|niosom|bicosom|vesicle|nanoparticle|nanocarrier|microcapsul|capsule|"
    r"hydrogel|scaffold|entrapment|encapsulation efficiency|swelling|viscosity|rheolog|"
    r"crosslink)\w*"
)
# 문장 경계. 약어(et al., Fig. 등) 뒤에서는 나누지 않음
SENTENCE_BREAK = re.compile(
    r"(?<=[.!?])(?<!al\.)(?<!e\.g\.)(?<!i\.e\.)(?<!Fig\.)(?<!Figs\.)(?<!vs\.)(?<!cf\.)"
    r"(?<!ca\.)(?<!No\.)(?<!approx\.)(?<!spp\.)(?<!sp\.)(?<!\s[A-Z]\.)\s+(?=[A-Z(])|"
    r"(?<=[a-z)][.!?])(?=(?:Aims?|Methods?|Results?|Conclusions?|Background|"
    r"Objectives?)\b)"
)
# 성분을 나열하지만 배합을 말하지 않는 문장
NOT_A_FORMULA = _find(
    r"extracts? (?:were|was|contain|rich)|rich (?:in|profile)|HPLC|chromatogra|identified|"
    r"levels? of|versus|\bvs\b|compared|solvent|choline chloride|NaDES|eutectic|"
    r"metabolism|commonly used|frequently used|suitable for|precursor|assay|peel contains|"
    r"bioactive compounds, including|such as|phytochemical|constituents|"
    r"computer simulation|biosynth|pathway"
)
# '이름 (약어)' 꼴에서 약어
ABBREVIATION_AFTER_NAME = re.compile(
    r"(?: (?:leaf|root|fruit|seed|flower|bark|peel|kernel))?(?: (?:extracts?|oil|filtrate|"
    r"water))?\s*[\(\[]([A-Za-zα-ωβ][A-Za-z0-9α-ω+\-]{1,9})[\)\];,]"
)
# 고분자·지질·분석 이름이라 성분 약어로 쓰지 않음
OTHER_ABBREVIATION = re.compile(
    r"(?:P[LD]*L*G?A|PLGA|PDLLA|PLLA|PCL.*|PMMA|TC|T-?CHO|[LHV]+DL.*|FC|CE|ASC|PSC|HAMA|"
    r"MeHA|OHA|IAHA|MAHA|ODex|CAPB|DNS|CLA|GLA|ALA|GSSG|NADP?H|LPC|HSPC|C\d+H\d+.*|NASHA|"
    r"LAB|TPGS|SP|SLs?|DOPC|DPPC|PAA|PVA)$"
)
