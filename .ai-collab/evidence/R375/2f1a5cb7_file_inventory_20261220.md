# 2f1a5cb7 전체 파일 인벤토리 (2026-12-20 · 읽기 전용 · 코드 변경 없음)

수집: `git ls-files`(tracked · `--others --exclude-standard` untracked · `--ignored` ignored) + os.path.getsize · `.git`·%TEMP% 게이트 사본은 os.walk [확인]

| 구분 | 파일 | 합계 | p50 | p95 | 최대 |
|---|---|---|---|---|---|
| tracked | 7,689 | 282.2 MB | 24.0 KB | 80.0 KB | 9.0 MB |
| untracked | 72 | 2.6 MB | 2.1 KB | 83.7 KB | 1.3 MB |
| ignored | 17,248 | 2,170.7 MB | 1.1 KB | 40.7 KB | 221.4 MB |
| `.git` | 7,772 | 5,286.1 MB | — | — | — |

ignored 상위(용량): outputs 405개 429.6MB · setup 2개 232.1MB(설치 산출물) · `.claude/state/final-audit` 123.0MB · `sessions.db` 110.7MB + **날짜 백업 7개(12-10~12-16) 각 81~94MB ≈ 599MB** · cloudflared.exe 65.8MB

%TEMP% 게이트 격리 사본: 현행 `orch-gate-635bb3afba`(395.9MB · 10,342개) · `orch-gate-48bca9c2e6`(348.9MB) · **R824 시기 이름 붙은 사본 7개(`orch-gate-r375-r824-*` · 각 346~363MB ≈ 2.5GB · 12-14~12-17 생성 추정)** · regress-base-* 소형 4개

## 판단
- 게이트 1회 사본 ≈ 350~400MB·8~10천 파일 = 매 실행 read-tree 비용의 상한 근거(4f65157a prep_sec 계측과 연결)
- 회수 후보(삭제는 하지 않음 · 폴더 삭제 승인 규칙): R824 이름 사본 7개 ≈2.5GB · sessions.db 날짜 백업 7개 ≈599MB — 보존 결정 여부는 사용자/정책 [미확인]
- 미측정: 변경률·접근 빈도·실제 읽은 바이트(파일 시스템 감사 필요) · 세션 JSONL(~/.claude/projects) 용량
