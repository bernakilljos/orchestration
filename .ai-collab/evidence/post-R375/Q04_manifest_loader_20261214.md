# Q04 (R794) · Agent Common SDK 선언 로더 + 계약 시험 (2026-12-14)

- 개발: 서브에이전트(격리 worktree) 초안 → 메인 재검증(재실행 33 pass · diff 전부 읽음) → 결함 #28 발견 후 보정해 채택.
- `agent_sdk.load_agent_manifest(path)` — YAML(.yaml/.yml · PyYAML) 또는 JSON 선언 `{"agents": {id: {...}}}` → agent_registry 형식 dict 목록 + 오류 목록 (예외 대신 · 잘못된 항목은 제외).
  - 메인 보정: 능력 목록 = 정본 `agent_registry.TOOL_CAPS` (하드코딩 제거) · 모델명 기본값 없음(None · 선택은 소비자) · 빈 model 거부 · timeout·메모리 bool/NaN/무한 거부.
- 시험 `test_q04_sdk_contract_20261214.py`: 기존 22 + 도구 계약 5(TOOL_CAPS 특성화 — 수정 전에도 통과하는 회귀 방지용) + 로더 4 + 메인 보정 5 = 36 · registry 소비자 test_phase12_self_heal_ops 19 함께 55 pass [확인].
- 폐기: 서브에이전트 모델 어댑터 시험 2 (양쪽 분기 단정 = 항상 통과) · «DB 어댑터» 주장 (시험 0) [확인].
- 미확인: 실제 선언 파일 사용처(소비자 연결) 없음 — 로더만 · 라우터 연계·자동 검증 훅 미구현.
