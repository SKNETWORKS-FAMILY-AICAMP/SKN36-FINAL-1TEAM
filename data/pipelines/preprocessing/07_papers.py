# papers.csv 생성 · 기준: 설계 문서 2.4·3.1 papers, 인계 문서 5.6, 수집 데이터 보고서 5장 (중복: PMCID, 없으면 PMID·DOI)
# 원천: 원본데이터/논문/ epmc_papers.csv (443) · combo_papers_pmc.csv (1,100) · epmc_exfoliation_papers.csv (16)
#       · pmc_ingredient_supplement_caffeine_cholesterol.csv (20) + 본문 fulltext_xml/ (377)
#       · 조합논문_추가_2026-12-23/ combo_papers_added.csv (23) · ingredient_papers_added.csv (8) + 본문 fulltext_xml/ (7) — 이슈 #49
# paper_id: PMCID. PMC에 없는 논문(CC BY지만 본문이 출판사에만 있음)은 'PMID' + PMID 번호 (이슈 #49, _matching.paper_id)
# 라이선스: CC BY·CC0만. 본문 XML이 있으면 XML의 라이선스 표기로 다시 확인(NC·ND 등이면 제외 — 가장 엄격한 값)
# 전체수집_2026-12-24: 추가 논문 목록 정리파일_추가분/papers_추가분.csv와, 새로 받은 본문 본문/{PMCID}.xml(전부터 있던 논문의 본문도 있음)
# has_fulltext: 본문 XML 파일이 있는지로 채움(폴더는 XML_DIRS) · 팀_추가/{PMCID}.xml(팀이 넣은 본문 XML)은 메타데이터를 읽어 추가(has_fulltext=true)
import csv, collections, html, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import RAW, OUT, LOG, today, rd, write, update_record, check_len, table_cols, YEARS, in_years, require

P = os.path.join(RAW, '논문')
csv.field_size_limit(10**9)
FILES = ['epmc_papers.csv', 'combo_papers_pmc.csv', 'epmc_exfoliation_papers.csv', 'pmc_ingredient_supplement_caffeine_cholesterol.csv']
ADDED = '조합논문_추가_2026-12-23'   # 이슈 #49: 성분 조합·근거가 적은 성분 논문. 목록 CSV와 본문 XML이 이 폴더 안에 같이 있음
COLLECTED = '전체수집_2026-12-24'
FILES += [f'{ADDED}/combo_papers_added.csv', f'{ADDED}/ingredient_papers_added.csv']   # 기존 파일 뒤에 둠(겹치면 먼저 읽은 값 유지)
FILES += [f'{COLLECTED}/정리파일_추가분/papers_추가분.csv']   # 열이 papers.csv와 같음: 논문 번호가 paper_id 한 칸에 있음

# 2026-12-21: 글자 꾸밈 태그(<i>·<sup>·<sub> 등)는 공백 없이 떼고('CO<sub>2</sub>' → 'CO2', 전에는 'CO 2'),
#   이스케이프된 태그('&lt;i&gt;Centella&lt;/i&gt;')는 이스케이프를 푼 뒤 한 번 더 뗌(전에는 '<i>' 글자가 제목에 남음).
#   그 밖의 태그는 전처럼 이스케이프 풀기 전에만 공백으로 — 'p < 0.05' 같은 본문 부등호는 건드리지 않음
def clean(s):
    s = INLINE_TAG.sub('', s or '')
    s = INLINE_TAG.sub('', html.unescape(re.sub(r'<[^>]+>', ' ', s)))
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', s)
    return re.sub(r'[\s\u00a0\u202f\u2007\u200b]+', ' ', s).strip()

from _matching import INLINE_TAG, lic_norm, merge_key, paper_id   # 글자 꾸밈 태그(12와 같이 씀) · 라이선스 표기 → 'CC BY'·'CC0'·'NC/ND/SA'·'' · 논문 번호 (tests/에서 테스트)

# 본문 XML: 원래 폴더 + 추가 폴더. 같은 PMCID가 두 곳에 있으면 뒤의 폴더 것을 씀(원래 폴더가 마지막)
XML_DIRS = [os.path.join(P, COLLECTED, '본문'), os.path.join(P, ADDED, 'fulltext_xml'), os.path.join(P, 'fulltext_xml')]
XML_PATH = {f[:-4]: os.path.join(d, f) for d in XML_DIRS
            for f in os.listdir(d) if f.endswith('.xml')}
xml_ids = set(XML_PATH)
def xml_license(pmcid):
    with open(XML_PATH[pmcid], encoding='utf-8', errors='ignore') as f:
        t = f.read()
    m = re.search(r'<permissions>(.*?)</permissions>', t, re.S)
    block = m.group(1) if m else ''
    hrefs = ' '.join(re.findall(r'(?:xlink:)?href="([^"]*creativecommons[^"]*)"', block))
    return lic_norm(hrefs + ' ' + clean(block)), (hrefs or clean(block))[:200]

# 2026-12-21 (처음부터 독립 검토): 주제 밖 논문 목록 papers_off_topic.csv(이 폴더) — 1차로 피부·화장품 낱말이 없는 57편과 표본 30편,
#   2차로 남은 1,458편 전부를 제목·초록으로 분류하고 제외 후보를 사람이 다시 확인. 피부·화장품 쓰임과 관계없는 것만 넣음
#   (피부암·피부 부작용·경피 전달·색소 침착 기전(잇몸 색소 3편, 규칙 X11 근거 포함)·애매한 논문은 남김). 원료 생산·추출·합성(스쿠알란 합성, 센텔라 재배, 티트리 추출,
#   비사보롤 효모 생산 등)과 국소 사용 사례(시어버터 배꼽, 손 소독 젤)는 성분 근거로 남김
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'papers_off_topic.csv'), encoding='utf-8') as _f:
    OFF_TOPIC = {r['pmcid']: r['reason'] for r in csv.DictReader(_f)}
OFF_TOPIC_USED = set()
# 2026-12-21 (1d0a6ea 독립 검토): 제목에 철회 표시가 없는 철회 논문 — 원본 CSV의 pub_types는 수집 시점 값('research-article')이라 못 거름.
#   Europe PMC REST API pubTypeList 'Retracted Publication'·commentCorrection 'Retraction in'으로 확인(2026-12-21 조회)
#   원본을 다시 수집하면 Europe PMC pubType으로 다시 확인할 것(이 목록은 확인한 것만)
RETRACTED = {'PMC10571447': 'Retraction in: J Nanobiotechnology 2025;23:210, doi 10.1186/s12951-025-03296-z',
             'PMC12358819': 'Retraction in: J Cosmet Dermatol 2025;24(10):e70498, doi 10.1111/jocd.70498'}
RETRACTED_USED = set()

# ── 1. 읽기·합치기 (PMCID 기준, 없으면 PMID) ──
raw_n, merged, excluded, review = 0, collections.OrderedDict(), [], []
key_of = {}   # 이미 읽은 논문의 PMID·DOI → key. PMCID 없는 행이 PMCID 있는 행과 같은 논문이면 합치려고 씀
raw_by_file = {}   # 파일별 원본 행 수(8장 기록용 — 다시 읽지 않게)
for fn in FILES:
    raw_rows = rd(os.path.join(P, fn))
    raw_by_file[fn] = len(raw_rows)
    for r in raw_rows:
        raw_n += 1
        pid, pmid = r.get('paper_id') or paper_id(r['pmcid'], r['pmid']), clean(r.get('pmid', '')); doi = clean(r['doi']).lower()
        if not pid: excluded.append({'파일': fn, 'pmcid': '', 'doi': doi, '사유': 'PMCID·PMID 둘 다 없음'}); continue
        key = merge_key(pid, pmid, doi, key_of)
        if key in merged:   # 먼저 읽은 파일 값 유지, 다른 값은 검수 목록
            first = merged[key]
            for c in ('year', 'doi', 'title'):
                a, b = clean(first['row'][c]), clean(r[c])
                if a != b and re.sub(r'\W', '', a.lower()) != re.sub(r'\W', '', b.lower()):
                    review.append({'pmcid': pid, '열': c, '먼저 읽은 값': f"{first['file']}: {a[:150]}", '나중 값': f'{fn}: {b[:150]}'})
            first['files'].append(fn); continue
        merged[key] = {'row': r, 'file': fn, 'files': [fn], 'pid': pid}

# ── 2. 필터·열 변환 ──
rows = []
for key, m in merged.items():
    r, pid = m['row'], m['pid']
    why = []
    yr = clean(r['year'])
    if not re.fullmatch(r'\d{4}', yr) or not in_years(yr): why.append(f'연도 {YEARS[0]}~{YEARS[1]} 밖({yr})')
    lic = lic_norm(r['license'])
    has_xml = pid in xml_ids
    if has_xml:
        xl, xtxt = xml_license(pid)
        if xl == 'NC/ND/SA' or (xl and lic and xl != lic and 'NC/ND/SA' in (xl, lic)): why.append(f'본문 XML 라이선스가 CC BY·CC0 아님({xtxt[:80]})')
        elif not lic: lic = xl
    if lic not in ('CC BY', 'CC0'): why.append(f"라이선스 CC BY·CC0 아님({clean(r['license'])})")
    title, authors = clean(r['title']), clean(r['authors'])
    if not title or not authors: why.append('제목·저자 없음')
    # 2026-12-20: 철회 논문은 근거·학습에서 뺌 (제목 'RETRACTED ARTICLE'·'Retracted:'·'Retraction' 표시)
    if re.match(r'\s*(RETRACTED\b|Retraction\b|Retracted\b)', title, re.I) or re.search(r'retract', r.get('pub_types', ''), re.I):
        why.append('철회 논문(제목·pub_types에 철회 표시)')
    elif pid in RETRACTED: RETRACTED_USED.add(pid); why.append(f'철회 논문(Europe PMC pubType Retracted Publication · {RETRACTED[pid]})')
    # 2026-12-20: 정정 공고(Correction·Published Erratum)는 연구 논문이 아님 → 뺌 (원 논문은 별도 행)
    if re.search(r'\b(correction|erratum)\b', r.get('pub_types', ''), re.I) or re.match(r'\s*(Correction\b|Erratum\b)', title, re.I):
        why.append(f"정정 공고(pub_types: {clean(r.get('pub_types', '')) or '제목 Correction'})")
    # 2026-12-20: combo 표적 C047(Retinal = 레티날데하이드)은 검색어 'retinal'이 '망막의'와 겹쳐
    #   눈·망막 논문이 걸림. C047로만 걸리고 제목·초록에 retinaldehyde·RAL이 없는 논문은 화장품 성분 논문이 아님 → 뺌
    mt = [x for x in re.split(r'[;,|\s]+', r.get('matched_targets', '')) if x]
    if m['files'] == ['combo_papers_pmc.csv'] and mt == ['C047'] and not re.search(r'retinaldehyde|\bRAL\b', title + ' ' + clean(r.get('abstract', '')), re.I):
        why.append('표적 C047(레티날)이 망막(retinal) 단어로만 걸린 논문')
    # 2026-12-21 (처음부터 독립 검토): 검색어가 성분 이름으로만 걸린 피부·화장품 밖 논문(사람이 제목·초록 확인) → 뺌
    if pid in OFF_TOPIC: OFF_TOPIC_USED.add(pid); why.append(f'주제 밖 논문({OFF_TOPIC[pid]})')
    url = clean(r['url']) or (f'https://pmc.ncbi.nlm.nih.gov/articles/{pid}/' if pid.startswith('PMC') else f"https://doi.org/{clean(r['doi'])}" if pid.startswith('DOI') else f'https://europepmc.org/article/MED/{pid[4:]}')
    if why:
        excluded.append({'파일': ' · '.join(m['files']), 'pmcid': pid, 'doi': clean(r['doi']), '사유': ' · '.join(why)}); continue
    rows.append({'paper_id': pid, 'title': title, 'year': yr, 'doi': clean(r['doi']), 'authors': authors, 'license': lic,
                 'has_fulltext': 'true' if has_xml else 'false', 'url': url})

# 2026-12-18: 같은 연구의 프리프린트와 게재본이 둘 다 있으면 게재본만 남김(근거 수·학습 이중 계산 방지)
#   판정: 프리프린트 DOI(Research Square·bioRxiv·medRxiv·SSRN·Preprints)이고, 같은 해·제목(대소문자·기호 무시)인 다른 논문이 있을 때
PREPRINT = re.compile(r'^10\.(21203/rs\.|1101/|2139/ssrn|20944/preprints)', re.I)
tkey = lambda t: re.sub(r'[^0-9a-z]', '', t.lower())
pub = {(tkey(r['title']), r['year']): r for r in rows if not PREPRINT.match(r['doi'])}
keep = []
for r in rows:
    twin = pub.get((tkey(r['title']), r['year'])) if PREPRINT.match(r['doi']) else None
    if twin and twin is not r:
        excluded.append({'파일': '', 'pmcid': r['paper_id'], 'doi': r['doi'], '사유': f"프리프린트 — 같은 연구의 게재본 {twin['paper_id']}({twin['doi']})만 남김"}); continue
    keep.append(r)
rows = keep

# ── 3. 설계 제약 검사 ──
require(OFF_TOPIC_USED == set(OFF_TOPIC), ('주제 밖 논문 목록 중 원본에서 안 찾아진 PMCID', set(OFF_TOPIC) - OFF_TOPIC_USED))
require(RETRACTED_USED == set(RETRACTED), ('철회 논문 목록 중 원본에서 안 찾아진 PMCID', set(RETRACTED) - RETRACTED_USED))
# 2026-12-21 (1d0a6ea 독립 검토 → 사용자 결정 "넣어 줘"): 원본데이터/논문/팀_추가/{PMCID}.xml(팀이 직접 넣은 본문 XML, 원본 목록 CSV에 없음)을
#   XML 메타데이터(제목·연도·DOI·저자·라이선스)로 papers에 추가. 같은 기준(CC BY·CC0, 2023~2026, 철회·주제 밖 아님)을 적용
#   본문 XML은 fulltext_xml/이 아니라 팀_추가/에 있음(has_fulltext=true — 본문을 쓰는 쪽은 두 폴더를 모두 볼 것)
TEAM_DIR = os.path.join(P, '팀_추가')
n_team = 0
def _x(t, rx):
    m = re.search(rx, t, re.S)
    return clean(m.group(1)) if m else ''
if os.path.isdir(TEAM_DIR):
    have = {r['paper_id'] for r in rows}
    for fn in sorted(f for f in os.listdir(TEAM_DIR) if re.fullmatch(r'PMC\d+\.xml', f)):
        with open(os.path.join(TEAM_DIR, fn), encoding='utf-8', errors='ignore') as f:
            t = f.read()
        pid = _x(t, r'<article-id pub-id-type="pmcid">([^<]+)</article-id>') or fn[:-4]
        require(pid == fn[:-4], ('팀_추가 파일 이름과 XML PMCID가 다름', fn, pid))
        meta = t.split('<body', 1)[0]   # 참고문헌의 제목·저자가 섞이지 않게 본문 앞(front)만
        title = _x(meta, r'<article-title[^>]*>(.*?)</article-title>')
        yr = _x(meta, r'<pub-date[^>]*>.*?<year>(\d{4})</year>')
        doi = _x(meta, r'<article-id pub-id-type="doi">([^<]+)</article-id>')
        grp = re.search(r'<contrib-group[^>]*>(.*?)</contrib-group>', meta, re.S)
        names = re.findall(r'<contrib contrib-type="author"[^>]*>.*?<surname>(.*?)</surname>(?:\s*<given-names[^>]*>(.*?)</given-names>)?', grp.group(1), re.S) if grp else []
        if not names and grp:
            names = re.findall(r'<surname>(.*?)</surname>(?:\s*<given-names[^>]*>(.*?)</given-names>)?', grp.group(1), re.S)
        authors = ', '.join(clean(sn) + (' ' + ''.join(w[0] for w in re.split(r'[\s\-]+', clean(gn)) if w) if gn else '') for sn, gn in names)
        lb = re.search(r'<permissions>(.*?)</permissions>', t, re.S)
        lic = lic_norm(' '.join(re.findall(r'href="([^"]*creativecommons[^"]*)"', lb.group(1))) + ' ' + clean(lb.group(1))) if lb else ''
        why = []
        if pid in have: why.append('원본 목록에 이미 있음')
        if lic not in ('CC BY', 'CC0'): why.append(f'라이선스 CC BY·CC0 아님({lic or "표기 없음"})')
        if not in_years(yr): why.append(f'기간 밖({yr})')
        if not title or not authors: why.append('제목·저자 없음')
        if pid in OFF_TOPIC or pid in RETRACTED: why.append('주제 밖·철회 목록')
        if why:
            excluded.append({'파일': '팀_추가/' + fn, 'pmcid': pid, 'doi': doi, '사유': ' · '.join(why)}); continue
        rows.append({'paper_id': pid, 'title': title, 'year': yr, 'doi': doi, 'authors': authors, 'license': lic,
                     'has_fulltext': 'true', 'url': f'https://pmc.ncbi.nlm.nih.gov/articles/{pid}/'}); n_team += 1
        print('팀_추가 논문 추가', pid, yr, lic, doi, title[:60], '|', authors[:80])
require(len({r['paper_id'] for r in rows}) == len(rows))
# 이슈 #49: 같은 논문이 PMCID 행과 PMID 행으로 두 번 들어가면 근거 논문 수가 부풀려짐 → DOI로 한 번 더 확인
_doi = collections.Counter(r['doi'].lower() for r in rows if r['doi'])
require(not [d for d, n in _doi.items() if n > 1], ('같은 DOI가 두 번 들어감', [d for d, n in _doi.items() if n > 1]))
for r in rows:
    check_len('papers', r)
    require(r['license'] in ('CC BY', 'CC0') and in_years(r['year']))
orphan_xml = sorted(xml_ids - {r['paper_id'] for r in rows})

COLS = table_cols('papers')
rows.sort(key=lambda r: r['paper_id'])
write(os.path.join(OUT, 'papers.csv'), rows, COLS)
write(os.path.join(LOG, 'papers_제외목록.csv'), excluded, ['파일', 'pmcid', 'doi', '사유'], bom=True)
write(os.path.join(LOG, 'papers_검수_중복값다름.csv'), review, ['pmcid', '열', '먼저 읽은 값', '나중 값'], bom=True)

# 이슈 #49: 수집할 때 적어 둔 주의 내용(필링 시술·병용 치료·흡수 시험 등). papers에는 넣을 열이 없어 기록으로 남김 —
#   근거 문장을 뽑거나 RAG에 넣을 때 이 논문들을 바르는 제품의 효능 근거로 바로 쓰지 않게 확인할 것
in_papers = {r['paper_id'] for r in rows}
caution = [{'paper_id': m['pid'], '주의': clean(m['row']['caution']), 'title': clean(m['row']['title'])}
           for m in merged.values() if m['pid'] in in_papers and clean(m['row'].get('caution', ''))]
write(os.path.join(LOG, 'papers_검수_주의.csv'), caution, ['paper_id', '주의', 'title'], bom=True)

# ── 4. 8장 기록 ──
dup = raw_n - len(merged) - sum(1 for e in excluded if e['사유'].startswith('PMCID·PMID'))
update_record('papers', {
    '테이블': 'papers',
    '원본 파일': '원본데이터/논문/ ' + ' · '.join(FILES) + ' + fulltext_xml/ + 팀_추가/',
    '원본 행 수': f"{raw_n} (" + ' · '.join(f"{os.path.basename(f).split('.')[0]} {raw_by_file[f]}" for f in FILES) + f") · 본문 XML {len(xml_ids)}",
    '결과 행 수': f"{len(rows)} (팀_추가 {n_team} · 본문 있음 {sum(r['has_fulltext']=='true' for r in rows)} · 초록만 {sum(r['has_fulltext']=='false' for r in rows)})",
    '제외 행 수와 사유': f"PMCID 중복 합침 {dup} · 제외 {len(excluded)}" + (' (' + '; '.join(f'{k} {v}' for k, v in collections.Counter(e['사유'].split('(')[0] for e in excluded).items()) + ')' if excluded else ''),
    '매칭률': f"본문 XML ↔ 논문 목록 {len(xml_ids) - len(orphan_xml)}/{len(xml_ids)} · XML 라이선스 재확인 {sum(r['has_fulltext']=='true' for r in rows)}편 CC BY·CC0",
    '결측(미확인) 수': f"DOI 없음 {sum(not r['doi'] for r in rows)}",
    '사람 검수 필요 수': f'중복 값 다름 {len(review)} · 주의 논문 {len(caution)}',
    '처리 일시': today,
})
print(f"papers.csv {len(rows)}행 (원본 {raw_n}) · 중복 합침 {dup} · 제외 {len(excluded)} · 본문 있음 {sum(r['has_fulltext']=='true' for r in rows)} · 목록 밖 XML {len(orphan_xml)} · 값 다름 {len(review)}")
print('라이선스', collections.Counter(r['license'] for r in rows), '연도', sorted(collections.Counter(r['year'] for r in rows).items()))
print('제외 사유', collections.Counter(e['사유'][:40] for e in excluded))
