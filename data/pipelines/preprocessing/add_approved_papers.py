"""승인한 새 논문을 붙인 결과 폴더를 만든다. DB에는 접속하지 않고 원래 결과 폴더도 고치지 않는다.

  python -X utf8 add_approved_papers.py --data-dir <데이터 폴더> --model-dir <모델 폴더> \
      [--vectors <전에 만든 벡터 파일>] [--to-dir <만들 폴더>] [--check]

읽는 것: find_new_papers.py가 만든 모든 실행의 승인할_후보.csv(승인 칸이 O인 줄), 지금 결과 폴더
만드는 것: <데이터 폴더>/전처리데이터_새논문포함/ (표 전체 + RAG 조각·벡터 + 새논문_등급변화.csv)
순서: 복사 → 논문·근거 붙이기 → 효능 등급 → 비슷한 성분 → 검사 → 조각 → 원문 대조 → 벡터
규칙
  - 07·12·26·27번은 다시 돌리지 않는다. 그 뒤에 손으로 합친 근거가 빠지기 때문이다
  - 매번 원래 결과 폴더에서 시작해 승인한 것을 모두 다시 붙인다. 승인을 지우고 돌리면 빠진다
  - 중간에 멈추면 전에 만든 폴더가 그대로 남는다. 모두 끝난 뒤에만 바꾼다
  - --check는 승인 칸만 확인하고 아무것도 만들지 않는다
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator

from _common import REFER, CheckError, paths, rd, require, table_cols, today, write
from _matching import repeated_dois
from _new_papers import (
    Approval,
    approved_papers,
    in_period,
    new_evidence,
    read_approvals,
)
from _paper_library import allow_long_fields
from _rag_settings import CHUNKS_FILE, LINKS_FILE, PAPERS_FILE, rag_folder
from fill_evidence_rank import RANK

from backend.app.ai.retrieval.settings import EMBED_MODEL

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_DIR = "전처리데이터_새논문포함"
MAKING, OLD = "_만드는중", "_이전"
MARK_FILE = "새논문_붙인기록.json"  # 이 파일이 있는 폴더만 이 코드가 바꾸거나 지운다
GRADES_FILE = "새논문_등급변화.csv"
NEO4J_EVIDENCE = os.path.join("Neo4j용", "evidence_neo4j.csv")
RECORD = os.path.join("_기록", "전처리_기록.csv")
VECTOR_FILE = f"embeddings_{EMBED_MODEL.name}.npz"
STEPS = (
    ("효능 등급 다시 계산", "13_paper_effects.py", ()),
    ("비슷한 성분 확인", "22_related_ingredients.py", ()),
    ("전처리 결과 검사", "verify_outputs.py", ("base-dir",)),
    ("새 논문을 조각으로 나누기", "30_rag_chunks.py", ("add",)),
    ("조각을 원문과 견주기", "check_rag_chunks.py", ()),
    ("새 조각의 벡터 만들기", "embed_chunks.py", ("model-dir",)),
)


def is_ours(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, MARK_FILE))


def remove_made(folder: str) -> None:
    """이 코드가 만든 폴더만 지운다"""
    if os.path.isdir(folder):
        require(is_ours(folder), f"이 코드가 만든 폴더가 아니라 지우지 않습니다: {folder}")
        shutil.rmtree(folder)


def write_mark(folder: str, record: dict) -> None:
    with open(os.path.join(folder, MARK_FILE), "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)


def find_vectors(base: str, made: str, given: str | None) -> str:
    """전에 만든 벡터 파일. 없이 시작하면 모든 조각을 다시 계산해 몇 시간이 걸린다"""
    made_before = (os.path.join(rag_folder(folder), VECTOR_FILE) for folder in (made, base))
    for path in filter(None, (given, *made_before)):
        if os.path.isfile(path):
            return path
    require(False, f"벡터 파일을 찾지 못했습니다. --vectors로 {VECTOR_FILE}의 위치를 주세요")
    return ""


def copy_base(base: str, folder: str, vectors: str) -> None:
    """DB에 넣을 때 필요한 것만 복사한다(리뷰·학습 후보·이전 기록은 쓰지 않음)"""
    names = [n for n in os.listdir(base) if n.endswith(".csv")]
    names += [os.path.join("Neo4j용", n) for n in os.listdir(os.path.join(base, "Neo4j용"))]
    names.append(RECORD)
    os.makedirs(folder)
    write_mark(folder, {"끝남": False})
    pairs = [(os.path.join(base, name), os.path.join(folder, name)) for name in names]
    rag_from, rag_to = rag_folder(base), rag_folder(folder)
    rag_names = (CHUNKS_FILE, LINKS_FILE, PAPERS_FILE)
    pairs += [(os.path.join(rag_from, name), os.path.join(rag_to, name)) for name in rag_names]
    pairs.append((vectors, os.path.join(rag_to, VECTOR_FILE)))
    for source, target in pairs:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)


def only_new_papers(papers: list[dict], added: dict[str, dict]) -> dict[str, dict]:
    """이미 있는 논문은 빼고, 번호는 달라도 DOI가 같은 논문이면 멈춘다"""
    listed = {paper["paper_id"] for paper in papers}
    new = {pid: paper for pid, paper in added.items() if pid not in listed}
    repeated = repeated_dois(paper["doi"] for paper in [*papers, *new.values()])
    require(not repeated, ("이미 있는 논문과 DOI가 같음. 그 논문의 승인을 지우세요", repeated))
    return new


def add_rows(folder: str, new: dict[str, dict], approvals: list[Approval]) -> list[dict]:
    """papers·evidence·evidence_neo4j 뒤에 붙인다"""
    ingredients = rd(os.path.join(folder, "ingredients.csv"))
    inci_of = {r["ingredient_id"]: r["inci_name"] for r in ingredients}
    rows = new_evidence(approvals, inci_of)
    listed = [row for row in rows if row["in_evidence_csv"] == "true"]
    tables = (
        ("papers.csv", list(new.values()), table_cols("papers")),
        ("evidence.csv", listed, table_cols("evidence")),
        (NEO4J_EVIDENCE, rows, None),
    )
    for name, added, columns in tables:
        path = os.path.join(folder, name)
        before = rd(path)
        write(path, before + added, columns or list(before[0]), extrasaction="ignore")
    return rows


def step_command(script: str, options: tuple[str, ...], values: dict[str, str]) -> list[str]:
    parts = [sys.executable, "-X", "utf8", os.path.join(HERE, script)]
    parts += ["--data-dir", values["data-dir"], "--out-dir", values["out-dir"]]
    for name in options:
        parts += [f"--{name}", values[name]] if name in values else [f"--{name}"]
    return parts


def run_steps(values: dict[str, str]) -> None:
    for number, (note, script, options) in enumerate(STEPS, 1):
        print(f"\n[{number}/{len(STEPS)}] {note}", flush=True)
        if subprocess.run(step_command(script, options, values), check=False).returncode:
            raise SystemExit(f"\n'{note}'에서 멈췄습니다. 전에 만든 결과와 DB는 그대로입니다")


def grades(ingredients: list[dict]) -> Iterator[tuple[tuple[str, str], str]]:
    """((성분, 효능), 등급). 추천에 쓰지 않고 참고로만 두는 효능도 센다"""
    for row in ingredients:
        basis = json.loads(row["effect_basis"] or "{}")
        for effect, item in {**basis.pop(REFER, {}), **basis}.items():
            yield (row["name_ko"], effect), item.get("등급") or "없음"


def grade_changes(before: list[dict], after: list[dict]) -> list[dict]:
    old, new = dict(grades(before)), dict(grades(after))
    return [
        {"성분": name, "효능": effect, "전": old.get((name, effect), "없음"), "후": grade}
        for (name, effect), grade in new.items()
        if old.get((name, effect), "없음") != grade
    ]


def replace_folder(making: str, target: str) -> None:
    """다 만든 뒤에 이름을 바꾼다. 바꾸지 못하면 전에 만든 폴더를 되돌린다"""
    old = target + OLD
    remove_made(old)
    if os.path.isdir(target):
        os.replace(target, old)
    try:
        os.replace(making, target)
    except OSError:
        if os.path.isdir(old):
            os.replace(old, target)
        raise
    remove_made(old)


def check_places(base: str, target: str) -> None:
    require(not os.environ.get("FITCH_RAG_DIR"), "환경변수 FITCH_RAG_DIR를 지우고 다시 실행하세요")
    same = os.path.normcase(base) == os.path.normcase(target)
    require(not same, "만들 폴더가 원래 결과 폴더와 같습니다")
    require(not is_ours(base), "--out-dir에는 새 논문을 붙이기 전 결과 폴더를 주세요")
    free = not os.path.exists(target) or is_ours(target)
    require(free, f"이 코드가 만든 폴더가 아니라 바꾸지 않습니다: {target}")


def build(base: str, target: str, values: dict[str, str], vectors: str, approvals, new) -> dict:
    making = target + MAKING
    remove_made(making)
    copy_base(base, making, vectors)
    rows = add_rows(making, new, approvals)
    run_steps({**values, "out-dir": making, "base-dir": base})
    changes = grade_changes(*(rd(os.path.join(f, "ingredients.csv")) for f in (base, making)))
    write(os.path.join(making, GRADES_FILE), changes, ["성분", "효능", "전", "후"], bom=True)
    record = {
        **{"끝남": True, "만든 날": today, "승인한 문장": len(approvals)},
        **{"더한 논문": sorted(new), "더한 근거": len(rows), "바뀐 등급": len(changes)},
        "답변에 쓰는 근거(1·2순위)": sum(row[RANK] in (1, 2) for row in rows),
    }
    write_mark(making, record)
    replace_folder(making, target)
    for change in changes:
        print("등급 {성분} {효능}: {전} → {후}".format(**change))
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="승인한 새 논문을 붙인 결과 폴더 만들기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="지금 결과 폴더(또는 FITCH_OUT_DIR). 읽기만 한다")
    parser.add_argument("--to-dir", help=f"만들 폴더(없으면 <데이터 폴더>/{RESULT_DIR})")
    parser.add_argument("--model-dir", help="임베딩 모델 폴더(model.onnx, tokenizer.json)")
    parser.add_argument("--vectors", help="전에 만든 벡터 파일. 처음 한 번만 필요하다")
    parser.add_argument("--check", action="store_true", help="승인 칸만 확인한다")
    args = parser.parse_args()
    allow_long_fields()
    folders = paths()
    base = folders["OUT"]
    target = os.path.abspath(args.to_dir or os.path.join(folders["BASE"], RESULT_DIR))
    check_places(base, target)

    try:
        approvals = read_approvals(os.path.join(folders["RAW"], "논문"))
    except CheckError as error:  # 사람이 고칠 곳이라 오류 위치 대신 안내만 보여 준다
        raise SystemExit(str(error)) from None
    added = approved_papers(approvals)
    late = {pid for pid, paper in added.items() if not in_period(paper)}
    if late:
        print(f"논문 기간 밖이라 붙이지 않은 논문 {len(late)}편: {', '.join(sorted(late))}")
    used = [a for a in approvals if a.source["paper_id"] not in late]
    papers = rd(os.path.join(base, "papers.csv"))
    new = only_new_papers(papers, {p: row for p, row in added.items() if p not in late})
    # 원래 결과 폴더에 이미 있는 논문은 그쪽에서 근거까지 읽은 것이라 다시 붙이지 않는다
    used = [a for a in used if a.source["paper_id"] in new]
    print(f"승인한 문장 {len(approvals)} · 붙일 논문 {len(new)}편 · 붙일 문장 {len(used)}")
    if args.check:
        return
    if not new:
        print(f"붙일 것이 없어 만들지 않았습니다. DB에 넣을 폴더: {base}")
        return
    require(args.model_dir, "--model-dir로 임베딩 모델 폴더를 주세요")
    values = {"data-dir": folders["BASE"], "model-dir": os.path.abspath(args.model_dir)}
    record = build(base, target, values, find_vectors(base, target, args.vectors), used, new)
    print("\n" + " · ".join(f"{name} {value}" for name, value in record.items()))
    print(f"만든 폴더: {target}\nDB에는 넣지 않았습니다. 넣을 때는 run_pipeline.py에")
    print("  --out-dir <만든 폴더> --from postgres 를 준다(논문수집_정리.md 9번)")


if __name__ == "__main__":
    main()
