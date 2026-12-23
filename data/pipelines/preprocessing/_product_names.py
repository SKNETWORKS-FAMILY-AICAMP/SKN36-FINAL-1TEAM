"""10이 쓰는 순수 함수 — 카테고리가 없는 제품을 이름으로 헤어·샤워·메이크업 등으로 나눔 (2026-12-23)

영어·프랑스어·독일어·스페인어·이탈리아어 이름을 본다. 네 유형(토너·세럼·크림·클렌저)으로 이미 정해진 제품에는 쓰지 않는다.
"""

import re

# 이름에 헤어·샤워 등의 말이 있어도 스킨케어인 것(메이크업 지우는 제품, 무향, 제모 크림 등)
NAME_OK = re.compile(
    r"bath (?:&|&amp;|and) body works|\bno[\s-]*make-?up\b|make-?\s?up[\s-]*(?:remov|entfern|melt|break-?up|wipes|reinig)|d[ée]maquill|desmaquill|remov\w+ make-?up|(?:fragrance|perfume|parfum|soap)[\s-]*free|(?:sans|sin|ohne|senza)\s+(?:parfum|perfume|savon|jab[oó]n|seife)|seifenfrei"
    r"|hair[\s-]*remov(?:al|er)|perfumed? body lotion|soap[\w\s]*\bmask\b|\b(?:face|facial) soap\b|\bbath\b[\w\s]*\bbody (?:lotion|cream)\b|\bfoundation\b.*\bmoisturi[sz]er\b|after[\s-]*(?:shave|sun|bath)|apr[eè]s[\s-]*(?:rasage|douche|soleil)|skin conditioner|\bbody hair\b",
    re.I,
)
NAME_OTHER = re.compile(
    r"\bhair|shampoo|shampoing|champ[uú]|xamp|conditioner|sp[üu]lung|make-?up|maquillage|mascara|lip-?stick|eau de (?:parfum|toilette)|\bperfume\b|deodor|d[ée]odor|tooth|mouthwash|dental|dentifrice|zahn"
    r"|shower|douche|dusch|ducha|doccia|\bbath|\bbain\b|soap|savon|seife|jab[oó]n|sapone|razor|shaving|\brasage|rasier|foundation|eye-?shadow|eyeliner|kajal|cheveux|capillaire|\bhaar|cabell?o|capelli|vaisselle|lessive|deterg",
    re.I,
)


def is_other(name):
    return bool(NAME_OTHER.search(NAME_OK.sub(' ', name)))
