# R1082 A — 설치 시 전역 bypassPermissions: 사용자 결정 «유지·기본값» (2026-12-24)

## 지적 (붙여넣기 R1082 A)
install 배치(490~500행)·`setup/modules/03-settings.bat`(21·63~67행)·`install.sh`(131~132행)가 프로젝트만이 아니라
사용자 전역 `~/.claude/settings.json` 과 모든 계정 폴더(`.claude-*`)에 `permissions.defaultMode = bypassPermissions`
(+ `skipDangerousModePermissionPrompt`)를 넣는다 → 키트 게이트 훅이 없는 다른 폴더에서도 확인 없이 실행된다.
처방: «bypass 는 키트가 설치된 프로젝트 설정에만».

## 사실 확인 [확인]
| 항목 | 근거 |
|---|---|
| 전역·계정 폴더에 씀 | 위 파일:줄 (Grep 12-24 09:0x) · `guide.txt:3285` (12-22 계정 폴더 전체로 넓힌 기록) |
| 처방대로면 효과 0 | 공식 문서 settings «Troubleshoot a setting that doesn't apply»: `permissions.defaultMode` 의 `auto`·`bypassPermissions` 는 project·local 설정에서 적용되지 않음 (v2.1.257 부터) · permission-modes «Which mode a session starts in»: project 에만 두면 Manual 로 시작 (https://code.claude.com/docs/en/settings · /permission-modes · 12-24 확인) |
| 사용자 기존 정본 | `setup/templates/user_style_profile.md:110` «항상 bypassPermissions · 프로젝트+글로벌 통일 · install/setup 자동 강제» |

## 사용자 결정 (12-24 09:1x · 원문)
- «전역설정에도 끄자.. bypass자나» → 확인 질문 «전역 bypass 를 지금처럼 유지?» → «응 그래야지 그렇게 보고서도 해주고 설치할떄도 bypass가 기본이야»
- 판정: **R1082 A 는 결함으로 처리하지 않음 (사용자 설계 결정)** · 설치 기본값 = 전역 bypassPermissions 유지 · 코드 변경 0.

## 남는 위험 (기록만 · 사용자 인지 완료)
- 키트가 없는 폴더에서도 확인 창 없이 실행됨 (게이트 훅 없음). 사용자가 위 설명을 듣고 유지를 결정함.
- 관리 설정 `permissions.disableBypassPermissionsMode = "disable"` 이 있는 조직 PC 에서는 bypass 가 막힘 (공식 문서) — 그 경우 설치는 그대로, 실행 모드만 Manual.

## 같은 날 함께 처리한 붙여넣기 항목
- R1076 ①: `pyproject.toml` 의 죽은 `[tool.pytest.ini_options]` 삭제 (미커밋 · 게이트 대기 · pyproject 읽는 시험 4파일 96 전후 통과).
- R1080 ①: 원인 = `independent_verifier._gate_input`(:5558) 가 확장자만 봄(`_CODE_EXT` :2743 에 .md 없음 · R997 «문서는 게이트 없이 커밋» 설계) · 그런데 `.claude/commands/*.md` 63개가 실행문(`!` 백틱) 포함 · `.claude/agents/*.md` 23개 로드 → 보완안(실행·로드되는 .md 경로만 게이트 입력)은 게이트 정책 변경이라 별도 판정 후.
