"""progress_chart(학습 전 · 후 진행 기록) 시험. 가짜 소형 기록만 쓴다."""

import json
import xml.etree.ElementTree as ET

import pytest

from sllm import progress_chart as pc


def _pair(i: int, behavior: str = "consult_ok", *, ok=True, status=True, cited=True,
          ins=None, sec=3.0, sha="m"):  # fmt: skip
    row = {"item_id": f"it{i}", "ok": ok, "generate_sec": sec, "messages_sha": f"{sha}{i}"}
    item = {"behavior": behavior}
    j = {
        "status_match_provisional": status,
        "all_used_cited": cited,
        "used_total": 0 if behavior == "consult_insufficient" else 1,
        "unknown_cited": [],
        "truncated": not ok,
        "numbers_value_kept": 1 if cited else 0,
        "numbers_in_cited": 1,
    }
    if behavior == "consult_insufficient":
        j["insufficient_ok_provisional"] = ins
    if behavior == "consult_distractor":
        j["distractor_cited"] = [] if cited else ["x"]
    return row, item, j


def _run(model, stage, pairs, gpu="T4", train_ids=None):
    if stage == "finetuned" and train_ids is None:
        train_ids = {"trained-only"}
    return pc.Run(model, stage, gpu, {p[0]["item_id"]: p for p in pairs}, train_ids)


def _base_after():
    base = [_pair(0, ok=False, status=False, cited=False), _pair(1),
            _pair(2, "consult_insufficient", status=False, ins=False)]  # fmt: skip
    after = [_pair(0), _pair(1, cited=False),
             _pair(2, "consult_insufficient", ins=True)]  # fmt: skip
    return _run("4B", "base", base), _run("4B", "finetuned", after)


def test_metrics_counts_with_denominators():
    b, _ = _base_after()
    m = pc.metrics(list(b.pairs.values()))
    assert m["format_ok"] == {"num": 2, "den": 3, "rate": 0.6667}
    assert m["insufficient_ok"]["den"] == 1 and m["insufficient_ok"]["num"] == 0
    assert m["all_used_cited"]["den"] == 2  # 근거 부족 문항은 분모에서 뺀다
    assert m["generate_p95_sec"]["n"] == 3


def test_paired_changes_count_both_directions():
    b, a = _base_after()
    res = pc.build([b, a])
    ch = res["paired_changes"]["4B"]
    assert ch["format_ok"] == {"better": 1, "worse": 0, "same": 2}
    assert ch["all_used_cited"] == {"better": 1, "worse": 1, "same": 0}
    assert ch["insufficient_ok"] == {"better": 1, "worse": 0, "same": 0}


def test_finetuned_needs_train_ids_and_refuses_overlap():
    b, a = _base_after()
    a.train_ids = None
    with pytest.raises(pc.ProgressError, match="train_ids_file"):
        pc.build([b, a])
    a.train_ids = {"it1"}
    with pytest.raises(pc.ProgressError, match="겹칩니다"):
        pc.build([b, a])


def test_only_common_same_input_items():
    b, a = _base_after()
    a.pairs["it9"] = _pair(9)  # 한쪽에만 있음
    row, item, j = a.pairs["it1"]
    a.pairs["it1"] = ({**row, "messages_sha": "다른입력"}, item, j)
    res = pc.build([b, a])
    assert res["n_common"] == 2
    assert res["dropped"]["not_in_all_runs"] == 1 and res["dropped"]["input_differs"] == 1


def test_ids_filter_and_empty_refused():
    b, a = _base_after()
    assert pc.build([b, a], ids={"it0", "it2"})["n_common"] == 2
    with pytest.raises(pc.ProgressError, match="문항이 없습니다"):
        pc.build([b, a], ids={"none"})


def test_duplicate_run_refused():
    b, _ = _base_after()
    with pytest.raises(pc.ProgressError, match="겹칩니다"):
        pc.build([b, b])


def test_time_dropped_when_gpu_differs():
    b, a = _base_after()
    a.gpu = "A100"
    res = pc.build([b, a])
    assert not res["time_comparable"] and any("장비" in c for c in res["caveats"])
    assert "생성 시간 p95(초" not in pc.to_svg(res)
    b.gpu = a.gpu = "A100"
    assert "생성 시간 p95(초, A100)" in pc.to_svg(pc.build([b, a]))


def test_outputs_written_and_svg_parses(tmp_path):
    b, a = _base_after()
    api = _run("GPT", "api", [_pair(0), _pair(1), _pair(2, "consult_insufficient", ins=True)])
    res = pc.build([b, a, api], title="시험 <제목>")
    pc.write(res, tmp_path)
    ET.fromstring((tmp_path / "progress.svg").read_text("utf-8"))  # 올바른 XML
    md = (tmp_path / "progress.md").read_text("utf-8")
    assert "2/3 (67%)" in md and "1 / 0 / 2" in md
    data = json.loads((tmp_path / "progress.json").read_text("utf-8"))
    assert data["n_common"] == 3 and len(data["runs"]) == 3


def test_read_ids_formats(tmp_path):
    p = tmp_path / "ids.txt"
    p.write_text("a\n\nb\n", "utf-8")
    assert pc.read_ids(p) == {"a", "b"}
    p.write_text('["c"]', "utf-8")
    assert pc.read_ids(p) == {"c"}
    p.write_text("", "utf-8")
    with pytest.raises(pc.ProgressError):
        pc.read_ids(p)
