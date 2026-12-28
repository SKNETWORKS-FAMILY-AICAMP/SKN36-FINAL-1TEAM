"""문단 → 검색용 조각. 문장 가운데를 자르지 않고, 다른 구역의 문단은 섞지 않는다."""

from _rag_text import Block, split_sentences

LONG_PARAGRAPH = 1.2  # 문단이 최대 글자 수의 이 배를 넘으면 문장 경계에서 나눈다
SENTENCE_SLACK = 1.05  # 문장을 마저 넣을 때 최대 글자 수를 이만큼까지 넘긴다
MIN_PART = 0.6  # 나눈 조각은 최대 글자 수의 이 비율은 채운다
SHORT_TAIL = 0.2  # 마지막 조각이 이보다 짧으면 앞 조각에 붙인다


def split_paragraph(text: str, max_chars: int) -> list[str]:
    """긴 문단을 비슷한 길이로 나눈다. 한 문장이 최대보다 길면 자르지 않고 둔다."""
    part_count = max(1, -(-len(text) // max_chars))
    target = max(len(text) / part_count, max_chars * MIN_PART)
    parts: list[str] = []
    current = ""
    for sentence in split_sentences(text):
        too_long = len(current) + len(sentence) > max_chars * SENTENCE_SLACK
        if current and (too_long or len(current) >= target):
            parts.append(current)
            current = ""
        current += sentence
    if parts and len(current) < max_chars * SHORT_TAIL:
        parts[-1] += current
    elif current:
        parts.append(current)
    return [part.strip() for part in parts]


def pack_blocks(blocks: list[Block], max_chars: int) -> list[Block]:
    """같은 구역·같은 소제목의 이웃 문단을 최대 글자 수까지 묶는다. 문단 사이는 줄바꿈."""
    chunks: list[Block] = []
    for block in blocks:
        is_long = len(block.text) > max_chars * LONG_PARAGRAPH
        for part in split_paragraph(block.text, max_chars) if is_long else [block.text]:
            last = chunks[-1] if chunks else None
            same_section = last is not None and (last.section, last.title) == (
                block.section,
                block.title,
            )
            if same_section and len(last.text) + len(part) + 1 <= max_chars:
                chunks[-1] = Block(last.section, last.title, f"{last.text}\n{part}")
            else:
                chunks.append(Block(block.section, block.title, part))
    return chunks
