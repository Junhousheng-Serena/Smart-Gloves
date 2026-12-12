"""从 Windows 通过 OpenSSH 启用或恢复香橙派有线网关。"""

import argparse
import ipaddress
import json
from pathlib import Path
import shlex
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dns", type=ipaddress.IPv4Address, nargs="+", help="Windows 上网接口的 IPv4 DNS")
    group.add_argument("--restore", action="store_true", help="恢复首次配置前的网关与 DNS")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    body = Path(__file__).with_name("board_network.py").read_text(encoding="utf-8")
    option = "restore" if args.restore else "enable " + " ".join(map(str, args.dns))
    command = "sudo -v && /usr/bin/python3 -c " + shlex.quote(body) + " " + option
    print("请登录香橙派，按提示验证 sudo。保持网口地址 192.168.50.2 不变。", flush=True)
    ssh = ["ssh", "-t", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
           "orangepi@192.168.50.2", command]
    with subprocess.Popen(ssh, stdout=subprocess.PIPE) as proc:
        buf = b""
        while chunk := proc.stdout.read1(4096):
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if args.report and line.startswith(b"LINK_RESULT "):
                    data = json.loads(line.split(b" ", 1)[1])
                    with args.report.open("a", encoding="utf-8") as out:
                        print(json.dumps(data), file=out)
        code = proc.wait()
    if args.report:
        with args.report.open("a", encoding="utf-8") as out:
            print(json.dumps({"exit": code}), file=out)
        if code:
            input("检查未通过，请保留错误提示。按回车关闭窗口。")
    return code


if __name__ == "__main__":
    sys.exit(main())
