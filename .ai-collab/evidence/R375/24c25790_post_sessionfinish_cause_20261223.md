# 24c25790544ee86b — 잔여 «직렬 95/197 세션시간 차이 원인(최대 119s) 표적 재현» (2026-12-23 23:20 · 실행 재현 · 처음 23:40 으로 오기 → 정정)

## 검토자 요구 (리뷰 5361 remaining 원문)
«직렬 95/197 세션시간 차이 원인(최대119s) 표적 재현, sessionfinish 후 teardown 포함 별도 wall과 명칭 구분.»

## 결론
- 원인 1건 재현 [확인]: pytest 내장 `_pytest/tmpdir.py:315` `pytest_sessionfinish` 가 결과 플러그인의 sessionfinish **뒤에** 돌며
  `tmp_path_factory._exit_stack.close()` → 오래된 `pytest-N` 폴더 정리(`make_numbered_dir_with_cleanup` keep=`tmp_path_retention_count` 기본 3).
  이 시간은 pytest 요약 «in Xs» 에는 들어가고 `session_sec` 에는 빠진다.
- 별도 구간 이름: `post_sessionfinish_sec`(= `unconfigure_sec` − `session_sec`) — 04:00 게이트 묶음의 결과 플러그인에 이미 있음 · 기존 시험 `test_24c25790_test_time_names_20261223` 이 검사.
- 코드 변경: 주석 3줄만 (`independent_verifier.py` 결과 플러그인 `pytest_unconfigure` docstring 에 원인 줄 추가 · 동작 불변) — 수정 뒤 24c25790 시험 2파일 9 pass.

## 재현 (같은 결과 플러그인 · 실제 pytest 하위 프로세스)
- 스크립트: `24c25790_post_sessionfinish_cause_20261223.py` · 원자료: `..._20261223.json`
- 실행: `python -X utf8 24c25790_post_sessionfinish_cause_20261223.py <kit> <작업폴더>` (PYTEST_DEBUG_TEMPROOT 로 임시 루트 격리 · 시험 1건 tmp_path 사용)

| 경우 | 오래된 pytest-N (파일) | pytest «in Xs» | session_sec | post_sessionfinish_sec | 남은 폴더 |
|---|---|---|---|---|---|
| 깨끗한 루트 · 직렬 | 0 | 0.01 | 0.012 | 0.002 | pytest-0 |
| 오래된 폴더 · 직렬 | 6 (각 4000) | 3.41 | 0.014 | **3.399** | pytest-4·5·6 (0~3 삭제) |
| 오래된 폴더 · xdist 2 | 6 (각 4000) | 5.99 | 2.380 | **3.619** | pytest-4·5·6 |

- 대조: 오래된 폴더가 없으면 차이 0 · 있으면 차이 = 지운 폴더 크기에 비례 → 0~119초 **연속 분포**와 맞다 (24c25790_wait_split 문서 «고정 시간 초과 아님»).

## 왜 실제 게이트에서는 직렬만 큰가 [추정 · 근거 있음]
- 재현에서는 xdist 도 같은 구간이 생긴다 (컨트롤러도 basetemp 를 만들고 정리) → «xdist 라서 숨는다» 는 이전 [추정] 은 **틀렸다** (정정).
- 정리는 세션마다 «keep 3 을 넘는 가장 오래된 폴더» 를 지운다. 게이트는 주 실행(xdist · 큰 폴더) 뒤에 직렬 실행(작은 폴더)을 번갈아 돈다 →
  정상 순환에서 주 실행은 3세션 전 **직렬** 폴더(작음)를, 직렬 실행은 3세션 전 **주 실행** 폴더(큼)를 지우게 된다.
- 실제 임시 루트 확인(12-23 23:20): xdist 실행 폴더 `pytest-10235` = popen 일꾼 폴더 2개 · 파일 9,060개 / 직렬·소형 폴더 0~4개.
- 다른 세션·중첩 pytest 도 같은 루트를 쓰므로 순서가 섞인다 → 95/197(약 절반) 과 1/197 의 정확한 짝 맞춤은 [미확인] (게이트 기록에 지운 폴더 이름이 없음).

## 남은 것
- 04:00 게이트 뒤 `post_sessionfinish_sec` 실측으로 직렬/주 실행 분포 대조 (이번 재현의 순환 설명 검증).
- 개선 후보(제안만 · 범위 밖): 게이트 하위 pytest 에 `--basetemp`(실행별 폴더 · 정리는 게이트가 측정 구간 밖에서) — 시험 시간 수치를 바꾸는 운영 변경이라 판정 뒤.
