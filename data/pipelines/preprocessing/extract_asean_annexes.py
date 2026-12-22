# 수집 단계 보조: ASEAN 부속서 IV(색소)·VI(보존제)·VII(자외선 차단제) 표를 PDF에서 CSV로 뽑음
# 2026-12-22: 05_regulations.py가 ASEAN은 부속서 II·III만 읽어 보존제·자외선·색소가 식약처 보충 자료로만 들어왔음
#   (예: 페녹시에탄올이 '제한'·농도 빈칸, 원문은 보존제 VI 29번 1.0%) → 원문 표를 CSV로 만들어 05가 읽게 함
# 원본: 원본데이터/규제원문/asean_annexes_all.pdf (sources '27 asean annexes all')
#   IV Part 1 = PDF 259~265쪽, VI = 266~279쪽, VII = 280~290쪽
# 결과: <출력 폴더>/asean_annex_IV_colorants.csv · asean_annex_VI_preservatives.csv · asean_annex_VII_uv_filters.csv
#   다른 원본 CSV(asean_annex_II·III)와 같이 원본데이터/규제표/에 두면 05가 읽음
# 실행(전처리와 달리 PDF 라이브러리 필요, 한 번만):
#   uvx --with pdfplumber --with pymupdf python extract_asean_annexes.py <asean_annexes_all.pdf> <출력 폴더>
# 표 칸 위치는 pdfplumber로 찾고, 칸 글자는 PyMuPDF로 읽음
#   (pdfplumber 글자는 PDF에서 겹쳐 놓인 글자를 섞어 'CBeAnSz aNlkoo…'처럼 깨지는 칸이 있음, 277쪽 53·54번)
import csv, os, re, sys

import fitz  # PyMuPDF
import pdfplumber

PAGES = {'IV': range(259, 266), 'VI': range(267, 280), 'VII': range(281, 291)}
# 2026-12-22: 290쪽 32·33번은 표 테두리가 없어 표로 잡히지 않음 → PDF 290쪽 글자 그대로
VII_MANUAL = [
    {'ref_no': '32', 'substance': "1,1'-(1,4-piperazinediyl)bis[1-[2-[4-(diethylamino)-2-hydroxybenzoyl]phenyl]-methanone "
                                  'Bis-(Diethylaminohydroxybenzoyl Benzoyl) Piperazine Cas No. 919803-06-8',
     'max_concentration': '10% (7)', 'limitations': '', 'conditions_warnings': '', 'pdf_page': '290'},
    {'ref_no': '33', 'substance': "1,1'-(1,4-piperazinediyl)bis[1-[2-[4-(diethylamino)-2-hydroxybenzoyl]phenyl]-methanone "
                                  'Bis-(Diethylaminohydroxybenzoyl Benzoyl) Piperazine (nano) Cas No. 919803-06-8',
     'max_concentration': '10% (7)',
     'limitations': 'Only nanomaterials having the following characteristics are allowed: - Purity ≥ 97 % - Median particle size D50 '
                    '(50 % of the number below this diameter): ≥ 50 nm of number size distribution. Not to be used in applications that '
                    "may lead to exposure of the end user's lungs by inhalation.",
     'conditions_warnings': '', 'pdf_page': '290'},
]
DEL = re.compile(r'^(entry )?(moved or )?deleted$|intentionally', re.I)
HEAD = re.compile(r'^(reference|colour index|a$)', re.I)


def clean(s):
    return re.sub(r'\s+', ' ', (s or '').replace('\u00ad', '')).strip()


def cell_text(fpage, bbox):
    return clean(fpage.get_textbox(fitz.Rect(*bbox))) if bbox else ''


def tables(pdf, doc, pages, ncol):
    """페이지마다 칸 수가 ncol인 표의 행 → 칸 글자 목록"""
    out = []
    for pn in pages:
        ppage, fpage = pdf.pages[pn - 1], doc[pn - 1]
        for t in ppage.find_tables():
            if len(t.rows[0].cells) != ncol: continue
            for row in t.rows:
                out.append((pn, [cell_text(fpage, c) for c in row.cells]))
    return out


def main(pdf_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    doc = fitz.open(pdf_path)
    with pdfplumber.open(pdf_path) as pdf:
        res = {}
        for annex in ('VI', 'VII'):
            rows = []
            for pn, c in tables(pdf, doc, PAGES[annex], 5):
                if HEAD.match(c[0]): continue
                if not c[0]:   # 번호 없는 줄 = 앞 행이 쪽을 넘어 이어진 것
                    if rows:
                        for k, v in zip(('substance', 'max_concentration', 'limitations', 'conditions_warnings'), c[1:]):
                            rows[-1][k] = clean(rows[-1][k] + ' ' + v)
                    continue
                rows.append({'ref_no': c[0], 'substance': c[1], 'max_concentration': c[2], 'limitations': c[3],
                             'conditions_warnings': c[4], 'pdf_page': str(pn)})
            if annex == 'VII':
                have = {r['ref_no'] for r in rows}
                rows += [m for m in VII_MANUAL if m['ref_no'] not in have]
            if annex == 'VI':
                # 2026-12-22: 277쪽 53번 칸 아래 'CAS No. 121-54-0'(벤제토늄클로라이드 번호)이 54번 칸 위치에 놓여 54번에 섞임 → 53번으로
                by = {r['ref_no']: r for r in rows}
                tag = 'CAS No. 121-54-0'
                if by.get('54', {}).get('substance', '').startswith(tag):
                    by['54']['substance'] = clean(by['54']['substance'][len(tag):])
                    by['53']['substance'] = clean(by['53']['substance'] + ' ' + tag)
            for r in rows: r['entry_status'] = 'deleted' if DEL.search(r['substance']) else 'entry'
            res[annex] = rows
        rows = []
        for pn, c in tables(pdf, doc, PAGES['IV'], 7):
            # 2026-12-21: 번호 없는 줄 = 앞 행 칸 안의 이어지는 줄(262쪽 45430 '…in Lip' 뒤 'products. 0.0025% … Toothpaste …')
            #   전에는 버려서 치약 한도 0.0025%가 빠졌음 → VI·VII처럼 앞 행 칸에 이어 붙임
            #   쪽마다 머리글 둘째 줄('' '' 1 2 3 4 '')은 건너뜀. 칸 상자가 겹쳐 앞 줄 글자가 다음 줄에 또 잡히면(45430 'Toothpaste and
            #   products to be used') 이미 붙은 글자는 다시 붙이지 않음
            if not c[0]:
                if c[1:] == ['', '1', '2', '3', '4', '']: continue
                if rows and any(c[1:]):
                    for k, v in zip(('colour', 'field_1', 'field_2', 'field_3', 'field_4', 'other_limitations'), c[1:]):
                        if v and v not in rows[-1][k]: rows[-1][k] = clean(rows[-1][k] + ' ' + v)
                continue
            if HEAD.match(c[0]) or c[0].lower().startswith('number') or c[0] == 'Denomination': continue
            rows.append({'ci_no': c[0], 'colour': c[1], 'field_1': c[2], 'field_2': c[3], 'field_3': c[4], 'field_4': c[5],
                         'other_limitations': c[6], 'pdf_page': str(pn)})
        res['IV'] = rows
    cols = ['ref_no', 'entry_status', 'substance', 'max_concentration', 'limitations', 'conditions_warnings', 'pdf_page']
    for annex, fn, cs in (('VI', 'asean_annex_VI_preservatives.csv', cols), ('VII', 'asean_annex_VII_uv_filters.csv', cols),
                          ('IV', 'asean_annex_IV_colorants.csv',
                           ['ci_no', 'colour', 'field_1', 'field_2', 'field_3', 'field_4', 'other_limitations', 'pdf_page'])):
        with open(os.path.join(out_dir, fn), 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, cs); w.writeheader(); w.writerows(res[annex])
        print(fn, len(res[annex]))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
