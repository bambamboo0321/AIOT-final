"""Real PostgreSQL, private Unix socket, no inherited database configuration."""
import subprocess
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def private_cluster():
    spec = find_spec("pgserver")
    if not spec:
        raise RuntimeError("install pgserver to run PostgreSQL tests")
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
