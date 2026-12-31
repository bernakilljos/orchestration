---
name: skill-security-scanning
description: |
  코드 보안 스캔 — semgrep (OWASP) + gitleaks (시크릿) + bandit (Python) 통합.
  사용자가 "보안 스캔", "시크릿 검출", "OWASP", "AI-Native 2단계" 같은 말을 할 때 활성.
  커밋할 때 비밀값 검사만 자동으로 돌고, 전체 스캔은 /sec-scan 으로 실행한다.
---

# Skill: Security Scanning

## 트리거
- 수동: `/sec-scan`
- 꺼짐 (2026-06-08 · 편집마다 프로세스가 쌓여 등록 해제): hooks/post-test-sec-scan.sh (test_gen 완료 후) → `/sec-scan` 으로 직접 실행
- 자동: hooks/pre-commit-secrets.sh (git commit·push 전 비밀값 검사 · `tool-dispatch.py` 가 호출)
- 명시적 요청: "보안 검사", "취약점 찾아줘", "시크릿 새는지 봐"

## 스캐너 3종

### 1. gitleaks (시크릿)

```bash
gitleaks detect --source . --report-format json --report-path .claude/state/gitleaks.json
```

대상 패턴:
- AWS_ACCESS_KEY / SECRET_KEY
- GitHub PAT (`ghp_*`, `github_pat_*`)
- API keys (Stripe, OpenAI, Anthropic, Slack)
- Private keys (RSA, SSH, PGP)

### 2. semgrep (OWASP)

```bash
semgrep --config=auto --json --output=.claude/state/semgrep.json
```

룰셋:
- `p/owasp-top-ten` (필수)
- `p/security-audit`
- `p/secrets`
- 커스텀: `.semgrep/custom.yml`

### 3. bandit (Python)

```bash
bandit -r . -f json -o .claude/state/bandit.json -ll
```

검출:
- `eval()` 사용
- `pickle.loads` 신뢰 X 데이터
- `subprocess` shell=True
- `assert` 프로덕션 코드
- 약한 암호 (md5·sha1)

## 결과 통합

```python
# 예시 (키트에 이 파일은 없음)
def aggregate():
    issues = []
    issues.extend(parse_gitleaks(".claude/state/gitleaks.json"))
    issues.extend(parse_semgrep(".claude/state/semgrep.json"))
    issues.extend(parse_bandit(".claude/state/bandit.json"))
    return sorted(issues, key=lambda i: SEVERITY_ORDER[i.severity])
```

## 차단 정책

| severity | git commit | 다음 단계 |
|---|---|---|
| CRITICAL | 차단 | approval-gate.py request |
| HIGH | 차단 | approval-gate.py request |
| MEDIUM | 통과 | doc_auto 진행 + 사용자 알림 |
| LOW | 통과 | doc_auto 진행 + 로그만 |

## 자동 설치

세션 시작 때 자동 설치는 꺼져 있음. `.claude/scripts/install-sec-tools.sh` 는 `.claude/state/ai-native-chain.disabled` 가 있으면 아무것도 설치하지 않고 끝나므로 그때는 아래처럼 직접 설치한다 (Linux 예시 · Windows 는 gitleaks 릴리스의 zip):

```bash
pip install --user semgrep bandit
mkdir -p "$HOME/.local/bin"
command -v gitleaks >/dev/null || {
  curl -sSL https://github.com/gitleaks/gitleaks/releases/download/v8.21.2/gitleaks_8.21.2_linux_x64.tar.gz | tar -xz -C "$HOME/.local/bin" gitleaks
}
```

## False-Positive 튜닝

`.semgrepignore` + `.bandit` 으로 화이트리스트:
```text
# .semgrepignore
tests/
node_modules/
docs/screens/
```

## 연결 (chain)

sec_scan PASS → `doc_auto` 호출 (`ai-native-chain.sh doc_auto`).
sec_scan FAIL → `approval-gate.py request sec-<sha>` 등록 → `/approve` 대기.

## 참조

- `plugins/exec_orch/skills/skill-approval-gate.md`
- `.claude/scripts/approval-gate.py`
- OWASP Top 10 (2025): https://owasp.org/Top10/
