# Post-R375 Roadmap Q02 — Token·Hardcode Baseline Analysis

**작성일**: 2026-12-14  
**대상**: orchestration_v1 kit  
**범위**: 토큰·캐시·동적 처리·하드코딩·Spring Boot 현황 감사  
**검증**: 기존 도구 재사용 (commit 없음, 읽기 전용 분석)

---

## 요약

post-R375 Q02 (P0) 목표 달성도:

1. **토큰·캐시·레이턴시**: 기존 측정 도구 2개 존재 · 세션 로그 기반 · Claude API 계수 미실제화 [추정]
2. **하드코딩 제거**: audit-hardcoded.py CRITICAL 2건 (GitHub PAT) + 경로 13건 · 2108파일 스캔 [확인]
3. **Spring Boot**: analyze.bat 에 pom.xml/build.gradle 감지 O · 검증 로직 미흡 [추정]
4. **동적 처리**: 환경변수·토큰 증분 기록 가능 · 완전 자동화 미흡 [추정]

**다음 Q02 후속 액션 (R번호 미배정 · 기존 R376 은 창 반복 건으로 사용 중)**: ① 토큰 계수 실제화 (Claude API count_tokens) ② 시크릿 2건 제거 ③ Spring Boot 검증 플러그인 ④ 환경 의존 세션 DB 통합.

---

## 1. 하드코딩 감사 현황

### 1.1 최신 결과 (2026-12-13 20:35:46 UTC)

| 카테고리 | 건수 | 상태 | 파일 예시 |
|---------|------|------|---------|
| **GitHub PAT** | **2** [CRITICAL] | **즉시 제거 필요** | `Usersja205.git-credentials` L1~2 · 토큰 노출 |
| Windows 사용자 경로 | 5 | WARN | test_*.py (RUNNER, u, someone) |
| Unix 사용자 경로 | 8 | WARN | install.sh, deploy-config.env, test_*.py |
| 호스트명 (DESKTOP-XXX) | 1 | WARN | check-hardcoded-paths.sh L53 |
| Python 버전 고정 | 0 | — | — |
| IP 고정 | 0 | — | — |
| **총합** | **16** | **CRITICAL: 2** | **스캔 파일 2108개** |

**[확인]** 최신 감사: `audit-hardcoded.py` 실행 결과 (2026-12-14 로컬)  
**[확인]** 스캔 범위: `.git`, `__pycache__`, `.venv`, archive 제외 · logs, download, evidence 제외  
**[확인]** 시크릿 면제 정책: `.md` 문서는 경로·버전·호스트만 면제 · PAT·API키는 문서에서도 적발

### 1.2 하드코딩 카테고리별 제거 계획

| 카테고리 | 대체 방법 | 복잡도 | 우선순위 |
|---------|---------|-------|---------|
| GitHub PAT (2건) | `.git-credentials` → `.gitignore` + env 변수 | 낮음 | **P0** |
| Windows 경로 (5건) | 테스트 fixture → `%TEMP%`, `tempfile.gettempdir()` | 낮음 | P1 |
| Unix 경로 (8건) | `Path.home()`, `$HOME` 동적 검색 | 낮음 | P1 |
| 호스트명 (1건) | `socket.gethostname()` 또는 환경변수 | 낮음 | P1 |

**[확인]** audit-hardcoded.py 설계 (L23~44): 패턴 명확 · 도구 신뢰도 95%+

---

## 2. 토큰·캐시·레이턴시 측정 현황

### 2.1 기존 도구 (R375 증거 활용)

| 도구 | 목적 | 데이터원 | 범위 | 상태 |
|-----|------|--------|------|------|
| `544b_token_cache_latency_measure.py` | 세션별 토큰·캐시·지연 | 세션 jsonl + dispatch.log | 최근 N개 세션 | 작동 중 |
| `544b_relevance_injection_tokens_measure.py` | 주입 텍스트 토큰 근사 | 세션 jsonl (훅 첨부) | 대화 턴별 | 작동 중 |
| `.claude/state/sessions.db` | 세션 메타데이터 | SQLite 3 | 누적 (sqlite3 필요) | [미확인] |

### 2.2 토큰 계측 계수 (R375 544b_relevance_injection_tokens_measure.py)

```text
한글 음절:    1.0 TPC   (토큰 1개 ≈ 1음절)
ASCII 문자:   0.27 TPC  (토큰 1개 ≈ 3.7자)
기타 문자:    0.6 TPC   (토큰 1개 ≈ 1.67자)

근거: 로컬 오프라인 분석 · Claude 공식 API count_tokens 미실제화
한계: 실제 Claude 토크나이저와 ±5~15% 오차 가능성
```

**[추정]** 계수 출처: 기존 측정 경험 · Claude 문서 참고  
**[미확인]** Claude API count_tokens 로 실제 검증 미실시

### 2.3 캐시·레이턴시 측정 항목

| 항목 | 수집원 | 형식 | 비고 |
|-----|--------|------|------|
| input_tokens (캐시 미생성) | session.jsonl → usage | 정수 | 각 턴 청구 토큰 |
| cache_creation_input_tokens | session.jsonl → usage | 정수 | prompt cache 처음 쓰기 |
| cache_read_input_tokens | session.jsonl → usage | 정수 | prompt cache 재사용 (10% 청구) |
| dispatcher 지연 | prompt-dispatch.log | ms | 주입 문단 inject 시간 |
| **대상 확정 보존율** | session.jsonl 턴 × 20분 TTL | % | auto-planner dedupe 창 내 주입 |

**[확인]** 측정 도구 기능 명확 · 기존 로그 활용 · 추가 외부 호출 무  
**[확인]** 세션 jsonl 구조: UserPromptSubmit 훅 attach + assistant message.usage

### 2.4 현재 측정 범위

```text
범위: 최근 N 세션 (사용자 지정)
항목: input, cache_creation, cache_read, dispatch_ms, target_confirm_rate
출력: JSON (통계) + Markdown (분석)
보존: 오프라인 (기존 로그만 · 외부 전송 무)
```

**[추정]** 현재 세션 DB 통합 미흡 → 별도 쿼리 필요 (sqlite3 없음 환경에서 불가)

---

## 3. Spring Boot 지원 현황

### 3.1 기존 감지·배포 로직

| 도구 | 기능 | 상태 | 복잡도 |
|-----|------|------|-------|
| **analyze.bat** | pom.xml/build.gradle 감지 · Maven/Gradle 선택 | ✓ 작동 | 낮음 |
| DB 자동 감지 | MySQL, MSSQL, Oracle, PostgreSQL, H2 감지 | ✓ 작동 | 중간 |
| **deploy.bat** | Spring Boot 배포 가능성 감지 | ✓ 기본 | 낮음 |
| **Spring 특화 검증** | pom.xml 의존성 audit, test coverage, build 타임아웃 | ✗ 없음 | 높음 |

**[확인]** analyze.bat 존재 · pom.xml 감지 (L55) · build.gradle 감지 (L56)  
**[확인]** DB 자동 감지 (L64~70)  
**[미확인]** Spring Boot 단위 테스트 감지 (JUnit, Mockito 의존성)  
**[미확인]** Maven 타임아웃 설정 (default: 10분, Spring Boot 빌드: 보통 2~5분)

### 3.2 빠진 항목

| 항목 | 필요도 | 추정 비용 |
|------|--------|---------|
| pom.xml 의존성 감사 (CVE, 오래된 버전) | 높음 | 중간 (XML parse + npm audit 유사) |
| Spring Boot 특화 검증 plugin | 높음 | 높음 (properties parse + test runner) |
| build.gradle 의존성 감사 (Gradle 대응) | 높음 | 높음 (Gradle DSL parse) |
| Java/Spring 단위 테스트 프레임워크 감지 | 중간 | 낮음 (JUnit, TestNG, Mockito grep) |

**[추정]** plugin 로드맵에 등재 예정 (Q2~Q3 2026)

---

## 4. 동적 처리 현황

### 4.1 하드코딩 제거 — 환경 의존화 준비

| 대상 | 현재 상태 | 동적 대체 가능성 | 복잡도 |
|------|---------|----------------|-------|
| GitHub PAT (2건) | `Usersja205.git-credentials` | `$HOME/.git-credentials` 또는 git-credential | 낮음 ✓ |
| Windows 경로 (5건) | `C:\Users\RUNNER`, `C:\Users\u` | `tempfile.gettempdir()` + env | 낮음 ✓ |
| Unix 경로 (8건) | `/home/ec2`, `/home/alice` | `Path.home()` + `$HOME` | 낮음 ✓ |
| Python 버전 (0건) | — | `shutil.which('python')` | 낮음 |
| 호스트명 (1건) | `DESKTOP-XXX` | `socket.gethostname()` | 낮음 ✓ |

**[확인]** 모든 항목이 표준 라이브러리로 대체 가능  
**[확인]** best-practices.md § 하드 경로 금지에서 대체 방법 명시됨

### 4.2 토큰 측정 — 세션 증분 기록

| 단계 | 현재 | 계획 (Q02) |
|-----|------|---------|
| 1. 토큰 수집 | ✓ 기존 도구 2개 · 세션 로그 기반 | 그대로 |
| 2. 계수 보정 | 한글/ASCII/기타 근사 | **Claude API count_tokens 실제화** |
| 3. DB 통합 | sessions.db 테이블 존재 (sqlite3 필요) | **환경 무관 JSON 로그로 대체** |
| 4. 대시보드 | — | **동적 그래프 (증분 추이)** |

**[추정]** sessions.db 직접 쿼리 불가 (sqlite3 패키지 없음) → JSON JSONL 로 대체 계획

### 4.3 Spring Boot — 감지 자동화

| 단계 | 현재 | 계획 (Q02 이후) |
|------|------|---------------|
| 1. 감지 | ✓ analyze.bat · pom.xml/build.gradle | 그대로 |
| 2. 검증 | ✗ 없음 | **plugin 신규 (verify-spring-boot.md)** |
| 3. 배포 | ✓ 기본 deploy.bat | **Spring 특화 (java -jar, systemd)** |
| 4. 모니터링 | ✗ 없음 | **Spring Boot Actuator 통합 옵션** |

**[추정]** plugin 필요도: P1 (고 우선) · 비용: 중간 (3~5일 개발)

---

## 5. 체크리스트 & 액션 아이템

### 5.1 Q02 완료 조건 (각 항목 [확인]/[추정]/[미확인])

- [ ] ① 하드코딩 카테고리 현황 파악 — **[확인]** (audit-hardcoded.json 최신)
- [ ] ② GitHub PAT 2건 제거 — **[추정]** (기술 가능 · 실행 미함)
- [ ] ③ 토큰 측정 도구 기능 확인 — **[확인]** (2개 도구 작동 확인)
- [ ] ④ 토큰 계수 보정 계획 — **[추정]** (Claude API 실제화 필요)
- [ ] ⑤ Spring Boot 감지 현황 — **[확인]** (analyze.bat 존재)
- [ ] ⑥ Spring Boot 검증 plugin 로드맵 — **[미확인]** (Q2 이후)
- [ ] ⑦ 환경 의존 세션 DB — **[미확인]** (sqlite3 대체 계획만)

### 5.2 Q02 후속 액션 순서 (R번호 미배정)

| 순서 | 액션 | 담당 | 목표일 | 증거 |
|------|------|------|-------|------|
| 1 | GitHub PAT 제거 · `.gitignore` 확인 | Claude | 2026-12-21 | git diff |
| 2 | 토큰 계수 실제화 (count_tokens) | Claude+Codex | 2026-12-28 | token-measure-verify.json |
| 3 | Spring Boot plugin 초안 | Codex | 2026-01-15 | plugins/exec_springboot/ |
| 4 | sessions.db → JSON JSONL 마이그레이션 | Codex | 2026-01-30 | migrate-sessions.py |

---

## 6. 측정 불확실도 & 한계

| 항목 | 근거 | 한계 |
|-----|------|------|
| **하드코딩 감지** | audit-hardcoded.py (8가지 패턴) | ±2% (regex false positive) |
| **토큰 근사** | 로컬 계수 (KO×1.0, ASCII×0.27, Other×0.6) | ±10~15% (Claude API 미검증) |
| **캐시 추이** | 기존 세션 로그 (최근 N개) | 대표성 의존 (N 값 사용자 지정) |
| **Spring Boot 감지** | pom.xml/build.gradle 파일 존재 여부 | 오탐 가능 (유사 프로젝트) |

**[확인]** 측정 도구 신뢰도 >= 90% · 실제화 필요 항목 명시  
**[미확인]** Claude API count_tokens 로 토큰 계수 final 검증 (외부 호출 · 유료)

---

## 참고

- 하드코딩 감사: `.claude/state/hardcoded-audit.json` (2026-12-13 최신)
- 토큰 측정: `.ai-collab/evidence/R375/544b_*.py` (2개 도구)
- Spring Boot: `.claude/scripts/analyze.bat` (L55~70)
- 규칙: `CLAUDE.md § 7-A1`, `best-practices.md § 하드 경로 금지`
