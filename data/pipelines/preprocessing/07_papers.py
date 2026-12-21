# papers.csv 생성 · 기준: 설계 문서 2.4·3.1 papers, 인계 문서 5.6, 수집 데이터 보고서 5장 (중복: PMCID, 없으면 DOI)
# 원천: 원본데이터/논문/ epmc_papers.csv (443) · combo_papers_pmc.csv (1,100) · epmc_exfoliation_papers.csv (16)
#       · pmc_ingredient_supplement_caffeine_cholesterol.csv (20) + 본문 fulltext_xml/ (377)
# 라이선스: CC BY·CC0만. 본문 XML이 있으면 XML의 라이선스 표기로 다시 확인(NC·ND 등이면 제외 — 가장 엄격한 값)
# has_fulltext: fulltext_xml/{PMCID}.xml 파일이 있는지로 채움
import csv, collections, html, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import RAW, OUT, LOG, today, rd, write, update_record, check_len, table_cols, YEARS, in_years, require

P = os.path.join(RAW, '논문')
csv.field_size_limit(10**9)
FILES = ['epmc_papers.csv', 'combo_papers_pmc.csv', 'epmc_exfoliation_papers.csv', 'pmc_ingredient_supplement_caffeine_cholesterol.csv']

# 2026-12-21: 글자 꾸밈 태그(<i>·<sup>·<sub> 등)는 공백 없이 떼고('CO<sub>2</sub>' → 'CO2', 전에는 'CO 2'),
#   이스케이프된 태그('&lt;i&gt;Centella&lt;/i&gt;')는 이스케이프를 푼 뒤 한 번 더 뗌(전에는 '<i>' 글자가 제목에 남음).
#   그 밖의 태그는 전처럼 이스케이프 풀기 전에만 공백으로 — 'p < 0.05' 같은 본문 부등호는 건드리지 않음
INLINE_TAG = re.compile(r'</?(?:i|b|em|strong|u|sc|sub|sup)>', re.I)
def clean(s):
    s = INLINE_TAG.sub('', s or '')
    s = INLINE_TAG.sub('', html.unescape(re.sub(r'<[^>]+>', ' ', s)))
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', s)
    return re.sub(r'[\s\u00a0\u202f\u2007\u200b]+', ' ', s).strip()

from _matching import lic_norm   # 라이선스 표기 → 'CC BY'·'CC0'·'NC/ND/SA'·'' (tests/에서 테스트)

XML_DIR = os.path.join(P, 'fulltext_xml')
xml_ids = {f[:-4] for f in os.listdir(XML_DIR) if f.endswith('.xml')}
def xml_license(pmcid):
    with open(os.path.join(XML_DIR, pmcid + '.xml'), encoding='utf-8', errors='ignore') as f:
        t = f.read()
    m = re.search(r'<permissions>(.*?)</permissions>', t, re.S)
    block = m.group(1) if m else ''
    hrefs = ' '.join(re.findall(r'(?:xlink:)?href="([^"]*creativecommons[^"]*)"', block))
    return lic_norm(hrefs + ' ' + clean(block)), (hrefs or clean(block))[:200]

# 2026-12-21 (처음부터 독립 검토): 주제 밖 논문 — 제목·초록에 피부·화장품 낱말이 하나도 없는 57편과 표본 검토 30편을
#   사람이 읽고, 피부·화장품 쓰임과 관계없는 것만 넣음. 원료 생산·추출·합성(스쿠알란 합성, 센텔라 재배, 티트리 추출,
#   비사보롤 효모 생산 등)과 국소 사용 사례(시어버터 배꼽, 손 소독 젤)는 성분 근거로 남김
OFF_TOPIC = {
    'PMC13763435': '심혈관 질환 바이오마커', 'PMC13704042': '신경 보호', 'PMC13528425': '콜린에스터레이스 억제(신경)',
    'PMC13427629': '혈당', 'PMC13799999': '글리세롤 키네이스 결핍 증례', 'PMC13819551': '치아 법랑질',
    'PMC13861122': '폴리프로필렌 가공', 'PMC13244473': '키랄 공융 용매', 'PMC12732068': '구강 점막염',
    'PMC13473388': '대사·후성유전', 'PMC13167548': '결핵', 'PMC12735812': '궤양성 대장염 영양',
    'PMC12526963': '치아 조직 재생', 'PMC13610561': '비만 대사', 'PMC11914097': '장내 세균',
    'PMC12844721': '식이 섭취', 'PMC13304867': '항암', 'PMC12906651': '유방염(젖소) 모델',
    'PMC10254893': '식품 향', 'PMC13664355': '생약 중금속(식품)', 'PMC13257198': '쌀겨 발효(식품)',
    'PMC13743523': '쌀겨 식이섬유(식품)', 'PMC13859794': '종양 광역학 치료', 'PMC13658529': '골관절염',
    'PMC13689574': '결핵균 대사', 'PMC13853509': '폐암·유방암', 'PMC13414555': '의약품 분석법',
    'PMC13738163': '전기화학 촉매', 'PMC11743644': '신경 재생', 'PMC13494231': '모유 비타민',
    'PMC10668005': '간암', 'PMC13702678': '3D 바이오프린팅', 'PMC13744564': '과산화수소 센서',
    'PMC10819972': '채소 대사체(식품)', 'PMC13800576': '망막 질환', 'PMC12795025': '요로상피암 항암 치료',
    'PMC10273630': '두꺼비 독샘 단백질'}
OFF_TOPIC_USED = set()

# ── 1. 읽기·합치기 (PMCID 기준, 없으면 DOI) ──
raw_n, merged, excluded, review = 0, collections.OrderedDict(), [], []
raw_by_file = {}   # 파일별 원본 행 수(8장 기록용 — 다시 읽지 않게)
for fn in FILES:
    raw_rows = rd(os.path.join(P, fn))
    raw_by_file[fn] = len(raw_rows)
    for r in raw_rows:
        raw_n += 1
        pid = clean(r['pmcid']).upper(); doi = clean(r['doi']).lower()
        key = pid or ('DOI:' + doi if doi else '')
        if not key: excluded.append({'파일': fn, 'pmcid': '', 'doi': '', '사유': 'PMCID·DOI 둘 다 없음'}); continue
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
    if not pid: why.append('PMCID 없음(설계 paper_id = PMCID)')
    title, authors = clean(r['title']), clean(r['authors'])
    if not title or not authors: why.append('제목·저자 없음')
    # 2026-12-20: 철회 논문은 근거·학습에서 뺌 (제목 'RETRACTED ARTICLE'·'Retracted:'·'Retraction' 표시)
    if re.match(r'\s*(RETRACTED\b|Retraction\b|Retracted\b)', title, re.I): why.append('철회 논문(제목에 RETRACTED 표시)')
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
    url = clean(r['url']) or (f'https://pmc.ncbi.nlm.nih.gov/articles/{pid}/' if pid else '')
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
require(len({r['paper_id'] for r in rows}) == len(rows))
for r in rows:
    check_len('papers', r)
    require(r['license'] in ('CC BY', 'CC0') and in_years(r['year']))
orphan_xml = sorted(xml_ids - {r['paper_id'] for r in rows})

COLS = table_cols('papers')
rows.sort(key=lambda r: r['paper_id'])
write(os.path.join(OUT, 'papers.csv'), rows, COLS)
write(os.path.join(LOG, 'papers_제외목록.csv'), excluded, ['파일', 'pmcid', 'doi', '사유'], bom=True)
write(os.path.join(LOG, 'papers_검수_중복값다름.csv'), review, ['pmcid', '열', '먼저 읽은 값', '나중 값'], bom=True)

# ── 4. 8장 기록 ──
dup = raw_n - len(merged) - sum(1 for e in excluded if e['사유'].startswith('PMCID·DOI'))
update_record('papers', {
    '테이블': 'papers',
    '원본 파일': '원본데이터/논문/ ' + ' · '.join(FILES) + ' + fulltext_xml/',
    '원본 행 수': f"{raw_n} (" + ' · '.join(f"{f.split('.')[0]} {raw_by_file[f]}" for f in FILES) + f") · 본문 XML {len(xml_ids)}",
    '결과 행 수': f"{len(rows)} (본문 있음 {sum(r['has_fulltext']=='true' for r in rows)} · 초록만 {sum(r['has_fulltext']=='false' for r in rows)})",
    '제외 행 수와 사유': f"PMCID 중복 합침 {dup} · 제외 {len(excluded)}" + (' (' + '; '.join(f'{k} {v}' for k, v in collections.Counter(e['사유'].split('(')[0] for e in excluded).items()) + ')' if excluded else ''),
    '매칭률': f"본문 XML ↔ 논문 목록 {len(xml_ids) - len(orphan_xml)}/{len(xml_ids)} · XML 라이선스 재확인 {sum(r['has_fulltext']=='true' for r in rows)}편 CC BY·CC0",
    '결측(미확인) 수': f"DOI 없음 {sum(not r['doi'] for r in rows)}",
    '사람 검수 필요 수': f'중복 PMCID 값 다름 {len(review)}',
    '처리 일시': today,
})
print(f"papers.csv {len(rows)}행 (원본 {raw_n}) · 중복 합침 {dup} · 제외 {len(excluded)} · 본문 있음 {sum(r['has_fulltext']=='true' for r in rows)} · 목록 밖 XML {len(orphan_xml)} · 값 다름 {len(review)}")
print('라이선스', collections.Counter(r['license'] for r in rows), '연도', sorted(collections.Counter(r['year'] for r in rows).items()))
print('제외 사유', collections.Counter(e['사유'][:40] for e in excluded))
