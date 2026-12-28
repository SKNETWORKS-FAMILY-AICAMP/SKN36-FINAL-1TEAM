# 설계 명세(schema_spec.py) → ERD 이미지 · schema.sql · 설계 문서(docx, 팀 양식 그대로)
# 실행: python -X utf8 build_db_design.py <출력폴더> [양식.docx]
#   양식 없이 실행하면 ERD 그림 2장과 SQL 2개만 만든다: fitch_schema.sql(참조 표) → Django 회원 모델 → fitch_schema_service.sql(서비스 표) 순서로 실행. 설계 문서(docx)는 팀 양식 파일을 두 번째 인자로 줄 때만.
import copy, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schema_spec import EVIDENCE_LABELS, EVIDENCE_NUMBER_KINDS, EVIDENCE_RANKS, EVIDENCE_RELATIONS, SOURCE_VALUES, T, UNIQUES, RELATIONS, SERVICE, DJANGO, DOMAINS, SRC, LOAD, NEO4J_ONLY, NOT_LOADED, STORE

OUT = sys.argv[1]; TEMPLATE = sys.argv[2] if len(sys.argv) > 2 else None
os.makedirs(os.path.join(OUT, 'ERD'), exist_ok=True)
SPEC = {name: (ko, dom, note, cols) for name, ko, dom, note, cols in T}

# ───────────────────────── 1. ERD (matplotlib) ─────────────────────────
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
plt.rcParams['font.family'] = 'Malgun Gothic'
COLOR = {'A': '#E8EEF7', 'B': '#E6F4EA', 'C': '#F3E8F8', 'D': '#FBE3E6', 'ref': '#EEEEEE'}
LH, BW = 0.32, 2.4  # 줄 높이·상자 너비(inch) · 문서에 17cm로 줄여 넣어도 읽히게 크게

def key_lines(name):
    out = []
    for c, typ, pk, fk, nn, desc in SPEC[name][3]:
        if pk or fk:
            out.append(('PK ' if pk else '') + ('FK ' if fk else '') + c)
    rest = sum(1 for c in SPEC[name][3] if not (c[2] or c[3]))
    if rest: out.append(f'… 외 {rest}개 컬럼')
    return out

def draw(fname, title, layout, ref=()):
    # layout: {table: (col, row)} · ref: 다른 그림의 테이블(회색, 이름만)
    box = {}
    for name, (cx, ry) in layout.items():
        lines = [] if name in ref else key_lines(name)
        h = LH * (len(lines) + (1.4 if name in ref else 2.4))
        x, y = cx * 2.65, -ry * 2.7
        box[name] = (x, y, BW, h)
    xs = [b[0] for b in box.values()]
    W = max(xs) + BW + 0.4; H = -min(y - h for (x, y, w, h) in box.values()) + 0.9
    fig = plt.figure(figsize=(W, H)); ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(-0.2, W - 0.2); ax.set_ylim(-H + 0.4, 0.5); ax.axis('off')
    ax.text(-0.1, 0.32, title, fontsize=19, fontweight='bold', va='center')
    # 관계선
    def anchor(b, tx, ty):
        x, y, w, h = b; cx, cy = x + w / 2, y - h / 2
        if abs(tx - cx) > w / 2 + 0.25: return (x + w if tx > cx else x, cy)
        return (cx, y - h if ty < cy else y)
    for name in layout:
        if name in ref: continue
        for c in SPEC[name][3]:
            if not c[3]: continue
            parent = c[3].split('.')[0]
            if parent not in box or parent == name: continue
            pb, cb = box[parent], box[name]
            p = anchor(pb, cb[0] + cb[2] / 2, cb[1] - cb[3] / 2); q = anchor(cb, pb[0] + pb[2] / 2, pb[1] - pb[3] / 2)
            ax.plot([p[0], q[0]], [p[1], q[1]], color='#7A869A', lw=1.3, ls='--' if not c[4] else '-', zorder=1)
            ax.plot(*q, marker='o', ms=7, color='#44546A', zorder=3)   # N 쪽
            ax.plot(*p, marker='|', ms=11, color='#44546A', zorder=3)     # 1 쪽
    for name, (x, y, w, h) in box.items():
        dom = 'ref' if name in ref else SPEC[name][1]
        ax.add_patch(FancyBboxPatch((x, y - h), w, h, boxstyle='round,pad=0.02', fc=COLOR[dom], ec='#44546A', lw=1.2, zorder=2))
        ax.add_patch(FancyBboxPatch((x, y - LH * 1.25), w, LH * 1.25, boxstyle='round,pad=0.02', fc='#44546A' if name not in ref else '#9AA3AF', ec='#44546A', lw=1.2, zorder=2))
        ax.text(x + 0.1, y - LH * 0.62, name, color='white', fontsize=13.5, fontweight='bold', va='center', zorder=4)
        body = [] if name in ref else ['(' + SPEC[name][0] + ')'] + key_lines(name)
        if name in ref: ax.text(x + w - 0.1, y - LH * 0.62, SPEC[name][0], color='white', fontsize=11, va='center', ha='right', zorder=4)
        for i, line in enumerate(body):
            ax.text(x + 0.1, y - LH * (1.85 + i), line, fontsize=12 if i else 11, va='center', zorder=4, style='italic' if i == 0 else 'normal',
                    fontweight='bold' if line.startswith('PK') else 'normal', color='#555' if (i == 0 or line.startswith('…')) else '#222')
    ax.text(-0.1, -H + 0.55, '실선: 필수 관계   점선: 선택 관계(NULL 허용)   막대: 1 쪽   점: N 쪽   회색: 다른 그림의 테이블', fontsize=12, color='#555')
    p = os.path.join(OUT, 'ERD', fname); fig.savefig(p, dpi=200); plt.close(fig); return p

ERD = [
    draw('ERD_1_참조데이터.png', 'ERD ① 참조 데이터 (기준·출처 / 성분·규제·근거 / 시장·제조)', {
        'sources': (0, 0), 'ingredients': (1, 0), 'evidence': (2, 0), 'papers': (3, 0),
        'regulations': (0, 1.9), 'product_type_ingredients': (1, 1.75), 'ingredient_co_use': (2, 1.75),
        'manufacturers': (0, 3.6), 'rules': (1, 3.4), 'countries': (2, 3.5), 'market_indicators': (3, 3.4), 'ingredient_aliases': (0, 5.0), 'market_entry_checks': (2, 5.0), 'ingredient_related': (1, 5.0), 'price_bands': (3, 5.0),
        'radar_status': (1, 6.4), 'radar_weekly': (2, 6.4), 'ingredient_market': (3, 6.4)}),   # 2026-12-18 새 표 2개 추가로 재배치
    draw('ERD_2_서비스.png', 'ERD ② 서비스 (계정·프로젝트·랩실·문서·AI 실행)', {
        'users': (0, 0), 'projects': (1.4, 0), 'project_versions': (2.8, 0), 'countries': (4.2, 0),
        'ai_runs': (0, 1.5), 'bench_items': (2.8, 1.25), 'ingredients': (4.2, 1.4), 'note_folders': (2.8, 2.4),
        'chat_messages': (0, 3.1), 'lab_notes': (1.4, 2.4), 'lab_ab_tests': (1.4, 4.1),
        'documents': (2.8, 3.6), 'saved_documents': (2.8, 4.9), 'manufacturer_matches': (4.2, 3.6), 'manufacturers': (4.2, 5.1)},
        ref={'countries', 'manufacturers', 'ingredients'}),
]

# ───────────────────────── 2. DDL ─────────────────────────
def in_list(values):
    """('가','나') 꼴의 SQL 목록"""
    return '(' + ','.join(f"'{v}'" for v in values) + ')'


CHECKS = {
    'sources': [f'CHECK ({column} IN {in_list(values)})' for column, values in SOURCE_VALUES.items()],
    'ingredient_aliases': ["CHECK (lang IN ('ko','en'))"],
    'regulations': ["CHECK (status IN ('prohibited','restricted','allowed_list'))"],
    'rules': ["CHECK (rule_type IN ('group','conflict','ph','formula','ad_expression'))", "CHECK (grade IN ('green','yellow','red'))",
              "CHECK (ph_min IS NULL OR ph_max IS NULL OR ph_min <= ph_max)",
              "CHECK (rule_type <> 'conflict' OR (target_a IS NOT NULL AND target_b IS NOT NULL))",
              "CHECK (rule_type <> 'ad_expression' OR (country_code IS NOT NULL AND target_a IS NOT NULL))"],
    'papers': ["CHECK (year BETWEEN 2023 AND 2026)", "CHECK (license IN ('CC BY','CC0'))"],
    'evidence': ["CHECK (evidence_type IN ('efficacy','concentration','combo','result','purity','number'))", "CHECK (ingredient_b IS NULL OR ingredient_id < ingredient_b)",
                 "CHECK (evidence_type <> 'efficacy' OR effect_code IS NOT NULL)", "CHECK (evidence_type <> 'concentration' OR conc_pct IS NOT NULL)",
                 "CHECK (evidence_type <> 'combo' OR (ingredient_b IS NOT NULL AND relation IS NOT NULL AND relation IN " + in_list(EVIDENCE_RELATIONS) + "))",
                 "CHECK (evidence_type NOT IN ('result','purity','number') OR conc_pct IS NULL)",
                 "CHECK (evidence_type <> 'number' OR (relation IS NOT NULL AND relation IN " + in_list(EVIDENCE_NUMBER_KINDS) + "))",
                 "CHECK (evidence_type <> 'efficacy' OR relation IS NULL OR relation IN " + in_list(EVIDENCE_LABELS) + ")",
                 "CHECK ((evidence_type = 'efficacy') = (evidence_rank IS NOT NULL))", f"CHECK (evidence_rank IN ({', '.join(map(str, EVIDENCE_RANKS))}))"],
    'manufacturers': ["CHECK (vendor_type IN ('제조사','중개·협업','제조업 아님','확인 필요'))"],
    'product_type_ingredients': ["CHECK (product_type IN ('toner','serum','cream','cleanser'))", "CHECK (share_pct BETWEEN 0 AND 100)", "CHECK (product_count >= 1 AND product_count <= type_product_total)"],
    'ingredient_co_use': ["CHECK (product_type IN ('toner','serum','cream','cleanser','skincare','other'))", "CHECK (ingredient_a < ingredient_b)", "CHECK (share_pct BETWEEN 0 AND 100)", "CHECK (product_count >= 1)"],
    'market_indicators': ["CHECK (metric IN ('export_value','export_weight','search_interest','need_interest','category_share','market_size','cleanser_export_usd','cleanser_export_ton','channel_share','top_seller_share'))",
                          "CHECK (metric <> 'search_interest' OR (unit = 'index' AND value BETWEEN 0 AND 100))", "CHECK (metric NOT IN ('category_share','channel_share','top_seller_share') OR (unit = '%' AND value BETWEEN 0 AND 100))",
                          "CHECK (model_version IS NULL OR metric = 'export_value')", "CHECK (horizon IS NULL OR horizon BETWEEN 1 AND 3)",
                          "CHECK ((model_version IS NULL) = (base_period IS NULL) AND (base_period IS NULL) = (horizon IS NULL))", "CHECK (lower_value IS NULL OR upper_value IS NULL OR lower_value <= upper_value)",
                          "CHECK ((model_version IS NULL) = (created_at IS NULL))"],
    'ingredient_related': ["CHECK (ingredient_id <> related_id)", "CHECK (relation IN ('염(같은 산)','유도체','같은 계열','같은 식물','들어 있는 성분','같은 물질의 다른 이름'))", "CHECK (review_status IN ('확인 전','확인함'))"],
    'market_entry_checks': ["CHECK (fee_amount IS NULL OR (fee_amount >= 0 AND currency IS NOT NULL))"],
    'ingredient_market': ["CHECK (product_count BETWEEN 1 AND product_total)", "CHECK (shop_count BETWEEN 1 AND product_count)", "CHECK (units_share_pct BETWEEN 0 AND 100)",
                          "CHECK (status IN ('사용 가능','참고(3~4개)','참고(한 상점 치우침)','자료 부족'))", "CHECK ((status = '자료 부족') = (units_share_pct IS NULL))"],
    'price_bands': ["CHECK (product_type IN ('serum','toner','cream','cleanser'))", "CHECK (status IN ('사용 가능','참고(상품 적음)','참고(상점 치우침)','자료 부족'))",
                    "CHECK (num_nulls(price_low, price_mid, price_high) = CASE WHEN status = '자료 부족' THEN 3 ELSE 0 END)",
                    "CHECK (price_low IS NULL OR (price_low > 0 AND price_low <= price_mid AND price_mid <= price_high))",
                    "CHECK (shop_count <= product_count AND top_shop_products <= product_count AND product_count >= 0)"],
    'radar_status': ["CHECK (product_type IN ('serum','toner','cream','cleanser'))", "CHECK (num_nulls(event_name, event_start_week, event_end_week) IN (0, 3))",
                     "CHECK (event_start_week IS NULL OR event_start_week <= event_end_week)", "CHECK (lead_time_days >= 0)"],
    'radar_weekly': ["CHECK (week >= 1)", "CHECK (forecast_sales >= 0 AND (sales IS NULL OR sales >= 0) AND (stock IS NULL OR stock >= 0))"],
    'lab_notes': ["CHECK (note_kind IN ('note','c_applied'))"],
    'lab_ab_tests': ["CHECK (note_a_id <> note_b_id)", "CHECK (eval_total_a >= 1 AND eval_total_b >= 1)", "CHECK (positive_a BETWEEN 0 AND eval_total_a AND positive_b BETWEEN 0 AND eval_total_b)"],
    'projects': ["CHECK (product_type IN ('serum','toner','cream','cleanser'))", "CHECK (bench_ph IS NULL OR bench_ph BETWEEN 0 AND 14)"],
    'project_versions': ["CHECK (target_qty IS NULL OR target_qty >= 1)", "CHECK (budget_10k_krw IS NULL OR budget_10k_krw > 0)"],
    'documents': ["CHECK (doc_type IN ('product','marketing'))"],
    'saved_documents': ["CHECK (status IN ('draft','final'))"],
    'bench_items': ["CHECK (conc_pct IS NULL OR conc_pct BETWEEN 0 AND 100)"],
    'manufacturer_matches': ["CHECK (moq_status IN ('충족','미충족','확인 필요'))"],
    'chat_messages': ["CHECK (channel IN ('lab','report'))", "CHECK (role IN ('user','assistant','summary'))"],
    'ai_runs': ["CHECK (status IN ('pending','running','success','failed'))"],
}
DEFAULTS = {'created_at': 'DEFAULT CURRENT_TIMESTAMP', 'is_core': 'DEFAULT FALSE',
            'current_version': 'DEFAULT 1', 'needs_review': 'DEFAULT FALSE', 'added_at': 'DEFAULT CURRENT_TIMESTAMP',
            'project_id@projects': 'DEFAULT gen_random_uuid()', 'note_id@lab_notes': 'DEFAULT gen_random_uuid()',
            'run_id@ai_runs': 'DEFAULT gen_random_uuid()', 'saved_id@saved_documents': 'DEFAULT gen_random_uuid()', 'note_kind': "DEFAULT 'note'",
            'created_at@market_indicators': ''}  # 예측 created_at은 ML이 만든 시각을 그대로 넣음(적재 시각으로 채우지 않음)
sql = ['-- FIT:CH 데이터베이스 스키마 (PostgreSQL 16) · schema_spec.py에서 자동 생성 · 성분 관계 그래프와 논문 조각·벡터는 Neo4j',
       '-- 원본데이터 기준 · 요구사항정의서 v1.9·기획서 v6 반영 · 참조 표만 만듦 (서비스 표는 fitch_schema_service.sql)',
       'CREATE EXTENSION IF NOT EXISTS pg_trgm;', '']
svc = ['-- FIT:CH 서비스 표 (PostgreSQL 16) · schema_spec.py에서 자동 생성 · 팀 ERD 2026-12-25 기준',
       '-- fitch_schema.sql과 Django 회원 모델(users)을 먼저 만든 뒤 실행. users는 여기서 만들지 않음',
       "DO $$ BEGIN IF to_regclass('users') IS NULL THEN RAISE EXCEPTION 'users 표가 없습니다. Django 회원 모델을 먼저 만드세요'; END IF; END $$;", '']
idx = []; svc_idx = []; alters = []; defined = set(DJANGO)
for name, ko, dom, note, cols in T:
    if name in DJANGO: continue
    defined.add(name)
    pks = [c[0] for c in cols if c[2]]
    lines = []
    for c, typ, pk, fk, nn, desc in cols:
        s = f'    {c} {typ}'
        if pk and len(pks) == 1: s += ' PRIMARY KEY'
        elif nn: s += ' NOT NULL'
        d = DEFAULTS[f'{c}@{name}'] if f'{c}@{name}' in DEFAULTS else DEFAULTS.get(c)  # '' = 이 테이블만 기본값 없음
        if d: s += ' ' + d
        if fk:
            pt, pc = fk.split('.')
            act = 'SET NULL' if not nn else ('CASCADE' if (name in SERVICE and pt in SERVICE) else 'RESTRICT')
            if name == 'lab_ab_tests' and c in ('note_a_id', 'note_b_id'): act = 'NO ACTION'  # A/B 원본 노트는 비교 기록이 있으면 단독 삭제 불가(원본 보존). 프로젝트·탈퇴 삭제는 같은 문장에서 함께 지워져 통과
            if (name, c) == ('ai_runs', 'user_id'): act = 'CASCADE'  # 게스트 때문에 NULL을 허용하지만 회원 탈퇴 시에는 함께 지움
            if pt in defined: s += f' REFERENCES {pt}({pc}) ON DELETE {act}'
            else: alters.append(f'ALTER TABLE {name} ADD FOREIGN KEY ({c}) REFERENCES {pt}({pc}) ON DELETE {act};')
            (svc_idx if name in SERVICE else idx).append(f'CREATE INDEX IF NOT EXISTS ix_{name}_{c} ON {name}({c});')
        lines.append(s)
    if len(pks) > 1: lines.append(f'    PRIMARY KEY ({", ".join(pks)})')
    for u_t, u_c, _ in UNIQUES:
        if u_t == name: lines.append(f'    UNIQUE {u_c if u_c.startswith("(") else "(" + u_c + ")"}')
    lines += ['    ' + c for c in CHECKS.get(name, [])]
    ld, raw, prep, req = SRC[name]
    (svc if name in SERVICE else sql).extend([f'-- {ko} · {LOAD[ld]} · 원본: {raw} · 요구사항: {req}', f'CREATE TABLE {name} (', ',\n'.join(lines), ');', ''])
svc += ['-- 뒤에 정의된 테이블을 참조하는 FK'] + alters + ['', '-- 인덱스'] + svc_idx + [
    'CREATE INDEX IF NOT EXISTS ix_ai_runs_user_day ON ai_runs(user_id, created_at);', '']
sql += ['-- 인덱스'] + idx + [
    'CREATE INDEX IF NOT EXISTS ix_market_country_metric ON market_indicators(country_code, metric, period);',
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_market_export ON market_indicators(country_code, metric, period, COALESCE(model_version, 'actual'), COALESCE(base_period, '-')) WHERE metric IN ('export_value','export_weight');  -- 국가·월·실적/모델 버전·기준월당 1행",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_market_extra ON market_indicators(country_code, metric, dimension, period) WHERE metric IN ('cleanser_export_usd','cleanser_export_ton','channel_share','top_seller_share');",
    'CREATE INDEX IF NOT EXISTS ix_ingredients_inci_trgm ON ingredients USING gin (inci_name gin_trgm_ops);',
    'CREATE INDEX IF NOT EXISTS ix_ingredients_ko_trgm ON ingredients USING gin (name_ko gin_trgm_ops);',
    'CREATE INDEX IF NOT EXISTS ix_ingredient_aliases_key ON ingredient_aliases(alias_key);',
    'CREATE INDEX IF NOT EXISTS ix_ingredient_aliases_trgm ON ingredient_aliases USING gin (alias gin_trgm_ops);',
    'CREATE INDEX IF NOT EXISTS ix_ingredients_effects ON ingredients USING gin (effect_codes);', '',
    '-- 화면용 뷰: 성분 × 국가 규제 매트릭스 (원본은 regulations 행 단위)',
    'CREATE OR REPLACE VIEW v_ingredient_country_status AS',
    'SELECT i.ingredient_id, i.inci_name, i.name_ko, c.country_code, COALESCE(string_agg(DISTINCT r.status, \',\'), \'not_listed\') AS statuses  -- 목록 없음 ≠ 허용',
    'FROM ingredients i CROSS JOIN countries c',
    'LEFT JOIN regulations r ON r.ingredient_id = i.ingredient_id AND r.jurisdiction_code = c.jurisdiction_code',
    'GROUP BY i.ingredient_id, i.inci_name, i.name_ko, c.country_code;', '',
    '-- 화면·Text-to-SQL용 뷰: 지표 종류별로 나눠 단위가 섞이지 않게 함',
    "CREATE OR REPLACE VIEW v_export_actual AS SELECT country_code, period AS ym, value AS export_usd_k, source_id FROM market_indicators WHERE metric = 'export_value' AND model_version IS NULL;  -- 실적만",
    "CREATE OR REPLACE VIEW v_export_forecast AS SELECT country_code, period AS ym, model_version, base_period, horizon, value AS forecast_usd_k, lower_value AS lower_usd_k, upper_value AS upper_usd_k, created_at, source_id FROM market_indicators WHERE metric = 'export_value' AND model_version IS NOT NULL;  -- 예측만",
    "CREATE OR REPLACE VIEW v_search_interest AS SELECT country_code, dimension AS product_type, keyword, period AS week, value AS interest, compare_group, source_id FROM market_indicators WHERE metric = 'search_interest';",
    "CREATE OR REPLACE VIEW v_need_interest AS SELECT country_code, dimension AS need, period, value AS interest, compare_group, source_id FROM market_indicators WHERE metric = 'need_interest';",
    "CREATE OR REPLACE VIEW v_category_share AS SELECT country_code, dimension AS category, period, value AS share_pct, compare_group, source_id FROM market_indicators WHERE metric = 'category_share';  -- compare_group: 상위10 카테고리 비중 / 스킨케어 상위50 제품 유형 비중 두 기준 구분(2026-12-18)",
    "CREATE OR REPLACE VIEW v_market_size AS SELECT country_code, dimension AS segment, period AS year, value, unit, source_id FROM market_indicators WHERE metric = 'market_size';",
    "CREATE OR REPLACE VIEW v_cleanser_export AS SELECT country_code, period AS ym, value AS export_usd_k, source_id FROM market_indicators WHERE metric = 'cleanser_export_usd';  -- HS 3401300000(피부세척용 전체), v_export_actual(HS 3304991000)과 더하지 않음",
    "CREATE OR REPLACE VIEW v_sales_channel AS SELECT country_code, metric, dimension AS segment, period, value AS share_pct, compare_group, source_id FROM market_indicators WHERE metric IN ('channel_share','top_seller_share');  -- TikTok Shop 안의 비중, 기간 확인 필요",
    '']
for fname, lines in (('fitch_schema.sql', sql), ('fitch_schema_service.sql', svc)):
    with open(os.path.join(OUT, fname), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
if TEMPLATE is None:
    print(f'ERD 2장·fitch_schema.sql·fitch_schema_service.sql → {OUT} (설계 문서 docx는 양식 파일을 두 번째 인자로)'); sys.exit(0)

# ───────────────────────── 3. 설계 문서 (양식 docx 채우기) ─────────────────────────
import docx
from docx.shared import Pt, RGBColor, Cm
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.enum.text import WD_BREAK, WD_ALIGN_PARAGRAPH

d = docx.Document(TEMPLATE)
BLACK = RGBColor(0, 0, 0)

def style_run(r, bold=None, size=None):
    r.font.color.rgb = BLACK
    if bold is not None: r.bold = bold
    if size: r.font.size = Pt(size)
    r.font.name = 'Malgun Gothic'; r._element.rPr.rFonts.set(qn('w:eastAsia'), 'Malgun Gothic')

def set_text(par, text, bold=None, size=None):
    runs = par.runs
    if runs:
        for r in runs[1:]: r._element.getparent().remove(r._element)
        r = runs[0]; r.text = text
    else:
        r = par.add_run(text)
    style_run(r, bold, size)

def set_cell(cell, text, bold=None, size=None):
    for p in cell.paragraphs[1:]: p._element.getparent().remove(p._element)
    set_text(cell.paragraphs[0], text, bold, size)

def set_vmerge(cell, val):
    tcPr = cell._tc.get_or_add_tcPr()
    for v in tcPr.findall(qn('w:vMerge')): tcPr.remove(v)
    if val:
        v = OxmlElement('w:vMerge'); v.set(qn('w:val'), val); tcPr.insert(0, v)

def refill(table, rows, proto_idx=1, merge_first=None):
    # 표의 머리글은 두고, proto 행을 복제해 rows로 채움. merge_first: 첫 열 세로 병합 그룹 [(라벨, 개수)]
    protos = [copy.deepcopy(r._tr) for r in table.rows]
    for r in list(table.rows)[1:]: table._tbl.remove(r._tr)
    labels = []
    if merge_first:
        # 세로 병합이 쪽을 넘으면 다음 쪽 칸이 빈칸으로 보여서, 쪽마다 따로 병합(그룹은 렌더링 결과로 계산해 넘김)
        for lab, n in merge_first: labels += [(lab, 'restart')] + [(lab, 'continue')] * (n - 1)
    for i, vals in enumerate(rows):
        tr = copy.deepcopy(protos[proto_idx]); table._tbl.append(tr)
        from docx.table import _Cell
        cells = [_Cell(tc, table) for tc in tr.findall(qn('w:tc'))]
        for j, v in enumerate(vals):
            set_cell(cells[j], v)
        if merge_first:
            lab, mv = labels[i]; set_cell(cells[0], lab if mv == 'restart' else '', bold=True); set_vmerge(cells[0], mv)
        else:
            set_vmerge(cells[0], None)

P = d.paragraphs
# 표지 (기획서 v3 기준)
for t_ in d.element.body.iter(qn('w:t')):
    if t_.text == 'SK 네트웍스 Family AI 00기 : _____팀': t_.text = 'SK 네트웍스 Family AI 36기 : 1팀'
set_cell(d.tables[1].rows[1].cells[1], '2026. 12. 18.')
set_cell(d.tables[1].rows[2].cells[1], 'https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN36-FINAL-1TEAM')
set_cell(d.tables[1].rows[3].cells[1], '강민지')
def para(text):
    return next(p for p in d.paragraphs if p.text.strip() == text)

# 1. 모델링 방법
TXT = {
    '모델링 방법 :': f'개념 → 논리 → 물리 순의 하향식 모델링. 수집한 원본데이터(CSV 121개 + Google Trends 시계열 26개 + 규제 원문·논문 본문 등 원문 파일)의 컬럼과 요구사항정의서 v1.5(화면 UI-01~43, AI 처리 F-01~16, 공용 도구 TL-01~12, 학습 T-01~08, 비기능 NFR)를 기준으로 주제 영역 4개(기준·출처, 성분·규제·근거, 시장·제조, 서비스)와 엔터티 {len(T)}개를 도출. 같은 성격의 표는 유형 열(rule_type·evidence_type·metric)로 합쳐 테이블 수를 줄임. 테이블마다 원본 위치·적재 방식·전처리·요구사항 ID를 2.4 표에 연결',
    '정규화 수준 :': '제3정규형(3NF) 기본. 성분×15개국 규제는 행 단위(regulations)로 저장하고 화면용은 뷰(v_ingredient_country_status, 목록 없음 ≠ 허용)로 제공. 테이블 수를 줄이려고 성분의 효능·그룹, 프로젝트의 피부 고민·목표 효능은 배열(TEXT[] + GIN 인덱스)로, 조합 검토 결과·실험 노트·문서 본문은 JSONB로 저장(의도적 비정규화). 실험대 성분은 농도를 함께 저장해야 해서 bench_items 테이블로 나눔',
    '도구 :': 'PostgreSQL 16 + pg_trgm(성분명 검색), Neo4j(성분 관계 그래프, 논문 조각 벡터 검색) · ERD: Python(matplotlib) 생성, DDL: fitch_schema.sql(참조)·fitch_schema_service.sql(서비스, users는 Django) · 적재: Python(pandas·psycopg) 스크립트',
}
for k, v in TXT.items():
    p = para(k); r = p.add_run(' ' + v); style_run(r, bold=False)
# 저장소 구성 줄 추가 ('도구 :' 복제)
p_tool = para('도구 :' + ' ' + TXT['도구 :']) if False else next(p for p in d.paragraphs if p.text.startswith('도구 :'))
new = copy.deepcopy(p_tool._p); p_tool._p.addnext(new)
from docx.text.paragraph import Paragraph
np_ = Paragraph(new, p_tool._parent)
for r in np_.runs[2:]: r._element.getparent().remove(r._element)
np_.runs[0].text = '저장소 구성'; np_.runs[1].text = ' :'
np_.add_run(' ')
_items = re.split(r' (?=[②③④⑤])', f'① PostgreSQL: 참조 데이터 {len(T) - len(SERVICE)}개 + 서비스 {len(SERVICE)}개 테이블 ② Neo4j 논문 조각(rag_chunks): 본문과 임베딩 벡터를 함께 두고 벡터 검색과 키워드 검색을 같이 써서 Hybrid Search. 성분·국가 조건도 한 쿼리에서 거름. 벡터 인덱스는 임베딩 모델(차원)이 정해지면 만듦. PostgreSQL에는 두지 않음 ③ Neo4j 성분 관계: ingredients·rules·regulations에서 만든 성분 관계 그래프(그룹·충돌·시너지·효능·국가별 규제). 이 관계는 PostgreSQL이 원본이고 Neo4j는 재생성 가능한 사본 ④ 파일 저장소: 원본데이터 폴더 그대로(규제 원문 PDF·논문 본문 XML 등, DB에는 file_path·URL만) ⑤ sLLM 학습 데이터셋(팀 작성)은 DB에 넣지 않고 파일로 버전 관리')
for _k, _it in enumerate(_items):
    r = np_.add_run(_it.strip()); style_run(r, bold=False)
    if _k < len(_items) - 1: r.add_break()   # ①~⑤를 한 줄씩

# RDB 표제에 벡터 저장소 표기
c = d.tables[2].rows[0].cells[0]; set_cell(c, '관계형 데이터베이스 (RDB; PostgreSQL) + 그래프DB (Neo4j, 벡터 검색 포함)', bold=True)

# 2.1 엔터티 목록
DOMKO = dict(DOMAINS)
rows = []
for name, ko, dom, note, cols in T:
    pks = [c for c in cols if c[2]]
    ptype = ' + '.join(c[0] for c in pks) if len(pks) > 1 else pks[0][1].split('(')[0]
    ptype = f'복합 PK ({ptype})' if len(pks) > 1 else f'{ptype} PK'
    _names = [c[0] + ('(FK)' if c[3] else '') for c in cols if not c[2]]
    _shown = []
    for _n in _names:   # 글자 수로 자르면 컬럼명이 중간에 잘려서, 컬럼 단위로 넣고 나머지는 '외 N개'
        if len(', '.join(_shown + [_n])) > 90: break
        _shown.append(_n)
    attrs = ', '.join(_shown) + (f' 외 {len(_names) - len(_shown)}개' if len(_shown) < len(_names) else '')
    rows.append(['', name, f'{ko} [{DOMKO[dom]}]', ptype, attrs])
for u_t, u_c, why in UNIQUES:
    rows.append(['', u_t, u_c, 'UNIQUE', why])
# 쪽별 병합 그룹: 환경변수 ENTITY_GROUPS='Primary Key:7,Primary Key:8,...' (make_doc.py가 렌더링 후 계산), 없으면 라벨별 한 덩어리
_eg = os.environ.get('ENTITY_GROUPS')
_groups = [(g.rsplit(':', 1)[0], int(g.rsplit(':', 1)[1])) for g in _eg.split(',')] if _eg else [('Primary Key', len(T)), ('Unique', len(UNIQUES))]
if sum(n for _, n in _groups) != len(rows):   # assert는 python -O에서 꺼지므로 직접 검사
    raise ValueError(('ENTITY_GROUPS 합계가 행 수와 다름', _groups, len(rows)))
refill(d.tables[3], rows, proto_idx=2, merge_first=_groups)

# 2.2 엔터티 관계
refill(d.tables[4], [list(r) for r in RELATIONS])

# 2.3 ERD: 페이지 나눔을 그림 뒤로 옮기고 그림 3장 삽입
p_erd = next(p for p in d.paragraphs if p.text.strip() == '2.3 ERD')
for br in p_erd._p.iter(qn('w:br')):
    if br.get(qn('w:type')) == 'page': br.getparent().remove(br); break
p_erd.paragraph_format.keep_with_next = True
anchor = p_erd._p
cap = [f'그림 1. 참조 데이터 {len(T) - len(SERVICE)}개 테이블', f'그림 2. 서비스 {len(SERVICE)}개 테이블 (회색: 그림 1의 참조 테이블)']
for i, img in enumerate(ERD):
    pi = d.add_paragraph(); pi.alignment = WD_ALIGN_PARAGRAPH.CENTER
    from PIL import Image as _Im
    _w, _h = _Im.open(img).size
    pi.add_run().add_picture(img, width=Cm(min(17.0, 21.5 * _w / _h)))  # 세로로 긴 그림은 높이 21.5cm 이하로 맞춰 캡션과 같은 쪽에 들어가게
    pi.paragraph_format.keep_with_next = True
    pc = d.add_paragraph(); pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(pc.add_run(cap[i]), bold=False, size=9)
    if i < len(ERD) - 1:
        pc.add_run().add_break(WD_BREAK.PAGE)
    anchor.addnext(pi._p); pi._p.addnext(pc._p); anchor = pc._p
pc.add_run().add_break(WD_BREAK.PAGE)

# 2.4 원본 데이터 → 테이블 적재 대응 (2.2 제목·표 복제)
p_22 = next(p for p in d.paragraphs if p.text.strip() == '2.2 엔터티 관계')
p_phys = next(p for p in d.paragraphs if p.text.strip() == '물리 데이터 모델')
h = copy.deepcopy(p_22._p); p_phys._p.addprevious(h)
hp = Paragraph(h, p_phys._parent)
for r in hp.runs:
    if '2.2' in r.text or '엔터티' in r.text or '관계' in r.text: r.text = ''
hp.runs[-1].text = '    2.4 원본 데이터 → 테이블 적재 대응'
LEGEND = [
    ('적재 원칙', '원본을 그대로 넣는 테이블은 없다. 모든 데이터는 공통 기준(성분 ID, ISO3 국가 코드, 단위·숫자 형식, 날짜 YYYY-MM-DD, 출처 ID, UTF-8)에 맞춰 정리하고, 행 수·키 중복·필수 값을 검증한 뒤 적재한다.'),
    ('데이터 유형', None),
    ('  ① 원본 정제', '수집한 원본을 위 기준에 맞게 정리·변환한 데이터 (예: 성분, 규제, 논문, 시장 지표)'),
    ('  ② 근거 기반 구축', '원본에 해당 표가 없어 고시·보고서·논문을 근거로 팀이 만든 기준표. 행마다 근거 출처를 붙임 (예: 성분 그룹·충돌·pH 규칙, 출처 목록, 국가 목록)'),
    ('  ③ 코드·모델 생성', '코드나 모델이 만든 데이터 (예: 수출 예측값, 피치 레이더 시연용 목업)'),
    ('  ④ 서비스 사용 기록', '사용자가 서비스를 쓰면서 생기는 데이터 (예: 회원, 프로젝트, 노트)'),
    ('적재 대상', '참조 데이터는 Python 적재 스크립트로 PostgreSQL에 먼저 넣는다(원본 DB). Neo4j의 성분 관계 그래프는 PostgreSQL에서 다시 만드는 사본이다. 논문 조각과 벡터는 Neo4j에만 둔다.'),
    ('적재 방식', '전체 교체 = 한 트랜잭션에서 지우고 다시 넣기(실패하면 그대로) · 번호를 유지하며 갱신 = 있던 행은 고치고 새 행은 더하고 목록에서 빠진 행만 지우기 · 추가 = 새 행만 넣기 · 재생성 = 사본 DB를 지우고 PostgreSQL 기준으로 다시 만들기'),
    ('원본 위치', '모두 데이터 수집/원본데이터/ 기준이며, 가공데이터_수집단계초안은 적재 원천으로 쓰지 않는다. 예외: 00_안내의 이용 범위표(data_usage_policy.csv)·라이선스표(source_license.csv)는 팀이 정한 이용 규정이라 sources 테이블에 그대로 옮긴다.'),
    ('이용 규정', '원천별 등급(🟢🟡🔴)·화면 노출·DB 저장·RAG 인용·sLLM 학습 허용은 이용 범위표를 따른다. RAG·학습셋에는 \'가능\'인 원천만 넣고, 미확인·조건부는 확인 전까지 넣지 않는다. 이용 범위표의 파일 여러 개를 출처 하나로 합칠 때는 가장 엄격한 값을 따른다 (등급 red > yellow > green, 허용 불가 > 미확인 > 조건부 > 가능, 화면 노출은 가장 좁은 범위). 권한이 다른 파일을 따로 써야 하면 출처를 나눠 둔다.'),
]
for _lab, _txt in LEGEND:
    note = d.add_paragraph(); p_phys._p.addprevious(note._p)
    note.paragraph_format.space_after = Pt(2)
    style_run(note.add_run(_lab + (' : ' if _txt else '')), bold=True, size=9.5)
    if _txt: style_run(note.add_run(_txt), bold=False, size=9.5)
tb_el = copy.deepcopy(d.tables[4]._tbl); p_phys._p.addprevious(tb_el)
from docx.table import Table
tb = Table(tb_el, p_phys._parent)
hdr = tb.rows[0].cells
for c, v in zip(hdr, ['테이블', '데이터 유형 · 적재 대상·방식', '원본데이터 위치 (행 수)', '적재 전 전처리 · 요구사항']): set_cell(c, v, bold=True)
maprows = [[f'{n}\n({ko})', f'[{LOAD[SRC[n][0]]}]\n{STORE[n]}', SRC[n][1], f'{SRC[n][2]}\n[{SRC[n][3]}]'] for n, ko, dom, note_, cols in T if n not in SERVICE]
maprows += [[nm, 'Neo4j에만 저장', loc, why] for nm, loc, why in NEO4J_ONLY]
maprows += [[f'(DB 미적재)\n{nm}', '파일로만 보관', loc, why] for nm, loc, why in NOT_LOADED]
refill(tb, maprows)
for row in tb.rows[1:]:
    for cell in row.cells:
        for pp in cell.paragraphs:
            for rr in pp.runs: rr.font.size = Pt(8)
brp = d.add_paragraph(); brp.add_run().add_break(WD_BREAK.PAGE); p_phys._p.addprevious(brp._p)

# 3.1 테이블 정의서: '테이블 : users' 문단 + 표를 복제
p_tbl = next(p for p in d.paragraphs if p.text.strip().startswith('테이블 :'))
from docx.table import Table
tbl_proto = Table(p_tbl._p.getnext(), p_tbl._parent)
p_proto, t_proto = copy.deepcopy(p_tbl._p), copy.deepcopy(tbl_proto._tbl)
anchor = tbl_proto._tbl
for name, ko, dom, note, cols in T:
    np_el = copy.deepcopy(p_proto); nt_el = copy.deepcopy(t_proto)
    anchor.addnext(np_el); np_el.addnext(nt_el); anchor = nt_el
    ld, raw, prep, req = SRC[name]
    src_txt = f' · {LOAD[ld]} · 적재: {STORE[name].replace(chr(10), " · ")} · 원본: {raw}' if name not in SERVICE else ''
    set_text(Paragraph(np_el, p_tbl._parent), f'테이블 : {name}  ({ko} · {note}{src_txt} · 요구사항: {req})', bold=False)
    from docx.table import Table
    tb = Table(nt_el, p_tbl._parent)
    trs = []
    for c, typ, pk, fk, nn, desc in cols:
        trs.append([c, typ, '✔' if pk else '', '✔' if fk else '', '✔' if nn else '', (f'→ {fk} · ' if fk else '') + desc])
    refill(tb, trs)
    # 빈 줄
    sp = OxmlElement('w:p'); anchor.addnext(sp); anchor = sp
p_tbl._p.getparent().remove(p_tbl._p); tbl_proto._tbl.getparent().remove(tbl_proto._tbl)

# 3.2 제약 조건
CONS = [
    ('DB 레벨', 'PK', f'모든 테이블 ({len(T)}개)', '각 테이블 고유 식별자 보장. 버전은 복합 PK (project_versions), 수출 실적·예측은 국가·월·모델 버전·기준월 부분 UNIQUE 인덱스(매달 새 기준월 예측을 쌓을 수 있게)'),
    ('DB 레벨', 'FK (참조 데이터)', 'regulations·evidence 등 → ingredients·papers·sources·countries', 'ON DELETE RESTRICT: 기준 데이터를 지워 근거 연결이 끊기는 것 방지'),
    ('DB 레벨', 'FK (서비스)', 'projects·bench_items·documents·saved_documents·lab_notes·chat_messages 등 → users·projects', 'ON DELETE CASCADE: 회원탈퇴 시 프로젝트·실험대·노트·기획서 모든 버전·저장한 문서·대화 기록 함께 삭제 (UI-06). ai_runs.user_id는 게스트 때문에 NULL을 허용하지만 회원탈퇴 시에는 함께 삭제'),
    ('DB 레벨', 'FK (선택)', 'regulations.ingredient_id, lab_ab_tests.c_note_id, projects.final_note_id, lab_notes·lab_ab_tests·documents·chat_messages의 run_id', 'NULL 허용 + ON DELETE SET NULL: 매칭 전 규제 행은 "확인 필요", 적용한 실험 C 노트가 지워져도 A/B 기록 유지, 확정 실험을 정하기 전 프로젝트와 AI 없이 저장한 기록도 허용'),
    ('DB 레벨', 'UNIQUE', f'users.email 외 {len(UNIQUES) - 1}개 (2.1 표)', '중복 가입·중복 적재·같은 문서 버전 중복 방지'),
    ('DB 레벨', 'CHECK (수집 원칙)', 'papers.license, papers.year', 'CC BY·CC0 논문만, 2023~2026년만 적재'),
    ('DB 레벨', 'CHECK (유형 구분)', 'rules.rule_type, evidence.evidence_type, market_indicators.metric, sources.kind', '여러 표를 합친 테이블에서 허용된 유형만 입력'),
    ('DB 레벨', 'CHECK (입력 검증)', 'project_versions, market_indicators, lab_ab_tests', '희망 생산 수량 ≥ 1, 예산 > 0, 예측 구간 하한 ≤ 상한, 모델 버전은 수출 예측 행에만, 예측 행은 모델 버전·기준월·예측 기간(1~3)을 모두 채움, A/B 평가 인원 ≥ 1·긍정 응답 0~평가 인원·A와 B는 다른 노트 (UI-11, UI-35, D-17, NFR-18)'),
    ('DB 레벨', 'CHECK (허용 값)', 'product_type 4종, saved_documents.status, rules.grade, lab_notes.note_kind 등', '정해진 값 목록 외 입력 차단 (선크림 등 범위 밖 유형 차단). chat_messages.answer_status는 값 4개(answered, needs_clarification, insufficient_evidence, out_of_scope)로 정해졌고 CHECK는 아직 없음'),
    ('DB 레벨', 'NOT NULL', '필수 컬럼 전체 (출처·라이선스 컬럼 포함)', '근거 없는 데이터가 적재되지 않게 출처 컬럼 필수 (NFR-01, NFR-03)'),
    ('DB 레벨', 'INDEX', 'FK 컬럼, market_indicators(country_code, metric, period), ai_runs(user_id, created_at)', 'JOIN·시계열 조회, 하루 호출 수 집계(parent_run_id가 NULL인 행만 셈, NFR-20)'),
    ('DB 레벨', 'INDEX (검색·벡터)', 'ingredients 이름·ingredient_aliases.alias(pg_trgm)·ingredients.effect_codes(GIN), Neo4j 논문 조각 벡터 인덱스(임베딩 모델 확정 후 추가)', '별칭 부분 일치 자동완성·효능 필터 검색(UI-17), RAG Hybrid Search·성분/국가 조건 검색(F-03)'),
    ('DB 레벨', '뷰', 'v_ingredient_country_status', '규제 목록에 없는 성분은 "not_listed"로 표시해 허용으로 오인하지 않게 함 (TL-04)'),
    ('DB 레벨', '뷰 (시장 지표)', 'v_export_actual·v_export_forecast·v_search_interest·v_need_interest·v_category_share·v_market_size·v_cleanser_export·v_sales_channel', '지표 종류별 뷰로 나눠 단위가 다른 값이 섞여 집계되는 것 방지. 수출은 실적(v_export_actual)과 예측(v_export_forecast)을 다른 뷰로 나눠 예측값이 실적처럼 보이지 않게 함. Text-to-SQL은 이 뷰만 조회 (NFR-10)'),
    ('DB 레벨', 'CHECK (유형별 필수 칸)', 'rules, evidence, market_indicators', '합친 테이블에서 유형마다 꼭 필요한 칸이 비지 않게 함 (예: 조합 근거는 두 번째 성분·관계 필수, 관심도는 0~100)'),
    ('앱 레벨', '읽기 전용 조회', 'Text-to-SQL·도구 조회 계정', '참조 테이블 SELECT 권한만 가진 DB 계정으로 실행 (NFR-10)'),
    ('앱 레벨', '이용 조건 검사', 'sources.display_scope·rag_allowed·train_allowed, ingredient_aliases.kind', "이용 범위표 값 그대로 적용: RAG·sLLM 학습셋에는 '가능'만, FastMoss는 비중·순위만, KCIA 성분사전 표기는 화면 표기만, 제조사 연락처는 저장하지 않음 (NFR-06)"),
    ('앱 레벨', '출처 표기', '근거를 보여 주는 모든 응답', 'sources.attribution·effective_date, papers.license를 결과와 함께 반환 (NFR-03, NFR-05)'),
    ('앱 레벨', '배열 무결성', 'ingredients.group_ids, lab_notes.source_ids·used_fact_ids, chat_messages.used_fact_ids', '배열 안의 그룹 코드·출처·근거 번호는 저장 전에 앱에서 존재 여부 확인. 실험대 중복은 bench_items의 복합 PK로 막음 (UI-19)'),
    ('앱 레벨', '버전 보존', 'documents, saved_documents, project_versions', '수정은 새 버전 INSERT. 문서당 최근 10개 + 확정본 전체 보관 (UI-29). 남아 있는 저장 문서가 가리키는 작업본은 지우지 않음'),
    ('앱 레벨', '스냅샷', 'lab_notes.snapshot, lab_ab_tests.snapshot', '저장 시점 성분·농도·조건·판정을 그대로 저장 (UI-22). project_versions.analysis는 최신 판정만 덮어쓰고 과거 판정은 노트의 snapshot에 남김'),
    ('앱 레벨', '조건 버전 일치', 'condition_version (ai_runs, lab_notes, documents, saved_documents, chat_messages), documents.needs_review', '같은 조건 버전 결과만 합침. 조건 변경 시 이전 문서·추천에 재검토 표시 (UI-16, F-16)'),
    ('앱 레벨', '적재 검증', '참조 데이터 적재 스크립트', '원본 파일과 행 수·키 중복·필수 값을 대조 후 트랜잭션으로 일괄 교체'),
    ('앱 레벨', 'DB 간 일치 검사', 'ingredients·rules ↔ Neo4j', '적재 후 성분 ID·관계 수가 두 DB에서 일치하는지 자동 검사. 불일치 시 Neo4j를 PostgreSQL 기준으로 재생성'),
    ('앱 레벨', '적재 제외', '게스트 데이터', '게스트의 작업은 DB에 저장하지 않고 세션 종료 시 삭제 (NFR-17). 하루 호출 수는 Django 세션에 횟수만 저장. 예외로 게스트 진출 추천의 실행 기록은 user_id를 비우고 개인정보 없이 ai_runs에 남김'),
    ('앱 레벨', '보안·백업', 'users.password, API 키, 서비스 테이블', '비밀번호는 해시만, 키는 환경 변수, 하루 1회 백업 (NFR-08, NFR-09, NFR-22)'),
]
refill(d.tables[-2], [list(r) for r in CONS])

# 변경 이력 (첫 버전: 최초 작성 1행만 · 다음 변경부터 행 추가)
CHG = [
    ('2026.12.17', '강민지', '최초 작성 (v1)', '전체', '-'),
    ('2026.12.18', '강민지', '출처 합치기 규칙 추가(여러 파일을 출처 하나로 합칠 때 가장 엄격한 등급·허용 값 적용), 수출 뷰를 실적(v_export_actual)·예측(v_export_forecast)으로 분리', 'sources, market_indicators 뷰', '설계 점검 반영'),
    ('2026.12.18', '강민지', '원본데이터 148개 파일 대조 반영: 규제 원천에 식약처 사용제한 원료(mfds_restricted_ingredients) 추가, 출처 원천에 회수·폐기 공고 추가, 원천 없는 시장 지표 리뷰 주제(review_topic)·뷰 삭제, 미적재 목록에 무역·거시·가격·TikTok 보조·KOTRA·기타·구버전 파일 추가', 'regulations, sources, market_indicators', '수집 데이터 보고서와 맞춤'),
    ('2026.12.21', '강민지', 'market_indicators에 base_period(기준월, 예측만) 열 추가 · v_export_forecast에 base_period 포함 (ML 수출 예측 TL-07 전달 대비)', 'market_indicators', '-'),
    ('2026.12.21', '강민지', 'market_indicators에 horizon(예측 기간 1~3개월, 예측만) 열 추가 · 예측 행은 model_version·base_period·horizon을 모두 채우도록 CHECK · v_export_forecast에 horizon 포함', 'market_indicators', '-'),
    ('2026.12.21', '강민지', '수출 UNIQUE 인덱스(ux_market_export)에 base_period 추가: 같은 국가·월·모델이라도 기준월이 다른 예측(예: 11월 기준 2개월 뒤·12월 기준 1개월 뒤)을 함께 저장', 'market_indicators', '-'),
    ('2026.12.23', '강민지', '국가별 진입 확인 항목 표 추가 (UI-09 다음에 할 일 근거)', 'market_entry_checks', '-'),
    ('2026.12.23', '강민지', '비슷한 성분 표 추가 · 미국 허용 색소와 ASEAN·EU 광고 기준 적재', 'ingredient_related, regulations, rules', '-'),
    ('2026.12.23', '강민지', '국가별 제품 가격대 표 추가 (F-13 가격 전략 근거)', 'price_bands', '-'),
    ('2026.12.24', '강민지', '성분별 시장 반응 표 추가 · 시장 지표에 클렌저 수출(HS 3401300000)과 TikTok Shop 판매 채널 비중 추가, 뷰 2개 추가', 'ingredient_market, market_indicators', '-'),
    ('2026.12.24', '강민지', '성경·지인 의견을 반영한 팀 ERD에 서비스 테이블을 맞춤(28→30개): bench_items·saved_documents 추가, 프로젝트·노트·실행 번호를 UUID로 변경, 확정 실험·답변 상태·사용한 근거·작업 종류 열 추가', '서비스 테이블 전체', '범위 밖 질문 값은 형식을 정한 뒤 추가'),
    ('2026.12.25', '강민지', '실험 ID(experiment_id) 열 추가, A/B 비교 저장 시 평가 수치 필수로 확정, c_note_id의 뜻을 사용자가 적용한 실험 C로 변경, 실행 상태에 대기(pending) 추가, 게스트 진출 추천 기록·레이더 신호 5개 확정', 'lab_notes, lab_ab_tests, ai_runs, radar_status', '실험을 고치면 실험 ID는 그대로 두고 버전만 올림. 같은 실험 ID·버전은 한 번만 저장(UNIQUE)'),
    ('2026.12.25', '강민지', '겹치는 열·표 정리: 성분 표의 aliases·kcia_names·search_text를 빼고 ingredient_aliases만 사용, 시연 상황 표를 현황 표의 scenario_name·scenario_order로 합침', 'ingredients, radar_status', '-'),
]
refill(d.tables[-1], [list(r) for r in CHG])
for _p in d.paragraphs:
    if _p.text.strip().endswith('변경 이력 및 적용 전략'):
        for _r in _p.runs: _r.text = _r.text.replace('변경 이력 및 적용 전략', '변경 이력').replace(' 및 적용 전략', '')

# ── 한눈에 보기 (표지 다음 페이지) ──
from docx.table import Table
p_model = next(p for p in d.paragraphs if p.text.strip() == '모델링 방법')
rel_tbl = next(t_ for t_ in d.tables if t_.rows[0].cells[0].text.strip() == '관계명')
def add_par(text, bold=False, size=10.5):
    pp = d.add_paragraph(); style_run(pp.add_run(text), bold=bold, size=size); p_model._p.addprevious(pp._p); return pp
def add_tbl(header, rows, size=9):
    el = copy.deepcopy(rel_tbl._tbl); p_model._p.addprevious(el); tb_ = Table(el, p_model._parent)
    for c, v in zip(tb_.rows[0].cells, header): set_cell(c, v, bold=True)
    refill(tb_, rows)
    for row in tb_.rows[1:]:
        for cell in row.cells:
            for pp in cell.paragraphs:
                for rr in pp.runs: rr.font.size = Pt(size)
add_par('이 문서 한눈에 보기', bold=True, size=15)
add_par(f'FIT:CH 서비스 DB는 테이블 {len(T)}개입니다. 수집한 원본데이터를 담는 참조 테이블 {len(T) - len(SERVICE)}개와, 사용자가 서비스를 쓰며 쌓이는 서비스 테이블 {len(SERVICE)}개로 나뉩니다. 처음 보는 분은 아래 두 표와 2.3 ERD 그림만 보면 전체 구조를 알 수 있고, 3.1 테이블 정의서는 개발할 때 필요한 테이블만 찾아보면 됩니다.', size=10)
FEAT = {'A': '모든 화면의 출처·기준일 표시, 국가 선택', 'B': '성분 랩실(검색·효능 필터·조합 검토·규제 판정), 성분 설계·규제 대응·실험 개선 Agent 근거, 마케팅 금지 표현 검사',
        'C': '시장 인텔리전스, 진출 방향 추천·수출 예측, 마케팅 리포트 타깃 국가 근거, 제조사 추천',
        'D': '계정, 워크스페이스, 실험대, 실험 노트·폴더, 실험 A/B 비교·실험 C, 상품·마케팅 리포트 버전, 제조사 문의 초안, 대화·AI 실행 기록'}
rows = []
for code, dname in DOMAINS:
    names = [ko for n, ko, dm, _, _ in T if dm == code]
    rows.append([f'{code}. {dname}', f'{len(names)}개', ', '.join(names), FEAT[code]])
add_par(f'① 테이블 영역 ({len(DOMAINS)}개)', bold=True, size=11)
add_tbl(['영역', '테이블 수', '테이블', '쓰는 화면·기능'], rows)
add_par('② 무엇을 보려면 어디를 보면 되나', bold=True, size=11)
add_tbl(['찾는 내용', '문서 위치', '설명', '분량'], [
    ['전체 구조', f'2.3 ERD (그림 {len(ERD)}장)', '참조 데이터와 서비스 테이블의 연결 관계', f'그림 {len(ERD)}쪽'],
    ['어떤 원본 파일이 어느 테이블에 들어가나', '2.4 원본 데이터 → 테이블 적재 대응', '테이블마다 원본데이터 위치·행 수·적재 전 전처리·관련 요구사항', '표 1개'],
    ['테이블 목록과 키', '2.1 엔터티 목록 · 2.2 엔터티 관계', '테이블별 PK·주요 속성, 테이블 간 1:N·N:M 관계', '표 2개'],
    ['컬럼 하나하나의 타입·제약', '3.1 테이블 정의서', f'{len(T)}개 테이블의 컬럼 정의 (개발할 때 필요한 테이블만 찾아보기)', '가장 김'],
    ['무결성·보안 규칙', '3.2 제약 조건 및 무결성 관리', 'FK 삭제 규칙, 입력 검증, 이용 조건, 버전 보존 등', '표 1개'],
    ['바뀐 내용', '4. 변경 이력', '이 문서의 변경 기록 (v1부터)', '표 1개'],
])
add_par('※ 적재 원칙·데이터 유형·적재 방식 설명은 2.4 원본 데이터 → 테이블 적재 대응에 있습니다.', size=9)
brk = d.add_paragraph(); brk.add_run().add_break(WD_BREAK.PAGE); p_model._p.addprevious(brk._p)

# ── 가독성: 모든 표를 같은 너비·같은 정렬 규칙으로 ──
from docx.enum.text import WD_ALIGN_PARAGRAPH as _AL
from docx.shared import Pt as _Pt
_sp = d.sections[0]._sectPr
_pw = float(_sp.find(qn('w:pgSz')).get(qn('w:w'))); _mg = _sp.find(qn('w:pgMar'))
TEXT_W = int(_pw - float(_mg.get(qn('w:left'))) - float(_mg.get(qn('w:right'))))   # 본문 폭
# 머리행 첫 칸 → (열 너비 %, 열 정렬). 정렬 규칙: 글 = L(왼쪽), 기호·숫자·날짜·짧은 코드 = C(가운데). 머리행은 모두 가운데
LAYOUT = {
    '영역':      ([16, 11, 36, 37],         'LCLL'),
    '찾는 내용': ([24, 25, 37, 14],         'LLLC'),
    '구분':      ([12, 19, 18, 14, 37],     'CLLLL'),
    '관계명':    ([27, 19, 34, 20],         'LLLC'),
    '테이블':    ([16, 18, 35, 31],         'LLLL'),
    '컬럼명':    ([21, 19, 5, 5, 8, 42],    'LLCCCL'),
    '적용 레벨': ([11, 13, 30, 46],         'CLLL'),
    '변경일':    ([14, 10, 44, 18, 14],     'CCLLC'),
}
def _set(el, tag, **attrs):
    e = el.find(qn(tag))
    if e is None: e = OxmlElement(tag); el.append(e)
    for k_, v_ in attrs.items(): e.set(qn('w:' + k_), str(v_))
    return e
for tb in d.tables:
    key = tb.rows[0].cells[0].text.strip()
    if key not in LAYOUT or len(tb.columns) != len(LAYOUT[key][0]): continue
    pcts, aligns = LAYOUT[key]
    tblPr = tb._tbl.tblPr
    _set(tblPr, 'w:tblW', w=TEXT_W, type='dxa')
    for e in tblPr.findall(qn('w:tblInd')): tblPr.remove(e)      # 들여쓰기 없이 본문 폭에 딱 맞게
    ws = [int(TEXT_W * p / 100) for p in pcts]; ws[-1] = TEXT_W - sum(ws[:-1])
    for g, w in zip(tb._tbl.tblGrid.findall(qn('w:gridCol')), ws): g.set(qn('w:w'), str(w))
    for ri, row in enumerate(tb.rows):
        _trPr = row._tr.get_or_add_trPr()
        for _h in _trPr.findall(qn('w:trHeight')):   # 양식의 최소 행 높이(약 1.4cm)가 한 줄짜리 행도 크게 만듦
            _h.set(qn('w:val'), '400' if ri else '520'); _h.set(qn('w:hRule'), 'atLeast')
        for ci, tc in enumerate(row._tr.findall(qn('w:tc'))):
            tcPr = tc.get_or_add_tcPr()
            tcW = tcPr.find(qn('w:tcW'))
            if tcW is None: tcW = OxmlElement('w:tcW'); tcPr.insert(0, tcW)
            tcW.set(qn('w:w'), str(ws[ci])); tcW.set(qn('w:type'), 'dxa')
            _mar = tcPr.find(qn('w:tcMar'))   # 글자가 칸 테두리에 붙지 않게 좌우 여백
            if _mar is not None:
                for _side, _v in (('top', 40), ('bottom', 40), ('left', 80), ('right', 80)):
                    _e = _mar.find(qn('w:' + _side))
                    if _e is not None: _e.set(qn('w:w'), str(_v)); _e.set(qn('w:type'), 'dxa')
            _set(tcPr, 'w:vAlign', val='center')   # 세로는 모두 가운데
            center = ri == 0 or aligns[ci] == 'C'
            for pel in tc.findall(qn('w:p')):
                pp = Paragraph(pel, tb._parent)
                pp.alignment = _AL.CENTER if center else _AL.LEFT
                pf = pp.paragraph_format
                pf.first_line_indent = 0; pf.left_indent = 0; pf.right_indent = 0
                pf.line_spacing = 1.1; pf.space_before = _Pt(1); pf.space_after = _Pt(1)
                if key == '찾는 내용' and ri < len(tb.rows) - 1: pf.keep_with_next = True   # 짧은 안내 표는 한 쪽에 통째로
                for rr in pp.runs:   # 글자 크기 통일: 본문 9pt, 머리행 9.5pt (2.4 원본 경로 열만 8pt)
                    rr.font.size = _Pt(9.5 if ri == 0 else (8 if key == '테이블' and ci == 2 else 9))

out = os.path.join(OUT, '[데이터 수집 및 저장] 데이터베이스_저장소 설계 문서.docx')  # 파일 이름은 양식 이름 그대로
# ── 쪽 나눔 정리: 표 행이 쪽 사이에서 잘리지 않게, 제목·설명 줄이 표와 떨어지지 않게 ──
from docx.text.paragraph import Paragraph as _P
def _flag(trPr, tag):
    for old in trPr.findall(qn(tag)): trPr.remove(old)   # 양식에 val=0(끔)으로 들어 있는 경우가 있어 새로 넣음
    trPr.append(OxmlElement(tag))
for tb in d.tables:
    rows = tb.rows
    for i, r in enumerate(rows):
        trPr = r._tr.get_or_add_trPr()
        _flag(trPr, 'w:cantSplit')                # 한 행이 두 쪽으로 갈라지지 않게
        for h in trPr.findall(qn('w:tblHeader')): trPr.remove(h)   # 양식은 모든 행이 머리행으로 표시돼 있어 반복이 안 됨 → 첫 행만
        if i == 0 and len(rows) > 1: _flag(trPr, 'w:tblHeader')   # 다음 쪽에서 머리행 반복
        if i < min(2, len(rows) - 1):   # 머리행 + 첫 행은 붙여서, 표가 머리행만 남기고 넘어가지 않게
            for c in r.cells:
                for pp in c.paragraphs: pp.paragraph_format.keep_with_next = True
    prev = tb._tbl.getprevious()
    if prev is not None and prev.tag == qn('w:p'):
        _P(prev, tb._parent).paragraph_format.keep_with_next = True   # '테이블 : …' 제목 줄을 표와 함께
for p in d.paragraphs:
    t_ = p.text.strip()
    if t_ and len(t_) < 40 and (re.match(r'^\d+(\.\d+)*\.?\s', t_) or t_ in ('적용 전략', '이 문서 한눈에 보기') or t_.startswith(('①', '②'))):
        p.paragraph_format.keep_with_next = True   # 짧은 제목은 다음 내용과 같은 쪽에
    elif t_ and len(t_) < 30 and p._p.find('.//' + qn('w:numPr')) is not None:
        p.paragraph_format.keep_with_next = True   # 자동 번호 제목(예: '2. 논리 데이터 모델')도 다음 내용과 함께
# '쪽 나눔'만 든 빈 줄은 앞 표가 쪽을 꽉 채우면 다음 쪽으로 밀려 빈 쪽을 만듦 → 지우고 다음 문단에 '앞에서 쪽 나눔'을 설정
for _el in list(d.element.body):
    if _el.tag != qn('w:p') or ''.join(x.text or '' for x in _el.iter(qn('w:t'))).strip() or _el.find('.//' + qn('w:drawing')) is not None: continue
    if not any(br.get(qn('w:type')) == 'page' for br in _el.iter(qn('w:br'))): continue
    _nx = _el.getnext()
    if _nx is None or _nx.tag != qn('w:p'): continue
    Paragraph(_nx, d.element.body).paragraph_format.page_break_before = True
    _el.getparent().remove(_el)
# 문서 끝 빈 줄이 빈 마지막 쪽을 만들지 않게
_body = d.element.body
while True:
    _last = _body[-2] if _body[-1].tag == qn('w:sectPr') else _body[-1]
    if _last.tag == qn('w:p') and not ''.join(x.text or '' for x in _last.iter(qn('w:t'))).strip() and _last.find('.//' + qn('w:drawing')) is None:
        _body.remove(_last)
    else:
        break
d.save(out)
print('tables', len(T), 'ref', len(T) - len(SERVICE), 'svc', len(SERVICE), 'relations', len(RELATIONS), 'erd', len(ERD), '->', out)
