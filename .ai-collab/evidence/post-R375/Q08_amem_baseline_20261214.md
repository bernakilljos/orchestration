# Q08 — A-MEM·FlexA-Mem 기존 기억 연결·압축 비교 Baseline
**Post-R375 Roadmap Q08 · 2026-12-14 조사**

---

## 1. 기존 메모리 시스템 현황

### 1.1 Core Storage (orca.db — 운영 정본)
| 테이블 | 행 수 | 용도 |
|---|---|---|
| `problem_solutions` | [확인] 32 | 세션별 문제·해결·명령·파일·카테고리·검증 여부·점수 |
| `conversations` | [확인] 2551 | 사용자-Claude 턴별 대화 (role·content) |
| `session_summary` | [확인] 41 | 완료 세션 요약·키 결정·소요시간·모델 |
| `other (metrics·file_audit·decisions…)` | [확인] 2048+ | 성능·감사·결정 이력 |

**상태**: orca.db 는 운영 정본 · SoT · 스키마 변경 금지 (approval 경계)

### 1.2 개선 DB (improvement.db — R375 신설 계약)
| 항목 | 상태 |
|---|---|
| **파일 위치** | [확인] `.claude/state/improvement/improvement.db` |
| **현재 존재 여부** | [확인] **없음** (baseline 이므로 정상) |
| **스키마** | [확인] 준비됨 (`improvement_db.py` 의 _DDL · _MIGRATIONS v1~v6) |
| **테이블** | [확인] measurements · improvements · improvements_fts · retrieval_log · received_files · meta |
| **설계 계약** | [확인] 측정(24) · 개선(25) · 지식(30~43) · RAG 검색(14~16) |

### 1.3 메모리 파일 (로컬 프로젝트별)
| 위치 | 개수 | 용도 |
|---|---|---|
| `~/.claude/projects/C--work---.../memory/` | [확인] 312 | 프로젝트별 로컬 메모리 (규칙·피드백·이슈) |
| `.claude/state/rule-index/` | [확인] 존재 | lookup-rule.py 의 TF 인덱스 (chromadb 옵션) |
| `orca.db.conversations · session_summary` | [확인] 2592 행 | 대화·세션 이력 (검색 대상) |

---

## 2. 기존 기억 주입·검색·유지 메커니즘

### 2.1 양방향 주입 (기본 구조)

#### **읽기** (다음 세션 UserPromptSubmit 시 자동)
| 파일 | 용도 | 대상 |
|---|---|---|
| `inject_experience.py` (hook) | [확인] top 3 경험 · problem_solutions 에서 tier 기반 필터 | systemMessage 에 «검증완료/근거/후보» 명시 |
| `lookup_history.py` (hook) | [확인] 이전 대화·세션 요약·문제 해결책 조회 (3+3+3) | conversations · session_summary · problem_solutions |
| (신규) improvement.db 주입 | [추정] top 2 «검증된» 개선 추가 (R375 계약) | «조건 일치/미기록» 표시 |

#### **쓰기** (세션 종료 시 자동)
| 파일 | 용도 | 대상 |
|---|---|---|
| `save_solution.py` (Stop/SessionEnd hook) | [확인] 커밋 기반 문제·해결·명령·파일 자동 캡처 | orca.db.problem_solutions |
| (신규) improvement_db.record_measure | [확인] 성능·토큰·검증 결과 기록 | improvement.db.measurements |
| (신규) improvement_db.ingest_problem_solutions | [확인] orca.db → improvement.db 증분 갱신 (§ 30) | improvements 테이블 · 자동 등급 (tier) |

### 2.2 현재 RAG 검색 (기본)

| 도구 | 대상 | 방식 | 성능 |
|---|---|---|---|
| `lookup-rule.py` | .claude/rules · .claude/scripts · memory/*.md | [확인] TF (TextRank) · chromadb fallback (옵션) | [확인] 보조 조회수 0.5초 타임아웃 |
| orca.db FTS (내재) | conversations · problem_solutions | [확인] LIKE %keyword% (범위 쿼리) | [확인] 기본 (임베딩 X) |
| (신규) improvement.db FTS5 | improvements (improvements_fts) | [확인] BM25 + env·version 가산점 | [미확인] 실제 성능 (새 DB) |

### 2.3 현재 중복 제거·정리

| 항목 | 상태 |
|---|---|
| `problem_solutions` 중복 | [확인] problem_hash 로 감지 (save_solution.py · R375 83~87차) |
| improvements 중복 | [확인] source_ref 로 감지 (improvement_db.py · 여러 출처 1회만) |
| 메모리 파일 중복 | [확인] memory_validity (lookup-rule.py · 원본/대체 추적) |
| 측정 데이터 중복 | [확인] event_id 로 멱등 (improvement_db.record_measure · 2026-12-05 R375) |

---

## 3. A-MEM 기능 (메모리 관계·연결) 매핑

### A-MEM 개념
메모리 간 관계(릴레이션)를 명시적으로 저장·관리하여 맥락 연쇄 추적.

| A-MEM 기능 | 기존 구현 | 상태 |
|---|---|---|
| **노트 생성 (속성 포함)** | problem_solutions (id·problem·solution·category·verified·score·session_id…) | [확인] 기존 orca.db 의 11+ 칼럼 |
| **링크 생성 (메모리→메모리)** | — | [미확인] 별도 `memory_links` 테이블 없음 · 현재는 session_id/origin_session 으로 간접 추적만 |
| **이웃 갱신 (한 메모리 변경 시 연결된 것 업데이트)** | — | [미확인] 미구현 · problem_solutions 변경 시 관련 개선도 갱신 로직 없음 |
| **링크 쿼리 (경로 추적)** | — | [미확인] 의존성 그래프 없음 · SQL JOIN 으로만 가능 |
| **관계 타입** (예: `depends_on`, `supersedes`, `similar_to`) | 부분: `superseded_by` (improvements), `source_ref` (improvements) | [부분] 2가지만 · 더 세부 타입 필요 |

### A-MEM 필요 근거
- **현상**: 한 세션의 해결책이 다음 세션의 개선 판정에 미치지 못함 (problem_solutions → improvements 의 간접 흐름만)
- **개선 필요**: 명시적 링크 + 이웃 갱신으로 순환 참조 방지 · 신뢰도 전파 (예: "이 개선이 그 해결책을 참고했다" 기록)

---

## 4. FlexA-Mem 기능 (동적 압축·복원) 매핑

### FlexA-Mem 개념
메모리 크기 제약 하에서 중요도 기반 압축·필요 시 복원.

| FlexA-Mem 기능 | 기존 구현 | 상태 |
|---|---|---|
| **압축 레벨 정의** (L1~L3: 요약만/헤더만/0) | — | [미확인] 없음 · problem_solutions 는 항상 풀 텍스트 저장 |
| **중요도 계산** (access frequency · verification · recency) | [확인] hit_count · verified · apply_count · last_hit_ts | [확인] 기존 orca.db 에 거의 모두 있음 |
| **자동 압축 트리거** (메모리 크기 임계값) | — | [미확인] 없음 · prune 은 명시 호출만 (improvement_db.py) |
| **복원 경로** (압축된 메모리 → 풀 텍스트) | — | [미확인] 없음 · 압축이 없어서 복원도 없음 |
| **보존 주기** (일반 30일 / 중요 무한) | [확인] cleanup-pollution.sh · 30일+ 오래된 로그 정리 | [부분] 메모리 자체는 보존 · 로그만 정리 |

### FlexA-Mem 필요 근거
- **현상**: 메모리 볼륨 증가 (312 로컬 메모리 + orca.db 2592 행 + 측정값 증가)
- **개선 필요**: 중요도별 tiered storage · 검색 성능 유지 · 스토리지 효율

---

## 5. 현재 측정 항목 (improvement_db.measurements 준비 중)

| 측정 항목 | 단위 | 대상 | 상태 |
|---|---|---|---|
| **검색 적중률** (retrieval_log · returned/recommended 비율) | % | improvement.db 쿼리 | [확인] retrieval_log.returned·recommended 추적 계획 |
| **토큰 소비** (systemMessage 주입 텍스트) | token | 프롬프트 · improvement/experience 주입 | [확인] _clean() 으로 길이 상한 (MAX_TEXT=4000) · 토큰 미계산 |
| **지연시간** (inject·lookup 훅 실행시간) | ms | 프롬프트 훅 | [확인] wall_sec · task_sec 분리 |
| **중복률** (같은 문제 2회 이상 저장) | % | problem_solutions · improvements | [확인] problem_hash · source_ref 로 감지 가능 |
| **보존 기간** (메모리 생성 → 최후 조회 시간) | day | 모든 메모리 | [확인] created_at · last_hit_ts · verified_at |

---

## 6. 측정 계획 (Q08 비교를 위한)

### 6.1 비교 대상
1. **현재** (기존 orca.db + problem_solutions 양방향)
2. **A-MEM** (관계 테이블 추가 · 이웃 갱신)
3. **FlexA-Mem** (압축 레벨 L1/L2 · 자동 트리거)

### 6.2 측정 메트릭 (holdout 소스 고정)
| 지표 | 계산식 | holdout |
|---|---|---|
| **검색 정확도** (P@1·P@5) | returned_top_1 / 총_조회 | improvement.db.retrieval_log 후행 20 조회 |
| **검색 토큰** | 주입된 systemMessage 길이 × 평균 토큰/char | 같은 프롬프트 × 3 모드 |
| **조회 지연** (hook 실행시간 · ms) | wall_clock 측정 | 100회 반복 |
| **중복률** | (중복 감지 행) / 전체 | 같은 세션 × 10 반복 |
| **보존율** (메모리 보존/폐기) | 조회 없음 · 7일+ 경과 여부 | 임의 10개 메모리 |

### 6.3 Holdout 선택 기준
- **고정 대상**: improvement.db 가 존재한 이후 1개월 측정 (변동 최소화)
- **중복 최소화**: 테스트용 별도 프롬프트 집합 (실제 업무 오염 X)
- **신뢰도**: 적어도 20회 반복 (통계 유의)

---

## 7. 현재 상태 요약

| 항목 | 상태 | 근거 |
|---|---|---|
| **기존 메모리 양방향 작동** | [확인] | orca.db + problem_solutions + inject·lookup·save hooks 작동 |
| **improvement.db 준비** | [확인] | improvement_db.py 스키마 v1~v6 · 계약 문서화 |
| **A-MEM (관계 연결)** | [미확인] | 별도 링크 테이블·이웃 갱신 로직 미구현 |
| **FlexA-Mem (압축)** | [미확인] | 압축 레벨·자동 트리거 미구현 · prune 은 명시 호출만 |
| **RAG 검색** (rule·memory) | [확인] | lookup-rule.py TF + chromadb 옵션 |
| **RAG 검색** (improvement) | [확인] | improvement.db FTS5 BM25 준비 · 아직 미사용 |
| **측정 체계** | [부분] | hit_count · verify · apply 등 필드 존재 · 종합 대시보드 미구현 |

---

## 8. 다음 단계 (Post-Q08)

### Q09: A-MEM 구현
- [ ] `memory_links` 테이블 (source_id · target_id · rel_type · weight)
- [ ] `improve_improvements.py update_neighbors` 함수 (한 행 변경 시 연결 행 갱신)
- [ ] 순환 참조 방지 (DFS 경로 감지)

### Q10: FlexA-Mem 구현
- [ ] 압축 레벨 L1(요약) / L2(헤더) / L3(0)
- [ ] 중요도 점수 (hit·verify·recency 가중치)
- [ ] 자동 압축 트리거 (크기 또는 시간)
- [ ] 복원 경로 (압축된 텍스트 → DB 조회)

### Q11: 비교 측정
- [ ] 2개월 데이터 수집 (holdout 고정)
- [ ] P@1·P@5 · 토큰 · 지연시간 · 중복률 계산
- [ ] A-MEM vs FlexA-Mem vs 기존 대비 개선율

---

## 개정 이력
- **2026-12-14**: baseline 작성 (Q08 현황 조사)
