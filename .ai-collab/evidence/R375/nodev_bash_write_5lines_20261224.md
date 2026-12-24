# Stop «개발 없는 종료 차단» — 셸 파일 쓰기 미집계 (착수 전 5줄 · 2026-12-24 22:3x)

재현 2회 [확인]: 22:30 `cat >> .gitignore` · 22:35 python 으로 `.gitignore` 재작성 → 두 턴 모두 «개발 행위 0건» 차단.
원인 [확인]: `.claude/hooks/tool-dispatch.py:695` `_NODEV_EDIT_TOOLS`(Edit·Write·MultiEdit·NotebookEdit·Agent·Task) +
`:697` `_NODEV_CMD_RX`(pytest·dispatch-start·git commit·gate-isolated·repro·npm test) 만 셈 — Bash 의 파일 쓰기는 안 셈.

1. 완료 조건: Bash 명령이 **저장소 안 경로**로 쓰기(리다이렉트 `>`·`>>` · `tee` · `cp`/`mv` 대상 · `sed -i`)를 하면 개발 1건으로 센다 · 임시 폴더·scratchpad·`/dev/null` 쓰기는 세지 않는다 · 기존 판정(편집 도구·실행 명령·보류) 결과는 그대로
2. 실패 경로: 정상(저장소 안 쓰기 → 개발) / 예외(명령 해석 실패 → 종전대로 «개발 아님» · 차단 쪽으로 기울지 않음 = 지금 동작) / 강제 종료·반쯤 쓴 결과(이 판정은 읽기만 · 상태 파일 없음) / 동시 실행(세션별 기록만 읽음)
3. 반례 시험(먼저 작성 · 옛 판 fail 확인): `cat >> .gitignore` → 개발 · `echo x > /tmp/a` → 개발 아님 · `cp a scratchpad/b` → 개발 아님 · `grep x > /dev/null` → 개발 아님 · 따옴표 안 `">"` 글자만 → 개발 아님
4. 영향받는 곳: Stop 훅(모든 세션·모든 PC · 전파 대상 포함 kit 정본) · «개발 없는 종료 차단» 만 · 원장 게이트·계약 시험 판정 무관 · 환경 변수 없음
5. 이번에 안 하는 것: python/node 코드 안의 파일 쓰기 판정(문자열 안 경로 추정 = 오탐 위험 · 22:35 사례는 이 범주라 여전히 미집계로 남음) · 원장 보류 상한 변경 · 다른 차단 문구

구현 = 게이트 6차 뒤 (tool-dispatch.py 는 B3 게이트 스냅샷 밖이지만 계약 시험 pytest 를 게이트 중 못 돌림) · 대상 판정은 `approval_gate_detect.transcript_write_target` 의 리다이렉트·cp·tee 해석 재사용 여부 먼저 확인
