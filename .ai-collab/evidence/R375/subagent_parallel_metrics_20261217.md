# 서브에이전트 병렬 처리·기술 레퍼런스 기록

기록 시각: 2026-12-17 KST. 이 보고서는 현재 세션에서 회수한 agent 결과와 실제로 관찰 가능한 시간 정보만 정리한다.

## Agent 결과 및 관측 가능성

| Agent | 작업/결과 | 실행시간 | token | 병렬 효과·중복 |
|---|---|---:|---:|---|
| `r824_perf_trigger_audit` | 8e1120 gate Performance `not_triggered`, 기존 perf 설정 재사용 권고. 세부 파일은 개별 보고서 참조. | UNKNOWN | UNKNOWN | 단독 비교군/런타임 수치 없음. |
| `r824_seven_stage_audit` | 기존 R824 증거 재사용, T00–T08 및 R824 미완료 검증 공백 지적. | UNKNOWN | UNKNOWN | `urgent_directive_inventory`와 독립 과제로 동시 실행 확인. 정확한 공통 실행 구간/시간 절감은 UNKNOWN. 기존 R824 현황을 재확인한 부분은 다른 R824 보고서와 일부 중복. |
| `urgent_directive_inventory` | 최초에는 local SHA만으로 최신성을 증명할 수 없다고 보고. 후속 조사에서 최신 origin/main roadmap의 배정 경로(`request-ledger.py`)와 기존 memory admission을 확인했으나 queue backpressure 구현 누락 여부는 UNKNOWN. | UNKNOWN | UNKNOWN | root가 origin/main을 직접 fetch해 재검증한 부분은 중복 확인. 후속 queue 경로는 기존 broad urgent audit와 일부 범위가 겹치지만 같은 소스/라인을 끝까지 대조했는지는 UNKNOWN. |

Agent별 wall time과 token usage는 collaboration runtime이 노출하지 않는다. Main Agent가 하위 결과를 기다린 정확한 시간 및 subagent끼리 실제 동시 수행한 시간도 이벤트 timestamp/직렬 대조군이 없어 UNKNOWN이다. 따라서 시간 절감과 추가 token 비용은 수치 계산하지 않는다. 확인 가능한 병렬 효과는 두 독립 분석이 실제로 같은 진행 구간에 활성 상태였다는 정성 증거뿐이다.

현재 전체 회귀 게이트는 `2026-12-16T23:58:14Z`에 시작했다(`gate-isolated.running.json` 시작 epoch). 시작 후 2시간이 지났지만 종료 출력과 결과 JSON이 없어 사용자 지시에 따라 Ctrl+C로 종료했고 tool exit code는 1이었다. 이는 pytest assertion 실패 판정이 아니며 gate 결과는 UNKNOWN/미완료다. Main Agent의 gate 대기는 2시간 초과로 관측되나 정확한 중단 시각은 분 단위로 수집하지 않았다. 기준 실패 7개 표적 재현은 별도 process-scoped 환경에서 `7 passed in 44.32s`였다.

## 현재 agent들의 상세 보고서

- `subagent_r824_perf_trigger_audit_20261217.md`
- `subagent_r824_seven_stage_audit_20261217.md`
- `subagent_urgent_directive_inventory_20261217.md`
- 이전 세션 agent 보고서 목록 및 회수 불가 결과의 UNKNOWN은 `subagent_inventory_unknowns_20261217.md` 참조.

## 기술 레퍼런스 등록

저장소 검색에서는 중앙 `references`/`registry` 디렉터리를 찾지 못했다. 현 작업서가 허용하는 기존 증거 관리 위치인 이 R375 evidence/handover의 공식 레퍼런스 절에 아래 원문을 등록한다.

- OpenAI Agents API, Multi-agent: https://developers.openai.com/api/docs/guides/agents-api/multi-agent — Codex harness의 subagent 생성·메시지·대기 도구를 설명한다.
- OpenAI Responses API, Multi-agent: https://developers.openai.com/api/docs/guides/responses-multi-agent — 독립적인 작업을 병렬 위임하고 통합하는 방식 및 concurrency 설정을 설명한다.

이번 저장소 세션에서 collaboration 도구로 실제 agent들을 생성하고 결과를 회수한 것은 확인 사실이다. 해당 문서들은 공식 기능 설명이며 이 저장소의 분석 정확성이나 테스트 결과를 증명하지 않는다.

## 완료/미완료 상태

- 현재 확인한 3개 고유 agent 결과는 모두 회수됐다. 전체 활성 agent 작업은 없다.
- 현재 격리 gate process는 Ctrl+C 후 종료했고 tool exit code 1이다. `.claude/state/gate-isolated.running.json`은 stale 상태 표시로 남아 있지만 해당 PID/pytest 프로세스는 더 이상 실행 중이지 않다.
- staged tree `3a24371ee2d515149f3666220b345c277224b179`의 최종 gate JSON 없음. strict `pass`, commit, push는 완료되지 않았다.
- 원격 `origin/codex/r375-3day` SHA와 local HEAD는 `83d7de0dacbc5141e8545607bc4d6918d0fbeed6`로 동일하다. 새 evidence/report가 원격에 존재한다는 확인은 없다.
- 남은 항목: gate를 해당 staged tree에서 완주해 JSON verdict를 얻기 전까지 T9/R824 작업은 미완료다. 성능 측정은 `not_triggered`/UNKNOWN이고, 최신 roadmap의 queue backpressure 구현 결함 여부도 UNKNOWN이다.
