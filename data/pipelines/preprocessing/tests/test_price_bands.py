# 17_price_bands.py 테스트 — 합성 데이터로 분류·가격 계산·상태·원본 확인을 본다 (원본 데이터 없이)
import csv
import importlib.util
import os
import subprocess
import sys

import pytest
from _common import CheckError, table_cols

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, '17_price_bands.py')
spec = importlib.util.spec_from_file_location('price_bands', PATH)
pb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pb)


def item(l3='Toners', sold='10', gmv='100', shop='A', country='USA', currency='USD', month='2026-11'):
    return {'month': month, 'country': country, 'l3': l3, 'shop_name': shop, 'currency': currency,
            'period_units_sold': sold, 'period_gmv': gmv}


def test_classify_moves_drops_and_keeps_best_seller():
    rows = [item('Moisturizers & Mists'), item(), item('Face Masks'), item(sold='5'), item(sold='50')]
    got = pb.classify(rows, move={'serum': (0,)}, drop={'세트·묶음': (1,)}, same=((3, 4),))
    assert got == [('serum', ''), ('toner', '세트·묶음'), ('', '대상 카테고리 아님'), ('toner', '같은 상품 중복'), ('toner', '')]


def test_label_rows_do_not_overlap():
    dropped = [i for rows in pb.DROP.values() for i in rows]
    same = [i for rows in pb.SAME for i in rows]
    assert len(dropped + same) == len(set(dropped + same))   # 한 행에 뺀 이유가 둘이거나, 뺀 행이 같은 상품 묶음에 들어가지 않음


def test_single_face_products_in_other_categories_are_used():
    """세트·여드름·마스크·각질 분류에 올라온 얼굴용 단품이 빠지지 않음 (원본 행 번호)"""
    assert {204, 493, 550, 563, 578, 595, 672, 673, 685, 687} <= set(pb.MOVE['cream'])
    assert {75, 358, 599, 624} <= set(pb.MOVE['serum'])
    moved = [i for rows in pb.MOVE.values() for i in rows]
    assert len(moved) == len(set(moved))   # 한 행을 두 유형으로 옮기지 않음
    dropped = {i for rows in pb.DROP.values() for i in rows}
    assert dropped.isdisjoint({75, 204, 358, 493, 550, 563, 578, 595, 599, 624, 672, 673, 685, 687})


def test_products_waiting_for_team_check_are_dropped_with_reason():
    assert set(pb.DROP['옵션 섞임(팀 확인 필요)']) == {242, 243}
    assert {475, 558, 587, 674} <= set(pb.DROP['여드름 치료용(팀 확인 필요)'])
    rows = [item('Skin Care Kits'), item('Skin Care Kits'), item('Skin Care Kits')]   # 단품 · 옵션이 섞인 상품 · 세트
    got = pb.classify(rows, move={'cream': (0, 1)}, drop={'옵션 섞임(팀 확인 필요)': (1,)}, same=())
    assert got == [('cream', ''), ('cream', '옵션 섞임(팀 확인 필요)'), ('', '대상 카테고리 아님')]
    cream = next(r for r in pb.build(rows, got, {'USA'}, 2) if r['product_type'] == 'cream')
    assert cream['product_count'] == 1


def test_classify_stops_on_conflicting_labels():
    with pytest.raises(CheckError):
        pb.classify([item()], move={}, drop={'비누': (0,), '미스트': (0,)}, same=())
    with pytest.raises(CheckError):   # 다른 나라 상품은 같은 상품으로 묶지 않음
        pb.classify([item(), item(country='JPN')], move={}, drop={}, same=((0, 1),))


@pytest.mark.parametrize('shops, status', [
    ('', '자료 부족'), ('AB', '자료 부족'), ('ABC', '참고(상품 적음)'), ('AABB', '참고(상품 적음)'),
    ('AAB', '참고(상점 치우침)'), ('AAABC', '참고(상점 치우침)'), ('AABBC', '사용 가능'), ('AAABBC', '사용 가능'),
])
def test_status(shops, status):
    got = pb.band([float(i + 1) for i in range(len(shops))], list(shops))
    assert got['status'] == status
    assert (got['price_mid'] == '') == (status == '자료 부족')   # 모르면 0이 아니라 빈칸


def test_price_is_sales_divided_by_units():
    rows = [item(sold='10', gmv=str(10 * p), shop=s) for p, s in zip((1, 2, 3, 4, 5), 'ABCDE')]
    out = pb.build(rows, [('toner', '')] * 5, {'USA'}, 2)
    assert [r['product_type'] for r in out] == list(pb.PRODUCT_TYPES)   # 상품이 없는 유형도 행은 있음
    toner = out[1]
    assert (toner['price_low'], toner['price_mid'], toner['price_high']) == ('2.00', '3.00', '4.00')
    assert (out[0]['product_count'], out[0]['price_mid'], out[0]['status']) == (0, '', '자료 부족')
    assert set(toner) == set(table_cols('price_bands'))   # 상품명·상점명·상품 ID 열 없음


@pytest.mark.parametrize('bad', [{'country': 'CAN'}, {'month': '2026-10'}, {'sold': '0'}, {'currency': 'EUR'}])
def test_build_stops_on_bad_row(bad):
    with pytest.raises(CheckError):
        pb.build([item(), item(**bad)], [('toner', '')] * 2, {'USA'}, 2)


def test_stops_when_raw_file_changed(tmp_path):
    raw = tmp_path / '원본데이터' / 'fastmoss_tiktok' / pb.FILE
    raw.parent.mkdir(parents=True)
    with open(raw, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(item())); w.writeheader(); w.writerow(item())
    done = subprocess.run([sys.executable, '-X', 'utf8', PATH, '--data-dir', str(tmp_path), '--out-dir', str(tmp_path)],
                          capture_output=True, text=True, encoding='utf-8')
    assert done.returncode != 0 and '분류할 때와 다름' in done.stderr
    assert not (tmp_path / 'price_bands.csv').exists()
