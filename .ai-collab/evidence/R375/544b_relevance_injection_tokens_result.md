# R375@544b050e 보완 — 주입 자체 토큰 · 관련 문맥 비율 (오프라인 · 근사)

판정: INDEPENDENT-20261213-544b-metrics «관련 문맥 비율과 주입 자체 토큰 … 기존 기록 또는 오프라인 fixture 라벨 및 토크나이저로 가능한 범위만 보완».
스크립트 `544b_relevance_injection_tokens_measure.py` 실행 출력 (이 파일·`_result.json`) · 유료/네트워크 호출 0 · 대화 원문 미포함 (유형·길이·해시만).

## 원천
- 기존 측정과 같은 세션 5개 (3a665c0f, 5393c612, 8df52304, afd3560c, fc1e95b7) · 누락 없음 · usage 있는 턴 946 · 주입 있는 턴 726
- 기존 스크립트와 차이: 한 턴 첨부 여러 개를 모두 합산 (기존은 마지막 첨부만) · `hook_additional_context`·`hook_success` 만 (hook_system_message 제외)
- `<synthetic>` 응답 턴 220개 제외 (API 호출 없음 · usage 전부 0 — 주입이 모델에 안 들어감). [추정] 기존 544b_token_cache_latency 집계에 이 턴들이 섞였다면 cache_creation p50 등이 0 쪽으로 끌렸을 수 있음 (캐시 읽기 비율은 0 이 더해질 뿐이라 영향 없음)

## 1. 주입 자체 토큰 [근사 — Claude 토크나이저 아님]
- 근사식: 한글 음절×1.0 + ASCII×0.27 + 그 밖×0.6 토큰/자
- 오프라인 참고 토크나이저(로컬 파일만): tiktoken_whisper_multilingual, xlmr_minilm · 메모: -

| 지표 | 값 |
|---|---|
| 주입 토큰 합 (근사) | 901,361 (문자 2,021,631) |
| 턴당 p50 / p95 / max (근사) | 1,717 / 2,191 / 2,347 |
| 참고 tiktoken_whisper_multilingual: 합 · p50 / p95 | 1,101,929 · 2,152.0 / 2,646 |
| 참고 xlmr_minilm: 합 · p50 / p95 | 728,708 · 1,363.0 / 1,780 |
| 턴 전체 입력(input+cache_creation+cache_read) 대비 주입 비율 p50 / p95 | 0.32% / 1.00% |
| 같은 비율 합계 기준 | 0.29% |
| cache_creation+input 대비 p50 (턴의 새 토큰 중 주입 몫 · 상한 점검) | 49.36% |
| 근사 주입 토큰 > cache_creation+input 인 턴 | 0 / 726 |

### 문단 유형별 (근사 토큰 · 상위순)

| 유형 | 문단 수 | 토큰 합 | 평균 | 주입 중 비중 | 라벨 분포 |
|---|---|---|---|---|---|
| related_experience | 2129 | 360,678 | 169.4 | 40.0% | {'관련': 1998, '무관': 131} |
| emotion_signal | 1959 | 148,763 | 75.9 | 16.5% | {'관련': 391, '무관': 1568} |
| auto_planner | 1560 | 124,685 | 79.9 | 13.8% | {'관련': 750, '무관': 810} |
| suggest | 1720 | 114,524 | 66.6 | 12.7% | {'무관': 1229, '관련': 491} |
| target_confirm | 389 | 91,150 | 234.3 | 10.1% | {'필수': 389} |
| collab_notice | 262 | 25,087 | 95.8 | 2.8% | {'관련': 180, '무관': 82} |
| other | 27 | 10,601 | 392.6 | 1.2% | {'관련': 17, '무관': 10} |
| ledger | 563 | 9,499 | 16.9 | 1.1% | {'필수': 563} |
| rules_reminder | 65 | 8,734 | 134.4 | 1.0% | {'관련': 57, '무관': 8} |
| usage_offload | 63 | 6,152 | 97.7 | 0.7% | {'관련': 45, '무관': 18} |
| log_errors | 10 | 1,486 | 148.6 | 0.2% | {'관련': 7, '무관': 3} |

## 2. 관련 문맥 비율 [규칙 라벨 · 오프라인 fixture]

라벨 규칙 (사람이 같은 규칙으로 재판정 가능):
- **필수**: 문단 유형이 required_hook_fail(필수 훅 실패 표시) · approval(승인 기록) · ledger(원장 등록) · target_confirm(대상 확정 REQUIRED 0순위) 중 하나
- **관련**: 필수 아님 + (프롬프트와 문단의 «변별 낱말» 교집합 ≥ 2개, 또는 프롬프트에 나온 파일명/경로 조각(확장자 있는 낱말·'/'포함 경로의 마지막 조각)이 문단에 나옴). 변별 낱말 = 한글 2자+ (끝 조사·어미 1개 제거) 또는 영문/식별자 3자+ (소문자) 중, 전체 주입 문단의 30% 이상에 나오는 상투 낱말을 뺀 것
- **무관**: 그 외
- 상투 낱말 제거: 전체 주입 문단의 30%+ 에 나오는 낱말 3개

| 범위 | 턴 | 관련 문맥 비율 (관련+필수)/전체 (근사 토큰) | 필수만 | 관련만 | 문단 수 (필수/관련/무관) |
|---|---|---|---|---|---|
| 표본 (seed 20261213, 무작위 60/726) | 60 | **74.2%** | 11.2% | 63.0% | 75/309/296 |
| 전체 모집단 (같은 규칙) | 726 | 72.9% | 11.2% | 61.7% | 952/3936/3859 |

- 표본 비율의 토크나이저 민감도: 문자 기준 75.6% · xlmr_minilm 69.9% · tiktoken_whisper_multilingual 74.7%
- 하한(엄격): 검색형 문단(related_experience·suggest — 프롬프트 낱말로 골라 넣어 겹침이 설계상 보장)은 파일명 일치일 때만 관련으로 보면 표본 48.1% · 전체 42.2% → 관련 문맥 비율은 이 하한~위 값 사이로 읽는다
- 보조(라벨 과소 점검): 무관 문단 3859 중 그 턴 답변과 변별 낱말 2개+ 겹침 224

### 표본 목록 (재판정용 — 세션·시각으로 원본 jsonl 의 해당 턴을 찾아 문단 해시로 대조)

| # | 세션 | 시각(UTC) | 프롬프트 해시·길이 | 주입 근사 토큰 | 문단 (유형:라벨:근사토큰) |
|---|---|---|---|---|---|
| 1 | 3a665c0f | 2026-12-13T02:46:04.340Z | eba5841dc3c0·26 | 904 | collab_notice:무관:94 · emotion_signal:무관:27 · emotion_signal:무관:57 · related_experience:무관:413 · suggest:무관:35 · suggest:무관:49 · related_experience:무관:135 · collab_notice:무관:94 |
| 2 | 3a665c0f | 2026-12-13T06:34:59.989Z | f04f264a6526·27 | 81 | suggest:무관:32 · suggest:무관:49 |
| 3 | 5393c612 | 2026-12-13T01:56:36.134Z | 5e225c642cb6·1672 | 961 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:259 · suggest:무관:77 · collab_notice:관련:70 |
| 4 | 5393c612 | 2026-12-13T02:53:05.802Z | fc2de4bfbd08·30 | 94 | collab_notice:관련:94 |
| 5 | 5393c612 | 2026-12-13T03:39:27.234Z | 0adc9b118bb9·404 | 222 | suggest:무관:37 · suggest:무관:49 · suggest:무관:42 · collab_notice:무관:94 |
| 6 | 5393c612 | 2026-12-13T05:27:43.257Z | 872622cce300·408 | 1037 | other:무관:892 · suggest:무관:52 · collab_notice:무관:94 |
| 7 | 5393c612 | 2026-12-13T06:42:33.297Z | b220cc7cb708·588 | 2332 | other:관련:1007 · emotion_signal:무관:35 · suggest:무관:75 · other:관련:1004 · rules_reminder:관련:133 · suggest:무관:79 |
| 8 | 5393c612 | 2026-12-13T06:54:00.187Z | d966dc015876·4870 | 983 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · suggest:관련:42 · related_experience:관련:317 · collab_notice:관련:70 |
| 9 | 8df52304 | 2026-11-29T05:54:50.293Z | 5b9377d95deb·1199 | 504 | related_experience:관련:138 · related_experience:관련:234 · collab_notice:관련:116 · ledger:필수:16 |
| 10 | 8df52304 | 2026-11-29T07:02:13.004Z | 2a6486fc9494·277 | 2100 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:138 · collab_notice:관련:116 · ledger:필수:16 |
| 11 | 8df52304 | 2026-11-29T08:22:12.207Z | 2a6486fc9494·277 | 159 | related_experience:관련:143 · ledger:필수:16 |
| 12 | 8df52304 | 2026-11-29T09:02:12.257Z | 2a6486fc9494·277 | 2077 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:119 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:138 · collab_notice:관련:116 · ledger:필수:16 |
| 13 | 8df52304 | 2026-11-29T11:22:12.391Z | 2a6486fc9494·277 | 2043 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:144 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:194 · ledger:필수:16 |
| 14 | 8df52304 | 2026-11-29T14:42:13.560Z | 2a6486fc9494·277 | 2040 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:194 · ledger:필수:16 |
| 15 | 8df52304 | 2026-11-29T16:42:12.194Z | 2a6486fc9494·277 | 2040 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:194 · ledger:필수:16 |
| 16 | 8df52304 | 2026-11-29T20:22:11.714Z | 2a6486fc9494·277 | 2127 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:138 · usage_offload:관련:143 · ledger:필수:16 |
| 17 | 8df52304 | 2026-11-29T22:22:12.226Z | 2a6486fc9494·277 | 2013 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:167 · ledger:필수:16 |
| 18 | 8df52304 | 2026-11-30T02:41:12.926Z | e6e0ddf961b3·148 | 363 | related_experience:관련:52 · related_experience:관련:217 · collab_notice:무관:94 |
| 19 | 8df52304 | 2026-11-30T03:02:13.108Z | 2a6486fc9494·277 | 310 | related_experience:관련:200 · collab_notice:관련:94 · ledger:필수:16 |
| 20 | 8df52304 | 2026-11-30T04:42:12.107Z | 2a6486fc9494·277 | 260 | related_experience:관련:150 · collab_notice:관련:94 · ledger:필수:16 |
| 21 | 8df52304 | 2026-11-30T05:02:12.351Z | 2a6486fc9494·277 | 2053 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:144 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · collab_notice:관련:94 · ledger:필수:16 |
| 22 | 8df52304 | 2026-12-03T17:22:12.522Z | 2a6486fc9494·277 | 2052 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:144 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · collab_notice:관련:94 · ledger:필수:16 |
| 23 | 8df52304 | 2026-12-03T19:02:12.837Z | 2a6486fc9494·277 | 2051 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · collab_notice:관련:94 · ledger:필수:16 |
| 24 | 8df52304 | 2026-12-03T23:23:34.069Z | 2a6486fc9494·277 | 315 | other:관련:126 · related_experience:무관:96 · collab_notice:관련:94 |
| 25 | 8df52304 | 2026-12-04T05:27:53.775Z | 40a91aeb6af7·21 | 501 | related_experience:무관:190 · emotion_signal:무관:41 · related_experience:무관:142 · suggest:무관:35 · collab_notice:무관:94 |
| 26 | 8df52304 | 2026-12-04T06:02:11.541Z | 2a6486fc9494·277 | 1858 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · suggest:관련:51 · suggest:무관:49 · suggest:관련:127 · collab_notice:관련:94 · ledger:필수:16 |
| 27 | 8df52304 | 2026-12-04T08:42:11.945Z | 2a6486fc9494·277 | 1983 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · rules_reminder:관련:133 · related_experience:관련:252 · related_experience:관련:150 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · collab_notice:관련:94 · ledger:필수:16 |
| 28 | 8df52304 | 2026-12-04T08:44:50.582Z | 40d92cf40692·287 | 458 | related_experience:관련:258 · related_experience:관련:107 · collab_notice:무관:94 |
| 29 | 8df52304 | 2026-12-04T12:22:32.925Z | 2a6486fc9494·277 | 1731 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:142 · suggest:관련:51 · suggest:무관:49 · collab_notice:관련:94 · ledger:필수:16 |
| 30 | 8df52304 | 2026-12-04T18:42:12.223Z | 2a6486fc9494·277 | 170 | suggest:관련:154 · ledger:필수:16 |
| 31 | 8df52304 | 2026-12-04T22:42:12.288Z | 2a6486fc9494·277 | 454 | rules_reminder:관련:133 · related_experience:관련:142 · suggest:관련:164 · ledger:필수:16 |
| 32 | 8df52304 | 2026-12-05T00:42:26.540Z | 2a6486fc9494·277 | 1751 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:121 · suggest:관련:51 · suggest:무관:49 · usage_offload:관련:134 · ledger:필수:16 |
| 33 | 8df52304 | 2026-12-05T00:56:19.828Z | 221d4944bd81·1392 | 294 | related_experience:관련:144 · usage_offload:관련:134 · ledger:필수:16 |
| 34 | 8df52304 | 2026-12-09T23:42:14.230Z | 2a6486fc9494·277 | 1894 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:168 · suggest:관련:51 · suggest:무관:49 · suggest:관련:137 · collab_notice:관련:94 · ledger:필수:16 |
| 35 | 8df52304 | 2026-12-10T00:02:12.268Z | 2a6486fc9494·277 | 259 | related_experience:관련:149 · collab_notice:관련:94 · ledger:필수:16 |
| 36 | 8df52304 | 2026-12-10T09:06:50.308Z | 2a6486fc9494·277 | 1835 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:91 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:63 · related_experience:관련:252 · related_experience:관련:152 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · collab_notice:관련:94 |
| 37 | 8df52304 | 2026-12-10T09:22:11.681Z | 2a6486fc9494·277 | 227 | related_experience:관련:133 · collab_notice:관련:94 |
| 38 | 8df52304 | 2026-12-10T10:42:11.914Z | 2a6486fc9494·277 | 142 | related_experience:관련:142 |
| 39 | fc1e95b7 | 2026-11-12T14:10:49.119Z | fa48eec52c4f·1531 | 1944 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:80 · related_experience:관련:165 · emotion_signal:무관:66 · emotion_signal:관련:114 · emotion_signal:무관:36 · emotion_signal:무관:41 · emotion_signal:무관:57 · related_experience:관련:200 · related_experience:관련:78 · related_experience:관련:208 · suggest:관련:119 · suggest:관련:248 · ledger:필수:16 |
| 40 | fc1e95b7 | 2026-11-18T12:56:16.139Z | cf0ed659ed2c·5 | 337 | rules_reminder:무관:133 · related_experience:무관:77 · suggest:무관:127 |
| 41 | fc1e95b7 | 2026-11-23T12:51:09.241Z | 74bb495397db·254 | 184 | other:무관:75 · related_experience:무관:93 · ledger:필수:16 |
| 42 | fc1e95b7 | 2026-11-23T15:31:09.810Z | 74bb495397db·254 | 2116 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:167 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 43 | fc1e95b7 | 2026-11-23T21:31:09.151Z | 74bb495397db·254 | 16 | ledger:필수:16 |
| 44 | fc1e95b7 | 2026-11-23T22:11:09.479Z | 74bb495397db·254 | 2116 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:167 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 45 | fc1e95b7 | 2026-11-24T00:31:09.281Z | 74bb495397db·254 | 149 | rules_reminder:관련:133 · ledger:필수:16 |
| 46 | fc1e95b7 | 2026-11-24T13:31:09.494Z | 74bb495397db·254 | 2116 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:167 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 47 | fc1e95b7 | 2026-11-24T15:51:09.118Z | 74bb495397db·254 | 90 | related_experience:관련:74 · ledger:필수:16 |
| 48 | fc1e95b7 | 2026-11-25T00:11:09.038Z | 74bb495397db·254 | 16 | ledger:필수:16 |
| 49 | fc1e95b7 | 2026-11-25T04:51:09.312Z | 74bb495397db·254 | 106 | related_experience:관련:90 · ledger:필수:16 |
| 50 | fc1e95b7 | 2026-11-25T07:11:09.830Z | 74bb495397db·254 | 2147 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:167 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:74 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:138 · ledger:필수:16 |
| 51 | fc1e95b7 | 2026-11-25T10:31:09.118Z | 74bb495397db·254 | 90 | related_experience:관련:74 · ledger:필수:16 |
| 52 | fc1e95b7 | 2026-11-25T13:51:09.654Z | 74bb495397db·254 | 154 | related_experience:관련:138 · ledger:필수:16 |
| 53 | fc1e95b7 | 2026-11-25T19:11:10.007Z | 74bb495397db·254 | 2085 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:138 · ledger:필수:16 |
| 54 | fc1e95b7 | 2026-11-25T20:51:09.670Z | 74bb495397db·254 | 2125 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:83 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · suggest:관련:164 · ledger:필수:16 |
| 55 | fc1e95b7 | 2026-11-26T05:51:09.463Z | 74bb495397db·254 | 2049 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:61 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 56 | fc1e95b7 | 2026-11-26T08:31:09.630Z | 74bb495397db·254 | 2058 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 57 | fc1e95b7 | 2026-11-26T08:51:10.457Z | 74bb495397db·254 | 2058 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:111 · ledger:필수:16 |
| 58 | fc1e95b7 | 2026-11-26T17:11:09.406Z | 74bb495397db·254 | 2114 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:167 · ledger:필수:16 |
| 59 | fc1e95b7 | 2026-11-27T06:31:10.015Z | 74bb495397db·254 | 2114 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:167 · ledger:필수:16 |
| 60 | fc1e95b7 | 2026-11-27T19:11:09.699Z | 74bb495397db·254 | 2114 | target_confirm:필수:234 · auto_planner:관련:168 · auto_planner:관련:101 · auto_planner:무관:14 · auto_planner:무관:38 · related_experience:관련:109 · emotion_signal:무관:67 · emotion_signal:무관:114 · emotion_signal:무관:36 · emotion_signal:관련:110 · emotion_signal:무관:57 · suggest:무관:35 · suggest:무관:139 · related_experience:관련:331 · related_experience:관련:70 · related_experience:관련:209 · suggest:관련:51 · suggest:무관:49 · related_experience:관련:167 · ledger:필수:16 |

## 한계 (판정에 반영할 것)
- [근사] 토큰 수는 Claude 토크나이저가 아니다. 근사 계수는 일반적 경험치(한글 ≈1 토큰/자, 영문 ≈4자/토큰)이며 이 데이터로 보정하지 않았다. 참고 토크나이저(XLM-R·whisper BPE)도 Claude 와 어휘가 다르다. 정확한 값은 count_tokens API(유료/외부 · 별도 승인) 필요.
- [추정] 주입 비율의 분모(usage)는 턴 전체 합계라 정확하지만, 분자가 근사라 비율도 근사다. cache_creation+input 을 넘는 턴은 근사 과대 또는 캐시 경계(주입이 이미 캐시된 앞 턴과 같음) 때문일 수 있다.
- [한계] 관련 문맥 비율은 «프롬프트와의 낱말·파일명 겹침» 규칙 라벨이다 — 실제로 답변에 쓰였는지(인과)를 재지 않는다. 한국어 조사 제거가 단순해 겹침이 과소/과대될 수 있다. 상투 낱말 컷(30%)·겹침 2개 기준은 임의 선택.
- [편향] 라벨 규칙과 문단 유형 패턴을 같은 모델(Claude)이 정했다 — 독립 라벨러 아님. 사람 재판정 또는 다른 모델 교차 라벨 전에는 [추정] 등급.
- [범위] 기존 측정과 같은 최근 세션 5개만 · 다른 프로젝트·계정 세션 미포함.
