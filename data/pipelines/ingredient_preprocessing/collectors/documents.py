# ruff: noqa: E501  (긴 한국어 안내 문구)
"""eCFR과 공식 주소가 확인된 규제·광고 원문을 받아 그대로 저장한다.

python -m data.pipelines.ingredient_preprocessing.collectors.documents --check   저장하지 않고 주소가 열리는지만 확인
python -m data.pipelines.ingredient_preprocessing.collectors.documents           수집. 이미 받은 파일은 건너뛴다
"""

import datetime
import gzip
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request

from ..common.files import record
from ..common.paths import ROOT, relative

UK = "https://www.legislation.gov.uk/"
CELLAR = "http://publications.europa.eu/resource/celex/"
DOF = "https://dof.gob.mx/nota_detalle_popup.php?codigo="
TH = "https://cosmetic.fda.moph.go.th/media.php?id="
MHLW = "https://www.mhlw.go.jp/"
ECFR_PARTS = [2, 73, 74, 81, 82, 250, 310, 700, 701, 710, 720, 740]

# (폴더, 나라, 파일 이름, 주소)
REGULATIONS = [
    ("EU", "EU_1223-2009_consolidated_20260518.xhtml", CELLAR + "02009R1223-20260518"),
    ("EU", "EU_2023-1545.xhtml", CELLAR + "32023R1545"),
    ("EU", "EU_2024-996.xhtml", CELLAR + "32024R0996"),
    ("EU", "EU_2025-877.xhtml", CELLAR + "32025R0877"),
    ("EU", "EU_2026-78.xhtml", CELLAR + "32026R0078"),
    ("EU", "EU_2026-909.xhtml", CELLAR + "32026R0909"),
    *[
        ("GB", f"UK_1223_annex_{n}.xml", f"{UK}eur/2009/1223/annex/{n}/data.xml")
        for n in ["II", "III", "IV", "V", "VI"]
    ],
    ("GB", "UK_SI_2025-901.xml", UK + "uksi/2025/901/made/data.xml"),
    ("GB", "UK_SI_2026-23.xml", UK + "uksi/2026/23/made/data.xml"),
    ("GB", "UK_SI_2026-109.xml", UK + "uksi/2026/109/made/data.xml"),
    (
        "US",
        "M020_order_OTC000039.pdf",
        "https://www.accessdata.fda.gov/drugsatfda_docs/omuf/Order/OTC000039_Final_Administrative_Order062026.pdf",
    ),
    (
        "US",
        "M020_order_OTC000008.pdf",
        "https://www.accessdata.fda.gov/drugsatfda_docs/omuf/Order/FinalAdministrativeOrderOTC000008-PABATrolamine.pdf",
    ),
    (
        "US",
        "PL117-328_MoCRA.htm",
        "https://www.govinfo.gov/content/pkg/PLAW-117publ328/html/PLAW-117publ328.htm",
    ),
    ("JP", "MHLW_cosmetic_standard.pdf", MHLW + "content/000491511.pdf"),
    ("JP", "MHLW_notification15_appendix.pdf", MHLW + "content/001305716.pdf"),
    ("MX", "DOF_2010_acuerdo.html", DOF + "5143790"),
    ("MX", "DOF_2014_modificacion.html", DOF + "5335505"),
    (
        "ASEAN",
        "ASEAN_annex_II.pdf",
        "https://asean.org/wp-content/uploads/2026/07/Annex-II-Release_22nd-June-2026-clean.pdf",
    ),
    (
        "ASEAN",
        "ASEAN_annex_III.pdf",
        "https://asean.org/wp-content/uploads/2026/07/Annex-III_Release_22nd-June-2026-clean.pdf",
    ),
]
ADVERTISING = [
    ("EU", "EU_655-2013_claims.xhtml", CELLAR + "32013R0655"),
    (
        "JP",
        "JP_efficacy_56.html",
        "https://www.pref.osaka.lg.jp/o100100/yakumu/shinsa/hyou1-4.html",
    ),
    (
        "ASEAN",
        "ASEAN_claims_guideline.pdf",
        "https://www.npra.gov.my/images/Guidelines_Central/Guidelines_on_Cosmetic/Annex_1_Part_8_.pdf",
    ),
    (
        "ID",
        "BPOM_3_2022.pdf",
        "https://standar-otskk.pom.go.id/storage/uploads/9fafd640-6c8b-4853-ae1f-9a2f9255db46/PerBPOM-No.-3-tahun-2022.pdf",
    ),
    ("TH", "TH_FDA_ad_guide.pdf", TH + "932880783562121216"),
    ("TH", "TH_FDA_claims_summary.pdf", TH + "800988851710599168"),
    ("TH", "TH_FDA_efficacy_wording.pdf", TH + "937611084607660032"),
]


# 2026-12-30 추가: 빠졌던 광고 규정, ASEAN 전체 부속서, M020 현행 본문, 성분사전
KCIA = "https://kcia.or.kr/cid/"
REGULATIONS += [
    (
        "ASEAN",
        "ASEAN_annexes_all.pdf",
        "https://file.go.gov.sg/annexes-of-the-asean-cosmetic-directive.pdf",
    ),
    (
        "US",
        "M020_sunscreen_monograph_current.pdf",
        "https://www.accessdata.fda.gov/drugsatfda_docs/omuf/monographs/OTCMonograph_M020-SunscreenDrugProductsforOTCHumanUse.pdf",
    ),
]
ADVERTISING += [
    (
        "GB",
        "CAP_code_section12.html",
        "https://www.asa.org.uk/type/non_broadcast/code_section/12.html",
    ),
    (
        "GB",
        "CAP_code_section03.html",
        "https://www.asa.org.uk/type/non_broadcast/code_section/03.html",
    ),
    (
        "MX",
        "Reglamento_LGS_publicidad.pdf",
        "https://www.gob.mx/cms/uploads/attachment/file/1043419/10._Reglamento_de_la_Ley_General_de_Salud_en_Materia_de_Publicidad.pdf",
    ),
]
DICTIONARY = [
    ("KR_KCIA", "표준화명칭목록.pdf", KCIA + "files/" + urllib.parse.quote("표준화명칭목록")),
    ("KR_KCIA", "명칭변경목록.pdf", KCIA + "files/" + urllib.parse.quote("명칭변경목록")),
]

# 2026-12-30 추가: 베트남 화장품 관리 통지. 통합본은 2025년 개정(34/2025)이 반영되기 전 판이라 둘 다 받는다.
REGULATIONS += [
    (
        "VN",
        "BYT_06-2011_consolidated.pdf",
        "https://datafiles.chinhphu.vn/cpp/files/vbpq/2021/09/07byt.pdf",
    ),
    (
        "VN",
        "BYT_34-2025_amendment.pdf",
        "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/34-byt.pdf",
    ),
]

# 2026-12-30 추가: ASEAN 회원국의 국가별 원문. 싱가포르·필리핀은 자동 접속을 막아 직접 저장한다.
NPRA = "https://www.npra.gov.my/images/Guidelines_Central/Guidelines_on_Cosmetic/"
REGULATIONS += [
    (
        "ID",
        "BPOM_25_2025_ingredients.pdf",
        "https://peraturan.bpk.go.id/Download/395521/peraturan-bpom-no-25-tahun-2025.pdf",
    ),
    (
        "TH",
        "Cosmetic_Act_BE2558.pdf",
        "https://catalog.fda.moph.go.th/dataset/1e51956a-5718-4aa9-8b23-076349ed1856/resource/35d6af88-02a2-4003-a964-d8e3800c39ba/download/-..-2558.pdf",
    ),
    (
        "MY",
        "NPRA_cosmetic_guidelines_main.pdf",
        NPRA + "GUIDELINES_FOR_CONTROL_OF_COSMETIC_PRODUCTS_IN_MALAYSIA.pdf",
    ),
    ("MY", "NPRA_part7_labelling.pdf", NPRA + "Annex_I_part_7-COSMETIC_LABELING_REQUIREMENTS.pdf"),
]
ADVERTISING += [
    ("MY", "NPRA_part8_claims.pdf", NPRA + "Annex_I_part_8-GUIDELINE_FOR_COSMETIC_CLAIMS.pdf"),
    (
        "MY",
        "NPRA_part10_advertisement.pdf",
        NPRA + "Annex_I_part_10-_Guideline_for_Cosmetic_Advertisement.pdf",
    ),
]

# 2026-12-30 추가: 예전 원본데이터에는 있고 이번에 빠졌던 문서
MHLW = "https://www.mhlw.go.jp/file/06-Seisakujouhou-11120000-Iyakushokuhinkyoku/"
REGULATIONS += [
    ("MX", "NOM-141_labelling.html", "https://dof.gob.mx/nota_detalle_popup.php?codigo=5269348"),
    ("JP", "MHLW_medicated_cosmetics_actives_2008.pdf", MHLW + "yakuyou_kounou_1.pdf"),
    ("JP", "MHLW_standard_and_quasidrug_QA_2014.pdf", MHLW + "kesyou_bugai_QA1_4.pdf"),
]
ADVERTISING += [
    (
        "MX",
        "COFEPRIS_self_check_guide.pdf",
        "https://www.gob.mx/cms/uploads/attachment/file/965369/GU_A_AUTOVERIFICACI_N_COSMETICOS.pdf",
    ),
]

# 2026-12-30 추가: 후생노동성 페이지에 게시된 Q&A(2021)와 특정 성분 강조 표시 통지(2025)
REGULATIONS += [
    (
        "JP",
        "MHLW_standard_QA_2021.pdf",
        "https://www.mhlw.go.jp/content/keshouhinbugaihinQA030325.pdf",
    ),
]
ADVERTISING += [
    (
        "JP",
        "MHLW_highlighted_ingredient_notice_2025.html",
        "https://www.mhlw.go.jp/web/t_doc?dataId=00tc9762&dataType=1&pageNo=1",
    ),
]

# 2026-12-30 추가: 베트남 광고 규정. 09/2015 의 화장품 부분은 03/2026 으로 폐지돼 받지 않는다.
ADVERTISING += [
    (
        "VN",
        "Advertising_Law_consolidated_2025.pdf",
        "https://congbaocdn.chinhphu.vn/CongBaoCP/VanBan/2025/8/45976/58538-1-20251243-124488-vbhn-vpqh.pdf",
    ),
    (
        "VN",
        "Decree_342-2025_advertising.pdf",
        "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/342-ndcp.signed.pdf",
    ),
    (
        "VN",
        "Circular_03-2026_repeal.pdf",
        "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/02/03-byt.pdf",
    ),
]


def open_url(url):
    headers = {"User-Agent": "Mozilla/5.0 (document-collector)"}
    if url.startswith(KCIA):
        headers["Referer"] = KCIA  # 없으면 오류 문구만 돌아온다
    if url.startswith(CELLAR):
        headers |= {"Accept": "application/xhtml+xml", "Accept-Language": "eng"}
    if "/versioner/v1/full/" in url:
        headers |= {"Accept": "application/xml", "Accept-Encoding": "gzip"}
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90)


def ecfr_jobs():
    with open_url("https://www.ecfr.gov/api/versioner/v1/titles.json") as response:
        titles = json.load(response)["titles"]
    date = next(t["up_to_date_as_of"] for t in titles if t["number"] == 21)
    base = f"https://www.ecfr.gov/api/versioner/v1/full/{date}/title-21.xml?"
    jobs = [
        ("국가별규제", "US", f"21cfr_part{p}_{date}.xml", f"{base}part={p}", date)
        for p in ECFR_PARTS
    ]
    jobs.append(
        ("국가별규제", "US", f"21cfr_201.327_{date}.xml", f"{base}part=201&section=201.327", date)
    )
    return jobs


def all_jobs():
    jobs = [("국가별규제", c, n, u, "") for c, n, u in REGULATIONS]
    jobs += [("광고표현", c, n, u, "") for c, n, u in ADVERTISING]
    jobs += [("성분사전_KCIA", c, n, u, "") for c, n, u in DICTIONARY]
    try:
        jobs += ecfr_jobs()
    except (OSError, ValueError, KeyError, StopIteration) as error:
        print(f"eCFR 기준일 확인 실패: {type(error).__name__}. eCFR은 건너뜁니다")
    return jobs


def problem(name, data):
    """받은 내용이 원문이 아닌 것 같으면 까닭을 돌려준다."""
    if len(data) < 2000:
        return "내용이 너무 짧음 (차단·오류 화면 가능)"
    if name.endswith(".pdf") and not data.startswith(b"%PDF"):
        return "PDF가 아님"
    return ""


def main():
    check = "--check" in sys.argv
    today = datetime.date.today().isoformat()
    failed = []
    jobs = all_jobs()
    for index, (top, country, name, url, basis) in enumerate(jobs, 1):
        label = f"[{index}/{len(jobs)}] {top}/{country}/{name}"
        target = ROOT / top / today / country / name
        if not check and target.exists():
            continue
        try:
            with open_url(url) as response:
                if response.headers.get("Content-Encoding") == "gzip":
                    with gzip.GzipFile(fileobj=response) as unzipped:
                        data = unzipped.read(4096) if check else unzipped.read()
                else:
                    data = response.read(4096) if check else response.read()
        except (OSError, ValueError) as error:
            failed.append(name)
            print(f"{label}: 실패 {type(error).__name__} {getattr(error, 'code', '')}")
            continue
        reason = problem(name, data)
        if reason:
            failed.append(name)
            print(f"{label}: 확인 필요 - {reason}")
            continue
        if check:
            print(f"{label}: 열림")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            now = datetime.datetime.now().isoformat(timespec="seconds")
            record(
                [
                    top,
                    country,
                    relative(target),
                    url,
                    "",
                    now,
                    basis or "원문에서 확인 필요",
                    1,
                    1,
                    "국가별 확인 필요",
                    "sha256=" + hashlib.sha256(data).hexdigest(),
                ]
            )
            print(f"{label}: 저장 {len(data):,}바이트")
        time.sleep(1)
    print("끝." if not failed else f"직접 확인할 것 {len(failed)}건: {', '.join(failed)}")


if __name__ == "__main__":
    main()
