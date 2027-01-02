"""지난 실행 이후 Europe PMC 에 새로 올라온 논문을 찾아 규칙으로 거른다. 논문 표는 바꾸지 않는다.

검색식(search_groups.csv)과 낱말(search_words.csv)은 저장소에 두지 않고 폴더로 받는다.
작업 폴더: seen.jsonl(본 논문과 제외 이유), candidates.jsonl(후보), state.json(마지막 성공일).
"""

import csv
import datetime
import html
import json
import re
from pathlib import Path

from .retractions import epmc_search, fetch

KST = datetime.timezone(datetime.timedelta(hours=9))
# 색인이 늦게 반영되는 논문을 놓치지 않게 겹쳐 검색한다. 겹친 것은 본 목록이 거른다
OVERLAP_DAYS = 14
LICENSES = ("cc by", "cc0")
SKIN_LISTS = ("지난피부", "피부")
EFFECT_LISTS = ("지난효능", "보습장벽", "진정항산화", "미백주름", "피지각질")
NOTICE_TITLE = re.compile(
    r"^\W*(retract|correction|corrigendum|erratum|expression of concern|withdrawn|comment on)", re.I
)
NOTICE_TYPE = re.compile(r"retract|erratum|correction|expression of concern", re.I)
PLACEHOLDER = re.compile(r"\{(.+?)\}")
TAGS = re.compile(r"<[^>]+>")
TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
MAX_NAME_WORDS = 6
MIN_NAME_LENGTH = 4
NO_ABSTRACT = "초록 없음"


class Blocked(RuntimeError):
    """사람이 확인해야 한다."""


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read_lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def append_lines(path, items):
    with open(path, "a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(item, ensure_ascii=False) + "\n" for item in items)


def load_words(folder):
    words = {}
    for row in rows(Path(folder) / "search_words.csv"):
        words.setdefault(row["list_name"], []).append(row["word"])
    return words


def build_queries(folder, words, since, until):
    """Europe PMC 검색식만 쓴다. 기간은 색인일, 이용 조건은 CC BY·CC0, 프리프린트 제외."""

    def one(match):
        terms = (f'TITLE:"{w}" OR ABSTRACT:"{w}"' for w in words[match[1]])
        return "(" + " OR ".join(terms) + ")"

    licenses = " OR ".join(f'LICENSE:"{kind}"' for kind in LICENSES)
    condition = (
        f"FIRST_IDATE:[{since} TO {until}] AND PUB_YEAR:[2023 TO 2100] "
        f"AND NOT SRC:PPR AND ({licenses})"
    )
    return {
        row["group"]: f"{PLACEHOLDER.sub(one, row['query'])} AND {condition}"
        for row in rows(Path(folder) / "search_groups.csv")
        if row["source"] == "Europe PMC"
    }


def record(item):
    text = html.unescape(item.get("abstractText", ""))
    return {
        "paper_id": item["id"],
        "epmc_source": item.get("source", ""),
        "pmcid": item.get("pmcid", ""),
        "doi": item.get("doi", "").lower(),
        "year": item.get("pubYear", ""),
        "title": html.unescape(TAGS.sub("", item.get("title", ""))),
        "authors": item.get("authorString", ""),
        "license": (item.get("license") or "").lower(),
        "pub_types": (item.get("pubTypeList") or {}).get("pubType", []),
        "abstract": " ".join(TAGS.sub(" ", text).split()),
    }


def identifiers(paper):
    keys = [("id", paper["paper_id"]), ("doi", paper["doi"]), ("pmcid", paper["pmcid"])]
    return {(kind, value.lower()) for kind, value in keys if value}


def known_identifiers(conn, seen):
    """DB 의 논문(철회 포함)과 이미 판단한 논문."""
    found = set()
    for paper_id, doi, pmcid in conn.execute("SELECT paper_id, doi, pmcid FROM paper"):
        found |= identifiers({"paper_id": paper_id, "doi": doi or "", "pmcid": pmcid or ""})
    for paper in seen:
        found |= identifiers(paper)
    return found


def tokens(text):
    return TOKEN.findall(text.lower())


def ingredient_names(conn, excluded=()):
    """낱말 튜플 -> 성분 번호. 너무 짧은 이름은 뺀다."""
    query = (
        "SELECT name_en, ingredient_id FROM ingredient WHERE name_en IS NOT NULL "
        "UNION SELECT alias, ingredient_id FROM ingredient_alias"
    )
    skip = {tuple(tokens(name)) for name in excluded}
    names = {}
    for name, ingredient_id in conn.execute(query):
        words = tuple(tokens(name))
        if (
            words
            and len(words) <= MAX_NAME_WORDS
            and len(" ".join(words)) >= MIN_NAME_LENGTH
            and words not in skip
            # 한글 별칭은 영문 초록에서 찾을 수 없고 숫자만 남아 잘못 걸린다
            and name.isascii()
        ):
            names.setdefault(words, set()).add(ingredient_id)
    return names


def find_ingredients(text, names):
    words = tokens(text)
    found = {}
    for size in range(1, MAX_NAME_WORDS + 1):
        for start in range(len(words) - size + 1):
            key = tuple(words[start : start + size])
            if key in names:
                found[" ".join(key)] = sorted(names[key])
    return found


def word_pattern(words, lists):
    chosen = sorted({w for name in lists for w in words.get(name, [])}, key=len, reverse=True)
    if not chosen:
        raise Blocked(f"search_words.csv 에 낱말 목록이 없습니다: {', '.join(lists)}")
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, chosen)) + r")(?!\w)", re.I)


def reason(paper, skin, effect):
    """후보에서 빼는 이유. 후보면 빈 글."""
    if NOTICE_TITLE.search(paper["title"]) or NOTICE_TYPE.search(" ".join(paper["pub_types"])):
        return "철회·정정"
    if paper["license"] not in LICENSES:
        return "이용 조건"
    if not paper["abstract"]:
        return NO_ABSTRACT
    text = f"{paper['title']} . {paper['abstract']}"
    if not skin.search(text):
        return "피부 낱말 없음"
    if not effect.search(text):
        return "효능 낱말 없음"
    return "" if paper["ingredients"] else "성분 이름 없음"


def since_date(state_path, since):
    if since:
        return since
    if not state_path.exists():
        raise Blocked("첫 실행에는 --since 가 필요합니다")
    last = datetime.date.fromisoformat(json.loads(state_path.read_text("utf-8"))["last_success"])
    return (last - datetime.timedelta(days=OVERLAP_DAYS)).isoformat()


def run(conn, queries_dir, work_dir, *, since=None, today=None, limit=2000, get=fetch):
    """(새로 판단한 건수별 요약). 전부 받은 뒤에만 파일을 쓴다."""
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    state = work / "state.json"
    today = today or datetime.datetime.now(KST).date().isoformat()
    since = since_date(state, since)
    words = load_words(queries_dir)
    queries = build_queries(queries_dir, words, since, today)
    if not queries:
        raise Blocked("search_groups.csv 에 Europe PMC 검색식이 없습니다")
    skin, effect = word_pattern(words, SKIN_LISTS), word_pattern(words, EFFECT_LISTS)

    known = known_identifiers(conn, read_lines(work / "seen.jsonl"))
    fresh, received = [], 0
    for group, query in queries.items():
        for item in epmc_search(query, get):
            received += 1
            paper = record(item)
            keys = identifiers(paper)
            if keys & known:
                continue
            known |= keys
            fresh.append({**paper, "group": group})
    if len(fresh) > limit:
        raise Blocked(f"새 논문이 {len(fresh)}편으로 상한 {limit}편을 넘습니다")

    excluded_file = Path(queries_dir) / "names_excluded.csv"
    excluded = [r["name"] for r in rows(excluded_file)] if excluded_file.exists() else []
    names = ingredient_names(conn, excluded)
    reasons, candidates, seen = {}, [], []
    for paper in fresh:
        paper["ingredients"] = find_ingredients(f"{paper['title']} . {paper['abstract']}", names)
        why = reason(paper, skin, effect)
        reasons[why or "후보"] = reasons.get(why or "후보", 0) + 1
        if not why:
            candidates.append(paper)
        # 초록은 나중에 붙을 수 있어 본 것으로 치지 않는다
        if why != NO_ABSTRACT:
            seen.append({k: paper[k] for k in ("paper_id", "doi", "pmcid")} | {"reason": why})
    append_lines(work / "candidates.jsonl", candidates)
    append_lines(work / "seen.jsonl", seen)
    state.write_text(json.dumps({"last_success": today}), encoding="utf-8")
    return {"since": since, "until": today, "received": received, "new": len(fresh), **reasons}
