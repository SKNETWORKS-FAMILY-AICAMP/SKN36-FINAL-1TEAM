# 멕시코 후보와 광고 규칙 원문 대조

2026-12-30. 이전 원문 확인 변경은 `d12fc7300172f419a3e35fad72418678a845517e`로 커밋·푸시했다. 같은 `docs/192-data-ingredient-followup` 브랜치에서 아래 작업을 이어갔다. 아래 내용은 그 이후 진행한 멕시코·광고 원문 확인 변경이다.

## 멕시코

후보 표 341행 전체를 DOF의 구역·항목 번호·개정 출처에 대조했다. 이 중 성분 ID 후보가 있는 것은 272행, 없는 것은 69행이다. 공식 DOF 2010·2014 문서를 다시 받아 보관 원문과 바이트가 같음을 확인했다. 이는 해당 공표 문서의 일치 확인이며 이후 개정이 전혀 없다는 법적 판단은 아니다.

| 결과 | 행 수 | 의미 |
|---|---:|---|
| BILINGUAL_NAME_CAS_SUPPORTED | 36 | DOF 명칭/화학명 블록, EU 스페인어·영어 동일 항목, 단일 CAS, 마스터 명칭을 함께 대조 |
| PUBCHEM_SYNONYM_CAS_SUPPORTED | 13 | DOF 명칭/화학명 블록과 PubChem 동의어·마스터 명칭·단일 CAS가 일치 |
| NAME_SUPPORTED_MASTER_CAS_MISSING | 8 | 명칭 지지는 있지만 마스터 CAS가 비어 있음 |
| GROUP_SCOPE_REQUIRED | 81 | 염·유도체·혼합물·둘 이상의 물질을 한 ID로 대체하지 않음 |
| CAS_SCOPE_REVIEW_REQUIRED | 17 | 마스터 또는 대조 자료의 CAS 집합 차이·복수 CAS 확인 필요 |
| CROSS_SOURCE_CAS_CONFLICT | 1 | Anthracene oil의 이름과 순수 anthracene CAS 문제. 기존 보류 유지 |
| IDENTITY_UNRESOLVED | 116 | 엄격한 원문 명칭·CAS 대조로 동일성을 지지하지 못함 |
| NO_CANDIDATE | 69 | 기존 표에 ID 후보 없음 |

최종 지지 49행은 승인 완료가 아니다. 초기에 CAS가 하나 겹치는 응답까지 포함하면 지지 66행이었으나, 복수 CAS가 섞인 동의어와 복수 물질 규정을 재검토해 보류로 돌렸다. 후보의 `approve`는 모두 원래대로 유지했다. 승인은 원래 `mx_match_candidates.csv`에 사람이 기록하며, 검수표의 approve는 원본 복사값이다.

PubChem은 중복 이름을 합쳐 219개를 조회했고 210개 응답을 확보했다. 9개는 조회 결과가 없었으며 물질 부재나 금지를 의미하지 않는다. 기탁자가 제공한 동의어는 보조 근거로만 사용한다. 여러 CAS가 같이 있으면 하나만 일치해도 동일성 지지로 분류하지 않는다. [PubChem API 명세](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest), [이용·요청 제한](https://pubchem.ncbi.nlm.nih.gov/docs/programmatic-access).

EU 자료는 명칭 확인용이다. 2026-05-18 통합일의 스페인어·영어 문서를 받았고, 언어별 기술 리비전은 각각 041.002·041.001이다. 항목 번호와 CAS가 서로 맞는 행만 이름 대조에 사용했다. 문서 전체가 언어 간 동일하다고 가정하지 않았고 EU의 금지·허용·농도 조건을 멕시코에 적용하지 않았다. 정규화는 악센트·공백·대시 표기만 다루며 위치 번호·염·원료 부위를 생략하지 않는다.

원문: [DOF 2010](https://dof.gob.mx/nota_detalle_popup.php?codigo=5143790), [DOF 2014](https://dof.gob.mx/nota_detalle_popup.php?codigo=5335505), [EU 스페인어](https://eur-lex.europa.eu/legal-content/ES/TXT/?uri=CELEX:02009R1223-20260518), [EU 영어](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02009R1223-20260518).

## 광고 규칙

공식 광고 원문 12개를 다시 받았다. 11개는 기존 파일과 바이트가 같고, 영국 CAP 웹페이지는 파일 내용이 다르지만 인용문 6개가 모두 존재했다. 웹페이지 바이트 변경만으로 규칙 개정 여부를 판단하지 않았다.

- 광고 규칙 90개 모두 재수집본에서 인용문을 확인했다. 71개는 텍스트, 인도네시아 19개는 원문 해시가 같은 OCR 쪽을 재사용했다.
- 일반 인용 확인 86개와 국가별 표현·범위 문맥 4개를 나눴다. 병행 작업의 커밋 `5736816`에서 광고 89개 사람 승인·1개 보류가 기록된 것을 확인하고 최신 데이터를 다시 읽었다. `94762ac`의 조합 직접 후보 8건 제외도 보존했다. 이번 처리기는 승인값을 만들거나 바꾸지 않았다.
- 말레이시아 5쪽, 인도네시아 16쪽, 태국 피부 제품·미백·여드름 표의 허용/불가/조건 열을 이미지로 확인했다. 인용문이 있다는 사실만으로 화면용 차단·허용 규칙을 확정하지 않는다.
- ASEAN 협정 Article 7은 주장을 국가별 통제 대상으로 규정하고, 지침은 최종·한정적인 권위로 보지 말라고 명시한다. 4건은 ASEAN 문구를 모든 국가에 일률 우선 적용해 해결하지 않고, 국가별 문구·제품·겉 징후와 생리 작용·관리와 치료의 차이를 남겼다. [ASEAN 협정](https://asean.org/wp-content/uploads/2024/11/Agreement-on-the-ASEAN-Harmonized-Cosmetic-Regulatory-Scheme.pdf), [지침](https://www.npra.gov.my/images/Guidelines_Central/Guidelines_on_Cosmetic/Annex_1_Part_8_.pdf).
- 말레이시아 최신 수집 FAQ도 화장품 주장 검토에 Part 8을 안내한다. [NPRA 2025 FAQ](https://www.npra.gov.my/~npraweb/easyarticles/images/users/1277/FAQ/FAQ-USAIK-iklan.docx.pdf). 이 자료로 국가 간 법적 우선순위나 개별 광고 허용을 자동 결정하지 않는다.
- 미국 FTC는 건강 효능 주장에 관한 근거 지침이다. 일반 미용 표현 전부에 인체 RCT를 일률 요구하는 규칙으로 확대하지 않는다.

현재 공식 배포본의 존재·인용·문맥을 확인한 것이며, 모든 개정·하위 규정·판례·국가별 집행까지 검토한 것은 아니다. `legal_currentness_complete=N`을 유지한다. 최신 승인 89개와 적용 제외 `FC-AD-0015`, `needs_check=Y` 4개도 그대로다. 문맥 주석 4개가 모두 사람 미승인이라는 뜻은 아니다.

## 파일과 재실행

| 파일 | 행 수 | 내용 |
|---|---:|---|
| mx_source_review.csv | 341 | 후보 원본·입력/마스터 지문·DOF 항목 위치/조건·대조 결과 |
| mx_source_evidence.csv | 111 | 이중 언어 또는 PubChem 대조 근거와 원문 해시 |
| ad_source_current_review.csv | 90 | 인용 페이지·재수집본 해시·국가별 적용 범위·기존 승인 복사값 |
| ad_document_current_review.csv | 12 | 광고 출처별 재수집·파일 일치 결과 |

새 자료는 데이터 폴더의 `mx_ad_review_sources/2026-12-30/` 및 `mx_pubchem_sources/2026-12-30/`에 저장한다. 모든 원문·응답·결과 CSV는 Git 밖에 둔다. 공식 배포본 수집 실패도 inventory.json에 남긴다. 후보가 둘 이상이거나 자료가 없다고 이름·CAS를 추정하지 않는다.

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only mx_source_review ad_source_current
```

입력 파일과 inventory.json이 있어야 재현된다. 신뢰하지 않는 호스트·수집 폴더 밖 경로·해시 불일치는 중단한다. 원문이 없는 새 데이터에서는 해당 검수를 생략한다. 성분 마스터·ID 등록부·규제 판정·원 후보와 승인값은 변경하지 않는다.

## 검증과 남은 일

테스트 55개·Ruff 통과. 실제 자료 복사본에서 실행하고 `--check` 파일 변경 0개를 확인했다. 기존 표는 그대로이며 새 검수표만 추가했다.

멕시코의 명칭/CAS 지지 49개도 DOF 조건과 사람 승인을 확인해야 한다. CAS 결측 8개, 군 범위 81개, CAS 범위 17개, 출처 충돌 1개, 동일성 미확인 116개, 후보 없는 69개는 추가 작업이다. 광고 `FC-AD-0015`(말레이시아 여드름 예방 표현)는 이후 적용에서 제외했으며([09 문서](09-ad-0015-resolution.md)), 국가별 적용을 다시 검토하려면 조건을 갖춘 별도 규칙이 필요하다. 새 검수표의 검수자는 AI이고 `review_status=auto`다.
