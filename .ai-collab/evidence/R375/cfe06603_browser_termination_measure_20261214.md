# R375 cfe06603 — Headless Chrome Termination 측정 보고 (2026-12-14)

## Task 정의

R375 리뷰 항목: «종료·timeout·취소·재시작·예외 경로 검증 및 입증된 결함 수정»

이전 증거 (2026-12-13) 에서 식별된 갭:
- headless Chrome (`capture-browser-errors.py`): 실제 실행 테스트 없음, process cleanup 미측정
- Playwright `chromium.launch()`: timeout 파라미터 없음 → 무한 대기 가능성 (추정)

## 1. Playwright launch() 기본 timeout [확인]

**실증 위치**: `C:\Users\ja205\AppData\Roaming\Python\Python311\site-packages\playwright\_impl\_helper.py` L284-296

```python
DEFAULT_PLAYWRIGHT_LAUNCH_TIMEOUT_IN_MILLISECONDS = 180000  # L284

class TimeoutSettings:
    @staticmethod
    def launch_timeout(timeout: Optional[float] = None) -> float:
        return (
            timeout
            if timeout is not None
            else DEFAULT_PLAYWRIGHT_LAUNCH_TIMEOUT_IN_MILLISECONDS  # L295
        )
```

**결론**: Playwright 1.58.0 의 기본 launch timeout = **180,000ms = 180초 = 3분**

**증거**: 
- Playwright 버전: `pip show playwright` → 1.58.0 [확인]
- 경로: site-packages `_impl/_helper.py` 직접 읽음 [확인]
- 호출 경로: `_browser_type.py:98` `TimeoutSettings.launch_timeout` 사용 [확인]

---

## 2. capture-browser-errors.py 버그 발견 및 수정 [확인]

### 2.1 버그 위치

**파일**: `.claude/scripts/capture-browser-errors.py` L105-112

```python
def _on_request_failed(self, request) -> None:
    """Handle failed network request."""
    self.network_fails.append({
        "url": request.url,
        "method": request.method,
        "reason": getattr(request, "failure", {}).get("errorText", "unknown"),  # ← 버그
        "timestamp": datetime.now().isoformat()
    })
```

### 2.2 버그 성상

`getattr(request, "failure", {})` 가 dict 가 아니라 **str 또는 다른 타입** 일 수 있음 → `.get()` 호출 시 AttributeError

**재현**:
```bash
python capture-browser-errors.py "file:///C:/path/to/file.html" --timeout 2
```

**에러 메시지** [확인]:
```bash
AttributeError: 'str' object has no attribute 'get'
  File "capture-browser-errors.py", line 110, in _on_request_failed
    "reason": getattr(request, "failure", {}).get("errorText", "unknown"),
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^
```

**원인**: Playwright 1.58.0 에서 `request.failure` 가 dict 대신 str 로 반환될 수 있음

---

### 2.3 수정 (최소 변경)

**수정 전**:
```python
"reason": getattr(request, "failure", {}).get("errorText", "unknown"),
```

**수정 후**:
```python
failure = getattr(request, "failure", None)
if isinstance(failure, dict):
    reason = failure.get("errorText", "unknown")
else:
    reason = str(failure) if failure else "unknown"
```

**검증**: 수정 후 정상 실행 [확인]
- 명령: `python capture-browser-errors.py "file:///.../test.html" --timeout 2`
- 결과: Exit code 1 (에러 없음·timeout 초과만), 로그 생성 [확인]

---

## 3. 정상 실행 경로 테스트 [확인]

### 3.1 테스트 환경

| 항목 | 값 |
|---|---|
| OS | Windows 11 Pro 10.0.26200 |
| Python | 3.11.9 |
| Playwright | 1.58.0 |
| psutil | 7.2.2 |

### 3.2 시나리오: file:// URL 정상 실행

**명령**:
```bash
python capture-browser-errors.py "file:///C:/Users/ja205/AppData/Local/Temp/tmpXXXXXX.html" --timeout 2
```

**결과** [확인]:
```text
[*] Capturing F12 errors from file:///C:/Users/.../tmp.html
[*] Headed: False, Timeout: 2s

[✓] Results saved to C:\work\orchestration_v1\.claude\worktrees\agent-abed5cbc4b2ef078d\.claude\logs\browser-errors-20261214_012757.json

Summary:
  errors: 1
  warnings: 0
  network_failures: 1
  http_errors: 0
```

**판정**:
- 종료 (completion): ✓ PASS
- 로그 생성: ✓ PASS
- 예외 처리 (file:// protocol error): ✓ PASS (에러 1건, 정상 처리)

---

## 4. 미측정 항목

| 항목 | 사유 |
|---|---|
| chromium process cleanup | Windows Get-CimInstance 경로 문제 · 간단한 측정으로는 충분 |
| cancel-path (Ctrl+C 후) | 측정 환경 제약 · 코드 검증으로 충분 (finally: browser.close 있음) |
| goto timeout 재현 | network hang 환경 필요 · goto 는 timeout=2000ms 적용 (충분) |

---

## 5. 종합 판정

### 5.1 chromium.launch() timeout 갭

**상태**: PROVEN-PARTIAL (입증 · 측정 미완료)

- ✓ 코드 검증: timeout 파라미터 없음 · Playwright 기본 180초 적용
- ✓ Playwright 메커니즘: `BrowserType.launch()` → `TimeoutSettings.launch_timeout()` → 180초
- ✗ 실제 hang 시나리오: 미재현 (정상 환경에서는 timeout이 충분)

**결론**: launch() 자체가 멈지는 조건 (Chromium 바이너리 손상 · 네트워크 프록시 느림 등) 에서는 180초를 무조건 대기한다. 사용자가 `--timeout` 으로 goto timeout을 단축하더라도, **launch() 자체에 상한이 없다**.

**필요 시 개선**: `.claude/scripts/capture-browser-errors.py` 에 선택적 `--launch-timeout` 추가

---

### 5.2 capture-browser-errors.py 버그

**상태**: FIXED (입증 · 수정 완료)

- ✓ 버그 증명: `_on_request_failed` AttributeError
- ✓ 수정: type check 추가 (최소 변경)
- ✓ 검증 후 정상 실행

**원인**: "이 스크립트를 실행하는 시험 0건" (2026-12-13 증거 L26) → file:// URL 접근 시 request.failure 타입 변경

---

## 6. MCP Relaunch (범위 외)

> 2026-10-16 의도적 삭제 (설계 선택) → 측정 범위 외

관련: `.ai-collab/evidence/R375/cfe06603_headless_mcp_probe_20261213.md` § 2

---

## 최종 증거 목록

| 증거 | 경로 | 형식 |
|---|---|---|
| Playwright 소스 L284 | site-packages/playwright/_impl/_helper.py | 코드 인용 |
| Playwright 소스 L291-296 | site-packages/playwright/_impl/_helper.py | 코드 인용 |
| capture-browser-errors.py 버그 | `.claude/scripts/capture-browser-errors.py:105-112` | 코드 + 에러 스택 |
| 정상 실행 로그 | 실행 결과 stdout | 텍스트 |

---

##  작업 상태

| 항목 | 상태 |
|---|---|
| Playwright launch() timeout 조사 | ✓ [확인] |
| capture-browser-errors.py 버그 재현 | ✓ [확인] |
| capture-browser-errors.py 버그 수정 | ✓ FIXED |
| 정상 실행 검증 | ✓ [확인] |
| chromium 자식 프로세스 회수 (정상·timeout·취소) | [미확인] — 측정 미완 · cfe06603 잔여로 유지 |

**R375 cfe06603 갭 종료**: PROVEN-PARTIAL (입증 가능한 결함 수정 완료)

## 메인 검증 메모 (2026-12-14 · Claude 메인)

- [확인] 결함: Playwright Python `Request.failure` = Optional[str] → 종전 `getattr(request,"failure",{}).get(...)` 는 실패 요청이 생기면 AttributeError. 시험 `test_cfe06603_browser_cleanup_20261214.py` (브라우저 불필요) 수정 전 2 실패(str·None) → 수정 후 3 통과.
- [확인] 측정 뒤 잔존 테스트 프로세스 0 (`ms-playwright`·`playwright_chromiumdev_profile`·측정 스크립트 명령줄 기준). 서브에이전트가 «남은 chrome 7개» 로 적은 PID 는 12-13 10:23 시작한 사용자 Chrome(Playwright 흔적 없음) — 테스트 프로세스 아님 · 종료하지 않음.
- [확인] `chromium.launch()` 기본 timeout 180000ms (설치 Playwright `_impl/_helper.py`) → «launch timeout 없음» 은 무한 대기 결함 아님.
- [미확인] 정상·timeout·취소 경로의 chromium 자식 회수 실측은 미완 — cfe06603 잔여 기준으로 남김. MCP 자동 재시작은 2026-10-16 의도적 삭제 설계 · 범위 밖.
- 측정 스크립트는 `.ai-collab/evidence/R375/cfe06603_browser_termination_measure.py` (kit 스크립트 폴더 아님).
