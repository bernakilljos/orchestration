# R375@d09a97564bf21ec3 잔여 대조 — 최신 성공 행 환경 누락 반례 (2026-12-25 05:2x)

## 검토 잔여 (원문 · R375.md 5457줄)
«과거 일치+최신 환경 누락 → UNKNOWN의 실제 반례, 장기 비용·실패·회귀 표시 검증.»

## 대조 결과

| 요구 | 코드 위치 | 시험·관측 | 판정 |
|---|---|---|---|
| 최신 성공 행 하나로 환경 확인 상태 판정 (과거 일치 + 최신 누락 → unknown) | `.claude/scripts/promote-experience.py:195-198` (`latest_env = ok_out[-1].get("env")`) | `test_skill_distill_candidates_20261218.py::test_d09a9756_latest_success_without_env_is_unknown_even_if_past_matched` 1 passed (12-25 05:2x 재실행) | 만든 사례 확인 |
| 실제 운영 기록의 반례 | 결과 기록 정본 `.claude/state/experience-outcomes.jsonl` (`mark-applied.py:76`) | 파일 없음 (kit state 에 한 번도 만들어지지 않음) = 운영 결과 기록 0행 | 미측정 (관측할 표본 0) |
| 장기 비용·실패율·회귀 표시 | 같은 파일 | 0행 | 미측정 |

## 원인
- 결과 기록은 `mark-applied.py <id> --result …` 를 사람이 직접 부를 때만 생긴다. 프롬프트 주입 문구가 안내만 하고 자동 호출 경로는 없다.
- 그래서 증류 후보 판정(`promote-experience`)에 들어갈 운영 입력이 0이고, 12-18 측정의 후보 0/19 도 같은 뿌리로 보인다 [추정].

## 이번에 하지 않은 것
- 결과 자동 기록 경로를 새로 만들지 않음 — 무엇을 성공으로 볼지(시험·커밋·사용자 판정)는 설계 결정이라 별도 착수 전 5줄 필요.
- 만든 사례 시험 외 실제 반례 생성(운영 기록 조작) 없음.

## 12-25 14:2x — 다음 단위 «결과 자동 기록 경로» 착수 전 5줄 (개발 전 · 독립 검토 대상)

전제 [확인]: 주입 경로 `hooks/prompt/inject_experience.py:135-172` 는 주입한 경험 id 를 `problem_solutions.hit_count` 에만 더한다(`_update_hits` · 세션·시각 기록 없음). 결과 기록은 `mark-applied.py --result` 를 사람이 부를 때만(`:76` · 주입 문구 끝줄이 안내만). → «어느 세션이 어느 경험을 받았나» 기록이 없어 자동 판정의 입력이 없다.

1. 완료 조건: 주입된 경험 id·세션·시각이 기록되고(주입 기록), 같은 세션이 그 경험의 `files_modified` 와 겹치는 파일을 바꾼 커밋을 만들고 그 커밋 트리의 회귀 게이트 결과가 나오면 — pass = `success` · 새 실패(new_failures) 있음 = `fail` — 를 `experience-outcomes.jsonl` 에 기존 `mark-applied` 기록 형식 그대로 1행 자동 추가(근거 = 커밋 SHA + 게이트 결과 파일 · 기록 주체 표시 auto). 겹침 없음 = 기록 안 함(적용 아님).
2. 실패 경로: 정상 / 주입 기록 없음(옛 세션) → 기록 안 함 / 게이트 결과 없음·반쯤 쓴 JSON·순서·부하 의존만 막힘 → 판정 보류(다음 회차 · fail 로 세지 않음) / 강제 종료 → 한 줄 append(기존 기록 함수 재사용) · 다음 실행이 같은 (eid, commit) 키를 보고 중복 기록 안 함 / 동시 실행 → 같은 키 중복 방지 + 기록 잠금.
3. 반례 시험(경로마다 1개 · 먼저 작성해 실패 확인): 겹침 없음 → 0행 · 게이트 pass → success 1행 · new_failures → fail 1행 · 게이트 결과 반쯤 쓴 파일 → 0행 · 같은 키 두 번 → 1행 · 주입 기록 없는 세션 → 0행.
4. 영향받는 곳: `_common.experience_tier`(검증완료 = «만든 세션이 아닌 세션의 근거 있는 success» — auto 기록을 같은 무게로 볼지 결정 필요) · `promote-experience.py:195` 최신 성공 행 환경 판정 · `save_solution.py:534` holdout · 전파 대상(IFRS·ICMAI 도 같은 kit 경로라 대상 state 에도 기록 생김) · 다른 PC(파일은 PC 마다 따로).
5. 이번에 안 하는 것: 사람 판정 대체 · hit 의미 변경(R344 소관) · 기존 행 소급 기록 · 유료 호출 · 대상 프로젝트 쪽 판정 규칙 변경.

결정이 필요한 것 [사용자/검토자]: 1번의 성공 기준(«겹치는 파일 커밋 + 게이트 pass»)과 4번의 auto 기록 무게(검증완료 승격에 셀지). 정해지기 전에는 구현하지 않는다.

### 독립 검토 결과 (12-25 14:2x · Opus · 요구 원문 + 코드 경로만 전달) — **불합격**

요지 (검토자 원문 요약 · 파일:줄은 검토자가 직접 확인한 것):
- 성공 기준 오합격: 자주 바뀌는 파일 겹침(`save_solution.py:119·141`) · 한 커밋이 주입된 여러 경험을 한꺼번에 success(`inject_experience.py:143` top=3) · 노출 = 적용 재명명(R344 · execution-contract § 7) · 게이트 skip·preexisting 을 pass 로 묶을 위험(`gate-isolated.py:400` · `independent_verifier.py:6489·6745-6760`) · 같은 트리 남의 결과 재사용(`gate-isolated.py:320-329`) · revert 칸 없음.
- 오불합격: 트리 전체 new_failures 로 관계없는 실패가 verified 강등(`_common.py:699-701`) · 다른 세션·묶음 끝 트리·tree_in_head 미사용(`gate-isolated.py:418·423`) · perf_regression·inputs_changed 미정의 · (eid, commit) 중복 방지가 정정을 막음 · fingerprint 변경.
- 실패 경로 표 빠진 칸: 기록 주체·시점 · 보류 대기열 보존 · 게이트 상태 9종 매핑 · 결과 파일 덮어쓰기(값 복사 필요) · jsonl 끝 줄 잘림(`mark-applied.py:77` fsync·잠금 없음) · 세션 ID 빈 값(`mark-applied.py:71`) · 환경 출처(기록기 env ≠ 게이트 env `gate-isolated.py:415`) · 다른 PC · 게이트 없는 전파 대상.
- 4번 전제 정정: verified 는 현재 «독립 승인 SHA 연결» 일 때만(`_common.py:686-705`) · 자동 근거에 SHA 를 넣으면 승인 세탁(자기 승인 순환 `_common.py:667-677`) · auto fail 일방 강등 · 반복 세션 수 부풀리기(`promote-experience.py:205`) · holdout 지표 의미 변경(`save_solution.py:534`) · apply_count 오염.
- 기존 자산 재사용 권고: 귀속 = `save_solution._session_commits`(blob 해시 확정 · 87차에 파일 겹침 방식을 이미 버림 `:97`) · 게이트 근거 = `regression-gate-history.jsonl` 회차 행 + `tree_in_head` · 잠금 = `_GateResvLock`+O_APPEND · 주입 기록 = `trace.emit`.

처리: 설계 5줄 철회 · 구현 안 함. 재설계 조건 = 위 5개 고칠 점 반영 + 성공 기준·auto 무게 결정(검토자/사용자). d09a9756 잔여는 «운영 결과 기록 0행 = 관측 불가» 그대로.
