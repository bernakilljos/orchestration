# R375@0349bc55 «Windows 반복 및 대기/CPU/RAM 전후» 실측 (2026-12-13 · 대체 PC)

스크립트 `0349_next_actions_ab_measure.py` · 원자료 `0349_next_actions_ab_result.json`
- 전(before) = `abd6da1a^` 판 auto-save-next-actions.py (+ 같은 커밋 lib/proc_lock.py) — os.replace 실패 뒤 r+b 제자리 덮어쓰기 있던 판 (`"r+b"` 1회 확인)
- 후(after) = 현재 판 (+ 현재 lib/proc_lock.py) — `"r+b"` 0회
- 격리: 각 라운드마다 빈 임시 프로젝트(CLAUDE_PROJECT_DIR) · 운영 next-actions.md·orca.db 미사용
- 부하: 동시 프로세스 4 × 각 40회 set_block(서로 다른 블록) · 4라운드 ABBA 순서(열 편향 감소)
- 환경: Windows 11 · Python 3.11.9 · 논리 CPU 12 · RAM 31.9GB · 메모리 사용률 46.5→46.7% · (전체 회귀 게이트 동시 실행 중 — 두 판 같은 조건)

| 지표 (라운드 중간값 · 실패는 합계) | 전 | 후 |
|---|---|---|
| wall (4프로세스 전부 끝날 때까지) | 31.55 s | **0.81 s** |
| CPU 합 (user+system · 마지막 표본) | 1.26 s | 0.63 s |
| 최대 RSS | 17.6 MB | 16.3 MB |
| set_block False (갱신 실패) | **14** / 640 | **0** / 640 |
| 각 블록 마지막 값 유실 | **1** / 16 | **0** / 16 |

판정: [확인] 후 판이 같은 경쟁 부하에서 대기 97% 감소 · 실패 0 · 유실 0 · CPU/RAM 증가 없음.

## 1차 측정 폐기 사유 (숨기지 않음)
- 12-13 11:03 1차 측정은 무효: 판 파일 하나만 임시 폴더에 복사해 각 판이 `Path(__file__).parent/lib/proc_lock.py` 를 못 찾아 매번 «잠금 대기 초과»(설계상 잠금 없으면 쓰지 않음 · fail-closed) → 운영 결함 아님 (작업 폴더 `.claude/logs/next-actions-unsaved.log` 없음 = 운영 실패 0)
- 측정 스크립트가 자식 stderr 를 파이프로 받고 끝날 때까지 안 읽어 경고 출력이 4KB 버퍼를 채우자 자식이 쓰기 대기(교착 · 48분) → 측정 프로세스(이 측정이 띄운 것) 9개 종료 · stderr=DEVNULL 로 수정 후 재측정
