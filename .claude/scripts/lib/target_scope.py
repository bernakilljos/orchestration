"""전파 대상 범위 정본 — 전파 대상은 자기 제품 개발만 (12-26 사용자 지시 · R1149).

구분은 «키트 저장소인가 / 아닌가» 하나뿐 (lib/paths.is_kit_repo). 프로젝트 이름·종류(앱·웹·서버·Java …)로 나누지 않는다.
- session_rules(root): 키트가 아니면 세션 시작 때 넣을 짧은 규칙 (10줄 이내) · 키트면 빈 문자열
- kit_owned(root, path): 그 파일이 키트가 넣은 파일인가 = 전파 기록(kit-merge-manifest.json)에 경로가 있는가
    True(키트 파일) · False(프로젝트 파일·대상 밖) · None(전파 기록 없음·깨짐 = 확인 못 함 → 막지 않음)
- report(root, symptom, file): 신고함(.claude/state/kit-inbox.jsonl)에 한 줄 (증상·파일·시각)
- read_reports(root, start): 다음 전파 때 키트가 읽는 쪽 — 완성된 줄만 (반쯤 쓴 끝줄은 다음에) · 대상 파일은 지우지 않음

CLI: python target_scope.py session-rules [폴더]
     python target_scope.py report "<증상>" [파일]
     python target_scope.py check <파일> [폴더]     (종료 코드 0 = 프로젝트 파일 · 3 = 키트 파일 · 4 = 확인 못 함)
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import KIT_MANIFEST_REL, from_bash, is_kit_repo  # noqa: E402
from paths import real as _paths_real  # noqa: E402

INBOX_REL = (".claude", "state", "kit-inbox.jsonl")
_CTRL = __import__("re").compile(r"[\x00-\x1f\x7f]")
_REPORT_CMD = 'python -X utf8 .claude/scripts/lib/target_scope.py report "<증상>" <파일>'

RULES = (
    "[전파 대상 규칙] 이 저장소는 키트를 전파받은 프로젝트다 — 이 프로젝트의 제품 개발만 한다.\n"
    "- 키트가 넣은 파일(전파 기록 kit-merge-manifest.json 에 있는 파일)은 고치지 않는다 (수정 시도는 훅이 막는다).\n"
    "- 키트 문제(게이트·훅·원장·전파·상태줄 등)를 보면 신고함에 1줄만 적고 제품 개발을 계속한다:\n"
    "  " + _REPORT_CMD + "\n"
    "- 게이트·훅·원장·전파 개선과 주기적 결함 찾기·설계 검증 반복을 스스로 일로 만들지 않는다 (키트 저장소의 일).\n"
    "- 이 프로젝트가 직접 만든 .claude 설정·규칙·스킬과 CLAUDE.md·guide.txt 는 고쳐도 된다.\n"
    "- 자동으로 읽히는 키트 규칙 중 «키트 개선» 지시는 이 저장소에 적용하지 않는다 (이 규칙이 우선)."
)


def _root(root=None) -> Path:
    return Path(from_bash(str(root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())))


def is_target(root=None) -> bool:
    return not is_kit_repo(_root(root))


def session_rules(root=None) -> str:
    return RULES if is_target(root) else ""


# R1149 항목 6: 키트 자체 점검(결함 전수 점검·설계 검증·협업 점검)의 주기 반복은 키트 저장소의 일 — 대상에서는 예약 발동을 막는다.
#   프로젝트 이름·종류로 나누지 않는다: 키트 점검 문구에만 있는 표지로 판정 · 사람이 직접 넣은 프롬프트는 막지 않는다 (호출부가 예약 여부 판정).
# 33차 #9·#10: 띄어쓰기 변형으로 피해 가고(«설계검증 7항목») 실제 30분 점검 문구(«협업 대기 루프»)는 빠졌으며 제품 문구는 막혔다
#   → 띄어쓰기를 지운 뒤 비교 · 강한 표지(키트 인프라 파일·도구 이름) 1개 또는 약한 표지(점검 이름) + 인프라 낱말 1개
KIT_LOOP_STRONG = (".ai-collab", "auto-save-next-actions", "request-ledger", "gate-isolated", "merge-to-target", "R375",
                   "결함전수점검", "자기결함점검")   # 키트 고유 용어 (38차 D1: 실제 10분 문구 «자기 결함 점검»)
KIT_LOOP_WEAK = ("설계검증", "협업점검", "협업대기루프", "전수점검", "결함찾기")   # 35차 #10
# 39차 #8: 38차 D1 에 넣은 «결함점검»·«종결점검» 약한 표지가 제품 예약(«전파 모델 결함 점검»·«10분마다 회계 원장 결함 점검»)을 막았다
#   → 뺀다 (실제 키트 10분 문구는 강한 표지 «결함전수점검»·«자기결함점검» 으로 잡힘)
# 36차 #12: «원장»·«push»·«커밋»·«kit» 은 제품 낱말이기도 하다(회계 원장·push 알림·주방 kit) → 키트 인프라에만 쓰는 낱말만
KIT_LOOP_INFRA = ("게이트", "훅", "전파", "키트", "하위에이전트", "서브에이전트")
# 38차 D2: «원장·커밋·push·kit» 을 빼자 «10분마다 결함 찾기 반복 · 원장 기록» 같은 키트 점검이 통과했다 →
#   이 낱말은 «N분마다/N분 주기» 반복 표지와 함께일 때만 인프라 낱말로 센다 (제품 «회계 원장 전수 점검 매일» 은 통과)
KIT_LOOP_INFRA_PERIODIC = ("원장", "커밋")
_LOOP_PERIOD = __import__("re").compile(r"\d+\s*분\s*(?:마다|주기|간격)|\[\s*\d+\s*분")   # «[10분 협업 점검]» 머리표 포함
# 38차 D3: «API 게이트웨이» 는 제품 낱말 → «게이트» 뒤 «웨이» 는 인프라 아님
_LOOP_NOT_INFRA = __import__("re").compile(r"게이트웨이")
# 35차 #10: ASCII 표지는 낱말 경계로 (R3750·toolkit·kitchen 오탐) · 한글 표지는 띄어쓰기를 지운 글에서 그대로
_LOOP_ASCII = __import__("re").compile(r"(?<![A-Za-z0-9])(R375|kit|push)(?![A-Za-z0-9])", __import__("re").I)
KIT_LOOP_MARKERS = KIT_LOOP_STRONG + KIT_LOOP_WEAK   # 옛 이름 호환


def kit_loop_block(prompt: str, root=None) -> str:
    """대상 저장소의 예약 프롬프트가 키트 점검 반복이면 차단 사유, 아니면 "" (키트·판정 실패 = "")."""
    try:
        import re
        flat = re.sub(r"\s+", "", str(prompt or ""))
        low = flat.lower()
        raw = str(prompt or "")

        ascii_hits = {x.group(1).lower() for x in _LOOP_ASCII.finditer(raw)}
        hit = next((m for m in KIT_LOOP_STRONG if (m.lower() in ascii_hits if m.lower() in ("r375",) else m.lower() in low)), "")
        if not hit:
            bare = re.sub(r"[\s\-·・_/.,:]+", "", str(prompt or ""))   # 36차 #12: «설계-검증»·«설계·검증» 변형
            weak = next((m for m in KIT_LOOP_WEAK if m in bare), "")
            bare_i = _LOOP_NOT_INFRA.sub("", bare).lower()
            periodic = bool(_LOOP_PERIOD.search(raw))
            infra = any(w.lower() in bare_i for w in KIT_LOOP_INFRA) or (periodic and (
                any(w in bare_i for w in KIT_LOOP_INFRA_PERIODIC) or bool(ascii_hits & {"kit", "push"})))
            if weak and infra:
                hit = weak
        if not hit or not is_target(root):
            return ""
    except Exception:  # noqa: BLE001 — 판정 실패 = 막지 않음 (fail-open · 제품 개발을 멈추지 않게)
        return ""
    return (f"[전파 대상] 예약된 키트 점검 반복(표지 «{hit}»)은 이 저장소에서 돌리지 않는다 — 키트 저장소의 일. "
            "이 세션의 해당 예약(CronDelete·/loop 중지)을 해제하고 이 프로젝트의 제품 개발을 계속한다.")


PIN_REL = (".claude", "state", "kit-merge-pin.txt")
# 루트 문서 = 전파 도구가 «대상 고유본» 으로 다루는 파일 (대상이 고치면 target-custom 으로 보존) — 막지 않는다 (검토 #1)
ROOT_DOCS = ("CLAUDE.md", "guide.txt")
_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")


def _manifest(r: Path):
    p = r.joinpath(*KIT_MANIFEST_REL)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _key(rel: str) -> str:
    """비교 키 — merge-to-target._pin_key 와 같은 규칙 (Windows 는 대소문자 구분 없음)."""
    k = rel.strip().replace("\\", "/")
    while k.startswith("./"):
        k = k[2:]
    return k.lower() if os.name == "nt" else k


def _pins(r: Path) -> set:
    try:
        lines = r.joinpath(*PIN_REL).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {_key(x) for x in lines if x.strip() and not x.lstrip().startswith("#")}


def _retired(r: Path) -> set:
    """전파 도구가 적은 «이번 키트에 없는 기록 경로» (kit-merge-retired.json) · 없거나 깨지면 빈 집합."""
    try:
        d = json.loads(r.joinpath(".claude", "state", "kit-merge-retired.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {_key(x) for x in d if isinstance(x, str)} if isinstance(d, list) else set()


def _abs(path, base: Path) -> Path:
    s = str(path)
    if s.startswith("\\\\?\\"):                    # 긴 경로 접두사
        s = s[4:]
    # 31차 D8: NTFS 대체 스트림(::$DATA · :이름)·8.3 짧은 이름으로 같은 파일을 다른 경로처럼 보이게 하던 것 → 정규화
    drive, rest = os.path.splitdrive(s)
    if ":" in rest:
        rest = rest.split(":", 1)[0]
    p = Path(from_bash(drive + rest))
    p = p if p.is_absolute() else base / p
    try:
        if p.exists():
            p = Path(_paths_real(p))   # 정본 lib/paths.real (링크·짧은 이름 풀기)
    except OSError:
        pass
    return p


def _rel(r: Path, path) -> str | None:
    """대상 루트 기준 상대 경로 (/ 구분 · 대소문자는 원래대로) · 루트 밖이면 None."""
    p = _abs(path, r)
    try:
        rel = os.path.relpath(os.path.normpath(str(p)), os.path.normpath(str(r)))
    except ValueError:                     # 다른 드라이브
        return None
    rel = rel.replace("\\", "/")
    if rel == "." or rel.startswith("../") or rel == "..":
        return None
    return rel


def _owning_root(path, repo: Path):
    """그 파일을 가진 전파 대상 루트 = 위로 올라가며 전파 기록이 있는 가장 가까운 폴더 (검토 #6: 하위 폴더 세션·다른 대상 파일)
    · 없으면 훅이 있는 저장소 안의 파일이면 그 저장소(기록 없음 = 확인 못 함) · 그 밖은 None (대상 밖)."""
    p = _abs(path, repo)
    for d in [p.parent, *p.parent.parents]:
        if d.joinpath(*KIT_MANIFEST_REL).is_file():
            return d
    return repo if _rel(repo, p) is not None else None


def decide(repo, path, content: str = ""):
    """(판정, 이유) — 판정: "allow" · "deny" · "unknown"(확인 못 함 = 막지 않음).
    repo = 훅이 들어 있는 저장소 (켜기·끄기 기준 · 키트면 언제나 allow) · content = 쓰려는 내용(설정 파일 검사용)."""
    repo = _root(repo)
    if is_kit_repo(repo):
        return "allow", "키트 저장소"
    r = _owning_root(path, repo)
    if r is None:
        return "allow", "대상 밖"
    rel = _rel(r, path)
    if rel is None:
        return "allow", "대상 밖"
    k = _key(rel)
    if k == _key("/".join(PIN_REL)) or k.startswith(_key(".claude/state/kit-merge-")):
        return "deny", "전파 기록·고정 목록은 전파 도구와 사람만 고친다"
    if k in {_key(x) for x in _SETTINGS}:
        return _settings_verdict(r, rel, content)
    if k in {_key(x) for x in ROOT_DOCS} or k == _key("/".join(INBOX_REL)):
        return "allow", "대상 고유 문서·신고함"
    man = _manifest(r)
    if man is None:
        return "unknown", "전파 기록 없음·깨짐"
    if k in _pins(r):
        return "allow", "대상 고정 목록(kit-merge-pin.txt)"
    if k in {_key(x) for x in man}:
        if k in _retired(r):
            return "allow", "키트에서 지운 파일 — 프로젝트 소유로 간주"
        return "deny", "키트가 넣은 파일"
    return "allow", "프로젝트 파일"


def _hook_entries(d) -> set:
    """훅 등록 하나 = (이벤트, matcher, type, timeout, command) — 32차 W1: command 만 비교하면 matcher·이벤트 키·type·timeout 을
    바꿔 키트 훅을 사실상 끄는 것이 통과했다 → 등록 전체가 그대로 남아 있어야 유지로 본다."""
    out = set()
    hooks = d.get("hooks") if isinstance(d, dict) else None
    if isinstance(hooks, dict):
        for ev, groups in hooks.items():
            for g in groups if isinstance(groups, list) else []:
                m = json.dumps(g.get("matcher"), sort_keys=True) if isinstance(g, dict) else ""
                for h in (g.get("hooks") if isinstance(g, dict) else None) or []:
                    if isinstance(h, dict) and isinstance(h.get("command"), str):
                        # 35차 #2: if·async 등 다른 필드를 더해 훅을 사실상 끄는 것도 막도록 항목 전체를 비교 (command 는 끝에 · 찾기용)
                        rest = {k: v for k, v in h.items() if k != "command"}
                        out.add((str(ev), m, json.dumps(rest, sort_keys=True, ensure_ascii=False), "", h["command"]))
    return out


def _settings_verdict(r: Path, rel: str, after: str):
    """31차 D2: 설정 파일은 결과 내용을 JSON 으로 해석 — 훅 전체 끄기(이스케이프 포함)·키트 파일을 부르는 훅 등록 삭제·깨진 JSON 만 거부.
    after = 적용 뒤 전체 내용 (훅이 Edit·MultiEdit 을 현재 파일에 적용해 넘김) · 빈 값 = 내용 모름 → 허용."""
    if not (after or "").strip():
        return "allow", "프로젝트 설정"
    try:
        new = json.loads(after)
    except ValueError:
        return "deny", "설정 JSON 이 깨짐 — 훅 등록이 통째로 무시될 수 있어 저장하지 않음 (JSON 형식을 고쳐 다시)"
    if isinstance(new, dict) and new.get("disableAllHooks"):
        return "deny", "훅 전체 끄기(disableAllHooks)는 대상에서 넣지 않는다"
    try:
        old = json.loads(r.joinpath(rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "allow", "프로젝트 설정"
    kit_paths = [str(x).replace("\\", "/") for x in (_manifest(r) or {})]
    gone = sorted(e for e in _hook_entries(old) - _hook_entries(new)
                  if any(p and p in e[4].replace("\\", "/") for p in kit_paths))
    if gone:
        return "deny", "키트 훅 등록 삭제·변경(%s · %s) — 안전장치가 꺼짐 (이벤트·matcher·type·timeout 도 바꾸지 않는다)" % (gone[0][0], gone[0][4][:80])
    return "allow", "프로젝트 설정"


# 32차 W2: Bash·PowerShell 로 키트 파일을 쓰거나 전파 기록을 지우는 우회 — 명령에서 «쓰기·삭제·이동 대상» 경로만 뽑는다.
#   확정 못 하는 대상(변수·와일드카드·명령 치환)은 뽑지 않는다 (막지 않음 · 제품 개발을 멈추지 않는 쪽).
#   해석기 안의 쓰기(python -c·node -e)·하드링크는 다루지 않는다 (규칙·신고함으로 보완).
# 35차 #1·#3·#4·#6: 정규식으로 따옴표 문장을 지우던 방식은 따옴표가 둘 이상이면 경로를 다른 글자와 합쳤다 → shlex 구두점 토큰
#   (따옴표로 묶인 경로·문장은 토큰 하나 · ; && || | & ( ) > 는 따로) · 명령 앞 낱말(sudo·command·env·nice·timeout N·xargs·then·do 등)은 건너뜀
_RX_HEREDOC = __import__("re").compile(r"(?<!<)<<(?!<)-?\s*['\"]?(\w+)['\"]?")
_RX_QUOTED = __import__("re").compile(r"\"[^\"\n]*\"|'[^'\n]*'")
_SEP = {";", "&&", "||", "|", "&", "(", ")", "{", "}", ";;", "|&"}
_REDIR = {">", ">>", ">|", "&>", "&>>", ">&"}
_LEAD = {"sudo", "command", "builtin", "exec", "env", "nice", "nohup", "time", "xargs", "then", "do", "else", "elif",
         "if", "while", "until", "!", "stdbuf", "ionice", "timeout"}
_SH_DEL = {"rm", "unlink", "shred", "rmdir"}
_SH_WRITE = {"truncate", "touch", "tee"}
_SH_LAST = {"cp", "install", "ln", "rsync"}
_PS_WRITE = {"set-content", "add-content", "out-file", "remove-item", "move-item", "copy-item", "new-item",
             "clear-content", "rename-item", "ri", "del", "erase", "sc", "ac", "move", "copy",
             "ni", "cpi", "mi", "rni", "clc", "rd", "rmdir", "cpp", "ren"}          # 33차 #12: PowerShell 별칭
_PS_DEL = {"remove-item", "ri", "del", "erase", "rd", "rmdir", "move-item", "mi", "move", "rename-item", "rni", "ren"}
_PS_PARAM = {"-path", "-literalpath", "-destination", "-filepath"}
_PS_VALUE = {"-value", "-encoding", "-itemtype", "-name", "-newname", "-filter", "-include", "-exclude", "-delimiter",
             "-erroraction", "-warningaction", "-informationaction", "-errorvariable", "-warningvariable",
             "-outvariable", "-outbuffer", "-pipelinevariable", "-credential", "-stream", "-ea", "-wa", "-ev", "-ov"}   # 36차 #6
_PS_MOVE = {"move-item", "copy-item", "move", "copy", "mi", "cpi", "cpp"}


def _quote_spans(ln: str) -> list:
    """한 줄의 따옴표 구간 [(시작, 끝)] — 따옴표 안의 «<<»·«#» 은 heredoc·주석이 아니다."""
    return [(m.start(), m.end()) for m in _RX_QUOTED.finditer(ln)]


_HEREDOC_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "wsl", "cmd", "powershell", "pwsh", "source", "."}


def _heredoc_split(cmd: str):
    """(heredoc 본문을 뺀 명령 줄, 셸이 실행하는 heredoc 본문 목록) · 따옴표 안 «<<» · «<<<» · 산술 «$((1<<2))» 는 heredoc 이 아니다
    (35차 #4). 36차 #10: 따옴표 문장을 먼저 지우면 구분자 «<<'EOF'» 의 따옴표까지 지워 heredoc 을 못 찾았다 → «<<» 위치가
    따옴표·산술 구간 밖인지로 판정. 표지 앞 낱말이 셸(·변수 셸)이면 본문은 실행되는 명령이라 따로 돌려준다."""
    import re
    out, ends, shell_bodies = [], [], []
    for ln in (cmd or "").split("\n"):
        if ends:
            end, keep, dash = ends[0]
            if (ln.lstrip("\t") if dash else ln).rstrip("\r") == end:   # 36차 #11: 끝 줄은 정확히 (<<- 만 앞 탭 허용)
                ends.pop(0)
            elif keep is not None:
                keep.append(ln)
            continue
        out.append(ln)
        spans = _quote_spans(ln) + [(m.start(), m.end()) for m in re.finditer(r"\$\(\([^)]*\)\)", ln)]
        for m in _RX_HEREDOC.finditer(ln):
            if any(a <= m.start() < b for a, b in spans):
                continue
            # 38차 D6: «git commit -m "$(cat <<'EOF'» · «cat > "$OUT" <<'EOF'» 의 «$» 낱말을 변수 셸로 봐 커밋 메시지 본문을
            #   명령으로 읽었다 → «<<» 가 속한 단순 명령만(마지막 $(·;·&&·|·( 뒤) · 리다이렉션 대상 낱말 제외 · 변수 셸은 명령 자리만
            cur = re.split(r"\$\(|[;&|(]", ln[:m.start()])[-1]
            cur = re.sub(r"\d*[<>]+&?\s*(?:\"[^\"]*\"|'[^']*'|\S+)", " ", cur)
            words = [w.strip("({!'\"").replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
                     for w in cur.split()]
            lead = next((w for w in words if w and "=" not in w and w not in ("then", "do", "else", "!", "{")), "")
            # 39차 #7: «cat <<'EOF' | bash» 처럼 heredoc 을 읽는 명령의 출력이 셸로 넘어가면 본문은 실행되는 명령
            piped = re.search(r"\|\s*(?:\S*/)?(?:bash|sh|zsh|dash|ksh|pwsh|powershell|cmd|source|xargs|eval|\$\{?\w+)\b",
                              ln[m.end():])
            keep = [] if (any(w in _HEREDOC_SHELLS for w in words) or lead.startswith("$") or piped) else None
            if keep is not None:
                shell_bodies.append(keep)
            ends.append((m.group(1), keep, "<<-" in m.group(0)))
    return "\n".join(out), ["\n".join(b) for b in shell_bodies]


def _strip_heredoc(cmd: str) -> str:
    return _heredoc_split(cmd)[0]


_OPS = ("&&", "||", ";;", "|&", "&>>", "&>", ">>", ">|", ">&", "<<<", "<<", ";", "&", "|", "(", ")", "<", ">")


def _split_punct(t: str) -> list:
    """shlex 구두점 묶음(«);»·«&&(»·«));») 을 연산자 하나씩으로 (36차 #4: 묶음은 _SEP 와 안 맞아 구간이 안 나뉨)."""
    if not t or any(ch not in ";&|()<>" for ch in t):
        return [t]
    out, i = [], 0
    while i < len(t):
        op = next((o for o in _OPS if t.startswith(o, i)), t[i])
        out.append(op)
        i += len(op)
    return out


def _flatten(cmd: str) -> str:
    """셸이 한 명령으로 읽는 단위로: 줄 잇기(«\\»+줄바꿈) 제거 · 따옴표 밖 줄바꿈 = «;» · 따옴표 밖 «#» 주석 제거 ·
    ANSI-C 따옴표 «$'…'» = 글자 그대로 (36차 #3·#9·#11: 줄 단위로 자르면 여러 줄 따옴표 문장 속 낱말을 명령으로 봤다)."""
    s = (cmd or "").replace("\r\n", "\n").replace("\r", "\n").replace("\\\n", "").replace("$'", "'")
    out, q, i, prev = [], "", 0, " "
    while i < len(s):
        ch = s[i]
        if q:
            out.append(ch)
            if ch == "\\" and q == '"' and i + 1 < len(s):
                out.append(s[i + 1])
                i += 2
                continue
            if ch == q:
                q = ""
        elif ch in "'\"":
            q = ch
            out.append(ch)
        elif ch == "\\" and i + 1 < len(s):
            out.append(ch + s[i + 1])
            i += 2
            prev = "x"
            continue
        elif ch == "#" and prev in " \t;&|(\n":
            while i < len(s) and s[i] != "\n":
                i += 1
            continue
        elif ch == "\n":
            out.append(" ; ")
        else:
            out.append(ch)
        prev = ch
        i += 1
    return "".join(out)


def _subst_bodies(s: str, depth: int = 0) -> list:
    """명령 치환 $(…)·`…` 안의 명령 (36차 #9 · 큰따옴표 안이어도 셸이 실행) — 안쪽 괄호 짝을 세어 뽑는다."""
    if depth > 3:
        return []
    found, i, dq = [], 0, False
    while i < len(s):
        # 38차 D7: 작은따옴표 안 $(…)·`…` 와 역슬래시로 막은 «\`»·«\$» 는 글자 그대로 (셸이 실행하지 않음)
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == '"':
            dq = not dq
            i += 1
            continue
        if s[i] == "'" and not dq:
            j = s.find("'", i + 1)
            i = len(s) if j < 0 else j + 1
            continue
        if s.startswith("$(", i) and not s.startswith("$((", i):
            j, n = i + 2, 1
            while j < len(s) and n:
                n += {"(": 1, ")": -1}.get(s[j], 0)
                j += 1
            found.append(s[i + 2:j - 1] if not n else s[i + 2:])
            i = j
        elif s[i] == "`":
            j = s.find("`", i + 1)
            if j < 0:
                break
            found.append(s[i + 1:j])
            i = j + 1
        else:
            i += 1
    return found


def _tokens(body: str, posix: bool = True) -> list:
    import shlex
    try:
        lx = shlex.shlex(body, posix=posix, punctuation_chars=";&|()<>")
        lx.whitespace_split = True
        lx.commenters = ""
        toks = list(lx)
    except ValueError:
        toks = body.split()
    return [p for t in toks for p in _split_punct(t)]


def _segments(toks: list) -> list:
    seg, out = [], []
    for t in toks:
        if t in _SEP or t == "\n":
            if seg:
                out.append(seg)
            seg = []
        else:
            seg.append(t)
    if seg:
        out.append(seg)
    return out


# 36차 #5: 앞 낱말의 값 받는 옵션 (값이 명령 이름으로 잡혔다)
_LEAD_OPTV = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U", "-D"}, "nice": {"-n"}, "ionice": {"-c", "-n", "-p"},
              "timeout": {"-s", "-k", "--signal", "--kill-after"}, "env": {"-u", "-C", "-S", "--unset", "--chdir"},
              "stdbuf": {"-i", "-o", "-e"}, "xargs": {"-I", "-n", "-P", "-d", "-a", "-E", "-L", "-s", "-i"}}
_RX_DUR = __import__("re").compile(r"^\d+(?:\.\d+)?[smhd]?$")
_GIT_GOPTV = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def _segment_targets(seg: list, out: list) -> None:
    import re
    i, toks = 0, []
    while i < len(seg):                                          # 리다이렉트 대상 뽑고 나머지만 남김
        t = seg[i]
        if t in _REDIR or (t.isdigit() and i + 1 < len(seg) and seg[i + 1] in _REDIR):
            if t.isdigit():
                i += 1
            nxt = seg[i + 1] if i + 1 < len(seg) else ""
            if nxt and nxt not in ("&", "-") and not nxt.isdigit():
                out.append((nxt, "write"))
            i += 2
            continue
        if t in ("<", "<<", "<<<"):
            i += 2
            continue
        toks.append(t)
        i += 1
    while toks and (re.match(r"^[A-Za-z_]\w*=", toks[0]) or toks[0].rsplit("/", 1)[-1].lower() in _LEAD):
        w = toks.pop(0).rsplit("/", 1)[-1].lower()
        optv = _LEAD_OPTV.get(w, set())
        while toks and (toks[0].startswith("-") or (w in ("env", "sudo") and re.match(r"^[A-Za-z_]\w*=", toks[0]))):
            o = toks.pop(0)
            if o in optv and toks:
                toks.pop(0)
        if w == "timeout" and toks and _RX_DUR.match(toks[0]):   # timeout [옵션] 시간 명령
            toks.pop(0)
        elif w == "nice" and toks and re.match(r"^-?\d+$", toks[0]):
            toks.pop(0)
    if not toks:
        return
    c = toks[0].rsplit("/", 1)[-1].lower()
    if c.endswith(".exe"):
        c = c[:-4]
    rest = toks[1:]
    args = [t for t in rest if not t.startswith("-")]
    if c in _SH_DEL:
        out += [(t, "delete") for t in args]
    elif c in _SH_WRITE:
        out += [(t, "write") for t in args]
    elif c in ("mv",) + tuple(_SH_LAST):
        tdir = next((rest[k + 1] for k, t in enumerate(rest[:-1]) if t in ("-t", "--target-directory")), None)
        tdir = tdir or next((t.split("=", 1)[1] for t in rest if t.startswith("--target-directory=")), None)   # 36차 #7
        srcs = [t for t in args if t != tdir]
        if tdir is None and len(srcs) >= 2:
            tdir, srcs = srcs[-1], srcs[:-1]
        if c == "mv":                                             # 36차 #11: mv -t 폴더는 이동 대상(삭제)이 아니다
            out += [(s, "delete") for s in srcs]
        if tdir:
            out.append((tdir, "write"))
            out += [(tdir.rstrip("/") + "/" + s.rstrip("/").rsplit("/", 1)[-1], "into") for s in srcs]
    elif c == "find" and "-delete" in rest:
        out += [(t, "delete") for t in rest[:next((k for k, t in enumerate(rest) if t.startswith("-")), len(rest))]]
    elif c == "sed" and any(t == "-i" or t.startswith("-i") or t == "--in-place" for t in rest) and len(args) >= 2:
        out += [(t, "write") for t in args[1:]]
    elif c == "perl" and any(re.match(r"^-\w*i", t) for t in rest) and len(args) >= 2:
        out += [(t, "write") for t in args[1:]]
    elif c == "dd":
        out += [(t[3:], "write") for t in rest if t.startswith("of=")]
    elif c == "git" and rest:
        base, k = "", 0                                           # 36차 #8: git -C 폴더 · -c 키=값 · --git-dir=…
        while k < len(rest) and rest[k].startswith("-"):
            o = rest[k]
            if o in _GIT_GOPTV and k + 1 < len(rest):
                if o == "-C":
                    base = rest[k + 1].rstrip("/") + "/"
                k += 2
            else:
                k += 1
        if k >= len(rest):
            return
        sub, more = rest[k], rest[k + 1:]
        pre = (lambda p: base + p if base and not re.match(r"^(?:/|[A-Za-z]:)", p) else p)
        if sub in ("rm", "mv"):
            out += [(pre(t), "delete") for t in more if not t.startswith("-")]
        elif sub == "clean":
            out += [(pre(t), "delete") for t in more if not t.startswith("-")] or [(pre("."), "delete")]
        elif sub in ("checkout", "restore") and not (sub == "restore" and "--staged" in more and "--worktree" not in more):
            if "--" in more:
                files = more[more.index("--") + 1:]
            else:
                skip = {"--source", "-s", "-b", "-B", "--orphan", "--conflict"}
                pos = [t for j, t in enumerate(more) if not t.startswith("-") and (j == 0 or more[j - 1] not in skip)]
                # restore = 위치 인자 전부 파일 · checkout = 첫 인자는 커밋/브랜치, 그 뒤가 파일 (36차 #8: checkout HEAD 파일)
                files = pos if sub == "restore" else pos[1:]
            out += [(pre(t), "delete") for t in files]            # 폴더째 되돌리기도 «키트 파일이 든 폴더» 검사
    elif c in _PS_WRITE:
        fixed = []
        for t in rest:                                            # 35차 #15: -Path:값 · 쉼표 배열
            if ":" in t and t.split(":", 1)[0].lower() in _PS_PARAM | _PS_VALUE:
                fixed += [t.split(":", 1)[0], t.split(":", 1)[1]]
            elif fixed and (fixed[-1].endswith(",") or t.startswith(",")):   # 36차 #6: «a.txt, b» = 배열 한 인자
                fixed[-1] = fixed[-1] + t
            else:
                fixed.append(t)
        rest2 = [c] + fixed
        named = {}
        for k, t in enumerate(rest2[:-1]):
            if t.lower() in _PS_PARAM:
                named.setdefault(t.lower(), []).append(rest2[k + 1])
        vals = {k + 1 for k, t in enumerate(rest2[:-1]) if t.lower() in _PS_VALUE | _PS_PARAM}
        pos = [t for k, t in enumerate(rest2[1:], 1) if not t.startswith("-") and k not in vals]
        kind = "delete" if c in _PS_DEL else "write"
        src = named.get("-path", []) + named.get("-literalpath", []) + named.get("-filepath", [])
        src = src or pos[:1]
        dst = named.get("-destination", []) or (pos[1:2] if not src or src == pos[:1] else pos[:1])
        for t in src:
            out += [(x, kind) for x in t.split(",") if x]
        if c in _PS_MOVE and dst:
            for d in dst:
                out.append((d, "write"))
                for t in src:                                     # 36차 #6: Copy-Item -Path … -Destination 폴더
                    out += [(d.rstrip("/") + "/" + x.rstrip("/").rsplit("/", 1)[-1], "into") for x in t.split(",") if x]


def shell_write_targets(cmd: str) -> list:
    """명령이 쓰기·삭제·이동하는 경로 [(경로, 종류)] — 종류 = write · delete · into(폴더로 복사·이동: 경로 = 폴더/원본 이름).
    36차 #3: 역슬래시를 shlex 앞에서 «/» 로 바꾸면 셸 이스케이프·줄 잇기가 깨졌다 → 셸 규칙(posix) 토큰과
    PowerShell 경로(역슬래시 = 경로 구분) 토큰 두 판을 모두 보고 합친다 (어느 쪽으로 읽어도 키트 파일이면 막는다)."""
    head, shell_bodies = _heredoc_split(cmd)
    flat = _flatten(head)
    bodies = [flat] + _subst_bodies(flat)
    for b in shell_bodies:                                        # 36차: bash <<'EOF' 본문은 셸이 실행한다
        fb = _flatten(_strip_heredoc(b))
        bodies += [fb] + _subst_bodies(fb)
    out = []
    for body in bodies:
        for toks in (_tokens(body), [t.replace("\\", "/") for t in _tokens(body.replace("\\", "/"))]):
            for seg in _segments(toks):
                _segment_targets(seg, out)
    res, seen = [], set()
    for t, k in out:
        t = t.strip().strip("\"'")
        if not t or any(ch in t for ch in "$`*?{") or t.lower() in ("/dev/null", "nul", "$null") or (t, k) in seen:
            continue
        seen.add((t, k))
        res.append((t, k))
    return res


def shell_verdict(repo, cmd: str):
    """명령이 쓰기·삭제·이동하는 경로 중 막을 첫 경로 → ("deny", 사유, 경로) · 없으면 ("allow", "", "").
    33차 #2: 폴더 삭제·이동은 그 안에 키트 파일이 있으면 거부 · 폴더로 복사·이동은 실제로 생기는 경로로 판정
    33차 #3: 셸로 설정 파일 쓰기는 거부 (결과 내용을 알 수 없어 키트 훅 등록 검사를 못 함 — Edit 도구로).
    52차 #11·#12: 경로 판정 예외·전파 기록 깨짐(unknown)을 말없이 allow 로 돌려주던 것 → 막을 경로가 없을 때
    ("error", 예외 이름, 경로) · ("unknown", 사유, 경로) 로 알린다 (막지는 않음 · 훅이 «확인 못 함» 알림)."""
    r = _root(repo)
    if not is_target(r):
        return "allow", "", ""
    man = _manifest(r) or {}
    keys = {_key(x) for x in man}
    soft = None                                                   # 막지 않지만 알릴 것 (error 가 unknown 보다 먼저)
    for t, kind in shell_write_targets(cmd):
        try:
            rel = _rel(r, t)
            if rel is None:
                continue
            k = _key(rel)
            if k in {_key(x) for x in _SETTINGS}:
                return "deny", "셸 명령으로 설정 파일 쓰기 — 결과 내용을 검사할 수 없음 (Edit 도구로 고치면 키트 훅 등록 검사 후 허용)", t
            if kind in ("delete", "into") and k and any(x.startswith(k.rstrip("/") + "/") for x in keys) \
                    and _key("/".join(INBOX_REL)) != k:
                return "deny", "키트 파일이 든 폴더(%s) — 통째 삭제·이동·덮어쓰기 불가" % rel, t
            v, why = decide(r, t, "")
        except Exception as e:  # noqa: BLE001 — 판정 실패 = 막지 않음 (알림은 남김)
            if soft is None or soft[0] != "error":
                soft = ("error", type(e).__name__, t)
            continue
        if v == "deny":
            return "deny", why, t
        if v == "unknown" and soft is None:
            soft = ("unknown", why, t)
    return soft or ("allow", "", "")


def is_kit_scope(rel: str, data) -> bool:
    """규칙 frontmatter 최상위 `scope: kit` = 키트 전용 규칙 (대상에 전파·설치하지 않음 · 판정 정본 · merge-to-target 도 이것을 쓴다).
    Claude Code 는 규칙 frontmatter 중 paths 만 읽고 다른 필드는 무시한다 → 키트 자신의 로딩은 그대로.
    해석 못 하는 frontmatter·들여쓴 하위 키는 공통으로 본다 (안전장치 규칙을 잃지 않는 쪽)."""
    r = str(rel).replace("\\", "/")
    if not (r.startswith(".claude/rules/") and r.endswith(".md")) or not data:
        return False
    t = data[:4096].decode("utf-8", "replace").replace("\r\n", "\n").lstrip("\ufeff")
    if not t.startswith("---\n"):
        return False
    end = t.find("\n---", 3)
    if end < 0:
        return False
    return any(ln[:1] not in (" ", "\t") and ln.replace(" ", "").strip() in ("scope:kit", 'scope:"kit"', "scope:'kit'")
               for ln in t[4:end].split("\n"))


def prune_kit_rules(kit, target) -> list:
    """33차 #4: 설치(install.sh·install.bat·01-core)가 .claude 를 통째로 복사해 키트 전용 규칙도 대상에 들어갔다 →
    대상의 .claude/rules/*.md 중 «키트에서 scope: kit 이고 키트 판과 바이트가 같은» 사본만 지운다 (대상이 고친 것·대상 고유 규칙은 그대로).
    키트 저장소 자신·같은 폴더·키트 판을 못 읽으면 아무것도 지우지 않는다."""
    k, t = Path(kit), Path(target)
    try:
        if _paths_real(str(k)) == _paths_real(str(t)) or is_kit_repo(t):
            return []
    except Exception:  # noqa: BLE001
        return []
    gone = []
    try:                                                          # 36차 #13: 대상 rules 가 키트 rules 를 가리키는 연결 폴더면
        if _paths_real(str(t / ".claude" / "rules")) == _paths_real(str(k / ".claude" / "rules")):   # 지우면 키트 원본이 지워진다
            return []
    except Exception:  # noqa: BLE001
        return []
    for p in sorted((t / ".claude" / "rules").glob("*.md")):
        src = k / ".claude" / "rules" / p.name
        try:
            if os.path.samefile(p, src):                          # 같은 파일(연결·하드링크) = 키트 원본
                continue
            kb = src.read_bytes()
            if is_kit_scope(".claude/rules/" + p.name, kb) and p.read_bytes() == kb:
                p.unlink()
                gone.append(p.name)
        except OSError:
            continue
    return gone


def prune_kit_hooks(kit, target) -> int:
    """R1149 항목 5: 설치가 settings.json 을 통째로 복사해 키트 전용 시작 훅도 대상에 들어갔다 →
    대상 설정이 키트 판과 바이트가 같을 때(방금 복사한 것)만 목록의 훅을 뺀다. 고친 설정은 전파 병합이 처리한다. 뺀 수를 돌려준다."""
    k, t = Path(kit), Path(target)
    src, dst = k / ".claude" / "settings.json", t / ".claude" / "settings.json"
    if not dst.is_file():            # 설정이 없는 대상 = 뺄 것도 없다
        return 0
    try:
        if _paths_real(str(k)) == _paths_real(str(t)) or is_kit_repo(t) or os.path.samefile(src, dst):
            return 0
        raw = src.read_bytes()
        if dst.read_bytes() != raw:
            return 0
        names = json.loads((k / ".claude" / "scripts" / "kit-only-hooks.json").read_text(encoding="utf-8"))
        data = json.loads(raw.decode("utf-8-sig"))
        n = 0
        for ev, want in names.items():
            if ev.startswith("_") or not isinstance(want, list):
                continue
            left = []
            for m in data.get("hooks", {}).get(ev) or []:
                hs = [h for h in m.get("hooks", []) if not any("/" + w in h.get("command", "") for w in want)]
                n += len(m.get("hooks", [])) - len(hs)
                if hs:
                    left.append({**m, "hooks": hs})
            data.get("hooks", {})[ev] = left
        if n:
            tmp = dst.with_name("settings.json.%d.tmp" % os.getpid())
            try:
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
                os.replace(tmp, dst)
            finally:
                tmp.unlink(missing_ok=True)
        return n
    except Exception as e:  # noqa: BLE001 — 못 읽으면 그대로 둔다 (다음 전파가 뺀다) · «뺄 것 없음» 과 구분되게 알린다
        print("키트 전용 시작 훅을 정리하지 못함 (%s: %s) — 대상 설정은 그대로" % (type(e).__name__, e), file=sys.stderr)
        return 0


def kit_owned(root, path):
    """True = 키트 파일(수정 거부) · False = 프로젝트 파일(또는 대상 밖·키트 저장소) · None = 확인 못 함."""
    v, _why = decide(root, path)
    return {"deny": True, "allow": False, "unknown": None}[v]


def report(root, symptom: str, file: str = "") -> Path:
    """신고함에 한 줄 덧붙임 (한 번의 write · O_APPEND = 동시 신고도 줄 단위로 섞이지 않음)."""
    r = _root(root)
    p = r.joinpath(*INBOX_REL)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "symptom": " ".join(str(symptom).split())[:500],
                       "file": str(file or "")[:300]}, ensure_ascii=False) + "\n"
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return p


def _mark(data: bytes, n: int) -> str:
    import hashlib
    return "%d:%s" % (n, hashlib.sha1(data[:n]).hexdigest()[:16])


def _line_objects(ln: bytes) -> list:
    """51차 #13: 쓰다 죽은 반쪽 줄 뒤에 다음 신고가 같은 줄로 덧붙으면(O_APPEND) 줄 전체가 깨진 조각 1건이 되어
    정상 신고까지 잃었다 → 줄 안의 완전한 JSON 객체를 살린다 (앞 조각은 복구 불가 · 버림).
    52차 #10: 꼬리 1건만 살려, 줄바꿈만 못 쓴 완전한 신고 뒤에 다음 신고가 붙으면 앞 신고를 잃었다
    → 앞에서부터 객체를 차례로 꺼낸다 (깨진 조각은 다음 «{"» 까지 건너뜀)."""
    try:
        text = ln.decode("utf-8")
    except UnicodeDecodeError:
        text = ln.decode("utf-8", "replace")
    dec = json.JSONDecoder()
    out, i = [], text.find('{"')
    while 0 <= i < len(text):
        try:
            x, end = dec.raw_decode(text, i)
        except ValueError:
            i = text.find('{"', i + 1)
            continue
        if isinstance(x, dict):
            out.append(x)
        i = text.find('{"', end)
    return out


def read_reports(root, start=0):
    """(새 신고 목록, 다음 위치 표지) — 완성된 줄(끝에 개행)만 · 깨진 줄은 원문 보존 표시 · 파일은 지우지 않는다.
    위치 표지 = «바이트:앞부분 해시» (31차 D4: 크기만 보면 비운 뒤 다시 쓴 파일의 앞부분을 건너뛰어 신고를 잃었다)
    · 숫자만 온 옛 표지는 크기 비교만 · 앞부분이 달라졌으면 처음부터."""
    p = _root(root).joinpath(*INBOX_REL)
    raw = str(start)
    n, _, h = raw.partition(":")
    try:
        start = int(n or 0)
    except ValueError:
        start = 0
    start = max(0, start)   # 51차 #14: 음수 표지(-3)면 앞 신고를 건너뛰고 표지가 파일 끝이 되던 것
    try:
        data = p.read_bytes()
    except OSError:
        return [], raw
    if start > len(data) or (h and _mark(data, start) != raw):   # 대상이 파일을 비웠거나 바꿨으면 처음부터
        start = 0
    if start and data[start - 1:start] != b"\n":                 # 48차 C5: 줄 가운데 표지(옛 숫자 표지) = 그 줄 조각은 이미 읽음 → 다음 줄부터
        nxt = data.find(b"\n", start)
        start = nxt + 1 if nxt >= 0 else len(data)
    end = data.rfind(b"\n", start) + 1
    if end <= start:
        return [], _mark(data, start)
    out = []
    for ln in data[start:end].splitlines():
        if not ln.strip():
            continue
        try:
            x = json.loads(ln.decode("utf-8"))
            xs = [x if isinstance(x, dict) else {"raw": str(x)}]
        except (ValueError, UnicodeDecodeError):
            xs = _line_objects(ln) or [{"raw": ln.decode("utf-8", "replace")}]
        # 검토 #16: 신고는 대상 세션이 쓴 자유 글 = 키트 세션에는 «데이터» · 제어 문자 제거·길이 상한 · 알려진 키만
        for x in xs:
            out.append({k: _CTRL.sub(" ", str(x.get(k) or ""))[:500] for k in ("at", "symptom", "file", "raw") if x.get(k)})
    return out, _mark(data, end)


def main(argv) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "session-rules":
        t = session_rules(argv[1] if len(argv) > 1 else None)
        if t:
            print(t)
        return 0
    if cmd == "report":
        if len(argv) < 2 or not argv[1].strip():
            print("증상 인자 없음 — 사용법: " + _REPORT_CMD, file=sys.stderr)
            return 2
        try:
            p = report(None, argv[1], argv[2] if len(argv) > 2 else "")
        except OSError as e:
            print("신고함 쓰기 실패: %s" % e, file=sys.stderr)
            return 1
        print("신고함 기록 완료 (%s) — 다음 전파 때 키트가 읽음 · 제품 개발 계속" % p)
        return 0
    if cmd == "prune-kit-rules" and len(argv) > 2:
        gone = prune_kit_rules(argv[1], argv[2])
        print("키트 전용 규칙 사본 정리 %d개%s" % (len(gone), (" (" + ", ".join(gone[:5]) + (" …" if len(gone) > 5 else "") + ")") if gone else ""))
        print("키트 전용 시작 훅 정리 %d개" % prune_kit_hooks(argv[1], argv[2]))
        return 0
    if cmd == "check" and len(argv) > 1:
        v = kit_owned(argv[2] if len(argv) > 2 else None, argv[1])
        print({True: "키트 파일", False: "프로젝트 파일", None: "확인 못 함 (전파 기록 없음·깨짐)"}[v])
        return {True: 3, False: 0, None: 4}[v]
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
