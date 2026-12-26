"""낮은 별점(3점 이하) 리뷰에 함께 나온 불만 주제 집계 (TL-11 '낮은 별점 동시 언급')

  python -X utf8 23_review_low_rating.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

20번과 같은 파일(reviews_clean.csv, 리뷰주제_분류.csv)을 읽는다. 함께 나온 횟수일 뿐 별점이 낮은 원인이라는 뜻이 아니다.
낮은 별점만 골라 받은 글(낮은별점_따로받은글.csv)이 있으면 collected_as로 구분한 행을 따로 붙인다. 일반 리뷰의 건수·비율에는 더하지 않는다.
"""
import collections
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd, require, write

rt = importlib.import_module('20_review_topics')
LOW = rt.rv.LOW_RATING
NORMAL, LOW_ONLY = '일반 리뷰', '낮은 별점만 모은 글'
MIN_LOW = 10   # 낮은 별점 글이 이보다 적으면 비율을 쓰지 않고 건수만


def aggregate(rows, labels):
    """나라('전체' 포함) × 제품 유형('전체' 포함)마다 낮은 별점 글의 불만 주제 수. 낮은 별점 글이 없는 칸은 만들지 않는다"""
    label = {rt.key(r): r for r in labels}
    groups = collections.defaultdict(list)
    for r in rows:
        if rt.key(r) not in label or not r['rating']:
            continue
        for g in {(c, k) for c in (r['country'], '전체') for k in (r['product_type'], '전체')}:
            groups[g].append((int(r['rating']), rt.split(label[rt.key(r)]['complaint']), r))
    out = []
    for (country, kind), every in sorted(groups.items()):
        low = [topics for rating, topics, _ in every if rating <= LOW]
        high = [topics for rating, topics, _ in every if rating > LOW]
        if not low:
            continue
        base = {'country': country, 'product_type': kind, **rt.period(r for _, _, r in every), 'low_texts': len(low),
                'low_products': len({r['product_id'] for rating, _, r in every if rating <= LOW}), 'other_texts': len(high),
                'data_status': '사용 가능' if len(low) >= MIN_LOW else '건수만'}
        n = collections.Counter(t for x in low for t in set(x) or {'불만 주제 없음'})
        m = collections.Counter(t for x in high for t in set(x))
        for topic, c in sorted(n.items(), key=lambda x: (-x[1], x[0])):
            out.append({**base, 'topic_group': '-' if topic == '불만 주제 없음' else '구매 과정' if topic == rt.DELIVERY else '제품', 'topic': topic, 'low_n': c,
                        'low_pct': rt.pct(c, len(low)) if len(low) >= MIN_LOW else '',
                        'other_n': m[topic] if topic != '불만 주제 없음' else ''})
    return out


def aggregate_low_only(rows, known):
    """낮은 별점만 골라 받은 글의 불만 주제 수. 일부 상품만 골라 받은 것이라 건수만 적고 비율은 비운다. known(일반 리뷰)에 있으면 세지 않는다.
    18번을 거치지 않은 파일이라 분석 기간·상품 제외·제품 유형 통일을 여기서 똑같이 적용한다"""
    rows = [{**r, 'product_type': rt.rv.TYPE_FIXES.get(r['product_id'], r['product_type'])}
            for r in rows if rt.key(r) not in known and r['product_id'] not in rt.rv.EXCLUDED_PRODUCTS
            and rt.rv.START <= r['review_date'] <= rt.rv.END]
    require(all(r['rating'] and int(r['rating']) <= LOW for r in rows), '낮은 별점이 아닌 글이 섞임')
    require(all(r['text_hash'] == rt.rv.text_hash(r['text_clean']) for r in rows), '분류한 뒤 글이 바뀜')
    require(all(t in rt.rv.TOPICS for r in rows for t in rt.split(r['complaint'])), '모르는 주제')
    require(len({rt.key(r) for r in rows}) == len(rows), '중복이 있음')
    return [{**r, 'data_status': '건수만', 'low_pct': '', 'other_texts': '', 'other_n': '', 'collected_as': LOW_ONLY}
            for r in aggregate(rows, rows) if '전체' not in (r['country'], r['product_type'])]


def main():
    out = os.path.join(paths()['OUT'], '리뷰')
    rows, excluded = rt.load_reviews(out)
    labels, _ = rt.load_topic_labels(out, rows, excluded)
    res = aggregate(rows, labels)
    require(res, '낮은 별점 리뷰가 없음')
    res = [{**r, 'collected_as': NORMAL} for r in res]
    extra = os.path.join(out, '낮은별점_따로받은글.csv')
    if os.path.exists(extra):
        res += aggregate_low_only(rd(extra), {rt.key(r) for r in [*rows, *excluded]})
    write(os.path.join(out, '낮은별점_불만주제.csv'), res, list(res[0]), bom=True)
    print(f"낮은 별점 글 {next(r['low_texts'] for r in res if (r['country'], r['product_type']) == ('전체', '전체'))}건, {len(res)}행")


if __name__ == '__main__':
    main()
