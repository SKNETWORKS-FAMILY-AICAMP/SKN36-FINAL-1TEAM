"""화면과 API가 함께 쓰는 국가 · 제품 유형 목록."""

COUNTRIES = {
    "US": "미국",
    "JP": "일본",
    "GB": "영국",
    "FR": "프랑스",
    "DE": "독일",
    "IT": "이탈리아",
    "ES": "스페인",
    "MX": "멕시코",
    "VN": "베트남",
    "TH": "태국",
    "ID": "인도네시아",
    "MY": "말레이시아",
    "PH": "필리핀",
    "SG": "싱가포르",
    "KR": "한국",
}
# 한국에서 나가는 수출을 비교하므로 한국은 수출 자료가 없다.
HOME_COUNTRY = "KR"
# API와 화면은 2글자(JP), DB는 ERD에 맞춰 3글자(JPN)를 쓴다.
COUNTRY_ISO3 = {
    "US": "USA",
    "JP": "JPN",
    "GB": "GBR",
    "FR": "FRA",
    "DE": "DEU",
    "IT": "ITA",
    "ES": "ESP",
    "MX": "MEX",
    "VN": "VNM",
    "TH": "THA",
    "ID": "IDN",
    "MY": "MYS",
    "PH": "PHL",
    "SG": "SGP",
    "KR": "KOR",
}
# 앞은 화면 주소와 DB에 쓰는 값, 뒤는 API와 화면에 보이는 값이다.
PRODUCTS = {"serum": "세럼", "toner": "토너", "cream": "크림", "cleanser": "클렌저"}

# DB에 저장하는 값과 보여 줄 이름
COUNTRY_CHOICES = [(COUNTRY_ISO3[code], name) for code, name in COUNTRIES.items()]
PRODUCT_CHOICES = list(PRODUCTS.items())
