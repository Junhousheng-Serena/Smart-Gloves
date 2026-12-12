"""按板端单调时间回放 SQLite 中选定的一段五指数据。"""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def load_frames(database, first_id, last_id):
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        frames = connection.execute(
            """SELECT id, source, seq, mono_us, thumb, index_finger, middle, ring, little
               FROM frames WHERE id BETWEEN ? AND ? ORDER BY id""",
            (first_id, last_id),
        ).fetchall()

    if not frames or frames[0]["id"] != first_id or frames[-1]["id"] != last_id:
        raise ValueError("数据库中缺少指定的起始或结束记录，请核对文件名和 id")
    for previous, current in zip(frames, frames[1:]):
        if (current["source"] != previous["source"] or current["seq"] <= previous["seq"]
                or current["mono_us"] < previous["mono_us"]):
            raise ValueError("所选记录的来源改变、序号重新开始或时间倒退，请选择同一次录制")
    return frames


def replay(frames):
    interactive = sys.stdout.isatty()
    first, last = frames[0], frames[-1]
    print(f"source=replay recorded_source={first['source']}", flush=True)
    first_us = first["mono_us"]
    started_ns = time.monotonic_ns()
    previous_width = 0
    for _, _, sequence, timestamp_us, *fingers in frames:
        # 每帧对齐到同一个起点，避免把前一帧的打印耗时累加进后续间隔。
        due_ns = started_ns + (timestamp_us - first_us) * 1000
        remaining_ns = due_ns - time.monotonic_ns()
        if remaining_ns > 0:
            time.sleep(remaining_ns / 1_000_000_000)
        values = ",".join(str(value) for value in fingers)
        line = f"seq={sequence} mono_us={timestamp_us} fingers=[{values}]"
        if interactive:
            print("\r" + line.ljust(previous_width), end="", flush=True)
            previous_width = len(line)
        else:
            print(line, flush=True)

    elapsed_ms = (time.monotonic_ns() - started_ns) / 1_000_000
    if interactive:
        print()
    recorded_ms = (last["mono_us"] - first_us) / 1000
    print(f"replayed frames={len(frames)} first_seq={first['seq']} last_seq={last['seq']} "
          f"recorded_ms={recorded_ms:.3f} elapsed_ms={elapsed_ms:.3f}")


def serve_web(frames, host, port):
    first_us = frames[0]["mono_us"]
    clip = {
        "source": frames[0]["source"],
        "frames": [
            {"seq": seq, "at_us": mono_us - first_us, "fingers": fingers}
            for _, _, seq, mono_us, *fingers in frames
        ],
    }
    template = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    marker = "<!-- recorded-clip -->"
    if marker not in template:
        raise ValueError("请将新版 index.html 与 replay.py 放在同一目录")
    # JSON 内的文本不能提前结束 HTML 的 script 元素。
    encoded = json.dumps(clip, separators=(",", ":")).replace("<", "\\u003c")
    page = template.replace(marker, f'<script id="recorded-clip" type="application/json">{encoded}</script>').encode("utf-8")

    class ReplayPage(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.partition("?")[0] not in ("/", "/index.html"):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    with ThreadingHTTPServer((host, port), ReplayPage) as server:
        print(f"网页回放 http://{host}:{server.server_port}/  共 {len(frames)} 帧", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="录制数据库路径")
    parser.add_argument("first_id", type=int, help="第一条记录的数据库 id")
    parser.add_argument("last_id", type=int, help="最后一条记录的数据库 id（包含）")
    parser.add_argument("--web", metavar="IP", help="在指定的本机 IP 上提供网页回放")
    parser.add_argument("--port", type=int, default=8001, help="网页回放端口，默认为 8001")
    args = parser.parse_args()
    if not 1 <= args.first_id <= args.last_id <= 2**63 - 1:
        parser.error("起止 id 必须是有效的正整数，且起始 id 不能大于结束 id")
    if not 0 <= args.port <= 65535:
        parser.error("端口必须在 0 到 65535 之间")
    try:
        selection = load_frames(args.database, args.first_id, args.last_id)
        if args.web:
            serve_web(selection, args.web, args.port)
        else:
            replay(selection)
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
