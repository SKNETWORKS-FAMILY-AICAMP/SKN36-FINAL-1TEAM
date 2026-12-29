"""새 논문 배치의 공통 부분: 실행 폴더 찾기, 승인 칸 읽기, 승인한 문장을 근거 행으로 바꾸기

find_new_papers.py가 승인 목록을 만들고, 사람이 '승인' 칸을 채우면 add_approved_papers.py가 읽는다.
원문 문장과 성분 번호는 CSV가 아니라 후보_원문.json에서 읽는다. 엑셀로 저장하면 글자가 깨지거나
'123e45' 같은 값이 숫자로 바뀔 수 있어서다. CSV에서는 사람이 정한 칸만 가져온다.
"""

import csv
import html
import json
import os
from dataclasses import dataclass

from _common import PAPER_YEARS, check_len, in_years, require
from _evidence_reading import (
    CAUTION_PROBLEMS,
    DIRECT,
    evidence_key,
    labeled_row,
    relation_of,
)
from _matching import lic_norm, paper_link
from _paper_extract import (
    BETTER,
    HARMFUL,
    NO_CHANGE,
    SYNERGY,
    SYNERGY_UNSURE,
    TESTED_TOGETHER,
    TOPICAL_WORD,
    UNKNOWN,
    WORSE,
)
from _paper_library import ALLOWED_LICENSES, SEARCH_FILE
from _paper_patterns import EFFECT_WORDS
from _paper_text import clean

RUNS = "새논문_자동"  # 원본데이터/논문/ 아래. 실행일마다 폴더 하나
BODIES = "본문"
RECORD_FILE = "실행기록.json"  # 끝까지 마친 실행에만 있다
REVIEW_FILE, SOURCE_FILE = "승인할_후보.csv", "후보_원문.json"
EFFICACY, COMBO = "효능", "조합"

APPROVED, REJECTED = ("O", "ㅇ", "○"), ("", "X")
REVIEWED = "검수 완료"  # evidence.review_status
BY_PERSON = "사람 확인"  # label_method
YES = "예"
GOOD, SAME, BAD, MIXED = "좋음", "차이 없음", "나쁨", "섞임"
DIRECTIONS = {BETTER: GOOD, NO_CHANGE: SAME, WORSE: BAD, UNKNOWN: UNKNOWN}
NOT_EFFECTIVE = (BAD, SAME)
SUBJECTS = ("사람", "동물", "세포·시험관", "화학·이론")
APPLIED, ON_CELLS, ORAL, INJECTED = "바름", "세포에 처리", "먹음", "주사·미세바늘"
ROUTES = (APPLIED, ON_CELLS, ORAL, INJECTED)
# 규칙이 찾은 조합 구분 → evidence.relation. 함께 시험만 한 문장은 시너지로 적지 않는다
RELATIONS = {
    SYNERGY: "시너지",
    SYNERGY_UNSURE: "시너지 후보",
    HARMFUL: "주의 후보",
    TESTED_TOGETHER: "함께 언급",
}
# 이 주의점이 있으면 그 성분 하나의 결과라고 볼 수 없다
MIXED_NOTES = ("섞은 제품", "성분 여러 개", "다른 물질과 함께")
MIX = next(iter(CAUTION_PROBLEMS))
# 사람이 고칠 수 있는 칸. 규칙이 짐작한 값을 미리 채운다
JUDGED = ("효능", "시험_대상", "쓴_방법", "결과_방향", "섞은_제품")


@dataclass(frozen=True)
class Approval:
    """승인한 문장 하나. source는 후보_원문.json의 값, judged는 사람이 확인한 값"""

    folder: str
    number: str
    source: dict
    judged: dict

    @property
    def where(self) -> str:
        return f"{os.path.basename(self.folder)} {self.number}"


def read_json(path: str) -> list | dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def finished_runs(papers_dir: str) -> list[str]:
    """끝까지 마친 실행 폴더. 중간에 멈춘 실행의 논문은 아직 보지 않은 것으로 센다"""
    runs_dir = os.path.join(papers_dir, RUNS)
    if not os.path.isdir(runs_dir):
        return []
    folders = [os.path.join(runs_dir, name) for name in sorted(os.listdir(runs_dir))]
    return [folder for folder in folders if os.path.isfile(os.path.join(folder, RECORD_FILE))]


def body_folders(papers_dir: str) -> list[str]:
    return [os.path.join(folder, BODIES) for folder in finished_runs(papers_dir)]


def guess(row: dict) -> dict:
    """추출한 문장에서 짐작한 판정. 틀리면 사람이 승인할 때 고친다"""
    found = [subject for subject in SUBJECTS if subject in row["test"]]
    note = row.get("note", "")
    if "먹는 시험" in note:
        route = ORAL
    elif TOPICAL_WORD.search(row["sentence"]):
        route = APPLIED
    else:
        route = ON_CELLS if found == ["세포·시험관"] else UNKNOWN
    return {
        **{"효능": row["effects"], "시험_대상": "+".join(found) or UNKNOWN, "쓴_방법": route},
        "결과_방향": DIRECTIONS[row["direction"]],
        "섞은_제품": YES if any(name in note for name in MIXED_NOTES) else "",
    }


def read_review(path: str) -> list[dict]:
    """엑셀에서 'CSV UTF-8'이 아닌 'CSV'로 저장하면 cp949가 된다. 둘 다 읽는다"""
    for encoding in ("utf-8-sig", "cp949"):
        try:
            with open(path, encoding=encoding, newline="") as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    require(False, f"글자를 읽을 수 없습니다. 'CSV UTF-8'로 다시 저장하세요: {path}")
    return []


def split_values(text: str, separator: str) -> list[str]:
    return [part.strip() for part in text.split(separator) if part.strip()]


def problems_in(source: dict, judged: dict) -> list[str]:
    """승인했지만 그대로 넣을 수 없는 까닭"""
    subjects, routes = (split_values(judged[c], "+") for c in ("시험_대상", "쓴_방법"))
    effects = split_values(judged["효능"], "|")
    allowed = (GOOD, SAME, BAD, MIXED)
    checks = (
        (
            not subjects or set(subjects) - {*SUBJECTS, UNKNOWN},
            f"시험_대상은 {', '.join(SUBJECTS)}, {UNKNOWN} 가운데 적고 여럿이면 +로 잇기",
        ),
        (
            not routes or set(routes) - {*ROUTES, UNKNOWN},
            f"쓴_방법은 {', '.join(ROUTES)}, {UNKNOWN} 가운데 적고 여럿이면 +로 잇기",
        ),
        (judged["결과_방향"] not in allowed, f"결과_방향을 {', '.join(allowed)} 가운데 하나로"),
        (judged["섞은_제품"] not in ("", YES), f"섞은_제품은 {YES} 또는 빈칸"),
        (
            source["종류"] == EFFICACY and (not effects or set(effects) - EFFECT_WORDS.keys()),
            f"효능은 {', '.join(EFFECT_WORDS)} 가운데 적고 여럿이면 |로 잇기",
        ),
    )
    return [message for failed, message in checks if failed]


def run_approvals(folder: str) -> tuple[list[Approval], list[str]]:
    """실행 하나의 (승인한 문장, 고칠 곳)"""
    sources = read_json(os.path.join(folder, SOURCE_FILE))
    approvals, problems, seen = [], [], set()
    for row in read_review(os.path.join(folder, REVIEW_FILE)):
        row = {name: (value or "").strip() for name, value in row.items() if name}
        mark, number = row.get("승인", "").upper(), row.get("후보번호", "")
        where = f"{os.path.basename(folder)} {number}"
        if mark in REJECTED:
            continue
        source = sources.get(number)
        same = source and all(row.get(c) == source[c] for c in ("paper_id", "INCI", "INCI_B"))
        if mark not in APPROVED:
            problems.append(f"{where}: 승인 칸은 O, X, 빈칸만 쓸 수 있음({mark})")
        elif not same or number in seen:
            problems.append(f"{where}: 후보번호와 논문·성분이 맞지 않음(줄이 섞였거나 두 번 나옴)")
        else:
            seen.add(number)
            judged = {name: row.get(name, "") for name in JUDGED}
            problems += [f"{where}: {text}" for text in problems_in(source, judged)]
            approvals.append(Approval(folder, number, source, judged))
    return approvals, problems


def read_approvals(papers_dir: str) -> list[Approval]:
    """모든 실행에서 승인한 문장. 고칠 곳이 하나라도 있으면 모두 알리고 멈춘다"""
    approvals, problems = [], []
    for folder in finished_runs(papers_dir):
        found, wrong = run_approvals(folder)
        approvals += found
        problems += wrong
    require(not problems, "승인 목록에서 고칠 곳이 있습니다\n- " + "\n- ".join(problems))
    return approvals


def approved_papers(approvals: list[Approval]) -> dict[str, dict]:
    """{논문 번호: papers.csv 행}. 분석 기간 밖 논문도 넣어 돌려준다(부르는 쪽이 나눈다)"""
    rows = {}
    for folder in dict.fromkeys(a.folder for a in approvals):
        wanted = {a.source["paper_id"] for a in approvals if a.folder == folder}
        for paper in read_json(os.path.join(folder, SEARCH_FILE)):
            pid = paper["paper_id"]
            if pid not in wanted:
                continue
            license_name = lic_norm(paper["license"])
            require(license_name in ALLOWED_LICENSES, ("쓸 수 없는 라이선스", pid))
            body = os.path.join(folder, BODIES, f"{pid}.xml")
            require(os.path.isfile(body), ("본문 파일이 없음", body))
            rows[pid] = {
                **{"paper_id": pid, "title": clean(html.unescape(paper["title"]))},
                **{"year": paper["year"], "doi": paper["doi"], "authors": paper["authors"]},
                **{"license": license_name, "has_fulltext": "true"},
                "url": paper_link(pid, paper["doi"]),
            }
            check_len("papers", rows[pid])
    missing = {a.source["paper_id"] for a in approvals} - rows.keys()
    require(not missing, ("검색 결과에 없는 논문", missing))
    return rows


def in_period(paper: dict) -> bool:
    return in_years(paper["year"], PAPER_YEARS)


def evidence_rows(approval: Approval, inci_of: dict[str, str]) -> list[dict]:
    """evidence_neo4j.csv 행. 효능이 여럿이면 효능마다 한 행이다"""
    source, judged = approval.source, approval.judged
    ids = [source["ingredient_id"], source["ingredient_id_B"]]
    for iid, inci in zip(ids, (source["INCI"], source["INCI_B"]), strict=True):
        same = inci_of.get(iid, "") == inci
        require(same, (approval.where, "성분 번호와 INCI가 성분 표와 다름", iid, inci))
    is_combo = source["종류"] == COMBO
    first, second = sorted(ids) if is_combo else ids  # DB CHECK: ingredient_id < ingredient_b
    label = {
        **{"finding_type": TESTED_TOGETHER if is_combo else DIRECT, "note": ""},
        **{"result_direction": judged["결과_방향"], "test_subject": judged["시험_대상"]},
        **{"test_route": judged["쓴_방법"], "problems": MIX if judged["섞은_제품"] else ""},
        "label_method": BY_PERSON,
    }
    # 효과가 없던 문장은 효능 근거로 보이지 않게 Neo4j용에만 둔다(export_collected_evidence와 같음)
    in_csv = is_combo or label["result_direction"] not in NOT_EFFECTIVE
    rows = []
    for effect in [""] if is_combo else split_values(judged["효능"], "|"):
        if is_combo:
            relation = RELATIONS[source["조합_구분"]]
        else:
            relation = relation_of(label, source["INCI"], effect) if in_csv else ""
        row = {
            **{"evidence_type": "combo" if is_combo else "efficacy", "ingredient_id": first},
            **{"ingredient_b": second, "effect_code": effect, "conc_pct": ""},
            **{"relation": relation, "paper_id": source["paper_id"]},
            **{"sentence": source["문장"], "review_status": REVIEWED},
        }
        check_len("evidence", row)
        rows.append(labeled_row(row, label, inci_of, source["문장_위치"], in_csv))
    return rows


def new_evidence(approvals: list[Approval], inci_of: dict[str, str]) -> list[dict]:
    rows = [row for approval in approvals for row in evidence_rows(approval, inci_of)]
    keys = [evidence_key(row) for row in rows]
    require(len(set(keys)) == len(keys), "승인한 문장에 같은 근거가 두 번 있음")
    return rows
