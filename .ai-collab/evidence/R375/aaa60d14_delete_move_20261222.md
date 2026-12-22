# aaa60d14 반례 «삭제·이동» 실측 (2026-12-22 23:20)

하네스: 임시 git 저장소(`lib/foo_widget.py` ← `tests/test_widget.py` import · `lib/bar_other.py` ← `tests/test_other.py`) · `iv.impact_selection` 직접 호출 · ORCH_IMPACT_INDEX 1(색인)·0(기존) 각각.

| 반례 | 모드 | tests | full |
|---|---|---|---|
| `git rm lib/foo_widget.py` | 1 | test_other, test_widget | 없음 |
| 〃 | 0 | test_other, test_widget | 없음 |
| `git mv foo_widget → foo_gadget` | 1 | test_other, test_widget | 시험·호출자 참조가 없는 변경 (lib/foo_gadget.py) |
| 〃 | 0 | 〃 | 〃 |

- 판정 [확인]: 삭제 = 지운 파일을 import 하던 시험이 선택됨(실행 시 import 실패로 드러남) · 이동 = 새 이름을 검증하는 시험이 없어 전체 회귀 → 보수 판정 · 색인/기존 동일 · **결함 없음 → 코드 변경 없음**.
- 고정 시험: `.claude/scripts/tests/test_aaa60d14_delete_move_20261222.py` 4건 + 기존 aaa60d14 시험 13건 = 17 passed (36.7s).
- 역검증: 코드 변경이 없어 해당 없음 (현재 동작 고정 시험).
- 남은 반례(이번 범위 밖 · 기록만): 공통 설정·의존성 변경은 `test_8ff3930c_config_change_impact`·`_DEPS_FULL` 기존 시험이 다룸.
