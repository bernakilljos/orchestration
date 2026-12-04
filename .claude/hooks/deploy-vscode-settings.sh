#!/bin/bash
# SessionStart hook — .vscode/settings.json 을 setup/templates 템플릿과 동적으로 맞춘다.
# 2026-11-24 R389 (사용자 "다른 PC 는 전파해도 설정이 안 바뀐다 · 동적으로"): 종전은 파일이 이미 있으면 즉시 종료해
#   먼저 만들어진 PC 에는 나중에 템플릿에 추가한 성능 설정(search.followSymlinks 등)이 영원히 안 들어갔다.
#   → 없으면 생성 · 있으면 «템플릿에만 있는 키·하위 항목» 만 채움 (그 PC 에서 바꾼 값은 보존 · 병합 키를 코드에 두지 않음).
#   주석·끝 쉼표 등으로 JSON 해석이 안 되는 파일은 건드리지 않고 한 줄 기록. 바뀐 게 없으면 쓰지 않음 (멱등).
# 2026-12-04 R375 91차 AUTO_DEV: VS Code 기본 프로필 사용자 설정에 경량 템플릿(vscode-user-autodev) 적용 · 다른 프로필은 영향 없음.

set -e

# Auto-detect PROJECT_ROOT — handles both SoT (plugins/exec_orch/hooks/) and mirror (.claude/hooks/)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
case "$SCRIPT_DIR" in
  */plugins/exec_orch/hooks) ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)" ;;
  */.claude/hooks)            ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)" ;;
  *)                          ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$SCRIPT_DIR/../.." && pwd)}" ;;
esac

DST="$ROOT/.vscode/settings.json"
SRC="$ROOT/setup/templates/vscode-settings.template.json"

[ -f "$SRC" ] || exit 0
mkdir -p "$ROOT/.vscode" 2>/dev/null

# Discover python — Windows `where` first, then POSIX `command -v`
PY=""
if command -v where >/dev/null 2>&1; then
  PY="$(where python 2>/dev/null | head -n 1 | tr -d '\r')"
fi
[ -z "$PY" ] && PY="$(command -v python 2>/dev/null || true)"
[ -z "$PY" ] && PY="python"
PYBIN="$PY"
[ ! -x "$PYBIN" ] && command -v python >/dev/null 2>&1 && PYBIN="python" || true

"$PYBIN" -X utf8 - "$ROOT" "$PY" <<'PYEOF'
import json, os, sys, pathlib
root, py = pathlib.Path(sys.argv[1]), sys.argv[2]


def sync(src, dst, rec_p, create, drop=()):
    """템플릿 → 설정 파일. 반환 = 바뀐 항목 수 (None = 손대지 않음).
    - 없는 키·하위 항목 채움 (그 PC 에서 바꾼 값 보존)
    - 2026-12-04 사용자 «VS Code 최소 기능 · 다른 PC·세션도 전파»: 지난번 적용 템플릿 값(rec)과 같은 값은 새 템플릿 값으로 갱신 ·
      템플릿에서 빠진 키는 지난 값 그대로일 때만 제거.
    - R375 리뷰(21:09) 소유권 계약: 기록이 없거나 깨졌으면(첫 설치) 없는 키만 채우고 기존 사용자 값은 덮지 않음(보류 목록 출력) ·
      기록에는 «지금 템플릿 값과 같은 키» = 관리 소유가 확인된 키만 남김 → 보류한 사용자 값은 다음 실행에도 덮지 않음 ·
      drop(프로필로 옮긴 키) 은 소유 기록 값 그대로이거나 프로필 값과 같을 때만 제거."""
    if not src.is_file():
        return None
    tmpl = json.loads(src.read_text(encoding="utf-8"))
    tmpl = {k: (py if v == "__PYTHON_PATH__" else v) for k, v in tmpl.items()}   # 자리표시 = 이 PC 의 python (동적)
    if dst.is_file():
        try:
            cur = json.loads(dst.read_text(encoding="utf-8-sig") or "{}")
        except ValueError as e:
            print(f"[deploy-vscode-settings] {dst} JSON 해석 불가(주석·끝 쉼표 등) — 건드리지 않음: {e}")
            return None
        if not isinstance(cur, dict):
            return None
    elif create:
        cur = {}
    else:
        return None
    try:
        rec = json.loads(rec_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = None
    if not isinstance(rec, dict):   # R375 리뷰 22:07: null·목록·문자열 기록 = 소유 기록 없음 (문자열이면 «k in rec» 가 부분 문자열 판정이 됨)
        rec = None
    n = 0

    def merge(c, a):
        m = 0
        for k, v in a.items():
            if k not in c:
                c[k] = v
                m += 1
            elif isinstance(c[k], dict) and isinstance(v, dict):
                m += merge(c[k], v)
            elif isinstance(c[k], list) and isinstance(v, list):
                for x in v:
                    if x not in c[k]:
                        c[k].append(x)
                        m += 1
        return m

    n += merge(cur, tmpl)
    for k, v in tmpl.items():
        if k == "python.defaultInterpreterPath" or cur.get(k) == v:
            continue
        if rec is not None and k in rec and cur.get(k) == rec[k]:
            cur[k] = v
            n += 1
    for k in list((rec or {}).keys()):
        if k not in tmpl and k in cur and cur[k] == rec[k]:
            del cur[k]
            n += 1
    for k, pv in dict(drop).items():              # 기본 프로필에서 관리하는 키 = 프로젝트 설정에서 제거 (프로젝트 값이 프로필 값을 덮지 않게)
        if k in cur and k not in tmpl and ((rec and k in rec and cur[k] == rec[k]) or cur[k] == pv):
            del cur[k]
            n += 1
    held = sorted(k for k, v in tmpl.items() if k != "python.defaultInterpreterPath" and cur.get(k) != v)
    owned = {k: v for k, v in tmpl.items() if cur.get(k) == v or k == "python.defaultInterpreterPath"}
    if rec != owned:   # 보류 목록은 소유 기록이 바뀔 때만 1번 알림 (매 세션 반복 출력 X)
        if held:
            print(f"[deploy-vscode-settings] {dst} 사용자 값과 달라 보류 {len(held)}개(덮지 않음): {', '.join(held[:8])}")
        try:
            rec_p.parent.mkdir(parents=True, exist_ok=True)
            rec_p.write_text(json.dumps(owned, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass
    if n:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
        print(f"[deploy-vscode-settings] {dst} 템플릿 항목 {n}개 추가·갱신·제거 (그 PC 에서 바꾼 값은 유지)")
    return n


tpl = root / "setup" / "templates"
# ① 프로젝트(.vscode) — 감시·검색 제외 등 성능 설정
try:
    user_keys = dict(json.loads((tpl / "vscode-user-autodev.template.json").read_text(encoding="utf-8")))
except (OSError, ValueError):
    user_keys = {}
sync(tpl / "vscode-settings.template.json", root / ".vscode" / "settings.json",
     root / ".claude" / "state" / "vscode-template-applied.json", True, user_keys)
# ② VS Code 기본 프로필 사용자 설정 = 경량 AUTO_DEV (R375 91차 · 탭 1개·언어 서버 끔).
#    다른 프로필(«일반개발» 등)은 각자 settings.json 이라 영향 없음 · VS Code 가 없는 PC 는 건너뜀 (생성 X).
home = pathlib.Path.home()
cands = [pathlib.Path(os.environ["APPDATA"]) / "Code" / "User"] if os.environ.get("APPDATA") else []
cands += [home / "Library" / "Application Support" / "Code" / "User", home / ".config" / "Code" / "User"]
user_dir = next((c for c in cands if c.is_dir()), None)
if user_dir:
    sync(tpl / "vscode-user-autodev.template.json", user_dir / "settings.json",
         user_dir / ".orch-autodev-applied.json", False)
PYEOF

exit 0
