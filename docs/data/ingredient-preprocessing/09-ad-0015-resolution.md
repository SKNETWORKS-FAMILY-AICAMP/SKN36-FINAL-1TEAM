# FC-AD-0015 처리

2026-12-30. 보류된 광고 규칙 한 건만 원문을 재확인했다.

- NPRA Part 8의 5쪽 오른쪽 열에 말레이시아의 여드름·트러블 예방·관리·감소 예시가 있다. 왼쪽 열은 치료·치유·중단 표현을 다룬다. [NPRA 원문](https://www.npra.gov.my/images/Guidelines_Central/Guidelines_on_Cosmetic/Annex_I_part_8-GUIDELINE_FOR_COSMETIC_CLAIMS.pdf).
- ASEAN 협정 Article 7은 주장에 국가별 통제가 적용되고 효능 근거가 필요함을 명시한다. 따라서 ASEAN 예시만으로 말레이시아의 법적 금지라고 단정하지 않았다. [ASEAN 협정](https://asean.org/wp-content/uploads/2024/11/Agreement-on-the-ASEAN-Harmonized-Cosmetic-Regulatory-Scheme.pdf).
- 제품별 실증·광고 문맥을 확인하지 않은 범용 자동 허용 규칙으로는 부적합하므로 `approve=N`으로 내부 적용에서 제외했다. 이 결정은 법적 금지 또는 사람의 허용 승인이 아니다. 검수자는 AI이며 `review_status=auto`다.
- 원문의 `judgement=사용 가능 예시`, 국가 MY, 인용문, 출처와 `needs_check=Y`는 보존했다. 기존 다른 89개 행은 바꾸지 않았다.
- 현재 결정 상태는 89개 승인·1개 적용 제외·보류 0개다. 모든 90개가 허용 승인된 것은 아니다. 국가·제품·실증 조건을 갖춘 별도 규칙은 추후 다시 검토할 수 있다.

코드는 N을 검수표에서도 `EXCLUDED_FROM_APPLICATION`으로 표시한다. 재실행 시 N을 보존하며 금지 규칙으로 전환하지 않는다. 새 JSON 결정 기록과 결과 CSV는 저장소 밖에 두고 코드·문서만 Git에 올린다.
