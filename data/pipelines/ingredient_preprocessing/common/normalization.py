"""성분명·CAS 를 비교하는 공통 기준."""

import re

CAS = re.compile(r"\b\d{2,7}-\d{2}-\d\b")


def norm(value):
    """대소문자와 공백을 무시하고 이름을 비교할 때 쓴다."""
    return re.sub(r"\s", "", value).casefold()


def split_inci(text):
    """한 칸에 적힌 여러 INCI명을 나눈다. 숫자 앞 쉼표는 화학명의 일부라 나누지 않는다."""
    return re.split(r";| / |,(?!\d)|\n", text)
