"""Real PostgreSQL, private Unix socket, no inherited database configuration."""
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")
ROOT = Path(__file__).parent


@pytest.fixture(scope="module")
def cluster():
    spec = find_spec("pgserver")
    if not spec:
        pytest.skip("install pgserver to run PostgreSQL tests")
    binary = Path(spec.origin).parent / "pginstall/bin"
    with TemporaryDirectory(prefix="h4-", dir="/tmp") as tmp:
        data = Path(tmp) / "data"
        env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}

        def run(name, *args):
            subprocess.run([binary / name, "-D", data, *args], check=True,
                           env=env, timeout=35, stdout=subprocess.DEVNULL)

        run("initdb", "-U", "h4", "-A", "trust", "-E", "UTF8", "--no-locale")
        run("pg_ctl", "-w", "-t", "20", "-l", tmp + "/log", "-o",
            f"-k {tmp} -c listen_addresses='' -c unix_socket_permissions=0700", "start")
        try:
            yield tmp
        finally:
            run("pg_ctl", "-m", "fast", "-w", "stop")


@pytest.fixture(scope="module")
def connections(cluster):
    from contextlib import ExitStack
    with ExitStack() as stack:
        conns = [stack.enter_context(psycopg.connect(
            host=cluster, hostaddr="", dbname="postgres", port=5432, user="h4",
            autocommit=True, connect_timeout=4, options="-c statement_timeout=8000"
        )) for _ in range(3)]
        assert len({c.info.backend_pid for c in conns}) == 3
        print("PostgreSQL", conns[0].info.server_version,
              "backend PIDs", [c.info.backend_pid for c in conns])
        for file in ("draft.sql", "check.sql"):
            conns[0].execute((ROOT / file).read_text())
        yield conns


@pytest.fixture
def station(connections):
    c = connections[0]
    s, a, b, d = [uuid4() for _ in range(4)]
    c.execute("INSERT INTO h4_demo.station(id) VALUES (%s)", (s,))
    for actor in (a, b, d):
        c.execute("INSERT INTO h4_demo.member VALUES (%s,%s)", (s, actor))
    assert switch(c, s, a, 0)["outcome"] == "changed"
    return s, a, b, d


def switch(conn, s, actor, version, request=None):
    return conn.execute("SELECT h4_demo.change_binding(%s,%s,%s,%s)",
                        (s, actor, version, request or uuid4())).fetchone()[0]


def contend(connections, first, second, rollback=False):
    """Hold transaction A until an independent observer proves B is blocked by A."""
    a, b, observer = connections
    with ThreadPoolExecutor(1) as pool:
        with a.transaction(force_rollback=rollback):
            one = first(a)
            future = pool.submit(second, b)
            limit = monotonic() + 4
            while not observer.execute(
                "SELECT %s = ANY(pg_blocking_pids(%s))",
                (a.info.backend_pid, b.info.backend_pid)
            ).fetchone()[0]:
                if future.done():
                    pytest.fail(f"second transaction bypassed lock: {future.result()}")
                assert monotonic() < limit, "no verified lock wait"
                sleep(.01)
        return one, future.result(timeout=9)


def binding(c, s):
    return c.execute("""SELECT st.version, se.actor FROM h4_demo.station st
        JOIN h4_demo.session se ON se.station_id=st.id AND se.version=st.version
        WHERE st.id=%s AND ended_at IS NULL""", (s,)).fetchall()


@pytest.mark.parametrize("mode", ["conflict", "same_id", "rollback"])
def test_switch_race(connections, station, mode):
    s, _, b, d = station
    rid = uuid4()
    first, second = contend(
        connections, lambda c: switch(c, s, b, 1, rid),
        lambda c: switch(c, s, b, 1, rid) if mode == "same_id" else switch(c, s, d, 1),
        rollback=mode == "rollback")
    assert first["outcome"] == "changed"
    if mode == "same_id":
        assert first == second
    elif mode == "rollback":
        assert second["outcome"] == "changed"
        assert not connections[2].execute("SELECT FROM h4_demo.request WHERE id=%s", (rid,)).fetchall()
    else:
        assert second["outcome"] == "VERSION_CONFLICT"
    assert binding(connections[2], s) == [(2, d if mode == "rollback" else b)]
    assert connections[2].execute("SELECT count(*) FROM h4_demo.session WHERE station_id=%s",
                                  (s,)).fetchone()[0] == 2


@pytest.mark.parametrize("kind", ["water", "food"])
@pytest.mark.parametrize("start_first", [True, False])
def test_start_vs_switch(connections, station, kind, start_first):
    s, a, b, _ = station
    device = uuid4()
    connections[2].execute("INSERT INTO h4_demo.device VALUES (%s,%s,%s)", (device, s, kind))

    def start(c):
        # Minimal test writer, not a deployed start RPC.
        with c.transaction():
            v = c.execute("SELECT version FROM h4_demo.station WHERE id=%s FOR UPDATE",
                          (s,)).fetchone()[0]
            if v != 1:
                return "VERSION_CONFLICT"
            return c.execute("""INSERT INTO h4_demo.event
                (id,station_id,device_id,session_id,version,actor,expires_at)
                SELECT gen_random_uuid(),station_id,%s,id,version,actor,
                       clock_timestamp()+interval '60 seconds'
                FROM h4_demo.session WHERE station_id=%s AND ended_at IS NULL
                RETURNING actor""", (device, s)).fetchone()[0]

    def change(c):
        return switch(c, s, b, 1)["outcome"]

    if start_first:
        assert contend(connections, start, change) == (a, "MEASUREMENT_IN_PROGRESS")
        assert binding(connections[2], s) == [(1, a)]
    else:
        assert contend(connections, change, start) == ("changed", "VERSION_CONFLICT")
        assert binding(connections[2], s) == [(2, b)]
        assert not connections[2].execute("SELECT FROM h4_demo.event WHERE station_id=%s",
                                          (s,)).fetchall()
