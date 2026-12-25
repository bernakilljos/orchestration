# 설계 착수 5줄 — 건너뛴 전파의 재시도 경로 (2026-12-25 · 945b2878 조사 중 발견 결함)

결함 [확인]: `merge-to-target.py` 는 메모리 부족 등으로 건너뛴 대상을 «재시도 가능(retryable)»·«다음 실행에서 재시도» 로 남기지만, 그 다음 실행을 일으키는 곳은 `.git/hooks/post-merge`(git pull) 하나뿐이고 retryable 을 읽는 소비자는 kit 전체에 0곳(`git grep retryable` = merge-to-target.py 안뿐). 이 PC 는 커밋·push 만 하고 pull 을 안 해 12-23 16:19 skipped 이후 IFRS·ICMAI 전파 0회 · 커밋 86개 미전파.

## 독립 검토(Opus · 12:1x) 반영 — 아래 1~5 원안은 **불합격** · 수정안이 정본

지적 [확인 · 검토자 파일:줄 인용]:
- 원안 «마지막 기록 skipped/failed 일 때만» 은 한 번 성공하면 다시 pull 없이 밀린다(«마지막 ok 인데 뒤처짐» 미처리) · 실제 밀린 커밋 = `git rev-list --count eb5988e..HEAD` 84 (종전 86 표기 정정).
- 기록 없이 끝나는 경로: merge-to-target.py:2141-2145(HEAD 가 main 에 없음 rc3) · 2138-2140(전파 커밋 못 정함 rc2) → 원안은 30분마다 끝없이 재시도.
- 기록 줄(2232)에 reason·retryable 없음 → «경로 없음»(2135 retryable False)·정책 보류(2330) 구분 불가.
- `_run_all`(2120-2236)에 --all 전체 잠금 없음 · 한 실행이 30분을 넘을 수 있음(대기 600+600+대상 1800초) → 30분 간격 표식만으로는 겹침.
- Stop 비동기 훅 시간 초과 시 `_kill_tree`(tool-dispatch.py:416-423 taskkill /T) — python 훅이 Popen 직후 끝나면 트리에 안 걸림 · bash `&` 경유는 위험.

수정안 (정본):
1. **완료 조건**: 대상별 «마지막 ok 기록의 head» ≠ `origin/main` 끝 커밋이면 재시도 대상. `KIT_MERGE_PIN=origin/main` 으로 고정 실행(post-merge:8 과 같은 명령 재사용 · 같은 커밋은 기존 SKIP_SAME 이 건너뜀 = 여러 번 실행해도 결과 같음).
2. **실행 방식**: Stop 비동기 목록에 python 훅 1개 · 판정 후 `CREATE_NO_WINDOW|CREATE_NEW_PROCESS_GROUP|CREATE_BREAKAWAY_FROM_JOB`(거부 시 BREAKAWAY 뺀 재시도) Popen 하고 즉시 반환 · DETACHED_PROCESS 금지.
3. **겹침 방지**: 실행 중 표식 `propagate-retry.running.json`(pid·시작 시각·pin) — pid 살아 있으면 0 · 죽었거나 4시간 지났으면 낡은 표식으로 보고 덮어씀.
4. **간격·감쇠**: 마지막 시도 뒤 30분(`ORCH_PROPAGATE_RETRY_MIN` · 0 = 끔) · 같은 pin 으로 연속 실패할 때마다 2배(상한 8시간) · pin 이 바뀌면 초기화.
5. **안 함**: 커밋 시점 훅·post-merge 수정 · 대상 목록 변경 · 기록 줄 형식 변경(이번엔 reason 없이 «같은 pin 연속 실패 감쇠» 로 비일시 사유를 흡수 · reason 기록은 후보 목록).

### 실패 경로 표 (상태를 남기는 것: 실행 중 표식 · 시도 기록 표식)

| 상태 | 만드는 시점 | 정상 종료 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 | 반례 시험 |
|---|---|---|---|---|---|---|
| running 표식 | Popen 성공 직후 임시 이름 → os.replace | 자식 끝나도 표식 남음 → 다음 판정이 pid 죽음 확인 후 무시 | Popen 실패 → 표식 안 만듦 · 시도 기록만 «실패» | 표식만 남고 pid 없음 | pid 죽음 또는 4시간 초과 = 낡음 → 새 실행 허용 | ⑨ 살아 있는 pid → 0 · ⑫ 죽은 pid → 1 |
| 시도 기록 표식(pin·시각·연속 실패 수) | 판정이 «실행» 으로 정한 직후 임시 이름 → os.replace | 다음 판정에서 runs 의 ok head == pin 이면 연속 실패 0 | 파일 깨짐 → 없는 것으로 보고 1회 실행(감쇠 초기화) | 반쯤 쓴 임시 파일만 남음(원본 불변) | 원본만 읽음 · 임시 파일 무시 | ④ 깨진 표식 · ⑩ 연속 실패 2배 |
| runs.jsonl (기존 · 쓰기는 merge-to-target) | 변경 없음 | — | 마지막 줄 깨짐 → 그 줄 무시 | 같음 | 대상별 마지막 ok head | ⑦ ok 인데 뒤처짐 → 1 · ② 최신 ok → 0 |

반례 시험 목록(수정안): ① 뒤처짐+30분 경과 → 1 ② 대상 모두 최신 → 0 ③ 뒤처짐이지만 10분 전 시도 → 0 ④ 깨진 표식·깨진 runs 줄 → 예외 없음 ⑤ 30분 안 연속 호출 → 1 ⑥ merge-targets.txt 없음 → 0 ⑦ 마지막 ok 지만 head ≠ origin/main → 1 ⑧ origin/main 조회 불가 → 0 ⑨ running pid 생존 → 0 ⑩ 같은 pin 2회 실패 → 60분 전엔 0 ⑪ ORCH_PROPAGATE_RETRY_MIN=0 → 0 ⑫ running pid 죽음 → 1.

## 원안 (불합격 · 기록 보존)

1. **완료 조건**: 대상별 마지막 실행 기록(`.claude/logs/merge-to-target-runs.jsonl`)이 skipped/failed 인 대상이 하나라도 있고 그 기록이 30분 넘게 지났으면, Stop 비동기 경로가 `merge-to-target.py --all --apply` 를 창 없이 분리 실행 1회 → 다음 기록이 ok 면 더 실행하지 않는다. 마지막이 ok 이거나 대상 목록(`merge-targets.txt`)이 없으면 아무것도 안 함(0.1초 안).
2. **실패 경로**: 정상(재시도 → ok) / 예외(기록 파일 없음·깨진 줄 → 그 줄 무시 · 판정 불가면 실행 안 함) / 강제 종료(분리 실행이 중간에 죽으면 기록이 안 남아 30분 뒤 다시 시도 · 대상 쪽은 기존 백업·잠금 그대로) / 반쯤 쓴 기록(마지막 줄 JSON 깨짐 → 무시) / 동시 실행(전파가 이미 돌고 있으면 기존 잠금이 skipped 로 막음 · 재시도 판정 자체도 30분 간격 표식 파일을 원자 갱신해 Stop 여러 번에도 1회).
3. **반례 시험**(먼저 작성 · 고치기 전 실패 확인): ① 마지막 skipped 31분 전 → 실행 예약 1회 ② 마지막 ok → 실행 0 ③ skipped 10분 전 → 0 ④ 깨진 마지막 줄 → 0·예외 없음 ⑤ 30분 안 두 번 호출 → 1회 ⑥ merge-targets.txt 없음 → 0. 실행은 가짜 실행기로 바꿔 운영 대상 쓰기 0.
4. **영향받는 곳**: 다른 PC(merge-targets.txt 없으면 무동작) · 다른 세션(표식 파일 공유 → 1회) · 전파 대상 IFRS·ICMAI(사용자 11-11·11-29 «승인 대상 전파는 멈추지 말 것» 범위 · 기존 merge-to-target 의 백업·충돌 보호·메모리 판정 그대로) · 환경 변수 `ORCH_PROPAGATE_RETRY_MIN`(기본 30 · 0 = 끔).
5. **이번에 안 하는 것**: 커밋·push 마다 자동 전파(정책 변경) · post-merge 경로 수정 · INotification·AiTokenDash 대상 목록 변경 · 지금 밀린 86커밋의 수동 전파는 B6 커밋 뒤 별도 1회.
