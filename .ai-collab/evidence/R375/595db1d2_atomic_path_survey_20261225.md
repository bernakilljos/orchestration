# R375@595db1d2b19a4e97 — 설치 원자 전환 단일 경로 조사 + 결함 1 실행 재현 (2026-12-25 06:3x · 증거)

## 원문
- R375.md:5385 remaining «고정 SHA staging→backup→atomic switch→실행 ACK 단일 경로 및 실패 복구만 검증. 중복 전파 개발 금지.»

## 경로 조사 (Opus 독립 조사 · 코드 읽기 근거 · 원문 요구 + 코드 경로만 넘김)
| 단계 | 있음/없음 | 근거 |
|---|---|---|
| 고정 SHA | 있음 (merge-to-target 경로만) | `_resolve_pin` merge-to-target.py:1899-1910 · `_Snap.load` 317-336 · `--all` `_pin_on_main` 2134 · `_order_check` 1967-1994 · install.bat:168·01-core.bat:31 은 작업 트리 robocopy = 없음 |
| staging (판 전체 준비) | 없음 | 파일마다 임시 파일 → 바로 교체 (1235-1240) |
| 기존 판 backup | 부분 | 되돌리기 저널 `_txn_note` 1701-1727 (원본 .prior fsync → journal) · 백업 사본 2689-2690·2736·2751·2816 · install.bat:156·01-core.bat:21 robocopy 백업 반환 코드 미확인 |
| atomic switch | 파일 단위만 | `_write_atomic_raw` 1222-1273 (`os.replace` 1271 · no-clobber `os.link` 1259 · `_swap_existing` 1515-1586) · 여러 파일 한 번 전환 없음 |
| 실패 복구 | 있음 | `_txn_rollback` 1805 → `_txn_restore` 1748-1802 · 다음 실행 `_txn_recover` 1846-1859 (2394) |
| 실행 ACK | 전파와 연결 없음 | 전파 원장 loaded·executed·verified = UNKNOWN 고정 «대상 ACK 수신 경로 없음» (3698-3709) · `hook_load_ack.write_ack` 231-245 의 kit_head = 대상 저장소 HEAD(222-228) · release_sha 와 비교 안 함 |

## 결함 1 — 실행 재현 [확인 · 06:3x]
- 시험 `.claude/scripts/tests/test_595db1d2_kill_after_replace_20261225.py::test_kill_after_replace_before_done_is_rolled_back` — 자식 프로세스가 `_txn_done(…/.claude/rules/r1.md)` 순간 `os._exit(9)` (교체 끝 · done 줄 전).
- 결과: `_txn_recover` = «되돌림 0/1 · 외부 변경 보존 1: …r1.md (이 실행 뒤 외부에서 바뀜 — 보존)» → 이 실행이 쓴 새 판이 외부 변경으로 분류돼 남음 · 원인 `_txn_restore` merge-to-target.py:1768 (post_sha 없음 = 보존).
- 기존 df85 시험은 `_write_atomic` 호출 «직전» 종료만 봄 (test_r375_df85_txn_journal_20261214.py:19-31) → 이 구간 빈칸이었음.
- 고정: `xfail(strict=True)` (고치면 XPASS 로 실패 → 표시 제거). 수정은 아직 안 함 — 되돌리기 안전성 변경이라 착수 전 5줄 + 독립 검토 먼저.
- 수정 방향 후보(검토 전): 교체 직전 임시 파일 내용 해시를 저널 줄(`op=intent`, expected_post_sha)로 먼저 남기고 `_txn_load`·`_txn_restore` 가 post_sha 없을 때 이 값과 비교.

## 결함 1b — 실행 재현 [확인 · 06:3x]
- `::test_kill_before_replace_keeps_original` — 자식이 r1.md 를 대상으로 하는 `os.replace`/`os.link` 순간 `os._exit(9)`.
- 결과: 대상 `r1.md` **없음** · 같은 폴더에 `.r1.md.kit-merge-aside.<pid>.<id>`(원본)·`.r1.md.kit-merge.<pid>.<id>.tmp`(새 판) · `_txn_recover` = «되돌림 0/1 · 외부 변경 보존 1» → 파일 없는 상태 그대로 (`_swap_existing` 1515-1586 이 원본을 옆으로 옮긴 뒤 link · 그 사이 종료 · `_txn_restore` 1765 는 prior 있음·현재 없음 = 원본 아님 → 1768 보존).
- 보호 시험 `::test_external_edit_after_kill_after_replace_is_preserved` 통과 (종료 뒤 사람이 고친 내용은 보존 = 거짓 되돌림 없음 · 고친 뒤에도 유지해야 함).
- 결함 1 의 5줄에 추가해야 할 것: «현재 없음 + 같은 폴더 aside 파일 내용 == prior» 를 되돌림 대상으로 (aside → 원래 이름 no-clobber 복원).

## 결함 1 착수 전 5줄 (06:3x · 독립 검토 대기 · 코드 없음)
1. 완료 조건: `_write_atomic_raw` 가 임시 파일을 다 쓴 뒤·`os.replace`/`os.link` 직전에 저널에 `{"op":"intent","i":<note 의 i>,"post_sha":<임시 파일 내용 sha>}` 를 fsync 로 남김 · `_txn_load` 가 intent 를 읽어 ent["intent_sha"] 로 · `_txn_restore` 는 post_sha 가 없고 cur_sha == intent_sha 일 때만 원본으로 되돌림(그 밖은 종전대로 보존) · 재현 시험 xfail → XPASS(표시 제거 후 pass) · 기존 df85·merge_pin·parallel_propagation 계약 시험 전후 통과.
2. 실패 경로: 정상(intent → replace → done) / 예외(intent 쓰기 실패 = 대상 쓰지 않음 · 종전 note 실패와 같은 unsafe-held) / 강제 종료(intent 전 = 대상 원본 · intent 뒤 replace 전 = 대상 원본(cur==prior → 할 일 없음) · replace 뒤 done 전 = cur==intent → 되돌림) / 반쯤 쓴 intent 줄(_txn_load 가 깨진 줄 건너뜀 → intent 없음 = 종전 보존 · 안전 쪽) / 동시 실행(같은 대상 직렬화 기존 계약 유지 · 외부가 같은 바이트를 쓴 경우 = 이 실행 판과 구분 불가 → 되돌림 [한계 명시]).
3. 반례 시험: ① 기존 재현(교체 뒤·done 전) → 되돌림 ② intent 뒤·replace 전 종료 → 원본 그대로·저널 정리 ③ 교체 뒤·done 전 종료 + 외부가 다른 내용으로 수정 → 보존(외부 변경) ④ intent 줄 반쯤 → 보존(종전과 같음) ⑤ 새 파일(원본 없음) 교체 뒤·done 전 → 삭제로 되돌림.
4. 영향받는 곳: merge-to-target.py `_write_atomic_raw`(1222-1273)·`_txn_load`(1820대)·`_txn_restore`(1768) 만 · 다른 쓰기 경로(manifest·시험 사본 삭제)는 결함 2·3 별건 · 전파 대상 kit 사본 동일 · 저널 형식에 op 1종 추가(옛 판이 새 저널을 읽으면 intent 를 모르고 건너뜀 = 종전 동작).
5. 이번에 안 하는 것: 결함 2~5 · 판 전체 staging/switch · ACK 연결 설계.

## 결함 1 수정 5줄 독립 검토 (06:3x · Opus) = **불합격** · 다음 세션에서 재설계
- 결함 1 결정적 재현: `real_repair_chain.py repro` 3회 rc [1,1,1] DETERMINISTIC (원문 .claude/logs/repro/20261225_063002_577fd96c0bda0deb.txt).
- 높음 A (이미 있는 결함 · intent 로 범위 넓어짐): 부분 복구된 옛 저널이 남은 채(1857) 같은 커밋 재적용 성공 → 다음 실행 `_txn_recover`(2394)가 정상 결과를 옛 판으로 되돌림 — 저널과 그 뒤 실행의 순서·pin 대조 없음 · 함수 수준 확인(`_txn_restore([(f,b'P0',post_sha=sha(X))])` cur=X → 되돌림 1/1).
- 높음 B: 같은 경로 두 번 쓰기 → note 1회(1709-1710) · 앞 done 의 post_sha 와 비교해 결함 1 그대로 → 비교 대상 = 저널 순서상 마지막 기록(done/intent).
- 높음 C (같은 종류 누락): `_atomic_json` 2436-2441·2465 는 `_write_atomic_raw` 를 안 거침 → 같은 intent 필요.
- 중간 D: `_txn_journal_line` 1683-1690 반쯤 쓴 줄 미정리 → 다음 줄이 이어 붙어 통째 건너뜀 = 쓰였는데 되돌릴 기록 없음 (recovery 원장은 이미 처리 · 계약 재사용 필요).
- 중간 E: swap 분기 aside 뒤·link 전(= 결함 1b) / link 뒤·aside 삭제 전 두 칸.
- 낮음 F(link 뒤 tmp 하드 링크 고아) · G(intent 해시 = tmp 실제 내용 · 1255-1256 사이) · H(여러 저널 복구 순서 uuid = 무작위).
- 1b 추가 검토(06:3x): intent 만으로 1b 못 막음(대상 없음 cur_sha "" ) · 기존 recovery 원장은 알림만(2611 «자동 복구 안 함») · 1b 뒤 다음 실행 본문이 kit-only 로 새 판 put(2709·2714) + «복구 필요» rc 1 · 높음 R1: intent 를 넣으면 1b 옛 저널(intent=X) + 다음 실행이 같은 X 를 씀 → 그다음 recover 가 cur==intent 로 정상 결과를 되돌림(A 와 같은 뿌리) · 높음 R2: «prior 있음·현재 없음» 분기 없음 → 원장 intent aside 의 sha==prior_sha 면 os.link(aside,dst) no-clobber → aside 삭제 → 원장 restored · 중간 R3(.prior 로 복원하면 aside 남아 거짓 알림·두 번 복원) · R4(link 와 aside 삭제 사이 두 칸) · 낮음 R5(1b tmp 고아 미정리) · R6(intent 위치 = _swap_existing 호출 전) · 무효화 규칙 제안 = 새 실행 _txn_note 가 옛 저널 같은 경로에 op=superseded · 추가 반례 ⑥~⑩.
- 다음 세션: A 를 먼저(저널에 run 시각·pin · 대상 state applied 보다 옛 저널이면 보고만 [제안]) → B·C·D·E 를 같은 설계에 → 반례 시험 목록(검토 보고 7항) 먼저 작성 후 구현.

## 결함 후보 (코드 읽기 근거 · 재현 전)
- 2: 키트 시험 사본 삭제 `os.unlink`(2695) 앞에 `_txn_note` 없음 → rollback·recover 가 되살리지 않음.
- 3: manifest `man_p.write_text`(2846·2915) 비원자 + `_txn_done` 없음 → rollback 시 conflict · 반쯤 쓴 manifest 보존 · MEMORY.md append(2906-2908) 도 done 없음.
- 4: install.bat:156·01-core.bat:21 백업 robocopy 실패 무시.
- 5: ACK 단일 경로 = «ACK 판 SHA == release_sha» 비교 코드 자체 없음 → 무엇을 «실행 ACK» 로 볼지 설계 결정 먼저.
- [미확인]: 임시 파일 고아(`.kit-merge.*.tmp`·`hook-load-ack.json.tmp`) 정리 주체.
