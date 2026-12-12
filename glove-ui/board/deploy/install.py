"""在香橙派的临时上传目录中以 orangepi 用户运行。"""

import hashlib
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path


STAGE = Path(__file__).resolve().parent
HOME = Path.home()
DATA = HOME / ".local/share/glove-board"
CONFIG = HOME / ".config/glove-board"
DB = DATA / "messages.sqlite3"
UNIT = HOME / ".config/systemd/user/glove-board.service"
CURRENT = DATA / "current"


def ctl(*args, check=True):
    return subprocess.run(["systemctl", "--user", *args], check=check)


def switch(release):
    link = DATA / (".next-" + str(os.getpid()))
    link.symlink_to(release)
    link.replace(CURRENT)


def backup(source, dest):
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed")


def wait_ready():
    for _ in range(20):
        try:
            with closing(http.client.HTTPConnection("192.168.50.2", 8765, timeout=2)) as connection:
                connection.request("GET", "/api/health")
                reply = connection.getresponse()
                if reply.status == 200 and json.load(reply).get("service") == "glove-board":
                    ctl("is-active", "--quiet", UNIT.name)
                    return
        except (OSError, http.client.HTTPException, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError("glove-board did not become ready")


def deploy():
    os.umask(0o077)
    if sys.version_info < (3, 10):
        raise RuntimeError("Python 3.10 or later required")
    source = STAGE / "app"
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover"], cwd=source / "board", check=True)
    for directory in (DATA / "releases", DATA / "backups", CONFIG, UNIT.parent):
        directory.mkdir(parents=True, exist_ok=True)
    if (UNIT.exists() and not CURRENT.is_symlink()) or (CURRENT.exists() and not CURRENT.is_symlink()):
        raise RuntimeError("Existing installation is not managed by this installer")
    old = CURRENT.resolve() if CURRENT.is_symlink() else None
    if old and old.parent != DATA / "releases":
        raise RuntimeError("Unexpected current release")
    if not old:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("192.168.50.2", 8765))
    tag = time.strftime("%Y%m%d-%H%M%S") + "-" + str(os.getpid())
    release = DATA / "releases" / tag
    shutil.move(str(source), release)
    old_unit = UNIT.read_bytes() if UNIT.exists() else None
    seed = STAGE / "seed.sqlite3"
    env = CONFIG / "deepseek.env"
    if not env.exists() and (STAGE / "deepseek.env").exists():
        (STAGE / "deepseek.env").replace(env)
        env.chmod(0o600)
    if old:
        ctl("stop", UNIT.name)
    try:
        if DB.exists():
            backup(DB, DATA / "backups" / (tag + ".sqlite3"))
        elif seed.exists():
            temp = DATA / (tag + ".sqlite3")
            backup(seed, temp)
            temp.replace(DB)
        switch(release)
        (STAGE / UNIT.name).replace(UNIT)
        ctl("daemon-reload")
        ctl("enable", "--now", UNIT.name)
        wait_ready()
        ctl("restart", UNIT.name)
        wait_ready()
        ctl("is-enabled", "--quiet", UNIT.name)
    except Exception:
        ctl("stop", UNIT.name, check=False)
        if old and old_unit is not None:
            switch(old)
            UNIT.write_bytes(old_unit)
            ctl("daemon-reload")
            ctl("start", UNIT.name)
        else:
            ctl("disable", UNIT.name, check=False)
        raise
    with closing(sqlite3.connect(DB)) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Board database check failed")
    try:
        with closing(http.client.HTTPSConnection("api.deepseek.com", timeout=5)) as https:
            https.connect()
        tls = "ok"
    except OSError as exc:
        tls = type(exc).__name__
    boot = Path("/proc/sys/kernel/random/boot_id").read_bytes()
    print("BOARD_RESULT " + json.dumps({
        "release": tag, "tests": "ok", "restart": "ok", "deepseek_tls": tls,
        "key_file": env.is_file(), "boot": hashlib.sha256(b"glove-board:" + boot).hexdigest()[:16]
    }), flush=True)


if __name__ == "__main__":
    deploy()
