# R375 BATCH11 증거 연결 (2026-12-12 · 검토 df005a1a «INDEPENDENT-20261212-BATCH11-EVIDENCE» 대응)

모든 `파일:줄` 은 이 절을 올린 커밋의 판 기준 · 시험은 12-12 재실행 결과 (명령: `python -X utf8 -m pytest -q -p no:cacheprovider <시험 파일>`).
표기: [확인] 이번에 직접 읽거나 실행 · [미확인] 증거 없음.

## c72fa64516d3412e — 검사기 3종 별도 인덱스 · 같은 반례 (실제 결함 1건 수정)
| 검사기 | 등록 | 인덱스 판정 지점 |
|---|---|---|
| ① pre-commit-full-check.sh | tool-dispatch REQUIRED_PRE (`.claude/hooks/tool-dispatch.py:112`) | `.claude/hooks/pre-commit-full-check.sh:59-68` (형식 grep · 실존 · 아니면 차단) |
| ② secret-scan.sh | 입구 `.claude/hooks/tool/secret_scan.py:16-28` (_PUBLISH_RX → Spawn) | `.claude/hooks/secret-scan.sh:33-44` (형식 + 커밋 수 NC=1) |
| ③ sec_scan pre-commit-secrets.sh | 입구 `.claude/hooks/tool/pre_commit_secrets.py:12-25` → Spawn | `plugins/sec_scan/hooks/pre-commit-secrets.sh` 인덱스 절 (형식 + NC=1) |
- [확인] **반례 시험이 ①② 만 검사하고 ③ 은 빠져 있었음** → `test_report_index_isolation.py` 의 `test_de63_all_checkers_refuse_ambiguous_index_forms`·`test_c72f_compound_command_cannot_hide_second_index` 에 ③ 추가 → **③ 실패 재현** (jq 없는 PC: 명령 추출 grep 이 첫 `\"` 에서 잘려 `GIT_INDEX_FILE="…" git commit` 이 'git commit' 판정에서 빠짐 → rc 0 · gitleaks 검사 0).
- 수정: ③ 명령 추출을 ① 과 같은 정본 순서(jq → python JSON → grep 최후)로. 수정 후 6/6 통과 (따옴표·작은따옴표·공백 경로·변수 5형식 × 3검사기 차단 · 복합 명령 5형식 × 3검사기 차단 · 정상 단일 형식 ①② 통과).
- staged blob: `test_f48f_scan_reads_staged_blob_and_every_repo` (같은 파일) 통과.

## 5e8dcebbe9ffdefe — 손상 원장 복구 ↔ 실제 Stop 경로
- Stop 경로 [확인]: `.claude/hooks/tool-dispatch.py:161` stop-request-ledger-gate → `.claude/hooks/stop-request-ledger-gate.sh:20` `request-ledger.py gate` → `.claude/scripts/request-ledger.py` `cmd_gate` (1641~) : `_load()` 실패(LedgerError) = rc 2 차단 + 손상 파일 보존 안내 (1648-1655) · 반복 해제 `_gate_loop_exceeded` (1649)
- 시험 [확인] `test_r303_ledger_safety.py` 13 passed — `test_unreadable_ledger_blocks_stop_instead_of_passing`(Stop 경로 rc 2) · `test_corrupt_ledger_recovers_from_prev_and_never_shrinks` · `test_corrupt_without_backup_refuses_instead_of_overwriting` · `test_killed_writer_mid_save_recovers_fast_without_loss` · `test_concurrent_cli_and_hook_writes_lose_nothing`
- 취소·알림 유실·재개: `test_r338_background_wait.py` (아래 묶음 실행에 포함 · 통과)
- 정리 스크립트가 원장 사본을 지우던 경로는 c7b4(0aab45c6)에서 제외 처리.

## f9a2bb9bac13e648 — UNKNOWN 소비자 목록 · 계정 fallback 경계
- 설정 정본 [확인]: `.claude/scripts/standing-requirements.py:134` `resolve_setting` (local > project > user 사슬 · 손상/접근 실패 = errors · 하위 값으로 단정 X)
- 소비자 목록 = 시험이 소스에서 자동 추출해 고정 대조: `standing-requirements.py:_effective_setting` · `:_effective_setting_ok` · `:main` (3곳 · 새 소비자 생기면 시험 실패) — `test_r322_korean_report_scope.py::test_f9a2_every_consumer_treats_unresolvable_setting_as_unknown`
- 계정 fallback [확인]: `.claude/scripts/statusline_context.py:1478` `_get_claude_account` — 파일 위치 정본 `claude_env.user_json()` (CLAUDE_CONFIG_DIR/.claude.json → 홈 .claude.json) · 계정 없음·읽기 실패 = «미확인» (다른 계정·추측 대체 없음) · `test_band_hw_account.py` 3 passed
- 중첩 비밀 마스킹: `::test_r375_f4f8_effective_output_masks_nested_secrets_keeps_normal`

## 0ba3b013ca07a1ee — MAX(ts) 변경 · 캐시 재분석 호출 경로
- heartbeat [확인]: `.claude/scripts/lib/vcs_capability.py:275` `last_edit_at` — `SELECT MAX(ts), path FROM file_audit WHERE session=? GROUP BY path` (파일별 최신 먼저 · 500행 선제한 제거)
- 소비자 2곳: `.claude/scripts/ai-collab-report.py:2532` `_claim_active` (2546) · `.claude/scripts/request-ledger.py:1490` `_claimed_by_other` (1504)
- 캐시 재분석 [확인]: `.claude/scripts/lib/tech_discovery.py:939` `product_plan` → 941 `classify_product_cached`(845) — 지문 같으면 재사용 · 손상 캐시·다른 지문·빈 reads = 다시 분석
- 시험: `test_review_queue_r375.py::test_0ba3_claim_records_owner_and_real_start_and_refuses_second_session` · `::test_e76c_real_edits_are_the_heartbeat_of_a_claimed_candidate`(501건 반례) · `test_r375_71_product_plan.py` (손상 reads)

## e76cb853f044f5e6 — 편집 heartbeat · 셸 편집 한계의 영향
- 기록 작성 [확인]: PostToolUse `Edit|Write` → `.claude/hooks/tool-dispatch.py:84` enforce-file-naming → `.claude/hooks/tool/enforce_file_naming.py:37` → `.claude/scripts/audit_file_write.py:55` INSERT file_audit (운영 orca.db 실적 7435행 전부 actor=claude·action=write)
- 소비자 2곳 = 위 0ba3 와 같음 (`_claim_active` · `_claimed_by_other`)
- 한계 영향: Bash(sed·python 패치)로만 고치면 file_audit 행이 없음 → 그 세션의 claim 은 claim 시각으로만 유지되고 `REPLAN_STALE_SEC`(6시간 · `ai-collab-report.py:2529`) 지나면 만료 → 다른 세션이 같은 후보를 잡을 수 있음. 6시간 안에는 claim 시각만으로 중복 착수 거부(위 0ba3 시험). 즉 «셸만 쓰는 6시간+ 작업» 에서만 중복 claim 가능 — 원문 착수 기준의 «실제 진척 증거» 는 편집 도구 경로에 한정됨을 명시.

## 11c50bb886345ba4 — transcript 위조 한계 ↔ 신뢰 경계
- 승인 기록 경로 [확인]: UserPromptSubmit → `.claude/hooks/prompt/user_approval.py:130/140` — 사용자 프롬프트 글자만 승인 후보 · `scheduled_by_agent`(78~) 가 세션 기록(+subagents jsonl)에서 AI 가 예약·작성한 같은 문구를 찾으면 승인 아님
- 경계: 세션 기록 파일과 승인 DB(orca.db) 는 같은 로컬 사용자 권한으로 쓰기 가능 → transcript 를 고칠 수 있는 주체는 승인 DB 자체도 고칠 수 있음 = 같은 신뢰 수준(로컬 계정) 안의 공격이라 이 게이트의 위협 모델 밖. 게이트가 막는 것 = AI·문서·도구 결과·예약 문구가 «사람 입력» 으로 둔갑하는 경로.
- 시험: `test_approval_gate_p0.py` (아래 묶음 통과) — 예약 문구·하위 작업 문구·사람 입력 없는 승인·비밀 파일 외부 전송 11 차단 + 정상 13 오차단 0

## ebd8c22f7646abc9 — 허용값 변경의 실제 선택기 호출부
- 정본 [확인]: `.claude/scripts/request-ledger.py:1573` `auto_continue_setting` → 1585 `independent_next` (1590 사용)
- 실제 호출부 2곳: Stop `request-ledger.py:1680` (`cmd_gate`) · Yield `.claude/hooks/tool/wait_with_work.py:23` (tool-dispatch.py:72 wait-with-work)
- 기준별 시험: 설정 계약 `test_r338_background_wait.py::test_ebd8_auto_continue_setting_contract` · 576 조합 `::test_ebd8_every_setting_combination_of_auto_continue` · 우선순위 `test_review_queue_r375.py::test_r375_next_candidate_priority_offline_external_excluded` · 기아 `::test_c0f9_aging_raises_old_candidates_with_cap_and_keeps_p0_first`·`::test_282e_fair_slot_under_infinite_p0_supply_and_urgent_exempt`·`::test_ebd8_fair_slot_is_kept_until_stale_unless_urgent` · 역전 `::test_c0f9_aging_does_not_preempt_active_claim_but_real_priority_does` · 중복 claim `::test_0ba3_…`·`::test_r375_f4f8_claim_auto_on_pick_heartbeat_and_release` · 설정 경계 `::test_282e_aging_env_validation_tz_and_future`
- 권한: independent_next 는 안내 문자열만 반환 · 승인 상태 변경 경로 없음.

## 묶음 실행 결과 (12-12)
- `test_review_queue_r375.py` `test_r338_background_wait.py` `test_r375_71_product_plan.py` `test_r322_korean_report_scope.py` `test_approval_gate_p0.py` → **309 passed**
- `test_r303_ledger_safety.py` 13 passed · `test_band_hw_account.py` 3 passed · `test_report_index_isolation.py` 6 passed (③ 추가 후)

## 같은 회차의 다른 증거 파일
- 83ba·d65d: `83ba_d65d_same_run_evidence.md` (+ `83ba_d65d_ab_raw.log` 원본 · `83ba_d65d_abc_probe.py`)
- 144a: `144a_blob_compare.py` · `144a_blob_compare_result.md` (12/12 · blob 소속 24개 확인)
- 54b3: `54b3_visible_window_probe.py` · `54b3_visible_window_result.jsonl` (3회 · visible·minimized · 포커스 유지 · 남은 창 0)
- 78e4: `78e4_cold_cache_measure.py` · `78e4_cold_cache_result.md` (cold 6→1)
- 2edc: `2edc_host_onfailure_probe.py` — 실제 CLI 호출(유료)이라 사용자 승인 대기 · 결과 미제출 [미확인]
