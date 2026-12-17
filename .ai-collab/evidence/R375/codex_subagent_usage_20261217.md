# Codex 서브에이전트 활용 실적 (2026-12-17 · R910)

- 근거: Codex 세션 기록(rollout jsonl) 루트 1 + 서브에이전트 25 · 집계 `codex_subagent_usage_20261217.py` → `.json` (대화 원문·지시문은 싣지 않음 · 부모에게서 복사된 이력은 `subagent_history_start_ordinal` 로 제외 — 처음엔 시각만으로 걸러 도구 호출이 1,935회로 부풀었다가 138회로 정정)
- 기간: 12-16 11:23 ~ 12-17 09:24 (메인 세션은 아직 실행 중 — 메인 수치는 그 시점 값) · 모델 전부 `gpt-6-luna` · 세션 기록의 CLI 0.178.0 (PATH 의 `codex --version` 은 0.172.0)

## 결론
서브에이전트는 **읽기 전용 검토**에만 쓰였고 구현·시험·통합은 모두 메인이 했다. 병렬로 줄인 시간은 최대 **5.3분**(메인 활동 18.5시간의 0.5%)이다. 효과는 속도가 아니라 **결함 발견**에서 나왔다.

## 수치 [확인]
| 항목 | 메인 | 서브에이전트 25개 합 |
|---|---:|---:|
| 활동 시간 | 67,039초 | 1,609초 (겹침 제거 1,293초) |
| 도구 호출 | 3,081 | 138 |
| 새 입력 토큰 | 2,992,631 | 1,701,842 |
| 캐시 입력 토큰 | 475,672,677 | 26,050,874 |
| 출력 토큰 | 950,530 | 52,543 (메인의 5.5%) |

- 호출: 생성 27회 중 2회 거절(같은 이름이 이미 있음) · 후속 지시 29회 중 1회 거절(`agent thread limit reached`).
- 동시 실행: 서브에이전트끼리 최대 3개. 합계 1,609초 − 합집합 1,293초 = 316초가 병렬 절감의 상한.
- 메인은 서브에이전트가 도는 1,293초 동안 도구를 97회 호출 → 일부 구간은 대기가 아니라 실제로 나란히 일했다.
- 결과 반환: 25개 모두 1회 이상 메인에 돌아옴.

## 작업 분담과 기여
| 묶음 | 에이전트 | 활동(초) | 통합 결과 |
|---|---|---:|---|
| R824 설계·단계 | r824_audit · stage_gap_check · final_diff_audit · evidence_requirements_audit · seven_stage_audit · perf_trigger_audit | 427 | **기여 큼** — 단일 마감 시간·단계별 실행 기록·손상 행/계획 불일치 검사가 T9 코드에 들어감 |
| 마감 시간 검토 | deadline_change_review | 24 | 마감 전달 누락 경로 확인 → T9 |
| T6·T7·T8 조사 | t6_inventory · t6_classification_review · t7_inventory · t7_consumers_review · t8_gate_audit · t4_t8_inventory · t2_review | 488 | T6~T8 증거 작성에 사용 |
| 긴급지시 목록 | urgent_audit · urgent_refresh · urgent_dynamic_audit · urgent_directives_current · urgent_inventory_current · urgent_directive_inventory · task_workbook_audit | 552 | 같은 목록 확인을 7번 반복 — **중복** |
| 실패 진단 | baseline_failures · baseline_failure_rootcause · 두 flake 진단 | 117 | 원인 UNKNOWN 으로 끝남 · 실제 원인(PATH 순서)은 메인이 표적 재현으로 찾음 |

## 성공·실패 사례
- 성공: `r824_stage_gap_check` 가 «전체 7200초 단일 마감이 없다» 를 70초 만에 찾았고 T9 가 그대로 고침.
- 실패 1: 모든 생성이 `fork_turns=all` — 메인 대화를 통째로 물려받아 짧은 질문에도 캐시 입력이 합계 2,605만 토큰. 다시 읽은 공통 파일은 짝마다 0~5개로 적었다.
- 실패 2: «중간 답» 을 최종 답으로 반환(`t4_t8_inventory` = «확인해 보고하겠습니다» 한 줄 · 9초).
- 실패 3: 메인이 `r824_stage_gap_check`·`t2_review`·`t4_t8_inventory` 를 «회수 불가» 로 적었으나 원문은 세션 기록에 있음 → 이 문서로 정정. 시간·토큰 «도구 미제공» 도 세션 기록으로 확인 가능.

## 추론 · UNKNOWN
- [추론] 짧은 읽기 전용 질문(1분 안팎)이라 병렬화 이득이 작다. 긴 시험·독립 구현을 나눴다면 달랐을 수 있으나 근거 없음.
- [UNKNOWN] 같은 일을 메인이 혼자 했을 때의 시간·토큰(비교군 없음) · 암호화된 지시문의 내용.

## 공식 자료 (12-17 본문 확인)
- Codex Subagents (`developers.openai.com/codex/subagents` → `learn.chatgpt.com/docs/agent-configuration/subagents`): «use parallel agents for read-heavy tasks such as exploration, tests, triage, and summarization» · «subagent workflows consume more tokens than comparable single-agent runs» · 동시 수 = `agents.max_concurrent_threads_per_session`(기본값 수치는 문서에 없음). 실측(읽기 전용 사용·스레드 한도 거절)과 일치.
- 우리 쪽 적용: `execution-contract.md § 7` 의 «독립 작업·최대 2개로 시작·실측 빠를 때만 늘림» 과 같은 방향이라 규칙 변경 없음.
