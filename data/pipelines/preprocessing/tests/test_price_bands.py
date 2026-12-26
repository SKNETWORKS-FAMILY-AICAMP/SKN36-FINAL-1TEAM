# 17_price_bands.py 테스트 — 합성 데이터로 분류·가격 계산·상태·원본 확인을 본다 (원본 데이터 없이)
import csv
import importlib.util
import json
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
    assert 304 in pb.MOVE['cream']   # 분류는 세럼이지만 상품명과 리뷰 쪽 유형이 크림
    assert 294 in pb.MOVE['serum']   # 리뷰 쪽 유형과 같은 세럼
    dropped = {i for rows in pb.DROP.values() for i in rows}
    assert dropped.isdisjoint({294})
    assert dropped.isdisjoint({75, 204, 358, 493, 550, 563, 578, 595, 599, 624, 672, 673, 685, 687})


def test_products_waiting_for_team_check_are_dropped_with_reason():
    assert set(pb.DROP['옵션 섞임(팀 확인 필요)']) == {242, 243, 662, 678}
    assert {475, 558, 587, 674} <= set(pb.DROP['여드름 치료용(팀 확인 필요)'])
    rows = [item('Skin Care Kits'), item('Skin Care Kits'), item('Skin Care Kits')]   # 단품 · 옵션이 섞인 상품 · 세트
    got = pb.classify(rows, move={'cream': (0, 1)}, drop={'옵션 섞임(팀 확인 필요)': (1,)}, same=())
    assert got == [('cream', ''), ('cream', '옵션 섞임(팀 확인 필요)'), ('', '대상 카테고리 아님')]
    cream = next(r for r in pb.build(rows, got, {'USA'}, 2) if r['product_type'] == 'cream')
    assert cream['product_count'] == 1


def test_repeated_product_with_mixed_options_is_dropped_whole():
    """같은 상품을 두 번 올린 것 중 하나만 빼면 남은 하나가 가격에 들어가므로 둘 다 뺌"""
    reason = '옵션 섞임(팀 확인 필요)'
    rows = [item('Facial Cleansers', country='VNM', currency='VND') for _ in range(700)]
    got = pb.classify(rows, same=())
    assert got[662] == got[678] == ('cleanser', reason)


def test_judged_mixed_options_are_dropped():
    """유형별 순위로 더한 상품도 판단 파일의 '옵션 섞임'을 따름"""
    found = [{'product_id': '1', 'country': 'MEX', 'period_units_sold': 22}]
    judged = [verdict('1', why='옵션 섞임', country='MEX')]
    assert pb.judge(found, judged) == [('toner', '옵션 섞임')]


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


def found_item(pid, units=20, gmv=200.0, shop='A', l3='Toners'):
    return {'product_id': pid, 'period_units_sold': units, 'period_gmv': gmv,
            'currency_code': 'EUR', 'shop': {'shop_name': shop}, 'category': {'l3': {'name': l3}}}


def save(folder, name, items):
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(json.dumps(items), encoding='utf-8')


def test_load_found_reads_every_folder_once_and_skips_known_or_unsold(tmp_path):
    items = [found_item('1'), found_item('2'), found_item('3', units=0)]
    save(tmp_path / '상품찾기', 'DEU_601608_1.json', items)
    save(tmp_path / '상품찾기_리뷰용', 'DEU_601608_1.json', [found_item('1'), found_item('4')])
    # 정하지 않은 폴더는 읽지 않음
    save(tmp_path / '상품찾기_2026-12', 'DEU_601608_1.json', [found_item('5')])
    # 2번은 원본 700개에 이미 있음. 숫자 표기만 다르면 같은 값
    known = {'2': item(sold='20', gmv='200.00')}
    got = pb.load_found(str(tmp_path), known)
    assert [r['product_id'] for r in got] == ['1', '4'] and got[0]['country'] == 'DEU'
    save(tmp_path / '상품찾기_리뷰용', 'DEU_601608_2.json', [found_item('1', gmv=999.0)])
    with pytest.raises(CheckError):   # 같은 상품의 판매액이 파일마다 다르면 멈춤
        pb.load_found(str(tmp_path), {})


@pytest.mark.parametrize('raw', [{'sold': '21', 'gmv': '200'}, {'sold': '20', 'gmv': '201'}])
def test_load_found_stops_when_sales_differ_from_raw(tmp_path, raw):
    for name in pb.FOUND_DIRS:
        save(tmp_path / name, 'DEU_1_1.json', [found_item('1')])
    with pytest.raises(CheckError, match='다른 달'):
        pb.load_found(str(tmp_path), {'1': item(**raw)})


@pytest.mark.parametrize('first, second', [(0, 20), (20, 0)])
def test_load_found_stops_when_unsold_in_only_one_file(tmp_path, first, second):
    save(tmp_path / '상품찾기', 'DEU_1_1.json', [found_item('1', units=first)])
    save(tmp_path / '상품찾기_리뷰용', 'DEU_1_1.json', [found_item('1', units=second)])
    with pytest.raises(CheckError, match='파일마다 다름'):
        pb.load_found(str(tmp_path), {})


@pytest.mark.parametrize('month, stops', [('2026-03', True), (pb.PERIOD, False)])
def test_load_found_stops_on_file_of_other_month(tmp_path, month, stops):
    save(tmp_path / '상품찾기', 'DEU_1_1.json', [found_item('1')])
    save(tmp_path / '상품찾기_리뷰용', f'DEU_601608_{month}_1.json', [found_item('2')])
    if stops:
        with pytest.raises(CheckError, match='다른 달 파일'):
            pb.load_found(str(tmp_path), {})
    else:
        assert len(pb.load_found(str(tmp_path), {})) == 2


def test_load_found_stops_without_folder(tmp_path):
    save(tmp_path / pb.FOUND_DIRS[0], 'DEU_1_1.json', [found_item('1')])
    with pytest.raises(CheckError, match=pb.FOUND_DIRS[1]):
        pb.load_found(str(tmp_path), {})


def verdict(pid, kind='toner', why='', country='DEU'):
    return {'product_id': pid, 'country': country, 'product_type': kind, 'drop_reason': why}


def test_judge_follows_the_file_and_drops_low_sales(tmp_path):
    save(tmp_path / '상품찾기', 'DEU_1_1.json', [found_item('1'), found_item('2')])
    low, enough = found_item('3', units=9), found_item('4', units=10)
    save(tmp_path / '상품찾기_리뷰용', 'DEU_1_1.json', [low, enough])
    found = pb.load_found(str(tmp_path), {})
    judged = [verdict('1', 'cream'), verdict('2', why='비누'), verdict('3'), verdict('4')]
    got = pb.judge(found, judged)
    assert got == [('cream', ''), ('toner', '비누'), ('toner', pb.LOW_SALES), ('toner', '')]
    with pytest.raises(CheckError):   # 판단이 없는 상품
        pb.judge(found, [verdict('1')])
    with pytest.raises(CheckError):   # 모르는 유형
        pb.judge(found[:1], [verdict('1', 'mask')])
    with pytest.raises(CheckError):   # 다른 나라로 적힌 판단
        pb.judge(found[:1], [verdict('1', country='FRA')])
    with pytest.raises(CheckError):   # 같은 상품을 두 번 판단
        pb.judge(found[:1], [verdict('1'), verdict('1')])


def test_check_prices_stops_on_event_prices_but_ignores_dropped():
    rows = [item(gmv='100'), item(gmv='110'), item(gmv='120'), item(gmv='1')]
    keep = [('toner', '')] * 4
    with pytest.raises(CheckError):
        pb.check_prices(rows, keep)
    pb.check_prices(rows, keep[:3] + [('toner', '경품·이벤트 가격')])


@pytest.mark.parametrize(
    'gmv, stops', [('1000', False), ('1001', True), ('5', False), ('4.9', True)]
)
def test_check_prices_boundaries(gmv, stops):
    rows = [item(sold='1', gmv='100')] * 3 + [item(sold='1', gmv=gmv)]   # 가운데값 100
    if stops:
        with pytest.raises(CheckError):
            pb.check_prices(rows, [('toner', '')] * 4)
    else:
        pb.check_prices(rows, [('toner', '')] * 4)
