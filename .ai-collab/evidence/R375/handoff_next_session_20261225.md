[세션 인계 — 2026-12-25 08:00 이후 새 세션에 붙여 넣기]

대상: C:\pjt\orchestration_v1 (kit). 확인 질문 없이 아래 순서대로 바로 시작한다.

0. 첫 동작
- 10분 주기 크론 3개를 다시 등록한다: ① R375 협업 점검 ② 설계 검증(바뀐 줄 + 사용처 전부 + 실패 경로 표 필수) ③ 결함 전수 점검(영역 = (분÷10) mod 6). 문구는 이전 세션과 같다.
- 먼저 읽을 것: .claude/state/next-actions.md · .claude/tasks/handoff-log.md · 이 파일 · git log -5 · git status
- 위임 모드는 세션마다 따로다. 새 세션에서는 꺼져 있다. 켜려면 사용자가 승인어를 단독으로 입력해야 한다(값은 어디에도 쓰지 않는다).

1. 상태 (12-24 20:25 기준 · 시작 때 반드시 다시 확인)
- HEAD = origin/main = d522e0a0
- B3 묶음 52파일이 스테이징돼 있고 아직 커밋하지 않았다. 내용: 삭제 보호 명령 단위 판정 · 보류 사유 실제 대조 · 승인 게이트 DB 통째 삭제·훅 끄기 감지 · F821 · bat-lint · P2 main 에 있는 커밋만 전파 · P3 kit 저장소에서만 pre-push 게이트(kit 판정 = setup/modules 있음 + .claude/state/kit-merge-manifest.json 없음) · 게이트 실행 표식 · lib/paths.py · conftest 격리
- B3 게이트 4차(b8d5904li · 일꾼 3 · 이번 1회만)가 20:05부터 돌았다. 결과 = .claude/state/regression-gate.<tree12>.json (status · new_failures). 이 세션에서 끝났으면 next-actions 에 기록돼 있다.
- 일부러 실패하게 둔 미추적 시험 2개(test_hook_early_exit_ast_20261224.py · test_transcript_write_fuzz_20261224.py)는 커밋하지 않는다.
- R368.md(reviews) 삭제 상태는 건드리지 않는다. 스테이징하지 않는다.

2. 할 일 순서
① B3 게이트 결과가 통과(또는 기준선 실패만)이면 B3 커밋 → 단독 git push origin main → 원격 SHA 확인 → install-git-hooks.sh 로 kit 자체 .git/hooks/pre-push 재설치(표식이 push-check-kit 으로 바뀜). 신규 실패가 있으면 원인을 증명하고 고친 뒤 역검증한다(옛 판은 같은 폴더 사본으로 fail → 새 판 pass). 그 뒤 게이트를 다시 돌린다.
② 대외비 RFP 이력 정리(사용자 결정 «이력까지 정리»): 대상 = docs/내부회계관리제도 AI 솔루션 도입 제안요청서(RFP) 1.docx (도입 커밋 e9016282)
   1 B3 커밋을 먼저 끝낸다
   2 전체 참조 git bundle 백업(로컬 전용 · 저장소에 넣지 않음)
   3 별도 mirror clone 에서 python -m git_filter_repo --invert-paths --path '<그 경로>'
   4 원격 전 브랜치·태그 강제 반영(승인 게이트 대상)
   5 이 작업본: 원격 받기 → reset --soft origin/main → 그 파일을 색인에서만 빼고 .gitignore 에 추가(디스크 원본 · 미커밋 변경 유지)
   6 사용자에게 알린다: GitHub 캐시·dependabot refs/pull/* 는 GitHub 지원 요청이 필요하다 · 다른 PC 복제본은 새로 받아야 한다 · 이미 받아 간 사본은 회수할 수 없다
   - docs/ssj/build_industry_ml_rms_ppt.py:631·775 에 같은 회사명이 있다. 지울지는 사용자 답을 기다리는 중이다.
③ 그 뒤 개발(임시 검토자 순서): 위임 모드 보완(멈춤 문구 · approval-word.sha256 쓰기 차단 · 세션 기록 쓰기 우회(test_transcript_write_fuzz) · 늘 묻는 목록 · 세션별 상태줄 표시) → 훅 프로세스 줄이기 → 창 방지 → VS Code dev 프로필 전파(R1135 · 착수 전 5줄 먼저 보여 주기) → C 드라이브 정리 제안 + 게이트 전 10GB 이상 확인 → 결함 후보(next-actions 수동 항목) → DB 백업 자동 재개 → R793 다음 → 두 차선 A1~A4
④ 열린 원장 요청: R1108~R1128 대기 · R1129·R1131~R1133·R1135 대기 · R1134 승인 필요 · R1136(B3 게이트만 실행) = 게이트 끝나면 완료 처리

3. 고정 규칙
- 사용자 대상 출력은 전부 한국어다(도구 호출 전 한 줄 포함). 첫 줄은 «대상: <경로> (kit) — 바로 진행»
- 코드는 게이트 통과 뒤에만 push한다 · 문서·보고는 바로 push한다 · 강제 push 금지(RFP 정리만 사용자 결정으로 예외 · 승인 게이트 거침) · push 는 git push origin main 단독(cd·git -C·연결 금지)
- 승인어 값은 어디에도 쓰지 않는다(대조는 sha256 만 · 해시도 출력하지 않음) · 스스로 승인하지 않는다 · 자기 요청은 approval-gate.py withdraw 로 취소한다
- 메일 주소를 출력하지 않는다 · 회사 제안서 원본은 저장소에 넣지 않는다(공개 저장소)
- secret-scan 보강은 하지 않는다 · GitHub 키·pull/push 경로는 건드리지 않는다
- 게이트 중에는 무거운 묶음·색인 변경을 하지 않는다(게이트 도중 git log -S 같은 무거운 검색도 금지) · RAM 80% 기준 · 메모리 부족으로 Claude Code 가 백그라운드 작업을 죽이면 스스로 다시 돌리지 않고 사용자 지시를 기다린다
- 보이는 창을 띄우지 않는다 · 내가 띄운 프로세스만 끈다 · Windows 서비스·Defender 설정은 바꾸지 않는다
- ~/.claude 를 직접 고치지 않는다 · .ai-collab/reviews/*.md 를 고치지 않는다 · USER-DECISION 은 사용자가 웹에서 커밋한다 · 상태줄 모양은 고정이다
- 코드 수정은 역검증(옛 판 fail → 새 판 pass) + 계약 시험 전후 실행 · 새 설계·코드 전에 5줄(완료 조건 · 실패 경로 · 반례 시험 · 영향받는 곳 · 이번에 안 하는 것)
- 남은 일은 auto-save-next-actions.py manual-add 로만 기록한다(글에 원격 반영 낱말을 쓰면 승인 게이트에 막히니 «원격 반영» 으로 쓴다)
- «확인» 은 같은 턴 도구 출력이 있을 때만 쓴다 · 추측은 [추정]으로 표시한다 · 멈추지 않는다(판정 대기만 남아도 실기록에서 결함을 찾아 개발한다)
