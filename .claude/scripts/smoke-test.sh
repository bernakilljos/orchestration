#!/usr/bin/env bash
# Smoke test — 핵심 도구 자동 점검
set +e
PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$PROJECT_ROOT"
export PYTHONUTF8=1      # Windows 기본 코드페이지에서 한글·대시 출력이 실패해 정상 도구가 실패로 셈되던 것

PASS=0
FAIL=0

run_test() {
  local name="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "  [OK] $name"; PASS=$((PASS+1))
  else
    echo "  [X] $name"; printf '%s\n' "$out" | tail -5 | sed 's/^/      /'; FAIL=$((FAIL+1))      # 실패 이유가 CI 기록에 남게
  fi
}

echo "[smoke-test] 핵심 도구 점검"
run_test "classify-task" python .claude/scripts/classify-task.py "코드 800줄"
run_test "auto-dispatch" python .claude/scripts/auto-dispatch.py "테스트"
run_test "recall-memory" python .claude/scripts/recall-memory.py "이미지"
run_test "rag-recall (build skip)" python .claude/scripts/rag-recall.py "이미지" --top 1
run_test "detect-system" python .claude/scripts/detect-system.py
run_test "log-decision" python .claude/scripts/log-decision.py "test"
run_test "log-activation" python .claude/scripts/log-activation.py hook smoke-test
run_test "track-determinism" python .claude/scripts/track-determinism.py "p" "r"
SMOKE_PNG="$(mktemp -d)/smoke.png"      # 검사할 그림을 만들어 쓴다 (전에는 저장소에 없는 폴더를 검사시켰다) · PIL 이 없으면 검사기가 스스로 건너뛴다
python -c "import sys; from PIL import Image; Image.linear_gradient('L').save(sys.argv[1])" "$SMOKE_PNG" 2>/dev/null      # whitespace 검사용
run_test "verify-image-whitespace" python .claude/scripts/verify-image-whitespace.py "$SMOKE_PNG"
rm -f "$SMOKE_PNG"; rmdir "$(dirname "$SMOKE_PNG")" 2>/dev/null
run_test "cost-dashboard" python .claude/scripts/cost-dashboard.py
run_test "update-claude-md" python .claude/scripts/update-claude-md.py
run_test "validate-plugin-schema" python .claude/scripts/validate-plugin-schema.py

echo ""
echo "[smoke-test] 결과: PASS=$PASS FAIL=$FAIL"
exit $FAIL
