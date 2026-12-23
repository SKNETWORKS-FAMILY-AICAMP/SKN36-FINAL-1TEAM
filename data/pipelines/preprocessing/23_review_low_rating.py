"""낮은 별점(3점 이하) 리뷰에 함께 나온 불만 주제 집계 (TL-11 '낮은 별점 동시 언급')

  python -X utf8 23_review_low_rating.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

20번과 같은 파일(reviews_clean.csv, 리뷰주제_분류.csv)을 읽는다. 함께 나온 횟수일 뿐 별점이 낮은 원인이라는 뜻이 아니다.
"""
import collections
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, source_id, write

rt = importlib.import_module('20_review_topics')
rv = importlib.import_module('18_reviews')
LOW = 3
MIN_LOW = 10   # 낮은 별점 글이 이보다 적으면 비율을 쓰지 않고 건수만


def aggregate(rows, labels):
    """나라('전체' 포함) × 제품 유형('전체' 포함)마다 낮은 별점 글의 불만 주제 수. 낮은 별점 글이 없는 칸은 만들지 않는다"""
    label = {rt.key(r): r for r in labels}
    groups = collections.defaultdict(list)
    for r in rows:
        if rt.key(r) not in label or not r['rating']:
            continue
        for g in {(c, k) for c in (r['country'], '전체') for k in (r['product_type'], '전체')}:
            groups[g].append((int(r['rating']), rt.split(label[rt.key(r)]['complaint']), r['product_id']))
    out = []
    for (country, kind), every in sorted(groups.items()):
        low = [topics for rating, topics, _ in every if rating <= LOW]
        high = [topics for rating, topics, _ in every if rating > LOW]
        if not low:
            continue
        base = {'country': country, 'product_type': kind, 'low_texts': len(low),
                'low_products': len({p for rating, _, p in every if rating <= LOW}), 'other_texts': len(high),
                'data_status': '사용 가능' if len(low) >= MIN_LOW else '건수만'}
        n = collections.Counter(t for x in low for t in set(x) or {'불만 주제 없음'})
        m = collections.Counter(t for x in high for t in set(x))
        for topic, c in sorted(n.items(), key=lambda x: (-x[1], x[0])):
            out.append({**base, 'topic_group': '-' if topic == '불만 주제 없음' else '구매 과정' if topic == rt.DELIVERY else '제품', 'topic': topic, 'low_n': c,
                        'low_pct': rt.pct(c, len(low)) if len(low) >= MIN_LOW else '',
                        'other_n': m[topic] if topic != '불만 주제 없음' else ''})
    return out


def main():
    out = os.path.join(paths()['OUT'], '리뷰')
    rows = [r for r in rd(os.path.join(out, 'reviews_clean.csv')) if r['text_status'] == '분석 가능']
    labels = rd(os.path.join(out, '리뷰주제_분류.csv'))
    rt.check_labels(labels)
    labels, _ = rt.current_labels(rows, labels, rd(os.path.join(out, 'reviews_excluded.csv')))
    res = aggregate(rows, labels)
    require(res, '낮은 별점 리뷰가 없음')
    src = source_id('FastMoss API')
    res = [{**r, 'review_period': f'{rv.START}~{rv.END}', 'review_source_id': src} for r in res]
    write(os.path.join(out, '낮은별점_불만주제.csv'), res, list(res[0]), bom=True)
    print(f"낮은 별점 글 {next(r['low_texts'] for r in res if (r['country'], r['product_type']) == ('전체', '전체'))}건, {len(res)}행")


if __name__ == '__main__':
    main()
