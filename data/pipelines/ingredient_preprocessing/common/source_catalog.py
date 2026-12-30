"""성분 처리와 출처만 갱신하는 처리기가 같은 목록을 사용한다."""

from .paths import ROOT, latest, relative


def source_rows(paths=None):
    if paths is None:
        paths = [
            relative(latest(ROOT / name))
            for name in (
                "식약처_원료성분",
                "식약처_사용제한원료",
                "식약처_사용제한원료_나라별",
                "성분사전_KCIA",
                "CosIng",
            )
        ]
    return [
        ["MFDS_INGR", "식약처 화장품 원료성분", paths[0]],
        ["MFDS_LIMIT", "식약처 사용제한 원료", paths[1]],
        ["MFDS_LIMIT_NATION", "식약처 사용제한 원료 나라별", paths[2]],
        ["KCIA_DICT", "대한화장품협회 성분사전", paths[3]],
        ["COSING", "EU CosIng 부속서", paths[4]],
        ["UK_LEGIS", "영국 1223/2009 부속서 (legislation.gov.uk)", "국가별규제"],
        ["MX_DOF", "멕시코 DOF 2010 고시와 2014 개정", "국가별규제"],
        ["US_CFR", "미국 21 CFR (eCFR XML)", "국가별규제"],
        ["ASEAN_ACD", "ASEAN 화장품 지침 부속서", "국가별규제"],
        ["GOOGLE_TRENDS", "Google Trends (SerpApi)", "GoogleTrends"],
        ["OBF", "Open Beauty Facts", "OpenBeautyFacts"],
        ["EUROPEPMC", "Europe PMC 논문", "EuropePMC"],
    ]
