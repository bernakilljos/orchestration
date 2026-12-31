---
name: route_dispatch
description: AI 라우팅 판단 — 작업 특성·단가·quota 로 Claude 모델·Codex·Gemini 중 선택 (Codex 위임은 사용자 명시 때만 · R337)
---

---
> **Codex Routing SoT (2026-10-16 외부 감사 결과)**: `.claude/rules/execution-contract.md § 4` 가 SoT. 이 파일은 **참조·세부 적용 지침** 만 담는다. 충돌 시 execution-contract 가 우선.
>
> **SoT 요약 (R337 2026-11-20)**: Codex 위임 = 사용자가 Codex 를 명시했을 때만 자동.
> 그 밖의 신호(여러 파일 동시 수정 · 큰 구현 · 반복 패턴 · 독립 코드 리뷰 · 대량·마이그레이션)는 **고려 신호**일 뿐 자동 위임 아님 —
> execution-contract § 7 의 5축(규모·의존성·쓰기 충돌·위험·비용)과 지시서 작성·대기·재검증 비용을 따져 메인 직접이 빠르면 직접 한다 (숫자만으로 위임 X).
---


# route_dispatch — AI 라우팅 · 판단 (Opus 우선)

> **분류:** `route_` (라우팅/판단 계열)
> **모델 이름**: 이 문서는 등급(Opus·Sonnet·Haiku·Fable)만 적는다. 실제 판은 `.claude/config/ai-registry.yaml` 이 정한다 — 확인: `python .claude/scripts/route.py --task-type design`
> **참조 plugin:** `.claude-plugin/plugin.json` → `entry_points.task_route`

## 목적

Claude Opus 를 기본으로 쓴다(1M 컨텍스트, 생각하기 기본 켜짐, prompt caching).
Codex/Gemini 는 특정 조건 (quota 소진, budget cap, 특수 특성) 에서만 호출. 사용자에게 AI 선택 묻지 않음.

---

## Step 1: 사전 조건 확인 (Budget + Quota)

모든 라우팅 결정 전에 **SQLite 상태 확인**:

```bash
python .claude/scripts/route.py --status            # 예산 차단 여부, AI 별 한도 상태 (정본 = 상태 DB 의 budget·quota)
python .claude/scripts/route.py --check <모델 이름>  # 0 = 써도 됨, 1 = 막힘
```

**IF breaker_tripped=1**: 신규 태스크 시작 금지 (진행 중 태스크만 마무리).
**IF quota exceeded**: 해당 AI 스킵, 다음 우선순위로.

---

## Step 2: 태스크 특성 판단 (자동 분류)

입력 분석 — 다음 중 하나 이상 포함 시:

| 신호 | 분류 | 라우팅 |
|------|------|--------|
| "설계", "아키텍처", "리팩토링", "왜", "어떻게" | **DESIGN** | Opus |
| 3개 이상 파일 걸친 작업 | **LARGE_SCOPE** | Opus (1M 기본) |
| "애매", "결정", "트레이드오프", "비교" | **DECISION** | Opus |
| 재시도 (retry_count > 0) | **RETRY** | Opus 재분석 |
| **Opus 가 같은 task 2회 fail** | **MYTHOS** | **Fable (/effort mythos)** |
| **생각하기를 꺼야 하는 코드** | **OPUS_COMPAT** | registry 의 fallback Opus 중 끄기를 받는 판 (최근 Opus 는 끌 수 없어 400 error) |
| **"fable 5", "mythos", "최고 모델"** | **MYTHOS** | **Fable 직통** |
| **Dynamic Workflows orchestrator (수십~수백 subagent)** | **MYTHOS** | **Fable** |
| **8h+ long-running autonomy / vision-heavy** | **MYTHOS** | **Fable** |
| <200줄 구현, 버그 수정 | **SMALL** | Sonnet 또는 Haiku |
| 검증·리뷰·요약 | **VERIFY** | Haiku (기본) |
| 1M+ 문서 리서치 | **RESEARCH** | Gemini Flash |

---

## Step 3: 라우팅 결정 (우선순위 순)

```text
IF budget.breaker_tripped:
  WAIT (저절로 풀리지 않음 · route.py --reset-breaker 로 풀 때까지)

IF MYTHOS:
  # Path 2 자동 승격 또는 사용자 명시
  result = check_fable_gate()  # route.py --check <Fable 모델 이름>
  IF result.ok:
    IF estimated_cost_usd >= 5.0:
      ASK USER (돈이 나가는 일 · complete-output.md)
    CLAUDE_FABLE + /effort mythos
  ELIF result.cap_ok == 0 OR weekly_ok == 0:  # 일 USD cap 또는 계정 주간 Fable 비중 50% 도달 (신규 호출 전 route.py --fable reserve)
    NOTIFY user (cost critical) → fallback CLAUDE_OPUS
  ELSE:
    fallback CLAUDE_OPUS (quota/budget 차단)

IF DESIGN OR DECISION:
  CLAUDE_OPUS (thinking 은 adaptive · effort 로 조절)
  + prompt_caching(system + CLAUDE.md + route_dispatch 3줄)

IF LARGE_SCOPE AND token_estimate < 800k:
  CLAUDE_OPUS (1M context 활용)

IF token_estimate >= 800k (프로젝트 분할 필요 · 1M 창 한도 — 위임 기준 아님):
  IF USER_NAMED_CODEX AND quota.codex_ok:   # R337: Codex 는 사용자 명시 때만 · 아니면 Opus 로 나눠 처리
    task-instruction.md → codex-auto (워커 최대 2 · orca-workers-config)
    THEN Opus 보완
    THEN Haiku 검증
  ELIF quota.gemini_ok:
    Gemini Flash (1M+ 네이티브)
    THEN Opus 최종 검증
  ELSE:
    WAIT (quota backoff)

IF VERIFY:
  IF quota.haiku_ok:
    CLAUDE_HAIKU (검증 기본자)
    IF fail: → Opus 재검증
  ELIF quota.gemini_ok AND token_estimate >= 500k:
    Gemini (초장문 검증)
  ELSE:
    Opus fallback

IF RESEARCH (1M+ 리서치):
  IF quota.gemini_ok:
    Gemini Flash (네이티브 1M)
  ELSE:
    Opus (1M 기본, 분할 불필요)

IF SMALL:
  IF quota.sonnet_ok:
    Claude Sonnet
  ELSE:
    Haiku
  THEN Haiku 기본 검증

DEFAULT (ambiguous):
  CLAUDE_OPUS (판단 역할)
```

---

## Step 4: 생각하기 깊이 (effort)

최신 Claude 는 생각하기가 기본으로 켜져 있고 `budget_tokens` 를 보내면 400 error 다. 깊이는 `effort` 로 조절한다. 다음 중 하나라도 맞으면 `high` 이상:

- 태스크 타입 = DESIGN, DECISION, RETRY
- 파일 3개 이상 동시 분석
- 이전 Sonnet/Haiku 시도 실패
- 설명에 "복잡", "엣지케이스", "성능 최적화" 포함

**금지**: 단순 템플릿 채우기, 한 파일 1줄 수정에 높은 effort 쓰기.

---

## Step 5: Prompt Caching 전략

**3단계 캐시**:

1. **System Block** (5분 TTL, ephemeral):
   - System prompt + CLAUDE.md + route_dispatch 이 파일
   - 모든 Claude 호출에서 재사용 (quota 관점 90% 절감)

2. **Project Context** (1시간 TTL):
   - 프로젝트 구조 (plugin.json, SPEC.md, 핵심 파일)
   - DESIGN/LARGE_SCOPE 태스크에서 재사용

3. **Session State** (캐시하지 않음 · 매번 DB 조회):
   - quota 상태, SQLite 메트릭, 워커 heartbeat
   - 모든 라우팅 재계산 전 새로고침

**비용 계산**: 상태 DB 의 `metrics` 에 기록하고 단가는 `.claude/scripts/lib/pricing.py` 를 쓴다.

---

## Step 6: 24/7 자동화 규칙 (Orca Auto)

### Heartbeat (모든 워커)

- 상태는 상태 DB 의 `workers` 테이블, 점검은 `.claude/scripts/worker-health.sh`
- `session` 테이블: Claude Code 세션 heartbeat
- Stale 감지 (5분 이상 갱신 없음): 워커 자동 종료 (orphan 방지)

### Quota Backoff (지수 대기)

감시 스크립트(watchdog.py)가 한도에 걸린 워커를 다시 띄울 때:
```text
1차 재시도: 10분 대기
2차: 20분
3차: 40분
4차+: 2시간 cap
```

위 대기는 상태 DB 의 `workers.quota_backoff_until` 에 적힌다(계산은 `.claude/scripts/lib/backoff.py`).
AI 별 한도 기록(`quota` 테이블)은 늘어나지 않는 고정 시간이다: router.py 2시간, haiku-validate.py 1시간. 직접 풀기: `route.py --clear-quota <ai>`

### Budget Breaker

일일 비용 한도 도달 시:
```text
budget.breaker_tripped = 1  → 상태 DB 의 budget 테이블
신규 태스크 시작 금지
진행 중 태스크 마무리 허용
지출 합계는 UTC 자정에 0 으로 돌아가지만 차단은 저절로 풀리지 않는다 → route.py --reset-breaker
```

---

## Step 7: 금지 사항

1. **사용자에게 AI 묻지 않기** — 자동 결정
2. **생각하기 낭비** — 단순 작업에 높은 effort 금지
3. **task-instruction.md 없이 Codex 호출** — 필수 조건
4. **한도 상황에서 task done/ 이동** — 절대 금지 (진도 위장)
5. **SQLite 무시하고 파일 플래그만 보기** — 항상 DB 먼저 확인
6. **Prompt caching 없이 Claude API 호출** — 정책 위반
7. **Codex/Gemini 리뷰 자동 승인** — Claude 승인 필수

---

## Step 8: 기존 호환성 (Fallback)

- `codex-auto.bat`, `gemini-auto.bat` 워커 시스템 유지
- `task-instruction.md` 포맷 그대로
- `.claude/tasks/` 구조 유지

### 원래 경로 대비 변경

| 상황 | 예전 | 지금 |
|------|-------------|----------|
| SMALL | Claude (Sonnet) | Sonnet 또는 Haiku (Thinking 불필요) |
| LARGE | Codex (워커 최대 2) | Opus 1M context (800k 초과는 분할 · Codex 는 사용자 명시 때만 · R337) |
| DESIGN | Claude (Opus) | **Opus + thinking (자동)** |
| VERIFY | Gemini | **Haiku 기본 → 실패 시 Opus** |

---

## 참조

- Quota·Budget: `.claude/scripts/route.py --status` · `--set-daily-limit` · `--reset-breaker`
- Worker heartbeat: `.claude/scripts/worker-health.sh`
- Extended thinking 가이드: `docs/upgrade-analysis-2026-04-19.md`
- Prompt caching 전략: `docs/architecture-patterns.md` § 패턴 3
