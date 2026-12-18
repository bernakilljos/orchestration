# R375 c871b790b7967045 비용 집중 파일 3개 단독 분해 (2026-12-19 07:5x KST · 코드 변경 없음)

- 대상: 기존 `R824_cost_fixture_20261218.md` 가 측정하지 않은 3개 — test_review_queue_r375 · test_52603ca4_decision_unit_20261214 · test_r375j_memory_admission
- 방법 [확인]: 파일마다 단독 `pytest -q --durations=0` (게이트·다른 시험 없음 · 일꾼 1) · setup/call/teardown 합은 pytest durations · 자식 명령은 시험 파일 무변경으로 실행 때만 `c871b790_child_cmd_counter_sitecustomize.py` 를 PYTHONPATH 에 넣어 `subprocess.run` 횟수·시간과 `Popen` 생성 수를 프로세스별 기록 (이 폴더)

| 파일 | 전체 wall | setup 합 | call 합 | teardown 합 | 시험 프로세스의 자식 명령 | 모든 프로세스(자식 포함) | 상위 자식 명령 | 가장 느린 시험 |
|---|---|---|---|---|---|---|---|---|
| test_review_queue_r375 | wall 155.30s | setup 0.0 | call 154.2 | teardown 0.0 | 시험 프로세스 run 384회 152.4s · Popen 384 | 전체 프로세스 176 · run 합 870 · Popen 합 892 | py:ai-collab-report.py 141회 88.7s, git push 40회 21.2s, git pull 34회 20.2s, git fetch 17회 7.3s | top: test_c0f9_c_structured_approval_signal_trusted_remote_exact_sha(call 27.8), test_0600_key_level_scope_closure_accepts_mismatched_criterion_names(call 26.3) |
| test_52603ca4_decision_unit_20261214 | wall 197.84s | setup 0.1 | call 196.7 | teardown 0.0 | 시험 프로세스 run 601회 195.0s · Popen 601 | 전체 프로세스 126 · run 합 1212 · Popen 합 1212 | py:ai-collab-report.py 110회 84.4s, git push 93회 47.2s, git fetch 78회 33.5s, git commit 81회 12.1s | top: test_6f8a_cross_clause_scope_does_not_spread(call 31.4), test_18b6beed_bare_other_scope_rejected_both_paths(call 29.7) |
| test_r375j_memory_admission | wall 121.31s | setup 0.1 | call 120.4 | teardown 0.0 | 시험 프로세스 run 0회 0.0s · Popen 0 | 전체 프로세스 45 · run 합 59 · Popen 합 75 |  | top: test_66_chunk_real_run_collection_set_exact_ids_and_learns_peaks(call 34.6), test_user_1202_chunked_run_completes_under_low_headroom(call 8.7) |

## 해석 [확인]
- 3개 모두 준비·정리(setup/teardown)는 0.1초 이하 → fixture 공유로 줄일 준비 비용 없음 (기존 4개 파일 결론과 같음)
- review_queue: 시험 프로세스 자식 run 384회 = 152.4초 = call 의 99% · 그중 ai-collab-report.py 실행 141회 88.7초 · 임시 저장소 push/pull/fetch 91회 48.7초 — 시험이 검증하려는 실제 협업 동작
- 52603ca4: 자식 run 601회 = 195.0초 = call 의 99% · ai-collab-report.py 110회 84.4초 · push 93회·fetch 78회·commit 81회 — 두 소비 경로(Git CLI) 실제 재현 시험
- memory_admission: 시험 프로세스 직접 subprocess.run 은 0 · 자식 프로세스 45개(중첩 pytest·일꾼) 합 run 59·Popen 75 · 가장 느린 시험 test_66(34.6초)은 실제 묶음 실행(중첩 pytest)
- 결론: 비용은 시험이 확인하는 실제 동작(자식 명령·중첩 pytest) 자체 · 공유 가능한 준비 비용 없음 → 4순위 공유 대상 없음 (변경 없음)

## 남은 조건
- 없음 (3개 파일 미측정 해소) · 자식 명령 시간은 subprocess.run 만 계측(Popen 직접 대기 시간은 횟수만) [한계 명시]
