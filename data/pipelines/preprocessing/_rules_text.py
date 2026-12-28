"""rules.csv의 안내 문구(message)를 화면에 그대로 보여 줄 수 있는 글로 만든다.

06_rules.py가 쓴다. 파일 경로·표 이름·검수 메모 같은 작업용 말은 빼고, 근거의 이름·쪽·링크와
'확인한 것 / 찾지 못한 것'은 남긴다. 등급·경고 수준·pH 숫자·출처 번호는 여기서 다루지 않는다.
"""

import re

# 안내 문구에 남으면 안 되는 작업용 말. 06이 저장하기 전에 모든 행을 확인한다
INTERNAL = re.compile(
    r"근거 계획|논문 검수|미적재|정규식|팀 정의|group_ids|구성원 0|핵심 성분 C\d"
    r"|fulltext_xml|\.csv|\.pdf p\.|규제원문/|규제표/|원본데이터/|성분효능/| 테이블|🟡"
    r"|등급 (?:yellow|green|red)|RAG|학습 불가|사람 확인"
    r"|(?:위|아래) 행|보유 PDF|source \d"
)
# 원문 파일 경로는 빼고 쪽 번호만 남긴다: (규제원문/a.pdf p.5) → (p.5)
FILE_WITH_PAGE = re.compile(r"\((?:규제원문|규제표|논문)/[^()\s]+ (p\.[^()]*)\)")
FILE_ONLY = re.compile(r" ?\((?:규제원문|규제표|논문)/[^()\s]+\)")
NAMES = (
    ("규제표/mx_2010_preservatives.csv ref 33", "멕시코 보존제 목록(2010) 33번"),
    ("규제표/kr_annex2_restricted.csv", "한국 안전기준 별표 2"),
)
NOT_FOUND = "뒷받침하는 근거를 찾지 못해 확인 필요"
NOT_TESTED = "두 성분을 함께 써서 직접 확인한 논문은 찾지 못함"


def clean_source(text: str) -> str:
    """근거 문구에서 파일 경로를 뺀다. 출처 번호는 파일 이름으로 찾으므로 번호를 정한 뒤에 부른다"""
    for old, new in NAMES:
        text = text.replace(old, new)
    text = FILE_ONLY.sub("", FILE_WITH_PAGE.sub(r"(\1)", text))
    return text.replace(" ; ", ", ")


def evidence_note(supporting: int, opposing: int, has_source: bool) -> str:
    """충돌·시너지 규칙의 논문 근거를 쉬운 말로 적는다. 반대 결과가 있으면 빼지 않고 함께 적는다"""
    if supporting:
        note = f"뒷받침하는 논문 {supporting}편"
    else:
        note = NOT_TESTED if has_source else NOT_FOUND
    return note + (f", 다른 결과를 낸 논문 {opposing}편" if opposing else "")


def internal_words(message: str) -> list[str]:
    return INTERNAL.findall(message)
