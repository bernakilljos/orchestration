# R375@e6c322c8 (검토 N5) 진입점·하위 프로세스 실제 interpreter/경로 관측 1차 (2026-12-25 · 새 실행 0 · 996f622c 탐침 기록 재사용)

- 원천: 996f622c CreateProcess 탐침이 PreToolUse Bash 진입점(`tool-dispatch.py pre`) 3명령 × 부모 3조건에서 남긴 기록 142행 (scratchpad/p996/hook_*.jsonl · 증거 996f622c_createprocess_observed_20261225.md)

| 실행 파일 | 건수 | 경로 결정 | 실제 |
|---|---|---|---|
| git | 115 | PATH 검색 | `where git` = `C:\Program Files\Git\mingw64\bin\git.exe` · `…\Git\cmd\git.exe` (같은 설치 · git 2.52.0.windows.1) |
| bash.exe | 15 | 절대 경로 (`_common.bash_exe` · WSL 실행기 회피) | `C:\Program Files\Git\usr\bin\bash.EXE` |
| python.exe | 12 | 부모와 같은 실행 파일(sys.executable) | Python 3.14.2 (`where python` 후보 1개) |

- 판정 [확인]: 이 PC 의 PreToolUse 진입점은 interpreter 갈림 없음 (git 후보 2개는 같은 설치의 본체·래퍼).
- 한계 [미확인]: Stop·statusline·launcher·스케줄러 진입점 · venv 사용 진입점 · 다른 PC · 대상 솔루션 요구사항 분리·충돌 검사 · 필수 패키지 설치 완료 여부.
- 다음: 996f622c 탐침으로 Stop·statusline 관측할 때 같은 표를 함께 채운다 (가짜 세션 Stop 의 상태 기록 부작용부터 막고).
