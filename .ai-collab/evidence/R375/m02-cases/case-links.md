# M02 사례별 근거 연결 (2026-12-14 · 판정 아님)

656·668 판정: «actual_output 이 커밋 단위 공통 파일 목록·보고자 요약이라 첫 제출별 실제 출력/시험 nodeid/재개 이력 연결 부족 · 14건과 A 는 UNKNOWN · 자동 키워드 판정 금지».
→ 구현자(Claude)는 F/A/R 을 정하지 않는다 (`judgement: null` 유지). 판정자가 원문을 바로 대조하도록 사례마다 아래를 연결했다 (`case-links.json` · 생성 `build_case_links.py <kit>` · 재현 가능).

| 필드 | 뜻 | 출처 |
|---|---|---|
| instruction_origin.review_line / review_commit | 그 사례 지시 원문이 처음 나온 R375.md 줄과 그 줄을 넣은 검토 커밋 | review_items_seen 원문 앞 40자 정확 일치 · `git log -S` |
| first_submission / first_submission_reported | 첫 제출 커밋과 당시 보고 원문 | cases.json · state review_items_done |
| identifiers | 지시 원문 안 코드 식별자 (점·밑줄 이름 6자 이상) | 원문 |
| later_review_lines_candidates | 지시 줄 이후 같은 식별자 2개 이상 든 검토 줄 (**후보** · 재지적인지는 판정자가 원문으로) | R375.md |
| first_submission_test_nodeids | 첫 제출 커밋이 바꾼 시험 파일 안 식별자가 든 시험 함수 | git show --name-only |

요약: 20/20 지시 원문 줄 연결 · 이후 후보 줄 있음 4사례(02·03·17 등) · 시험 nodeid 연결 11사례 · 식별자 0 인 사례(08·14·15·16)는 후보·nodeid 자동 연결 불가 = 판정자 원문 대조 필요 (UNKNOWN 유지).
한계: 식별자 일치는 연결 후보일 뿐 판정 근거가 아니다 · 원문 대조로만 F/R 확정.
