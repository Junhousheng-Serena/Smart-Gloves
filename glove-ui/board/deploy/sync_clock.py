"""一次性按 Windows 当前时间校准直连香橙派，并只读检查板端联网状态。"""

import argparse
import json
import shlex
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path


# 两端只使用 SSH 会话中的回环地址。收到 sudo 确认后才取时间，避免把输密码的等待计入误差。
class Timestamp(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.sendall(str(time.time()).encode("ascii"))


CHECK = """
import http.client, json, pathlib, socket, subprocess, sys, time
from contextlib import closing

def run(*args, timeout=10):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)

port, start = int(sys.argv[1]), float(sys.argv[2])
model = pathlib.Path('/proc/device-tree/model').read_bytes().rstrip(b'\\0').decode()
if 'orangepi5' not in model.lower().replace(' ', ''):
    raise SystemExit('Unexpected board model')
def sample():
    with socket.create_connection(('127.0.0.1',port), timeout=4) as peer:
        now = float(peer.makefile('rb').read(48))
    if not start - 1 <= now <= start + 900:
        raise ValueError('Clock sample expired')
    return now

report = {}
report['old_offset_s'] = round(time.time()-sample())
if abs(report['old_offset_s']) > 1:
    subprocess.run(['sudo','-n','date','-u','--set=@%.3f' % sample()], check=True)
report['offset_s'] = round(time.time()-sample(), 3)
report['rtc'] = 'unavailable'
if pathlib.Path('/dev/rtc0').exists():
    try:
        mode = run('timedatectl','show','-p','LocalRTC','--value').stdout.strip()
        if mode in ('yes','no'):
            result = run('sudo','-n','hwclock','--systohc','--noadjfile',
                         '--localtime' if mode=='yes' else '--utc',timeout=6)
            report['rtc'] = 'updated' if result.returncode == 0 else 'unavailable'
    except (OSError,subprocess.TimeoutExpired):
        report['rtc'] = 'unavailable'
print('CLOCK_RESULT ' + json.dumps(report),flush=True)
net = {}
for family in ('-4','-6'):
    net['default_route' + family] = bool(run('ip',family,'route','show','default').stdout.strip())
cfg = pathlib.Path('/etc/resolv.conf')
net['resolver'] = [line.split()[1] for line in cfg.read_text().splitlines()
                   if line.startswith('nameserver ') and len(line.split())>=2] if cfg.exists() else []
try:
    net['dns'] = run('getent','ahosts','api.deepseek.com',timeout=8).returncode == 0
except subprocess.TimeoutExpired:
    net['dns'] = False
if net['dns']:
    try:
        with closing(http.client.HTTPSConnection('api.deepseek.com',timeout=5)) as conn:
            conn.connect()
        net['tls']='ok'
    except OSError as exc:
        net['tls']=type(exc).__name__
else:
    net['tls']='unresolved'
print('NETWORK_RESULT ' + json.dumps(net),flush=True)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    print("请登录香橙派并按提示验证 sudo。仅校准时间和检查网络，完成后连接自动关闭。", flush=True)
    with socketserver.TCPServer(("127.0.0.1", 0), Timestamp) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        remote = "sudo -v && /usr/bin/python3 -c " + shlex.quote(CHECK) + f" {port} {time.time()}"
        command = ["ssh", "-t", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
                   "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{port}:127.0.0.1:{port}",
                   "orangepi@192.168.50.2", remote]
        with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
            buf = b""
            while chunk := proc.stdout.read1(4096):
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if args.report and line.startswith((b"CLOCK_RESULT ", b"NETWORK_RESULT ")):
                        name, value = line.split(b" ", 1)
                        with args.report.open("a", encoding="utf-8") as out:
                            print(name.decode(), json.dumps(json.loads(value)), file=out)
            code = proc.wait()
        server.shutdown()
    if args.report:
        with args.report.open("a", encoding="utf-8") as out:
            print("SSH_EXIT", code, file=out)
        if code:
            input("校时检查未完成，请保留错误提示。按回车关闭窗口。")
    return code


if __name__ == "__main__":
    sys.exit(main())
