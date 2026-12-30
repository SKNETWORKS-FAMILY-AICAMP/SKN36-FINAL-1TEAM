"""중간 결과 이름과 기존 한글 파일의 읽기 호환성을 관리한다."""

from .paths import OUT

LEGACY_NAMES = {
    "ingredient_id_registry.csv": "성분ID.csv",
    "ingredient_matches.csv": "연결결과.csv",
    "ingredient_match_candidates.csv": "연결후보.csv",
    "paper_screening.csv": "논문_선별.csv",
    "paper_exclusions.csv": "제외목록_논문.csv",
    "paper_review_sample.csv": "논문_보류표본.csv",
    "paper_search_ingredients.csv": "논문_검색성분.csv",
    "combo_evidence_candidates.csv": "조합근거_후보.csv",
    "combo_evidence_ai_review.csv": "조합근거_AI검토.csv",
    "regulation_unmatched.csv": "규제_미연결.csv",
    "regulation_summary.csv": "규제_판정요약.csv",
    "regulation_exclusions.csv": "제외목록_규제.csv",
    "mx_match_candidates.csv": "멕시코_연결후보.csv",
    "product_exclusions.csv": "제외목록_제품.csv",
    "product_unmatched_ingredients.csv": "제품_미연결성분.csv",
}


EXTRA_ARTIFACTS = {
    "mx_source_review.csv",
    "mx_source_evidence.csv",
    "ad_source_current_review.csv",
    "ad_document_current_review.csv",
    "paper_original_review.csv",
    "ingredient_source_review.csv",
    "ingredient_source_evidence.csv",
    "combo_fulltext_review.csv",
    "ad_source_pages.csv",
    "ad_rule_review.csv",
    "combo_direct_review.csv",
    "ingredient_identity_review.csv",
    "mx_identity_review.csv",
    "regulation_unlinked_review.csv",
    "paper_attribution_audit.csv",
    "regulation_coverage.csv",
    "data_review_policy.csv",
    "jp_name_review_evidence.csv",
    "jp_name_review.csv",
    "jp_name_review_issues.csv",
    "jp_ingredient_match_candidates.csv",
    "jp_regulation_candidates.csv",
    "jp_regulation_extraction_audit.csv",
    "paper_reference_audit.csv",
    "paper_efficacy_candidates.csv",
    "regulation_document_pages.csv",
    "regulation_extraction_candidates.csv",
    "regulation_table_blocks.csv",
}


def artifact_path(name):
    """새 결과는 영어 이름으로 저장한다."""
    if name not in LEGACY_NAMES and name not in EXTRA_ARTIFACTS:
        raise ValueError(f"등록하지 않은 중간 결과: {name}")
    return OUT / name


def resolve_read_path(path):
    """영어 파일을 우선하고, 없으면 같은 폴더의 기존 한글 파일을 읽는다."""
    if path.exists():
        return path
    legacy = LEGACY_NAMES.get(path.name)
    return path.with_name(legacy) if legacy else path
