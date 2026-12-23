"""리뷰의 전체 느낌·잘 맞음·재구매·피부 타입 → 나라별 집계와 묶음별 주제

  python -X utf8 21_review_signals.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

<결과 폴더>/리뷰/의 reviews_clean.csv(18번), 리뷰주제_분류.csv, 리뷰신호_분류.csv를 읽는다. 주제 집계(20번)는 바꾸지 않는다.
주제가 없는 글("좋아요", "나한테 맞아요")도 여기서는 쓴다. 분류가 없거나 글이 바뀐 리뷰는 빼고 unclassified로 센다.
"""
import collections
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write

rt = importlib.import_module('20_review_topics')
rv = rt.rv
# '알 수 없음': 배송 이야기만 있거나 아직 안 쓴 글. 만족 비율의 분모에서 뺀다
VALUES = {'overall': ['만족', '불만', '섞임', '알 수 없음'], 'fit': ['맞음', '안 맞음', ''], 'repurchase': ['했음', '할 생각', '안 함', '']}
SKINS = ['건성', '지성', '복합성', '민감성', '여드름성', '중성']   # 글쓴이가 자기 피부라고 적은 것만. 여러 개면 ';'


def check_signals(rows):
    ids = [rt.key(r) for r in rows]
    require(len(ids) == len(set(ids)), '분류 파일에 같은 리뷰가 두 번 있음')
    bad = [(r['review_id'], k, r[k]) for r in rows for k, ok in VALUES.items() if r[k] not in ok]
    bad += [(r['review_id'], 'skin_type', r['skin_type']) for r in rows if set(rt.split(r['skin_type'])) - set(SKINS)]
    require(not bad, f'목록에 없는 값: {bad[:5]}')


def by_country(rows, signals):
    """나라·제품 유형별 건수. 만족 비율은 제품에 대한 느낌을 알 수 있는 글만 분모로 쓴다"""
    sig, groups = {rt.key(r): r for r in signals}, collections.defaultdict(list)
    for r in rows:
        groups[(r['country'], '전체')].append(r)
        groups[(r['country'], r['product_type'])].append(r)
    out = []
    for (country, kind), every in sorted(groups.items()):
        used = [r for r in every if rt.key(r) in sig]
        g = [sig[rt.key(r)] for r in used]
        n = {k: collections.Counter(x[k] for x in g) for k in VALUES}
        known = len(g) - n['overall']['알 수 없음']
        products = len({r['product_id'] for r in used})
        out.append({'country': country, 'product_type': kind, **rt.period(used), 'texts': len(g), 'products': products, 'unclassified': len(every) - len(g),
                    'data_status': '사용 가능' if known >= rv.MIN_TEXTS and products >= rv.MIN_PRODUCTS else '데이터 부족',
                    **{f'느낌_{v}': n['overall'][v] for v in VALUES['overall']}, '느낌을 아는 글': known, '만족 비율(%)': rt.pct(n['overall']['만족'], known),
                    **{f'잘맞음_{v}': n['fit'][v] for v in VALUES['fit'] if v}, **{f'재구매_{v}': n['repurchase'][v] for v in VALUES['repurchase'] if v},
                    **{f'피부_{s}': sum(s in rt.split(x['skin_type']) for x in g) for s in SKINS}})
    return out


def by_group(rows, signals, labels):
    """다시 산 사람, 잘 맞는다는 사람, 피부 타입별로 어떤 주제를 말했는지(모든 나라 합계). 나라별로는 건수가 적어 나누지 않는다"""
    review, topic = {rt.key(r): r for r in rows}, {rt.key(r): r for r in labels}
    groups = collections.defaultdict(list)
    for s in signals:
        if rt.key(s) not in topic:
            continue
        names = [('재구매', s['repurchase']), ('잘 맞음', s['fit'])] + [('피부 타입', x) for x in rt.split(s['skin_type'])]
        for name in names + [('비교: 모든 글', '전체')]:
            if name[1]:
                groups[(*name, '전체')].append(rt.key(s))
                groups[(*name, review[rt.key(s)]['product_type'])].append(rt.key(s))
    out = []
    for (name, value, product_type), keys in sorted(groups.items()):
        g, when = [topic[k] for k in keys], rt.period(review[k] for k in keys)
        for t in rv.TOPICS:
            row = {'group': name, 'value': value, 'product_type': product_type, **when, 'texts': len(g),
                   'data_status': '사용 가능' if len(g) >= rv.MIN_TEXTS else '데이터 부족', 'topic': t}
            for side in ('praise', 'complaint'):
                c = sum(t in rt.split(x[side]) for x in g)
                row |= {f'{side}_n': c, f'{side}_pct': rt.pct(c, len(g)), f'few_{side}': 'O' if c < rt.MIN_MENTIONS else ''}
            out.append(row)
    return out


def main():
    out = os.path.join(paths()['OUT'], '리뷰')
    rows = [r for r in rd(os.path.join(out, 'reviews_clean.csv')) if r['text_status'] == '분석 가능']
    excluded = rd(os.path.join(out, 'reviews_excluded.csv'))
    signals = rd(os.path.join(out, '리뷰신호_분류.csv'))
    check_signals(signals)
    signals, stale = rt.current_labels(rows, signals, excluded)
    labels, _ = rt.current_labels(rows, rd(os.path.join(out, '리뷰주제_분류.csv')), excluded)
    if stale:
        print(f"주의: 분류한 뒤 글이 바뀐 {len(stale)}건은 뺐습니다. 다시 분류하세요: {[r['review_id'] for r in stale]}")
    country, group = by_country(rows, signals), by_group(rows, signals, labels)
    require(sum(r['texts'] for r in country if r['product_type'] == '전체') == len(signals), '나라 합계가 분류 건수와 다름')
    write(os.path.join(out, '추가집계_나라별.csv'), country, list(country[0]), bom=True)
    write(os.path.join(out, '추가집계_묶음별주제.csv'), group, list(group[0]), bom=True)
    print(f'신호 {len(signals)}건 / 분석 가능 {len(rows)}건, 나라별 {len(country)}행, 묶음별 주제 {len(group)}행')


if __name__ == '__main__':
    main()
