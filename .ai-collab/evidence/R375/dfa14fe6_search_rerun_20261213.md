# R375 dfa14fe6 — 검색 평가 재실행 (12-13 · 개선 후)

## 요약 (Before/After)

| 항목 | A0 (12-04 기준) | A0 (12-13 현재) | 상태 |
|------|---|---|---|
| **P@1** | 0.000 | 0.375 | ✅ **개선됨** |
| **MRR** | 0.000 | 0.375 | ✅ **개선됨** |
| **결과 0건 질의** | 24/24 | 16/24 (원본 JSON A.modes 대조 · 서브에이전트 초안 17 정정) | ✅ **회수 증가** |
| **latency p50 (ms)** | 0.685 | 1.289 (A1 1.144) | ⚠️ 오버헤드 |
| **latency p95 (ms)** | 0.919 | 2.695 (A1 2.012) | ⚠️ 오버헤드 |
| **DB 행 수** | 28 | 32 | ➕ 신규 4개 |

## 1. 경험 검색 (A) 측정 결과

### A0 (실제 운영 스키마 — 열 없음)

**이전 (12-04)**: DB 에 `experience_type`, `apply_count` 열이 없어 SELECT 예외 → 아무 결과도 반환 X (P@1=0, MRR=0)

**현재 (12-13)**: 
- **Column-presence fallback 작동** ✅
  - `inject_experience.py` line 51-55: 열 유무 확인 후 NULL 또는 COALESCE 대체
  - `lookup_history.py` line 81-84: 동일 fallback
- **P@1 개선**: 0.0 → 0.375
- **MRR 개선**: 0.0 → 0.375  
- **반환 항목**: 0건 → 7개 (상위 5)
- **결과 0건 질의**: 24개 → 16개 (8개 질의에서 반환됨 · 원본 JSON 대조)

### A1 (참조: 복사본에 열만 추가한 상태)

동일하게 P@1=0.375, MRR=0.375 (A0과 같음 = fallback이 실제 스키마와 동일 처리 의미)

## 2. Improvement.db (미측정 범위)

| 항목 | 상태 |
|------|------|
| **파일 존재** | ❌ 없음 (PC에 미설치) |
| **테이블 목록** | [미측정] |
| **행 수** | [미측정] |
| **검색 경로에서 쿼리 여부** | [미측정] |

**근거**: 
- `.ai-collab/evidence/R375/dfa14fe6_search_eval_rerun_20261213.json` → `"improvement_db": "미측정(이 PC에 없음)"`
- Find 결과: `~/.claude/state/` 및 하위 폴더에 `improvement.db` 없음
- Grep `improvement.py` 에서 `problem_solutions` 만 쿼리 (improvement.db 미참조)

## 3. 오래된 경험 (Stale/Archived) 검증

### 필터링 코드 위치

| 파일 | 위치 | 조건 |
|------|------|------|
| `.claude/hooks/prompt/inject_experience.py` | line 55 | `WHERE ... NOT IN ('ARCHIVED','STALE')` if experience_type 열 있음 |
| `.claude/hooks/prompt/lookup_history.py` | line 84 | `AND ... NOT IN ('ARCHIVED','STALE')` if experience_type 열 있음 |

### 경계 시험 (5건 모두 PASS) [확인]

| 테스트 | 결과 | 의미 |
|--------|------|------|
| STALE 표시 행은 제외 | ✅ PASS | id 547 에 experience_type='STALE' 표시하면 검색 결과에서 제외 |
| 같은 세션 success → verified 아님 | ✅ PASS | 단일 세션 검증은 tier='evidence' (confirmed 아님) |
| 다른 세션 success + 근거 → verified | ✅ PASS | 독립 세션 + 근거 있으면 tier='verified' 승격 |
| 최근 fail 추가 → candidate | ✅ PASS | 중간 fail 발생 시 tier='candidate' 강등 |
| 다른 판(지문 다름) 미상속 | ✅ PASS | Fingerprint 다르면 과거 verified 상속 X |

**근거**: 측정 스크립트의 `run_a()` 함수 line 290-323, boundary_tests 항목별 실행 결과

## 4. DB 스키마 현황

| 항목 | 값 |
|------|-----|
| **행 수** | 32개 (이전 28 → +4개 신규) |
| **기존 열** | id, ts, session_id, problem, category, keywords, approach, solution, files_modified, commands_run, verified, reusable_score, problem_hash, hit_count, last_hit_ts |
| **누락 열** | experience_type, apply_count |
| **노출 가능 행** | 4개 (tier ≠ NULL: id 519, 547, 548) |
| **프로젝트 격리로 제외** | id 519 (본문에 'lottoclaude' 마커) |

## 5. 발견사항

### ✅ [확인] — Fallback 로직 작동

```python
# inject_experience.py line 53-55
ecol = "experience_type" if "experience_type" in have else "NULL"
acol = "COALESCE(apply_count, 0)" if "apply_count" in have else "0"
where = "WHERE (experience_type IS NULL OR experience_type NOT IN ('ARCHIVED','STALE'))" if "experience_type" in have else ""
```

**효과**: A0 이전 "0 결과" → 현재 "7개 반환" (P@1 개선)

### ⚠️ [추정] — 오버헤드 (열 유무 확인)

지연 증가 (p50/p95): A0 실제 스키마 0.685/0.919 → 1.289/2.695 ms (각 120표본 · p50 약 1.9배·p95 약 2.9배) · A1(열 추가 복사본) 1.144/2.012 ms — 원본 JSON A.modes[0]·[1] 대조 정정 (2026-12-15 · 종전 A1 값을 A0 로 표기)

**원인**: 매 호출마다 `PRAGMA table_info()` 실행 → 매칭 로직

### [미확인] — Improvement.db 역할

- 파일이 PC에 없어 직접 측정 불가
- 운영 호출 경로에서 improvement.db 쿼리 여부 불명 (코드 grep 미발견)
- Task: 별도 조사 필요 (improvement.db 스키마 · 테이블 · 쿼리 경로)

## 6. 미측정 범위

| 항목 | 상태 | 이유 |
|------|------|------|
| **Improvement.db 테이블** | [미측정] | 이 PC에 파일 없음 |
| **Improvement.db 행 수** | [미측정] | 이 PC에 파일 없음 |
| **Improvement.db 쿼리 여부** | [미확인] | grep 으로 호출 경로 미발견 · 코드 정적 분석 필요 |
| **오래된 경험 (expires, valid_until)** | [미확인] | DB 열 없음 · 코드에 필터 없음 (STALE/ARCHIVED만 있음) |

## 참고: 개선 전후 질의 샘플

### qa01: "git pull하고 전파해" (21개 정답)

| 모드 | 반환 (상위 1) | 정답 여부 |
|------|---|---|
| A0 이전 | (없음) | ❌ |
| A0 현재 | id 547 [evidence] | ✅ tier 있음 |
| A1 | id 547 [evidence] | ✅ (fallback과 동일) |

## 결론

1. **Column-presence fallback ✅ 작동**: 누락 열(experience_type, apply_count)에 대한 보정 성공
2. **A0 개선 ✅ 확인**: P@1 0 → 0.375 (7개 질의에서 반환)
3. **Stale/Archived 필터 ✅ 작동**: 경계 5/5 테스트 PASS
4. **Improvement.db 미측정**: 이 PC에 없어 별도 조사 필요
5. **오버헤드 발생**: 열 존재 확인으로 지연 증가 (A0 p50 1.289·p95 2.695 ms · 1~3ms 대 · 성능 향상 아님)
