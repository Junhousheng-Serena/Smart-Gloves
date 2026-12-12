"""从 Windows 直连网口部署。交互密码由系统 OpenSSH 和板端 sudo 处理。"""

import argparse
import http.client
import io
import json
import re
import shlex
import sqlite3
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from pathlib import Path


HERE = Path(__file__).resolve().parent
BOARD = HERE.parent
HOST = "192.168.50.2"
SSH = ["ssh", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8", "-o", "ForwardAgent=no"]
TARGET = "orangepi@" + HOST
FILES = (
    "server.py", "questions.py", "deepseek.py", "gestures.py", "gesture_clips.py",
    "sender.html", "receiver.html", "board.css", "common.js", "sender.js", "receiver.js",
    "scene-phrases.js", "gesture-replay.js", "test_gestures.py", "test_deepseek.py",
    "test_questions.py", "test_recovery.py",
)

# 只在已核对主机密钥的目标上解包。临时目录归 SSH 当前用户所有。
RECEIVE = """
import os, pathlib, platform, subprocess, tempfile
os.umask(0o077)
model = pathlib.Path('/proc/device-tree/model').read_bytes().rstrip(b'\\0').decode()
if platform.machine() != 'aarch64' or 'orangepi5' not in model.lower().replace(' ', ''):
    raise SystemExit('Unexpected board: ' + model)
with tempfile.TemporaryDirectory(dir=pathlib.Path.home(), prefix='.glove-deploy-') as tmp:
    subprocess.run(['tar', '-xzf', '-', '-C', tmp], check=True)
    subprocess.run(['/usr/bin/python3', '-B', 'install.py'], cwd=tmp, check=True)
"""


def package(seed, with_key):
    stream = io.BytesIO()
    with tarfile.open(mode="w:gz", fileobj=stream) as tar:
        def add(name, contents):
            info = tarfile.TarInfo(name)
            info.size = len(contents)
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(contents))

        for name in FILES:
            add("app/board/" + name, (BOARD / name).read_bytes())
        add("app/index.html", (BOARD.parent / "index.html").read_bytes())
        for name in ("install.py", "glove-board.service"):
            add(name, (HERE / name).read_bytes().replace(b"\r\n", b"\n"))
        if seed:
            src = (BOARD / "messages.sqlite3").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(src, uri=True)) as db, closing(sqlite3.connect(":memory:")) as copy:
                db.backup(copy)
                if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("Windows 消息库完整性检查未通过")
                copy.execute("VACUUM")
                add("seed.sqlite3", copy.serialize())
        if with_key:
            sys.path.insert(0, str(BOARD))
            from deepseek import api_key
            key = api_key()
            if not re.fullmatch(r"[A-Za-z0-9_.-]{8,256}", key):
                raise RuntimeError("未找到可迁移的 DeepSeek 凭据")
            add("deepseek.env", ("DEEPSEEK_API_KEY=" + key + "\n").encode("ascii"))
    return stream.getvalue()


def get(path):
    with closing(http.client.HTTPConnection(HOST, 8765, timeout=3)) as connection:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{path} 返回 {response.status}")
        return response.read()


def snapshot():
    for path in ("/", "/receive", "/hand-model?view=hand", "/sender.js", "/receiver.js"):
        if not get(path):
            raise RuntimeError("资源为空 " + path)
    return {path: json.loads(get(path)) for path in ("/api/conversation", "/api/vocabulary")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true", help="仅在板端没有数据库时迁入 Windows 快照")
    parser.add_argument("--with-key", action="store_true", help="仅在板端没有凭据配置时迁入当前 DeepSeek 密钥")
    parser.add_argument("--reboot", action="store_true", help="检查服务后重启整块香橙派并验证恢复")
    parser.add_argument("--report", type=Path, help="写入不含对话和密钥的阶段报告")
    args = parser.parse_args()

    def log(text):
        print(text, flush=True)
        if args.report:
            with args.report.open("a", encoding="utf-8") as out:
                print(text, file=out)

    try:
        log("准备部署到香橙派 192.168.50.2。请按终端提示输入密码，输入时不会显示字符。")
        archive = package(args.seed, args.with_key)
        remote = "/usr/bin/python3 -c " + shlex.quote(RECEIVE) + " 2>&1"
        options = [*SSH]
        if args.report:
            options.extend(["-E", str(args.report.with_suffix(".ssh.log"))])
        result = subprocess.run([*options, "-T", TARGET, remote], input=archive, stdout=subprocess.PIPE)
        del archive
        if result.returncode:
            for msg in result.stdout.decode("utf-8", "replace").splitlines()[-22:]:
                if not re.search(r"sk-|api_key|password|secret|authorization", msg, re.I):
                    log(msg)
            result.check_returncode()
        line = next(line for line in result.stdout.splitlines() if line.startswith(b"BOARD_RESULT "))
        info = json.loads(line.split(b" ", 1)[1])
        log("板端安装与服务重启测试通过 " + json.dumps(info, ensure_ascii=False))
        if json.loads(get("/api/health"))["boot"] != info["boot"]:
            raise RuntimeError("HTTP 服务与部署目标不一致")
        before = snapshot()
        log("SSH 已退出，Windows 已读取两个页面、三维手、消息与词表。")
        log("请再次登录，验证系统开机服务。" + ("检查通过后将重启香橙派。" if args.reboot else ""))
        command = """set -eu
if [ "$(loginctl show-user orangepi -p Linger --value)" != yes ]; then
    sudo loginctl enable-linger orangepi
fi
test "$(loginctl show-user orangepi -p Linger --value)" = yes
systemctl --user is-enabled glove-board.service
systemctl --user is-active glove-board.service
"""
        if args.reboot:
            command += "sudo systemctl reboot\n"
        control = subprocess.run([*SSH, "-t", TARGET, command])
        if control.returncode and not (args.reboot and control.returncode == 255):
            raise RuntimeError("开机服务或重启命令未完成，请查看终端")
        if args.reboot:
            log("等待香橙派重新开机，期间不通过 SSH 登录。")
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                time.sleep(3)
                try:
                    status = json.loads(get("/api/health"))
                    if status.get("service") == "glove-board" and status.get("boot") and status["boot"] != info["boot"]:
                        break
                except (OSError, http.client.HTTPException, RuntimeError, ValueError):
                    continue
            else:
                raise RuntimeError("未在 180 秒内确认新系统启动和服务就绪")
            log("启动标识已变化，未登录 SSH 时服务已自动上线。")
        else:
            time.sleep(12)
        after = snapshot()
        if before != after:
            raise RuntimeError("两次读取的消息或词表有变化，需确认期间是否有人使用沟通板")
        conv = after["/api/conversation"]
        log(f"恢复核对通过。消息 {len(conv['messages'])} 条，短句 {len(after['/api/vocabulary']['phrases'])} 条，"
            f"待回答问题 {int(bool(conv['question']))} 条，记忆 {len(conv['memory']['turns'])} 轮。")
        log("完成。表达页 http://192.168.50.2:8765/  接收页 http://192.168.50.2:8765/receive")
        return 0
    except Exception as error:
        if isinstance(error, subprocess.CalledProcessError):
            log(f"部署中止，SSH 返回 {error.returncode}。请查看终端中的错误提示。")
        else:
            log(f"部署中止，{type(error).__name__} {error}")
        return 1


if __name__ == "__main__":
    code = main()
    if code and sys.stdin.isatty() and "--report" in sys.argv:
        input("按回车关闭此窗口。")
    sys.exit(code)
