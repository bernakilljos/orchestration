#!/bin/bash
# 구현 후 검증의 껍데기 — 판정 본문은 plugins/review_qa/hooks/post-impl-verify.sh 하나다.
# 12-29 결함 점검 영역 7: 이 자리에 11-22 이후 갱신되지 않은 옛 본문이 있었고 일꾼 배치 4개(claude·codex·codex-global·gemini)가 그것을 불렀다
#   → 직전 커밋의 보호 파일로 거짓 실패, 검사기가 죽어도 통과, git 아닌 폴더에서 검사 0건인데 «통과».
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REAL="$HERE/../../plugins/review_qa/hooks/post-impl-verify.sh"
if [ ! -f "$REAL" ]; then
  echo "[VERIFY] 검사 안 함 — 원본 plugins/review_qa/hooks/post-impl-verify.sh 없음 (통과 아님)" >&2
  exit 2
fi
# 원본은 표준 입력에서 훅 JSON 을 읽는다. 일꾼 배치는 입력을 주지 않으므로 닫아 둔다 (열린 통로를 기다리며 멈추지 않게)
export PIV_PROTECT_SUBDIRS=1   # 일꾼 경로는 하위 폴더의 config.py·.env 변경도 실패로 본다 (옛 본문이 잡던 것)
exec bash "$REAL" "$@" </dev/null
