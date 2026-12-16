"""Real PostgreSQL, private Unix socket, no inherited database configuration."""
from .local_pg import private_cluster
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from time import monotonic, sleep


import pytest

psycopg = pytest.importorskip("psycopg")
ROOT = Path(__file__).parent


@pytest.fixture(scope="module")
def cluster():
    if not find_spec("pgserver"):
        pytest.skip("install pgserver to run PostgreSQL tests")
    with private_cluster() as socket:
        yield socket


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
        for file in ("schema.sql",):
            conns[0].execute((ROOT / file).read_text())
        yield conns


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
