"""새 논문(이슈 #49)과 기존 논문의 조합 문장 중 읽고 고른 근거 문장(evidence_added.csv)을 원본에서 찾아 evidence 행으로 만든다 (12_evidence.py가 씀)

표에는 문장 대신 그 문장에만 있는 짧은 글(anchor)을 적는다. 문장은 항상 원본 글자 그대로이고, 원본이 바뀌어 찾지 못하면 멈춘다.
문장 나누기는 수집 단계(efficacy_public_build.py)와 같다. 논문마다 넣은 행이나 '제외' 행이 하나 이상 있어야 한다.
"""

import csv
import html
import os
import re

from _common import rd, require
from _matching import paper_id

LISTS = ('combo_papers_added.csv', 'ingredient_papers_added.csv')
# 기존 논문은 근거표에 적힌 것만 읽는다(2026-12-23 전체 논문에서 두 성분을 함께 쓴 결과를 다시 찾아 고름)
EXISTING = ('combo_papers_pmc.csv', 'epmc_papers.csv')
HERE = os.path.dirname(os.path.abspath(__file__))
SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z(])')
# 글자 앞의 '<'만 태그로 본다. 'p < 0.05'의 부등호는 지우지 않는다. '<?…?>'는 PMC XML의 그림 표시용 글자
TAG = re.compile(r'<\?.*?\?>|</?[a-zA-Z][^>]*>', re.S)
HEADING = re.compile(r'<(h\d|title)\b[^>]*>.*?</\1>', re.S)
INLINE = re.compile(r'</?(?:i|b|em|strong|u|sc|sub|sup|italic|bold)>', re.I)
NOT_BODY = re.compile(r'<(front|ref-list|back)\b.*?</\1>', re.S)


def sentences(text):
    """제목·초록·본문 글을 문장으로. 소제목은 문장 앞에 붙지 않게 뺀다"""
    text = TAG.sub(' ', INLINE.sub('', HEADING.sub(' ', NOT_BODY.sub(' ', text))))
    return [s.strip() for s in SPLIT.split(' '.join(html.unescape(text).split())) if s.strip()]


def pick(all_sentences, anchor):
    """anchor가 들어 있는 문장. 딱 하나가 아니면 멈춘다(같은 문장이 두 번 나오는 것은 하나로 봄)"""
    hit = list(dict.fromkeys(s for s in all_sentences if anchor in s))
    require(anchor and len(hit) == 1, ('근거 문장을 하나로 찾지 못함', anchor, len(hit)))
    return hit[0]


def build(choices, texts, by_inci):
    """(evidence 행 목록, 제외 기록). choices: evidence_added.csv 행, texts: {논문 번호: 문장 목록}, by_inci: {INCI: 성분 ID 집합}"""
    require({c['paper_id'] for c in choices} == set(texts), ('결정이 없거나 목록에 없는 논문', {c['paper_id'] for c in choices} ^ set(texts)))

    def ingredient(inci):
        ids = by_inci.get(inci, set())
        require(len(ids) == 1, ('성분을 하나로 찾지 못함', inci, sorted(ids)))
        return next(iter(ids))

    rows, out = [], []
    for c in choices:
        if c['type'] == '제외':
            require(c['note'], ('제외 사유 없음', c['paper_id']))
            out.append({'paper_id': c['paper_id'], '사유': c['note']})
            continue
        require({'efficacy': c['effect_code'], 'concentration': c['conc_pct'], 'combo': c['relation'] in ('시너지', '주의')}.get(c['type']),
                ('근거 종류와 값이 맞지 않음', c))
        sentence = pick(texts[c['paper_id']], c['anchor'])
        if c['type'] == 'concentration':
            require(re.search(rf"(?<![\d.]){re.escape(c['conc_pct'])}\s?%", sentence), ('문장에 그 농도가 없음', c))
        ids = [ingredient(c['inci'])] + ([ingredient(c['inci_b'])] if c['type'] == 'combo' else [])
        ids.sort()   # DB CHECK: ingredient_id < ingredient_b
        rows.append({'evidence_type': c['type'], 'ingredient_id': ids[0], 'ingredient_b': ids[1] if len(ids) > 1 else '',
                     'effect_code': c['effect_code'], 'conc_pct': c['conc_pct'], 'relation': c['relation'],
                     'paper_id': c['paper_id'], 'sentence': sentence, 'review_status': '자동 추출'})
    require(len({tuple(r.values()) for r in rows}) == len(rows), '같은 근거 행이 두 번 있음')
    return rows, out


def load(folder, by_inci):
    with open(os.path.join(HERE, 'evidence_added.csv'), encoding='utf-8', newline='') as f:
        choices = list(csv.DictReader(f))
    chosen, parent, texts = {c['paper_id'] for c in choices}, os.path.dirname(folder), {}
    for base, fn in [(folder, x) for x in LISTS] + [(parent, x) for x in EXISTING]:
        for r in rd(os.path.join(base, fn)):
            pid = paper_id(r['pmcid'], r['pmid'])
            if pid in texts or (base == parent and pid not in chosen):
                continue
            title = r['title'].strip()
            texts[pid] = sentences(title if title.endswith('.') else title + '.') + sentences(r['abstract'])
            xml = os.path.join(base, 'fulltext_xml', pid + '.xml')
            if os.path.exists(xml):
                with open(xml, encoding='utf-8') as f:
                    texts[pid] += sentences(f.read())
    return build(choices, texts, by_inci)
