"""18_reviews.py: 본문 정리·상태·언어 판단"""
import importlib

import pytest
from _common import CheckError

rv = importlib.import_module('18_reviews')


def test_form_titles_removed_and_skin_type_split():
    text, skin = rv.clean_text('Bahan: lembut\nManfaat produk: Mencerahkan\nJenis kulit: Kering')
    assert text == 'lembut\nMencerahkan' and skin == 'Kering'


def test_meaningful_title_kept():
    assert rv.clean_text('Absorption: good')[0] == 'Absorption: good'


def test_long_skin_field_stays_in_text():
    long = 'my skin is sensitive but no irritation at all'
    assert rv.clean_text('Skin type: ' + long) == (long, long)


def test_contacts_masked():
    text = rv.clean_text('call 081-234-56789 or https://a.b/c or @some_shop')[0]
    assert text == 'call [번호] or [링크] or [계정]'


def test_encoded_and_unusual_contacts_masked():
    """URL 인코딩한 연락처·이름과 http 없는 주소, 메신저 아이디, 괄호 전화번호, 전각 @"""
    def m(text):
        return rv.mask(text, ['Hong Gildong'])
    assert m('see https%3A%2F%2Fshop.example%2Fabc now') == 'see [링크] now'
    assert m('mail user%40example.com') == m('mail user%2540example.com') == m('mail user＠example.com') == 'mail [이메일]'
    assert m('by Hong%20Gildong') == 'by [이름]'
    assert m('line%3A hong_123') == m('instagram: hong_gildong') == m('Facebook: hong.gildong') == '[계정]'
    assert m('bit.ly/abc123 good') == m('bit.ly%2Fabc123 good') == '[링크] good'
    assert m('call (081) 234-5678 now') == m('call +44 (0)20 7946 0958 now') == 'call [번호] now'


def test_ordinary_text_not_masked():
    """연락처가 아닌 글은 한 글자도 바꾸지 않는다"""
    for text in ('Fine line: reduced a lot', 'smile line: softer', 'Bottom line: good product', 'ดีมาก 5555555555', '55555555555',
                 'nhanh.shop tư vấn', '100% good, 50%20 off', 'tiktok: great product', 'score 10/10 10/10 10/10', 'and/or 1.5/5', 'LH 18000000 (0d)'):
        assert rv.mask(text) == text
    assert rv.mask('Line: hong1234') == '[계정]'


def test_eight_digit_and_long_dash_phone_masked():
    """싱가포르 8자리는 싱가포르 리뷰이거나 앞에 연락 낱말이 있을 때만, 긴 줄표 번호는 어디서나 가린다"""
    assert rv.mask('WhatsApp 91234567') == 'WhatsApp [번호]' and rv.mask('call me at 9123 4567 ok') == 'call me at [번호] ok'
    assert rv.clean_text('9123-4567 for bulk', (), 'SGP')[0] == '[번호] for bulk' and rv.mask('9123%204567', (), 'SGP') == '[번호]'
    assert rv.mask('081–234–56789') == rv.mask('081\u00a0234\u00a056789') == rv.mask('081-234-56789') == '[번호]'
    for text in ('order 91234567', 'recall 91234567', 'call 18000000', 'call 912345678901234567'):
        assert rv.mask(text) == text


def test_dates_and_prices_not_masked_but_phones_near_them_are():
    for text in ('bought 2025-12-24 10:30', '24.12.2025 10:30', '24-12-2025 2025-12-30', 'harga 150.000 200.000 diskon', '150.000-200.000đ',
                 '1.250.000 - 1.500.000', '150.000 200.000 250.000'):
        assert rv.mask(text) == text
    assert rv.mask('2025-12-24 0812345678') == '2025-12-24 [번호]' and rv.mask('150.000 200.000 0912345678') == '150.000 200.000 [번호]'
    for phone in ('0912.345.600', '912.345.600', '091.234.5678', '+84 912.345.600', '08-12-2025-678', '2025 1224 1030'):
        assert rv.mask(phone) == '[번호]', phone


def test_use_same_with_precomputed_keys():
    gold = {'1': 'Great product!'}
    for i, text in (('1', 'Great product!'), ('2', 'great  product'), ('3', 'bad')):
        assert rv.use_of(i, text, gold, rv.gold_keys(gold)) == rv.use_of(i, text, gold)


def test_status():
    def s(t):
        return rv.status_of(t, rv.clean_text(t)[0])
    assert s('  ') == '본문 없음'
    assert s('👍👍👍') == '의미 없음'
    assert s('Hahipahipahipahipahipahipahip') == '의미 없음'
    assert s('Loại da: dầu') == '의미 없음'
    assert s('So nice so nice so nice so nice') == '분석 가능'
    assert s('Mùi nhẹ chưa rõ kết quả hhhhhhhhhh') == '분석 가능'
    assert s('ใช้ดีมากค่ะ') == '분석 가능'
    assert s('Kem mịn lắmmmmmm') == '분석 가능'
    assert s('สภาพผิว: ดีขึ้นกว่าเดิมนิดหน่อย') == '분석 가능'
    assert s('Bdbdhdhfjfjfkdkdkdkdkdkdkdkdkfjfj') == '의미 없음'


def test_language():
    assert rv.language_of('ใช้ดีมากค่ะ') == 'th'
    assert rv.language_of('kem này dùng hơi khô nhưng mùi thơm nhẹ') == 'vi'
    assert rv.language_of('The cream is light and it was good for my face') == 'en'
    assert rv.language_of('အရမ်းကောင်းပါတယ်') == 'my'


def test_sample_follows_quota_and_is_repeatable():
    rows = [{'review_id': f'{c}{i}', 'product_id': 'p', 'country': c, 'rating': 1 + i % 5} for c in [*rv.QUOTA, 'JPN'] for i in range(100)]
    a, b = rv.pick_sample(rows), rv.pick_sample(list(reversed(rows)))
    assert a == b and len({r['review_id'] for r, _ in a}) == 200
    for c, want in rv.QUOTA.items():
        mine = [why for r, why in a if r['country'] == c]
        assert len(mine) == want and mine.count('3점 이하') == want // 2
    assert not any(r['country'] == 'JPN' for r, _ in a)


def test_short_opinion_in_skin_field_stays_in_text():
    assert rv.clean_text('ประโยชน์ของสินค้า: หอม\nสภาพผิว: ใสขึ้น')[0] == 'หอม\nใสขึ้น'
    assert rv.clean_text('Loại da: Trắng sáng')[0] == 'Trắng sáng'
    for only in ('Oily and acne prone', 'Mọi loại da', 'ผิวมัน', 'Kering berminyak', 'Todo tipo de piel'):
        assert rv.clean_text('good\nSkin type: ' + only)[0] == 'good'


def test_messenger_id_and_name_masked():
    assert rv.clean_text('ได้@Line ได้เลย iD: abc_z')[0] == 'ได้[계정] ได้เลย [계정]'
    assert rv.clean_text('Thanks Hong Gildong', ['Hong Gildong'])[0] == 'Thanks [이름]'


def test_real_words_with_key_mashing_kept():
    assert rv.status_of('x', 'maganda ito bibili ako muli ' + 'dkfjskdjfksjdkfjsk' * 5) == '분석 가능'
    assert rv.status_of('x', 'ดี') == '분석 가능'


def test_key_mashing_in_skin_field_does_not_spoil_text():
    text = rv.clean_text('depo\ntot\nLoại da: gfhjkgfhjkbvcxzgfhjk')[0]
    assert text == 'depo\ntot' and rv.status_of('x', text) == '분석 가능'


def test_id_without_colon_masked_but_long_score_kept():
    assert rv.clean_text('Line ID abcd1234')[0] == '[계정]'
    assert rv.clean_text('fine line identified early')[0] == 'fine line identified early'
    assert rv.clean_text('call 081 234 5678')[0] == 'call [번호]'
    assert rv.clean_text('10000000000000000000000/10')[0] == '10000000000000000000000/10'


def test_text_same_as_gold_not_used_for_training():
    gold = {'1': 'Great product!', '2': 'ดี'}
    assert [rv.use_of(i, t, gold) for i, t in (('1', 'Great product!'), ('3', 'great  product'), ('4', 'ดู'), ('5', 'bad'))] == ['eval', 'classify_only', 'classify', 'classify']


def test_stops_without_name_mask_file(tmp_path, monkeypatch):
    """이름 가림 파일 없이 돌리면 이름이 그대로 나가므로 결과를 쓰기 전에 멈춤"""
    monkeypatch.setattr(rv, 'paths', lambda: {'BASE': str(tmp_path), 'OUT': str(tmp_path)})
    monkeypatch.setattr(rv, 'rd', lambda path: [])
    monkeypatch.setattr(rv, 'load_raw', lambda folder, products: ({('1', '2'): None}, 1))
    with pytest.raises(CheckError):
        rv.main()
    assert not list((tmp_path / '리뷰').glob('*'))


def test_empty_name_mask_file_stops_and_header_only_warns(tmp_path, monkeypatch, capsys):
    """빈 파일은 멈추고, 제목만 있으면 가릴 이름이 0개라고 알림. 정답표본을 새로 뽑은 것도 알림"""
    folder = tmp_path / '리뷰'
    folder.mkdir()
    product = {'product_id': '2', 'country': 'USA', 'product_type': 'serum', 'shop_name': 'shop', 'title': 'serum'}
    review = {'review_id': '1', 'review_timestamp_ms': 1767225600000, 'review_text': 'This serum is very good for my dry skin', 'rating': 5}
    real_rd = rv.rd
    monkeypatch.setattr(rv, 'paths', lambda: {'BASE': str(tmp_path), 'OUT': str(tmp_path)})
    monkeypatch.setattr(rv, 'rd', lambda path: [product] if path.endswith('대상상품.csv') else real_rd(path))
    monkeypatch.setattr(rv, 'load_raw', lambda f, products: ({('1', '2'): (review, 1767225600)}, 1))
    mask_file = folder / '개인정보_직접가림.csv'
    for empty in ('', '\ufeff', '\ufeff\n\n'):   # 글자 없이 BOM이나 빈 줄만 있어도 빈 파일
        mask_file.write_text(empty, encoding='utf-8')
        with pytest.raises(CheckError):
            rv.main()
    mask_file.write_text('review_id,가릴 말\n', encoding='utf-8')
    rv.main()
    out = capsys.readouterr().out
    assert '가릴 이름이 0개' in out and '정답표본을 새로 뽑았습니다' in out


def test_type_fix_changes_only_listed_product():
    """같은 제품이 두 유형으로 나뉘지 않게 적어 둔 상품만 바꾸고, 원본 목록의 다른 값은 그대로 둔다"""
    pid = '1729764099402733765'
    products = {pid: {'country': 'ITA', 'product_type': '크림'}, '1': {'country': 'ITA', 'product_type': '크림'}}
    rv.fix_types(products)
    assert products == {pid: {'country': 'ITA', 'product_type': '세럼'}, '1': {'country': 'ITA', 'product_type': '크림'}}
    assert set(rv.TYPE_FIXES.values()) <= {'세럼', '토너', '크림', '클렌저'} and not set(rv.TYPE_FIXES) & set(rv.EXCLUDED_PRODUCTS)


def test_excluded_product_moved_out_without_touching_others(tmp_path, monkeypatch):
    """뺀 상품의 리뷰만 reviews_excluded.csv로 가고 다른 상품의 리뷰는 모두 남는다"""
    folder, excluded = tmp_path / '리뷰', list(rv.EXCLUDED_PRODUCTS)
    folder.mkdir()
    (folder / '개인정보_직접가림.csv').write_text('review_id,가릴 말\n', encoding='utf-8')
    products = [{'product_id': p, 'country': 'USA', 'product_type': '토너', 'shop_name': 'shop', 'title': 'toner'} for p in [*excluded, 'keep']]
    raw = {(str(i), p['product_id']): ({'review_id': str(i), 'review_timestamp_ms': 1767225600000, 'review_text': 'This is very good for my skin', 'rating': 5}, 1767225600)
           for i, p in enumerate([*products, products[-1]])}
    real_rd = rv.rd
    monkeypatch.setattr(rv, 'paths', lambda: {'BASE': str(tmp_path), 'OUT': str(tmp_path)})
    monkeypatch.setattr(rv, 'rd', lambda path: products if path.endswith('대상상품.csv') else real_rd(path))
    monkeypatch.setattr(rv, 'load_raw', lambda f, p: (raw, len(raw)))
    rv.main()
    assert [r['product_id'] for r in real_rd(folder / 'reviews_clean.csv')] == ['keep', 'keep']
    assert sorted(r['product_id'] for r in real_rd(folder / 'reviews_excluded.csv')) == sorted(excluded)
    assert {r['product_id']: r['뺀 리뷰'] for r in real_rd(folder / '제외상품.csv')} == dict.fromkeys(excluded, '1')


def test_excluded_review_and_name_in_option(tmp_path, monkeypatch):
    """적어 둔 글만 빠지고 같은 상품의 다른 글은 남는다. 옵션 이름에 든 사람 이름도 가린다"""
    folder, (rid, pid) = tmp_path / '리뷰', next(iter(rv.EXCLUDED_REVIEWS))
    folder.mkdir()
    (folder / '개인정보_직접가림.csv').write_text('review_id,가릴 말\nR1,가나다\n', encoding='utf-8')
    product = {'product_id': pid, 'country': 'USA', 'product_type': '토너', 'shop_name': 'shop', 'title': 'toner'}
    raw = {(i, pid): ({'review_id': i, 'review_timestamp_ms': 1767225600000, 'review_text': 'This is very good for my skin', 'rating': 5,
                       'sku_variant_text': 'Item: 12.14.가나다'}, 1767225600) for i in (rid, '1')}
    real_rd = rv.rd
    monkeypatch.setattr(rv, 'paths', lambda: {'BASE': str(tmp_path), 'OUT': str(tmp_path)})
    monkeypatch.setattr(rv, 'rd', lambda path: [product] if path.endswith('대상상품.csv') else real_rd(path))
    monkeypatch.setattr(rv, 'load_raw', lambda f, p: (raw, len(raw)))
    rv.main()
    assert [(r['review_id'], r['sku']) for r in real_rd(folder / 'reviews_clean.csv')] == [('1', '12.14.[이름]')]
    assert [r['review_id'] for r in real_rd(folder / 'reviews_excluded.csv')] == [rid]
    log = real_rd(folder / '처리기록.csv')[-1]
    assert (log['상품 제외'], log['글 제외'], log['남은 리뷰']) == ('0', '1', '1')
