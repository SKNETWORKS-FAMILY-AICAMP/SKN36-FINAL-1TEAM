# ingredient_related.csv 생성 = 효능 근거가 없는 성분 → 화학적으로 가까운, 근거가 있는 성분 (팀 정리)
#   예: 하이알루로닉애씨드(근거 없음) → 소듐하이알루로네이트. 화면에서 '비슷한 성분의 근거 보기'로만 쓴다
#   효능을 그대로 옮기지 않는다. 원본은 related_ingredients.csv(INCI 이름 쌍), 03·13 뒤에 실행
import json
import os

from _common import FEW_PAPERS, REFER, check_len, paths, rd, require, table_cols, today, update_record, write

TABLE = 'ingredient_related'
REVIEW = ('확인 전', '확인함')   # 사람이 두 성분의 관계를 확인했는지. 확인한 행만 related_ingredients.csv에서 바꾼다
FEW_NOTE = '논문이 1~2편뿐'   # 가리키는 성분이 13의 '논문 적음'(effect_codes 없이 _참고에만)이면 설명에 꼭 있어야 하는 말


def has_few_papers(r):
    ref = json.loads(r.get('effect_basis') or '{}').get(REFER, {})
    return any(any(x.startswith(FEW_PAPERS) for x in v['근거']) for v in ref.values())


def build(pairs, ingredients):
    """INCI 이름 쌍 → 성분 번호 쌍. 이름이 없거나 여럿이거나, 가리키는 성분에 효능 근거가 없으면 멈춘다"""
    by_inci = {}
    for r in ingredients:
        by_inci.setdefault(r['inci_name'], []).append(r)
    rows = []
    for p in pairs:
        a, b = by_inci.get(p['inci'], []), by_inci.get(p['related_inci'], [])
        require(len(a) == len(b) == 1, ('성분 사전에서 하나로 정해지지 않음', p, len(a), len(b)))
        require(a[0]['ingredient_id'] != b[0]['ingredient_id'], ('같은 성분', p))
        few = not b[0]['effect_codes'] and has_few_papers(b[0])
        require(not a[0]['effect_codes'] and (b[0]['effect_codes'] or few), ('효능 없는 성분 → 있는 성분이어야 함', p))
        require(few == (FEW_NOTE in p['note']), ('논문이 적은 성분을 가리키면 설명에 적고, 아니면 적지 않아야 함', p))
        require(p['review_status'] in REVIEW, ('확인 상태는 확인 전·확인함 중 하나', p))
        rows.append({'ingredient_id': a[0]['ingredient_id'], 'related_id': b[0]['ingredient_id'], 'relation': p['relation'], 'note': p['note'],
                     'review_status': p['review_status']})
    require(len({r['ingredient_id'] for r in rows}) == len(rows), '한 성분이 두 번 나옴')
    return sorted(rows, key=lambda r: r['ingredient_id'])


def main():
    OUT = paths()['OUT']
    pairs = rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'related_ingredients.csv'))
    rows = build(pairs, rd(os.path.join(OUT, 'ingredients.csv')))
    for r in rows:
        check_len(TABLE, r)
    write(os.path.join(OUT, f'{TABLE}.csv'), rows, table_cols(TABLE))
    update_record(TABLE, {'테이블': TABLE, '원본 파일': 'data/pipelines/preprocessing/related_ingredients.csv', '원본 행 수': len(pairs), '결과 행 수': len(rows),
                          '제외 행 수와 사유': '0', '매칭률': f'성분 번호 {len(rows)}/{len(pairs)}', '결측(미확인) 수': '0',
                          '사람 검수 필요 수': f"{sum(r['review_status'] == '확인 전' for r in rows)} (팀이 정리한 화학적 관계)", '처리 일시': today})
    print(f'{TABLE}.csv {len(rows)}행')


if __name__ == '__main__':
    main()
