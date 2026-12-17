# 서브에이전트 보고 — prompt stall timing 실패 분석

- agent: `diagnose_prompt_stall_flake` (read-only)
- gate tree `90f495af6e3e217f123ddd9dde4bac10d660389e`; 시험 blob SHA `e232e3842ffc1ddd6fbabed2adafe31d2878b885`.
- 시험 위치 `.claude/scripts/tests/test_r375_prompt_stall_20261213.py:106-110`; helper `:51-65`.

시험은 10초 지연 trace를 흉내 내고 `post=0.5` 조건에서 전체 subprocess wall time `< 3.0s`를 확인한다. 따라서 해당 assertion은 제한된 trace 대기뿐 아니라 process startup과 OS scheduling을 포함한다. Gate에서는 전체 실행만 실패하고 표적 재시험은 통과했지만 `--tb=no`라 실제 wall 측정값/traceback은 없다.

**사실:** 결과는 load/order-sensitive로 분류됐다. **추론:** scheduler/process startup 부하가 경계 시험에 영향을 줄 수 있다. **UNKNOWN:** 실제 로그 제한 회귀인지 scheduling만의 변동인지, 실패 때의 wall 값. agent는 실행·수정하지 않았다. timeout/assertion 완화는 원인 재현 전 금지다.

공식 출처: 없음(기존 report의 pytest 공식 reference를 참조). Agent wall duration/token 수 및 병렬 절감량은 도구 미제공/미측정이다.
