[세션 인계 — 2026-12-25 08:00 이후 새 세션에 붙여 넣기]

대상: C:\pjt\orchestration_v1 (kit). 확인 질문 없이 아래 순서대로 바로 시작한다.

0. 첫 동작
- 10분 주기 크론 3개를 다시 등록한다: ① R375 협업 점검 ② 설계 검증(바뀐 줄 + 사용처 전부 + 실패 경로 표 필수) ③ 결함 전수 점검(영역 = (분÷10) mod 6). 문구는 이전 세션과 같다.
- 먼저 읽을 것: .claude/state/next-actions.md · .claude/tasks/handoff-log.md · 이 파일 · git log -5 · git status
- 위임 모드는 세션마다 따로다. 새 세션에서는 꺼져 있다. 켜려면 사용자가 승인어를 단독으로 입력해야 한다(값은 어디에도 쓰지 않는다).

1. 상태 (12-25 07:0x 기준 · 시작 때 반드시 다시 확인)
- HEAD = origin/main = 6f965231 이후 문서 게시 커밋 1개(이 파일 포함) · B4+B5 커밋 6f965231 원격 반영·원격 SHA 일치·pre-push 훅 재설치 끝
  · B4+B5 게이트 87fd984e06b1 = preexisting(통과) · 6253 passed · 실패 3 = 기준선과 같음(test_contract_tests_abs_path · test_phase20 r824 · test_q05_memory_pause_flap) · 신규 0 · 전체 실행 전용 0 · 직렬 49 passed · 54분
  · 4e032ad0 dispatch-end = 배정 만료로 거부(열린 배정 없음 · 할 것 없음)
- B6 = **게이트 미완료** · 1차(06:5x) incomplete_staging(guide.txt 동반 줄 누락 → 추가) · 2차 b81ndrb2a(06:55~07:46) = Claude Code 가 메모리 부족으로 강제 종료(명령 실패 아님 · 결과 파일 없음 · 남은 프로세스 0 · 주인 없는 실행 표식 1 = 다음 게이트 _sweep_stale_markers 가 정리) · 스테이징 13파일 tree cb05dd1cb34c 그대로 → 새 세션: 메모리 확인(R1111 순서) 뒤 같은 명령으로 게이트 재실행 (ORCH_GATE_WORKERS=3 REGRESSION_GATE_NO_TARGETED_FIRST=1 python -X utf8 C:/pjt/orchestration_v1/.claude/scripts/gate-isolated.py --snapshot -m "R375 B6 …")
  · 들어간 것: ① gate-isolated _sweep_stale_markers ③ f6b683ab 증분 저장 ④ approval-gate 삭제 꼴 8패턴(3만 자 입력 7종 × 34패턴 실측 · 새 8개 모두 0.05초 미만) ⑤ r325·r375j 시험 격리 ⑥ own-cleanup 껍데기 ⑦ cleanup-pollution 2b ⑨ independent_verifier _gate_file_events ⑩ test_595db1d2(xfail strict 2 · 보호 1) · ⑤⑥ 3파일 274 passed
  · 뺀 것: ②⑧ approval_gate_detect.py(작업본 그대로) — ⑧ 좁힌 규칙 실기록 재판정 = 명령 2057개 중 33개 새로 «스크립트 실행» 판정(대부분 pytest | tail 같은 무해 명령 = 오탐) → 오탐 줄인 뒤 ②와 함께 B7
- 새 결함 후보: approval-gate.py:42 WHERE 1=1 패턴이 'DELETE '×4300 입력에 0.55초(HEAD 에 원래 있던 것 · B6 아님)
- B7 후보(작업본 · 미스테이징 · B6 커밋 뒤 스테이징·게이트 · guide.txt 한 줄 필요):
  ② approval_gate_detect.py 세션 기록 삭제 차단 + test_transcript_delete_blocked_20261225.py
  ⑧ 같은 파일 우회 8꼴 + test_script_operand_group_bypass_20261225.py
  B7-1 같은 파일 _reused_as_exec(백업으로 쓴 파일을 뒤에서 diff·cmp·읽기에만 쓰면 실행 아님 · cp 는 실행으로 봄) + test_b7_redirect_backup_reuse_20261225.py · 실기록 오탐 후보 33→20
  B7-2 block_visible_windows.py 따옴표 인자 오탐·해석기 인자 놓침 + test_bvw_quoted_start_word_20261225.py · 실기록 풀림 6 · 새로 막힘 0
  B7-3 web-control.py 3fec6744 #14 반복 오류(_repeat_errors)·#15 품질 근거(_gate last_summary·last_file)·#17 비용(_cost) · orca.db 읽기 전용 + 새 시험 3파일 17
  · 계약: approval_gate_detect 19파일 575 passed · web-control 5파일+새 3 = 83 passed · block_visible_windows 4파일 32 passed
  · test_transcript_write_fuzz_20261224.py(미추적) = 이제 323 passed 6 xfailed → B7 에 넣을지 판단
- 증거 문서(미게시 · B6 커밋 뒤 게시): f6b683ab_dist_mode_applicability_20261225.md · 996f622c_createprocess_observed_20261225.md(+탐침 sitecustomize 잠금 보완) · 37432fa8_source_web_20261223.md 12-25 절
  B7-4 merge-to-target.py b58c0b1c 운영 DB 이름 제외(_skip_name · state 밖 .db·.sqlite·-wal·-shm·-journal) + test_b58c0b1c_walk_skips_db_20261225.py 7 fail → 8 passed · **계약 49파일(scratchpad/mtt_contract.txt) 미실행 = 다음 세션 첫 일**
- 그 밖 오늘 진행(증거 미게시): 4e032ad0 다른 설치 경로 대조(고칠 곳 0) · 63df9e89 증분 검사 실측 연결 · b6c810d9 연결표 1차 · f3431464 env_or_const 35 = guide.txt 25곳 옛 ORCA_ 표기(B6 커밋 뒤 고침) · 3eb9e34e·873b4541·d09a9756·8df4da0f = 자원·승인·사용자 결정 보류
- 3fec6744 남은 것: 고아 프로세스 · #20 웹 화면에서 상태줄 항목 근거 연결(웹 쪽은 동결과 충돌 없음 · 터미널 링크만 동결)
- 메모리 순서(R1111·R1121): 게이트 끝나면 ① 커밋·원격 반영 ② 내 백그라운드 0 ③ 메모리 측정 ④ 그다음 시험·게이트 · 07:0x RAM 55% CPU 20%
- 원장: 873b4541 비용 승인 대기(사용자 질문) · d09a9756 설계 2회 불합격 → «주입 무작위 배정» 사용자 결정 질문 · 4a1c8d29 검토자 판정 대기 · 측정 후보(f6b683ab·8df4da0f·996f622c·3fec6744·2f1a5cb7·37432fa8·5ef23336) = CPU 50% 미만일 때 · 595db1d2 = 수정 설계 2회 불합격 → A(옛 저널이 뒤의 정상 적용을 되돌림) 먼저 설계 → 반례 시험 → 구현
- TEMP 찌꺼기: r325-tpl 1,843 · agd- 4,153 · r256-kit 192 · 일괄 삭제 = 사용자 결정
- 문서: 12-25 증거 문서 전부 게시함(이 커밋)
- 결함 후보(기록만): 트리별 게이트 잠금 27개 누적(gate-isolated.py:333 · 정리 규칙 없음) · improvement_db.ingest_hook_resource 앞 4KB 지문만 · session-history-db ingest_file 크기·mtime 만 · _strip_inert_text 3만 공백 느림 · 승인 관문 .sh 읽기 오탐(절대 경로여도 REQUEST · ⑧로 일부 보완)
- 자기 점검: 도구 앞 안내 영어 8회(12-25 새벽) · cd+상대 경로 2회 · 계약 실행 중 파일 수정 1회 · 06시대 위반 0
- 게이트 도는 동안 금지: git add·커밋 · 문서 게시(HEAD 이동) · R368.md 삭제 상태 그대로 · 일부러 실패하게 둔 미추적 시험 2개 커밋 금지

2. 할 일 순서
① B6 게이트 결과 확인 → 통과면 커밋·단독 git push origin main·원격 SHA 확인·pre-push 훅 재설치 · 막히면 기준선 대비 신규 실패 원인 증명 → 보완 · 그 뒤 B7(②⑧ 오탐 줄이기)
② 대외비 RFP 이력 정리(사용자 결정 «이력까지 정리»): 대상 = docs/내부회계관리제도 AI 솔루션 도입 제안요청서(RFP) 1.docx (도입 커밋 e9016282)
   1 B3 커밋을 먼저 끝낸다
   2 전체 참조 git bundle 백업(로컬 전용 · 저장소에 넣지 않음)
   3 별도 mirror clone 에서 python -m git_filter_repo --invert-paths --path '<그 경로>'
   4 원격 전 브랜치·태그 강제 반영(승인 게이트 대상)
   5 이 작업본: 원격 받기 → reset --soft origin/main → 그 파일을 색인에서만 빼고 .gitignore 에 추가(디스크 원본 · 미커밋 변경 유지)
   6 사용자에게 알린다: GitHub 캐시·dependabot refs/pull/* 는 GitHub 지원 요청이 필요하다 · 다른 PC 복제본은 새로 받아야 한다 · 이미 받아 간 사본은 회수할 수 없다
   - docs/ssj/build_industry_ml_rms_ppt.py:631·775 에 같은 회사명이 있다. 지울지는 사용자 답을 기다리는 중이다.
③ 그 뒤 개발(임시 검토자 순서): 위임 모드 보완(멈춤 문구 · approval-word.sha256 쓰기 차단 · 세션 기록 쓰기 우회(test_transcript_write_fuzz) · 늘 묻는 목록 · 세션별 상태줄 표시) → 훅 프로세스 줄이기 → 창 방지 → VS Code dev 프로필 전파(R1135 · 착수 전 5줄 먼저 보여 주기) → C 드라이브 정리 제안 + 게이트 전 10GB 이상 확인 → 결함 후보(next-actions 수동 항목) → DB 백업 자동 재개 → R793 다음 → 두 차선 A1~A4
④ 열린 원장 요청 12-24 (22건 · 원문은 request-ledger.json desc)
   - R1108 10분 결함 점검 = 뭐든 전부 찾기 · R1109 결함 점검 영역 확장 지시
   - R1110 가상메모리 12288MB 변경 확인 · R1111·R1121 게이트 끝나면 가상메모리 비우고 다시(게이트 6차 뒤 바로)
   - R1112 cd 로 작업 위치 옮겨 규칙 위반 사례 · R1114 전파 결함 처리
   - R1116 두 사례 같은 뿌리 · R1117 결함 뿌리 5개 유형 단위 차단 · R1118 빠진 조각(재료 있음)
   - R1119 C:\pjt\AiTokenDash\docs\report-2027 pptx 를 참고 기준으로
   - R1122 Claude CLI 근거 반박 · R1123 원장 종결 미반영 · R1124 최종 결정은 사용자 · R1125 판단 방향 답
   - R1126 원장 270건 실제 상태로 분류 · R1127 능동 기억·Memory OS · R1128 보완 반복 줄이기(착수 전 5줄)
   - R1134 승인 필요(1·2번 종결 · 3번 승인 위임 보완)
   - R1136 메모리 부족이면 게이트만(개발 없이) · R1137 개발은 하되 12-25 08시까지 · R1138 남은 개발 계속
   - R1129·R1131~R1133·R1135 = verified(열린 목록 아님 · 22:0x 원장 조회) · R1135 의 VS Code dev 프로필 전파 작업 자체는 ③ 순서에 남음(착수 전 5줄 먼저)

3. 고정 규칙
- 사용자 대상 출력은 전부 한국어다(도구 호출 전 한 줄 포함). 첫 줄은 «대상: <경로> (kit) — 바로 진행»
- 코드는 게이트 통과 뒤에만 push한다 · 문서·보고는 바로 push한다 · 강제 push 금지(RFP 정리만 사용자 결정으로 예외 · 승인 게이트 거침) · push 는 git push origin main 단독(cd·git -C·연결 금지)
- 승인어 값은 어디에도 쓰지 않는다(대조는 sha256 만 · 해시도 출력하지 않음) · 스스로 승인하지 않는다 · 자기 요청은 approval-gate.py withdraw 로 취소한다
- 메일 주소를 출력하지 않는다 · 회사 제안서 원본은 저장소에 넣지 않는다(공개 저장소)
- secret-scan 보강은 하지 않는다 · GitHub 키·pull/push 경로는 건드리지 않는다
- 게이트 중에는 무거운 묶음·색인 변경을 하지 않는다(게이트 도중 git log -S 같은 무거운 검색도 금지) · RAM 80% 기준 · 메모리 부족으로 Claude Code 가 백그라운드 작업을 죽이면 스스로 다시 돌리지 않고 사용자 지시를 기다린다
- 보이는 창을 띄우지 않는다 · 이 세션이 띄운 프로세스만 끈다 · Windows 서비스·Defender 설정은 바꾸지 않는다
- ~/.claude 를 직접 고치지 않는다 · .ai-collab/reviews/*.md 를 고치지 않는다 · USER-DECISION 은 사용자가 웹에서 커밋한다 · 상태줄 모양은 고정이다
- 코드 수정은 역검증(옛 판 fail → 새 판 pass) + 계약 시험 전후 실행 · 새 설계·코드 전에 5줄(완료 조건 · 실패 경로 · 반례 시험 · 영향받는 곳 · 이번에 안 하는 것)
- 남은 일은 auto-save-next-actions.py manual-add 로만 기록한다(글에 원격 반영 낱말을 쓰면 승인 게이트에 막히니 «원격 반영» 으로 쓴다)
- «확인» 은 같은 턴 도구 출력이 있을 때만 쓴다 · 추측은 [추정]으로 표시한다 · 멈추지 않는다(판정 대기만 남아도 실기록에서 결함을 찾아 개발한다)
