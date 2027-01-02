"""학습 데이터에 쓴 나라 · 제품 유형 · 사실 종류 표 (vocab-20270102).

학습 코드(train_data.py)는 dev2에 올리지 않으므로, 서비스 경로에 필요한 값만 여기에 옮겨 둔다.
값은 main-v0.3 학습 데이터를 만든 train_data.PRODUCT_TYPES · COUNTRIES와 같다(2027-01-02 확인).
바꾸면 학습 데이터와 어긋나므로 새 학습 없이 고치지 않는다.
"""

from __future__ import annotations

VOCAB_VERSION = "vocab-20270102"

PRODUCT_TYPES = ("세럼", "토너", "크림", "클렌저")
COUNTRIES = {
    "US": "미국", "JP": "일본", "GB": "영국", "DE": "독일", "FR": "프랑스",
    "ES": "스페인", "IT": "이탈리아", "VN": "베트남", "TH": "태국", "ID": "인도네시아",
    "MY": "말레이시아", "PH": "필리핀", "SG": "싱가포르", "MX": "멕시코", "KR": "한국",
}  # fmt: skip

# 학습 데이터(synth-v0.3)의 facts.items[].kind 6종. 이 밖의 kind는 멈추지 않고 경고만 남긴다.
FACT_KINDS = (
    "literature",
    "ingredient_profile",
    "regulation_result",
    "combination_result",
    "experiment_setup",
    "experiment_result",
)
