"""리뷰 주제 사람 검수표 → 주제별 정밀도·재현율·F1 (만족과 불만을 따로)

python -X utf8 28_review_topic_accuracy.py --review <검수표.xlsx> [--save <결과 csv>]
사람이 판정하지 않은 행이 있으면 그 수를 알리고 판정한 행만 센다. '모름'은 뺀다.
"""

import argparse
import csv
from collections import Counter

SHEET = "검수"
SIDES = {
    "만족": ("AI 만족 주제", "만족 판정", "만족 고칠 주제"),
    "불만": ("AI 불만 주제", "불만 판정", "불만 고칠 주제"),
}
RIGHT, WRONG, UNKNOWN = "맞음", "틀림", "모름"
NONE = "없음"
MIN_SUPPORT = 10  # 사람 정답이 이보다 적은 주제는 '표본 적음'으로 표시


def topics(value):
    return {t.strip() for t in str(value or "").split(";") if t.strip() and t.strip() != NONE}


def truth(row, columns):
    """사람 판정 → 올바른 주제. 아직 판정하지 않았거나 모르면 None"""
    ai, verdict, fixed = (row[c] for c in columns)
    if verdict == RIGHT:
        return topics(ai)
    if verdict == WRONG:
        if not str(fixed or "").strip():
            raise ValueError(
                f"{row['번호']}번: '틀림'인데 고칠 주제가 비어 있음(없으면 '없음'이라고 적기)"
            )
        return topics(fixed)
    return None


def score(rows, columns):
    """주제별 (맞게 붙임, 잘못 붙임, 빠뜨림)과 센 행 수"""
    hit, extra, missed, used = Counter(), Counter(), Counter(), 0
    for row in rows:
        right = truth(row, columns)
        if right is None:
            continue
        used += 1
        guess = topics(row[columns[0]])
        hit.update(guess & right)
        extra.update(guess - right)
        missed.update(right - guess)
    return hit, extra, missed, used


def ratio(part, whole):
    return round(part / whole, 3) if whole else ""


def summary(side, name, hit, extra, missed):
    precision, recall = ratio(hit, hit + extra), ratio(hit, hit + missed)
    f1 = ratio(2 * hit, 2 * hit + extra + missed)
    note = "표본 적음" if hit + missed < MIN_SUPPORT else ""
    return {
        "구분": side,
        "주제": name,
        "사람 정답 수": hit + missed,
        "AI가 붙인 수": hit + extra,
        "정밀도": precision,
        "재현율": recall,
        "F1": f1,
        "비고": note,
    }


def evaluate(rows):
    out = []
    for side, columns in SIDES.items():
        hit, extra, missed, used = score(rows, columns)
        print(f"{side}: 판정한 행 {used} / 전체 {len(rows)}")
        if not used:
            continue
        out.append(summary(side, "전체", hit.total(), extra.total(), missed.total()))
        names = sorted(set(hit) | set(extra) | set(missed))
        out += [summary(side, t, hit[t], extra[t], missed[t]) for t in names]
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", required=True)
    parser.add_argument("--save")
    args = parser.parse_args()
    from openpyxl import load_workbook  # 검수표를 읽을 때만 필요

    book = load_workbook(args.review, read_only=True)
    values = book[SHEET].iter_rows(values_only=True)
    header = next(values)
    rows = [dict(zip(header, v, strict=False)) for v in values if v[0]]
    book.close()
    result = evaluate(rows)
    if not result:
        print("사람 판정이 아직 없어 정확도를 계산하지 않음")
        return
    for r in result:
        print(r)
    if args.save:
        with open(args.save, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(result[0]))
            writer.writeheader()
            writer.writerows(result)


if __name__ == "__main__":
    main()
