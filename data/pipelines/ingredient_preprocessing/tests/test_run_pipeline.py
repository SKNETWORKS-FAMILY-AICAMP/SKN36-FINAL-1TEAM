from data.pipelines.ingredient_preprocessing import run_pipeline


def test_default_run_skips_paper_processors():
    selected = run_pipeline.select()
    assert not run_pipeline.PAPER_PROCESSORS & set(selected)
    assert selected[0] == "ingredients" and "erd_review" in selected


def test_paper_processors_can_still_be_chosen():
    assert run_pipeline.select(["paper_tables", "paper_filter"]) == ["paper_filter", "paper_tables"]
