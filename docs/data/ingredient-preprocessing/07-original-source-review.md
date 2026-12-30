# 원문 확인 후속 결과

2026-12-30. 기존 수정 18개 파일은 `12889da19b1e2fb59816f834d284bb8ca837d8ea`로 커밋·푸시했다. 같은 `docs/192-data-ingredient-followup` 브랜치에서 아래 원문 검토를 이어갔다. 아래 내용은 그 이후 진행한 원문 확인 변경이다.

## 완료

- 공식 Europe PMC·NCBI PMC XML 17편을 확보했다. 일시적인 시간 초과가 난 자료는 공식 NCBI XML API로 보완했다. 원본 응답은 저장소 밖 `original_review_sources/2026-12-30/`에 보관한다.
- 저자 누락 논문 10편 모두 원문에서 저자를 확인했다. `paper.csv` 15,602편 전부 저자가 있다. 논문 ID·제목·원문 해시·공식 수집 URL을 검증하고 빈 저자만 채웠다. 기존 저자·license·초록·논문 번호는 바꾸지 않았다.
- XML에서 저자 개인의 역할과 저자 그룹의 역할을 함께 확인했다. 편집자·참고문헌 저자는 가져오지 않는다. [NLM JATS 역할 명세](https://jats.nlm.nih.gov/articleauthoring/tag-library/1.4/element/contrib-group.html).
- 성분 연결 후보 126개를 수집된 CosIng 원문 행과 대조했다. 단일 CAS·INCI·정확한 명칭을 지지하는 17개, 군 범위 유지 40개, 다물질 행을 동일성 근거로 쓸 수 없는 10개, 추가 확인 59개로 정리했다. 처음 일치한 18개 중 오일·추출물을 함께 포함하는 1개를 범위 검토에서 제외해 최종 17개다.
- 기존 조합 직접 후보 8건에 해당하는 논문 7편의 관련 전문을 확인했다. 초록 단계 결과인 `combo_direct_review.csv`보다 최신 검토는 `combo_fulltext_review.csv`다.

## 조합 전문 검토

| 대상 | 원문에서 확인한 범위 | 처리 |
|---|---|---|
| Panthenol·Bisabolol | 합성법에 ethoxydiglycol을 추가한 SPB이며, 2% SPB 유화물·31명 시험 | 일반 두 성분 배합 근거로 확대하지 않음. AI 라벨 직접→제품 |
| Niacinamide·Salicylic Acid | 45명 자기 대조·4주 유화물 시험. 병렬 대조군 없음. 검토한 중재절에서 두 성분의 농도를 확정하지 못함 | 해당 제품에 한정한 결과 검토. 상승 효과·광고 허용으로 확대하지 않음 |
| Squalane·Vitamin E | 재료절은 공급사와 vitamin E만 제시. 특정 tocopherol 화학형·CAS를 확인하지 못함 | 특정 원료 ID의 쌍 근거로 승인 보류 |
| Carnosine·HPR | 여러 지질·계면활성제를 사용한 나노리포솜 전달체. HPR 2%·carnosine 1%는 제조 투입 조성 | 정제 후 최종 노출 농도로 간주하지 않음. 배경 인용문 교체 및 전달체 범위 확인 필요 |
| Kojic Acid·Tranexamic Acid | 경구 tranexamic acid와 외용 kojic acid를 사용한 증례 | 같은 화장품의 두 성분 배합 근거에서 제외 권고 |
| Quercetin·Titanium Dioxide | 피부암 관련 여러 나노 전달체를 다룬 서술형 리뷰 | 일반 두 원료 배합 근거에서 제외 권고 |
| Niacinamide·Vitamin E, 2건 | Polydatin을 포함한 세 성분과 미토콘드리아 질환 세포 연구 | 두 성분의 외용 피부 조합 근거에서 제외 권고 |

원문: [SPB](https://pmc.ncbi.nlm.nih.gov/articles/PMC13751618/), [Niacinamide·Salicylic Acid](https://pmc.ncbi.nlm.nih.gov/articles/PMC13898328/), [Squalane·Vitamin E](https://pmc.ncbi.nlm.nih.gov/articles/PMC12713435/), [Carnosine·HPR](https://pmc.ncbi.nlm.nih.gov/articles/PMC13119431/), [Kojic Acid·Tranexamic Acid](https://pmc.ncbi.nlm.nih.gov/articles/PMC12491772/), [Quercetin](https://pmc.ncbi.nlm.nih.gov/articles/PMC12949835/), [Polydatin·Nicotinamide·Vitamin E](https://pmc.ncbi.nlm.nih.gov/articles/PMC11851670/).

## 성분 원문 대조의 의미

CAS 불일치 10개는 CosIng III/242와 II/1397 등의 원문에서 여러 물질·염·수화물이 한 행에 묶인 경우였다. INCI 칸이 하나라도 CAS가 여러 개면 개별 물질의 동일성 근거가 되지 않는다. Trimethyl borate는 별도 II/1764 항목도 존재한다. 원문 파일·해시·부속서·항목 번호·화학명·INCI·CAS를 검수표에 남겼다.

단일 물질 지지 17개도 사람이 승인하기 전에는 합치지 않는다. 수집 시점의 명칭 대조이며 현재 법적 허용 여부를 판정한 것이 아니다. 성분 마스터·ID 등록부·규제 판정·기존 approve는 그대로 유지했다.

## 결과 파일과 재실행

데이터 폴더의 `전처리/`에 저장하며 Git에는 넣지 않는다.

| 파일 | 내용 |
|---|---|
| paper_original_review.csv | 공개 원문 17편의 저자·이용 조건 URL·원문 해시·검증 결과 |
| ingredient_source_review.csv | 성분 후보 126개 원문 대조 결과 |
| ingredient_source_evidence.csv | 해당 CosIng 원문 행과 해시·항목 번호 |
| combo_fulltext_review.csv | 조합 전문 검수 8건, 적용 범위·보류·제외 이유 |

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only combo_evidence paper_tables paper_originals combo_originals erd_review identity_sources
```

원문 XML과 inventory.json이 있어야 저자 보완·전문 검수를 재현한다. 파일이 변조되거나 ID·제목·해시가 다르면 적용을 중단한다. 수집 경로가 없는 새 데이터에서는 보완하지 않는다. 이용 조건 URL은 원문 정보이며 학습·RAG·화면 사용 승인값이 아니다.

테스트 49개·Ruff 통과. 복사본 실행에서 저자 10칸과 SPB AI 라벨 외 기존 논문·조합 값은 유지했다. 성분 마스터·등록부·규제·광고 승인값·제품·검색어 연결도 동일하다. `--check` 파일 미변경을 확인했다.

## 남은 일

멕시코 번역 후보 233개와 군 범위 38개·오일/CAS 1개, 성분 동일성 미확인 59개와 군 관계, 광고 문구의 현재 유효성·관할 우선순위, 일본·미국 M020·ASEAN 규제 적용 조건, 논문 효능 후보 및 사람 승인은 남아 있다. 이번 전문 확인으로 조합을 자동 승인하지 않았다.

이후 2026-12-30 사람 확인에서 조합 직접 후보 8건을 모두 제외했다(`approve=N`). 승인된 조합 근거는 0건이다.
