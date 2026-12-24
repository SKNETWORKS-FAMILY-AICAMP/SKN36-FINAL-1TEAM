"""리뷰 주제 분류 → 나라·제품 유형별 만족·불만 집계

  python -X utf8 20_review_topics.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

<결과 폴더>/리뷰/의 reviews_clean.csv(18번 결과)와 리뷰주제_분류.csv(sLLM·Claude가 만든 분류)를 읽는다.
분류를 누가 했는지는 classifier 열에 남긴다. 분류 파일을 바꾸고 다시 실행하면 집계도 바뀐다.
분류가 없는 새 리뷰, 분류한 뒤 글이 바뀐 리뷰는 분모에 넣지 않고 unclassified로 센다. 별점은 주제 판단에 쓰지 않는다.
"""
import collections
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write

rv = importlib.import_module('18_reviews')
DELIVERY = '배송·포장·판매자'     # 제품 자체의 평가가 아니라 따로 본다
MIN_MENTIONS = 5                  # 언급이 이보다 적으면 비율을 순위로 쓰지 않는다


def split(value):
    return [t for t in value.split(';') if t]


def key(r):
    return r['review_id'], r['product_id']


def current_labels(rows, labels, excluded=()):
    """(지금 글에 맞는 분류, 글이 바뀌어 다시 분류할 것). excluded: 뺀 상품의 리뷰. 분류는 파일에 두고 집계에서만 뺀다"""
    text, skip = {key(r): r['text_clean'] for r in rows}, {key(r) for r in excluded}
    labels = [r for r in labels if key(r) not in skip]
    require(all(key(r) in text for r in labels), '분석 가능한 글이 아닌 리뷰가 분류 파일에 있음')
    stale = [r for r in labels if r['text_hash'] != rv.text_hash(text[key(r)])]
    return [r for r in labels if r['text_hash'] == rv.text_hash(text[key(r)])], stale


def check_labels(labels):
    ids = [key(r) for r in labels]
    require(len(ids) == len(set(ids)), '분류 파일에 같은 리뷰가 두 번 있음')
    bad = {t for r in labels for t in split(r['praise']) + split(r['complaint']) if t not in rv.TOPICS}
    require(not bad, f'목록에 없는 주제: {sorted(bad)}')


def pct(n, total):
    """소수 첫째 자리 반올림(6.25 → 6.3). 셀 글이 없으면 0%로 읽히지 않게 빈칸"""
    return (2000 * n + total) // (2 * total) / 10 if total else ''


def skew_notice(rows):
    """글의 절반 이상이 한 상품이나 한 판매점에서 나온 칸에 붙이는 안내. '데이터 부족'인 칸은 이미 표시돼 있어 비운다"""
    n, products = len(rows), collections.Counter(r['product_id'] for r in rows)
    if rv.lack_reasons(n, len(products)):
        return ''
    shops = collections.Counter(r['shop_name'] for r in rows if r.get('shop_name'))
    top_product, top_shop = (max(counts.values(), default=0) for counts in (products, shops))
    if 2 * max(top_product, top_shop) < n:
        return ''
    if 2 * top_product < n:
        where, what = f'{pct(top_shop, n)}%가 한 판매점에서', '그 판매점 상품'
    elif top_shop > top_product:   # 그 판매점의 다른 상품 글도 있을 때만 판매점을 함께 적는다. 수가 같으면 같은 말을 두 번 하게 된다
        where, what = f'{pct(top_product, n)}%가 한 상품에서, {pct(top_shop, n)}%가 한 판매점에서', '그 상품과 판매점'
    else:
        where, what = f'{pct(top_product, n)}%가 한 상품에서', '그 상품'
    return f'글의 {where} 나왔습니다. 시장 전체보다 {what}의 평가에 가깝습니다.'


def period(rows):
    """집계에 쓴 글의 출처와 첫·마지막 작성일(UTC). TL-11이 기준 연도를 함께 돌려줄 때 쓴다"""
    days = [r['review_date'] for r in rows]
    return {'source': rv.SOURCE, 'first_date': min(days, default=''), 'last_date': max(days, default='')}


def top3(counts, total):
    """많이 나온 제품 주제 3개. 언급이 MIN_MENTIONS보다 적으면 한두 사람의 말이 대표처럼 보이므로 뺀다.
    3위와 건수가 같은 주제는 함께 적는다"""
    best = sorted((x for x in counts if x[1] != DELIVERY and x[0] >= MIN_MENTIONS), key=lambda x: (-x[0], rv.TOPICS.index(x[1])))
    best = [x for x in best if len(best) <= 3 or x[0] >= best[2][0]]
    return ' / '.join(f'{t} {c}건({pct(c, total)}%)' for c, t in best)


def aggregate(rows, labels):
    """rows: 분석 가능한 리뷰. 반환: (주제별 집계, 나라·유형별 요약)"""
    label = {key(r): r for r in labels}
    topics, brief = [], []
    for (country, kind), every in rv.by_country_type(rows):
        g = [(r, label[key(r)]) for r in every if key(r) in label]   # 분류가 하나도 없어도 줄은 남긴다
        n = len(g)
        products = collections.Counter(r['product_id'] for r, _ in g)
        lack = rv.lack_reasons(n, len(products))
        base = {'country': country, 'product_type': kind, **period(r for r, _ in g), 'texts': n, 'products': len(products),
                'top_product_pct': pct(max(products.values(), default=0), n), 'data_status': '분류 전' if not n else '데이터 부족' if lack else '사용 가능',
                'reason': ' · '.join(lack + ([f'미분류 {len(every) - n}건'] if len(every) > n else []))}
        who = ' + '.join(sorted({x['classifier'] for _, x in g}))
        ranked = {}
        for t in rv.TOPICS:
            row = {**base, 'topic_group': '구매 과정' if t == DELIVERY else '제품', 'topic': t}
            for side in ('praise', 'complaint'):
                hit = [r['product_id'] for r, x in g if t in split(x[side])]
                row |= {f'{side}_n': len(hit), f'{side}_pct': pct(len(hit), n), f'{side}_products': len(set(hit))}
                ranked.setdefault(side, []).append((len(hit), t))
            row |= {f'few_{s}': 'O' if row[f'{s}_n'] < MIN_MENTIONS else '' for s in ('praise', 'complaint')} | {'classifier': who}
            topics.append(row)

        brief.append({**base, 'top_praise': top3(ranked['praise'], n), 'top_complaint': top3(ranked['complaint'], n),
                      'product_complaint_n': sum(bool(set(split(x['complaint'])) - {DELIVERY}) for _, x in g),
                      'delivery_praise_n': dict((t, c) for c, t in ranked['praise'])[DELIVERY],
                      'delivery_complaint_n': dict((t, c) for c, t in ranked['complaint'])[DELIVERY],
                      'not_used_n': sum(x['not_used'] == 'O' for _, x in g),
                      'no_topic_n': sum(not x['praise'] and not x['complaint'] for _, x in g),
                      'unclassified': len(every) - n, 'classifier': who, 'notice': skew_notice([r for r, _ in g])})
    return topics, brief


def load_reviews(out):
    """(분석 가능한 리뷰, 뺀 상품의 리뷰)"""
    rows = [r for r in rd(os.path.join(out, 'reviews_clean.csv')) if r['text_status'] == '분석 가능']
    return rows, rd(os.path.join(out, 'reviews_excluded.csv'))


def load_topic_labels(out, rows, excluded):
    """주제 분류를 읽어 검사하고 (지금 글에 맞는 분류, 다시 분류할 것)으로 나눈다"""
    labels = rd(os.path.join(out, '리뷰주제_분류.csv'))
    check_labels(labels)
    return current_labels(rows, labels, excluded)


def main():
    out = os.path.join(paths()['OUT'], '리뷰')
    rows, excluded = load_reviews(out)
    labels, stale = load_topic_labels(out, rows, excluded)
    if stale:
        print(f"주의: 분류한 뒤 글이 바뀐 {len(stale)}건은 집계에서 뺐습니다. 다시 분류하세요: {[r['review_id'] for r in stale]}")
    topics, brief = aggregate(rows, labels)
    require(sum(r['texts'] for r in brief if r['product_type'] == '전체') == len(labels), '나라 합계가 분류 건수와 다름')   # 틀린 표를 덮어쓰지 않게 먼저 확인
    write(os.path.join(out, '주제집계_상세.csv'), topics, list(topics[0]), bom=True)
    write(os.path.join(out, '주제집계_요약.csv'), brief, list(brief[0]), bom=True)
    print(f"분류 {len(labels)}건 / 분석 가능 {len(rows)}건, 요약 {len(brief)}행, 상세 {len(topics)}행")


if __name__ == '__main__':
    main()
