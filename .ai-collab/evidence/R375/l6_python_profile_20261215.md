# L6 Python 실행 엔진 프로파일 (2026-12-15 · R375 · 조사 1차)

원칙: 언어 교체·전수 재개발 X · 누적 실행시간 큰 함수부터 · 규칙 판단은 Python 직접 / 복잡 분석만 LLM.

## A. 훅 디스패처 (매 도구 호출 · 오케스트레이션에서 가장 자주 도는 Python)
근거: `.claude/logs/hook-resource.jsonl(.1)` 5,980건 · 12-11 16:01 ~ 12-15 10:54 [확인]

- 4일 훅 합계 1,488초 (pre 853 · post 621 · sub 13) · Bash 1회당 약 0.55초
- 누적 상위 (wall · 호출 · 평균 · CPU 비율)

| 순위 | 훅 | 누적 | 호출 | 평균 | CPU% |
|---|---|---|---|---|---|
| 1 | pre approval-gate-detect | 224.8s (14.9%) | 2723 | 82.6ms | 60 |
| 2 | post approval-gate-result | 182.0s (12.0%) | 2410 | 75.5ms | 60 |
| 3 | pre secret-scan[spawn] | 131.5s | 104 | 1264ms | 11 |
| 4 | pre pre-commit-full-check[spawn] | 124.8s | 50 | 2495ms | 10 |
| 5 | pre pre-commit-secrets[spawn] | 121.7s | 95 | 1281ms | 7 |
| 6 | post korean-report-drift | 109.3s | 2906 | 37.6ms | 66 |
| 7 | pre block-visible-windows | 65.3s | 2495 | 26.2ms | 49 |
| 8 | pre pre-commit-secrets | 62.4s | 2723 | 22.9ms | 53 |
| 9 | pre log_bash_command | 62.0s | 2723 | 22.8ms | 65 |
| 10 | pre block_dangerous_bash | 57.5s | 2723 | 21.1ms | 51 |

- cProfile `tool-dispatch.py pre` (Bash `git status`) [확인]: 프로세스 wall 526~785ms 중
  - 빈 python 시작 207~233ms (인터프리터 + Defender · 언어 문제 아님 · 프로세스 수 문제)
  - 프로세스 안 280ms: 모듈 import 237ms (훅 11개 · open_code 37회 67ms) · 정규식 컴파일 107개 96ms (프로세스마다 새로) · `_peak_rss_mb` ctypes 44ms · 스레드 11개
- 판정: Python 연산 자체보다 **매 호출 새 프로세스 + import + 정규식 재컴파일**이 지배 [확인] → 언어 교체 근거 없음

## B. 회귀 게이트 (정적 분석 · 읽기 전용 · 파일:줄은 independent_verifier.py = iv)
- 최근 전체 게이트 935~2,070초 · 보통 1,200~1,340초 · xdist 3.8.0 설치·사용(일꾼 11) [확인]
- 시간 민감 2단계가 범위 전체를 다시 수집 (`iv:2512-2519` · 172파일 2,419시험 재import) [추정 비용]
- 실패 시 HEAD 전체 worktree 체크아웃 + 기준선·재시험 순차 (`iv:3076-3090`)
- `--dist loadfile` 로 무거운 파일(spawn 99·88·52)이 완료 시간 결정 (`iv:2594`)
- 시험 내부 프로세스 생성 641곳 (git 257 · python 174 · bash 34)
- **R824 템플릿 저장소 적용률 1/51 (실질 0/50)** — 1,051→119ms 최적화가 운영 시험에 거의 안 쓰임 [확인]
- conftest `pytest_collectreport` 가 보고마다 `sys.modules` 전체 resolve (`conftest:234-250`) [추정 비용]
- 학습 시험마다 `git log` · 이력 재파싱을 `_pytest_failures` 호출마다 반복 (`iv:2379`, `:2412`)

## C. 개선 후보 (누적 시간 순 · 최소 범위 · 아직 미적용)
1. 훅 디스패처: 정규식을 모듈 상수로 지연 컴파일·재사용 / 무거운 훅 import 지연 / `_peak_rss_mb` 를 기록 시점만 — 기대 Bash 1회당 100~150ms [추정]
2. approval-gate-detect·result: 같은 명령 판정 결과를 pre→post 로 넘겨 재계산 제거 [추정 70ms/회]
3. 시험: 시간 민감 2단계에 nodeid 만 전달 / 무거운 git init 50파일 → `_gitkit.init_repo` 순차 전환
4. 실패 시 기준선 worktree 재사용·재시험 병렬

## D. 미측정 (다음 단계 · 게이트 없을 때 단독)
- pytest 단계별(수집·setup·call·teardown) 시간 분해 (`--durations=0` + 수집 시간) — 격리 worktree 단독 1회
- 게이트 1회 프로세스 생성 총수·Defender 비중 (ETW 없이 psutil 표본)

## 2차 적용 전후 실측 (2026-12-15 · 게이트 없음 · CPU 10% · 같은 PC · HEAD 872e1582 작업본 vs HEAD 복사본)
| 측정 | 전 (HEAD) | 후 (작업본) | 판정 |
|---|---|---|---|
| 고친 훅 4모듈 import (새 프로세스 25회 · 2회 반복 중앙값) | 124.1 · 110.3 ms | 102.3 · 83.9 ms | **약 −22ms (−20%)** · 2회 모두 같은 방향 [확인] |
| 디스패처 pre 전체 (n=15×3 · n=40×2 교차) | 286·256·230·223·231 ms | 231·196·228·220·266 ms | 차이가 측정 흔들림(±40ms) 안 — **유의 차 없음** [확인] |

- 결론: 모듈 로딩 비용은 줄었으나 디스패처 1회 전체에서는 흔들림에 묻힘 → 남은 지배 비용 = 새 프로세스 시작(빈 python 200ms 대) [확인 · 1차 프로파일] · 다음 단계 후보는 훅 수가 아니라 «프로세스 수·시작 비용» (상주 디스패처는 새 엔진이라 판정 필요).
- 같은 종류 확인: `.claude/hooks/log_bash_command.py`(최상위 · 배포 템플릿이 직접 등록)도 같은 datetime import → 같이 수정 · 최상위 `block_dangerous_bash.py` 는 base64 없음 [확인].
- 발견 (범위 밖 · 기록만): 배포 템플릿 `setup/templates/settings.template.json` PreToolUse 는 디스패처 이전 방식(훅 개별 등록 · 310·315줄)이 남아 kit settings.json 과 구조가 다름 → 새 설치 대상은 디스패처 이득을 못 받을 수 있음 [확인 · 영향 범위 미측정].
