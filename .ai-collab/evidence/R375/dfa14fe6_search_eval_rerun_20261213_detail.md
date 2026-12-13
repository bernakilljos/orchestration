# R375 dfa14fe6 — 검색 평가 결과 (P2 · 기준 측정 · 개선 전)

- 실행 시각: 2026-12-13T23:55:18 · Python 3.11.9 · 반복 5회/질의 · k=(1, 3, 5)
- 생성: `dfa14fe6_search_eval_measure.py` 실행 출력 (손으로 쓴 수치 없음) · 소스·운영 상태 파일 무변경 (임시 복사본만)
- py_compile: PASS
- improvement.db: 미측정(이 PC에 없음)

## A. 경험 검색 (inject_experience._extract_keywords + _find_experiences · orca.db problem_solutions)

- DB 행 32개 · 열: id, ts, session_id, problem, category, keywords, approach, solution, files_modified, commands_run, verified, reusable_score, problem_hash, hit_count, last_hit_ts
- **누락 열**: ['experience_type', 'apply_count'] · 실제 SELECT 실행 결과: `OperationalError: no such column: experience_type`
- 정책상 노출 가능 행(experience_tier ≠ None): [519, 547, 548, 552] (나머지는 해결책 빈칸·모델 이름 나열·붙여 넣은 원문으로 노출 제외)
- 프로젝트 marker (own, others): [['orchestration', 'orchestration_v1'], ['lottoclaude', '주차']]
- 노출 가능하지만 프로젝트 격리로 항상 제외되는 행: {519: ['lottoclaude', '주차']} (본문·해결책 칸에 다른 대상 이름이 들어 있음 → 이 프로젝트 기록인데도 제외)
- 호출: current_project=<REPO> · DB=임시 복사본 · `_own_db` 는 원래 DB 위치 기준으로 고정 · `_update_hits` 차단 · top=5 평가 (훅 실제 노출은 3)

| 모드 | 질의(정답 있음/부정) | P@1 | P@3 | P@5 | R@1 | R@3 | R@5 | MRR | 결과 0건 질의 | 부정 질의 중 결과 있음 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A0 실제 스키마 그대로 (운영 DB 복사본) | 24 (16/8) | 0.375 | 0.125 | 0.075 | 0.123 | 0.123 | 0.123 | 0.375 | 16 | 0 | 1.289 | 2.695 |
| A1 복사본에 누락 열만 추가 (값 NULL) | 24 (16/8) | 0.375 | 0.125 | 0.075 | 0.123 | 0.123 | 0.123 | 0.375 | 16 | 0 | 1.144 | 2.012 |

A1 노출 가능 정답만 기준(정답 ∩ 노출 가능 행) MRR: 0.857 (해당 질의 7개)

### A1 오인 지표 (반환 항목 기준)

- 반환 항목 8개 · 무관 2 · 검증완료 아님(후보/근거 후보) 8 · 30일 초과 0 · STALE/ARCHIVED 0 · [검증완료] 표시 0
- 1위가 있는 질의 8개 중 1위 무관 2 · 1위가 미검증 또는 30일 초과 8
- verified=1 깃발 행 7개 → 등급 verified 0 · 노출 제외(None) 7 (깃발만으로 검증완료 표시 안 함 = 경계 유지)

### 경계 시험 (후보 → 검증 → 재사용 · 복사본만)

- PASS · STALE 표시 행은 제외 (id 547 · 결과 [])
- PASS · 같은 세션의 success 만 → verified 아님 (id 547 · 등급 evidence)
- PASS · 다른 세션 success + 근거 → verified (id 547 · 등급 verified)
- PASS · 다른 세션 success 뒤 최근 fail → candidate (id 547 · 등급 candidate)
- PASS · 다른 판(지문 다름) success 는 물려받지 않음 (id 547 · 등급 evidence)

### 질의별 (A1)

| qid | 질의 | 정답 수(노출가능) | 반환 id[등급] | RR |
|---|---|---|---|---|
| qa01 | git pull하고 전파해 | 21(2) | 547[evidence✓] | 1.00 |
| qa02 | 우선 git pull 받고 현행화하자 | 21(2) | 547[evidence✓] | 1.00 |
| qa03 | git pull and propagate to targets | 21(2) | 547[evidence✓] | 1.00 |
| qa04 | 왜 갑자기 꺼져 | 7(0) | (없음) | 0.00 |
| qa05 | dpc_watchdog_violation 오류로 자꾸 재부팅됨 | 2(0) | (없음) | 0.00 |
| qa06 | 메모리 문제로 재부팅되는지 램 점검 확인해봐 | 3(0) | (없음) | 0.00 |
| qa07 | 외장하드 인식이 안돼 방법 없어 | 2(1) | 547[evidence✓] | 1.00 |
| qa08 | Update installed Restart to update 이건 뭐야 | 3(1) | 547[evidence✓] | 1.00 |
| qa09 | 백그라운드로 도는 작업 때문에 토큰이 많이 달아 닫아 | 2(0) | 552[evidence✗] | 0.00 |
| qa10 | bypass permissions on 이거 해줘 | 1(1) | 548[evidence✓] | 1.00 |
| qa11 | 20분마다 git pull 확인하고 전파해 | 2(1) | 547[evidence✗] | 0.00 |
| qa12 | 지시문 다시 보고 해 | 1(0) | (없음) | 0.00 |
| qa13 | 주차 폴더랑 현행화해야지 | 1(0) | (없음) | 0.00 |
| qa14 | f드라이브 마우스 오른쪽 메뉴 | 1(0) | (없음) | 0.00 |
| qa15 | blue screen reboot memory XMP | 5(0) | (없음) | 0.00 |
| qa16 | watchdog violation reboot 원인 | 2(0) | (없음) | 0.00 |
| qa17 | This session is being continued from a p | 0(0) | (없음) | 0.00 |
| qa18 | Playwright 스크린샷 캡처로 화면 검증 | 0(0) | (없음) | 0.00 |
| qa19 | docx 페이지 fit 검증 이미지 비율 | 0(0) | (없음) | 0.00 |
| qa20 | approval gate 위험 명령 승인 요청 | 0(0) | (없음) | 0.00 |
| qa21 | request ledger n/n 완료 전 보고 금지 | 0(0) | (없음) | 0.00 |
| qa22 | Codex 위임 task-instruction 작성 | 0(0) | (없음) | 0.00 |
| qa23 | The fix With the tests From the build | 0(0) | (없음) | 0.00 |
| qa24 | OCR 신뢰도 계산 로직 수정 | 0(0) | (없음) | 0.00 |

## B. 규칙·기억 검색 (lookup-rule.search · CLI 기본 = BM25 키워드 · 재정렬 끔)

| 색인 | 항목 | 자기질의 제목 1위 | 자기질의 첫 제목줄 1위 | 기억 제목 1위 | 유효 | 질의 | P@1 | P@3 | P@5 | R@1 | R@3 | R@5 | MRR | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 기존 색인 복사본 (운영 CLI 가 실제로 읽는 rules.json) | 589 | 48/54 | 54/54 | 5/5 | 유효 | 32 | 0.781 | 0.302 | 0.188 | 0.766 | 0.875 | 0.906 | 0.845 | 12.050 | 18.016 |
| B2 현재 코드로 새로 만든 색인 (임시 폴더 · 운영 색인과 비교용) | 391 | 71/77 | 76/77 | 5/5 | 유효 | 32 | 0.812 | 0.292 | 0.188 | 0.781 | 0.844 | 0.906 | 0.859 | 6.568 | 9.930 |

### B1 기존 색인 복사본 (운영 CLI 가 실제로 읽는 rules.json)

- 종류별 항목: {'rule': 54, 'memory': 250, 'script': 199, 'hook': 86} · 기억 출처: {'다른 프로젝트#0': 12, '다른 프로젝트#1': 226, '이 프로젝트': 12} · 색인 수정 시각: 2026-11-12T23:06:47
- 디스크 규칙 rules 55 + rules-ref 22 = 77개 vs 색인 규칙 54개 · CLAUDE.md § 7 항목 0개
- 상위 5 안 같은 id 중복(rules ↔ rules-ref 등) 질의 1개 (지표는 중복 제거 후 계산)
- 무효 판정 검사: 같은 점수·알파벳 순 질의 0 · 전부 0점 질의 0 → 유효
- 반환 160개 중 다른 프로젝트 기억 59 · 대체됨(stale) 0 · script/hook 49 · 결과 0건 질의 0
- 프롬프트 훅 경로 recall(limit 2): 결과 있는 질의 30/32 · 정답 포함 28
- 자기 질의 실패 6건: title:file-naming→rank 2 (1위 enforce-file-naming); title:frontmatter→rank 2 (1위 rollback-skill-frontmatter); title:indentation→rank 2 (1위 check-indentation); title:six-guards→rank 2 (1위 stop-six-guards); title:teaching-doc→rank 2 (1위 verify-teaching-doc-sections); title:user-emotion→rank 2 (1위 detect-user-emotion)

| qid | 질의 | 정답 | 상위 5 (✓정답) | RR |
|---|---|---|---|---|
| qb01 | 위험 명령 승인 없이 실행 금지 | approval-gate-rules | approval-gate-rules✓, approval-gate, test-phase1-vertical-poc, memory-candidate, feedback_no_visible_windows | 1.00 |
| qb02 | rm -rf git push --force 승인 요청 | approval-gate-rules | approval-gate-rules✓, project_loop_commit_gotchas, block-file-deletion, secret-scan, project_permission_matrix_not_enforced | 1.00 |
| qb03 | 대상 확정 첫 응답 첫 줄에 대상 명시 | direction-first | direction-first✓, feedback_report_with_timestamp, user-emotion, reference_install_paths, cert-and-physical-ai-plan | 1.00 |
| qb04 | 전체 문구 달라고 했는데 쪼개고 줄이고 되묻는다 | complete-output | complete-output✓, lecture-doc-one-file, feedback_research_before_action, no-visible-windows, project_dead_session_key_user_id | 1.00 |
| qb05 | 고집 부리지 마 결정 존중 | d8-no-stubborn | d8-no-stubborn✓, feedback_admin_password_user_choice, feedback_save_memory_always, project_pc_bsod_xmp, project_askweb_bridge_todo | 1.00 |
| qb06 | 거짓 PASS 보고 mojibake 깨짐 검증 | no-false-report | no-false-report✓, feedback_subagent_git_add_all_danger, scan-mojibake, audit-mojibake, fix_mojibake | 1.00 |
| qb07 | CMD 창 띄우지 마 테스트 프로세스 닫아 | no-visible-windows | no-visible-windows✓, block-visible-windows, feedback_no_visible_windows, feedback_no_visible_cmd_strict, index-rule-on-edit | 1.00 |
| qb08 | 수정했다며 왜 안 됐어 증명 | verify-after-edit-mandatory | verify-after-edit-mandatory✓, feedback_admin_password_user_choice, feedback_aggressive_dev, hourglass-audit, feedback_always_verify_visually | 1.00 |
| qb09 | Request Ledger n/n 완료 전 보고 금지 | execution-contract | stop-request-ledger-gate, execution-contract✓, request-ledger, six-guards, health-check | 0.50 |
| qb10 | Codex 위임 task-instruction 작성 | codex-rules, execution-contract | feedback_never_idle_codex_gemini, codex-rules✓, feedback_codex_never_idle_final, feedback_reboot_codex_gemini, auto-dispatch | 0.50 |
| qb11 | Gemini review auto adopt policy | gemini-review-policy | gemini-review-policy✓, feedback_auto_routing, file-locking-policy, feedback_reboot_codex_gemini, cleanup-policy | 1.00 |
| qb12 | PowerShell ps1 UTF-8 BOM 한글 깨짐 | language-standards | feedback_ps1_utf8_bom, feedback_bat_ascii_only, project_session_dies_settings_bom, feedback_auto_fix_encoding, fix_mojibake | 0.00 |
| qb13 | file locking same file concurrent wr | file-locking-policy | file-locking-policy✓, hook-gemini-recap, project_lotto_draws_shifted_naver, project_platform_ops_mode_20260923, audit_file_write | 1.00 |
| qb14 | plugins sync .claude 직접 편집 금지 | sync-workflow | sync-workflow✓, sync-plugins, sync-plugins, reference_sync_protection, check-infra-sync | 1.00 |
| qb15 | subagent parallel delegation worktre | execution-contract, subagent-delegation | subagent-delegation✓, log-subagent, verify-subagent-confidence, subagent-needs-opus, feedback_subagent_git_add_all_danger | 1.00 |
| qb16 | teaching doc 8 sections diagram 교재 | teaching-doc | verify-teaching-doc-sections, teaching-doc✓, build-korean-html-diagrams, verify-image-fit, build-korean-diagrams | 0.50 |
| qb17 | 간헐적 실패 테스터별 결과 다름 | environment-dependent-bug | project_backtest_prize_and_seed, adaptive-audit, run-language-tests, dedupe-agent, test-phase1-e2e-real | 0.00 |
| qb18 | 계측 파일 append 증분 비교 | measurement-two-deaths | measurement-two-deaths✓, reference_session_history_db, daily-artifact-refresh, session-history-db, project_loop_commit_gotchas | 1.00 |
| qb19 | 30초 실측 30분 추론 이력 먼저 | investigation-discipline | investigation-discipline✓, feedback_no_visible_thinking, reference_session_history_db, java-weekly-feedback-style, feedback_report_with_timestamp | 1.00 |
| qb20 | MCP npm view package verify cmd /c n | mcp-install-rules | mcp-install-rules✓, project_mcp_dead_cslash_pathconv, feedback_npm_bat_crlf, feedback_no_visible_windows, feedback_reboot_codex_gemini | 1.00 |
| qb21 | frontmatter YAML name description fi | frontmatter | skill-design, rollback-skill-frontmatter, apply-skill-standards, indentation, frontmatter✓ | 0.20 |
| qb22 | indentation two spaces JSON four spa | indentation | indentation✓, check-indentation, project_auth_gate_two_lists_and_bootid, project_public_flag_two_systems, measurement-two-deaths | 1.00 |
| qb23 | 오염 파일 정리 nul bak tmp | cleanup-policy | cleanup-policy✓, feedback_clean_as_you_go, project_git_bloat_oom, cleanup-pollution, MEMORY | 1.00 |
| qb24 | 답답해 짜증 감정 자동 대응 | user-emotion | user-emotion✓, detect-user-emotion, feedback_no_visible_thinking, project_full_automation_shutdown_20260823, feedback_temp_files | 1.00 |
| qb25 | 해결책 재사용 검증된 경험 | solution-reuse | solution-reuse✓, promote-experience, inject-experience, expire-stale, app-ui-standard | 1.00 |
| qb26 | screen smoke test playwright console | screen-verify | smoke-test-screen, capture-browser-errors, screen-verify✓, verify-frontend, smoke-test | 0.33 |
| qb27 | 운영 동결 freeze | operational-freeze | operational-freeze✓, project_vscode_freeze_mainpy_leak, project_session_freezes_at_context_ceiling, drift-detect, production-file-management | 1.00 |
| qb28 | 블루스크린 재부팅 원인 XMP | project_pc_bsod_xmp | project_pc_bsod_xmp✓, MEMORY, project_memguard_schtask_gap, project_session_ends_forced_compact, project_nextjs_dev_ram_17gb | 1.00 |
| qb29 | bat 파일에 한글 넣으면 깨짐 | feedback_bat_ascii_only | feedback_bat_ascii_only✓, feedback_auto_fix_encoding, feedback_npm_bat_crlf, audit-bat-lines, check-mojibake | 1.00 |
| qb30 | 임시 파일은 프로젝트 폴더에 만들지 마 | feedback_temp_files | feedback_temp_files✓, feedback_clean_as_you_go, MEMORY, project_askweb_bridge_todo, claude-md-design | 1.00 |
| qb31 | 설정 변경은 프로젝트 공통 범위로 승인 다이얼로그 반복 | feedback_config_scope | feedback_config_scope✓, MEMORY, feedback_temp_files, project_plugin_strategy, operating-principles | 1.00 |
| qb32 | kit 범위 플랫폼 경계 스코프 폭주 | project_plugin_strategy | project_plugin_strategy✓, MEMORY, hook-scope-separation, verify-hook-scope, project_platform_stock | 1.00 |

### B2 현재 코드로 새로 만든 색인 (임시 폴더 · 운영 색인과 비교용)

- 종류별 항목: {'rule': 77, 'memory': 16, 'script': 212, 'hook': 86} · 기억 출처: {'이 프로젝트': 16} · 색인 수정 시각: (이번 실행에서 생성)
- 디스크 규칙 rules 55 + rules-ref 22 = 77개 vs 색인 규칙 77개 · CLAUDE.md § 7 항목 0개
- 상위 5 안 같은 id 중복(rules ↔ rules-ref 등) 질의 9개 (지표는 중복 제거 후 계산)
- 무효 판정 검사: 같은 점수·알파벳 순 질의 0 · 전부 0점 질의 0 → 유효
- 반환 160개 중 다른 프로젝트 기억 0 · 대체됨(stale) 0 · script/hook 89 · 결과 0건 질의 0
- 프롬프트 훅 경로 recall(limit 2): 결과 있는 질의 29/32 · 정답 포함 27
- 자기 질의 실패 7건: title:file-naming→rank 2 (1위 enforce-file-naming); heading:file-naming→rank 2 (1위 teaching-doc); title:frontmatter→rank 2 (1위 rollback-skill-frontmatter); title:indentation→rank 2 (1위 check-indentation); title:six-guards→rank 2 (1위 stop-six-guards); title:teaching-doc→rank 2 (1위 verify-teaching-doc-sections); title:teaching-doc→rank 2 (1위 verify-teaching-doc-sections)

| qid | 질의 | 정답 | 상위 5 (✓정답) | RR |
|---|---|---|---|---|
| qb01 | 위험 명령 승인 없이 실행 금지 | approval-gate-rules | approval-gate-rules✓, approval-gate, test-phase1-vertical-poc, memory-candidate, solution-reuse | 1.00 |
| qb02 | rm -rf git push --force 승인 요청 | approval-gate-rules | approval-gate-rules✓, own-cleanup, block-file-deletion, feedback_gate_tree_heredoc_approval, secret-scan | 1.00 |
| qb03 | 대상 확정 첫 응답 첫 줄에 대상 명시 | direction-first | direction-first✓, user-emotion, ci_tracked_tests, artifact-freshness-report, inject-user-style | 1.00 |
| qb04 | 전체 문구 달라고 했는데 쪼개고 줄이고 되묻는다 | complete-output | complete-output✓, no-visible-windows, block-visible-windows, detect-demo-pattern, post-impl-verify | 1.00 |
| qb05 | 고집 부리지 마 결정 존중 | d8-no-stubborn | d8-no-stubborn✓, install-to-target, project_pc_bsod_xmp, direction-first, multi-session-isolation | 1.00 |
| qb06 | 거짓 PASS 보고 mojibake 깨짐 검증 | no-false-report | no-false-report✓, scan-mojibake, audit-mojibake, fix_mojibake, check-mojibake | 1.00 |
| qb07 | CMD 창 띄우지 마 테스트 프로세스 닫아 | no-visible-windows | no-visible-windows✓, block-visible-windows, mcp-direct-launch, index-rule-on-edit, secret-scan | 1.00 |
| qb08 | 수정했다며 왜 안 됐어 증명 | verify-after-edit-mandatory | verify-after-edit-mandatory✓, hourglass-audit, ab-compare, screen-verify, operational-freeze | 1.00 |
| qb09 | Request Ledger n/n 완료 전 보고 금지 | execution-contract | stop-request-ledger-gate, execution-contract✓, request-ledger, six-guards, health-check | 0.50 |
| qb10 | Codex 위임 task-instruction 작성 | codex-rules, execution-contract | codex-rules✓, auto-dispatch, feedback_auto_routing, file-locking-policy, route | 1.00 |
| qb11 | Gemini review auto adopt policy | gemini-review-policy | gemini-review-policy✓, feedback_auto_routing, file-locking-policy, MEMORY, cleanup-policy | 1.00 |
| qb12 | PowerShell ps1 UTF-8 BOM 한글 깨짐 | language-standards | feedback_bat_ascii_only, fix_bom, fix_mojibake, check-mojibake, precommit-encoding-check | 0.00 |
| qb13 | file locking same file concurrent wr | file-locking-policy | file-locking-policy✓, hook-gemini-recap, audit_file_write, hook-profile, on-file-changed | 1.00 |
| qb14 | plugins sync .claude 직접 편집 금지 | sync-workflow | sync-workflow✓, sync-plugins, sync-plugins, external-trends-sync, check-sync-drift | 1.00 |
| qb15 | subagent parallel delegation worktre | execution-contract, subagent-delegation | subagent-delegation✓, gate-isolated, log-subagent, verify-subagent-confidence, multi-session-isolation | 1.00 |
| qb16 | teaching doc 8 sections diagram 교재 | teaching-doc | verify-teaching-doc-sections, teaching-doc✓, build-korean-html-diagrams, teaching-doc✓, verify-image-fit | 0.50 |
| qb17 | 간헐적 실패 테스터별 결과 다름 | environment-dependent-bug | adaptive-audit, mark-applied, refresh-mcp-status, test-phase1-e2e-real, run-language-tests | 0.00 |
| qb18 | 계측 파일 append 증분 비교 | measurement-two-deaths | measurement-two-deaths✓, measurement-two-deaths✓, ab-compare, daily-artifact-refresh, session-history-db | 1.00 |
| qb19 | 30초 실측 30분 추론 이력 먼저 | investigation-discipline | investigation-discipline✓, investigation-discipline✓, check-mcp-health, rag-agentic, reorder-chapters | 1.00 |
| qb20 | MCP npm view package verify cmd /c n | mcp-install-rules | mcp-install-rules✓, mcp-install-rules✓, mcp-direct-launch, verify-office-package, dedupe-agent | 1.00 |
| qb21 | frontmatter YAML name description fi | frontmatter | skill-design, rollback-skill-frontmatter, apply-skill-standards, frontmatter✓, indentation | 0.25 |
| qb22 | indentation two spaces JSON four spa | indentation | indentation✓, check-indentation, measurement-two-deaths, measurement-two-deaths, capture-browser-errors | 1.00 |
| qb23 | 오염 파일 정리 nul bak tmp | cleanup-policy | cleanup-policy✓, cleanup-pollution, stop-standing-gate, project_nas_cleanup_rules, auto-save-next-actions | 1.00 |
| qb24 | 답답해 짜증 감정 자동 대응 | user-emotion | user-emotion✓, detect-user-emotion, user-emotion✓, feedback_temp_files, direction-first | 1.00 |
| qb25 | 해결책 재사용 검증된 경험 | solution-reuse | solution-reuse✓, promote-experience, solution-reuse✓, inject-experience, expire-stale | 1.00 |
| qb26 | screen smoke test playwright console | screen-verify | smoke-test-screen, capture-browser-errors, verify-frontend, screen-verify✓, screen-verify✓ | 0.25 |
| qb27 | 운영 동결 freeze | operational-freeze | operational-freeze✓, drift-detect, production-file-management, adaptive-audit, audit_file_write | 1.00 |
| qb28 | 블루스크린 재부팅 원인 XMP | project_pc_bsod_xmp | project_pc_bsod_xmp✓, quality-self-check, resume-last-24h, auto-save-next-actions, uninstall | 1.00 |
| qb29 | bat 파일에 한글 넣으면 깨짐 | feedback_bat_ascii_only | feedback_bat_ascii_only✓, audit-bat-lines, check-mojibake, precommit-encoding-check, scan-mojibake | 1.00 |
| qb30 | 임시 파일은 프로젝트 폴더에 만들지 마 | feedback_temp_files | feedback_temp_files✓, own-cleanup, MEMORY, best-practices, memory_guard | 1.00 |
| qb31 | 설정 변경은 프로젝트 공통 범위로 승인 다이얼로그 반복 | feedback_config_scope | feedback_config_scope✓, MEMORY, best-practices, feedback_temp_files, project_plugin_strategy | 1.00 |
| qb32 | kit 범위 플랫폼 경계 스코프 폭주 | project_plugin_strategy | project_plugin_strategy✓, MEMORY, hook-scope-separation, verify-hook-scope, hook-token-log | 1.00 |

정답 근거 (rule = 해당 파일 첫 제목줄):

- qb01: approval-gate-rules — Approval Gate (HITL) 룰
- qb02: approval-gate-rules — Approval Gate (HITL) 룰
- qb03: direction-first — 대상 확정 우선 룰 (Direction-First)
- qb04: complete-output — 완전본 원칙 (Complete Output) — 헌장 D21
- qb05: d8-no-stubborn — D8 · 고집 금지 (결정 존중)
- qb06: no-false-report — 거짓 보고 차단 룰 (No False-Report)
- qb07: no-visible-windows — 창·테스트 프로세스 예방 룰 (No Visible Windows)
- qb08: verify-after-edit-mandatory — 수정 후 증명 체인 강제 룰 (Verify-After-Edit)
- qb09: execution-contract — Execution Contract — 실행 계약 (SoT)
- qb10: codex-rules — Codex 위임 룰; execution-contract — Execution Contract — 실행 계약 (SoT)
- qb11: gemini-review-policy — Gemini 리뷰 정책
- qb12: language-standards — 개발 언어별 표준 룰 (Language Standards)
- qb13: file-locking-policy — 파일 잠금 정책 (Writer = 1)
- qb14: sync-workflow — Sync 워크플로우 규칙
- qb15: subagent-delegation — Sub-agent 자동 위임 룰; execution-contract — Execution Contract — 실행 계약 (SoT)
- qb16: teaching-doc — 강의·교재·가이드 문서 작성 규칙
- qb17: environment-dependent-bug — 환경 의존 결함 룰 (Environment-Dependent Bug)
- qb18: measurement-two-deaths — 계측 두 가지 죽음 룰 (Measurement Two Deaths)
- qb19: investigation-discipline — 조사 규율 룰 (Investigation Discipline)
- qb20: mcp-install-rules — MCP 설치 룰
- qb21: frontmatter — Frontmatter 표준
- qb22: indentation — 들여쓰기 규칙
- qb23: cleanup-policy — 오염 파일 정리 정책
- qb24: user-emotion — 사용자 감정·상황 자동 대응 룰
- qb25: solution-reuse — 해결책 재사용 룰 (Solution Reuse · 양방향 초최고)
- qb26: screen-verify — 화면·기능 검증 룰 (Smoke Test 의무)
- qb27: operational-freeze — 운영 동결 룰 (Operational Freeze · SoT)
- qb28: project_pc_bsod_xmp — 이 프로젝트 기억 항목
- qb29: feedback_bat_ascii_only — 이 프로젝트 기억 항목
- qb30: feedback_temp_files — 이 프로젝트 기억 항목
- qb31: feedback_config_scope — 이 프로젝트 기억 항목
- qb32: project_plugin_strategy — 이 프로젝트 기억 항목

## 한계

- 정답 세트 편향: 질의와 정답을 같은 모델(평가 작성자)이 정의 — 독립 라벨러 검증 없음. 정답 근거(행 problem 원문·규칙 제목줄)를 함께 기록해 사람이 재확인 가능하게 함.
- A 표본이 작음: problem_solutions 32행 · 정책상 노출 가능 4행 — 순위 품질 지표의 분산이 큼 (질의당 정답 대부분이 노출 제외 행).
- A 의 정답은 '같은 의도의 행'이며 해결책의 유용성은 따로 평가하지 않음 (행 대부분이 해결책 빈칸이거나 커밋 제목 목록).
- A1 은 운영 DB 와 다른 상태(복사본에 누락 열만 추가)를 측정한 것 — 운영 훅이 실제로 내는 결과는 A0.
- 지연은 이 PC·이 순간 측정 (같은 프로세스 · 파일 캐시 데워진 상태 포함) · 프롬프트 훅 전체 지연이 아니라 검색 함수 구간만.
- B 기억 정답은 이 프로젝트 기억 폴더 항목만 인정 — 다른 프로젝트의 같은 취지 기억은 오답(오염)으로 셈.
- 임베딩 재정렬(--hybrid)은 측정하지 않음 (CLI 기본 경로가 아님 · 모델 로드 비용).

## 개선 제안 (측정 기반 · 이번 작업에서 미적용)

- [A·최우선] 운영 orca.db problem_solutions 에 ['experience_type', 'apply_count'] 열이 없어 `_find_experiences` SELECT 가 예외 → 빈 목록(조용히 삼킴): 이 PC 에서 경험 주입이 항상 0건. 스키마 보정(adaptive-schema-migrate 경로) 또는 조회 쪽 열 존재 확인(fcol/ccol 처럼 COALESCE 대체) + 예외 시 로그 1줄 — 사용자 승인 후.
- [B] 현재 코드 색인은 rules 와 rules-ref 의 같은 id 를 둘 다 넣어 상위 5 를 중복으로 채움 (질의 9개) — search() 중복 제거 키가 본문 해시라 걸러지지 않음.
- [A] 프로젝트 격리가 해결책 칸(커밋 제목 목록)의 다른 대상 이름까지 보고 자기 프로젝트 기록을 제외함: {519: ['lottoclaude', '주차']} — 격리 판정은 session/출처 기준으로 좁히는 안 검토.
- [B] 운영 rules.json 이 현재 코드보다 오래됨(다른 프로젝트 기억 포함·규칙 수 불일치) — 재색인 자동화(PostToolUse) 실제 동작 여부 확인 후 --rebuild (사용자 승인 후).
- [B] extract_claude_md_rules 가 '## 7. 금지 사항' 제목을 찾지만 현재 CLAUDE.md § 7 제목은 '재발 방지 헌장' → 헌장 항목 0건 색인.
- [A] 어휘 불일치(영어↔한국어·동의어) 질의는 키워드 2개 겹침 조건에서 거의 회수 불가 — 개선 전후 같은 세트로 재측정할 것.

## 자체 검사

- py_compile: PASS
- 운영 상태 무변경: PASS problem_solutions 내용 해시 200bf7314b2f4c27 = 200bf7314b2f4c27 · rules.json 해시 01068dcb8afd8936 = 01068dcb8afd8936
- 실제 실행: PASS (이 파일 실행으로 json/md 생성)
- 자기 질의 sanity: B1 제목 48/54 · 첫 제목줄 54/54 · 기억 5/5 → 유효; B2 제목 71/77 · 첫 제목줄 76/77 · 기억 5/5 → 유효
- 쓰기 가드: _update_hits·rebuild 는 예외 가드 · _log_search 무효화 · DB/색인은 임시 복사본 (실행 후 삭제)
- 사용자명/홈 경로 검사: PASS (0건)
