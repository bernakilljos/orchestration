# 595db1d2 되돌리기 저널 재설계 — 착수 전 5줄 (12-27 · 구현 전 · 독립 검토 대상)

근거: `595db1d2_atomic_path_survey_20261225.md` 36~45줄 (결함 1·1b · 12-25 수정안 독립 검토 불합격 A·B·C·R1~R6)
대상 코드: `.claude/scripts/merge-to-target.py` `_write_atomic_raw`(1253) · `_swap_existing`(1546) · `_txn_note`(1732) · `_txn_done`(1761) · `_txn_restore`(1779) · `_txn_load`(1849) · `_txn_recover`(1877) · `_txn_begin`(1893) · `_atomic_json_raw`(2927) · 호출부 2877~2881
추가로 찾은 같은 뿌리 [확인 · 코드 읽기]: 저널 폴더 이름 = `uuid4().hex`(2881) → `_txn_recover` 의 `sorted(...)`(1883) 는 실행 순서가 아니라 무작위 순서.

## 설계 (기록 형식 · 판정 규칙)
- 저널 첫 줄 `{"op":"begin","t_ns":<time_ns>,"pin":<pin>}` (`_txn_begin`) — 실행 순서 = t_ns (옛 저널은 begin 없음 → 폴더 mtime 으로 대체 · 그 저널은 «옛 형식» 표시)
- 교체 직전 `{"op":"intent","i":<note i>,"post_sha":<임시 파일 sha>,"tmp":<임시 경로>,"aside":<옆 이름|null>}` + fsync — `_write_atomic_raw` 에서 임시 파일을 다 쓰고 모든 확인(guard·부모 신원·소유) 뒤, `_swap_existing`·`os.link`·`os.replace` 호출 **전** · `_atomic_json_raw` 도 같은 도우미(`_txn_intent`) 로 (C)
- 경로별 «이 실행이 쓴 내용» = 그 저널의 intent·done post_sha **전부의 집합** (B: 같은 경로 두 번 쓰기 · 둘째 intent 뒤 교체 전 종료여도 첫 done 판이 집합에 있음)
- 복구 순서 = t_ns **새것부터** · 더 새 저널이 같은 경로를 note 했으면 옛 저널의 그 경로는 «뒤 실행이 다시 씀 — 보고만»(되돌리지 않음) (A·R1)
- 대상 없음 + prior 있음 + intent.aside 가 있고 그 파일 sha == prior_sha → `os.link(aside, dst)`(덮지 않음) → aside 삭제 → 복구 원장 `restored` (1b·R2) · aside 가 있으면 `.prior` 보다 aside 우선 (R3) · 대상 == prior 이고 aside(sha==prior) 가 남음 → aside 만 삭제 (R4) · intent.tmp 가 남고 sha == intent.post_sha → 삭제 (R5)

## 착수 전 5줄
1. **완료 조건**: `test_595db1d2_kill_after_replace_20261225.py` xfail 2건 → 표시 제거 후 통과 · 같은 파일 «외부 수정 보존» 시험 계속 통과 · 아래 3번 반례 전부 통과 · 기존 계약 시험(df85 txn_journal · parallel_propagation · merge_pin 류 — `grep _txn_ tests/` 전부) 수정 전후 통과 · 옛 판 사본으로 역검증(새 반례가 옛 판에서 실패).
2. **실패 경로**: 정상(done 까지) / 예외(`_txn_rollback` = 같은 `_txn_restore` 규칙) / 강제 종료 ① note 전 ② note 뒤 intent 전 ③ intent 뒤 aside 이동 전 ④ aside 이동 뒤 연결 전(1b) ⑤ 교체·연결 뒤 done 전(1) ⑥ done 뒤 저널 정리 전 / 반쯤 쓴 결과: 저널 마지막 줄 잘림 · 임시 파일 고아 · aside 고아 · `.prior` 만 있고 note 줄 없음 / 동시 실행: 복구는 대상 잠금 안에서만(기존 2877) · 같은 경로 두 번 쓰기 · 부분 복구로 남은 옛 저널 + 그 뒤 성공한 실행(A·R1).
3. **반례 시험** (2번 칸마다 1개 · 구현 전 작성해 옛 판 실패 확인): K3 intent 뒤 이동 전 종료 → 원본 그대로·고아 tmp 삭제 · K4(=1b) → aside 로 원본 복원·aside 0 · K5(=1) → 원본 복원 · K6 done 뒤 종료 → 원본 복원 · T1 마지막 줄 잘림 → 그 쓰기는 시작 전으로 처리 · B 같은 경로 2회 쓰기 뒤 둘째 intent 와 교체 사이 종료 → 원본 복원 · A 옛 부분 복구 저널 + 다음 실행 성공 → 그다음 실행이 정상 결과를 되돌리지 않음 · C `_atomic_json_raw` 교체 뒤 종료 → 원본 복원 · E 외부 수정(죽은 뒤 사람이 고침) → 보존 · R4 연결 뒤 aside 삭제 전 종료 → aside 만 정리 · 옛 형식 저널(begin·intent 없음) → 종전 규칙 그대로.
4. **영향받는 곳**: merge-to-target 을 쓰는 모든 전파(`--all` · 단일 대상) · 대상 `.claude/state/kit-merge-txn/` 저널 형식(필드 추가 · 옛 저널 읽기 호환) · 복구 원장(`_recovery_log_for`) · 다른 PC = 같은 코드 · 환경 변수 추가 없음 · Windows(하드 링크) 와 POSIX 같은 경로.
5. **이번에 안 하는 것**: 실행 ACK 단일 경로(survey 51줄 · 설계 결정 먼저) · 고정 SHA staging 변경 · install 계열 robocopy 경로 · 하드 링크 미지원 파일 시스템(기존대로 보류) · 저널 보존 기간 정책.

## 정정·반례 실행 (12-27 07:08 · 구현 전 · 현재 판)
- 설계 정정 (A): 성공한 실행은 끝에 자기 저널을 지우므로(`_txn_end(True)`) «더 새 저널이 같은 경로를 note 했으면» 규칙은 그 근거가 사라진 뒤에 필요하다 → 새 실행의 `_txn_note` 가 **남아 있는 옛 저널**의 같은 경로에 `{"op":"superseded","path":…,"by":<run>}` 를 fsync 로 덧붙이고, 복구는 superseded 경로를 «뒤 실행이 다시 씀 — 보고만» 으로 둔다.
- 반례 시험 `.claude/scripts/tests/test_595db1d2_txn_kill_points_20261227.py` 7개 · 현재 판(구현 전) 결과 **5 failed / 2 passed** [확인 · 표적 pytest 23.7s]:
  | 시험 | 결과 | 원문 |
  |---|---|---|
  | K3 이동 직전 종료 | 실패 | «되돌림 1/1» 인데 트리 다름 = 임시 파일 고아 (R5) |
  | R4 연결 뒤 aside 삭제 전 | 실패 | «되돌림 0/1 · 외부 변경 보존 1: r1.md» |
  | T1 done 줄 잘림 | 실패 | «되돌림 0/1 · 외부 변경 보존 1: r1.md» |
  | C provenance json 교체 뒤 | 실패 | «되돌림 4/6 · 외부 변경 보존 2: kit-merge-provenance.json, kit-merge-manifest.json» |
  | B 같은 경로 두 번 | 실패 | «되돌림 0/1 · 외부 변경 보존 1: f.txt» |
  | K6 done 뒤 종료 | 통과 | 지킴 시험 (구현 뒤에도 통과해야 함) |
  | A 옛 부분 복구 저널 + 뒤 실행 성공 | 통과 | 지킴 시험 (intent 집합만 넣으면 실패하게 됨 → superseded 필요) |

## 독립 검토 1회 (12-27 07:11 수신 · Opus · 구현 전) = **불합격** (높음 3 · 중간 6 · 낮음 6)
- 높음 1 (A·R1): «더 새 저널» 규칙은 성공 실행이 저널을 지워 근거가 사라짐 → 위 정정(옛 저널에 superseded 덧붙임)과 같은 결론 · 대체된 항목은 «해결됨»으로 세어 저널 정리 (중간 5)
- 높음 2: 확인 실패로 취소된 쓰기(changed-held)의 intent 도 집합에 들어감 → «쓰려 했던 판» 까지 범위가 넓어짐 → 취소 때 `{"op":"cancel","i"}` 로 그 intent 를 무효화해야 함
- 높음 3 (1b): aside 복원 조건 «sha == prior» 가 좁음 (B×1b 에서 aside=A · changed-held 되돌림 전 종료 aside=U) → 대상이 없고 aside 가 이름·부모 검사를 통과하면 내용과 무관하게 덮지 않는 연결로 먼저 되살린 뒤 일반 규칙
- 중간: 순서 = 벽시계 t_ns X → 대상 잠금 안 단조 seq · intent 쓰기 실패 = 쓰지 않음 + 줄 중간 잘림(D) 처리 · 저널의 tmp/aside 경로는 같은 부모·이름 규칙(`_ASIDE_RX` 1447)·대상 안·부모 신원 검사 뒤에만 삭제·연결 · `_swap_existing` 함수 모양 변경(aside 이름 미리)과 복구 원장(kit-merge-recovery.jsonl)과의 정본 관계 · R3 «aside 우선» 의 경합 재확인
- 낮음: 영향 시험 선택 = `_txn_` grep 2파일이 아니라 `_write_atomic`·`_swap_existing`·`_atomic_json`·aside 를 다루는 8파일 · R4 뒤 외부 삭제와 aside 복원 충돌(한계로 명시) · 원장 밖 경로(`_state_save`) intent 생략 · begin 실패 처리 · 상태 run_id 와 저널 id 연결
- 다음: 설계 2판(위 반영) 작성 → 추가 반례(B×1b · changed-held 전 종료 · intent 쓰기 실패 · 줄 중간 잘림 · 조작된 저널 경로 · 대체 저널 정리 · 옛 형식) 먼저 작성 → 독립 검토 2회 → 구현

## 설계 2판 (12-27 07:20 · 1회 검토 반영 · 구현 전 · 2회 검토 대상)

### 기록 (저널 줄 · 모두 fsync · 쓰기 실패 = 그 대상 쓰지 않음)
| op | 언제 | 내용 | 실패하면 |
|---|---|---|---|
| begin | `_txn_begin` (대상 잠금 안) | seq = 남은 저널의 begin.seq 최댓값+1 (옛 형식 0) · t_ns(표시용) · pin · 상태 run_id | 저널 못 만듦 = 기존처럼 rc 2 · 대상 변경 없음 |
| note | `_txn_note` 첫 쓰기 (기존) | prior · prior_sha · absent · parent | 기존: unsafe-held |
| superseded | `_txn_note` 새 항목을 만들 때 · 남은 **옛 저널** 마다 같은 경로가 있으면 그 저널에 | path · by_seq | unsafe-held (뒤 실행이 옛 저널을 무효화하지 못하면 쓰지 않음 · 높음 1) |
| intent | 모든 확인(guard·부모 신원·소유) 뒤 · `os.link`/`_swap_existing`/`os.replace` **직전** · `_write_atomic_raw` 와 `_atomic_json_raw`(원장에 있는 경로만 · `_state_save` 는 생략) | i · post_sha(임시 파일 내용) · tmp | unsafe-held / False |
| aside | `_swap_existing` · 복구 원장 intent 뒤 · 원본 이동 **직전** | i · aside 이름 | unsafe-held (이동 전) |
| cancel | intent 뒤 교체가 일어나지 않은 채 예외로 끝날 때 (`_write_atomic_raw` except · `_swap_existing` 의 `_restore` 성공 · 새 파일 생겨 연결 실패) | i · post_sha | 최선 노력 · 실패하면 그 판이 «이 실행 것» 집합에 남음 (한계 · 보고) |
| done | 기존 | post_sha | 기존 |
- 줄 잘림(D): `_txn_journal_line` 이 파일 끝이 줄바꿈이 아니면 먼저 `\n` 을 써서 잘린 줄을 닫고 새 줄을 씀 (`_recovery_append` 계약 재사용) · `_txn_load` 는 해석 못 하는 줄만 건너뜀

### 복구 규칙 (`_txn_recover` · 대상 잠금 안 · seq 큰 저널부터)
1. superseded 경로 = «뒤 실행이 다시 씀» → **해결됨** (되돌리지 않음 · 저널 정리 조건에 셈)
2. 부모 신원 다름 = 기존대로 충돌 보존
3. 저널의 aside·tmp 경로는 **검사 뒤에만** 사용: 같은 부모 · 이름 규칙(aside = `_ASIDE_RX` · tmp = `.{이름}.kit-merge.<pid>.<12hex>.tmp` 또는 `.{이름}.<pid>.<12hex>.tmp`) · 일반 파일(링크 아님) · 대상 루트 안
4. 대상 없음 + prior 있음 + 검사 통과한 aside 있음 → **내용과 무관하게** `os.link(aside, 대상)`(덮지 않음 · 그 사이 생긴 파일 있으면 충돌 보존) 로 먼저 되살림 (높음 3 · B×1b · changed-held 되돌림 전 종료)
5. 일반 규칙: 현재 = prior → 해결 · 현재 sha ∈ (intent − cancel) ∪ done = «이 실행 것» → 기존 방식(임시 파일 → 교체 직전 재확인 → 교체)으로 prior 복원 · 그 밖 = 충돌 보존
6. 최종 = prior 이면 검사 통과한 aside·tmp 중 내용이 prior 또는 «이 실행 것» 인 것만 삭제 → 복구 원장(kit-merge-recovery.jsonl)에 `restored` 한 줄 (복구 원장 = 알림용 · 되돌리기 판단 정본 = 저널)
7. 저널의 모든 항목이 해결되면 저널 폴더 삭제 · 하나라도 충돌이면 남김 (다음 실행의 superseded 로 풀림)
- 한계 (명시): R4 칸(새 판 연결 뒤·aside 삭제 전) 종료 뒤 사람이 대상을 지우면 4번이 옛 판을 되살림 = 외부 삭제 미보존 · 외부가 우리와 같은 바이트를 쓴 경우 구분 불가 · cancel 기록 실패

### 착수 전 5줄 (2판)
1. **완료 조건**: 12-25 재현 2건 xfail 제거 후 통과 · kill_points 7개 + 아래 추가 반례 전부 통과 · 영향 시험 7파일(test_23538762_copy_interrupt · test_595db1d2 2개 · test_merge_pin · test_r375_df85_real_kill · test_r375_df85_txn_journal · test_r375_parallel_propagation) 수정 전후 통과 · 옛 판(i4/m2t.pre_595.py) 역검증 · 단언은 «최종 바이트 == 실행 전» «저널 폴더 0개» 처럼 결과 하나씩
2. **실패 경로**: 정상 · 예외(intent/aside/superseded 쓰기 실패 = 쓰지 않음 · 교체 취소 = cancel) · 강제 종료(begin 전 · note 뒤 · intent 뒤 · aside 줄 뒤 이동 전 · 이동 뒤 연결 전 · changed-held 되돌림 전 · 교체 뒤 done 전 · done 뒤 · 복구 도중) · 반쯤 쓴 결과(마지막 줄 잘림 · 줄 중간 잘림 · tmp/aside 고아 · 조작된 경로) · 동시(같은 경로 2회 · 옛 부분 복구 저널 + 성공 실행 · 시계 역행 = seq 라 무관)
3. **추가 반례**: B×1b · changed-held 되돌림 전 종료(aside=U → U 보존) · intent 쓰기 실패(대상 그대로) · 줄 중간 잘림 뒤 다음 줄 · 조작된 aside 경로(대상 밖 파일 그대로) · superseded 뒤 옛 저널 정리 · 옛 형식 저널(begin·intent 없음 = 종전 규칙) · 복구 도중 종료 뒤 재복구
4. **영향받는 곳**: merge-to-target 모든 전파 · `_swap_existing` 에 i 전달(함수 인자 추가 · 호출부 1곳) · 저널 형식(필드 추가 · 옛 저널 호환) · 복구 원장 restored 기록 · 다른 PC 같은 코드 · 환경 변수 없음
5. **이번에 안 하는 것**: 실행 ACK 단일 경로 · 고정 SHA staging · install 계열 robocopy · 하드 링크 미지원 FS · 저널 보존 기간 · 결함 2·3(시험 사본 unlink · manifest 비원자 쓰기) · 외부 동일 바이트 구분

### 추가 반례 작성 (12-27 07:23 · 구현 전 · 현재 판)
- kill_points 시험 11개 = **8 failed / 3 passed** [확인 · 표적 pytest 26s] · 새로 넣은 4개: B×1b(대상 사라짐) 실패 · changed-held 되돌림 전 종료(대상 사라짐 · U 가 aside 에만) 실패 · 복구 도중 종료(옛 판은 복구가 되돌리기를 시도하지 않음) 실패 · 옛 형식 저널(지킴) 통과
- 아직 구현 API 에 기대는 반례(intent 쓰기 실패 · 줄 중간 잘림 · 조작된 aside 경로 · superseded 뒤 옛 저널 정리)는 구현과 함께 작성
