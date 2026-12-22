"""팀 전처리 성분 자료(저장소 밖)를 읽어 TL-02 검색용 사전을 만든다.

자료는 `FITCH_DATA_DIR`/전처리데이터/ 아래 CSV다(원본·전처리 결과는 Git에 넣지 않는다).
기준: 2026-12-21 전처리본(공유 폴더 `코드/전처리/` 01~12로 생성).
PostgreSQL 적재가 끝나면 같은 사전을 DB에서 만들도록 바꾼다.
"""

import csv
import logging
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DATA_DIR_ENV = "FITCH_DATA_DIR"
PREPROCESSED_DIR = "전처리데이터"
INGREDIENTS_FILE = "ingredients.csv"
ALIASES_FILE = "ingredient_aliases.csv"
PRODUCT_TYPE_FILE = "product_type_ingredients.csv"

# 한 글자 별칭(금·꿀·감 등)은 '금지'·'감사'처럼 일반 단어에 섞여 잘못 잡히므로 쓰지 않는다.
MIN_NAME_LENGTH = 2
NAME_SEPARATORS = re.compile(r"[\s\-()\[\],./·'’]+")
TRUE_TEXT = "true"

# 프로젝트 조건의 제품 유형은 한글(세럼) 또는 자료의 코드(serum)로 들어온다.
PRODUCT_TYPES = {"세럼": "serum", "토너": "toner", "크림": "cream", "클렌저": "cleanser"}

# 식약처 자료에 없는 통칭 → 표준 INCI. 팀이 정한 짧은 사전이며, 시연 문장('시카를 넣고 싶어요')처럼
# 상담에서 흔히 쓰는 이름만 둔다. 자료에 그 INCI가 없으면 건너뛴다.
# 여러 성분을 함께 가리키는 이름(세라마이드·AHA 등)은 하나로 정할 수 없어 넣지 않는다.
COMMON_NAMES = {
    "시카": "CENTELLA ASIATICA EXTRACT",
    "센텔라": "CENTELLA ASIATICA EXTRACT",
    "병풀": "CENTELLA ASIATICA EXTRACT",
    "어성초": "HOUTTUYNIA CORDATA EXTRACT",
    "티트리": "MELALEUCA ALTERNIFOLIA (TEA TREE) LEAF OIL",
    "비타민C": "ASCORBIC ACID",
    "비타민A": "RETINOL",
    "비타민E": "TOCOPHEROL",
    "비타민B5": "PANTHENOL",
    # 비타민B3는 나이아신도 가리키지만 화장품 상담에서는 나이아신아마이드를 뜻한다.
    "비타민B3": "NIACINAMIDE",
    "니아신아마이드": "NIACINAMIDE",
    "나이아신아미드": "NIACINAMIDE",
    "니코틴아마이드": "NIACINAMIDE",
    "nicotinamide": "NIACINAMIDE",
    "히알루론산나트륨": "SODIUM HYALURONATE",
    "살리실산": "SALICYLIC ACID",
    "글리콜산": "GLYCOLIC ACID",
    "젖산": "LACTIC ACID",
}


# 자료의 효능 코드 → 질문에서 그 효능을 가리키는 말
EFFECT_WORDS = {
    "보습": ("보습", "건조", "수분"),
    "진정": ("진정", "민감"),
    "미백": ("미백", "톤업", "브라이트닝"),
    "주름": ("주름", "탄력"),
    "각질": ("각질",),
    "장벽": ("장벽",),
    "항산화": ("항산화",),
    "피지": ("피지", "모공"),
}


def question_effects(question: str) -> set[str]:
    """질문이 가리키는 효능 코드."""
    return {effect for effect, words in EFFECT_WORDS.items() if any(w in question for w in words)}


def name_key(text: str) -> str:
    """띄어쓰기·괄호·대소문자 차이를 없앤 비교용 이름."""
    return NAME_SEPARATORS.sub("", text.casefold())


def is_latin(char: str) -> bool:
    return char.isascii() and char.isalnum()


def question_key(question: str) -> tuple[str, frozenset[int]]:
    """질문을 비교용 글자로 바꾸고, 영문 단어가 시작·끝나는 위치를 함께 돌려준다.

    영문 이름은 단어 경계에서만 찾으려고 쓴다. 띄어쓰기를 없애면
    'instructions and'에서 'sand'(모래)가, 'return all'에서 'rna'가 잡히기 때문이다.
    한글은 '레티놀을'처럼 조사가 붙으므로 경계를 따지지 않는다.
    """
    text = ""
    boundaries = {0}
    for word in NAME_SEPARATORS.split(question.casefold()):
        for char in word:
            if text and is_latin(char) != is_latin(text[-1]):
                boundaries.add(len(text))
            text += char
        boundaries.add(len(text))
    return text, frozenset(boundaries)


# 제품 유형 이름은 같은 이름의 원료(예: '크림')가 있어도 성분으로 보지 않는다.
# 예: '세라마이드 크림 추천'에서 '크림'을 원료로 잡지 않는다.
PRODUCT_TYPE_KEYS = frozenset(name_key(name) for pair in PRODUCT_TYPES.items() for name in pair)


@dataclass(frozen=True)
class Ingredient:
    ingredient_id: str
    name: str
    inci: str
    effects: tuple[str, ...]
    is_core: bool
    source_id: str
    # 식약처 기능성화장품 고시 함량('미백 2~5%'). 고시 성분이 아니면 빈 값
    functional: str


@dataclass(frozen=True)
class IngredientCatalog:
    ingredients: dict[str, Ingredient]
    # 비교용 이름 → 성분 ID(같은 이름이 여러 성분을 가리킬 수 있다)
    names: dict[str, tuple[str, ...]]
    # 이름 앞 두 글자 → 그 글자로 시작하는 이름 길이(긴 것부터). 질문이 길어도
    # 위치마다 있을 수 있는 길이만 확인하려고 쓴다.
    name_lengths: dict[str, tuple[int, ...]]
    # 제품 유형 코드 → 성분 ID → 그 유형 제품 중 사용 비율(%)
    type_share: dict[str, dict[str, float]]
    # 표준 INCI(대문자) → 성분 ID
    by_inci: dict[str, str]
    # 효능 코드 → 그 효능이 있는 성분 ID(효능이 있는 성분은 일부라 미리 모아 둔다)
    by_effect: dict[str, tuple[str, ...]]

    def find_named(self, question: str) -> list[str]:
        """질문에 나온 성분 ID를 질문 순서대로 돌려준다.

        위치마다 가장 긴 이름을 잡고 겹치는 짧은 이름은 버린다('병풀추출물' 안의 '병풀').
        """
        text, boundaries = question_key(question)
        spans: list[tuple[int, int, str]] = []
        for start in range(len(text) - MIN_NAME_LENGTH + 1):
            for length in self.name_lengths.get(text[start : start + MIN_NAME_LENGTH], ()):
                end = start + length
                key = text[start:end]
                if key not in self.names:
                    continue
                if is_latin(key[0]) and start not in boundaries:
                    continue
                if is_latin(key[-1]) and end not in boundaries:
                    continue
                spans.append((start, end, key))
                break
        taken = [False] * len(text)
        chosen: list[tuple[int, int, str]] = []
        for start, end, key in sorted(spans, key=lambda item: item[0] - item[1]):
            if not any(taken[start:end]):
                taken[start:end] = [True] * (end - start)
                chosen.append((start, end, key))
        found: dict[str, None] = {}
        for _, _, key in sorted(chosen):
            found.update(dict.fromkeys(self.names[key]))
        return list(found)

    def with_effect(self, effects: set[str], product_type: str) -> list[Ingredient]:
        """효능이 맞는 성분을 그 제품 유형에서 많이 쓰는 순서로 돌려준다."""
        type_text = product_type.strip()
        code = PRODUCT_TYPES.get(type_text, type_text.casefold())
        share = self.type_share.get(code, {})
        matched = {
            ingredient_id for effect in effects for ingredient_id in self.by_effect.get(effect, ())
        }
        return sorted(
            (self.ingredients[ingredient_id] for ingredient_id in matched),
            key=lambda item: (-share.get(item.ingredient_id, 0.0), not item.is_core, item.name),
        )


def name_lengths_by_prefix(names: Iterable[str]) -> dict[str, tuple[int, ...]]:
    lengths: dict[str, set[int]] = {}
    for key in names:
        lengths.setdefault(key[:MIN_NAME_LENGTH], set()).add(len(key))
    return {prefix: tuple(sorted(found, reverse=True)) for prefix, found in lengths.items()}


def read_rows(path: Path) -> Iterator[dict[str, str]]:
    """큰 CSV(별칭 8만여 행)를 한 번에 목록으로 올리지 않고 한 줄씩 읽는다."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        yield from csv.DictReader(file)


def parse_effects(raw: str) -> tuple[str, ...]:
    """PostgreSQL 배열 표기('{"진정","보습"}')를 튜플로 바꾼다."""
    inner = raw.strip().removeprefix("{").removesuffix("}")
    return tuple(part.strip().strip('"') for part in inner.split(",") if part.strip())


def load_catalog(data_dir: Path) -> IngredientCatalog:
    folder = data_dir / PREPROCESSED_DIR
    ingredients = {
        row["ingredient_id"]: Ingredient(
            ingredient_id=row["ingredient_id"],
            name=row["name_ko"],
            inci=row["inci_name"],
            effects=parse_effects(row["effect_codes"]),
            is_core=row["is_core"] == TRUE_TEXT,
            source_id=row["source_id"],
            functional=row["kr_functional"].strip(),
        )
        for row in read_rows(folder / INGREDIENTS_FILE)
    }
    names: dict[str, dict[str, None]] = {}

    def add_name(name: str, ingredient_id: str) -> None:
        key = name_key(name)
        if len(key) >= MIN_NAME_LENGTH and key not in PRODUCT_TYPE_KEYS:
            names.setdefault(key, {})[ingredient_id] = None

    for row in read_rows(folder / ALIASES_FILE):
        if row["ingredient_id"] in ingredients:
            add_name(row["alias"], row["ingredient_id"])
    by_inci = {item.inci.upper(): item.ingredient_id for item in ingredients.values() if item.inci}
    for common, inci in COMMON_NAMES.items():
        if inci in by_inci:
            add_name(common, by_inci[inci])
        else:
            logger.warning("통칭 %s의 INCI %s가 성분 자료에 없어 건너뜀", common, inci)

    by_effect: dict[str, list[str]] = {}
    for item in ingredients.values():
        for effect in item.effects:
            by_effect.setdefault(effect, []).append(item.ingredient_id)

    type_share: dict[str, dict[str, float]] = {}
    for row in read_rows(folder / PRODUCT_TYPE_FILE):
        type_share.setdefault(row["product_type"], {})[row["ingredient_id"]] = float(
            row["share_pct"]
        )
    return IngredientCatalog(
        ingredients=ingredients,
        names={key: tuple(ids) for key, ids in names.items()},
        name_lengths=name_lengths_by_prefix(names),
        type_share=type_share,
        by_inci=by_inci,
        by_effect={effect: tuple(ids) for effect, ids in by_effect.items()},
    )


def data_dir_from_env() -> Path:
    raw = os.environ.get(DATA_DIR_ENV, "").strip()
    if not raw:
        raise RuntimeError(f"{DATA_DIR_ENV}에 팀 데이터 수집 폴더 경로를 지정해주세요.")
    return Path(raw)
