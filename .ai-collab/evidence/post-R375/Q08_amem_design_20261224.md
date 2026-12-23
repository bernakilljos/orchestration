# Q08 A-MEM/FlexA-Mem — 기존 DB 매핑 비과금 독립 설계 (2026-12-24 02:26 · 소스 변경 없음)

> 판정 R798 P1 «기존 DB/FTS/RAG 의 관계·원본 보존·압축/복원·비용 기준 매핑 및 비과금 독립 설계는 진행 가능 · 검증된 기억이 없는 상태를 성공으로 계산하지 말 것 · 신규 DB/중복 RAG 금지 · 중복 보고 금지».
> 기준선 `Q08_amem_baseline_20261214.md`(부분 인정됨)는 다시 내지 않는다. 이 문서는 그 뒤 요구된 4기준 매핑만 · HEAD `19625152` · 운영 DB 는 읽기 전용(mode=ro)으로만 셈 · 외부 모델 호출 0.

## 1. 지금 실측 (12-24 · 읽기 전용)

| 항목 | 값 | 근거 |
|---|---|---|
| improvements 상태 | proposed 4 · verified 0 | improvement.db `GROUP BY status` |
| 기억 사이 연결(`superseded_by`) | 칸 있음 · 쓴 행 0 | `lib/improvement_db.py:63·290-293` (invalidate 만 씀) |
| 검색 | retrieval_log 2,350회(12-05~12-23) · 결과 반환 0 · est_tokens 합 0 | `:1236-1241` est = 반환 항목 JSON 길이/4 → 반환 0 이면 0 (결함 아님 · 검증 기억 0 의 결과) |
| 원본 | orca.db conversations 26,407 · decisions 2,992 · session_summary 126 · problem_solutions | 읽기 전용 조회 |
| FTS | improvement.db `improvements_fts`(fts5 · `:66`) 하나 · orca.db 에는 FTS 표 0 | sqlite_master |

→ «검증된 기억 0» 이므로 이 설계의 어떤 단계도 지금 효과를 성공으로 셀 수 없다 (판정 문구 그대로).

## 2. 4기준 매핑 (새 DB·새 RAG 없음)

| 기준 | A-MEM/FlexA-Mem 개념 | 기존 자산 (파일:줄) | 빈 곳 | 비과금 설계 |
|---|---|---|---|---|
| 관계 | 노트 사이 연결·갱신 | `superseded_by`(대체 1방향) · `ingest_problem_solutions` 증분 갱신(승격·강등·invalidated · `:344`) | «관련»(대체 아닌) 연결 칸 없음 · 대체 연결 실사용 0 | 지금은 **대체(superseded_by)만** 쓴다 · «관련» 연결을 둘 위치(새 칸 vs 기존 칸)는 정하지 않음 — `conditions` 에 id 를 적으면 FTS 검색 결과가 달라질 수 있다는 것은 [추정](측정 안 함) · verified 기억이 생긴 뒤 측정으로 정한다 · 주의: `:241-244` 재등록 거부는 **같은 제목·조건의 실패/롤백 개선이 있을 때만** — proposed·verified 끼리의 중복 노트는 지금 막지 않는다 (빈 곳) |
| 원본 보존 | 요약해도 원문 회수 | orca.db 는 `mode=ro` 로만 읽음(`:344` 독스트링) · verified 는 `after_ref='outcome:<id>:<지문>'` 로 원본 행을 가리킴(`verified_contract :255`) | session_summary → conversations 행 연결 칸 없음(session_id 단위만) | 원본 회수 단위 = session_id(이미 있음) · 행 단위 연결은 만들지 않음(대화 26k 행 재색인 = 중복 RAG) |
| 압축/복원 | 문맥 예산에 맞춰 접고 펼침 | session_summary(세션 요약 126) · 검색 결과는 k 개·필드 잘라 반환(`:1159`) | 복원 경로(요약→원문 펼침) 호출부 0 | 복원 = session_id 로 conversations 조회(읽기 전용) — 새 코드는 Q07 해제 뒤 · 지금은 계약만 |
| 비용 | 기억 주입 토큰·지연 | retrieval_log `ms`·`est_tokens`(`:1236`) | 실제 주입 토큰과 대조 없음 (est = 글자/4 추정) | 비용 판정은 est_tokens 를 **추정**으로만 표기 · 실제는 Q07 holdout 실행 때 세션 토큰 전후로 |

## 3. Q07 해제 뒤 측정 (지금 실행 안 함)
1. verified 기억이 1건 이상 생긴 뒤에만: 같은 질의 전후 반환 수·ms·est_tokens · 재검색 영향(`retrieval_log.applied/misapplied`)
   - 요청서 R798 «정확도·보존율·비용 실측» 정의: 정확도 = holdout 질의에서 맞는 verified 항목 반환 비율(applied 대 misapplied) · 보존율 = 압축(요약) 뒤 session_id 로 원문을 되찾았을 때 holdout 질문에 필요한 사실이 남은 비율 · 비용 = est_tokens(추정)와 실제 세션 토큰 전후 둘 다
2. 대체 연결: invalidate(superseded_by) 뒤 검색에서 옛 항목 제외 확인 (R797 롤백 계약 시험 `test_r797_rollback_contract_20261224` 과 같은 방식)
3. holdout 은 Claude 생성 금지 (R797 판정 그대로)

## 4. 하지 않는 것
- 새 DB·새 FTS·벡터 저장소·Mem0 · 외부 모델 호출 · 운영 DB 쓰기 · 기준선 재제출

정정 (12-24 02:27 설계 검증): `:243` 오독(일반 중복 방지로 씀 → 실패/롤백 한정) · 근거 없는 «기각» → [추정]·보류 · 요청서 정확도·보존율 정의 누락 → 3절 추가

미검증: 2절 설계 전부 실행 전 · 1절 실측만 [확인].
