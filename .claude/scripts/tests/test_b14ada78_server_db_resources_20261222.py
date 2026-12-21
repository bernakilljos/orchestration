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
