# manufacturers.csv 생성 = 제조사 87곳(기존 24 + 추가 63) (인계 문서 5.10, 설계 문서 manufacturers)
#   제조사가 아닌 15곳도 구분(vendor_type)을 붙여 함께 둠 → 표 전체는 102행
#   (중개·협업 8 = 파트너로 따로 안내, 확인 필요 5·제조업 아님 2 = 안내하지 않음)
# 2026-12-23 이슈 #81: 공식 홈페이지로 확인한 제조사 63곳을 맨 뒤에 붙임
#   식약처 CGMP 명단과 소량 생산 검색에서 찾음
#   원본은 저장소 밖의 원본데이터/제조사/manufacturers_추가확인.csv
# 2026-12-23 이슈 #40: 아래 규칙으로 39곳을 만든 뒤, 공식 홈페이지·식약처 명단으로 확인하고 데이터 담당이 승인한 결과(원본데이터/제조사/manufacturers_확인결과.csv, 저장소 밖)를 적용
#   → 유지·제외, 사업자번호, MOQ, 조건, 제형, 문의 URL, 확인일은 확인 결과를 씀. 제조업 등록·CGMP는 계속 식약처 명단으로 판정
# 2026-12-18 규칙:
#   ① 사업자번호: 원본 값 우선, 없으면 식약처 명단에서 이름이 '정확히' 같은 곳(정규화 후 1개 번호)만. 비슷한 이름은 검수 목록만
#   ② mfds_registered: 번호가 식약처 명단에 '화장품제조'로 있으면 true, 아니면 false(+미확인 검수)  ③ cgmp: CGMP 명단에 번호가 있으면 true
#   ④ 기존 17곳 확인일 = vendors.csv 확인일(5곳), 나머지는 원본 파일 저장일(확인 필요)  ⑤ 문의 URL '미확인'이면 원본의 근거 URL  ⑥ MOQ 없으면 빈칸(0 금지)
#   ⑦ 조건: 기존=조건+일정, 신규=MOQ조건  ⑧ 제형: 신규만
# 이메일·전화 열은 넣지 않음. vendors.json·원문_ 폴더는 설계 원본 목록에 없어 사용 안 함
# 2026-12-21 (1d0a6ea 독립 검토 → 사용자 결정): vendors.csv는 업체명·checked(확인일) 두 칸만 씀 — 기존 17곳 중 이 파일에 있는 업체의 실제 확인일
# manufacturer_id는 SERIAL(DB 자동)이라 CSV에 넣지 않음
import collections, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, OUT, LOG, today, rd, write, update_record, check_len, require, table_cols
from _manufacturers import add_confirmed, add_serum, apply_confirmation, company_key as key

RAW = os.path.join(BASE, '원본데이터', '제조사')   # 이 파일은 제조사 하위 폴더

A = rd(os.path.join(RAW, 'manufacturers.csv'))
B = rd(os.path.join(RAW, 'small_batch_candidates_new22.csv'))
G = rd(os.path.join(RAW, 'mfds_cgmp_certified_sites.csv'))
L = rd(os.path.join(RAW, 'mfds_cosmetic_business_list.csv'))
require((len(A), len(B)) == (17, 22))

def digits(s): return re.sub(r'\D', '', s or '')
L_ind = collections.defaultdict(set); L_name = collections.defaultdict(set); L_disp = {}
for r in L:
    b = digits(r['BIZRNO'])
    if not b: continue
    L_ind[b].add(r['INDUTY']); L_name[key(r['ENTP_NAME'])].add(b); L_disp[b] = r['ENTP_NAME'].strip()
G_biz = {digits(r['BIZRNO']) for r in G if digits(r['BIZRNO'])}
# 2026-12-22 (3a84531 처음부터 독립 검토 → 사용자 결정): 코드에 실제 업체 이름·사업자번호를 두지 않음(팀 규칙 업체 A~D) — 아래 두 규칙은 원본에서 읽음
# 이름 앞 영문 약자를 한글 글자 이름으로 읽어(예: 'ABC…' → '에이비씨') 식약처 명단에 이름만 비슷한 업체가 있는지 검수 목록에만 적음(자동 채움 안 함)
LETTER_KO = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', '에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 지'.split()))
def similar_frag(name):
    m = re.match(r'([A-Z]{2,})(?=[가-힣])', name.strip())
    return ''.join(LETTER_KO[c] for c in m.group(1)) if m else ''
# 2026-12-20: 수집해 둔 업체 원문 HTML 하단에 사업자등록번호가 적힌 업체는 그 번호를 씀 — 기존 17곳 중 8번째(0부터 7) 업체:
#   그 업체 이름이 적힌 원문_기존17곳 HTML에서 '사업자등록번호 ddd-dd-ddddd'를 읽어, 번호가 하나이고 식약처 명단에 화장품제조로 있을 때만
#   (다른 업체 HTML의 번호는 원본·식약처 이름 일치 값과 대조한 적이 없어 쓰지 않음)
HTML_BIZ_ROWS = {7}
HTML_DIR = os.path.join(RAW, '원문_기존17곳')
HTML_BIZ = {}
for _i in HTML_BIZ_ROWS:
    _n = A[_i]['업체'].strip(); _nums = set(); _files = []
    for _fn in sorted(os.listdir(HTML_DIR)):
        if not _fn.endswith('.html'): continue
        with open(os.path.join(HTML_DIR, _fn), encoding='utf-8', errors='replace') as _f:
            _html = _f.read()
        if _n not in _html: continue
        _found = re.findall(r'사업자\s*등록\s*번호\s*[:：]?\s*(?:<[^>]*>\s*)*(\d{3}-\d{2}-\d{5})', _html)
        if _found: _nums |= {re.sub(r'\D', '', x) for x in _found}; _files.append(_fn)
    require(len(_nums) == 1, ('기존 17곳 원문 HTML 사업자번호가 하나가 아님', _i, len(_nums)))
    _b = next(iter(_nums)); require('화장품제조' in L_ind.get(_b, set()), ('원문 HTML 사업자번호가 식약처 화장품제조 명단에 없음', _i))
    HTML_BIZ[_n] = (_b, f"원본 HTML(원문_기존17곳/{'·'.join(_files)} 하단 사업자등록번호)")

# 기존 17곳은 원본에 확인일이 없어 원본 파일 저장일로 대신함. 파일 수정 시각을 읽으면 복사 방법·PC마다 값이 달라지므로
# 저장일을 고정값으로 둔다(manufacturers.csv 수집본 저장일). 원본을 새로 받으면 이 날짜도 같이 고칠 것
A_SAVED_DATE = '2026-12-16'
a_date = A_SAVED_DATE
# 2026-12-21: 기존 17곳 중 vendors.csv에 확인일(checked)이 있는 업체(5곳 — 원문_기존17곳 HTML 저장일과 같음)는
#   그 날짜를 씀(전에는 원본 저장일 2026-12-16으로 대신해 실제보다 2일 새것처럼 보였음). 연락처·이메일 칸은 읽지 않음
V_DATE = {r['company'].strip(): r['checked'].strip() for r in rd(os.path.join(RAW, 'vendors.csv')) if r.get('checked', '').strip()}
require(all(re.fullmatch(r'\d{4}-\d{2}-\d{2}', d) for d in V_DATE.values()), ('vendors.csv 확인일 형식', V_DATE))
V_USED = set()
rows, review = [], []
def build(name, biz_raw, moq, cond, form, url, url_alt, checked, origin, date_note):
    note = []
    biz = digits(biz_raw); how = '원본' if biz else ''
    if not biz and name in HTML_BIZ:
        biz, how = HTML_BIZ[name]
    if not biz:
        cands = L_name.get(key(name), set())
        if len(cands) == 1: biz = next(iter(cands)); how = '식약처 명단 이름 일치'
        elif len(cands) > 1: note.append(f'이름 일치 번호 {len(cands)}개 → 비움')
    frag = similar_frag(name)
    if frag:
        hits = sorted({(b, L_disp[b]) for n, bs in L_name.items() if key(frag) in n for b in bs})
        if hits: note.append('이름만 비슷한 식약처 업체: ' + ', '.join(f'{d}({b})' for b, d in hits) + ' → 넣지 않음')
    reg = bool(biz) and '화장품제조' in L_ind.get(biz, set())
    if biz and biz not in L_ind: note.append('사업자번호가 식약처 명단에 없음')
    if not biz: note.append('사업자번호 미확인 → 제조업 등록·CGMP false(미확인)')
    elif not reg: note.append(f"식약처 명단 업종: {'/'.join(sorted(L_ind.get(biz, []))) or '없음'} (제조 아님)")
    cg = biz in G_biz if biz else False
    if url.strip() in ('', '미확인'):
        note.append('문의 URL 미확인 → 원본 근거 URL 사용'); url = url_alt
    m = moq.strip().replace(',', '')
    require(m == '' or m.isdigit(), (name, moq))
    if date_note: note.append(date_note)
    # 2026-12-18: 설계상 두 칸이 NOT NULL이라 false로 두되, 사업자번호를 몰라 대조 못 한 업체는
    #   moq_condition 앞에 표시 → 화면에서 '미등록'이 아니라 '미확인'으로 보여 줄 것
    # 2026-12-18: 팀 내부 발송 메모('운영 주소 확인 전 발송 보류')는 화면용 조건 칸에서 빼고 검수 칸에만 남김
    memo = re.findall(r'[^,·]*발송 보류[^,·]*', cond)
    if memo:
        cond = re.sub(r',?\s*[^,·]*?발송 보류', '', cond).strip(' ,·'); note.append('내부 메모(화면 칸에서 뺌): ' + ' / '.join(x.strip() for x in memo))
    # 2026-12-20: 수집 메모('검색 요약 기준(페이지 열람 실패, 미확인)')는 화면용 문구로 바꾸고 원문은 검수 칸에
    if '열람 실패' in cond:
        note.append(f'수집 메모(화면 문구로 바꿈): {cond.strip()}'); cond = 'MOQ 미확인(검색 결과 요약 값 · 공식 페이지에서 확인 필요)'
    unk = '' if biz else '[제조업 등록·CGMP 미확인: 사업자번호 없어 식약처 명단 대조 못 함 · false는 모름] '
    rows.append({'name': name.strip(), 'biz_no': biz, 'mfds_registered': str(reg).lower(), 'cgmp': str(cg).lower(),
                 'public_moq': m, 'moq_condition': (unk + cond.strip()).strip(), 'formulations': form.strip(),
                 'official_inquiry_url': url.strip(), 'checked_at': checked})
    review.append({'업체': name, '원본 파일': origin, '사업자번호': biz, '번호 출처': how or '미확인', '제조업 등록': reg, 'CGMP': cg,
                   '공개 MOQ': m or '확인 필요', '확인 사항': ' · '.join(note)})

for r in A:
    cond = ' · '.join(x.strip() for x in (r['조건'], r['일정']) if x.strip() and x.strip() != '문의 필요') or r['조건'].strip()
    if r['일정'].strip() == '문의 필요': cond = (cond + ' · 일정 문의 필요') if cond else '일정 문의 필요'
    vd = V_DATE.get(r['업체'].strip())
    if vd: V_USED.add(r['업체'].strip())
    build(r['업체'], '', r['공개시작수량'], cond, '', r['문의URL'], r['근거URL'], vd or a_date, 'manufacturers.csv',
          f'확인일 vendors.csv {vd}' if vd else f'확인일 원본 없음 → 원본 파일 저장일 {a_date}(확인 필요)')
require(V_USED == set(V_DATE), ('vendors.csv 업체 중 기존 17곳 원본에 없는 이름', set(V_DATE) - V_USED))
for r in B:
    build(r['업체명'], r['사업자번호'], r['공개MOQ'], r['MOQ조건'], r['가능제형'], r['문의경로'], r['MOQ근거URL'],
          r['확인일'], 'small_batch_candidates_new22.csv', '')

# 2026-12-23 이슈 #40: 확인 결과 적용(파일이 없으면 멈춤 — 확인 전 39곳으로 되돌아가지 않게)
CONFIRM = os.path.join(RAW, 'manufacturers_확인결과.csv')
require(os.path.exists(CONFIRM), f'제조사 확인 결과 파일이 없습니다: {CONFIRM}')
rows, review, others = apply_confirmation(rows, review, rd(CONFIRM), L_ind, G_biz)
# 2026-12-23 이슈 #81: 새로 찾은 제조사 추가(파일이 없으면 멈춤)
ADDED = os.path.join(RAW, 'manufacturers_추가확인.csv')
require(os.path.exists(ADDED), f'추가 제조사 파일이 없습니다: {ADDED}')
additions = rd(ADDED)
rows, review = add_confirmed(rows, review, additions, os.path.basename(ADDED), L_ind, G_biz)
# 2026-12-24: 에센스·앰플을 만드는 곳은 세럼도 만드는 곳으로 표시(PR #82 검토)
for r in rows:
    r['formulations'] = add_serum(r['formulations'])

# 설계 제약 검사
bs = [r['biz_no'] for r in rows if r['biz_no']]
require(len(bs) == len(set(bs)), '사업자번호 중복')
for r in rows:
    require(r['name'] and r['official_inquiry_url'].startswith('http')); check_len('manufacturers', r)
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['checked_at']))
    require('@' not in ''.join(r.values()), '이메일 들어감')

write(os.path.join(OUT, 'manufacturers.csv'), rows, table_cols('manufacturers'))
write(os.path.join(LOG, 'manufacturers_검수.csv'), review, list(review[0]), bom=True)
write(os.path.join(LOG, 'manufacturers_제조사아님·확인필요.csv'), others, ['업체', '원본 파일', '사업자번호', '이유', '확인일'], bom=True)

n_biz = collections.Counter(x['번호 출처'] for x in review)
update_record('manufacturers', {
    '테이블': 'manufacturers',
    '원본 파일': '원본데이터/제조사/manufacturers.csv · small_batch_candidates_new22.csv · manufacturers_확인결과.csv'
                 ' · manufacturers_추가확인.csv · mfds_cosmetic_business_list.csv(대조)'
                 ' · mfds_cgmp_certified_sites.csv(대조)',
    '원본 행 수': f'{len(A)}+{len(B)}+{len(additions)} (대조 명단 {len(L)}·{len(G)})',
    '결과 행 수': str(len(rows)),
    '제외 행 수와 사유': f'0 · 제조사로 확인되지 않은 {len(others)}곳은 vendor_type으로 구분 · 이메일·전화 열 제외',
    '매칭률': f"사업자번호 {len(bs)}/{len(rows)} · 제조업 등록 {sum(r['mfds_registered']=='true' for r in rows)} · CGMP {sum(r['cgmp']=='true' for r in rows)}",
    '결측(미확인) 수': f"사업자번호 {n_biz['미확인']} · MOQ {sum(not r['public_moq'] for r in rows)} · 제형 {sum(not r['formulations'] for r in rows)}",
    '사람 검수 필요 수': f"{sum(1 for x in review if x['확인 사항'])} (manufacturers_검수.csv)",
    '처리 일시': today,
})
print(f'manufacturers.csv {len(rows)}행 · 구분 {dict(collections.Counter(r["vendor_type"] for r in rows))} · 사업자번호 {len(bs)} {dict(n_biz)} · 제조업 등록 {sum(r["mfds_registered"]=="true" for r in rows)} · CGMP {sum(r["cgmp"]=="true" for r in rows)} · MOQ 빈칸 {sum(not r["public_moq"] for r in rows)}')
