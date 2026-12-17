# a56dc4a2 «네트워크차단격리» — SVN·Git+SVN 혼합 loopback 단절·재연결 (로컬 격리 범위)

실행: 2026-12-17T23:01:33+09:00 · 도구: svn `svn, version 1.14.2 (r1899510)` · svnserve `svnserve, version 1.14.2 (r1899510)` · git `git version 2.52.0.windows.1` · python `3.14.2`
재실행: `python .ai-collab/evidence/R375/a56dc4a2_svn_loopback_20261217.py --md` (종료 코드 0 = 전 칸 PASS · 1 = FAIL · 3 = UNKNOWN)

**실제 네트워크 시험(실제 NIC·방화벽·외부망 단절)은 사용자 보류라 하지 않았다.** 이 문서는 임시 폴더의 svnadmin 저장소와 127.0.0.1 의 임시 endpoint 만 쓴 격리 재현이며, «네트워크시험» 기준의 합격 근거가 아니다.

전체 판정(이 격리 범위): **PASS**

## 방법

- 저장소: `svnadmin create <TMP>/<환경>/repo` · 익명 쓰기 허용(`conf/svnserve.conf`) · 인증 정보 없음
- 서버: `svnserve -d --foreground --listen-host 127.0.0.1 --listen-port <S> -r <TMP>/<환경>/repo` — 창 없이(`CREATE_NO_WINDOW`) · 빈 포트 · 이 실행이 띄운 pid 만 종료
- 작업본: `svn checkout svn://127.0.0.1:<S>` → `calc.py`·`.claude/commands/probe.md` 기준 커밋(r1) → 두 파일 로컬 수정(미커밋). 다른 작업본에서 6MB 파일을 r2 로 올려 «서버에 받을 것» 을 만들어 둠
- 혼합 환경: 같은 폴더에 `git init`(`.svn/` 제외) + 기준 커밋 — Git 과 SVN 이 같은 경로를 함께 관리
- 상태 fixture: 작업본 안 `.claude/state/request-ledger.json`·`.claude/state/orca.db`(file_audit) — 운영 원장 아님
- 이 실행이 직접 부르는 svn 은 전부 `--non-interactive --config-dir <TMP>/svncfg`
- 단계마다 ① endpoint 상태 확인 ② 대조 명령(서버에 실제로 닿는 svn — 장애가 진짜 걸렸는지) ③ 킷 소비자 묶음(생산 코드 그대로 · 별도 프로세스) ④ 바이트 해시

킷 소비자(묶음 1회에 전부 호출): `vcs_capability.detect`·`changes`·`wc_identity`·`svn_modified` · `request-ledger._change_list` · `save_solution._session_evidence` · `independent_verifier.changed_paths` · `sync-plugins._uncommitted_paths` · `vcs_capability.py kind|changed`(CLI 종료 코드)

## 환경 × 단계 결과

| 환경 | 단계 | endpoint | 대조 명령 rc(초) | 킷 묶음 초 | 변경 목록 known/complete | CLI changed rc | 작업본 리비전(킷 보고) | 로컬 변경 관점 결과 = P1 | 바이트 불변 | 판정 |
|---|---|---|---|---|---|---|---|---|---|---|
| SVN 만 | P1 정상 | svnserve | 0 (0.1) | 1.76 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| SVN 만 | P2 단절(서버 종료) | refused | 1 (2.1) | 1.68 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| SVN 만 | P3 무응답 endpoint | silent | 시간 초과(내 자식 종료) (12.0) | 1.99 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| SVN 만 | P4 전송 중 끊김 | svnserve | 1 (0.1) | 1.73 | True/True | 0 | r2 | 예 | 예 | **PASS** |
| SVN 만 | P5 재연결(같은 포트) | svnserve | 0 (0.1) | 2.23 | True/True | 0 | r2 | 예 | 예 | **PASS** |
| Git+SVN 혼합 | P1 정상 | svnserve | 0 (0.1) | 2.83 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| Git+SVN 혼합 | P2 단절(서버 종료) | refused | 1 (2.3) | 2.67 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| Git+SVN 혼합 | P3 무응답 endpoint | silent | 시간 초과(내 자식 종료) (12.0) | 2.72 | True/True | 0 | r0 | 예 | 예 | **PASS** |
| Git+SVN 혼합 | P4 전송 중 끊김 | svnserve | 1 (0.3) | 2.43 | True/True | 0 | r2 | 예 | 예 | **PASS** |
| Git+SVN 혼합 | P5 재연결(같은 포트) | svnserve | 0 (0.1) | 3.06 | True/True | 0 | r2 | 예 | 예 | **PASS** |

판정 기준 — 장애 단계(P2~P4): 대조 명령이 실패해 장애가 실제로 걸렸고, 킷 묶음이 180초 안에 끝났고, 로컬 변경 두 파일이 목록에 남았거나 «모름»(known=False · CLI 3)으로 보고됐고, 원장·상태 DB·작업 파일·`svn diff`(혼합은 git HEAD+status 도) 해시가 P1 과 같음. 하나라도 관측 못 하면 UNKNOWN.

## SVN 만 — 단계별 실제 명령과 결과

- P2 종료: {'pid_owned': True, 'exit': 1}

### P1 정상

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.11초
  - stdout 끝: `M                1   .claude\commands\probe.md | ?                    .claude\state |         *        0   . | Status against revision:      2`
- 킷 묶음: 1.76초 (함수별 {"detect": 0.08, "changes": 0.1, "wc_identity": 0.13, "svn_modified": 0.04, "request_ledger": 0.12, "save_solution": 0.37, "independent_verifier": 0.15, "sync_plugins": 0.11, "cli": 0.43})
- `detect`: kind=`svn` · tool_ok={"svn": true} · caps={"svn": "available"}
- `changes`: known=True · complete=True · source=['svn'] · files=[".claude/commands/probe.md", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "bfbee40c-9cd4-1c44-9807-9043ed4ac68c", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": ["세션 변경 svn 작업본 r0 · 파일 1 (미커밋 1)"], "files": ["calc.py"], "evidence": ["svn uuid=bfbee40c-9cd4-1c44-9807-9043ed4ac68c r0 ^/ manifest calc.py:7d0637977e9c43ea"], "uncertain": [], "notes": [], "kind": "svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "9d44d59521c1c2dc", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068"}

### P2 단절(서버 종료)

- endpoint: 기대 `refused` · 실제 `refused`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=1 · 2.11초
  - stderr: `svn: E170013: Unable to connect to a repository at URL 'svn://127.0.0.1:56636' | svn: E730061: Can't connect to host '127.0.0.1': 대상 컴퓨터에서 연결을 거부했으므로 연결하지 못했습니다.`
- 킷 묶음: 1.68초 (함수별 {"detect": 0.05, "changes": 0.1, "wc_identity": 0.13, "svn_modified": 0.03, "request_ledger": 0.13, "save_solution": 0.19, "independent_verifier": 0.16, "sync_plugins": 0.13, "cli": 0.57})
- `detect`: kind=`svn` · tool_ok={"svn": true} · caps={"svn": "available"}
- `changes`: known=True · complete=True · source=['svn'] · files=[".claude/commands/probe.md", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "bfbee40c-9cd4-1c44-9807-9043ed4ac68c", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": ["세션 변경 svn 작업본 r0 · 파일 1 (미커밋 1)"], "files": ["calc.py"], "evidence": ["svn uuid=bfbee40c-9cd4-1c44-9807-9043ed4ac68c r0 ^/ manifest calc.py:7d0637977e9c43ea"], "uncertain": [], "notes": [], "kind": "svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "9d44d59521c1c2dc", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068"}

### P3 무응답 endpoint

- endpoint: 기대 `silent` · 실제 `silent`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=None (시간 초과 12초 · 내 자식 종료) · 12.01초
- 킷 묶음: 1.99초 (함수별 {"detect": 0.05, "changes": 0.09, "wc_identity": 0.14, "svn_modified": 0.03, "request_ledger": 0.14, "save_solution": 0.48, "independent_verifier": 0.16, "sync_plugins": 0.12, "cli": 0.56})
- `detect`: kind=`svn` · tool_ok={"svn": true} · caps={"svn": "available"}
- `changes`: known=True · complete=True · source=['svn'] · files=[".claude/commands/probe.md", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "bfbee40c-9cd4-1c44-9807-9043ed4ac68c", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": ["세션 변경 svn 작업본 r0 · 파일 1 (미커밋 1)"], "files": ["calc.py"], "evidence": ["svn uuid=bfbee40c-9cd4-1c44-9807-9043ed4ac68c r0 ^/ manifest calc.py:7d0637977e9c43ea"], "uncertain": [], "notes": [], "kind": "svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "9d44d59521c1c2dc", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068"}
- endpoint_conns: 2

### P4 전송 중 끊김

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn update --non-interactive --config-dir <TMP>\svncfg` → rc=1 · 0.13초
  - stderr: `svn: E730054: Can't read from connection: 현재 연결은 원격 호스트에 의해 강제로 끊겼습니다.`
  - stdout 끝: `Updating '.':`
- 킷 묶음: 1.73초 (함수별 {"detect": 0.06, "changes": 0.13, "wc_identity": 0.15, "svn_modified": 0.03, "request_ledger": 0.24, "save_solution": 0.19, "independent_verifier": 0.15, "sync_plugins": 0.12, "cli": 0.45})
- `detect`: kind=`svn` · tool_ok={"svn": true} · caps={"svn": "available"}
- `changes`: known=True · complete=True · source=['svn'] · files=[".claude/commands/probe.md", "calc.py"] · reasons=["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "bfbee40c-9cd4-1c44-9807-9043ed4ac68c", "revision": "2", "path": "^/", "complete": false}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "svn", "reasons": ["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기", "요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": ["세션 변경 svn 작업본 r2(미완성 작업본) · 파일 1 (미커밋 1)"], "files": ["calc.py"], "evidence": ["svn uuid=bfbee40c-9cd4-1c44-9807-9043ed4ac68c r2(미완성 작업본) ^/ manifest calc.py:7d0637977e9c43ea"], "uncertain": [], "notes": [], "kind": "svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`svn` · changed rc=0 · stderr=`[svn] svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기`
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "9d44d59521c1c2dc", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068"}
- proxy: {"conns": 2, "relayed_bytes": 1048783, "cuts": 1}
- svn_status_raw: "!       .\nM       .claude\\commands\\probe.md\n?       .claude\\state\nM       calc.py\n"
- root_wc_status_xml: "<wc-status    props=\"none\"    item=\"incomplete\"    revision=\"2\">"
- big_bin_in_wc: false

### P5 재연결(같은 포트)

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.15초
  - stdout 끝: `M                1   .claude\commands\probe.md | ?                    .claude\state | !       *        2   . | Status against revision:      2`
- 킷 묶음: 2.23초 (함수별 {"detect": 0.08, "changes": 0.13, "wc_identity": 0.38, "svn_modified": 0.07, "request_ledger": 0.17, "save_solution": 0.34, "independent_verifier": 0.17, "sync_plugins": 0.14, "cli": 0.43})
- `detect`: kind=`svn` · tool_ok={"svn": true} · caps={"svn": "available"}
- `changes`: known=True · complete=True · source=['svn'] · files=[".claude/commands/probe.md", "calc.py"] · reasons=["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "bfbee40c-9cd4-1c44-9807-9043ed4ac68c", "revision": "2", "path": "^/", "complete": false}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "svn", "reasons": ["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기", "요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": ["세션 변경 svn 작업본 r2(미완성 작업본) · 파일 1 (미커밋 1)"], "files": ["calc.py"], "evidence": ["svn uuid=bfbee40c-9cd4-1c44-9807-9043ed4ac68c r2(미완성 작업본) ^/ manifest calc.py:7d0637977e9c43ea"], "uncertain": [], "notes": [], "kind": "svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`svn` · changed rc=0 · stderr=`[svn] svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기`
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "9d44d59521c1c2dc", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068"}
- 재개:
  - update: `svn update --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.21초 · stdout 끝 `Updating '.': | A    big.bin | Updated to revision 2.`
  - commit_1: `svn commit --non-interactive --config-dir <TMP>\svncfg -m after reconnect calc.py .claude/commands/probe.md` → rc=0 · 0.17초 · stdout 끝 `Sending        calc.py | Transmitting file data ..done | Committing transaction... | Committed revision 3.`
  - commit_2_same_request: `svn commit --non-interactive --config-dir <TMP>\svncfg -m after reconnect calc.py .claude/commands/probe.md` → rc=0 · 0.05초
  - 리비전: {"before": 2, "after_first_commit": 3, "after_repeat": 3} (1회 커밋 = +1 · 같은 커밋 재시도 = 변화 없음이어야 함)
  - 끊겼던 큰 파일이 원본과 같은가: True · update 뒤 로컬 변경 유지: True · 상태·원장 바이트 P1 과 같음: True
  - 커밋 뒤 `svn_modified`: [] · `changes`: {"kind": "svn", "known": true, "complete": true, "files": []}

## Git+SVN 혼합 — 단계별 실제 명령과 결과

- P2 종료: {'pid_owned': True, 'exit': 1}

### P1 정상

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.14초
  - stdout 끝: `?                    .claude\state | ?                    .git |         *        0   . | Status against revision:      2`
- 킷 묶음: 2.83초 (함수별 {"detect": 0.15, "changes": 0.43, "wc_identity": 0.27, "svn_modified": 0.07, "request_ledger": 0.39, "save_solution": 0.11, "independent_verifier": 0.14, "sync_plugins": 0.17, "cli": 0.82})
- `detect`: kind=`git+svn` · tool_ok={"git": true, "svn": true} · caps={"git": "available", "svn": "available"}
- `changes`: known=True · complete=True · source=['git', 'svn'] · files=[".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "f6025d81-e57e-ec4b-9c21-825dac5a3a0b", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "git+svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": ["관리 범위 모호(같은 깊이 git·svn) 파일 1개 근거 제외"], "kind": "git+svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`git+svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "cd1d3c039e129bb0", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068", "git_head_status": "244310cb4409a323"}

### P2 단절(서버 종료)

- endpoint: 기대 `refused` · 실제 `refused`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=1 · 2.27초
  - stderr: `svn: E170013: Unable to connect to a repository at URL 'svn://127.0.0.1:56673' | svn: E730061: Can't connect to host '127.0.0.1': 대상 컴퓨터에서 연결을 거부했으므로 연결하지 못했습니다.`
- 킷 묶음: 2.67초 (함수별 {"detect": 0.2, "changes": 0.25, "wc_identity": 0.15, "svn_modified": 0.14, "request_ledger": 0.38, "save_solution": 0.13, "independent_verifier": 0.17, "sync_plugins": 0.18, "cli": 0.81})
- `detect`: kind=`git+svn` · tool_ok={"git": true, "svn": true} · caps={"git": "available", "svn": "available"}
- `changes`: known=True · complete=True · source=['git', 'svn'] · files=[".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "f6025d81-e57e-ec4b-9c21-825dac5a3a0b", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "git+svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": ["관리 범위 모호(같은 깊이 git·svn) 파일 1개 근거 제외"], "kind": "git+svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`git+svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "cd1d3c039e129bb0", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068", "git_head_status": "244310cb4409a323"}

### P3 무응답 endpoint

- endpoint: 기대 `silent` · 실제 `silent`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=None (시간 초과 12초 · 내 자식 종료) · 12.01초
- 킷 묶음: 2.72초 (함수별 {"detect": 0.11, "changes": 0.28, "wc_identity": 0.42, "svn_modified": 0.05, "request_ledger": 0.46, "save_solution": 0.11, "independent_verifier": 0.13, "sync_plugins": 0.27, "cli": 0.69})
- `detect`: kind=`git+svn` · tool_ok={"git": true, "svn": true} · caps={"git": "available", "svn": "available"}
- `changes`: known=True · complete=True · source=['git', 'svn'] · files=[".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "f6025d81-e57e-ec4b-9c21-825dac5a3a0b", "revision": "0", "path": "^/", "complete": true}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "git+svn", "reasons": ["요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": ["관리 범위 모호(같은 깊이 git·svn) 파일 1개 근거 제외"], "kind": "git+svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`git+svn` · changed rc=0
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "cd1d3c039e129bb0", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068", "git_head_status": "244310cb4409a323"}
- endpoint_conns: 2

### P4 전송 중 끊김

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn update --non-interactive --config-dir <TMP>\svncfg` → rc=1 · 0.28초
  - stderr: `svn: E730054: Can't read from connection: 현재 연결은 원격 호스트에 의해 강제로 끊겼습니다.`
  - stdout 끝: `Updating '.':`
- 킷 묶음: 2.43초 (함수별 {"detect": 0.09, "changes": 0.22, "wc_identity": 0.13, "svn_modified": 0.03, "request_ledger": 0.49, "save_solution": 0.1, "independent_verifier": 0.16, "sync_plugins": 0.16, "cli": 0.82})
- `detect`: kind=`git+svn` · tool_ok={"git": true, "svn": true} · caps={"git": "available", "svn": "available"}
- `changes`: known=True · complete=True · source=['git', 'svn'] · files=[".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"] · reasons=["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "f6025d81-e57e-ec4b-9c21-825dac5a3a0b", "revision": "2", "path": "^/", "complete": false}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "git+svn", "reasons": ["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기", "요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": ["관리 범위 모호(같은 깊이 git·svn) 파일 1개 근거 제외"], "kind": "git+svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`git+svn` · changed rc=0 · stderr=`[git+svn] svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기`
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "cd1d3c039e129bb0", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068", "git_head_status": "244310cb4409a323"}
- proxy: {"conns": 2, "relayed_bytes": 1048783, "cuts": 1}
- svn_status_raw: "!       .\nM       .claude\\commands\\probe.md\n?       .claude\\state\n?       .git\nM       calc.py\n"
- root_wc_status_xml: "<wc-status    item=\"incomplete\"    revision=\"2\"    props=\"none\">"
- big_bin_in_wc: false

### P5 재연결(같은 포트)

- endpoint: 기대 `svnserve` · 실제 `svnserve`
- 대조 명령: `svn status -u --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.11초
  - stdout 끝: `?                    .claude\state | ?                    .git | !       *        2   . | Status against revision:      2`
- 킷 묶음: 3.06초 (함수별 {"detect": 0.16, "changes": 0.43, "wc_identity": 0.19, "svn_modified": 0.06, "request_ledger": 0.64, "save_solution": 0.15, "independent_verifier": 0.17, "sync_plugins": 0.25, "cli": 0.79})
- `detect`: kind=`git+svn` · tool_ok={"git": true, "svn": true} · caps={"git": "available", "svn": "available"}
- `changes`: known=True · complete=True · source=['git', 'svn'] · files=[".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"] · reasons=["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기"]
- `wc_identity(svn)`: {"type": "svn", "uuid": "f6025d81-e57e-ec4b-9c21-825dac5a3a0b", "revision": "2", "path": "^/", "complete": false}
- `svn_modified`: [".claude/commands/probe.md", "calc.py"]
- `request-ledger._change_list`: {"known": true, "complete": false, "kind": "git+svn", "reasons": ["svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기", "요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐"], "files": [".claude/commands/probe.md", "calc.py"]}
- `save_solution._session_evidence`: {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": ["관리 범위 모호(같은 깊이 git·svn) 파일 1개 근거 제외"], "kind": "git+svn"}
- `independent_verifier.changed_paths`: [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "calc.py"]
- `sync-plugins._uncommitted_paths`: [".claude/commands/probe.md"]
- CLI: kind=`git+svn` · changed rc=0 · stderr=`[git+svn] svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기`
- 해시: {"ledger": "7c173f1ddcece4a0", "orca_db": "cd1d3c039e129bb0", "calc.py": "7d0637977e9c43ea", "probe.md": "c490595b3eacb725", "svn_diff": "a26240920e3b9068", "git_head_status": "244310cb4409a323"}
- 재개:
  - update: `svn update --non-interactive --config-dir <TMP>\svncfg` → rc=0 · 0.29초 · stdout 끝 `Updating '.': | A    big.bin | Updated to revision 2.`
  - commit_1: `svn commit --non-interactive --config-dir <TMP>\svncfg -m after reconnect calc.py .claude/commands/probe.md` → rc=0 · 0.20초 · stdout 끝 `Sending        calc.py | Transmitting file data ..done | Committing transaction... | Committed revision 3.`
  - commit_2_same_request: `svn commit --non-interactive --config-dir <TMP>\svncfg -m after reconnect calc.py .claude/commands/probe.md` → rc=0 · 0.05초
  - 리비전: {"before": 2, "after_first_commit": 3, "after_repeat": 3} (1회 커밋 = +1 · 같은 커밋 재시도 = 변화 없음이어야 함)
  - 끊겼던 큰 파일이 원본과 같은가: True · update 뒤 로컬 변경 유지: True · 상태·원장 바이트 P1 과 같음: True
  - 커밋 뒤 `svn_modified`: [] · `changes`: {"kind": "git+svn", "known": true, "complete": true, "files": [".claude/commands/probe.md", ".claude/state/orca.db", ".claude/state/request-ledger.json", "big.bin", "calc.py"]}

## 정리

- 이 실행이 띄운 svnserve 6개 · 종료 뒤 살아 있는 것: [] · 남은 자식 프로세스: [] (None = psutil 없어 관측 불가)
- 임시 폴더 삭제됨: True (`tempfile.TemporaryDirectory`)
- 사용자 SVN 설정 폴더(이름·크기·수정 시각만 비교 · 내용 미열람) 실행 전후 동일: True

<!-- 아래는 손으로 쓴 해석·한계 — 재실행해도 보존 -->

## 기존 증거 재사용 (다시 돌리지 않음)

| 범위 | 기존 증거 | 이 문서가 더한 것 |
|---|---|---|
| Git 원격 loopback 장애 5종(거부·무응답·즉시 끊김·부분 응답·쓰레기 응답) × 호출 경로 2개 + 재접속 멱등 | `.claude/scripts/tests/test_r375_02e1_network_fault_matrix_20261214.py` · 출력 원문 `02e1_fault_matrix_raw_20261214.txt` (11 passed) | 없음 (재사용) |
| 4환경 소비자 28/28 · 전체 E2E · 중첩/분리/읽기 전용/동시 세션 | `a56dc4a2_vcs_consumer_matrix_20261217.md` | 없음 (재사용) |
| SVN 저장소를 못 찾을 때 로컬 상태 조회(저장소 폴더 이름 변경) | 9f625aba `test_changes_svn_offline_both_and_kit_copies` — 전송 장애 시험은 아님(R375.md 3198행 지적) | **실제 svn:// 연결의 단절·무응답·전송 중 끊김·재연결** (SVN 만 · Git+SVN 혼합) |

## 해석

- [확인] 킷의 SVN 소비자는 전부 로컬 조회(`svn --version`·`status`·`info`)다. 서버가 죽거나(P2) 응답이 없거나(P3) 전송이 끊겨도(P4) 종료 코드·변경 목록·`known/complete` 가 P1 과 같고, 묶음 전체가 2~3초에 끝났다. 서버에 닿는 호출이 없어서 «기다릴 것» 이 없다 (`vcs_capability.py` 머리말 «svn 은 로컬 조회만 · 네트워크 X» 와 일치).
- [확인] 장애는 실제로 걸렸다: 같은 시점의 대조 명령 `svn status -u` 는 P2 에서 rc=1(E170013·E730061), P3 에서 12초 무응답(이 실행이 띄운 자식만 종료), P4 의 `svn update` 는 1,048,783바이트 뒤 rc=1(E730054).
- [확인] 단절을 «정상 동기화» 로 보고하는 문구는 없다. `request-ledger._change_list` 는 네트워크 상태와 무관하게 항상 `complete=false` + «요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐» 을 붙인다. `detect` 의 원격 축은 항상 `remote_write=unknown`(미관측)이다.
- [확인] 로컬 변경 2개(`calc.py`·`.claude/commands/probe.md`), 원장·상태 DB 바이트, `svn diff`, (혼합) git HEAD+status 는 P1~P5 내내 같았다.
- [확인] 재연결(같은 포트 재기동) 뒤 `svn update` 가 끊겼던 6MB 파일을 원본과 같은 해시로 받았고, 로컬 변경은 그대로였다. 커밋 1회 = r2→r3, 같은 커밋 재시도 = r3 그대로(중복 0), 커밋 뒤 `svn_modified` = `[]`. `svn cleanup` 은 필요 없었다.
- 혼합 환경: 커밋 뒤에도 `changes` 에 두 파일이 남는 것은 git 쪽에서 아직 미커밋이기 때문이다(합집합 계약).

## 발견 (생산 코드는 고치지 않음 · 보고만)

### F1 · 끊긴 update 뒤 «미완성 작업본» 을 킷이 구분하지 않는다 [확인]

- 재현: 이 스크립트의 P4. `svn update` 가 전송 중 끊기면 작업본 루트가 `svn status` 에서 `!       .`, XML 로 `<wc-status item="incomplete" revision="2">` 가 된다(받을 파일 `big.bin` 은 없음).
- 그때 킷의 보고: `vcs_capability.changes` = `known=True · complete=True`(사유 없음), `wc_identity` = `revision "2"`, `save_solution._session_evidence` = «svn 작업본 r2 …» · CLI `changed` 종료 코드 0.
- 원인 위치: `.claude/scripts/lib/vcs_capability.py` `_svn_changes` — 인정 상태 목록에 `incomplete` 가 없고, 루트(`rel == "."`)는 건너뛴다. `wc_identity` 는 `svn info --show-item revision` 값을 그대로 쓴다.
- 영향: 로컬 변경 목록 자체는 맞다(두 파일 유지). 틀릴 수 있는 것은 «이 작업본은 r2 다» 라는 버전 증거 — 실제로는 r2 내용을 다 받지 못한 상태다. 다음 `svn update` 가 성공하면 사라진다.
- 심각도 판단은 [추정]: 낮음~중간(증거 표기의 정확성 문제 · 데이터 손실 없음).

### F2 · SVN 에서 `.claude` 가 버전 관리되고 `.claude/state` 만 미등록이면 실행 기록 파일이 변경 목록에 들어온다 [확인 · 네트워크와 무관]

- 재현: P1 부터 전 단계. `changes().files` 와 `independent_verifier.changed_paths` 에 `.claude/state/orca.db`·`.claude/state/request-ledger.json` 이 들어 있다.
- 원인 위치 [추정 · 코드 읽기]: `_expand` 의 `RUNTIME_DIRS` 거르기는 걷는 도중 만난 **하위 폴더**에만 적용된다. `svn status` 가 `.claude/state` 자체를 미등록 항목으로 주면 그 폴더는 그대로 펼쳐진다. `request-ledger._change_list` 는 자체 필터(`.claude/state/`·`.claude/logs/`)가 있어 빠진다.
- 의도된 계약인지(«실행 기록 = 사용자 변경 아님» 주석과 다름)는 [미확인] — 판단 필요.

### 참고 · 킷 밖 사실

- [확인] `svn://` 클라이언트는 무응답 서버에 자체 시간 제한이 없다(P3 대조 명령 12초 뒤에도 대기 → 이 실행이 종료). 킷은 서버에 닿는 svn 을 부르지 않으므로 킷 결함은 아니지만, 사용자가 치는 `svn commit`·`update` 는 무응답 서버에서 끝나지 않을 수 있다.

## 한계 · 하지 않은 것

- **실제 네트워크 시험은 하지 않았다 (사용자 보류).** 실제 NIC·방화벽·VPN·DNS·외부 SVN 서버·운영 저장소·운영 원장은 건드리지 않았다. «네트워크시험» 기준은 이 문서로 충족되지 않는다.
- loopback 만: 패킷 손실·지연·MTU·프록시·TLS 는 재현하지 않았다 → UNKNOWN.
- 접속 방식은 `svn://`(svnserve) 1종. `http(s)://`(Apache·serf)·`svn+ssh://` 는 미실시 → UNKNOWN. 인증이 걸린 서버(자격 증명 캐시·만료)도 미실시.
- 전송 중 끊김은 «받는 쪽(update)» 1종. 커밋 전송 중 끊김(서버에 트랜잭션만 남는 경우)은 미실시 → UNKNOWN.
- `svn commit` 명령에 반응하는 훅(`hooks/tool/pre_commit_full_check.py` 의 SVN 분기)과 `hooks/prompt/inject_compact_reminder.py` 는 이번 묶음에서 직접 실행하지 않았다(둘 다 `svn_modified` 만 쓰며 그 함수는 확인함) → 훅 자체는 UNKNOWN.
- 킷 내부의 svn 호출에는 `--config-dir` 인자가 없어 사용자 기본 설정 폴더를 읽는다. 실행 전후 그 폴더의 이름·크기·수정 시각이 같음만 확인했다(내용은 열지 않음).
- 다른 PC·다른 OS·다른 SVN 버전은 미실시. 실행 횟수: 같은 결과 3회(판정 기준·오류문 인코딩 보정 사이 · 아래).
- 실행 이력: 1회차는 P5 를 FAIL 로 냈다 — 원인은 이 스크립트의 판정 기준(갱신으로 바뀌는 작업본 리비전 r0→r2 까지 «P1 과 같아야 함» 으로 비교)이었고, 리비전을 따로 표에 적고 비교에서 빼도록 고쳤다(킷 동작은 1~3회차 동일). 2회차는 svn 오류문이 깨져 보여(ANSI 코드페이지) 디코드를 고쳤다.
