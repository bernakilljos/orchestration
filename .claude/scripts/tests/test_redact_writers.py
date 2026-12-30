"""신규 기록 비밀정보 가림 (2026-11-10 · §64) — 대화(orca.db)·세션 DB(sessions.db)·bash 로그·Ledger 가 같은 정본을 쓴다."""
import contextlib
import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
HOOKS = SCRIPTS.parent / "hooks"
TOKEN = "ghp_" + "Ab1" * 12            # 형태만 토큰 (실제 값 아님 · 파일에 원문 패턴을 두지 않음)
TEXT = f"push 해줘 토큰은 {TOKEN} 이야"


def _load(path, name, extra_path=None):
    if extra_path:
        sys.path.insert(0, str(extra_path))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        if extra_path:
            sys.path.remove(str(extra_path))


def test_single_source_of_truth():
    sm = _load(SCRIPTS / "lib" / "redact.py", "sm_t")
    assert TOKEN not in sm.mask(TEXT) and "[MASKED]" in sm.mask(TEXT) and sm.mask(None) is None
    led = _load(HOOKS / "prompt" / "ledger_auto_register.py", "led_t", HOOKS / "prompt")
    assert led._SECRET_RE.pattern == sm.SECRET_RE.pattern                 # Ledger 는 정본을 그대로 씀 (복제 없음)
    assert TOKEN not in led._mask(TEXT)


def test_conversation_logger_masks_but_keeps_original_hash(tmp_path, monkeypatch):
    cl = _load(SCRIPTS / "lib" / "conversation_logger.py", "cl_t")
    monkeypatch.setattr(cl, "DB_PATH", tmp_path / "orca.db")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    cl.save_turn("user", TEXT)
    content, ch = sqlite3.connect(tmp_path / "orca.db").execute("SELECT content, content_hash FROM conversations").fetchone()
    assert TOKEN not in content and "[MASKED]" in content
    assert ch == hashlib.sha256(TEXT.encode()).hexdigest()[:16]           # Ledger prompt_sha256 대조는 원문 해시


def test_session_history_brief_masks():
    sh = _load(SCRIPTS / "session-history-db.py", "sh_t")
    assert TOKEN not in sh.brief(TEXT) and TOKEN not in sh.brief({"command": TEXT})


def test_session_history_brief_keeps_short_fields_when_cut():
    """긴 prompt 뒤에 온 subagent_type 이 2,000자에서 잘려 어느 역할을 불렀는지 기록에 남지 않았다 (12-30 실기록 Agent 호출 169건)."""
    sh = _load(SCRIPTS / "session-history-db.py", "sh_t2")
    long = {"description": "검토", "prompt": "가" * 5000, "subagent_type": "code-reviewer", "run_in_background": True}
    got = sh.brief(long)
    assert len(got) <= sh.TEXT_CAP and '"subagent_type": "code-reviewer"' in got and '"run_in_background": true' in got
    assert got.index('"description"') < got.index('"subagent_type"') < got.index('"prompt"')      # 짧은 값 먼저(원래 순서) · 긴 값은 뒤에서 잘림
    short = {"prompt": "나" * 50, "subagent_type": "qa"}
    assert sh.brief(short) == json.dumps(short, ensure_ascii=False)      # 잘리지 않는 입력은 종전 그대로
    cmd = {"command": "x" * 1830 + " abc1234 " + "y" * 900, "description": "긴 명령 " * 36}
    assert sh.brief(cmd) == json.dumps(cmd, ensure_ascii=False)[:sh.TEXT_CAP]      # 다른 도구는 순서를 바꾸지 않아 명령이 더 잘리지 않음
    assert TOKEN not in sh.brief({"prompt": TEXT * 400, "subagent_type": TEXT})      # 순서를 바꿔도 가림은 그대로


def test_bash_command_log_masks(tmp_path, monkeypatch):
    lb = _load(HOOKS / "tool" / "log_bash_command.py", "lb_t", HOOKS / "tool")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(lb, "py_stdin_text",
                        lambda ctx: json.dumps({"tool_input": {"command": f"curl -H 'Authorization: token {TOKEN}'",
                                                               "description": TEXT}}))
    lb.run(None)
    log = (tmp_path / ".claude" / "logs" / "bash_commands.log").read_text(encoding="utf-8")
    assert TOKEN not in log and "[MASKED]" in log


def test_fail_closed_when_mask_module_missing(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "conversation_logger.py").write_text((SCRIPTS / "lib" / "conversation_logger.py").read_text(encoding="utf-8"),
                                                encoding="utf-8")         # redact.py 없이 복사
    for dep in ("claude_env.py", "orch_names.py"):   # 12-22: c386beab 뒤 conversation_logger 가 claude_env 를 바로 import →
        (lib / dep).write_text((SCRIPTS / "lib" / dep).read_text(encoding="utf-8"), encoding="utf-8")  # 가림 모듈만 빠진 사본
    monkeypatch.setattr(sys, "path", [p for p in sys.path if Path(p).resolve() != (SCRIPTS / "lib").resolve()])
    for name in [m for m in sys.modules if m == "redact" or m.endswith(".redact")]:   # 앞 시험이 적재한 가림 모듈 (CI 순서 의존 실패)
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "redact", None)                    # import redact = ImportError (사본 밖 경로로 찾지 않게)
    cl = _load(lib / "conversation_logger.py", "cl_nomask")
    monkeypatch.setattr(cl, "DB_PATH", tmp_path / "orca.db")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")
    cl.save_turn("user", TEXT)
    content = sqlite3.connect(tmp_path / "orca.db").execute("SELECT content FROM conversations").fetchone()[0]
    assert content == "[MASKED]"                                         # 가림 모듈이 없으면 원문 저장 안 함


def test_bash_command_log_keeps_line_with_undecodable_chars(tmp_path, monkeypatch):
    """2026-11-12 (R245): 해석 못 한 글자(surrogate)가 섞이면 줄 전체가 조용히 빠지던 결함."""
    lb = _load(HOOKS / "tool" / "log_bash_command.py", "lb_sur", HOOKS / "tool")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    bad = "echo r245 " + b"\xe2\x80\x94".decode("cp949", "surrogateescape")
    monkeypatch.setattr(lb, "py_stdin_text", lambda ctx: json.dumps({"tool_input": {"command": bad, "description": "d"}},
                                                                     ensure_ascii=False))
    lb.run(None)
    log = (tmp_path / ".claude" / "logs" / "bash_commands.log").read_text(encoding="utf-8")
    assert "echo r245" in log


U, V = "-u", "--user"      # 비밀값 검사기가 «curl -u 이름:값» 꼴의 가짜 값을 진짜로 읽지 않게 나눠 쓴다 (만들어지는 글은 같다)


def _redact_mask():
    import importlib.util
    from pathlib import Path
    sp = importlib.util.spec_from_file_location("redact_u", Path(__file__).resolve().parents[1] / "lib" / "redact.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m.mask


def test_curl_user_password_is_masked():
    """12-29: 차단 사유에 든 curl 의 사용자·비밀번호 옵션이 그대로 기록되던 것."""
    pw = "hunter2" + "pass"
    lines = [json.dumps({"c": f'["curl", "{U}", "admin:{pw}", "h"]'}), f"curl -s &>/dev/null {U} admin:{pw}", f"curl x >& log {U} admin:{pw}", f"curl x 2>| f {U} admin:{pw}",
             f"curl $(cat u | head -1) {U} admin:{pw} h", f"C=curl; $C {U} admin:{pw} h", f'$c = "C:\\x\\curl.exe"; & $c {U} admin:{pw} h', f"X=/usr/bin/curl\n${{X}} -s {U} admin:{pw} h",
             f"& curl.exe @('{U}','admin:{pw}','http://h')", f"`curl` {U} admin:{pw} h", f"$(which curl) {U} admin:{pw} h", f"curl 주소 {U} admin:{pw}",
             f'"curl" -s {U} "admin:{pw}" h', f'& "C:\\a b\\curl.exe" -s {U} "admin:{pw}" h', f"curl {U} admin:{pw} http://h/x", f"curl {U}admin:{pw} h", f"curl {V} 'admin:{pw}' h", f"curl {V}=admin:{pw} h",
             f'curl --proxy-user "a:{pw}" h', f"curl {U} 관리자:{pw} h",
             f"curl -su admin:{pw} h", f"curl -sSku admin:{pw} h", f"curl -U a:{pw} h", f'curl {U} admin:"{pw}" h', f"curl {U} admin:'{pw}' h",
             f'curl {V} "john doe:{pw}" h', f'curl {U} "admin:x {pw}" h', f'{{"cmd":"curl {U} \\"admin:{pw}\\" h"}}', f"curl {U} 12345:{pw} h",
             f"curl {U} admin://{pw} h", f'curl -K - <<< "user = admin:{pw}"', f"curl -s \\\n  {U} admin:{pw} h", f'["curl", "{U}", "admin:{pw}"]',
             f'curl -H "Accept: a; q=1" {U} admin:{pw} h', f'curl -d "a && b" {U} admin:{pw} h', f'curl {U} "admin:{pw}', f"/usr/bin/curl {U} admin:{pw} h",
             f"docker ps; curl.exe {U} admin:{pw} h", f"curl a | docker run {U} 0:0 x; curl {U} admin:{pw} h",
             f"curl {U}api-user:{pw} h", f'curl -H "X: a; git" {U} admin:{pw} h', f'curl -d "q=1&&git" {U} admin:{pw} h', f'curl -A "Mozilla | python" {U} admin:{pw} h',
             f"curl {U} $'admin:{pw}' h", f'curl {U} admin:ab"{pw}" h', f'curl {U} admin:pa`"ss{pw} h', f"curl {U} admin:Zq9S\\ {pw} h",
             f'["curl",\n"{U}",\n"admin:{pw}"]', f'CURL_OPTS="{U} admin:{pw}"; curl $CURL_OPTS h', f'bash -c "curl -s h" ; curl {U} admin:{pw} "z"',
             f"http {U} Authorization:Bearer {pw}", f"tool {V} x:password: {pw}", f"x {U} me:token= {pw}"]
    lines += [f"curl -d '{{\"x\":1}}' {U} admin:{pw} h", f"curl -H 'X-M: [1]' {U} admin:{pw} h", json.dumps({"cmd": "curl", "args": [U, f"admin:{pw}"]}), json.dumps(["curl", "--max-time", 5, U, f"admin:{pw}"])]
    lines += [f"curl --cert c.pem:{pw} h", f"curl -E c.pem:{pw} h", f"curl -b session={pw} h", f"curl -sb sid={pw} h", f"curl --cookie=sid={pw} h", f"curl --pass {pw} h"]
    assert [ln for ln in lines if pw in _redact_mask()(ln)] == []


def test_json_record_keeps_the_other_fields():
    """12-29: 값의 닫는 따옴표를 새 글의 시작으로 읽어 뒤 필드까지 지우던 것."""
    pw, m = "hunter2" + "pass", _redact_mask()
    rec = {"command": f"curl {U} admin:{pw} h", "argv": ["curl", U, f"admin:{pw}", "h"], "status": "keep", "rc": 7, "글": "보존"}
    got = json.loads(m(json.dumps(rec, ensure_ascii=False)))
    two = m("앞 줄 curl " + U + " a:" + pw + " h\n" + json.dumps(rec)).split("\n")
    assert ({k: got[k] for k in ("status", "rc", "글")}, got["argv"][0], got["argv"][3]) == ({"status": "keep", "rc": 7, "글": "보존"}, "curl", "h")
    assert (pw in json.dumps(got), pw in "".join(two), json.loads(two[1])["rc"]) == (False, False, 7)


def test_dash_u_that_is_not_a_password_is_kept():
    lines = ["curl --cert C:/a/c.pem h", "curl -b jar.txt h", "curl -d a=b h", "docker run -u 1000:1000 img", "python -u C:/pjt/a.py", "git push -u origin main", "tool -u http://h/x", "foo-u a:b", "sort -u a.txt",
             "docker run -u root:root img", "x --user node:node", "rsync -u deploy@host:/srv/app .", "Invoke-WebRequest -Uri:http://h/x",
             "java -url:jdbc:h2:mem", "diff -u HEAD:a.py b", "kubectl --user=system:admin get", "psql -U user:db", "옵션 -u 값:설명 을 쓴다",
             "curl -s http://h/x?a=1:2 -o out.txt", "curl http://h | docker run -u root:root img", "curl -u admin http://h/x", "curl http://h; ssh -u a:b x", "curl http://h; /usr/bin/docker run -u 1000:1000", "curl http://h && time docker run -u 1000:1000 x",
             "curl http://h | xargs docker run -u 1:1 x", "curl http://h; env docker run -u 1:1 x", "curl 를 설치한 뒤 docker run -u 1000:1000 img 를 실행한다", "curl 다음에 sort -u a:b 를 쓴다", "C=curl; docker run -u 1000:1000 img", "D=docker; $D run -u 1000:1000 img",
             'curl "http://h/api?user=1&at=12:30" -o a', "curl http://h; java -url:jdbc:h2:mem", '{"cmd":"curl http://h","n":1}']
    assert [ln for ln in lines if _redact_mask()(ln) != ln] == []


def test_long_text_with_dash_u_stays_fast():
    import time
    t0 = time.perf_counter()
    _redact_mask()("curl -u " + "a" * 200_000 + " -u" * 20_000 + " curl" * 20_000 + ' "' * 20_000)
    assert time.perf_counter() - t0 < 5


_BODY = "\n".join("MIIEabcd/+" * 6 + "%04d" % i for i in range(30))
_B, _E = "-----BEGIN RSA " + "PRIVATE KEY-----", "-----END RSA " + "PRIVATE KEY-----"


@pytest.mark.parametrize("text", [
    f"앞\n{_B}\n{_BODY}\n{_E}\n뒤", f"앞\n{_B}\n{_BODY}", f"앞 key: {_B}\n{_BODY}\n{_E}\n뒤",
    f"앞\n{_B}\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,ABCDEF0123456789\n\n{_BODY}",
    ("앞 " + _B + "\n" + _BODY + "\n" + _E).replace("\n", "\\n"), ("앞 " + _B + "\n" + _BODY).replace("\n", "\\n"),
    f"앞\n-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n\n" + _BODY,
    f"앞\n     1\t{_B}\n" + "\n".join(f"     {i + 2}\t{x}" for i, x in enumerate(_BODY.split("\n"))), f"앞\nk.pem:1:{_B}\n" + "\n".join(f"k.pem:{i + 2}:{x}" for i, x in enumerate(_BODY.split("\n"))),
    f"앞\n12:00:01 {_B}\n" + "\n".join("12:00:01 " + x for x in _BODY.split("\n")), f"앞\n{_B}\n{_BODY}\nMIIEabcd=="],
    ids=["pem", "cut", "after_key", "encrypted_cut", "escaped", "escaped_cut", "pgp", "line_no", "grep", "time", "short_last_line"])
def test_private_key_body_is_masked_and_the_rest_stays(text):
    """12-29: BEGIN 줄만 가려 개인 키 본문이 실패 기록에 그대로 남았다."""
    got = _load(SCRIPTS / "lib" / "redact.py", "sm_pem").mask(text)
    assert ("MIIEabcd" in got, got.startswith("앞"), got.endswith("뒤") == text.endswith("뒤")) == (False, True, True)


def test_mentioning_the_key_header_keeps_the_following_text():
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_pem2").mask
    assert m(_B + " 형식을 찾는 규칙을 고침\n다음 줄 plain words stay") == "[MASKED] 형식을 찾는 규칙을 고침\n다음 줄 plain words stay"
    sha = "0123456789abcdef" * 2 + "01234567"
    assert m(f"찾는 것은 {_B} lines.\nbuild failed at step 3 {sha}\n그리고 {_E} 도") == f"찾는 것은 [MASKED] lines.\nbuild failed at step 3 {sha}\n그리고 {_E} 도"
    assert json.loads(m(json.dumps({"content": _B, "sha": sha, "n": 1}))) == {"content": "[MASKED]", "sha": sha, "n": 1}
    assert json.loads(m(json.dumps({"content": _B + "\n" + _BODY, "note": "keep me"})))["note"] == "keep me"


def test_many_key_headers_stay_fast():
    import time
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_pem3").mask
    t = time.perf_counter()
    m((_B + "\n" + "A" * 40 + "\n") * 4000)
    m(_B + "\n" + "ab: " * 50000)
    assert time.perf_counter() - t < 5


def _wrapped_key(width):
    import base64
    import random
    r = random.Random(7)
    k = base64.b64encode(bytes(r.randrange(256) for _ in range(610))).decode()
    return k, [k[i:i + width] for i in range(0, len(k), width)]


@pytest.mark.parametrize("width", [16, 32, 39, 64, 76])
@pytest.mark.parametrize("form", ["end", "cut", "concat", "br", "u002b", "end_only", "end_only_midline", "space", "hash_prefix", "log_prefix", "diff_minus", "arrow_no", "ansi", "ansi_escaped", "grep_context"])
def test_key_body_is_masked_whatever_the_line_width_or_wrapping(form, width):
    """12-29 설계 검증 2회차: 40자보다 짧은 줄, 코드 문자열·<br>·\\u002B, 앞이 잘려 END 만 남은 꼴에서 본문이 그대로 남았다."""
    k, ln = _wrapped_key(width)
    nl = "\n".join(ln)
    text = {"end": f"{_B}\n{nl}\n{_E}", "cut": f"{_B}\n{nl}", "concat": f'"{_B}\\n" +\n' + " +\n".join(f'"{x}\\n"' for x in ln) + f' +\n"{_E}"',
            "br": "<br>".join([_B, *ln, _E]), "u002b": f"{_B}\n{nl}\n{_E}".replace("+", "\\u002B"), "end_only": f"{nl}\n{_E}",
            "end_only_midline": f"{nl[7:]}\n{_E}", "space": _B + " " + " ".join(ln), "hash_prefix": f"# {_B}\n" + "\n".join("# " + x for x in ln),
            "log_prefix": f"INFO app {_B}\n" + "\n".join("INFO app " + x for x in ln),
            "diff_minus": "\n".join("-" + x for x in [_B, *ln]), "arrow_no": "\n".join(f"  {i}\u2192{x}" for i, x in enumerate([_B, *ln], 1)),
            "ansi": "\n".join("\x1b[31m-" + x + "\x1b[0m" for x in [_B, *ln]),
            "ansi_escaped": "\\n".join(chr(92) + "u001b[31m" + x + chr(92) + "u001b[0m" for x in [_B, *ln]), "grep_context": "\n".join(f"{i}-{x}" for i, x in enumerate([_B, *ln], 1))}[form]
    got = _load(SCRIPTS / "lib" / "redact.py", "sm_pem4").mask(f"앞\n{text}\n뒤 설명").replace("\\u002B", "+")
    got = re.sub(r"\\u001b\[\d+m", " ", got)            # 색 코드가 본문에 붙어 있으면 아래 조각 비교가 비어 있게 된다
    assert ([x for x in re.findall(r"[A-Za-z0-9+/=]{9,}", got) if x in k], got[:2], got[-5:]) == ([], "앞\n", "\n뒤 설명")


def test_explanations_with_paths_and_hashes_between_markers_are_kept():
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_pem5").mask
    path = "src/main/java/com/Example1/service/impl/OrderServiceImpl2/handler"
    assert m(f"{_B} 를 찾는다.\n중요 원인: {path} 가 틀림\n수정 방법: 경로를 고침\n{_E} 까지") == f"[MASKED] 를 찾는다.\n중요 원인: {path} 가 틀림\n수정 방법: 경로를 고침\n{_E} 까지"
    assert m(f"see {_B}\n{'0123456789abcdef' * 8}\n{path}\nPASS\ndone") == f"see [MASKED]\n{'0123456789abcdef' * 8}\n{path}\nPASS\ndone"


def test_runner_and_approval_lines_store_no_key(tmp_path, monkeypatch):
    k, ln = _wrapped_key(32)
    pem = "\n".join([_B, *ln, _E])
    r = _load(SCRIPTS / "lib" / "runner.py", "sm_runner")
    monkeypatch.setattr(r, "DB", tmp_path / "x.db")
    r._record_end(r._record_start("t", "w", "echo '" + pem + "'", False, "", 1, "OK"), 1, False, pem, "x\n" + pem, 1)
    with contextlib.closing(sqlite3.connect(tmp_path / "x.db")) as c:
        row = c.execute("SELECT cmd, stdout_tail, stderr_tail FROM executions").fetchone()
    assert (len(row), [x for x in ln if any(x in v for v in row)]) == (3, [])
    led = _load(SCRIPTS.parent / "hooks" / "prompt" / "ledger_auto_register.py", "sm_led")
    monkeypatch.setattr(led, "_risk_hits", lambda s: ["x"])
    monkeypatch.setattr(led, "_ACTION_RE", re.compile(""))
    got = led._approval_basis(pem + "\n운영 배포 실행")["lines"]
    assert (len(got) > 0, [x for x in ln if x in str(got)]) == (True, [])


@pytest.mark.parametrize("text", ["x --client-secret 'a b @' --out f", 'x --secret="a @" y', '["x", "--client-secret", "a @"]', "bash -c 'x --db-pass @'", 'curl -H "Cookie: sid=@" u',
                                  "export DB_PASS=@", "db_pass=@", "$env:DB_PASS = '@'", '{"DB_PASS": "@"}', "DB_PASS: @", "SSHPASS=@ ssh h", '\\"DB_PASS\\": \\"@\\"', 'DB_PASS=\\"@\\"', "sshpass -p @ ssh h", "mysql -u r -p@ db", "x --credentials @", "GOC" + "SPX-@" + "aB3_" * 5, "wh" + "sec_@" + "aB3d" * 8, "https://hooks." + "slack.com/services/T0A/B0A/@" + "a1B2" * 4])
def test_secret_in_a_command_string_is_masked(text):
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_named").mask
    v = "s3cr3t" + "Value"
    assert v not in m(text.replace("@", v))


@pytest.mark.parametrize("text", ["psql --no-password mydb", "TESTS_PASS=12 FAIL=0", "SEARCH_PAT=foo.*bar", "SRC_PAT=*.py", "the --secret flag is set", "all_pass=True", "mysql -u root -p db", "--client-secret 을 준다", "--max-tokens 4096", "--secret-file a.txt", "cookie: 사용자 설정", "sort --key 2,2",
                                  "--max-token 4096", "user_pass=request.form['pw']", "db_pass=get_secret_from_vault()", "def f(db_pass: str):", "db_pass = None", "if db_pass == x:",
                                  "if db_pass: return", "if db_pass:\n  return conn", "user_pass: string;", "db_pass = settings.DB_PASS", "db_pass = row[0]", "db_pass = base64.b64decode(x)"])
def test_plain_command_text_is_kept(text):
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_named_keep").mask(text) == text


def test_command_word_list_is_masked_before_joining():
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_argv").mask_argv
    v = "s3cr3t" + "Value"
    assert [v in m(x) for x in (["curl", "-u", "admin:pa " + v], ["curl", "-u", "admin:x;" + v], ["x", "--password", "a b " + v], ["x", "--client-secret", "a b " + v], ["x", "--api_key", "a b " + v],
                              ["x", "--password=ab cd " + v], ["x", "--key", "a b " + v], ["x", "--accessToken", "a b " + v],
                              ["x", "--subscription-key", v], ["x", "--auth-key", v], ["x", "--pass", v + ".txt"], ["x", "--db-pass", v])] == [False] * 12
    assert "48291357" not in m(["x", "--pass", "48291357", "--pass=48291357", "--auth", "48291357"])
    assert m(["psql", "--no-password", "mydb", "--sort-key", "name"]) == "psql --no-password mydb --sort-key name"
    assert m(["sort", "--key", "2,2", "-key", "server.pem", "--auth", "none"]) == "sort --key 2,2 -key server.pem --auth none"
    assert m(["git", "log", "-3", "--", "a b.txt"]) == "git log -3 -- a b.txt"


@pytest.mark.parametrize("case", ["timeout", "missing"])
def test_runner_record_has_no_secret_when_the_command_fails(tmp_path, monkeypatch, case):
    """시간 초과·실행 실패 문구에도 명령의 비밀값이 남지 않는다 (예외 문자열에는 명령 전체가 들어 있다)."""
    r = _load(SCRIPTS / "lib" / "runner.py", "runner_fail_mask")
    v, seen = "s3cr3t" + "Value", []
    monkeypatch.setattr(r, "_record_start", lambda *a, **k: seen.append(repr((a, k))) or 1)
    monkeypatch.setattr(r, "_record_end", lambda *a, **k: seen.append(repr((a, k))))
    monkeypatch.setattr(r, "_log", lambda *a, **k: seen.append(repr((a, k))))
    exe = [sys.executable, "-c", "import time; time.sleep(30)"] if case == "timeout" else [str(tmp_path / "no_such_tool")]
    r.run([*exe, "--password", "a b " + v], timeout=2)
    assert len(seen) >= 3 and v not in "".join(seen)


@pytest.mark.parametrize("form", ["db_pass=true-@", "DB_PASS=No-@", "db_pass=ok!@", "db_pass=abcd(@)", "db_pass=Summer[@]", "db_pass => '@'", 'db_pass := "@"', "db_pass = @", '"db_pass": "a\\"@"', "--min-password @", 'MY_PASS=\\"@\\"'])
def test_password_that_looks_like_code_or_a_flag_is_masked(form):
    v = "s3cr3t" + "Value"
    assert v not in _load(SCRIPTS / "lib" / "redact.py", "sm_codelike").mask(form.replace("@", v))


def test_masked_json_record_is_still_json():
    import json
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_json").mask
    rec = {"DB_PASS": "s3cr3t" + "Value", "n": 1, "inner": json.dumps({"db_pass": "s3cr3t" + "Value"})}
    got = json.loads(m(json.dumps(rec)))
    assert (got["DB_PASS"], got["n"], json.loads(got["inner"])) == ("[MASKED]", 1, {"db_pass": "[MASKED]"})


@pytest.mark.parametrize("cmd", ["grep 'db_pass=' config.ini | wc -l", "echo 'db_pass=' >> notes.txt; make build && run tests", "print(\"db_pass=\" + name)", "line.startswith('db_pass=')",
                                 "assert \"db_pass=\" not in out, \"leak\"", "connect(db_pass=db_pass, host=h)", "echo DB_PASS="])
def test_text_after_a_name_that_only_mentions_the_password_is_kept(cmd):
    """닫는 따옴표를 값의 시작으로 읽으면 뒤 명령과 JSON 필드가 지워진다."""
    import json
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_close").mask
    rec = json.dumps({"command": cmd, "rc": 0})
    outer = json.dumps({"detail": rec})
    assert (m(cmd), m(rec), m(outer)) == (cmd, rec, outer)


@pytest.mark.parametrize("cmd", ["echo db_pass=\"@", "echo db_pass='@", "grep 'db_pass=' f; db_pass=@", "don't use db_pass='@' x", "f(db_pass='@', h=1)", "f(db_pass=@, h=1)", "echo DB_PASS=@", "MY_PASS=\"@"])
def test_masked_value_leaves_the_rest_of_the_record(cmd):
    import json
    m, v = _load(SCRIPTS / "lib" / "redact.py", "sm_rest").mask, "s3cr3t" + "Value"
    got = m(json.dumps({"command": cmd.replace("@", v), "rc": 0}))
    assert (v in m(cmd.replace("@", v)), v in got, json.loads(got)["rc"]) == (False, False, 0)


@pytest.mark.parametrize("line", ["db_pass: @ # prod", "DB_PASS: @  # c", "db_pass = @ ; c"])
def test_password_line_with_a_comment_is_masked(line):
    v = "s3cr3t" + "Value"
    got = _load(SCRIPTS / "lib" / "redact.py", "sm_comment").mask(line.replace("@", v))
    assert (v in got, got[-1]) == (False, line[-1])


def test_password_inside_a_quoted_command_keeps_every_record_readable():
    """앞 글 × 이름 × 값 × 담는 꼴(그대로·JSON·두 겹 JSON·목록) 조합 — 비밀값 0, JSON 유지, 뒤 글 보존. 예문 몇 개로는 닫는 따옴표의 역슬래시를 지우던 것을 놓쳤다."""
    import itertools
    import json
    m, v, bad = _load(SCRIPTS / "lib" / "redact.py", "sm_combo").mask, "s3cr3t" + "Value", []
    for (pre, close), name, val in itertools.product(
            [("", ""), ('bash -c "export ', '"'), ("echo '", "'"), ('psql "host=h ', '"'), ('open "http://h/?a=1&', '"'), ("users' ", ""), ("I'm here ", ""), ("print(f'", "'"), ('x = r"', '"'), ("f(a, ", "")],
            ["DB_PASS", "db_pass", "MY_PASS"], [v, "a" + v + "\\", v + ")", v + ";x", "(" + v + ")"]):
        cmd = f"{pre}{name}={val}{close} TAIL"
        one = json.dumps({"command": cmd, "rc": 0})
        got = [m(cmd), m(one), m(json.dumps({"d": one})), m(json.dumps(["a", cmd, 7]))]
        try:
            whole = (json.loads(got[1])["rc"], json.loads(json.loads(got[2])["d"])["rc"], json.loads(got[3])[2]) == (0, 0, 7)
        except ValueError:
            whole = False
        if not whole or any(v in g or "TAIL" not in g for g in got):
            bad.append(cmd)
    assert bad == []


@pytest.mark.parametrize("text", ["users' db_pass=';@'", "5' x DB_PASS=' @'", "I'm here db_pass=':@'"])
def test_apostrophe_before_a_quoted_password_does_not_hide_it(text):
    v = "s3cr3t" + "Value"
    assert v not in _load(SCRIPTS / "lib" / "redact.py", "sm_apos").mask(text.replace("@", v))


@pytest.mark.parametrize("text", ['grep -E "db_pass=|user_pass=" f', "http://h/?db_pass=&x=1"])
def test_empty_value_before_the_next_name_is_kept(text):
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_empty").mask(text) == text


@pytest.mark.parametrize("make", [lambda n: "\\" * n + " db_pass='x'", lambda n: "DB_PASS=x" + ")" * n], ids=["backslash", "bracket"])
def test_long_run_before_or_after_a_password_stays_linear(make):
    import time
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_linear").mask
    m(make(100))
    t = time.perf_counter()
    m(make(200_000))
    assert time.perf_counter() - t < 5                     # 제곱이면 40초를 넘는다


# 20261229b
@pytest.mark.parametrize("cmd", ["tool --authorization Bearer @", "--auth-token bearer @", "--client-secret Basic @", "DB_PASS=Bearer @", "run -d'{\"a\":1}' db_pass=';@'", "sed -e's/a/b/ ' f; db_pass=';@'"])
def test_scheme_word_or_attached_quote_before_the_value_does_not_leak_it(cmd):
    """이름 바로 뒤 낱말(Bearer)만 가리면 값이 남고, -e'…' 의 따옴표를 놓치면 짝이 뒤집힌다."""
    m, v = _load(SCRIPTS / "lib" / "redact.py", "sm_scheme").mask, "s3cr3t" + "Value"
    got = m(json.dumps({"command": cmd.replace("@", v), "rc": 0}))
    assert (v in m(cmd.replace("@", v)), v in got, json.loads(got)["rc"]) == (False, False, 0)


def test_scheme_and_value_in_separate_words_are_both_masked():
    v = "s3cr3t" + "Value"
    got = _load(SCRIPTS / "lib" / "redact.py", "sm_scheme2").mask_argv(["x", "--authorization", "Bearer", v, "tail"])
    assert (v in got, got.endswith(" tail")) == (False, True)


def test_name_in_a_quote_attached_to_a_short_option_keeps_the_rest():
    m, cmd = _load(SCRIPTS / "lib" / "redact.py", "sm_short").mask, "grep -e'db_pass=' config.ini | tee out; echo done"
    rec = json.dumps({"command": cmd, "rc": 0})
    assert (m(cmd), m(rec)) == (cmd, rec)


# 20261229c
def test_naming_an_option_never_shows_what_the_basic_rule_hid():
    """이름만 남기고 값을 가리는 규칙이 첫 낱말만 가리면 기본 규칙(SECRET_RE)이 맞지 않게 되어 값이 남는다 — 기본 규칙이 가리던 것은 언제나 가려야 한다."""
    import itertools
    mod, v, bad, seen = _load(SCRIPTS / "lib" / "redact.py", "sm_floor"), "s3cr3t" + "Value", [], 0
    for name, first, last, (a, b) in itertools.product(
            ["--authorization ", "--client-secret ", "--secret ", "--password=", "--db-pass ", "--api-key ", "sshpass -p ", "mysql -p", "DB_PASS=", "db_pass: ", "DB_PASS='"],
            ["Bearer ", "Basic ", "ApiKey ", "passphrase ", "key: ", "key=", "secret : ", "token=", "비밀번호 ", "'Bearer ", "--password "],
            ["", "'", " tail", "; echo done", "!x"], [("", ""), ('{"c": "', '"}'), ("run -c '", "' z")]):
        text = a + name + first + v + last + b
        if v not in mod.SECRET_RE.sub(mod.MASK, text):
            seen += 1
            if v in mod.mask(text):
                bad.append(text)
    assert (bad, seen > 500) == ([], True)


def test_word_digest_in_a_sentence_is_kept():
    text = "digest mismatch after rebuild"
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_digest").mask(text) == text


def test_apostrophe_after_a_short_option_does_not_open_a_quote():
    v = "s3cr3t" + "Value"
    assert v not in _load(SCRIPTS / "lib" / "redact.py", "sm_apos2").mask(f"ls -l's output; db_pass=';{v}'")


# 20261229d
def test_value_after_a_name_or_scheme_is_masked_and_the_rest_is_kept():
    """이름 × 구분자 × 앞 낱말 × 담는 꼴 — 값 0, 뒤 명령·다음 줄 보존, JSON 유지. «값이 안 남음» 만 보면 줄 끝까지 지워도 통과한다."""
    import itertools
    m, v, bad = _load(SCRIPTS / "lib" / "redact.py", "sm_both").mask, "s3cr3t" + "Value", []
    for name, first in itertools.product(
            ["--authorization ", "--client-secret = ", "--client-secret := ", "--token ", "--token = ", "--password=", "--password : ", "--api-key ", "DB_PASS="],
            ["", "Bearer ", "digest ", "ApiKey ", "auth:", "pw=", "key: ", "secret : ", "token=", "'Bearer @'", '"key: @"']):
        cmd = name + (first.replace("@", v) if "@" in first else first + v)
        text = cmd + " && git push TAIL"
        got = [m(text), m(cmd + "\nTAIL z"), m(json.dumps({"c": text, "rc": 0})), m(json.dumps({"d": json.dumps({"c": text, "rc": 0})})), m(json.dumps({"c": cmd, "TAIL": 0}))]
        try:
            whole = (json.loads(got[2])["rc"], json.loads(json.loads(got[3])["d"])["rc"], json.loads(got[4])["TAIL"]) == (0, 0, 0)
        except ValueError:
            whole = False
        if not whole or any(v in g or "TAIL" not in g for g in got):
            bad.append(cmd)
    assert bad == []


def test_word_after_a_masked_argument_is_kept():
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_next").mask_argv(["run", "--token", "password=abc", "deploy"]).endswith(" deploy")


# 20261229e
def test_what_the_basic_rule_hid_stays_hidden_after_a_partly_masked_value():
    """이름 규칙이 값의 앞부분만 가린 자리를 기본 규칙이 건너뛰면 나머지가 남는다 — 커밋된 판이 가리던 이름 × 이음 글자 × 담는 꼴."""
    import itertools
    m, v, bad = _load(SCRIPTS / "lib" / "redact.py", "sm_rest").mask, "s3cr3t" + "Value", []
    google, hook = "GOC" + "SPX-" + "aB3" * 9, "wh" + "sec_" + "aB3" * 12
    for name, first, joint in itertools.product(["--password=", "--token=", "--token ", "db_pw=", "db_pw: ", "--token: "], ["Pa", "[MASKED]"], ["'", '"', "`", "\\", "'!", "'$", "'#", "'.", "\\n"]):
        text = name + first + joint + v
        bad += [t for t in (text, json.dumps({"c": text})) if v in m(t)]
    for text in (f"db_pw=correct horse {v}", f"db_pw=correct, {v}", f'db_pw=correct "horse {v}"', f"db_pw: 'x' # old {v}", f"password: {google} and {v}", f"token = {hook}; old {v}", f"password: [MASKED] {v}", f"비번 [MASKED] {v}"):
        bad += [text] if v in m(text) else []
    assert bad == []


@pytest.mark.parametrize("cmd,tail", [("--token abc deploy prod", " deploy prod"), ("--password=x --host h", " --host h"), ("db_pw=x; git push", "; git push"), ("db_pw='abc'  # rotate monthly", "'  # rotate monthly"), ('sh -c "db_pw=x" file.txt', '" file.txt')])
def test_command_after_a_masked_value_is_kept(cmd, tail):
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_rest2").mask(cmd).endswith("[MASKED]" + tail)


def test_words_after_a_masked_argument_survive_the_second_pass():
    assert _load(SCRIPTS / "lib" / "redact.py", "sm_rest3").mask_argv(["env", "db_pw=abc", "deploy", "prod"]) == "env db_pw=[MASKED] deploy prod"


def test_masking_twice_keeps_an_escaped_record():
    m, q = _load(SCRIPTS / "lib" / "redact.py", "sm_rest4").mask, '\\"token\\": \\"' + "sk" + "-" + "aB3" * 9 + '\\" -> status ok\\nexit 0'
    assert m(m(q)) == m(q) == '\\"token\\": \\"[MASKED]\\" -> status ok\\nexit 0'


@pytest.mark.parametrize("head", ["", "db_pw=x; ", "token = zz99zz; ", "비번 q1w2e3 ; "])
@pytest.mark.parametrize("curl", ["curl", "/mingw64/bin/curl", "C:/Windows/System32/curl.exe", "C=/mingw64/bin/curl; $C"])
def test_curl_password_after_another_secret_is_masked(head, curl):
    """앞 비밀값의 뒤 낱말을 먼저 가리면 숫자가 든 curl 경로가 지워져 그 명령의 비밀번호를 못 찾는다 (값에 숫자가 없어야 이 결함이 보인다)."""
    m, v = _load(SCRIPTS / "lib" / "redact.py", "sm_curl_after").mask, "hunter" + "word"
    assert [t for o in (" -u bob:@ h", " -b sid=@ h") for t in (head + curl + o.replace("@", v), json.dumps({"cmd": head + curl + o.replace("@", v)})) if v in m(t)] == []


def test_escapes_in_a_json_record_survive_masking():
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_esc").mask
    assert [json.loads(m(json.dumps({"c": "db_pw=x; " + t})))["c"] for t in ("ls\nnode9_start", "가1234 끝")] == ["db_pw=[MASKED]; ls\n[MASKED]", "db_pw=[MASKED]; 가1234 끝"]


@pytest.mark.parametrize("tail", ["." * 199 + "1", "\\", "\\n", "'"], ids=["dots", "backslash", "newline", "quote"])
def test_long_text_after_a_masked_value_stays_linear(tail):
    import time
    m = _load(SCRIPTS / "lib" / "redact.py", "sm_long").mask
    m("db_pw=x")
    t = time.perf_counter()
    m("db_pw=x " + tail * (60_000 // len(tail)))
    assert time.perf_counter() - t < 5
