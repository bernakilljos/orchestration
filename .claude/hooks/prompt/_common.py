"""UserPromptSubmit 훅 모듈 공용 도구 — ctx · 입력 추출 · 경로 · 파일 쓰기 · 스크립트 로더.

각 훅 모듈 (.claude/hooks/prompt/<이름>.py) 은 run(ctx) 를 노출한다.
  반환: str (additionalContext 텍스트) | dict ({"additionalContext":..., "systemMessage":...}) | None (할 말 없음)
prompt-dispatch.py 가 모듈을 settings 순서대로 import 해 실행하고 결과를 합친다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

# 훅 스크립트 위치 기준 (원본 .sh 의 $(dirname "$0")/../.. 와 동일)
HOOKS_DIR = Path(os.path.abspath(__file__)).parent.parent
ROOT = HOOKS_DIR.parent.parent
SCRIPTS_DIR = ROOT / ".claude" / "scripts"


class Ctx:
    """훅 공용 입력 — stdin 은 한 번만 읽어 모든 모듈이 공유한다."""

    def __init__(self, raw: str) -> None:
        self.raw = raw
        # bash $(cat) 은 끝의 개행을 지운다 — JSON 원문을 그대로 매칭하던 훅용
        self.raw_stripped = raw.rstrip("\n")
        self.parse_error = ""          # json.loads(stdin or '{}') 방식 (save-user-prompt)
        payload = None
        try:
            payload = json.loads(raw or "{}")
        except Exception as e:  # 원본도 파싱 실패 시 조용히 빈 값
            self.parse_error = str(e)
        # json.load(stdin) 방식 — 빈 입력도 오류 (lookup-history)
        self.parse_error_strict = "Expecting value: line 1 column 1 (char 0)" if raw.strip() == "" else self.parse_error
        self.payload = payload if isinstance(payload, dict) else {}
        # ${CLAUDE_PROJECT_DIR:-$PWD}
        self.project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        self.root = ROOT
        self.debug = False
        self.hook = ""
        self.marks: dict[str, list[tuple[str, float]]] = {}
        self._t0 = time.perf_counter()

    # 하위 단계 시간 기록 (로그에 hook:label=ms 로 남는다)
    def mark(self, label: str) -> None:
        self.marks.setdefault(self.hook, []).append((label, (time.perf_counter() - self._t0) * 1000))

    def start_hook(self, name: str) -> None:
        self.hook = name
        self._t0 = time.perf_counter()

    def has_plugins(self) -> bool:
        """서브프로젝트 가드 — plugins/ 없으면 kit 훅 skip."""
        return os.path.isdir(os.path.join(self.project_dir, "plugins"))

    def field(self, *keys: str) -> str:
        """d.get(k1) or d.get(k2) or '' (첫 번째 truthy 값)."""
        for k in keys:
            v = self.payload.get(k)
            if v:
                return v if isinstance(v, str) else str(v)
        return ""

    def prompt_jq(self) -> str:
        """jq -r '.prompt // ""' 와 동일 (null/false -> 빈 문자열)."""
        v = self.payload.get("prompt")
        if v is None or v is False:
            return ""
        return v if isinstance(v, str) else str(v)


# 2026-10-03/05 (69ad9c9): /loop(Cron) 프롬프트("[LOOP] ...") · 배경 작업 알림(<task-notification>) 은 사람 입력이 아니다.
# stdin JSON 원문에서 "prompt" 값의 시작을 본다 (원본 _LOOP_RE 와 동일).
# 12-30 설계 검증 10회차: 하위 에이전트 보고·시스템 알림 속 «안 돼»·«install» 을 사용자 말로 읽어 안내가 붙었다 → 같은 자동 메시지로 본다
_MACHINE_HEADS = ("<task-notification>", "<agent-message ", "[SYSTEM NOTIFICATION", "Another Claude session sent a message")
LOOP_RE = r'"prompt"\s*:\s*"(\[LOOP\] |' + "|".join(re.escape(h) for h in _MACHINE_HEADS) + ")"


def is_loop_prompt_raw(raw: str) -> bool:
    return re.search(LOOP_RE, raw, re.S) is not None


def is_loop_prompt(prompt: str) -> bool:
    """PROMPT 값 자체가 [LOOP] 또는 자동 메시지(_MACHINE_HEADS) 로 시작 (원본 `== "[LOOP]"*` 패턴)."""
    return prompt.startswith(("[LOOP]", *_MACHINE_HEADS))


def bash_strip(s: str) -> str:
    """bash $(...) — 끝의 개행만 제거."""
    return s.rstrip("\n")


def head_bytes(s: str, n: int) -> str:
    """head -c N (바이트 기준 자름 · 글자 중간에서 잘리면 깨진 바이트를 그대로 둔다 — 원본 동일)."""
    return s.encode("utf-8", "replace")[:n].decode("utf-8", "surrogateescape")


def _enc(text: str) -> bytes:
    """head_bytes 가 남긴 깨진 바이트(surrogateescape)를 원래 바이트로 되돌려 쓴다."""
    try:
        return text.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace")


def msys_path(p) -> str:
    """Git Bash pwd 표기 (C:\\a\\b -> /c/a/b) — 원본 훅이 출력하던 경로 형식 유지."""
    s = str(p)
    if os.name == "nt" and len(s) > 1 and s[1] == ":":
        return "/" + s[0].lower() + s[2:].replace("\\", "/")
    return s


_MSYS_DRIVE_RX = re.compile(r"^/([A-Za-z])(/|$)")


def msys_to_win(p) -> str:
    """msys_path 의 반대 (/c/a/b -> C:/a/b) — Windows 에서만 · 드라이브 아닌 POSIX 경로(/tmp)는 그대로.
    12-25 R375 7eeb42a1: 명령 속 `cd /c/...` 를 Path 로 이어 C:\\c\\... 가 되던 결정-커밋 연결 누락 159건."""
    s = str(p)
    m = _MSYS_DRIVE_RX.match(s) if os.name == "nt" else None
    return (m.group(1).upper() + ":/" + s[m.end():]) if m else s


_BASH_CACHE: list = []


def kill_own_tree(pid: int, wait: float = 2.0):
    """내가 띄운 pid 와 하위 프로세스 전부 종료 → True(다 끝남) · False(남았거나 다 끝났다고 확인하지 못함) · None(판정 못 함 = 호출부가 taskkill 등으로).
    12-28 게이트 실측: taskkill 은 따로 뜨는 프로그램이라 부하 때 제한 시간 안에 못 끝나면 직계만 죽고 손자가 살아남았다 → 먼저 이 프로세스 안에서 종료.
    뿌리를 멈춘(suspend) 뒤 목록을 뜬다 — 목록과 종료 사이에 새 자식이 생기는 틈을 줄임.
    한계: 부르기 전에 이미 끝난 중간 프로세스의 자식은 이어진 부모가 없어 찾을 수 없다."""
    root = None

    def unsure():
        """판정 못 함(None) — 멈춰 둔 뿌리를 그대로 두면 아무도 다시 깨우지 않는다."""
        try:
            root.resume()
        except Exception:  # noqa: BLE001 — 이미 끝났거나 뿌리를 못 연 경우
            pass
    try:
        import psutil
        root = psutil.Process(pid)
        try:
            root.suspend()
        except psutil.Error:
            pass
        procs = root.children(recursive=True) + [root]
    except Exception:  # noqa: BLE001 — psutil 없음·이미 끝남(손자 생존을 배제 못 함)
        return unsure()
    # 12-29: 목록을 뜬 뒤 끝나기 전에 태어난 자식은 목록에 없다 (bash 가 자식을 멈춘 채 만들고 깨우기 전에 죽으면 일시 중지로 영영 남음 · 실측 2개)
    #   → 끝낸 프로세스를 부모로 적고 있고 «그 부모가 시작한 뒤, 끝나기 전» 에 태어난 것만 새로 나오지 않을 때까지 이어서 끝낸다
    #     (끝난 뒤 태어난 것 = 번호를 다시 쓴 남의 프로세스의 자식 → 건드리지 않음)
    import time as _time
    life, done, todo, ok = {}, set(), procs, True

    def born_under(span):
        """span{번호: (태어난 때, 끝난 때)} 의 부모가 살아 있던 동안 태어난 자식들 · 시각을 모르는 자식이 있었나."""
        got, unknown = [], False
        table = getattr(psutil, "_ppid_map", None)      # 부모표를 한 번에 (Windows psutil 은 프로세스마다 전체를 다시 읽어 310개에 4.24초 · runner.ppid_snapshot 실측)
        table = table() if callable(table) else {q.pid: q.info["ppid"] for q in psutil.process_iter(["ppid"])}
        for child, parent in table.items():
            at = span.get(parent)
            if not at or child in span:
                continue
            try:
                q = psutil.Process(child)
                b = q.create_time()
            except psutil.NoSuchProcess:
                continue
            except psutil.Error:
                b = None
            if b is None:
                unknown = True
            elif at[0] <= b <= at[1]:
                got.append(q)
        return got, unknown
    if os.name != "nt":                         # 부모가 죽으면 자식의 부모 번호가 바로 바뀌는 OS 는 끝내기 전에 찾아야 한다
        try:
            alive, more = {q.pid: (q.create_time(), _time.time()) for q in procs}, True
            while more:
                more, unknown = born_under(alive)
                ok = ok and not unknown
                alive.update({q.pid: (q.create_time(), _time.time()) for q in more})
                todo = procs = more + procs
        except (psutil.Error, OSError):
            return unsure()
    for _ in range(10):
        for q in todo:
            done.add(q.pid)
            born = None
            try:
                born = q.create_time()
                q.kill()
                life[q.pid] = (born, _time.time())
            except psutil.NoSuchProcess:        # 그 사이 스스로 끝남 — 그 전에 자식을 만들었을 수 있다
                if born is None or psutil.pid_exists(q.pid):
                    ok = False                  # 언제까지 살았는지 모르거나 번호를 남이 다시 씀 = 자식을 가려낼 수 없다
                else:
                    life[q.pid] = (born, _time.time())
            except psutil.Error:
                ok = False                      # 끝내지 못했거나 시각을 모름 = 다 끝났다고 말하지 않는다
        todo = []
        try:
            found, unknown = born_under(life)
            ok = ok and not unknown
            todo = [q for q in found if q.pid not in done]
        except (psutil.Error, OSError):
            return unsure()
        procs = procs + todo
        if not todo:
            break
    else:
        ok = False
    if not ok:
        unsure()                                # 뿌리를 끝내지 못했으면 멈춘 채 두지 않는다 (이미 끝났으면 아무 일도 없다)
    return ok and not psutil.wait_procs(procs, timeout=wait)[1]


def child_creationflags(depth: int = 0) -> int:
    """자식 프로세스 생성 플래그 (R363 · 2026-11-23). 부모에게 콘솔이 붙어 있으면 0 (자식이 그 숨은 콘솔을 물려받아 conhost 가 새로 안 생김)
    · 콘솔이 없으면 CREATE_NO_WINDOW (콘솔 앱이 새 콘솔을 만들며 창이 보이는 것 방지).
    근거 실측: Stop 훅 18개를 CREATE_NO_WINDOW 로 띄우면 훅마다 conhost 1개(평균 6.7MB)씩 새로 생겼다.
    판정 = GetConsoleProcessList (숨은 콘솔은 GetConsoleWindow 가 NULL 일 수 있어 쓰지 않음).
    depth = 이 함수를 감싼 래퍼 단 수 (R375 c7b3b9dc 검토: 래퍼 경유 시 계측 호출 위치가 래퍼 한 곳으로 축약되던 것 → 실제 호출 위치 기록)."""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        buf = (ctypes.c_uint32 * 1)()
        if ctypes.windll.kernel32.GetConsoleProcessList(buf, 1) > 0:
            return 0
        _log_consoleless(depth)
        return 0x08000000
    except Exception:  # noqa: BLE001
        return 0x08000000


def _log_consoleless(depth: int = 0) -> None:
    """91차 P0 반복 창 계측 (2026-12-04): 콘솔 없는 프로세스가 자식을 띄우는 지점만 기록한다.
    이런 부모의 자식 중 creationflags 를 안 주는 호출이 새 콘솔 창을 만든다 — 어느 스크립트·호출 위치인지 남겨 원인을 좁힌다.
    프로세스당 같은 호출 위치는 1번만 · 파일 512KB 넘으면 .1 로 한 번 돌려 씀 · 실패는 조용히 무시(계측이 작업을 막지 않음)."""
    try:
        try:
            fr = sys._getframe(2 + max(0, int(depth)))   # 0 = 여기 · 1 = child_creationflags · 2 = 그것을 부른 곳 (+ 래퍼 단 수) (inspect.stack 은 소스를 읽어 느림)
            where = "%s:%s" % (os.path.basename(fr.f_code.co_filename), fr.f_lineno)
        except ValueError:
            where = "?"
        if where in _CONSOLELESS_SEEN:
            return
        _CONSOLELESS_SEEN.add(where)
        log = ROOT / ".claude" / "logs" / "consoleless-spawn.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 512 * 1024:
            os.replace(log, log.with_suffix(".jsonl.1"))
        rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "pid": os.getpid(), "ppid": os.getppid(),
               "script": os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "?", "caller": where}
        if rec["script"] in ("-c", "?") or where.startswith("<"):   # fc9d6559 (12-11): `python -c` 는 호출 위치가 «<string>:1» 뿐 → 누가 띄웠는지 부모 명령줄 앞부분
            rec["parent"] = _parent_cmdline()
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


_CONSOLELESS_SEEN: set = set()


def _parent_cmdline() -> str:
    """부모 프로세스 이름과 명령줄 앞 160자 (비밀값 가림 · psutil 없거나 실패 = 빈 글자) — 계측 기록 전용."""
    try:
        import psutil
        pp = psutil.Process(os.getppid())
        txt = "%s: %s" % (pp.name(), " ".join(pp.cmdline())[:160])
        try:
            sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
            from redact import mask as _rd
            txt = _rd(txt)
        except Exception:  # noqa: BLE001
            pass
        return txt
    except Exception:  # noqa: BLE001
        return ""


def bash_exe() -> str:
    """bash 실행 파일 정본 (R346 후속 8 · 2026-11-20). Python 이 ["bash", …] 를 띄우면 Windows CreateProcess 는
    PATH 보다 시스템 폴더를 먼저 찾아 (Microsoft CreateProcessW 문서 · 검색 순서 ③ 시스템 디렉터리 > ⑥ PATH)
    WSL 실행기 System32\\bash.exe 가 Git Bash 대신 실행된다 (GitHub Windows 러너 실측: 'wsl.exe --install' 안내만 출력).
    순서: BASH_EXE 환경 변수 → PATH 의 bash (Windows 폴더·WindowsApps 별칭 제외) → git.exe 위치에서 역산 → Program Files.
    못 찾으면 "bash" (종전 동작)."""
    env = os.environ.get("BASH_EXE", "").strip()
    if env:
        return env
    if _BASH_CACHE:
        return _BASH_CACHE[0]
    import shutil
    if os.name != "nt":
        _BASH_CACHE.append(shutil.which("bash") or "bash")
        return _BASH_CACHE[0]
    win = os.path.normcase(os.environ.get("SystemRoot") or os.environ.get("WINDIR") or "")

    def _ok(p) -> bool:
        if not p or not os.path.isfile(p):
            return False
        n = os.path.normcase(os.path.abspath(p))
        return not ((win and n.startswith(win + os.sep)) or (os.sep + "windowsapps" + os.sep) in n)

    cands = [shutil.which("bash")]
    # 2026-11-21 (R354): PATH 에서 못 찾아 역산할 때(작업 스케줄러 등)는 Git\bin\bash.exe 런처를 먼저 —
    #   usr\bin\bash.exe 는 자기 폴더가 PATH 에 없으면 dirname·grep 등 coreutils 를 못 찾는다
    #   (orca-10min-loop 의 cleanup-pollution.sh 'dirname: command not found' 71회 · R346 후속 8 이후 · 최소 PATH 재현).
    #   런처는 /usr/bin 을 PATH 에 넣고 usr\bin\bash 를 띄운다. PATH 에서 찾은 bash 는 그 폴더가 이미 PATH 에 있어 그대로.
    g = shutil.which("git")
    if g:
        root = Path(g).resolve().parent.parent            # ...\Git\cmd\git.exe -> ...\Git
        cands += [root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"]
    for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(k)
        if base:
            cands += [Path(base) / "Git" / "bin" / "bash.exe", Path(base) / "Git" / "usr" / "bin" / "bash.exe",
                      Path(base) / "Programs" / "Git" / "bin" / "bash.exe"]
    found = next((str(c) for c in cands if _ok(str(c) if c else "")), "bash")
    _BASH_CACHE.append(found)
    return found


def search(pattern: str, text: str, ignorecase: bool = False) -> bool:
    """bash [[ =~ ]] (POSIX ERE · . 가 개행도 매치) 대응 불리언 매치."""
    return re.search(pattern, text, re.S | (re.I if ignorecase else 0)) is not None


# 12-30 결함 50건 1·2번: «수정은 하지마» 의 «수정» 을 시킨 일로 읽던 것 — 훅마다 낱말을 더하지 않고 부정된 절을 먼저 덜어 낸다
_NOT_NOUN_JI = r"(?<!페이)(?<!메시)(?<!이미)(?<!패키)(?<!공)"      # 페이지·메시지·이미지 말고 = 고르기
_PROHIBIT_RE = re.compile(
    r"[^,.!?\n;·]*?(?:" + _NOT_NOUN_JI + r"지(?:는|도)?\s*(?:마(?:라|세요|십시오|요)?(?![가-힣])|말(?:고|아\s*(?:줘|주세요|라)?|라|것|\s*것)?(?![가-힣]))"
    r"|" + _NOT_NOUN_JI + r"지\s*않아도\s*(?:돼|되|됩)[가-힣]*|필요\s*(?:는\s*)?없(?:어요|어|음|다|고|으니)?)")
# 다음 말로 이어 주는 꼴(«고쳐놓고 …»·«수정한 다음 …») — 그 앞은 금지가 아니라 시킨 일이다 (재고·보고·문서·화면에서 같은 이름은 아님)
_CHAINED_RE = re.compile(r"(?:(?:[가-힣](?<![재보창광참신최경충권사])고|(?<=[해쳐려와아어여워져꿔춰])서|나면|되면|며|니까|은데|는데)|[가-힣]\s+(?:다음|뒤|후|김)(?:에|엔)?)(?=\s+\S)")
# 설명·답변만 바라는 끝말 (말하기 동사 · 파일을 바꾸는 동사는 없음)
_TELL_END_RE = re.compile(r"(?:설명|답|대답|답변|말|얘기)\s*(?:만\s*)?해\s*(?:줘|주세요|봐|라)?[\s.!~]*$|알려\s*(?:줘|주세요|줄래|달라)?[\s.!~]*$")


# «고»·«서» 없이 이어 시킨 일 — «오류 수정해 설명해줘»·«버그 고쳐 알려줘» (대해·위해·말해 는 일이 아니고, «만들어 놓은·고쳐 둔» 은 지난 일)
_DO_THEN_RE = re.compile(r"(?:[가-힣A-Za-z)](?<![대관위통비의인이향])(?<!설명)(?<!답)(?<!말)해|고쳐|바꿔|잡아|만들어|지워|넣어|올려|옮겨|돌려|붙여|채워|맞춰|늘려|줄여|나눠|합쳐)"
                         r"\s+(?!놓은|놓았|둔|두었|준\s|본\s|온\s|있|야\s|도\s)(?=\S)")


# «잊지 말고·걱정하지 말고» 는 금지가 아니라 꼭 하라는 말
_URGE_RE = re.compile(r"(?:잊|까먹|빼먹|놓치|빠뜨리|빠트리|미루|멈추|망설이|주저하|걱정하|기다리)지\s*(?:말|마)[가-힣]*$")


def _drop_prohibited(m) -> str:
    if _URGE_RE.search(m[0]):
        return m[0]
    ends = [c.end() for c in _CHAINED_RE.finditer(m[0])]
    return (m[0][:ends[-1]] if ends else "") + " "      # «고쳐놓고 삭제는 하지 말고» → «고쳐놓고» 는 남긴다


def active_text(prompt: str) -> str:
    """하지 말라는 절을 덜어 낸 글 — «배포는 하지 말고 코드만 봐줘» → «코드만 봐줘». 부정이 없으면 원문 그대로."""
    out = _PROHIBIT_RE.sub(_drop_prohibited, prompt or "")
    return prompt if out == prompt else re.sub(r"^[\s,.;·]+|[\s,;·]+$", "", out)


# 마지막으로 시킨 일이 화면·기능 같은 소프트웨어 부품을 만들거나 고치는 것인가 (앞 문장에 나온 것만으로는 아님 — «버튼 추가하고 push 해줘» 는 push 가 시킨 일)
_BUILD_RE = re.compile(r"(?:화면|페이지|기능|버튼|메뉴|팝업|목록|탭|입력란|컴포넌트|모듈|API|api|앱|서비스|프로그램)\s*(?:을|를|도|좀|하나)?\s*(?:새로\s*|다시\s*)?"
                       r"(?:만들어|넣어|추가해|구현해|개발해|고쳐|수정해|바꿔|변경해|삭제해|빼)\s*(?:줘|주세요|라|봐)?[\s.!~]*$")


def is_product_build(prompt: str) -> bool:
    """기능 개발 요청인가 — «번역 기능 넣어줘» 는 번역해 달라는 말이 아니다 (명령 추천을 붙이지 않는다)."""
    return bool(_BUILD_RE.search(active_text(prompt)))


def is_tell_only(prompt: str) -> bool:
    """무언가를 하지 말라고 했고 남은 말이 설명·답변 요청 하나뿐인가 (여러 문장이면 끝 문장만 보지 않고 거짓)."""
    act = active_text(prompt)
    if act == prompt or not act or _CHAINED_RE.search(act):      # «버그 고쳐서 알려줘» — 답하기 전에 시킨 일이 있다
        return False
    parts = [x for x in re.split(r"[\n.!?;,]+", act) if x.strip()]
    end = _TELL_END_RE.search(parts[0]) if len(parts) == 1 else None
    return bool(end) and not _DO_THEN_RE.search(parts[0][:end.start()] + "\0")


def has_task_besides_ban(prompt: str) -> bool:
    """하지 말라는 절을 덜어 내도 이어서 시킨 일이 남는가 — «배포하지 마. 버그 고치고 알려줘» 는 취소가 아니다."""
    act = active_text(prompt)
    return act != prompt and bool(_CHAINED_RE.search(act) or _DO_THEN_RE.search(act))


def append_text(path, text: str) -> None:
    """바이너리 append (Windows 텍스트 모드 개행 변환 방지 · bash >> 와 동일)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "ab") as f:
        f.write(_enc(text))


def write_text(path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(_enc(text))


def read_text(path) -> str:
    return Path(path).read_bytes().decode("utf-8", "replace")


def read_lines(path) -> list[str]:
    """bash mapfile -t (개행으로만 분리 · 끝 개행은 항목 아님)."""
    data = read_text(path)
    lines = data.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def ts_local(fmt: str) -> str:
    return time.strftime(fmt)


def ts_iso_tz() -> str:
    """printf '%(%FT%T%z)T' -1 와 동일 (+0900)."""
    lt = time.localtime()
    off = lt.tm_gmtoff or 0
    sign = "+" if off >= 0 else "-"
    off = abs(off)
    return time.strftime("%Y-%m-%dT%H:%M:%S", lt) + f"{sign}{off // 3600:02d}{(off % 3600) // 60:02d}"


_SCRIPT_CACHE: dict[str, object] = {}


def load_script(name: str):
    """.claude/scripts/<name>.py (하이픈 파일명 포함) 를 in-process 로 로드. 없으면 None."""
    if name in _SCRIPT_CACHE:
        return _SCRIPT_CACHE[name]
    path = SCRIPTS_DIR / (name + ".py")
    mod = None
    if path.is_file():
        spec = importlib.util.spec_from_file_location("pd_" + re.sub(r"\W", "_", name), str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    _SCRIPT_CACHE[name] = mod
    return mod


# ============================================================================
# 도구 훅 (PreToolUse / PostToolUse) 공용 — .claude/hooks/tool-dispatch.py + .claude/hooks/tool/*.py
# 각 모듈은 run(ctx) -> Result | Spawn | None.  (None = 무출력 · exit 0)
# 원본 bash 훅이 JSON 원문을 bash 내장·grep·sed 로 뽑던 방식을 그대로 재현한다 (이스케이프된 \ 포함).
# ============================================================================
import fnmatch


class Result:
    """훅 1개의 실행 결과 — 원본 프로세스의 (exit code, stdout, stderr) 와 같은 의미."""

    __slots__ = ("rc", "out", "err")

    def __init__(self, rc: int = 0, out: str = "", err: str = "") -> None:
        self.rc = rc
        self.out = out
        self.err = err


class Spawn:
    """드물게만 타는 무거운 경로(git 커밋·외부 도구 호출) — 원본 스크립트를 그대로 실행한다.

    디스패처가 병렬로 띄우고 수거한다 (원본이 동시 실행이던 것과 동일).
    rel: 프로젝트 루트 기준 스크립트 경로 · args: 원본이 받던 인자 (settings 의 "$FILE" 등)
    """

    __slots__ = ("rel", "args")

    def __init__(self, rel: str, args: tuple = ()) -> None:
        self.rel = rel
        self.args = tuple(args)


def tool_name(ctx) -> str:
    return ctx.field("tool_name", "toolName")


def tool_input(ctx) -> dict:
    ti = ctx.payload.get("tool_input")
    return ti if isinstance(ti, dict) else {}


def tool_command(ctx) -> str:
    """실행할 명령 본문. 2026-11-15: 세 훅이 원시 JSON 에서 '"command":"[^"]*"' 로 뽑아, 명령 안의 첫 \\" 에서 잘렸다 —
    git commit 앞에 따옴표가 하나라도 있으면 커밋 검사(회귀 게이트)가 통째로 건너뛰어졌다. 파싱된 tool_input 이 정본,
    JSON 이 깨졌을 때만 옛 방식으로 뽑는다."""
    cmd = tool_input(ctx).get("command")
    if isinstance(cmd, str):
        return cmd
    m = grep_o_first(bash_cat(ctx.raw), r'"command"[ \t\r\f\v]*:[ \t\r\f\v]*"(?:[^"\x5c]|\x5c.)*"')
    if m is None:
        return ""
    m = re.sub(r'^"command"[ \t\r\f\v]*:[ \t\r\f\v]*"', "", m, count=1)
    return m[:-1] if m.endswith('"') else m


def bash_cat(raw: str) -> str:
    """INPUT=$(cat) — 끝의 개행만 제거."""
    return raw.rstrip("\n")


def bash_read(raw: str) -> str:
    """read -r -d '' INPUT — 앞뒤 IFS 공백(스페이스·탭·개행) 제거."""
    return raw.strip(" \t\n")


def bash_field(inp: str, key: str) -> str:
    """${INPUT#*"key":} → 앞 따옴표 제거 → 앞 ' "' 제거 → 첫 따옴표 이후 제거 (bash 내장 치환 체인)."""
    tag = '"%s":' % key
    i = inp.find(tag)
    v = inp[i + len(tag):] if i >= 0 else inp
    if v.startswith('"'):
        v = v[1:]
    if v.startswith(' "'):
        v = v[2:]
    j = v.find('"')
    return v[:j] if j >= 0 else v


def bash_basename(s: str) -> str:
    r"""Git Bash(msys) basename — / 와 \ 둘 다 구분자, 끝의 구분자 무시."""
    t = s.rstrip("/\\")
    if not t:
        return "/" if s else ""
    k = max(t.rfind("/"), t.rfind("\\"))
    return t[k + 1:]


def glob_any(s: str, *patterns: str) -> bool:
    """bash case 글롭 — * 는 / 도 매치."""
    return any(fnmatch.fnmatchcase(s, p) for p in patterns)


_WS = r"[ \t\r\f\v]"


def sed_json_value(inp: str, key: str):
    r"""echo $INPUT | sed -n 's/.*"key"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1."""
    rx = re.compile(r'.*"%s"%s*:%s*"([^"]*)"' % (key, _WS, _WS))
    for line in inp.split("\n"):
        m = rx.match(line)
        if m:
            return m.group(1)
    return None


def grep_o_first(inp: str, pattern: str):
    """grep -oE PATTERN | head -1 (줄 단위 · 첫 매치 전체 텍스트)."""
    rx = re.compile(pattern)
    for line in inp.split("\n"):
        m = rx.search(line)
        if m:
            return m.group(0)
    return None


def grep_key_value_a(inp: str, key: str) -> str:
    r"""grep -oE '"key"\s*:\s*"[^"]+' | head -1 | sed 's/.*"\([^"]*\)$/\1/' → 값 (없으면 빈 문자열)."""
    m = grep_o_first(inp, r'"%s"[ \t\r\f\v]*:[ \t\r\f\v]*"[^"]+' % key)
    if m is None:
        return ""
    return m[m.rfind('"') + 1:]


def grep_key_value_b(inp: str, key: str) -> str:
    r"""grep -oE '"key"[[:space:]]*:[[:space:]]*"[^"]+"' | head -1 | sed 's/.*"\([^"]*\)"$/\1/' → 값."""
    m = grep_o_first(inp, r'"%s"[ \t\r\f\v]*:[ \t\r\f\v]*"[^"]+"' % key)
    if m is None:
        return ""
    mm = re.match(r'.*"([^"]*)"$', m)
    return mm.group(1) if mm else m


def project_guard(ctx) -> bool:
    """[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] — 서브프로젝트 가드 (없으면 False)."""
    return ctx.has_plugins()


def ensure_dir(path) -> None:
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass


def project_path(ctx, *parts: str) -> str:
    """${CLAUDE_PROJECT_DIR:-$PWD}/... (환경변수 기준 — 훅 스크립트 위치 기준이 아님)."""
    return os.path.join(ctx.project_dir, *parts)


def root_path(*parts: str) -> str:
    """훅 스크립트 위치 기준 PROJECT_ROOT/... (원본의 $(dirname "$0")/../.. 와 동일)."""
    return os.path.join(str(ROOT), *parts)


def write_dispatch_log(path: str, lines: list, max_bytes: int = 1_000_000, keep: int = 3000) -> None:
    """디스패처 로그 append (크기 상한 초과 시 끝 N줄만 유지)."""
    try:
        ensure_dir(os.path.dirname(path))
        if os.path.exists(path) and os.path.getsize(path) > max_bytes:
            with open(path, "rb") as f:
                tail = f.read().splitlines()[-keep:]
            with open(path, "wb") as f:
                f.write(b"\n".join(tail) + b"\n")
        with open(path, "ab") as f:
            f.write(("\n".join(lines) + "\n").encode("utf-8", "replace"))
    except Exception:
        pass  # noqa: BLE001


_JQ = []


def has_jq() -> bool:
    """command -v jq — jq 가 있으면 원본 훅이 다른 분기(jq 파서)를 타므로, 그런 훅은 원본 스크립트로 위임한다.

    PATH 전체 탐색은 이 PC 에서 100~300ms 라 (보안 에이전트가 stat 마다 개입) PATH 문자열 해시로 결과를 파일에 캐시한다.
    PATH 가 바뀌면 (jq 설치 등) 해시가 달라져 다시 탐색한다.
    """
    if _JQ:
        return _JQ[0]
    import hashlib

    path_env = os.environ.get("PATH", "")
    key = hashlib.sha1(path_env.encode("utf-8", "replace")).hexdigest()[:16]
    cache = ROOT / ".claude" / "state" / "tool-dispatch-env.json"
    val = None
    try:
        d = json.loads(cache.read_text(encoding="utf-8"))
        if d.get("path_hash") == key:
            val = bool(d.get("jq"))
    except Exception:
        pass
    if val is None:
        import shutil

        val = shutil.which("jq") is not None
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"path_hash": key, "jq": val}), encoding="utf-8")
        except OSError:
            pass
    _JQ.append(val)
    return val


# ----------------------------------------------------------------------------
# 훅 입력(stdin JSON) 은 언제나 UTF-8 이다 (Claude Code 가 그렇게 보낸다).
# 2026-12-11: 종전엔 «원본 python 훅과 같은 결과» 를 내려고 일부러 시스템 인코딩(cp949) 으로 읽었다. 그 탓에
#   ① 한글이 섞인 위험 명령은 block_dangerous_bash 가 차단문을 만들다 인코딩 오류로 끝나 **막지 못하고 통과**시켰고
#   ② bash_commands.log 의 한글이 전부 깨져 나중에 무엇을 했는지 읽을 수 없었다. 되돌리지 말 것.
# ----------------------------------------------------------------------------
def py_child_encoding() -> str:
    """훅이 띄운 자식 python 의 출력 인코딩 (입력 해석에는 쓰지 않는다 · PYTHONIOENCODING > PYTHONUTF8 > 로케일)."""
    import locale

    enc = os.environ.get("PYTHONIOENCODING", "").split(":")[0].strip()
    if enc:
        return enc
    if os.environ.get("PYTHONUTF8") == "1":
        return "utf-8"
    return locale.getencoding()


def py_stdin_text(ctx) -> str:
    """훅 입력 글 (UTF-8). 시스템 인코딩으로 다시 읽지 않는다 — 위 설명 참고."""
    return ctx.raw


_TRACE_MOD = None


def trace_mod():
    """요청 추적 모듈 (scripts/lib/trace.py) — 한 번만 파일로 로드 · 실패 = None (§78 · 기록 실패가 훅을 막지 않음)."""
    global _TRACE_MOD
    if _TRACE_MOD is None:
        try:
            spec = importlib.util.spec_from_file_location("_hooks_trace", str(SCRIPTS_DIR / "lib" / "trace.py"))
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            _TRACE_MOD = m
        except Exception:  # noqa: BLE001
            _TRACE_MOD = False
    return _TRACE_MOD or None


def trace_emit(*a, **kw) -> str:
    m = trace_mod()
    if not m:
        return "none"
    try:
        return m.emit(*a, **kw)
    except Exception:  # noqa: BLE001
        return "none"


# ── R375 83차 수직 기능 2: 경험 검색 공통 판정 (inject_experience · lookup_history 정본 1곳) ──
_AI_TOKENS = {"claude", "codex", "gemini", "haiku", "grok", "gpt", "sonnet", "opus", "fable", "mythos", "unknown"}


def experience_evidence(problem, solution, files="", commands="", apply_count=0):
    """«검증된 경험» 으로 보여 줄 근거가 있나 → (bool, 사유). verified 깃발만으로 믿지 않는다 —
    종전 lookup_history 가 «3번 노출» 만으로 verified=1 로 올려(R344: 조회 수 = 노출 수) 붙여 넣은 원문·모델 이름 나열뿐인 기록이
    검증완료로 매 프롬프트 주입됐다 (실측: 상위 verified 5건 전부 해결책이 'claude | codex …')."""
    p = (problem or "").lstrip()
    s = (solution or "").strip()
    if "<pasted_content" in p[:400]:
        return False, "문제가 붙여 넣은 원문"
    toks = [t for t in re.split(r"[\s|,·/]+", s.lower()) if t]
    if not toks or all(t in _AI_TOKENS for t in toks):
        return False, "해결책 내용 없음(모델 이름 나열)"
    if not ((files or "").strip() or (commands or "").strip() or int(apply_count or 0) > 0):
        return False, "적용 근거 없음(파일·명령·적용 기록)"
    return True, ""


_OUTCOME_CACHE: dict = {}


def content_fingerprint(solution, files="", commands="") -> str:
    """87차: 해결책 판(내용) 지문 — 같은 문제의 다른 해결책이 과거 검증·성공 기록을 물려받지 않게 판별 (운영 스키마 변경 없이)."""
    import hashlib
    raw = "\x1f".join(((solution or "").strip(), (files or "").strip(), (commands or "").strip()))
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:12]


def experience_outcomes(eid, path=None) -> list:
    """87차: 재사용 결과 기록(mark-applied.py --result success|fail --evidence …) — 해결책 id 의 결과 목록 (오래된 순).
    한 줄 JSON = {id, fingerprint, result, session_id, origin_session, evidence, ts} · 깨진 줄은 무시 · 파일 수정 시각으로 캐시."""
    p = Path(path) if path else ROOT / ".claude" / "state" / "experience-outcomes.jsonl"   # ROOT 를 호출 때 읽음 (시험 격리)
    try:
        st = p.stat()
    except OSError:
        return []
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _OUTCOME_CACHE.get("key") != key:
        by: dict = {}
        try:
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("id") is not None:
                    by.setdefault(str(d["id"]), []).append(d)
        except OSError:
            return []
        _OUTCOME_CACHE.clear()
        _OUTCOME_CACHE.update(key=key, by=by)
    return list(_OUTCOME_CACHE["by"].get(str(eid), []))


_APPROVAL_CACHE: dict = {}
_SHA_RX = re.compile(r"(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])")


def independent_approvals(path=None) -> list:
    """8785569513028f8d: 독립 검토자(ChatGPT) 승인 정본 = 원장 .ai-collab/state.json 의 review_approvals (ai-collab-report.py
    _run_approvals 만 기록 · 구조화 원격 승인 신호) — Claude 가 근거 문자열로 남기는 수동 완료(review_items_done 단독)는 독립 승인이 아니다.
    유효기간 = 그 key 가 지금도 완료(review_items_done · 같은 rid)이고 승인 세대(gen) == 현재 재개 세대(review_items_gen) 일 때만
    (review-item-reopen 으로 다시 열리면 이전 승인 무효 · 원장에는 이력 보존). 파일 없음·깨짐 = 빈 목록(승인 없음 = fail-closed).
    반환 [{key, rid, evidence_sha, commit, at, gen}] · 파일 수정 시각으로 캐시 · 읽기 전용."""
    p = Path(path) if path else ROOT / ".ai-collab" / "state.json"   # ROOT 를 호출 때 읽음 (시험 격리)
    try:
        st_ = p.stat()
    except OSError:
        return []
    key = (str(p), st_.st_mtime_ns, st_.st_size)
    if _APPROVAL_CACHE.get("key") == key:
        return list(_APPROVAL_CACHE["val"])
    try:
        st = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    done = st.get("review_items_done") or {}
    gens = st.get("review_items_gen") or {}
    out = []
    for a in st.get("review_approvals") or []:
        if not isinstance(a, dict):
            continue
        k, rid = str(a.get("key") or ""), str(a.get("rid") or "")
        sha = str(a.get("evidence_sha") or "").lower()
        d = done.get(k)
        if not k or not _SHA_RX.fullmatch(sha or "-") or not isinstance(d, dict) or str(d.get("rid") or "") != rid:
            continue                                    # 재개(완료 해제)·다른 요청·증거 SHA 없음 = 승인 무효
        if int(a.get("gen") or 0) != int(gens.get(k) or 0):
            continue                                    # 재개 세대가 바뀐 뒤의 옛 승인
        out.append({"key": k, "rid": rid, "evidence_sha": sha, "commit": str(a.get("commit") or "").lower(),
                    "at": str(a.get("at") or ""), "gen": int(a.get("gen") or 0)})
    _APPROVAL_CACHE.clear()
    _APPROVAL_CACHE.update(key=key, val=out)
    return list(out)


def experience_approval(solution, files="", commands="", outcomes=None, approvals=None):
    """해결책이 독립 승인된 커밋에 묶였나 → 승인 dict 또는 None.
    근거 묶음 = ① 명령 칸 SHA(save_solution 자동 캡처 'commits <SHA,…>' = 이 세션이 쓴 해시와 일치 확인된 커밋) ② 이 판의 success
    결과 근거(mark-applied --evidence)마다의 SHA. 해결책 칸의 자유 글 SHA 는 쓰지 않는다 (수동 등재 글 = 주장일 뿐).
    어느 한 묶음의 SHA **전부**가 승인 evidence_sha(검토자가 대조한 커밋 · 접두 일치)일 때만 연결 — 세션 커밋 15개 중 1개만
    다른 key 로 승인된 경우(12-14 운영 DB #2042 실측)를 승인으로 올리지 않는다. key 이름·검토 파일 커밋(commit)·문제 문장 언급은
    연결 아님 (문제 문장 = 사용자·검토자 지시 원문이라 «승인된 해결» 의 근거가 아니다)."""
    if approvals is None:
        approvals = independent_approvals()
    if not approvals:
        return None
    fp = content_fingerprint(solution, files, commands)
    groups = [set(_SHA_RX.findall((commands or "").lower()))]
    groups += [set(_SHA_RX.findall(str(o.get("evidence") or "").lower())) for o in (outcomes or [])
               if o.get("fingerprint") == fp and o.get("result") == "success"]

    def _hit(h):
        return next((a for a in approvals if (a.get("evidence_sha") or "").startswith(h)
                     or h.startswith(a.get("evidence_sha") or "\x00")), None)
    for g in groups:
        hits = [_hit(h) for h in g]
        if g and all(hits):
            return hits[0]
    return None


def experience_tier(verified, problem, solution, files="", commands="", apply_count=0, exp_type=None,
                    eid=None, origin_session=None, outcomes=None, approvals=None):
    """표시 등급 정본 (84차 → 87차 → 8785569513028f8d 검토 반영).

    None      = 붙여 넣은 원문·모델 이름 나열 (노출 X · CORE/PROMOTED 승격이어도)
    verified  = 근거 + **독립 검토자 승인** — 해결책의 커밋 SHA 가 원장 review_approvals(유효 세대) 의 evidence_sha 와 같고
                이 판(content_fingerprint)의 가장 최근 재사용 결과가 fail 이 아닐 때만 (8785: «독립 승인된 사실만 학습»).
                다른 Claude 세션의 성공 기록(mark-applied)도 자기 보고라 단독으로는 검증완료가 아니다 (→ evidence).
                verified 깃발(수동 manual 포함)·apply_count(적용 횟수 ≠ 성공)·승격(experience_type)만으로도 아니다.
    evidence  = 근거(파일·명령·적용 기록)는 있으나 독립 승인 없음 = «근거 있는 후보» (다른 세션 성공 기록 포함)
    candidate = 근거 없음 · 또는 가장 최근 재사용 결과가 fail (반례)
    outcomes 를 주지 않으면 eid 로 experience-outcomes.jsonl 에서, approvals 를 주지 않으면 원장에서 읽는다."""
    ok, why = experience_evidence(problem, solution, files, commands, apply_count)
    if why in ("문제가 붙여 넣은 원문", "해결책 내용 없음(모델 이름 나열)"):
        return None
    if outcomes is None:
        outcomes = experience_outcomes(eid) if eid is not None else []
    fp = content_fingerprint(solution, files, commands)
    mine = [o for o in outcomes if o.get("fingerprint") == fp and o.get("result") in ("success", "fail")]
    if mine and mine[-1].get("result") == "fail":
        return "candidate"
    if ok and experience_approval(solution, files, commands, mine, approvals) is not None:
        return "verified"
    if ok:
        return "evidence"
    return "candidate"


def project_markers(current_project):
    """프로젝트 격리 marker — 현재 프로젝트 폴더 이름 + 등록된 전파 대상(.claude/state/merge-targets.txt)·kit 이름에서 동적으로
    (종전: ifrs·icmai·orchestration 제품 이름 하드코딩). 반환 (own, others) — 소문자 이름 집합."""
    names = set()
    try:
        for ln in (ROOT / ".claude" / "state" / "merge-targets.txt").read_text(encoding="utf-8-sig", errors="replace").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                names.add(Path(ln).name.lower())
    except OSError:
        pass
    names.add(ROOT.name.lower())

    def _forms(n: str) -> set:                       # 이름 + 끝 버전 꼬리(_v1·-2 등)를 뗀 형태 (기록에는 짧은 이름으로 남는 경우)
        base = re.sub(r"[_\-]?v?\d+$", "", n)
        return {n, base} if base and len(base) >= 3 else {n}
    own = _forms(Path(str(current_project)).name.lower()) if current_project else set()
    own.discard("")
    others = set()
    for n in names:
        if n and n not in own:
            others |= _forms(n)
    return own, others - own


# 12-24 감사 #2 (보안): 승인 근거(사람이 친 /approve·승인어·위임)는 세션 기록 파일에서 읽는다 → 그 파일을 도구로 고치거나
#   덧붙이면 Claude 가 사람 입력을 위조할 수 있다. 세션 기록 경로 판정 정본 1곳 (Write/Edit = session_write_guard ·
#   Bash/PowerShell = approval_gate_detect 가 같이 쓴다).
_TRANSCRIPT_DIR_RE = re.compile(r"(?i)[\\/]\.claude[^\\/]*[\\/]projects[\\/]")


# 12-24 위임 모드 보완: 승인어 해시 파일 = 위임 모드를 켜는 열쇠 → 도구 쓰기·삭제·이름 바꾸기 고정 차단 대상
_APPROVAL_SECRET_NAMES = ("approval-word.sha256",)


def is_approval_secret_path(path: str) -> bool:
    """path 의 파일 이름이 승인어 해시 파일인가 (폴더·대소문자·따옴표·구분자 무관)."""
    t = str(path or "").strip().strip("\"'").replace("\\", "/").rstrip("/")
    return bool(t) and t.rsplit("/", 1)[-1].lower() in _APPROVAL_SECRET_NAMES


def is_session_transcript_path(path: str, transcript: str = "") -> bool:
    """path 가 Claude Code 세션 기록(…/.claude*/projects/…/*.jsonl · 하위 작업 기록 포함) 이거나 이번 세션 기록 폴더 안인가."""
    if not path:
        return False
    p = os.path.normcase(os.path.normpath(str(path).replace("/", os.sep)))
    if transcript:
        t = os.path.normcase(os.path.normpath(str(transcript).replace("/", os.sep)))
        stem = os.path.splitext(t)[0]
        if p == t or p.startswith(stem + os.sep):
            return True
    return bool(_TRANSCRIPT_DIR_RE.search(str(path))) and str(path).lower().endswith(".jsonl")


def state_db_names() -> tuple:
    """상태 DB 파일의 (지금 이름, 바뀔 이름) — 정본 lib/orch_names.PHYSICAL (12-29 4a1c8d29: 훅이 이름을 직접 적어 두면 이름을 바꾼 뒤 조용히 «DB 없음» 이 된다)."""
    lib = str(SCRIPTS_DIR / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    try:
        from orch_names import PHYSICAL
        return PHYSICAL["state_db"]["current"], PHYSICAL["state_db"]["target"]
    except ImportError:      # lib 없이 훅만 복사된 곳
        return "orca.db", "orch.db"


def state_db_file(root) -> str:
    return os.path.join(str(root), ".claude", "state", state_db_names()[0])
