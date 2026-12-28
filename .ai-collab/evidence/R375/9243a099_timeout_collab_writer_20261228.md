# 9243a099 — timeout 모드와 협업 원장 쓰기 가드 (2026-12-28 · 작업본 · 게이트 전)

## timeout 모드 [확인]
- 시험: `test_9243a099_writer_capability_20261226.py::test_timeout_mode_blocks_operational_write_and_stops_children`
- 게이트가 실제로 쓰는 실행 함수(`independent_verifier._run_with_peak`)에 멈추지 않는 시험을 주고 20초에 끊었다.
- 시험과 그 자식 파이썬의 쓰기 시도는 모두 거부됐다. 끊긴 뒤 자식은 남지 않았고, 보호 DB 파일은 바이트까지 그대로다.
- 역검증: 시험 문맥 변수를 빼면 실패한다.
- pytest-timeout 플러그인은 설치돼 있지 않고 이 저장소가 쓰지 않으므로 시험하지 않았다.

## writer capability — 새로 찾은 결함과 수정 [확인]
| 운영 기록 | 고치기 전 | 지금 |
|---|---|---|
| 운영 DB (`state_db`) | 시험 문맥에서 거부 | 같음 |
| 요청 원장 (`request-ledger.py`) | 시험 문맥·임시 사본에서 거부 | 같음 |
| 협업 원장 (`ai-collab-report.py` · `.ai-collab/state.json`) | **가드 없음 — 시험이 덮어쓸 수 있었음** | 요청 원장과 같은 판정으로 거부 |
| 협업 보조 기록(캐시·로그·대기 기록) | 가드 없음 | 거부(보조 기록은 건너뜀) |

- 시험 4건: 시험 문맥 거부와 원본 보존, 보조 기록 거부, 임시 폴더와 정상 운영에서는 그대로 저장, 임시 사본 스크립트 거부. 고치기 전 3건 실패, 고친 뒤 통과.

## 남은 것
- symlink 모드: 이 PC 는 링크 생성 권한이 없다(WinError 1314). Linux CI 에서 `test_symlink_to_operational_blocked` 가 건너뛰지 않고 통과하는지로 확인한다.
- 7계층 운영 쓰기 0, 누출 시 무효·게시 차단: DB 귀속 기능이 게시된 뒤 게이트 기록(record)으로 확인한다.
- 협업 스크립트를 쓰는 시험 33개 파일은 게이트 뒤에 돌린다.
