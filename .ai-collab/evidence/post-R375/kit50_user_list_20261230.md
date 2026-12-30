# 결함 50건 중 사용자 확인 목록 (36, 40~42, 45~48)

2026-12-30 이 PC 에서 다시 잰 값이다. 아무것도 지우거나 공개 설정을 바꾸지 않았다.

| 번호 | 현재 값 | 확인할 것 | 하지 않은 이유 |
|---|---|---|---|
| 36 | `git log --grep`, 설치 파일의 `git diff` 처럼 읽기만 하는 명령이 위험 명령으로 막힘 | 읽기 명령을 풀지 | 지시에 «기존 차단 완화 금지» |
| 40 | `Users` 폴더 경로가 든 파일 67개, 그중 이 PC 계정 이름이 든 파일 41개 | 지금 파일만 고칠지, 과거 기록까지 정리할지 | 파일을 고쳐도 과거 기록에는 남고, 기록 정리는 되돌릴 수 없음 |
| 41 | `docs/screens` 4,979개, 8.4MB | 출처와 이용 허락을 확인할지, 저장소에서 뺄지 | 공개 범위 결정은 사용자 몫 |
| 42 | `.claude/backups/orch-codex-r375_20261223` 5개, `.claude/scripts/logs` 2개 | 저장소에서 뺄지 | 삭제 승인 필요. `.ai-collab/evidence` 의 로그 2개는 증거라 제외 |
| 45 | 저장소 기록 4.62GiB | 과거 기록을 줄일지 | 되돌릴 수 없고 모든 PC 가 다시 받아야 함 |
| 46 | 스크립트 277개 중 다른 파일에서 이름을 찾지 못한 것 40개 | 아래 후보를 지울지 | 손으로 쓰는 도구일 수 있음 |
| 47 | `secrets_vault`, `context_reducer`, `page_layout_tracker` 는 문서에서만 언급, `builder_helpers` 는 데모 1개가 사용 | 47·48 은 R792 에서 이득을 잰 뒤 정함 | R792 가 «이득 있는 것만 연결» 로 지시 |
| 48 | `prompt_cache.build_cached_messages`, `validate.load_workers_config` 호출 없음 | 위와 같음 | 위와 같음 |

## 46번 후보 40개

Windows 예약 작업(감시, 10분 반복, 야간 최적화, 주간 감사, 공식 기능 점검)이 직접 부르는 파일은 이 목록에 없다. 이름을 조합해 부르는 경우는 놓칠 수 있다.

- 한 번 쓰고 끝난 것으로 보이는 것: `classify-illustration-clip-v2.py`, `classify-illustration-etc-v3.py`, `classify-ui-categories.py`, `crawl-collectui-v6.py`, `download-getdesign-md.py`, `download-getdesign-preview.py`, `add-timeouts-to-http.py`, `generate-new-plugins.py`, `generate-music-plugin.py`, `generate-offline-cowork.py`, `generate-isds-ppt.py`, `inject-lecturer-intros.py`, `reorder-chapters.py`, `rollback-skill-frontmatter.py`, `fix-bat-crlf.ps1`, `demo-brand-illustration.py`, `build-intro-evolution-diagram.py`, `build-korean-diagrams.py`, `plugin-overview.py`
- 손으로 쓰는 점검 도구로 보이는 것: `audit-15-axes.py`, `final-verification.py`, `inspect-office-docs.py`, `scan-mojibake.py`, `fix_mojibake.py`, `scheduler-event-log.ps1`, `expire-stale.py`, `promote-solutions.py`, `rag-auto-index.sh`, `notify_desktop.py`, `statusline_user_spec.py`, `web-cli-auto-bridge.py`, `defender-exclude-pjt.vbs`, `limit-defender.vbs`, `test-10min-loop.sh`
- 이번에 자동 시험에 연결했거나 이유를 적은 것: `test-haiku.py`, `test-metrics.py`, `test-router.py`, `test-statusline-widths.py`, `test-watchdog.py`, `test-workflow-run-e2e.py`

## 36번과 같은 종류 (12-30 11:00 점검 추가 · 고치지 않음)
- 승인 관문이 읽기 명령을 실행으로 봄: `approval_gate_detect.py:548-563` · 10:14, 10:17, 10:44 에 3회. `cd` + 읽기 명령 + 상대 경로 스크립트가 함께 있을 때.
- 창 예방 훅이 heredoc 문자열 속 파일 이름만으로 막음: `block_visible_windows.py` · 11:00 무렵 1회.
- 확인할 것: 읽기 명령만 예외로 둘지(차단 완화라 사용자 결정). 추천 = 지금처럼 두고 절대 경로·파일 읽기 도구로 피한다.
