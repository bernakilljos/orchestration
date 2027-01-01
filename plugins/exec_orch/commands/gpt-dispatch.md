---
description: GPT-5.2 호출 — 다른 회사 모델의 두 번째 의견 (컨텍스트 400K)
allowed-tools: Bash(python:*), Bash(curl:*), Read, Write
---

# /gpt-dispatch — GPT-5.2 API 호출 wrapper

> **근거**: `docs/2026-06-16/tooling-comparison.md` §  Perplexity Computer 패턴.
> **사용**: Claude 가 막혔을 때 다른 회사 모델의 두 번째 의견. 컨텍스트는 400K(출력 포함)라서 Claude·Gemini(1M)보다 짧다.
> **1M 을 넘는 입력**: 등록된 활성 모델 중 한 번에 받는 것이 없다 → 나눠서 처리한다.
> **요구**: `OPENAI_API_KEY` (.env)

## 사용

```bash
/gpt-dispatch <task-instruction-path>
/gpt-dispatch --context <file1> <file2> <file3> "<prompt>"
```

## 동작

```bash
# 1. 게이트 확인
python .claude/scripts/route.py --check gpt-5.2

# 2. 환경변수 확인
[ -z "$OPENAI_API_KEY" ] && echo "[FAIL] OPENAI_API_KEY 미설정" && exit 1

# 3. 크기 어림 (400K 제한 사전 확인 · 토큰 수는 어림값이고 정확한 값은 응답의 usage)
cat <files> | wc -m     # 영문은 글자 수 ÷ 4, 한글은 글자 수와 비슷하게 잡는다

# 4. API 호출 (OpenAI 공식 endpoint)
curl -s https://api.openai.com/v1/chat/completions \
  -H "Authorization: Bearer $OPENAI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-5.2",
    "messages": [...],
    "max_completion_tokens": 16384
  }'

# 5. 결과 → .claude/tasks/done/<slug>-gpt52.md
```

## 라우팅 매트릭스 (CLAUDE.md § 3.2)

| 적합 | 부적합 |
|---|---|
| Claude 결과와 대조할 두 번째 의견 | 400K 를 넘는 입력 (Claude·Gemini 1M, 그 이상은 분할) |
| 여러 파일 교차 확인 (400K 안) | 단순 implementation (Codex) |
| | 설계·결정 (Opus) |

## 비용 (2027-01-01 공식 문서 확인)

- GPT-5.2: 입력 $1.75 · 캐시 입력 $0.175 · 출력 $14 per MTok
- 유료 호출이므로 실행 전 사용자 승인을 받는다

## 폴링·재시도

- 120초 timeout
- 429/503 → 지수 backoff
- context 초과 → 자동 분할 + sequential 호출 + merge

## 참조

- [OpenAI Platform — GPT-5.2](https://developers.openai.com/api/docs/models/gpt-5.2)
- CLAUDE.md § 3.2 라우팅 표 — GPT-5.2 행
- CLAUDE.md § 7-11 cost critical 알림
- `.claude/scripts/route.py --check gpt-5.2`
