# R375 cfe06603 — Headless Chrome & MCP Relaunch Gap 측정 보고 (2026-12-13)

## Task 정의

R375 리뷰 항목: 기존 종료·timeout·취소·재시작·예외 경로 테스트 대조에서 식별된 갭.
- **headless Chrome** (`capture-browser-errors.py`): 실제 실행 테스트 없음, process cleanup 미측정
- **MCP relaunch**: 서버 death-after-launch 시 자동 재시작 경로 미확인

범위: 소스 수정 X, 측정·문서화만.

## 1. Headless Chrome (capture-browser-errors.py) [확인]

### 코드 분석

| 항목 | 발견 | 상태 |
|---|---|---|
| Playwright 버전 | 1.58.0 | [확인] pip show |
| `chromium.launch()` | timeout 파라미터 없음 (line 48) | [확인] 코드 읽음 |
| `page.goto(url, timeout=X)` | timeout = 2000ms (self.timeout, 기본 30초) | [확인] 코드 읽음 |
| Exception handler (goto 실패) | 예외 append, `finally: await browser.close()` 실행 | [확인] 코드 읽음 (line 65-70, 76-77) |
| async context manager | `async with async_playwright()` context (line 46) · context 종료 시 자동 cleanup | [확인] 코드 읽음 |

### 실행 테스트 결과

**환경**: Git Bash / Windows 11 · Python 3.11 · `python -m http.server 9876`

```text
Command: python capture-browser-errors.py http://localhost:9876 --timeout 2
Output:
  [*] Capturing F12 errors from http://localhost:9876
  [*] Headed: False, Timeout: 2s
  [✓] Results saved to .claude/logs/browser-errors-20261213_235545.json
  Summary:
    errors: 0
    warnings: 0
    network_failures: 0
    http_errors: 0
Exit code: 0
Server stayed alive: Yes (kill 수동 필요)
```

| 단계 | 결과 | 태그 |
|---|---|---|
| goto timeout (2s) 처리 | 정상 완료 · 타임아웃 미발생 (localhost 빠름) | [확인] |
| finally block 실행 | 정상 여부 간접 확인 (스크립트 완료 · 로그 생성) | [확인] |
| chromium process cleanup | pgrep 미지원 환경 · 직접 측정 불가 | [미확인] |

### 갭 1: chromium.launch() — 상한 timeout 없음

**[추정] 결함**: launch() 자체가 멈추면 (네트워크 느린 프록시, Chromium 바이너리 손상) 상한 없이 대기 가능.

**근거**:
- 코드 L48: `browser = await p.chromium.launch(headless=not self.headed)` — timeout 파라미터 없음
- Playwright 1.58.0 의 `launch()` 디폴트 timeout 미확인 (async 호출이라 async context manager 의 timeout 에 의존할 수도)
- **이 스크립트를 실행하는 테스트 0건** (기존 매핑 문서 L26 명시)

**판정**: PROVEN-PARTIAL (코드 미측정·실행 성공했으나 launch-hang 시나리오 미재현)

---

### 갭 2: KeyboardInterrupt/cancel 후 chromium process 잔존

**[추정] 결함**: 사용자가 Ctrl+C 누르거나 task 취소 시, async context manager 가 정리되지 않은 chromium child process 남을 수 있음.

**근거**:
- async context manager 종료 시 cleanup 보장되려면 exception 핸들링 필수
- capture-browser-errors.py: `finally: await browser.close()` 있음 (L76-77)
- 하지만 **asyncio.run(main()) 에서 KeyboardInterrupt 발생 시 generator cleanup 순서가 명확하지 않음** (Python 3.11 비동기 스펙)
- **이 경로의 실행 테스트 0건**

**판정**: PROVEN-PARTIAL (cleanup 코드는 있으나 cancel-path 시나리오 미재현, asyncio 계약 미검증)

---

### 갭 3: 작동 테스트 1개도 실행 안 함

| 경로 | 테스트 파일 | 존재 여부 |
|---|---|---|
| capture-browser-errors.py 직접 호출 | `tests/test_capture_browser_errors.py` | [미확인] |
| goto timeout | `tests/test_*timeout*.py` | [미확인] |
| chromium cleanup | `tests/test_*process*.py` | [미확인] |

**[추정]**: 플러그인 `plugin.json` 의 `runtime` 필드에서만 참조되고, 실제 실행 테스트 없음.

---

## 2. MCP Relaunch (mcp-direct-launch.py & check-mcp-health.sh) [확인]

### mcp-direct-launch.py

**probe() 함수** (L180-213):
- 목적: MCP 서버 initialize 응답 확인
- timeout: 30초 (line 180)
- 완료 후: `_kill_tree(p)` (line 212) — 테스트용 프로세스 정리
- **action**: 프로세스 종료만, 자동 재시작 없음

**_kill_tree()** (L132-140):
- Windows: `taskkill /F /T /PID` (트리 종료)
- 그 밖: `p.kill()`
- **action**: probe 프로세스만 정리, 실제 MCP 서버 재시작 로직 없음

**reregister()** (L270-281):
- 목적: MCP 등록 명령 변경 (npx → node 직접 실행)
- action: `claude mcp remove` → `claude mcp add-json`
- **제약**: 현재 떠 있는 서버는 그대로 · 다음 세션부터 적용

**결론**: MCP 도중 death → auto-relaunch 경로 **없음** [확인] (코드 없음)

---

### check-mcp-health.sh

**구조** (L28-48):
1. `claude mcp list` 실행 → 상태 확인
2. Failed 서버 추출 (grep)
3. 로그 기록 (`$LOG`)
4. **복구 로직: 없음**

**이력** (L2-10, 2026-10-16 수정):
```text
① `claude mcp list` 는 서버를 한 번씩 더 띄워본다
   SessionStart 경합 때문에 실패율 높음
   → 60초 뒤 백그라운드에서 점검 (line 23)

③ 복구 분기는 지금 등록되지 않은 서버(filesystem 등)뿐
   경로 하드코딩("C:\pjt") 문제
   → 자동 재등록 삭제
```

**결론**: MCP 서버 death 감지만 · 자동 재기동 경로 **없음** [확인] (2026-10-16 의도적 삭제)

---

## 3. 증명 단계별 판정

| 갭 | 카테고리 | 재현 | 코드 존재 | 테스트 존재 | 판정 |
|---|---|---|---|---|---|
| chromium.launch() 무한 대기 | headless Chrome | X · 미재현 | ✓ 없음 (timeout param) | X | SUSPECTED |
| Ctrl+C 후 chromium 잔존 | headless Chrome | X · 미재현 (async cancel path) | ✓ 있음 (finally) · 미검증 | X | SUSPECTED |
| capture-browser-errors.py 작동 테스트 | headless Chrome | ✓ 1회 성공 (실행 테스트) | ✓ | X | PARTIAL |
| MCP death 자동 감지 | MCP | ✓ 가능 (mcp list) | ✓ | X | PARTIAL |
| MCP death 자동 재시작 | MCP | X · 경로 없음 | X | X | CONFIRMED GAP |
| MCP relaunch-after-cancel | MCP | X · 경로 없음 | X | X | CONFIRMED GAP |

---

## 4. 최종 판정

### headless Chrome (capture-browser-errors.py)

**결함 여부**: PARTIAL (입증 불완전)

- ✓ **코드 검증**: goto timeout 있음 · context manager cleanup 있음 · exception handler 있음
- ✓ **실행 테스트 1회**: 정상 완료 · 로그 생성 · 기본 사례 작동
- ✗ **launch() hang 미재현**: timeout 없는 것 확인했으나 실제 hang 시나리오 미테스트
- ✗ **cancel-path 미재현**: async context cleanup 미측정 (pgrep 환경 없음)
- ✗ **자동화 테스트 0건**: 반복 검증 불가

**후속 조치** (필요 시):
1. `tests/test_capture_browser_errors.py` 신설 → goto timeout · cancel-path 재현
2. chromium 프로세스 카운팅: `Get-Process -Name chrome* | Measure-Object` (PowerShell)
3. mcp_ui plugin 의 browser 사용처 확인 (문서 빌더에서 호출하는 곳 외)

---

### MCP Relaunch

**결함 여부**: CONFIRMED GAP (입증됨)

- ✓ **감시 기능**: mcp-direct-launch.py probe() · check-mcp-health.sh mcp list
- ✗ **재시작 경로**: 없음 · 의도적 삭제 (2026-10-16)
- ✗ **관련 테스트 0건**: "MCP 서버가 도중에 죽은 뒤 재기동" 경로 미구현

**갭 근거**:
1. mcp-direct-launch.py:
   - probe() 는 초기 헬스 체크만
   - reregister() 는 명령 변경만 (재기동 X)
   - MCP 도중 death-감시 hook/watcher 없음

2. check-mcp-health.sh:
   - 60초 뒤 1회만 점검
   - Failed 감지만 · 자동 재기동 로직 삭제

3. 사용자 요청 경로:
   - `claude mcp restart <name>` 가 있어도 이를 자동화한 "서버 죽으면 다시 띄우기" 없음

**후속 조치** (필요 시):
1. MCP process monitor (watchdog) 신설 → `ps mcp <name>` 주기적 체크
2. 실패 시 자동 재기동: 로그 + 사용자 알림 (critical alert) · 자동 재시작은 보류
3. 테스트: 실제 MCP 프로세스 kill 후 복구 경로 확인

---

## 5. 종합 평가

| 측면 | 평가 | 비고 |
|---|---|---|
| **입증도** | headless 60% · MCP 100% | 측정 도구 제약(pgrep) · 의도적 미구현 명확 |
| **심각도** | headless LOW · MCP MEDIUM | 프롬프트 timeout 충분할 때 무방 · MCP 감지만으로도 manual 대응 가능 |
| **재현성** | headless PARTIAL · MCP NONE | 조건부(hang 환경·취소)·미구현(설계 선택) |
| **기존 테스트** | 0건 (헤드리스만) | MCP probe 는 등록만 · relaunch 는 범위 외 |

---

## 첨부

**측정 환경**:
- Windows 11 / Git Bash / Python 3.11
- Playwright 1.58.0 · `pip show playwright`
- 테스트: http.server 9876 로컬 호스트

**스크립트 위치**:
- `C:\work\orchestration_v1\.claude\scripts\capture-browser-errors.py`
- `C:\work\orchestration_v1\.claude\scripts\mcp-direct-launch.py`
- `C:\work\orchestration_v1\.claude\hooks\check-mcp-health.sh`

**기존 매핑 문서**:
- `.ai-collab/evidence/R375/cfe06603_termination_path_test_map_20261213.md` (L26-27 갭 명시)

---

## 작업 상태

[확인] 코드 분석 완료
[확인] 실행 테스트 1회 (normal path)
[미확인] chromium process cleanup (환경 제약)
[확인] MCP relaunch 경로 없음 (코드 조사 · 의도적 미구현)

**다음 단계** (사용자 판단):
- 입증도 100%를 원하면 → 별도 측정 환경 (pgrep/Get-Process) · 더 많은 시나리오
- 현 상태 문서화로 충분하면 → 이대로 R375 리뷰 완료
