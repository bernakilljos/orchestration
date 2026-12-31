---
name: haiku-validator
description: Claude Haiku 격리 검증 워커 (실제 모델은 ai-registry.yaml). 가격은 pricing.py, prompt caching 사용. task-review-*.md 우선, 범용 task-*.md 가능.
---

# Haiku Validator Worker

## 개요

Claude Haiku(현재 판은 `ai-registry.yaml` 이 정함)를 기본 검증 워커로 사용. 빠르고 값싼 검증이 필요할 때 쓴다.

### 주요 특징

- **비용**: 단가는 `.claude/scripts/lib/pricing.py` 가 정본. 이 문서에 숫자를 적지 않는다
- **Caching**: 5분 TTL prompt caching. CLAUDE.md 와 시스템 프롬프트를 캐시해 반복 호출의 입력 비용을 줄인다
- **속도·정확도**: 이 kit 에서 Gemini 와 비교해 잰 값은 없다(미측정)

### 언제 사용

| 상황 | Haiku | Gemini |
|------|:-----:|:------:|
| 일반 코드 검증 |  **기본** | fallback |
| task 크기 < 100k 토큰 |  | X |
| 빠른 응답 필요 |  | X |
| 장문 검증 (500k+) | X |  |
| 이미지/비디오 | X |  |
| 예산 제약 있음 |  | X |

## 사용법

### 1. 워커 시작

```bash
# 설정된 워커 수로 시작 (기본 2개, .claude/orca-workers-config.json 에서 "haiku" 항목)
haiku-auto

# 4개 병렬로 시작
haiku-auto 4

# 단일 모드 (직렬, 테스트용)
haiku-auto 1

# 내부용: 단일 워커 #1 (haiku-auto.bat 에서 호출)
haiku-auto --child 1
```

### 2. 검증 대상 파일

워커가 자동으로 선택하는 순서:

1. **task-review-*.md** — 검증 전용 태스크 (최우선)
2. **task-*.md** — 일반 태스크 (그 다음)

### 3. 결과

검증 완료 후 다음 위치에 저장:

```text
docs/YYYY-MM-DD/
  └─ haiku-review-{task_name}.md
```

예시:

```markdown
# Validation Review

## Verdict
PASS

## Key Findings
- Function implements requirements correctly
- Error handling present for edge cases
- No security concerns detected

## Recommendations
- Consider adding docstring to public functions
- Performance is adequate for use case
```

## 내부 동작

### 1. Task Lock & Selection

- 각 워커는 `.claude/tasks/locks/{task_name}.lock` 파일로 atomic lock 수행
- 30분 이상 stale lock 자동 정리 (워커 crash 대비)
- SQLite 기반 task 상태 추적

### 2. Prompt Caching

```python
system = build_cached_system([
    {"text": "You are a rigorous validator...", "cacheable": True},
    {"text": "# CLAUDE.md\n...", "cacheable": True},
])
```

- CLAUDE.md + 시스템 프롬프트 → 5분 ephemeral cache
- 반복 호출 시 cache hit → 캐시된 입력은 `pricing.py` 의 `cache_read` 단가로 계산

### 3. 메트릭 기록

SQLite `.claude/state/orca.db` 에 자동 기록:

```sql
metrics (
  task_id, ai="claude-haiku", model_id=<ai-registry.yaml 의 현재 Haiku>,
  tokens_in, tokens_out,
  cost_usd, latency_ms, success, cache_hit, error_class
)
```

### 4. Quota 관리

Rate limit (429) 감지 시:

- 1시간 backoff 설정 (`.claude/state/orca.db` quota table)
- 해당 워커 자동 sleep (600초 주기 체크)
- 1시간 경과 후 자동 복구

## 제약

### 모델 한계

- **Context window**: `.claude/config/ai-registry.yaml` 의 `context_window` 가 정본. 넘으면 검증 실패로 기록되고 자동으로 넘어가지 않으니, 긴 자료는 처음부터 Gemini 에 맡긴다
- **이미지**: 이 워커는 글만 보낸다. 이미지가 붙은 검증은 Gemini 나 이미지를 읽는 세션이 맡는다

### 성능

처리량과 지연은 실제 기록(상태 DB 의 `metrics.latency_ms`)으로 본다. 이 문서에 추정값을 적지 않는다.

## 설정 튜닝

### Workers 개수 조정

`.claude/orca-workers-config.json`:

```json
{
  "workers": {
    "codex": 2,
    "gemini": 1,
    "haiku": 2,        // ← 늘리면 병렬도 증가 (quota 주의)
    "claude": 2,
    "local_llm": 1
  }
}
```

### Quota 복구

수동으로 quota 초과 해제:

```bash
python .claude/scripts/route.py --clear-quota <ai-registry.yaml 의 현재 Haiku 모델 이름>
```

## 디버깅

### Worker가 뜨지 않음

```bash
# 1. Python 확인
python --version      # 3.8+ 필요

# 2. .claude 폴더 확인
ls -la .claude/       # scripts/, tasks/, state/ 있나?

# 3. anthropic SDK 확인
pip install anthropic

# 4. API 키 확인
echo $ANTHROPIC_API_KEY  # 값이 설정되어 있나?
```

### Task stuck in lock

30분 이상 진행 없으면 자동 정리됨. 수동:

```bash
rm .claude/tasks/locks/task-*.lock
```

### 비용 너무 높음

- Cache hit 확인: `SELECT cache_hit FROM metrics WHERE ai='claude-haiku'`
  - hit rate < 20% → caching 문제. CLAUDE.md 크기 확인 (최소 길이는 모델마다 다름 · `prompt_cache.min_cacheable_tokens`)
- Haiku 대신 사용: token-heavy 테스크는 처음부터 Gemini 사용

## 참고

- 모델 가격 (최신): `pricing.py` (모델 이름은 `ai_registry.current_model("haiku")`)
- Prompt caching: `prompt_cache.py`
- Task locking: `state_db.py` § try_lock_task
- Route logic: `route_dispatch.md` (Phase 3에서 Haiku → Gemini 순서 정의)
