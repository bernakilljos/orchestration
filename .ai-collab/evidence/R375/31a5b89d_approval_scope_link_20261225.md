# R375@31a5b89da8fa6fdf — 승인어·bypass 범위 계약 증거 연결 (2026-12-25 · 문서만)

12-24 임시 검토 «근거 커밋 0b0df31f·05d5f0da 원격 이력에 없음» → 그것은 key 이름이었다 (보고 표기 결함 · Claude 몫). 실존 전체 SHA:
- 0b0df31f 경계 시험 최초 추가: 27165ef6a7ebc81e29de99c85447a6d7982103fe (`.claude/scripts/tests/test_0b0df31f_approval_edges_20261220.py`)
- 05d5f0da 증거: c69cd5f8480b796c4b95d1529a295c4e15fc4ff8 (14차 재집계) · 9bd87c582e3cf2356f7f45bc903d598881c0f6eb (key 명시 정정)
(근거: `temp_reviewer_verdict_20261224.md:55`)

## 오늘 추가 — «자체 승인 오탐은 실제 근거와 반례로 수정» 실사례 1건 (작업본 · B7 묶음 · 미커밋)

| 단계 | 내용 [확인] |
|---|---|
| 실제 근거 | 읽기 전용 `git config core.hooksPath`(값 인자 없음)가 «훅 경로 변경»으로 승인 요청 생성 (appr-c0372071c3ad · 내 요청이라 withdraw · 승인 아님) |
| 수정 | `.claude/scripts/approval-gate.py:127` — 값 인자·`--unset`/`--replace-all`/`--add` 류·git 2.46+ 하위 명령 꼴(`git config set|unset …`)·`-- 값` 만 변경으로 판정 |
| 역검증 | 새 시험 `test_hookspath_read_not_change_20261225.py` 고치기 전 3 fail → 후 통과 · 설계 검증에서 하위 명령 꼴 회귀 반례를 찾아 보완 · 기존 승인 시험 포함 71 passed · 실제 훅 경유 읽기 통과 |
| 보존한 것 | 변경 꼴은 그대로 차단 · heredoc 본문의 hooksPath 글자 검사(`approval_gate_detect.py:261-263` · `.git/config` 직접 쓰기 우회 차단)는 결함 아님으로 판정해 유지 · 승인어 값 미기록 · 자기 승인 없음 |
| 남은 것 | approval-gate 계약 시험 16파일은 B7 게이트에서 확인(공통 모듈 · 22개 파일 참조) → 커밋 SHA 는 게이트 뒤 보고 |

판정(Claude): 8유형 2 «부분 인정» — 실존 SHA 정정 완료 + 오탐 수정 1건은 게이트·커밋 전. 부분 종결해 주세요.
