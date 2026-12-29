"""12_evidence·27_evidence_labels가 쓰는 순수 함수 — 읽은 판정을 근거 행에 붙임

입력 표(이 폴더)
  evidence_reading.csv: 문장마다 읽은 결과(종류·방향·대상·쓴 방법·문제). 사람 검수 전
  evidence_fixes.csv  : 행을 하나씩 고친 내용과 이유(값 바꾸기, 빼기)
  evidence_note_owners.csv: 특정 성분에만 맞는 조건 글과 그 성분
relation 칸에는 정해진 값만 넣을 수 있어 이유를 두 가지로 줄여 적는다.
자세한 이유는 Neo4j용 exclude_reason에 적는다.
  '이름 확인 필요' = 효과의 주인이 그 성분이 아님(다른 물질, 비교 물질, 담는 재료)
  '본문 아님'      = 바르는 성분의 효능 근거로 쓸 수 없는 문장(방법, 먹는 시험, 효과 없음 등)
"""

import hashlib

from _common import EVIDENCE_LABELS, require

UNSURE, NOT_BODY, TITLE = EVIDENCE_LABELS
EFFICACY_GROUP = "효능"
DROP_FIELD = "제외"
# 효능 근거로 쓰지 않는 문장 종류
NOT_EVIDENCE = {
    "목적·방법": "연구 목적·방법 설명",
    "그림·표 설명": "그림·표 설명",
    "효능 근거 아님": "그 성분의 효능을 말하지 않음",
}
OWNER_PROBLEMS = {"name": "다른 물질의 결과", "comp": "비교용 물질", "carrier": "담는 재료"}
CITED = {"인용·배경", "종설"}
DIRECT = "직접 결과"
ORAL_PROBLEM = "oral"  # 같은 문장에서 이 성분만 먹음(다른 성분은 바름)
NO_SUPPORT = {"차이 없음", "나쁨"}
SKIN_ROUTES = {"바름", "세포에 처리", "확인 필요"}
CAUTION_PROBLEMS = {"mix": "여러 성분을 섞은 제품·추출물의 결과", "proc": "시술과 함께 쓴 결과"}
CUT = "cut"
ORAL_ROUTE = "먹음"
NOTE_SEPARATOR = " / "
LABEL_COLS = [
    "finding_type",
    "result_direction",
    "test_subject",
    "test_route",
    "test_condition",
    "sentence_section",
    "label_method",
    "evidence_rank",
    "exclude_reason",
]
# 답변에 쓰는 순서(작을수록 먼저). 9는 쓰지 않음
RANK_HUMAN, RANK_LAB, RANK_MIXED, RANK_CITED, RANK_UNUSED = 1, 2, 3, 4, 9


def sentence_key(sentence):
    return hashlib.sha1(sentence.encode("utf-8")).hexdigest()[:12]


def evidence_key(row):
    """근거 번호: 같은 내용이면 다시 만들어도 같은 번호(PostgreSQL ↔ Neo4j 연결용)"""
    fields = ("evidence_type", "ingredient_id", "ingredient_b", "effect_code", "conc_pct")
    text = "|".join([row[c] for c in fields] + [row["paper_id"], row["sentence"]])
    return "EV-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def group_of(evidence_type):
    return EFFICACY_GROUP if evidence_type == "efficacy" else evidence_type


def load_reading(rows):
    """{(논문, 근거 묶음, 문장 번호): 판정}. 같은 문장이 두 번 있으면 멈춤"""
    out = {}
    for r in rows:
        key = (r["paper_id"], r["evidence_group"], r["sentence_key"])
        require(key not in out, ("읽은 결과가 겹침", key))
        out[key] = r
    return out


def reading_of(reading, row, read_key=""):
    """read_key: 읽은 뒤 26이 문장을 다듬었으면 읽었을 때의 문장 번호"""
    number = read_key or sentence_key(row["sentence"])
    key = (row["paper_id"], group_of(row["evidence_type"]), number)
    require(key in reading, ("읽지 않은 문장 — evidence_reading.csv에 판정을 더할 것", key))
    return reading[key]


def problems_of(label):
    """'name:UREA;mix' → [('name', 'UREA', ''), ('mix', '', '')]"""
    parts = [p.split(":") for p in label["problems"].split(";") if p]
    return [(p[0], p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else "") for p in parts]


def corrected_effect(label, inci, effect):
    """읽어 보니 다른 효능을 말하는 문장이면 맞는 효능, 아니면 그대로"""
    for kind, name, value in problems_of(label):
        wrong, _, right = value.partition(">")
        if kind == "eff" and name == inci and wrong == effect and right:
            effect = right
    return effect


def exclude_reason(label, inci, effect):
    """그 성분의 바르는 효능 근거로 쓰지 않는 이유. 쓸 수 있으면 ''"""
    problems = problems_of(label)
    for kind, name, _ in problems:
        if kind in OWNER_PROBLEMS and name == inci:
            return OWNER_PROBLEMS[kind]
    if label["finding_type"] in NOT_EVIDENCE:
        return NOT_EVIDENCE[label["finding_type"]]
    if any(kind == "eff" and name == inci and value == effect for kind, name, value in problems):
        return "문장이 그 효능을 말하지 않음"
    if any(kind == ORAL_PROBLEM and name == inci for kind, name, _ in problems):
        return "바르지 않은 시험(먹음)"
    if any(kind == "nonskin" for kind, _, _ in problems):
        return "피부와 관계없는 시험"
    routes = set(label["test_route"].split("+"))
    if not routes & SKIN_ROUTES:
        return "바르지 않은 시험(" + "·".join(sorted(routes)) + ")"
    if label["result_direction"] in NO_SUPPORT:
        return "효과 없음·나빠짐"
    return ""


def relation_of(label, inci, effect):
    """evidence.relation에 넣을 표시(효능 행). 쓸 수 있는 문장이면 ''"""
    if label["finding_type"] == TITLE:
        return TITLE
    reason = exclude_reason(label, inci, effect)
    if not reason:
        return ""
    return UNSURE if reason in OWNER_PROBLEMS.values() else NOT_BODY


def load_note_owners(rows):
    """{조건 글: 그 글이 맞는 성분 묶음}"""
    owners = {}
    for r in rows:
        owners.setdefault(r["note"], set()).add(r["inci_name"])
    return owners


def own_notes(label, incis, owners):
    """한 문장에 성분이 여럿일 때 다른 성분에 대한 조건 글을 뺀 판정"""
    notes = [n for n in label["note"].split(NOTE_SEPARATOR) if n]
    kept = [n for n in notes if n not in owners or owners[n] & incis]
    return {**label, "note": NOTE_SEPARATOR.join(kept)}


def unusable_combo(label):
    """함께 바르는 조합의 근거로 쓸 수 없는 이유. 행은 지우지 않고 표시만 한다"""
    routes = set(label["test_route"].split("+"))
    if ORAL_ROUTE in routes or not routes & SKIN_ROUTES:
        return "바르지 않은 시험(" + "·".join(sorted(routes)) + ")"
    return ""


def condition_of(label):
    """화면에 함께 보여 줄 조건"""
    problems = {kind for kind, _, _ in problems_of(label)}
    notes = [text for kind, text in CAUTION_PROBLEMS.items() if kind in problems]
    routes = label["test_route"].split("+")
    if len(routes) > 1:
        notes.append("쓴 방법이 섞임(" + "·".join(routes) + ")")
    if label["note"]:
        notes.append(label["note"])
    return NOTE_SEPARATOR.join(notes)


def rank_of(label, relation):
    """답변에 쓰는 순서: 사람 직접 → 동물·세포 직접 → 섞은 제품 → 인용·종설"""
    if relation:
        return RANK_UNUSED
    if label["finding_type"] in CITED:
        return RANK_CITED
    if label["finding_type"] != DIRECT:
        return RANK_UNUSED
    subjects = set(label["test_subject"].split("+"))
    mixed = {kind for kind, _, _ in problems_of(label)} & set(CAUTION_PROBLEMS)
    many_routes = "+" in label["test_route"]
    if mixed or many_routes or "제품" in label["note"] or subjects == {"확인 필요"}:
        return RANK_MIXED
    return RANK_HUMAN if "사람" in subjects else RANK_LAB


def labeled_row(row, label, inci_of, section, in_csv, why_out=""):
    """evidence 행에 읽은 판정·쓰는 순서·쓰지 않는 이유를 붙인 Neo4j용 행"""
    inci = inci_of[row["ingredient_id"]]
    efficacy = row["evidence_type"] == "efficacy"
    if efficacy:
        reason = exclude_reason(label, inci, row["effect_code"])
    else:
        reason = unusable_combo(label) if row["evidence_type"] == "combo" else ""
    # evidence.csv에 없는 행("차이 없음"·"나쁨" 등)은 표시가 빌 수 있어 순서를 정할 때 다시 봄
    mark = row["relation"] or (relation_of(label, inci, row["effect_code"]) if efficacy else "")
    return {
        **row,
        "evidence_key": evidence_key(row),
        "finding_type": label["finding_type"],
        "result_direction": label["result_direction"],
        "test_subject": label["test_subject"],
        "test_route": label["test_route"],
        "test_condition": condition_of(label),
        "sentence_section": section,
        "label_method": label["label_method"],
        "evidence_rank": rank_of(label, mark) if efficacy else "",
        "exclude_reason": why_out or reason or (mark if efficacy else ""),
        "in_evidence_csv": "true" if in_csv else "false",
    }


def apply_fixes(rows, fixes, inci_of):
    """evidence_fixes.csv를 행에 적용 → (남은 행, 뺀 행). 이어지지 않는 수정이 있으면 멈춤"""
    by_target = {}
    for f in fixes:
        by_target.setdefault((f["paper_id"], f["evidence_type"]), []).append(f)
    used, kept, dropped = set(), [], []
    for row in rows:
        out = dict(row)
        reason = ""
        for f in by_target.get((row["paper_id"], row["evidence_type"]), []):
            if not is_target(row, f, inci_of):
                continue
            used.add(id(f))
            if f["field"] == DROP_FIELD:
                reason = f["reason"]
            else:
                require(f["field"] in out, ("없는 칸을 고치려 함", f))
                out[f["field"]] = f["new_value"]
        if reason:
            dropped.append({**row, "reason": reason})
        else:
            kept.append(out)
    unused = [f for f in fixes if id(f) not in used]
    require(
        not unused, ("evidence_fixes.csv의 수정이 근거와 이어지지 않음", unused[:3], len(unused))
    )
    return kept, dropped


def is_target(row, fix, inci_of):
    """고칠 행인지. conc_pct 칸은 한 문장에 농도가 여럿일 때만 쓰며 없는 표도 있다"""
    names = {inci_of[row["ingredient_id"]]}
    if row["ingredient_b"]:
        names.add(inci_of[row["ingredient_b"]])
    wanted = {n for n in (fix["inci_a"], fix["inci_b"]) if n}
    return (
        wanted <= names
        and (not fix["effect_code"] or fix["effect_code"] == row["effect_code"])
        and (not fix.get("conc_pct") or fix["conc_pct"] == row["conc_pct"])
        and row["sentence"].startswith(fix["sentence_start"])
    )
