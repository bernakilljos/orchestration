#!/usr/bin/env python
"""
standing-requirements.py — Persistent Requirement Registry (SoT).

근거: 2026-10-16 사용자 지적 "저장 ≠ 재주입" — conversation 저장만으로는 다음 세션 반영 X.

구조:
- 지속 요구사항 (STANDING_REQUIREMENT): 앞으로 매 세션 자동 적용 (statusline 라인·디자인 규칙 등)
- 일회성 (CURRENT_TASK): 이번 요청만 (Request Ledger 로 관리)

CLI:
  python standing-requirements.py add <id> <type> <rule>   # 등록
  python standing-requirements.py list [--active]           # 조회
  python standing-requirements.py replay                    # SessionStart 용 systemMessage (JSON)
  python standing-requirements.py gate                      # Stop hook — ACTIVE 반영 여부 체크
  python standing-requirements.py resolve <id>              # ACTIVE → RESOLVED
  python standing-requirements.py disable <id>              # 임시 비활성

저장:
  .claude/state/standing-requirements.json
  {
    "UX-STATUS-007": {
      "type": "STANDING_REQUIREMENT",
      "status": "ACTIVE",
      "source": "USER_EXPLICIT",
      "rule": "품질추세 라인을 statusline 에 유지",
      "verify_pattern": "품질추세",
      "verify_target": ".claude/scripts/statusline_context.py",
      "created_at": "...",
      "last_verified_at": "..."
    }
  }
"""
from __future__ import annotations
import argparse
import json
import os
import sys
import time
try:  # 한글 콘솔(cp949) 에서 비 cp949 문자 출력 시 UnicodeEncodeError 로 죽던 것 — 출력을 UTF-8 로 고정 (2026-11-18 R277)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STORE = ROOT / ".claude" / "state" / "standing-requirements.json"


# 2026-11-09: 확정 개발 기준의 정본 = git 추적 파일 (이 스크립트 옆) — .claude/state 는 git·전파에서 빠져
#   다른 노트북·새 설치 프로젝트에 기준이 하나도 안 따라갔다. 기준은 로컬 기록에 없을 때 여기서 채운다
#   (로컬 status 변경은 유지 · 승인·예산 DB(orca.db)와 분리).
SEED = Path(__file__).resolve().parent / "standing-requirements.seed.json"


_UNREAD = False     # 등록부가 있는데 못 읽음 — 이때 저장하면 사용자가 등록·해제한 기준이 사라진다 (2027-01-01 재현)


def _read_store() -> dict:
    """등록부 원문. 다른 세션이 바꿔 쓰는 순간의 읽기 실패는 잠깐 뒤 다시 읽고, 끝내 못 읽으면 저장을 막는다."""
    global _UNREAD
    _UNREAD = False
    for i in range(5):
        try:
            d = json.loads(STORE.read_text(encoding="utf-8-sig"))     # BOM 을 붙여 저장한 파일도 읽는다
            if isinstance(d, dict) and all(isinstance(r, dict) for r in d.values()):
                return d
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            pass
        if i < 4:
            time.sleep(0.03)
    _UNREAD = True
    return {}


def _unread() -> bool:
    """등록부를 못 읽었으면 알리고 True — 기본 기준만 보고 «없음»·«전체 N건» 으로 답하지 않는다 (2027-01-02 재현)."""
    if _UNREAD:
        print(f"[req] {STORE.name} 을 읽지 못했습니다 — 파일 내용을 확인하세요", file=sys.stderr)
    return _UNREAD


def _rule(r: dict) -> str:
    return str(r.get("rule") or "(기준 글 없음)")     # 한 항목의 빈 칸 때문에 나머지 기준까지 빠지지 않게


def _load() -> dict:
    data = _read_store()
    try:
        seed = json.loads(SEED.read_text(encoding="utf-8")) if SEED.exists() else {}
    except Exception:
        seed = {}
    for rid, r in (seed.get("requirements") or {}).items():
        cur = data.get(rid)
        if cur is None or str(cur.get("version", "")) < str(r.get("version", "")):
            merged = dict(r)
            if cur is not None and cur.get("status") in ("RESOLVED", "DISABLED"):
                merged["status"] = cur["status"]    # 로컬에서 끈 기준은 유지 (새 버전이어도 임의 재활성 X)
            merged.setdefault("status", "ACTIVE")
            merged["source"] = "KIT_SEED v%s" % seed.get("version", "?")
            data[rid] = merged
    return data


LOCK_WAIT_S = 3.0


@contextmanager
def _locked(path: Path):
    """읽기부터 저장까지 한 프로세스만 (정본 lib/proc_lock · 주인이 죽으면 OS 가 해제) — 잠금 없이 쓰면 그사이 다른 세션이 쓴 기록이 사라진다
    (2027-01-02 재현: 동시 add 6건이 모두 성공으로 끝나고 1~4건만 남음). 기다려도 못 잡으면 False · 정본이 없는 단독 사본은 종전대로 잠금 없이."""
    name = "_kit_proc_lock"
    pl = sys.modules.get(name)
    if pl is None:
        import importlib.util
        try:
            spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "lib" / "proc_lock.py")
            pl = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(pl)
            sys.modules[name] = pl
        except Exception:  # noqa: BLE001
            pl = None
    if pl is None:
        yield True
        return
    end = time.monotonic() + LOCK_WAIT_S
    while (fd := pl.try_lock(path.with_name(path.name + ".lock"))) is None and time.monotonic() < end:
        time.sleep(0.02)
    try:
        yield fd is not None
    finally:
        pl.release(fd)


def _busy() -> int:
    print(f"[req] 저장 안 함 — 다른 세션이 {STORE.name} 을 쓰는 중입니다. 잠시 뒤 다시 실행하세요", file=sys.stderr)
    return 1


def _replace(path: Path, text: str) -> "Exception | None":
    """임시 파일에 쓴 뒤 바꿔 끼운다 (읽는 쪽이 반쪽 파일을 보지 않게). 실패하면 그 오류."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    err = None
    try:
        tmp.write_text(text, encoding="utf-8")
        for _ in range(5):
            try:
                os.replace(tmp, path)
                return None
            except PermissionError as e:    # Windows: 다른 세션이 읽는 중
                err = e
                time.sleep(0.03)
    except (OSError, ValueError) as e:
        err = e
    try:
        tmp.unlink()
    except OSError:
        pass
    return err


def _save(data: dict) -> bool:
    """등록부 저장 (_locked 안에서 부른다). 저장하지 못하면 False."""
    if _UNREAD:
        print(f"[req] 저장 안 함 — {STORE.name} 을 읽지 못했습니다 (기존 기준 보호 · 파일 내용을 확인하세요)", file=sys.stderr)
        return False
    err = _replace(STORE, json.dumps(data, ensure_ascii=False, indent=2))
    if err is None:
        return True
    print(f"[req] 저장 실패 — {STORE.name}: {type(err).__name__}", file=sys.stderr)
    return False


def cmd_add(rid: str, rtype: str, rule: str, verify_pattern: str = "", verify_target: str = "") -> int:
    with _locked(STORE) as ok:
        if not ok:
            return _busy()
        data = _load()
        data[rid] = {
            "type": rtype,
            "status": "ACTIVE",
            "source": "USER_EXPLICIT",
            "rule": rule,
            "verify_pattern": verify_pattern,
            "verify_target": verify_target,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "last_verified_at": None,
        }
        if not _save(data):
            return 1
    print(f"[req] + {rid} [{rtype}] ACTIVE: {rule[:80]}")
    return 0


def cmd_list(active_only: bool = False) -> int:
    data = _load()
    if _unread():
        return 1
    if not data:
        print("[req] empty")
        return 0
    for rid, r in data.items():
        if active_only and r.get("status") != "ACTIVE":
            continue
        print(f"  [{r.get('status', '?')}] {rid} ({r.get('type', '?')}): {_rule(r)[:100]}")
    return 0


def _settings_chain() -> list:
    """R375 합의 18: 설정 파일 우선순위 사슬 (높은 것부터) — 관리형(managed) > 프로젝트 local > 프로젝트 > 사용자.
    관리형 경로는 하드코딩 X: 환경 변수 ORCH_MANAGED_SETTINGS 가 있으면 그것 · Windows = %ProgramFiles%\\ClaudeCode ·
    macOS = /Library/Application Support/ClaudeCode · 그 밖 = /etc/claude-code (공식 문서 Settings files · managed-settings.json)."""
    env = os.environ.get("ORCH_MANAGED_SETTINGS", "").strip()
    if env:
        managed = Path(env)
    elif os.name == "nt":
        managed = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ClaudeCode" / "managed-settings.json"
    elif sys.platform == "darwin":
        managed = Path("/Library/Application Support/ClaudeCode/managed-settings.json")
    else:
        managed = Path("/etc/claude-code/managed-settings.json")
    # f9a2bb9b 실제 CLI 2.1.341 대조(12-10): 사용자 설정은 CLAUDE_CONFIG_DIR 이 있으면 그 폴더에서 읽음 (종전: 항상 ~/.claude → 계정 폴더를 나눠 쓰면 오판)
    #   lib/claude_env.config_dir 과 같은 규칙 — 이 게이트는 파일 하나만 있어도 돌아야 해서 직접 계산 (import 실패가 «통과» 로 끝나던 것 회귀 시험이 잡음)
    user = Path(os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or Path.home() / ".claude")
    return [("managed", managed), ("project-local", ROOT / ".claude" / "settings.local.json"),
            ("project", ROOT / ".claude" / "settings.json"), ("user", user / "settings.json")]


def resolve_setting(key: str) -> dict:
    """설정 하나의 실제 적용 값과 출처·근거 사슬 — {'value','source','scope','chain':[{scope,file,status}],'errors':[...]}.
    status = missing(파일 없음) · invalid(읽기/JSON 실패 · 객체 아님) · absent(키 없음) · set(값 있음).
    상위 파일이 손상(invalid)이면 그 아래 값을 쓰더라도 errors 에 남긴다 — 실제 Claude Code 가 손상 파일을 어떻게 다루는지와 다를 수 있어
    «하위 값 = 실제 적용» 으로 단정하지 않게 (종전: 손상 파일을 조용히 건너뜀)."""
    out = {"key": key, "value": None, "source": None, "scope": None, "chain": [], "errors": [],
           # f9a2bb9b 잔여 (12-13): 파일 사슬 밖 출처·병합 규칙은 판정에 넣지 않음을 결과에 명시 (조용히 «실제 적용» 으로 단정 X)
           "unsupported": ["CLI 인자(--settings·--permission-mode 등)", "환경 변수 덮어쓰기", "관리형 정책의 파일 밖 출처(MDM·레지스트리)",
                           "키별 병합 규칙(배열·객체 합치기 — 이 함수는 최상위 우선 1개 값만)"]}
    for scope, p in _settings_chain():
        ent = {"scope": scope, "file": str(p)}
        try:
            p.stat()
            present = True
        except FileNotFoundError:
            present = False
        except OSError as e:                           # 6468f2a4: 접근 거부 등 = «없음» 과 구분 (위에 있으면 하위 값 확정 불가)
            ent["status"] = "invalid"
            out["errors"].append(f"{scope} 설정 접근 실패({type(e).__name__})")
            out["chain"].append(ent)
            continue
        if not present:
            ent["status"] = "missing"
        else:
            try:
                d = json.loads(p.read_text(encoding="utf-8-sig"))
                if not isinstance(d, dict):
                    raise ValueError("객체 아님")
            except UnicodeDecodeError as e:  # R375: strict UTF-8 — 손상·잘못된 인코딩 명시
                ent["status"] = "invalid"
                out["errors"].append(f"{scope} 설정 파일 인코딩 오류({type(e).__name__}) — 그 아래 값은 실제 적용과 다를 수 있음")
                out["chain"].append(ent)
                continue
            except Exception as e:  # noqa: BLE001
                ent["status"] = "invalid"
                out["errors"].append(f"{scope} 설정 손상({type(e).__name__}) — 그 아래 값은 실제 적용과 다를 수 있음")
                out["chain"].append(ent)
                continue
            if key in d and out["source"] is None:
                ent["status"] = "set"
                out.update({"value": d[key], "source": str(p), "scope": scope})
            else:
                ent["status"] = "set(가려짐)" if key in d else "absent"
        out["chain"].append(ent)
    return out


_SECRET_KEY = __import__("re").compile(r"(?i)(token|secret|password|passwd|api[_-]?key|credential|auth|env)")


def _redact():
    lib = str(Path(__file__).resolve().parent / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import redact
    return redact


def mask_setting(key: str, value, _depth: int = 0):
    """6468f2a4·f4f848dc: effective CLI 출력 경계 가림 — 출력용 사본만 바꾸고 실제 설정은 건드리지 않음.
    ① 모든 문자열에 공통 정본 lib/redact.mask (토큰·Bearer/Basic 헤더·URL 자격증명·password= 등) ② 비밀 의심 key(대소문자·-/_ 변형 ·
    상위 key 상속)의 문자열 값 전체 가림 ③ dict/list 재귀 · 깊이 8 초과 = 알 수 없는 구조 → «[출력 보류]»."""
    red = _redact()
    if _depth > 8:
        return "[출력 보류: 구조 깊음]"

    def _secret_key(k) -> bool:
        return bool(_SECRET_KEY.search(str(k).replace("-", "_")))
    if isinstance(value, dict):
        return {k: (("***" if v else v) if isinstance(v, str) and (_secret_key(k) or _secret_key(key))
                    else mask_setting(k if not _secret_key(key) else key, v, _depth + 1)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_setting(key, x, _depth + 1) for x in value]
    if isinstance(value, str):
        if _secret_key(key):
            return "***" if value else value
        return red.mask(value)
    return value


def _effective_setting(key: str):
    """§84 실제 적용 값 (값, 파일) · 없거나 확정할 수 없으면 (None, None) — 정본 resolve_setting (관리형 포함 우선순위)."""
    r = resolve_setting(key)
    return (None, None) if _uncertain(r) else (r["value"], r["source"])      # f9a2bb9b: 손상을 버리고 아래 값을 «실제 적용» 으로 주던 것


def _uncertain(res: dict) -> bool:
    """출처보다 위 설정이 손상·접근 불가 = 아래 값이 실제 적용값인지 확정할 수 없음 (모든 소비자 공용)."""
    src_i = next((i for i, e in enumerate(res["chain"]) if e["status"] == "set"), len(res["chain"]))
    return any(e["status"] == "invalid" for e in res["chain"][:src_i])


def _effective_setting_ok(r: dict) -> str:
    if not isinstance(r.get("setting_key", ""), str):
        return "UNKNOWN"                               # 설정 파일이 없는 PC 에서도 같은 판정 (있으면 오류, 없으면 FAIL 로 갈렸다)
    res = resolve_setting(r.get("setting_key", ""))
    if _uncertain(res):
        return "UNKNOWN"                               # 합의 18: 출처보다 위 설정 손상 = 실제 적용값 확정 불가 (PASS 로 세지 않음)
    want = str(r.get("expect", ""))
    return "PASS" if res["value"] is not None and str(res["value"]).strip().lower() == want.strip().lower() else "FAIL"


def _verdict(r: dict) -> str:
    """한 기준의 검사 값이 틀려도(손으로 고친 등록부) 그 기준만 UNKNOWN — 나머지 기준의 검사는 멈추지 않는다."""
    try:
        return _verify(r)
    except Exception:  # noqa: BLE001
        return "UNKNOWN"


def _verify(r: dict) -> "str":
    """verify_pattern 이 verify_target 안에 존재하는지.

    P0a-C: 2026-10-28 CRITICAL #3 fix.
    기존 verify_pattern 없으면 True 자동 반환 — gate 무력화 결함.
    이제 3-state 반환: 'PASS' / 'FAIL' / 'UNKNOWN'.
    UNKNOWN 은 gate 에서 PASS 로 간주 X · 수동 검증 요구 flag 로 처리.

    R375 f9a2bb9b (12-14): strict UTF-8 디코딩. errors="ignore" 로 손상 바이트 조용히 삭제 금지 →
    UnicodeDecodeError 는 UNKNOWN (파일 손상·잘못된 인코딩 = 판정 불가).
    """
    if r.get("judge") == "human":
        return "HUMAN"
    if r.get("verify_kind") == "effective_setting":
        return _effective_setting_ok(r)    # 사람·독립 검토가 판단하는 기준 (2026-11-09) — 자동 PASS 로 세지 않고 차단 사유로도 쓰지 않는다
    tgt = r.get("verify_target", "")
    pat = r.get("verify_pattern", "")
    if not tgt or not pat:
        return "UNKNOWN"  # 검증 패턴 미제공 — 자동 True X · gate 가 수동 확인 요구
    p = ROOT / tgt
    # f9a2bb9b 잔여 (12-13): Path.exists() 는 접근 거부도 False → «없음(FAIL)» 과 «확인 불가(UNKNOWN)» 를 섞었다 · 읽기 실패도 FAIL 로 셌다
    try:
        p.stat()
    except FileNotFoundError:
        return "FAIL"                                  # 실제로 없음
    except OSError:
        return "UNKNOWN"                               # 접근 거부·잠금 등 = 판정 불가 (PASS·FAIL 아님)
    try:
        return "PASS" if pat in p.read_text(encoding="utf-8-sig") else "FAIL"
    except UnicodeDecodeError:
        return "UNKNOWN"                               # 파일 손상·잘못된 인코딩 = 판정 불가
    except OSError:
        return "UNKNOWN"


def cmd_replay() -> int:
    """SessionStart hook 용. ACTIVE requirements 를 systemMessage JSON 으로 출력."""
    data = _load()
    active = [(rid, r) for rid, r in data.items() if r.get("status") == "ACTIVE"]
    if not active and not _UNREAD:
        return 0
    lines = ["# ACTIVE Standing Requirements (매 세션 재주입 · 작업 전 대조)"]
    lines.append("")
    if _UNREAD:     # 훅이 오류 출력을 버리므로 주입 글에 적는다
        lines.append(f"- **주의**: {STORE.name} 을 읽지 못했습니다 — 사용자 기준이 빠져 있습니다 (아래는 기본 기준만 · 파일 내용을 확인하세요)")
    for rid, r in active:
        tag = " · ".join(str(x) for x in (r.get("grade"), f"v{r['version']}" if r.get("version") else "",
                                     r.get("confirmed"), "사람 판단" if r.get("judge") == "human" else "") if x)
        lines.append(f"- **{rid}** ({r.get('type', '?')}{' · ' + tag if tag else ''}): {_rule(r)}")
    lines.append("")
    lines.append("**금지**: 이 중 하나라도 생략한 채 작업 완료 보고 X. Stop gate 가 재검사.")
    msg = "\n".join(lines)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": msg,
        }
    }, ensure_ascii=False))
    return 0


def _stop_hook_active() -> bool:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return False
        raw = sys.stdin.read()
        return bool(json.loads(raw).get("stop_hook_active")) if raw.strip() else False
    except Exception:
        return False


def cmd_gate() -> int:
    """Stop hook 용. ACTIVE requirements 중 verify FAIL 있으면 exit 2."""
    data = _load()
    if _UNREAD:     # 사용자 기준을 하나도 못 봤다 = 통과가 아님 (반복 Stop 만 통과 · 입력 없이 부른 점검은 실패)
        print(f"[standing-req] {STORE} 을 읽지 못해 기준을 검사하지 못했습니다 — 파일 내용을 확인하세요", file=sys.stderr)
        return 0 if _stop_hook_active() else 2
    active = [(rid, r) for rid, r in data.items() if r.get("status") == "ACTIVE"]
    if not active:
        return 0
    failed = []
    unknown = []
    passed = {}
    for rid, r in active:
        result = _verdict(r)
        if result == "PASS":
            passed[rid] = datetime.now().isoformat(timespec="seconds")
        elif result == "FAIL":
            failed.append((rid, r))
        elif result == "HUMAN":
            continue
        else:  # UNKNOWN — verify_pattern 미제공 (P0a-C fix: 자동 True X)
            unknown.append((rid, r))
    # 검사하는 동안 다른 세션이 등록·해제한 기준을 앞서 읽은 내용으로 덮지 않게, 저장 직전에 다시 읽어 확인 시각만 더한다 (2027-01-02 재현)
    with _locked(STORE) as ok:
        if ok:      # 못 잡으면 확인 시각만 이번에 남기지 않는다 (판정은 그대로)
            fresh = _load()
            for rid, at in passed.items():
                if rid in fresh:
                    fresh[rid]["last_verified_at"] = at
            _save(fresh)
    if not failed and not unknown:
        return 0
    msg = f"[standing-req] {len(active)-len(failed)-len(unknown)}/{len(active)} 유지"
    if failed:
        msg += f" · 누락 {len(failed)}건"
    if unknown:
        msg += f" · 미검증 {len(unknown)}건 (verify_pattern 미제공 · 수동 확인 요구)"
    msg += ":\n"
    for rid, r in failed[:5]:
        msg += f"  ✗ {rid}: {_rule(r)[:80]}\n"
    for rid, r in unknown[:3]:
        msg += f"  ⏳ {rid} (UNKNOWN · verify_pattern 추가 필요): {_rule(r)[:70]}\n"
    # 2026-11-05 재진입: 공식 문서 — stop_hook_active 를 확인해 풀리지 않는 조건으로 계속 막지 말 것.
    # 한 번은 막아 알리고, 이어서 또 멈출 때는 미해결인 채 종료를 허용한다 (요구사항 상태는 그대로).
    if _stop_hook_active():
        print(msg + "→ 이미 한 번 차단함 · 미해결 유지 · 이번 Stop 허용", file=sys.stderr)
        return 0
    msg += "→ ACTIVE standing requirement 복원 후 완료 (Stop 차단)"
    print(msg, file=sys.stderr)
    # FAIL 이 있거나 UNKNOWN 이 있어도 exit 2 (fail-closed)
    return 2


def _set_status(rid: str, status: str, **extra) -> int:
    with _locked(STORE) as ok:
        if not ok:
            return _busy()
        data = _load()
        if _unread():
            return 1
        if rid not in data:
            print(f"[req] {rid} not found", file=sys.stderr)
            return 2
        data[rid].update(status=status, **extra)
        return 0 if _save(data) else 1


def cmd_resolve(rid: str) -> int:
    rc = _set_status(rid, "RESOLVED", resolved_at=datetime.now().isoformat(timespec="seconds"))
    if rc == 0:
        print(f"[req] ✓ {rid} RESOLVED")
    return rc


def cmd_disable(rid: str) -> int:
    rc = _set_status(rid, "DISABLED")
    if rc == 0:
        print(f"[req] - {rid} DISABLED")
    return rc


def cmd_stats() -> dict:
    """§81 (2026-11-11): 종전엔 `not _verify(r)` 로 실패를 셌는데 _verify 는 'PASS'/'FAIL'/'UNKNOWN'/'HUMAN'
    문자열을 돌려줘 늘 참 → failed 0 · ok == active (항상 만점). 결과별로 따로 센다.
    ok = 자동 검증 PASS 만 · human = 사람 판단 기준(자동 PASS 아님) · unknown = 검증 패턴 없음."""
    data = _load()
    total = len(data)
    res = [_verdict(r) for r in data.values() if r.get("status") == "ACTIVE"]
    return {"total": total, "active": len(res), "ok": res.count("PASS"), "failed": res.count("FAIL"),
            "unknown": res.count("UNKNOWN"), "human": res.count("HUMAN")}


LANG_LOG = ROOT / ".claude" / "logs" / "language-violations.log"
LANG_MIN_LETTERS = 60      # 짧은 한 줄(명령·경로만 있는 답)은 판정하지 않는다
LANG_MIN_HANGUL = 0.30     # 글자(한글+영문) 중 한글 비율이 이보다 낮으면 영어 보고로 본다


_LANG_RAW_LINE = __import__("re").compile(   # 사람이 쓴 문장이 아니라 도구 원문으로 보이는 줄
    r"^\s*(?:>|\||E\s{2,}|Traceback|File \"|\$ |PS |[-+]{3}|@@|=+ |\[[A-Za-z-]+\])|[A-Za-z]+(?:Error|Exception)\b|==|->|=>")


def _hangul_ratio(text: str) -> "tuple[float, int]":
    import re as _re
    body = _re.sub(r"```.*?```", " ", text or "", flags=_re.S)          # 코드 블록 제외
    body = _re.sub(r"`[^`]*`", " ", body)                              # 인라인 식별자 제외
    body = _re.sub(r"(https?://|[A-Za-z]:\\|/)[^\s]*", " ", body)      # URL·경로 제외
    # R322 (실측 오탐 3종): 한국어 보고 안에 백틱 없이 붙인 오류 원문 줄 · > 인용 출력 · 영문 시험명 표가 섞이면 27%·16%·22% 로 차단됐다.
    #   식별자(밑줄·숫자 섞인 낱말)는 늘 제외 · 한글 없는 원문 줄(인용·표·오류·diff·프롬프트)은 «한국어 본문(8자+)이 있을 때만» 제외 → 순수 영어 보고는 그대로 차단
    body = _re.sub(r"\b[A-Za-z]*(?:_|\d)[\w.-]*\b", " ", body)
    if len(_re.findall(r"[가-힣]", body)) >= 8:
        body = "\n".join(ln for ln in body.splitlines()
                         if _re.search(r"[가-힣]", ln) or not _LANG_RAW_LINE.search(ln))
    ko = len(_re.findall(r"[\uac00-\ud7a3]", body))
    en = len(_re.findall(r"[A-Za-z]", body))
    n = ko + en
    return ((ko / n) if n else 1.0), n


def _turn_assistant_texts(transcript: str, include_narration: bool = False) -> list:
    """이번 턴(마지막 사람 입력·Stop 지적 이후) 메인 스레드 보고 [{uuid, text}] (시간순) — 서브에이전트 제외.
    2026-12-14 오탐 수정: 실제 기록은 한 응답(message.id)의 text 와 tool_use 를 **서로 다른 줄**로 남긴다 →
    같은 message.id 에 tool_use 가 있으면 그 앞 text 는 도구 실행 전 중간 서술로 보고 제외 (tool_use 뒤 text 만 남김) ·
    tool_use 없는 응답(최종 보고)은 그대로 검사 · message.id 없는 줄은 종전처럼 줄 단위."""
    try:
        p = Path(transcript)
        with open(p, "rb") as f:
            f.seek(max(0, p.stat().st_size - 1048576))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        return []
    rev = []                                           # 이번 턴 assistant 줄 (역순으로 모음)
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except Exception:
            continue
        if e.get("isSidechain"):
            continue
        parts = (e.get("message") or {}).get("content")
        if e.get("type") == "user":
            if isinstance(parts, str) or any(isinstance(c, dict) and c.get("type") == "text" for c in (parts or [])):
                break                                  # 사람 입력 또는 Stop 훅 지적 = 이번 턴 시작
            continue                                   # tool_result 는 건너뜀
        if e.get("type") == "assistant":
            rev.append(e)
    groups, order = {}, []                             # 시간순 · 같은 message.id 묶음
    for n, e in enumerate(reversed(rev)):
        key = ((e.get("message") or {}).get("id")
               or ("uuid:" + str(e["uuid"]) if e.get("uuid") else "line:" + str(n)))  # 식별자 없는 줄은 줄 단위
        if key not in groups:
            groups[key] = {"uuid": e.get("uuid"), "blocks": []}
            order.append(key)
        groups[key]["blocks"] += [c for c in ((e.get("message") or {}).get("content") or []) if isinstance(c, dict)]
    out = []
    for key in order:
        blocks = groups[key]["blocks"]
        last_tool = max((i for i, c in enumerate(blocks) if c.get("type") == "tool_use"), default=-1)
        # 12-15: 도구 실행 전 서술도 사용자 화면에 그대로 보인다 → 턴 중간 교정(drift 훅)은 include_narration=True 로 전부 검사
        #        (25cfdba3 이후 중간 서술 영어가 검사 밖이 되어 12-15 세션 중간 문장 175건 중 108건 영어 · 교정 주입 3회)
        txt = "\n".join(c.get("text", "") for i, c in enumerate(blocks)
                         if c.get("type") == "text" and (include_narration or i > last_tool))
        if txt.strip():
            out.append({"uuid": groups[key]["uuid"], "text": txt})
    return out


LANG_STATE = ROOT / ".claude" / "state" / "lang-check.json"


def _lang_trace(status: str, error: str = "", evidence: str = "", detail=None) -> str:
    """§82 위반·정정 기록 = 기존 요청 추적(trace) · 현재 요청이 없으면 옛 로그 파일에 덧붙임 (지우지 않음)."""
    try:
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("_lang_trace_mod", str(Path(__file__).resolve().parent / "lib" / "trace.py"))
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        where = _m.emit("policy", step="STD-KOREAN-001", status=status, error=error or None,
                        evidence=evidence or None, detail=detail)
        if where != "none":
            return where
    except Exception:
        pass
    try:
        LANG_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LANG_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), "rule": "STD-KOREAN-001",
                                "status": status, "error": error, "evidence": evidence, "detail": detail},
                               ensure_ascii=False) + "\n")
        return "log"
    except Exception:
        return "none"


def _lang_state() -> "dict | None":
    """세션별 검사 기록. 없거나 깨졌으면 {} · 다른 세션이 바꾸는 순간이라 끝내 못 읽으면 None."""
    for _ in range(5):
        try:
            d = json.loads(LANG_STATE.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}
        except OSError:
            time.sleep(0.03)
    return None


def cmd_lang_check() -> int:
    """§81·§82 Stop 훅: 사용자에게 보인 보고 중 «아직 검사하지 않은 것»(증분)만 검사.
    영어가 있으면 1회 차단(한국어로 다시 보고) · stop_hook_active 면 기록만 · 이미 검사한 보고는 다시 세지 않음 ·
    차단 뒤 새 보고가 한국어면 «정정됨» 기록. 기록 = 요청 추적(trace) · 위반 이력은 지우지 않는다."""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}
    sid = str(payload.get("session_id") or "nosession")
    mine = (_lang_state() or {}).get(sid) or {}
    items = _turn_assistant_texts(payload.get("transcript_path") or "")
    seen = mine.get("last_uuid")
    if seen:
        pos = next((k for k, it in enumerate(items) if it.get("uuid") == seen), None)
        if pos is not None:
            items = items[pos + 1:]                    # 이미 검사한 보고는 건너뜀 (증분)
    if not items and payload.get("last_assistant_message") and not payload.get("transcript_path"):
        items = [{"uuid": None, "text": payload["last_assistant_message"]}]
    bad = []
    for it in items:
        ratio, n = _hangul_ratio(it["text"])
        if n >= LANG_MIN_LETTERS and ratio < LANG_MIN_HANGUL:
            bad.append((it, ratio, n))
    was_pending = bool(mine.get("pending"))
    if items and items[-1].get("uuid"):
        mine["last_uuid"] = items[-1]["uuid"]
    if items:                                          # 새 보고가 없으면 미정정 상태를 그대로 둔다
        mine["pending"] = bool(bad)
    mine["checked_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        with _locked(LANG_STATE) as ok:                # 저장 직전에 다시 읽어 내 세션 칸만 바꾼다 (다른 세션 기록 보존)
            state = _lang_state() if ok else None
            if state is not None:
                state[sid] = mine
                _replace(LANG_STATE, json.dumps(state, ensure_ascii=False))
    except Exception:
        pass
    if not bad:
        if was_pending and items:
            _lang_trace("success", evidence=f"차단 뒤 보고 {len(items)}건 한국어로 정정됨")
        return 0
    it, ratio, n = bad[-1]
    _lang_trace("fail", error=f"영어 보고 {len(bad)}건 (마지막 한글 비율 {ratio:.0%})",
                detail={"session": sid, "letters": n, "head": it["text"].strip()[:120],
                        "blocked": not payload.get("stop_hook_active") or bool(it.get("uuid"))})
    # 12-15 실측 (🔒 동결 절 · 범위 확대만): 원장 게이트가 반복 차단하는 구간(stop_hook_active)에서 Stop 피드백에 답한 영어 보고가
    #   «기록만» 으로 빠져나갔다 (오후 영어 답 다수 · 18:16 «Undelivered docs are complete…» 재현: active=False rc2 · active=True rc0).
    #   대화 기록 uuid 로 «같은 보고 재차단 X» 가 보장되는 보고는 반복 Stop 에서도 1회 차단 · uuid 없는 마지막 메시지만 있을 때는
    #   종전대로 기록만 (같은 글을 다시 셀 방법이 없어 무한 차단 방지 · test_trace_events 계약)
    if payload.get("stop_hook_active") and not it.get("uuid"):
        return 0
    print(f"[STD-KOREAN-001] 새 보고 {len(bad)}건이 영어입니다 (마지막 한글 비율 {ratio:.0%}) — 같은 내용을 한국어로 다시 보고하세요 "
          "(식별자·명령·경로·원문 오류만 원문 유지 · 백그라운드 Agent 결과도 한국어로 옮겨 보고).", file=sys.stderr)
    return 2


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="op")
    p_add = sub.add_parser("add")
    p_add.add_argument("rid")
    p_add.add_argument("rtype", choices=["STANDING_REQUIREMENT", "CURRENT_TASK", "PREFERENCE"])
    p_add.add_argument("rule")
    p_add.add_argument("--verify-pattern", default="")
    p_add.add_argument("--verify-target", default="")
    p_list = sub.add_parser("list")
    p_list.add_argument("--active", action="store_true")
    sub.add_parser("replay")
    sub.add_parser("gate")
    sub.add_parser("stats")
    sub.add_parser("lang-check")
    p_res = sub.add_parser("resolve")
    p_res.add_argument("rid")
    p_dis = sub.add_parser("disable")
    p_dis.add_argument("rid")
    p_eff = sub.add_parser("effective")              # 합의 18: 설정 하나의 실제 적용 값·출처·사슬·오류
    p_eff.add_argument("key")
    args = ap.parse_args()
    if args.op == "effective":
        r = resolve_setting(args.key)
        r["value"] = mask_setting(args.key, r["value"])
        r["note"] = "파일 기반 판정 — 명령줄 인자·환경 변수·관리형 정책·설정별 병합 규칙은 미측정 (CLI 실제 적용값 = 미측정)"
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if args.op == "add":
        return cmd_add(args.rid, args.rtype, args.rule, args.verify_pattern, args.verify_target)
    if args.op == "list":
        return cmd_list(args.active)
    if args.op == "replay":
        return cmd_replay()
    if args.op == "gate":
        return cmd_gate()
    if args.op == "lang-check":
        return cmd_lang_check()
    if args.op == "stats":
        out = cmd_stats()
        if _unread():
            return 1       # 상태 점검·상태줄은 실패 코드를 «미측정» 으로 보인다
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if args.op == "resolve":
        return cmd_resolve(args.rid)
    if args.op == "disable":
        return cmd_disable(args.rid)
    ap.print_help()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"[standing-req] fatal: {e}", file=sys.stderr)
        # 2edc2bbd: 완료 차단 검사(gate)가 오류로 판정을 못 냈으면 통과로 보지 않음 — 첫 Stop 만 막아 사유를 알리고, 반복(stop_hook_active)·
        #   입력을 못 읽으면 종전대로 통과 (끝없는 차단 방지) · 다른 명령(관측용)은 종전대로
        block = False
        if sys.argv[1:2] == ["gate"]:
            try:
                d = json.loads(sys.stdin.read())
                block = isinstance(d, dict) and d.get("stop_hook_active") is not True
            except Exception:  # noqa: BLE001
                block = False
        sys.exit(2 if block else 0)
