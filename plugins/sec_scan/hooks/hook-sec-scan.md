# Hook: sec_scan

> **트리거 2종**:
> 1. test_gen PASS 후 — 꺼짐 (2026-06-08 · 편집마다 프로세스가 쌓여 등록 해제)
> 2. git commit·push 전 (시크릿 차단) — 켜짐 · 키트에서는 아래 설정 대신 `tool-dispatch.py` 가 호출

## 동작 1 — post-test-sec-scan.sh

```text
test_gen → tests 실행 PASS → sec_scan 호출
```

`.claude/scripts/ai-native-chain.sh sec_scan <file>` 가 진행.

## 동작 2 — pre-commit-secrets.sh

```text
사용자 git commit 시도 → gitleaks 즉시 실행 → 검출 시 차단
```

차단 패턴 = HIGH/CRITICAL 시크릿 (PAT·API key·private key).

## 설정 (`.claude/settings.json`)

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Bash",
      "hooks": [{
        "type": "command",
        "command": "bash ${CLAUDE_PROJECT_DIR}/plugins/sec_scan/hooks/pre-commit-secrets.sh",
        "timeout": 30
      }]
    }]
  }
}
```

## CLAUDE.md § 7-23 정합

HITL Approval Gate 와 동일 패턴:
- CRITICAL/HIGH 발견 = `approval-gate.py request`
- `/approve <task_id>` 받기 전에 진행 X
