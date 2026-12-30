"""R375 b14ada78: 서버형 DB(MySQL·MariaDB·PostgreSQL) 장시간 시험 · UI 캡처 · 서버 재시작 · 다른 포트 같은 DB 충돌을
agent_registry.derive_resources 가 자원으로 도출해 _conflict_free 가 같은 wave 에 넣지 않는지 (역검증: 종전 판은 도출 0 → 병렬)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import agent_registry as ar  # noqa: E402

WRITE_SQL = "upd" + "ate t set x=1"


def _d(cmd):
    return ar.derive_resources({"command": cmd})


def test_service_restart_is_db_server_write():
    for cmd, svc in (("net stop MySQL80", "mysql80"), ("Restart-Service -Name MySQL80", "mysql80"),
                     ("sc stop mariadb", "mariadb"), ("systemctl restart postgresql", "postgresql"),
                     ("service mysql restart", "mysql")):
        r = _d(cmd)
        assert r.get(f"service:{svc}") == "w", (cmd, r)
        assert r.get("db-server:" + ("postgres" if "postgres" in svc else "mysql")) == "w", (cmd, r)


def test_non_db_service_has_no_db_server():
    r = _d("Restart-Service -Name Spooler")
    assert r.get("service:spooler") == "w" and not any(k.startswith("db-server:") for k in r)


def test_jdbc_and_url_same_db_different_ports_share_key():
    a = _d("pytest long --url jdbc:mysql://127.0.0.1:3306/icm?useSSL=false")
    b = _d("npm run dev --port 8081 DB_URL=mysql://root:pw@localhost:3307/ICM")
    assert a.get("db:mysql:localhost/icm") == "r" and a.get("db-server:mysql") == "r"
    assert b.get("db:mysql:localhost/icm") == "r"


def test_cli_database_flag_and_write_mode():
    r = _d(f'mysql -u root -D icm -e "{WRITE_SQL}"')
    assert r.get("db:mysql:localhost/icm") == "w"
    assert _d("psql --dbname=fin").get("db:postgres:localhost/fin") == "r"


def test_unrelated_text_derives_nothing_new():
    r = _d("echo hello && python run.py")
    assert not any(k.startswith(("db:", "db-server:", "service:")) for k in r)


def _wave(*cmds):
    by_id = {f"t{i}": {"id": f"t{i}", "command": c} for i, c in enumerate(cmds)}
    return ar._conflict_free(list(by_id), by_id)


def test_restart_not_parallel_with_long_test_on_same_server():
    assert _wave("pytest long --url jdbc:mysql://localhost:3306/icm", "net stop MySQL80") == ["t0"]


def test_two_writers_same_db_different_app_ports_serialized():
    w1 = f"python app.py --port 8081 mysql://localhost:3306/icm {WRITE_SQL}"
    w2 = f"python app.py --port 8082 mysql://localhost:3306/icm {WRITE_SQL}"
    assert _wave(w1, w2) == ["t0"]


def test_readers_and_different_dbs_stay_parallel():
    assert _wave("pytest a --url mysql://localhost/icm", "pytest b --url mysql://localhost/icm") == ["t0", "t1"]
    w1 = f"x mysql://localhost/icm {WRITE_SQL}"
    w2 = f"x mysql://localhost/ifrs {WRITE_SQL}"
    assert _wave(w1, w2) == ["t0", "t1"]


# ── 12-27 사용자 결정 «보완 필요» (임시 검토자 Claude 검증 · 기준 de123eb2) ──────────────────────────────
LONG = "pytest long --url jdbc:mysql://localhost:3306/icm"
PG_LONG = "pytest long --url postgresql://localhost:5432/fin"


import pytest  # noqa: E402


@pytest.mark.parametrize("cmd", ["docker restart mysql-db", "docker stop icm_mysql", "docker kill mariadb"])
def test_docker_db_container_stop_is_db_server_write(cmd):
    assert (_d(cmd).get("db-server:mysql"), _wave(LONG, cmd)) == ("w", ["t0"])


@pytest.mark.parametrize("cmd", ["docker compose restart", "docker compose stop", "docker compose down", "docker-compose down"])
def test_compose_without_service_is_whole(cmd):
    r = _d(cmd)
    assert (r.get("db-server:mysql"), r.get("db-server:postgres"), _wave(LONG, cmd)) == ("w", "w", ["t0"])


def test_compose_with_db_service_and_non_db_service(tmp_path, monkeypatch):
    # 12-28 완료 조건(«모르면 충돌 가능»)에 맞춰 web 이 DB 아님을 compose 파일로 확인할 수 있게 둠 (파일 없는 경우는 아래 UNKNOWN 시험)
    (tmp_path / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ar, "_DAG_CWD", None)          # 같은 프로세스에서 앞 시험이 돌린 run_dag 의 기준 폴더가 남아 있으면 그 폴더를 본다 (12-28 필수 Windows CI 실패)
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    assert (_d("docker compose restart mysql").get("db-server:mysql"), _wave(LONG, "docker compose restart web")) == ("w", ["t0", "t1"])


@pytest.mark.parametrize("cmd", ["taskkill /IM mysqld.exe /F", "Stop-Process -Name mysqld", "pkill mysqld", "mysqladmin -u root shutdown"])
def test_mysql_process_kill_and_shutdown_is_server_write(cmd):
    assert (_d(cmd).get("db-server:mysql"), _wave(LONG, cmd)) == ("w", ["t0"])


@pytest.mark.parametrize("cmd", ["pg_ctl stop -D data", "pg_ctl restart -D data"])
def test_pg_ctl_stop_restart_is_server_write(cmd):
    assert (_d(cmd).get("db-server:postgres"), _wave(PG_LONG, cmd)) == ("w", ["t0"])


def test_positional_db_name_for_mysql_and_psql():
    a = _d(f'mysql -u root icm -e "{WRITE_SQL}"')
    b = _d("psql -U app fin -c 'select 1'")
    assert (a.get("db:mysql:localhost/icm"), b.get("db:postgres:localhost/fin")) == ("w", "r")


def test_cli_host_option_is_read_not_localhost():
    a = _d("mysql -h 10.0.0.9 -D icm")
    b = _d("mysql --host=10.0.0.9 -D icm")
    assert (a.get("db:mysql:10.0.0.9/icm"), "db:mysql:localhost/icm" in a, b.get("db:mysql:10.0.0.9/icm"),
            _wave(LONG, "mysql -h 10.0.0.9 -D icm -e 'delete from t'")) == ("r", False, "r", ["t0", "t1"])


def test_other_db_other_server_and_spooler_stay_parallel():
    assert (_wave(LONG, "mysql -D other -e 'delete from t'"), _wave(LONG, "Restart-Service -Name Spooler"),
            _wave(LONG, "docker restart redis-cache"), _wave(LONG, "taskkill /IM notepad.exe")) == (
        ["t0", "t1"], ["t0", "t1"], ["t0", "t1"], ["t0", "t1"])


# 12-27 설계 검증 122차: 결함1 경로 붙은 실행 파일 · 결함2 mysql -p 뒤 DB 이름 · 보완 모르는 옵션 값 · compose 앞 옵션
@pytest.mark.parametrize("cmd", ['"C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe" -u root -D icm -e "delete from t"',
                                 '/usr/bin/mysql -D icm -e "delete from t"', 'C:\\mysql\\bin\\mysql.exe -u root icm -e "delete from t"'])
def test_path_qualified_mysql_binary_is_db_write(cmd):
    assert (_d(cmd).get("db:mysql:localhost/icm"), _wave(LONG, cmd)) == ("w", ["t0"])


def test_quoted_folder_named_mysql_is_not_a_command():
    assert _d('cd "/x/mysql dir" && ls') == {}


def test_mysql_bare_p_then_db_name():
    cmd = 'mysql -u root -p icm -e "delete from t"'
    assert (_d(cmd).get("db:mysql:localhost/icm"), _wave(LONG, cmd)) == ("w", ["t0"])


def test_psql_p_is_port_value_not_db():
    d = _d("psql -p 5433 fin -c 'select 1'")
    assert (d.get("db:postgres:localhost/fin"), "db:postgres:localhost/5433" in d) == ("r", False)


def test_unknown_long_option_value_keeps_real_db():
    d = _d('mysql --default-character-set utf8 icm -e "delete from t"')
    assert (d.get("db:mysql:localhost/icm"), "db:mysql:localhost/utf8" in d) == ("w", False)


def test_compose_profile_option_then_down_is_all():
    assert (_d("docker compose --profile x down").get("compose:*"), _wave(LONG, "docker compose --profile x down")) == ("w", ["t0"])



# 12-27 설계 검증 123차: D1 셸 문자열·apostrophe 뒤 mysql · D2 줄 이음 · D3 따옴표 안 ; · D4 프로세스 종료 꼴 · D6 docker 옵션·podman
@pytest.mark.parametrize("cmd", ['bash -c "mysql -u root icm -e \'delete from t\'"', "bash -c 'mysql -u root icm -e \"delete from t\"'",
                                 'cmd /c "mysql -u root icm -e \"delete from t\""', 'echo "don\'t" && mysql -u root icm -e "delete from t"',
                                 'mysql -u root \\\n icm -e "delete from t"', 'mysql -u root `\n -D icm -e "delete from t"',
                                 'mysql -u root -e "delete from t; select 2" icm'])
def test_shell_wrapped_continued_and_quoted_semicolon_mysql(cmd):
    d = _d(cmd)
    assert (d.get("db:mysql:localhost/icm"), "db:mysql:localhost/1" in d, _wave(LONG, cmd)) == ("w", False, ["t0"])


@pytest.mark.parametrize("cmd", ["Stop-Process -Force -Name mysqld", "Get-Process mysqld | Stop-Process -Force",
                                 'taskkill /F /FI "IMAGENAME eq mysqld.exe"', 'Stop-Process -Name "postgres","mysqld"'])
def test_more_process_kill_forms_are_server_write(cmd):
    assert (_d(cmd).get("db-server:mysql"), _wave(LONG, cmd)) == ("w", ["t0"])


@pytest.mark.parametrize("cmd", ["docker kill --signal=KILL mysql-db", "docker stop $(docker ps -q)", "docker -H tcp://h:2375 restart mysql",
                                 "docker --context remote compose down", "podman stop mysql"])
def test_docker_options_dynamic_list_and_podman(cmd):
    assert (_d(cmd).get("db-server:mysql"), _wave(LONG, cmd)) == ("w", ["t0"])


def test_docker_rm_without_force_and_stop_process_by_id_stay_parallel():
    assert (_wave(LONG, "docker rm redis"), _wave(LONG, "Stop-Process -Id 1234")) == (["t0", "t1"], ["t0", "t1"])


# 12-27 설계 검증 124차 (결함 1~7)
@pytest.mark.parametrize("cmd", ["docker compose down -t 10", "docker compose restart --timeout 30"])
def test_124_compose_value_option_is_not_service(cmd):
    r = _d(cmd)
    assert (r.get("compose:*"), [k for k in r if k.startswith("container:")]) == ("w", [])


def test_124_compose_up_is_not_stop():
    assert _d("docker compose up -d") == {}


@pytest.mark.parametrize("cmd", ["mysql -c icm", "mysql -f icm", "mysql -U icm", "mysql --password icm", "psql -U bob icm",
                                 "psql -c 'select 1' icm"])
def test_124_flag_or_value_option_keeps_db(cmd):
    kind = "postgres" if cmd.startswith("psql") else "mysql"
    assert sorted(k for k in _d(cmd) if k.startswith("db:")) == [f"db:{kind}:localhost/icm"]


@pytest.mark.parametrize("cmd", ["echo $(mysql icm)", "(mysql icm)", "bash -c 'mysql -e \"select 1; select 2\" icm'",
                                 "mysql icm > out", "mysql icm < dump", "mysql 서버를 재시작해 주세요 icm 테스트"])
def test_124_subshell_redirect_and_korean_prose(cmd):
    assert sorted(k for k in _d(cmd) if k.startswith("db:")) == ["db:mysql:localhost/icm"]


@pytest.mark.parametrize("cmd", ["docker compose " + "-a " * 40 + "zzz", "docker compose " + "--a=b " * 40 + "zzz",
                                 "mysql a " * 4000, "The mysql server is fine. " * 2000, "Get-Process a " * 4000, "/mysql " * 4000],
                         ids=["compose_flags", "compose_eq", "mysql_many", "prose", "get_process", "path_mysql"])
@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
def test_124_long_inputs_finish_quickly(cmd):
    import time
    t0 = time.process_time()   # 12-29: 벽시계는 게이트 부하에서 0.6~1.0초짜리가 3.4~4.0초로 튐 → CPU 시간 (상한 3.0 그대로)
    _d(cmd)
    assert time.process_time() - t0 < 3.0


# 126차 C1~C3: DB·호스트 이름이 mysql 이면 다음 명령으로 오인해 DB 를 놓침 (-D mysql 은 HEAD 보다 퇴행)
@pytest.mark.parametrize("cmd,want", [
    ('mysql -D mysql -e "' + WRITE_SQL + '"', ["db:mysql:localhost/mysql"]),
    ('mysql -u root mysql -e "' + WRITE_SQL + '"', ["db:mysql:localhost/mysql"]),
    ('psql -h mysql -d fin -c "select 1"', ["db:postgres:mysql/fin"]),
    ('mysql -h mysql -D icm -e "' + WRITE_SQL + '"', ["db:mysql:mysql/icm"]),
])
def test_126_db_or_host_named_mysql_kept(cmd, want):
    assert sorted(k for k in _d(cmd) if k.startswith("db:")) == want


# 127차 결함1: 값 옵션 뒤 mysql 을 계속 읽다가 따옴표 문자열 반복에서 13배 느려짐 · 결함3: time -p mysql 은 명령
@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
def test_127_quoted_value_repeat_stays_linear():
    import time as _t
    t0 = _t.process_time()
    _d('mysql -e "' * 4000)
    assert _t.process_time() - t0 < 3.0


def test_127_other_command_option_before_mysql():
    assert sorted(k for k in _d("time -p mysql icm") if k.startswith("db:")) == ["db:mysql:localhost/icm"]


# 127차 결함2 (HEAD 부터): .db 파일 정규식이 공백 없는 긴 반복에서 제곱 시간
@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
def test_127_db_file_regex_linear_and_same_match():
    import time as _t
    t0 = _t.process_time()
    _d("/mysql" * 8000)
    assert _t.process_time() - t0 < 3.0
    assert [m.group(0) for m in ar._DB_RX.finditer("sqlite3 C:/a/b.db x.db.bak y.sqlite3 zdb")] == ["C:/a/b.db", "x.db", "y.sqlite3"]


# 128차: 다른 명령의 -d 뒤 · 앞 줄 끝 -h 뒤 mysql 은 명령 (옵션 값 아님)
@pytest.mark.parametrize("cmd", ["watch -d mysql icm", "mysql -h\nmysql icm", "mysql -u a; watch -d mysql icm"])
def test_128_option_value_skip_only_inside_same_mysql_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


# 129차 결함1: 괄호·백틱으로 끝난 앞 mysql 뒤의 -d·-D·-h mysql 은 새 명령 (옵션 값 아님)
@pytest.mark.parametrize("cmd", ["echo $(mysql a) -d mysql icm", "(mysql a) -h mysql icm",
                                 "x=$(mysql -D a) ssh -D mysql icm", "echo `mysql a` -d mysql icm"])
def test_129_paren_backtick_ends_previous_mysql(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


# 130차 결함A: 앞 mysql 이 64낱말 상한에서 끊으면 그 뒤 -D mysql real 은 앞 명령이 못 읽음 → 건너뛰지 않고 새 명령으로
def test_130_option_skip_not_beyond_token_cap():
    got = _d("mysql" + " x" * 70 + " -D mysql real")
    assert "db:mysql:localhost/real" in got


# 131차: 앞 명령이 따옴표·괄호·다른 명령 옵션으로 끝나 뒤 -D mysql prod 를 못 읽는 경우
@pytest.mark.parametrize("cmd", ["mysql -u root 'a -D mysql prod", "mysql -u root \"unterminated -D mysql prod",
                                 "mysql -p'x -D mysql prod 'y'", "ssh host \"mysql a\" -D mysql prod",
                                 "mysql -u root --execute=\"x -D mysql prod"])
def test_131_prev_command_cannot_read_option_value(cmd):
    assert "db:mysql:localhost/prod" in _d(cmd)


def test_131_mysql_d_option_value_mysql_still_kept():
    got = _d("mysql a -d mysql")
    assert "db:mysql:localhost/a" in got


# 132차 결함1: -e·--execute 따옴표 값 안 mysql 뒤 인자도 DB · 결함2: 400자 창이 낱말 중간(Xmysql)에서 시작해도 DB 유지
@pytest.mark.parametrize("cmd,want", [("mysql --execute 'mysql -h mysql' icm", "db:mysql:localhost/icm"),
                                      ("mysql -e \"mysql -h mysql\" -D mysql real", "db:mysql:localhost/real"),
                                      ("Xmysql " + "a" * 390 + " -h mysql icm", "db:mysql:localhost/icm"),
                                      ("$mysql " + "a" * 390 + " -h mysql icm", "db:mysql:localhost/icm")])
def test_132_quoted_value_and_window_start_keep_db(cmd, want):
    assert want in _d(cmd)


# 132차 결함4: 옵션 값 mysql 판정이 줄 끝까지 다시 읽어 8000회 반복 3초 넘음
@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
@pytest.mark.parametrize("rep", ["mysql -D mysql -h ", "psql -d mysql -h ", "mysql --execute 'mysql -h mysql' "])
def test_132_option_value_guard_repeat_stays_linear(rep):
    import time as _t
    t0 = _t.process_time()
    _d(rep * 8000)
    assert _t.process_time() - t0 < 3.0


# D3(132·134차): 낱말에 붙은 $(…)(-p$(cat f) · 중첩 세 겹)의 괄호를 명령 끝으로 보면 뒤 -D prod · DB 이름 mysql 누락
@pytest.mark.parametrize("cmd,want", [("mysql -p$(cat f) -D prod", "db:mysql:localhost/prod"),
                                      ("mysql -p$(cat f) -D mysql prod", "db:mysql:localhost/mysql"),
                                      ("mysql -p$(cat $(f)) -D prod", "db:mysql:localhost/prod"),
                                      ("psql -U $(whoami) -d prod", "db:postgres:localhost/prod")])
def test_d3_command_substitution_value_keeps_db(cmd, want):
    assert want in _d(cmd)


# 134차 A1·A2: 값을 확정 못 하는 DB·호스트($(…)·$VAR) = 불명(@?) → 같은 종류 자원 전부와 충돌 (가짜 이름·무차단 금지)
@pytest.mark.parametrize("cmd,want", [("mysql -D $(cat f)", "db:mysql:localhost/@?"), ("psql -d $(cat f) -h db1", "db:postgres:db1/@?"),
                                      ("mysql -D $DB", "db:mysql:localhost/@?"), ("mysql -h$(cat h) icm", "db:mysql:@?"),
                                      ("mysql -h $(cat h) -D prod", "db:mysql:@?")])
def test_d3_unknown_db_or_host_is_wildcard(cmd, want):
    got = _d(cmd)
    assert want in got
    assert not any("%" in r or "sub" in r for r in got)


def test_d3_unknown_resource_overlaps_same_kind_only():
    assert ar._res_overlap({"db:mysql:@?"}, {"db:mysql:localhost/icm"})
    assert ar._res_overlap({"db:mysql:localhost/@?"}, {"db:mysql:localhost/icm"})
    assert not ar._res_overlap({"db:mysql:localhost/@?"}, {"db:mysql:h2/icm"})
    assert not ar._res_overlap({"db:mysql:@?"}, {"db:postgres:x/y"})
    assert ar._res_overlap({"git:index@?"}, {"git:index@c:/x"})


# 133차 결함1: -e 따옴표 값 안 mysql 흡수가 한 번뿐이면 두 번째 -e 뒤 icm·-D prod 누락
@pytest.mark.parametrize("cmd,want", [("mysql -e \"select 'mysql'\" -e \"select 'mysql'\" icm", "db:mysql:localhost/icm"),
                                      ("mysql -e \"show tables like 'mysql'\" -e \"x 'mysql' y\" -D prod", "db:mysql:localhost/prod")])
def test_133_repeated_quoted_values_keep_db(cmd, want):
    assert want in _d(cmd)


@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
@pytest.mark.parametrize("rep", ["mysql -p$(cat f) -D mysql -h ", "mysql -e \"select 'mysql'\" ", "mysql -p$(cat f) "])
def test_d3_substitution_repeat_stays_linear(rep):
    import time as _t
    t0 = _t.process_time()
    _d(rep * 8000)
    assert _t.process_time() - t0 < 3.0


# 135차 A1·A2·A3: 낱말 중간 $·${…}·백틱·-h=$H·URL 의 $H·/$DB 는 가짜 이름으로 확정하지 않고 불명(@?)
@pytest.mark.parametrize("cmd,want", [("mysql -D app_$ENV", "db:mysql:localhost/@?"), ("mysql -h db-$N -D icm", "db:mysql:@?"),
                                      ("mysql -D icm_${ENV}", "db:mysql:localhost/@?"), ("mysql -D `cat f`", "db:mysql:localhost/@?"),
                                      ("mysql -h=$H -D icm", "db:mysql:@?"), ("psql postgres://u@h/$DB", "db:postgres:h/@?"),
                                      ("psql postgres://u@$H/icm", "db:postgres:@?")])
def test_135_embedded_variable_is_unknown(cmd, want):
    assert want in _d(cmd)


def test_135_unknown_prefix_keeps_boundary():
    assert not ar._res_overlap({"git:index@?"}, {"git:indexfoo"})
    assert ar._res_overlap({"git:index@?"}, {"git:index"})
    assert not ar._res_overlap({"db:mysql:h/@?"}, {"db:mysql:h2/icm"})


# 135차 A4: 불명 경로(db:…@?)를 타는 반복 입력도 선형
@pytest.mark.parametrize("rep", ["mysql -D $(cat f) ", "psql -d $(cat f) -h $H ", "mysql -D app_$ENV -h db-$N ",
                                 "mysql $(" + "x" * 190, "mysql " + "x" * 300 + " "])   # 136차: 줄바꿈 없는 긴 입력에서 뒤 전체를 복사한 뒤 자르던 제곱 시간 (옛 판 4.5초)
@pytest.mark.timing   # 반복 시간 상한 단정 — 게이트가 병렬 단계에서 빼고 직렬 격리로 실행 (independent_verifier._timing_candidates)
def test_135_unknown_path_repeat_stays_linear(rep):
    import time as _t
    t0 = _t.process_time()
    _d(rep * 8000)
    assert _t.process_time() - t0 < 3.0


# 137차: shlex 대신 쓰는 정규식 분해기는 shlex 와 낱말·오류 시점이 같아야 함 (반복 상한 3초를 부하 때 넘기던 상수 비용 제거)
def _lex_run(it):
    out = []
    try:
        for t in it:
            out.append(t)
        return out, False
    except ValueError:
        return out, True


@pytest.mark.parametrize("s", ["", "mysql -h db1 icm", "a;b&&c|d (e) <f >g", "x#c\ny", "'a b'c\"d\\\"e\"", "\"\\x\\\\\"",
                               "ab'cd", "ab\\", "\"q", "'' \"\"", "a\tb\rc\x0bd", "-e \"select 1; select 2\" icm",
                               "mysql --execute 'mysql -h mysql' mysql", ";#c\n;", "가'나 다'"])
def test_137_lexer_matches_shlex(s):
    import random
    import shlex
    from agent_registry import _CLI_PUNCT, _cli_lex_iter

    def ref(x):
        lx = shlex.shlex(x, posix=True, punctuation_chars=_CLI_PUNCT)
        lx.whitespace_split = True
        return lx

    assert _lex_run(_cli_lex_iter(s)) == _lex_run(ref(s))
    alpha = list("ab mx\t\n\r;&|()<>'\"\\#$-%{}`=./\x0b가") + ["mysql ", " -h ", "''", '""', "\\\\"]
    rnd = random.Random(s)
    for _ in range(300):
        r = "".join(rnd.choice(alpha) for _ in range(rnd.randint(0, 24)))
        assert _lex_run(_cli_lex_iter(r)) == _lex_run(ref(r)), repr(r)


# 136차 D1: 위치 인자 접속 URL(비밀번호에 $)이 URL 판독 결과 말고 localhost/@? 를 더 만들던 과차단 · URL 판독이 못 읽는 꼴은 종전대로
@pytest.mark.parametrize("cmd,want,nowant", [("psql postgres://u:p$w@h/icm", "db:postgres:h/icm", "db:postgres:localhost/@?"),
                                             ("psql 'postgresql://u:p$w@h:5432/icm' -c x", "db:postgres:h/icm", "db:postgres:localhost/@?"),
                                             ("mysql mysql://u:p$w@h2/app", "db:mysql:h2/app", "db:mysql:localhost/@?")])
def test_136_d1_positional_url_not_extra_unknown(cmd, want, nowant):
    got = _d(cmd)
    assert want in got and nowant not in got


def test_136_d1_unknown_url_db_still_unknown():
    assert "db:postgres:h/@?" in _d("psql postgres://u@h/$DB")


# 137차 F2: 1000자·64낱말 상한에서 명령이 잘리면 끝 이름이 잘린 가짜 키(tgt → tg)만 남거나 뒤 -D 를 놓침 → 그 종류 불명(@?)도 함께
@pytest.mark.parametrize("pad", [980, 985, 988, 990, 995, 1000, 1010])
def test_137_f2_truncated_command_is_unknown(pad):
    cmd = "mysql " + "-q " * ((pad - 6) // 3) + "-D tgt " + "-X " * 400
    assert "db:mysql:@?" in _d(cmd)


def test_137_f2_word_cap_is_unknown():
    assert "db:mysql:@?" in _d("mysql " + "-q " * 70 + "-D icm")


def test_137_f2_ended_command_not_unknown():
    got = _d("mysql -D icm; echo " + "y" * 3000)
    assert "db:mysql:localhost/icm" in got and "db:mysql:@?" not in got


# 137차 F3: 같은 줄 앞 낱말 속 아포스트로피(don't · it's)를 열린 따옴표로 보고 경로형 mysql 을 «따옴표 경로 속 폴더» 로 건너뜀
@pytest.mark.parametrize("cmd", ["echo don't; /usr/bin/mysql icm", "echo it's done && C:/x/bin/mysql.exe -D icm",
                                 "echo \"it's\"; /usr/bin/mysql icm"])
def test_137_f3_apostrophe_not_quote(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


@pytest.mark.parametrize("cmd", ["cd \"C:/Program Files/MySQL/MySQL Server 8.0/data\"", "ls 'C:/x/mysql dir/a'"])
def test_137_f3_quoted_folder_still_skipped(cmd):
    assert not [k for k in _d(cmd) if k.startswith("db:")]


# 138차 D2: 잘림 판정이 따옴표 안 ; | ( ) 를 명령 끝으로 봐 잘린 명령의 불명(@?)을 빠뜨림 · D3: 네 겹 이상 $(…) 는 ( 에서 끊겨 뒤 -D 를 놓침
@pytest.mark.parametrize("cmd", ["mysql -e \"select 1; " + "x" * 1100 + "\" -D tgt " + "-X " * 400,
                                 "mysql -e 'a;b' " + "-q " * 40 + "y" * 1100 + " -D tgt " + "-X " * 400,
                                 "mysql -p$(a $(b $(c $(d)))) -D prod"])
def test_138_truncated_or_deep_substitution_is_unknown(cmd):
    assert "db:mysql:@?" in _d(cmd)


def test_138_closed_substitution_not_unknown():
    got = _d("mysql -D icm; echo $(date)")
    assert "db:mysql:localhost/icm" in got and "db:mysql:@?" not in got


# 139차 후보: bash -c '…' · cmd /c "…" · powershell -Command "…" 의 따옴표 안 경로형 mysql 은 명령 (폴더로 보고 놓치던 것)
@pytest.mark.parametrize("cmd", ["bash -c '/usr/bin/mysql icm'", "sh -c \"/usr/bin/mysql -D icm\"",
                                 "cmd /c \"C:\\\\x\\\\bin\\\\mysql.exe -D icm\"", "powershell -Command \"C:/x/bin/mysql.exe -D icm\""])
def test_139_command_string_quoted_path_is_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


@pytest.mark.parametrize("cmd", ["cd \"C:/Program Files/MySQL/MySQL Server 8.0\"", "ls -l 'C:/x/mysql dir/a'"])
def test_139_quoted_folder_not_command(cmd):   # 140차 3: -c 예외에 걸리지 않는 폴더 입력으로 (우연 통과 방지)
    assert not [k for k in _d(cmd) if k.startswith("db:")]


# 139차 F1: 낱말 끝에 붙은 닫는 따옴표(a'b c' · -p'secret' · FOO=a'b')를 여는 따옴표로 보고 뒤 경로형 mysql 을 놓치던 회귀 · F2: \; 이스케이프를 명령 끝으로 봐 잘림 불명을 빠뜨림
@pytest.mark.parametrize("cmd", ["echo a'b c'; /usr/bin/mysql icm", "echo FOO=a'b'; /usr/bin/mysql icm", "echo 'a'b'c' ; /usr/bin/mysql icm",
                                 "echo x'a b' ; /usr/bin/mysql icm", "mysql -p'secret' -e 'select 1'; /usr/bin/mysql icm",
                                 "export PW=ab'cd'; /usr/bin/mysql -D icm", "echo don't; /usr/bin/mysql icm"])
def test_139_f1_closing_quote_word_end_keeps_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


@pytest.mark.parametrize("sep", ["\\;", "\\|", "\\("])
def test_139_f2_escaped_separator_truncation_is_unknown(sep):
    assert "db:mysql:@?" in _d("mysql a" + sep + "b " + "y" * 1100 + " -D prod " + "-X " * 400)


# 140차 1·2: 결합 플래그(-lc·-xc·-ec)·ssh 원격 명령 문자열 안의 경로형 mysql 은 명령 · 140차 3: -c 뒤 따옴표 폴더는 모호 → 과차단(보수)
@pytest.mark.parametrize("cmd", ["bash -lc '/usr/bin/mysql icm'", "sh -xc '/usr/bin/mysql icm'", "bash -ec \"/usr/bin/mysql -D icm\"",
                                 "ssh h '/usr/bin/mysql icm'", "ssh -p 22 user@h \"/opt/mysql/bin/mysql icm\""])
def test_140_combined_flag_and_ssh_quoted_path_is_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


def test_140_c_flag_quoted_folder_is_conservative():   # 141차: 140차 변경 없이도 통과하던 ls -c 대신 결합 플래그 뒤 모호한 따옴표 (옛 판은 폴더로 건너뜀)
    assert "db:mysql:localhost/dir" in _d("bash -lc 'C:/x/mysql dir'")


# 141차: -cl 순서·eval·watch 따옴표 안 경로형 mysql 은 명령 · ssh 는 같은 명령 조각 안일 때만 (; 뒤 cd 의 따옴표 폴더는 폴더)
@pytest.mark.parametrize("cmd", ["bash -cl '/usr/bin/mysql icm'", "eval '/usr/bin/mysql icm'", "watch -n1 '/usr/bin/mysql icm'"])
def test_141_more_command_string_forms(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


def test_141_ssh_only_in_same_segment():
    assert not [k for k in _d("ssh h 'x' ; cd 'C:/Program Files/MySQL/MySQL Server 8.0'") if k.startswith("db:")]


# 142차 A: ssh 앞 인자의 따옴표 안 ; & | 는 명령 경계가 아님 · 따옴표 낱말이 명령 조각 첫머리면 실행 파일
@pytest.mark.parametrize("cmd", ["ssh h \"a && b\" '/usr/bin/mysql icm'", "ssh h 'echo a;b' '/usr/bin/mysql icm'",
                                 "ssh h 'a' ; '/usr/bin/mysql icm'", "echo x | '/usr/bin/mysql' icm"])
def test_142_quoted_separators_do_not_hide_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


# 142차 B: c 가 든 긴 옵션(-Recurse·-Force·-force) 뒤 따옴표 폴더는 명령 문자열이 아님
@pytest.mark.parametrize("cmd", ["Get-ChildItem -Recurse \"C:/Program Files/MySQL/MySQL Server 8.0\"",
                                 "Remove-Item -Force 'C:/x/mysql dir/a'", "Copy-Item -Recurse 'C:/x/mysql dir'", "ls -force 'C:/x/mysql dir/a'"])
def test_142_long_c_option_quoted_folder_not_command(cmd):
    assert not [k for k in _d(cmd) if k.startswith("db:")]


# 142차 B 경계: 짧은 결합 플래그와 python -c 는 그대로 명령 문자열
@pytest.mark.parametrize("cmd", ["bash -lic '/usr/bin/mysql icm'", "python -c 'import os; os.system(\"/usr/bin/mysql icm\")'"])
def test_142_short_c_flags_still_command(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


# 143차 6: Invoke-Expression·iex 문자열 · psql 연결 문자열(libpq 키=값)
@pytest.mark.parametrize("cmd,key", [("Invoke-Expression 'C:/x/mysql.exe icm'", "db:mysql:localhost/icm"),
                                     ("iex \"C:/x/mysql.exe -D icm\"", "db:mysql:localhost/icm"),
                                     ("psql \"dbname=fin host=h\"", "db:postgres:h/fin"),
                                     ("psql 'host=h dbname=fin'", "db:postgres:h/fin"),
                                     ("psql \"dbname=fin host=$H\"", "db:postgres:@?")])
def test_143_iex_and_psql_conninfo(cmd, key):
    assert key in _d(cmd)


# 144차 D1~D4: 명령 문자열 안 \" · psql 연결 문자열(공백 값·-d/--dbname 값·dbname 없음·service·hostaddr·소켓·여러 host·-h 불일치) — 키 집합 전체 단언
@pytest.mark.parametrize("cmd,keys", [
    ('bash -c "echo \\"x\\"; /usr/bin/mysql icm"', {"db:mysql:localhost/icm"}),
    ('bash -c "echo \\"a\\" && /usr/bin/mysql -h db9 prod"', {"db:mysql:db9/prod"}),
    ('cmd /c "echo \\"x\\" & C:\\x\\bin\\mysql.exe -D icm"', {"db:mysql:localhost/icm"}),
    ('bash -c "FOO=\\"a b\\" /usr/bin/mysql icm"', {"db:mysql:localhost/icm"}),
    ("psql \"dbname='my db' host=h\"", {"db:postgres:h/@?"}),
    ('psql "dbname=my\\ db host=h"', {"db:postgres:h/@?"}),
    ('psql -d "dbname=fin host=h"', {"db:postgres:h/fin"}),
    ('psql --dbname="dbname=fin host=h"', {"db:postgres:h/fin"}),
    ('psql "host=h"', {"db:postgres:h/@?"}),
    ('psql "service=prod"', {"db:postgres:@?"}),
    ('psql "hostaddr=1.2.3.4 dbname=fin"', {"db:postgres:1.2.3.4/fin"}),
    ('psql "host=/var/run/postgresql dbname=fin"', {"db:postgres:localhost/fin"}),
    ('psql "host=a,b dbname=fin"', {"db:postgres:@?"}),
    ('psql -h h "dbname=fin host=other"', {"db:postgres:@?"}),
    ('psql -h h "dbname=fin host=h"', {"db:postgres:h/fin"}),
])
def test_144_escaped_quote_and_pg_conninfo(cmd, keys):
    assert {k for k in _d(cmd) if k.startswith("db:")} == keys


# 144차 경계: 따옴표 경로 속 폴더는 그대로 명령 아님
def test_144_quoted_folder_still_not_command():
    assert not [k for k in _d('ls "/opt/MySQL Server/bin/mysql icm"') if k.startswith("db:")]


# ── 12-28 완료 조건: compose 서비스가 어떤 DB 인지 compose 파일로 확인 · 모르면 UNKNOWN(충돌 가능) ─────────────
YML = """services:
  store:
    image: mysql:8.0
  fin:
    image: ${REG:-docker.io}/postgres:16
  web:
    image: nginx:${TAG:-latest}
  cache: {image: "redis:7"}
  app:
    build: .
    image: corp/app:1
  odd:
    image: ${IMG}
  corpdb:
    image: corp/icm-db:3
  hidden:
    image: corp/base:1
    volumes: ["data:/var/lib/mysql:rw"]
  child:
    extends: {file: other.yml, service: x}
"""


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    (tmp_path / "compose.yaml").write_text(YML, encoding="utf-8")
    return tmp_path


def _srv(cwd, cmd):
    r = ar.derive_resources({"command": cmd, "cwd": str(cwd)})
    return sorted(k[len("db-server:"):] for k, v in r.items() if k.startswith("db-server:") and v == "w")


def _wave_in(cwd, *cmds):
    by_id = {f"t{i}": {"id": f"t{i}", "command": c, "cwd": str(cwd)} for i, c in enumerate(cmds)}
    return ar._conflict_free(list(by_id), by_id)


@pytest.mark.parametrize("svc,want", [("store", ["mysql"]), ("fin", ["postgres"]), ("web", []), ("cache", []), ("app", ["@?"]),
                                      ("odd", ["@?"]), ("corpdb", ["@?"]), ("hidden", ["@?"]), ("child", ["@?"]), ("nosuch", ["@?"]),
                                      ("$SVC", ["@?"]), ("web cache", []), ("web store", ["mysql"]), ("web 2>/dev/null", [])])
def test_compose_service_kind_from_file(proj, svc, want):
    assert _srv(proj, f"docker compose restart {svc}") == want


def test_compose_alias_service_conflicts_only_with_same_db(proj):
    cmd = "docker compose restart store"
    assert (_wave_in(proj, LONG, cmd), _wave_in(proj, PG_LONG, cmd)) == (["t0"], ["t0", "t1"])


def test_compose_unknown_service_conflicts_with_every_server_db(proj):
    cmd = "docker compose restart app"
    assert (_wave_in(proj, LONG, cmd), _wave_in(proj, PG_LONG, cmd), _wave_in(proj, "pytest unit", cmd)) == (["t0"], ["t0"], ["t0", "t1"])


@pytest.mark.parametrize("body", [None, "services: [", "services:\n  web: !reset null\n", "", "[]"],
                         ids=["no_file", "broken", "unknown_tag", "empty", "not_mapping"])
def test_compose_unreadable_file_is_unknown(tmp_path, monkeypatch, body):
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    monkeypatch.setattr(ar, "_COMPOSE_NAMES", ("only-here.yaml",))      # 상위 폴더의 실제 compose 파일이 섞이지 않게
    if body is not None:
        (tmp_path / "only-here.yaml").write_text(body, encoding="utf-8")
    assert _srv(tmp_path, "docker compose restart web") == ["@?"]


def test_compose_file_option_forms_and_merge(proj):
    d = proj / "My Dir"
    d.mkdir()
    (d / "a.yml").write_text("services:\n  web:\n    image: nginx\n  data:\n    image: nginx\n", encoding="utf-8")
    (d / "b.yml").write_text("services:\n  data:\n    image: mariadb:11\n", encoding="utf-8")
    got = [_srv(proj, f"docker compose {o} restart data") for o in
           ('-f "My Dir/a.yml"', '-f "My Dir/a.yml" -f "My Dir/b.yml"', '--file="My Dir/b.yml"', "-f missing.yml", "-f $F", "-f -",
            '-p x -f "My Dir/b.yml"')]
    assert got == [[], ["mysql"], ["mysql"], ["@?"], ["@?"], ["@?"], ["mysql"]]


def test_compose_one_of_many_files_unreadable_is_unknown(proj):
    assert _srv(proj, "docker compose -f compose.yaml -f missing.yml restart web") == ["@?"]


def test_compose_override_file_and_parent_search(proj):
    (proj / "compose.override.yaml").write_text("services:\n  web:\n    image: mysql:9\n", encoding="utf-8")
    (proj / "sub").mkdir()
    assert (_srv(proj, "docker compose restart web"), _srv(proj / "sub", "docker compose restart web")) == (["mysql"], ["mysql"])


def test_compose_cd_folder_is_used_with_original_case(tmp_path, monkeypatch):
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    (tmp_path / "Stack").mkdir()
    (tmp_path / "Stack" / "compose.yml").write_text("services:\n  store:\n    image: postgres\n", encoding="utf-8")
    assert (_srv(tmp_path, "cd Stack && docker compose restart store"), _srv(tmp_path, "cd $D && docker compose restart store")) == (["postgres"], ["@?"])


@pytest.mark.parametrize("how", ["env", "dotenv", "inline", "project_dir", "env_file"])
def test_compose_file_chosen_elsewhere_is_unknown(proj, monkeypatch, how):
    cmd = "docker compose restart web"
    if how == "env":
        monkeypatch.setenv("COMPOSE_FILE", "other.yml")
    elif how == "dotenv":
        (proj / ".env").write_text("COMPOSE_FILE=other.yml\n", encoding="utf-8")
    else:
        cmd = {"inline": "COMPOSE_FILE=o.yml " + cmd, "project_dir": "docker compose --project-directory x restart web",
               "env_file": "docker compose --env-file x.env restart web"}[how]
    assert _srv(proj, cmd) == ["@?"]


def test_compose_redirect_only_is_still_whole(proj):
    assert _srv(proj, "docker compose restart 2>/dev/null") == ["mysql", "postgres"]


@pytest.mark.timing
def test_compose_many_commands_stay_linear_and_unknown_after_limit(proj):
    import time as _t
    t0 = _t.process_time()
    got = _srv(proj, "docker compose restart web ; " * 5000)
    assert (got, _t.process_time() - t0 < 3.0) == (["@?"], True)


def test_compose_commands_within_limit_are_all_checked(proj):
    assert _srv(proj, "docker compose restart web ; " * 19 + "docker compose restart store") == ["mysql"]


# 12-29: 정규식(re.I)은 ſ·ı 를 s·i 로 보는데 종류 표는 lower() 로 찾아 KeyError → 자원 판정 전체가 죽음
@pytest.mark.parametrize("cmd", ["my\u017fql -D icm", "mar\u0131adb -D icm", "my\u017fql://u@localhost/icm"])
def test_case_folded_client_name_does_not_crash(cmd):
    assert "db:mysql:localhost/icm" in _d(cmd)


@pytest.mark.parametrize("cmd, key, mode", [("\u0130NSERT into a.db", "db:a.db", "w"), ("sqlite3 a.SQL\u0130TE3", "db:a.sqli\u0307te3", "r"),
                                            ("gcloud conf\u0130g set x", "account:gcloud", "w"), ("mysqladm\u0130n shutdown", "db-server:mysql", "w")])
def test_dotted_capital_i_is_not_skipped(cmd, key, mode):
    """건너뛰는 조건은 정규식(re.I)과 글자 기준이 같아야 한다 — İ 는 casefold 로 두 글자가 돼 자원을 놓쳤다."""
    assert _d(cmd).get(key) == mode


def test_changed_files_is_unknown_when_git_fails(tmp_path):
    """git 이 실패하면 빈 목록이 아니라 None — 빈 목록이면 원래 있던 수정이 모두 그 작업이 바꾼 것으로 적혔다."""
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    ok = ar._changed_files(str(tmp_path))
    (tmp_path / ".git" / "index").write_bytes(b"broken")
    assert (ok, ar._changed_files(str(tmp_path))) == ([], None)


def test_changed_files_names_and_second_edit(tmp_path):
    """새 폴더를 폴더 이름 하나로, 한글 이름을 숫자 코드로 적던 것 · 이미 고쳐진 파일을 또 고치면 내용 지문이 달라진다."""
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "새 폴더").mkdir()
    f = tmp_path / "새 폴더" / "가.txt"
    f.write_text("1", encoding="utf-8")
    names = ar._changed_files(str(tmp_path))
    old = ar._file_marks(str(tmp_path), names)
    f.write_text("2", encoding="utf-8")
    assert (names, old == ar._file_marks(str(tmp_path), names)) == (["새 폴더/가.txt"], False)


@pytest.mark.parametrize("head_read, want", [(True, (True, ["a.txt", "b.txt", "c.txt"])), (False, (False, []))])
def test_run_dag_reports_files_it_changed_again_or_committed(tmp_path, monkeypatch, head_read, want):
    """run_dag 결과: 이미 고쳐져 있던 파일을 또 고친 것과, 고치고 커밋한 것도 바뀐 파일이다."""
    import subprocess

    def g(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=tmp_path, check=True, capture_output=True)
    g("init", "-q")
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text("1", encoding="utf-8")
    g("add", "-A")
    g("commit", "-qm", "i")
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")
    (tmp_path / "keep.txt").write_text("원래 있던 새 파일", encoding="utf-8")

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        (tmp_path / "a.txt").write_text("3", encoding="utf-8")
        g("mv", "b.txt", "c.txt")
        g("commit", "-qm", "b", "b.txt", "c.txt")
        return {"ok": True, "result": "x"}
    import repair_sandbox as sb
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 1, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    if not head_read:              # 시작 HEAD 조회만 실패 = 커밋한 파일을 알 수 없다 («변경 없음» 이 아니다)
        real, n = ar._head_sha, []
        monkeypatch.setattr(ar, "_head_sha", lambda cwd: real(cwd) if n else n.append(1))
    r = ar.run_dag([{"id": "t", "needs": ["read"], "prompt": "t"}], str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""})
    assert (r["changed_files_known"], r["changed_files"]) == want


def test_base_folder_is_restored_after_a_run_ends_or_fails():
    """R375#4: 끝난 실행의 기준 폴더가 남아 다음 판정이 그 폴더의 compose 파일을 보던 것."""
    seen = []

    def ok(tasks, cwd):
        seen.append(ar._base_cwd())

    def boom(tasks, cwd):
        raise RuntimeError("x")
    was = ar._base_cwd()
    ar._with_base_cwd(ok)([], "C:/other")
    with pytest.raises(RuntimeError):
        ar._with_base_cwd(boom)([], "C:/other")
    assert (seen, ar._base_cwd()) == (["C:/other"], was)
