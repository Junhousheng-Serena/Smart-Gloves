"""智能手套无声沟通板，供一个表达者和一个接收者共用。"""

import argparse
import getpass
import hashlib
import ipaddress
import json
import os
import re
import sqlite3
import threading
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from gesture_clips import CLIPS, replay_clip
from deepseek import SuggestionError, generate, phrases, short_text
from questions import (MEMORY_LIMIT, QuestionConflict, ask, checked_turns, confirm_reply,
                       current_question, initialize_questions, prepare_options, recent_turns,
                       reset_memory)


ROOT = Path(__file__).resolve().parent
VOCABULARY = {
    "actions": [
        {"id": "give", "label": "递给我", "pattern": "请把{item}递给我"},
        {"id": "put_back", "label": "放回去", "pattern": "请把{item}放回原处"},
    ],
    "objects": [
        {"id": "book", "label": "书", "places": [
            {"id": "window", "label": "靠窗那本"},
            {"id": "door", "label": "靠门那本"},
        ]},
        {"id": "bookmark", "label": "书签", "places": [
            {"id": "window", "label": "靠窗那枚"},
            {"id": "door", "label": "靠门那枚"},
        ]},
    ],
}
ASSETS = {
    "/": ("sender.html", "text/html"),
    "/receive": ("receiver.html", "text/html"),
    "/board.css": ("board.css", "text/css"),
    "/common.js": ("common.js", "text/javascript"),
    "/sender.js": ("sender.js", "text/javascript"),
    "/gesture-replay.js": ("gesture-replay.js", "text/javascript"),
    "/scene-phrases.js": ("scene-phrases.js", "text/javascript"),
    "/hand-model": ("../index.html", "text/html"),
    "/receiver.js": ("receiver.js", "text/javascript"),
}
PUBLIC_COLUMNS = "id, text, sent_at, seen_at"


def compose(selection):
    if not isinstance(selection, list) or len(selection) != 3:
        raise ValueError("请依次选择动作、物品和位置")
    action_id, object_id, place_id = selection
    try:
        action = next(x for x in VOCABULARY["actions"] if x["id"] == action_id)
        obj = next(x for x in VOCABULARY["objects"] if x["id"] == object_id)
        place = next(x for x in obj["places"] if x["id"] == place_id)
    except StopIteration:
        raise ValueError("所选内容不在看书词表中") from None
    return action["pattern"].format(item=place["label"] + obj["label"])


def initialize(database):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY,
            request_key TEXT NOT NULL UNIQUE,
            text TEXT NOT NULL,
            sent_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            seen_at TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS scene_phrases (
            id INTEGER PRIMARY KEY, scene TEXT NOT NULL, text TEXT NOT NULL, UNIQUE(scene, text)
        )""")
        initialize_questions(db)


def saved_phrases(db):
    return [dict(r) for r in db.execute("SELECT id, scene, text FROM scene_phrases ORDER BY id")]


class BoardServer(ThreadingHTTPServer):
    """默认仅本机使用。直连部署时只额外接受指定的电脑。"""

    def __init__(self, host, port, database, client=None):
        address = ipaddress.IPv4Address(host)
        if address.is_unspecified or address.is_multicast or not address.is_private:
            raise ValueError("请选择本机或直连网口的具体 IPv4 地址")
        self.clients = {str(address)}
        if not address.is_loopback:
            if not client:
                raise ValueError("直连模式需要用 --client 指定电脑的 IPv4 地址")
            self.clients.add(str(ipaddress.IPv4Address(client)))
        self.database = database.resolve()
        boot = Path("/proc/sys/kernel/random/boot_id")
        self.boot = hashlib.sha256(b"glove-board:" + boot.read_bytes()).hexdigest()[:16] if boot.is_file() else None
        self.ai_slot = threading.BoundedSemaphore(1)
        super().__init__((str(address), port), BoardHandler)

    def verify_request(self, request, client_address):
        return client_address[0] in self.clients


class BoardHandler(BaseHTTPRequestHandler):
    def valid_origin(self):
        address, port = self.server.server_address
        names = {address}
        if address == "127.0.0.1":
            names.add("localhost")
        hosts = {f"{name}:{port}" for name in names}
        if port == 80:
            hosts.update(names)
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in hosts and (origin is None or origin == "http://" + host)

    def respond(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, data):
        self.respond(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def connect(self):
        db = sqlite3.connect(self.server.database)
        db.row_factory = sqlite3.Row
        return db

    def do_GET(self):
        if not self.valid_origin():
            self.json(403, {"error": "请使用沟通板的实际地址。"})
            return
        path = urlsplit(self.path).path
        if path == "/api/health":
            try:
                with closing(self.connect()) as db:
                    db.execute("SELECT id,seen_at FROM messages LIMIT 1")
                    db.execute("SELECT id FROM scene_phrases LIMIT 1")
                    db.execute("SELECT id,remember FROM questions LIMIT 1")
                self.json(200, {"service": "glove-board", "status": "ok", "boot": self.server.boot})
            except sqlite3.Error:
                self.json(503, {"error": "消息数据库未就绪"})
        elif path in ASSETS:
            name, kind = ASSETS[path]
            self.respond(200, (ROOT / name).read_bytes(), kind)
        elif path == "/api/vocabulary":
            try:
                with closing(self.connect()) as db:
                    saved = saved_phrases(db)
                self.json(200, {**VOCABULARY, "phrases": saved})
            except sqlite3.Error:
                self.json(503, {"error": "暂时无法读取本地词表"})
        elif path == "/api/gesture-clips":
            self.json(200, [{"id": key, "label": clip[0]} for key, clip in CLIPS.items()])
        elif path.startswith("/api/gesture-clips/"):
            key = path[len("/api/gesture-clips/"):]
            if key in CLIPS:
                self.json(200, replay_clip(key))
            else:
                self.json(404, {"error": "找不到这个模拟片段"})
        elif path in ("/api/messages", "/api/conversation"):
            try:
                with closing(self.connect()) as db:
                    if path == "/api/conversation":
                        db.execute("BEGIN")
                        rows = db.execute("""SELECT m.id, m.text, m.sent_at, m.seen_at,
                                           q.text AS question, q.id AS question_id
                                           FROM messages m LEFT JOIN questions q ON q.answer_id=m.id
                                           ORDER BY m.id DESC""")
                        data = {"messages": [dict(r) for r in rows], "question": current_question(db),
                                "memory": {"limit": MEMORY_LIMIT, "turns": recent_turns(db)}}
                    else:
                        data = [dict(r) for r in db.execute(f"SELECT {PUBLIC_COLUMNS} FROM messages ORDER BY id DESC")]
                self.json(200, data)
            except sqlite3.Error:
                self.json(503, {"error": "暂时无法读取消息记录"})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.valid_origin():
            self.json(403, {"error": "请从当前沟通板页面发起请求。"})
            return
        path = urlsplit(self.path).path
        receipt = re.fullmatch(r"/api/messages/([1-9][0-9]{0,18})/seen", path)
        if path not in ("/api/messages", "/api/suggestions", "/api/phrases",
                        "/api/questions", "/api/questions/cancel", "/api/conversation/reset") and not receipt:
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self.json(415, {"error": "需要 JSON 请求"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError("请求大小无效")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("需要 JSON 对象")
            if path == "/api/questions":
                self.ask_question(payload)
            elif path == "/api/conversation/reset":
                with closing(self.connect()) as db, db:
                    reset_memory(db, payload.get("last_turn"))
                self.json(200, {"limit": MEMORY_LIMIT, "turns": []})
            elif path == "/api/questions/cancel":
                number = payload.get("question_id")
                if type(number) is not int or not 1 <= number <= 2**63 - 1:
                    raise ValueError("问题编号无效")
                with closing(self.connect()) as db, db:
                    db.execute("UPDATE questions SET cancelled=1 WHERE id=? AND answer_id IS NULL", (number,))
                    row = db.execute("SELECT cancelled FROM questions WHERE id=?", (number,)).fetchone()
                    if not row or not row["cancelled"]:
                        raise QuestionConflict("问题已收到回答或已失效。")
                self.json(200, {"cancelled": True})
            elif path == "/api/suggestions":
                self.suggest(payload)
            elif path == "/api/phrases":
                scene = short_text(payload.get("scene"), 120, "场景")
                selected = phrases(payload.get("phrases"))
                with closing(self.connect()) as db, db:
                    db.executemany("INSERT INTO scene_phrases(scene, text) VALUES (?, ?) ON CONFLICT(scene, text) DO NOTHING",
                                   [(scene, text) for text in selected])
                    saved = saved_phrases(db)
                self.json(200, saved)
            elif receipt:
                self.mark_seen(int(receipt[1]))
            else:
                self.confirm(payload)
        except (ValueError, UnicodeError) as error:
            self.json(400, {"error": str(error)})
        except QuestionConflict as error:
            self.json(409, {"error": str(error)})
        except sqlite3.Error:
            self.json(503, {"error": "暂时无法保存，请重试"})

    def ask_question(self, payload):
        key = payload.get("request_key")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("缺少有效的提问编号")
        use_ai = payload.get("use_ai", False)
        if type(use_ai) is not bool:
            raise ValueError("请选择回答生成方式")
        remember = payload.get("remember", False)
        question = short_text(payload.get("text"), 120, "问题")
        with closing(self.connect()) as db, db:
            number, created = ask(db, key, question, use_ai, remember)
            # 仅从本机已确认的记录取上下文，在同一个事务中固定本次提问看到的内容。
            history = checked_turns(db, payload.get("last_turn")) if created and remember else []
        if created and use_ai:
            prepare_options(self.server, number, question, history)
        self.json(201 if created else 200, {"id": number})

    def suggest(self, payload):
        scene = short_text(payload.get("scene"), 120, "场景")
        if not self.server.ai_slot.acquire(blocking=False):
            self.json(429, {"error": "正在生成另一组候选，请稍后再试。"})
            return
        try:
            self.json(200, {"scene": scene, "phrases": generate(scene, VOCABULARY)})
        except SuggestionError as error:
            self.json(503, {"error": str(error) + "仍可使用本地词表和已保存的短句。"})
        finally:
            self.server.ai_slot.release()

    def confirm(self, payload):
        key = payload.get("request_key")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("缺少有效的发送编号")
        if "question_id" in payload:
            if "phrase_id" in payload or "selection" in payload:
                raise ValueError("每次只能发送一句话")
            with closing(self.connect()) as db, db:
                number, created = confirm_reply(db, key, payload["question_id"], payload.get("answer"),
                                                payload.get("option"))
                reply = db.execute(f"SELECT {PUBLIC_COLUMNS} FROM messages WHERE id=?", (number,)).fetchone()
            self.json(201 if created else 200, dict(reply))
            return
        with closing(self.connect()) as db, db:
            if "phrase_id" in payload:
                phrase_id = payload["phrase_id"]
                if "selection" in payload or type(phrase_id) is not int or not 1 <= phrase_id <= 2**63 - 1:
                    raise ValueError("短句编号无效")
                phrase = db.execute("SELECT text FROM scene_phrases WHERE id = ?", (phrase_id,)).fetchone()
                if phrase is None:
                    raise ValueError("找不到已保存的短句")
                sentence = phrase["text"]
            else:
                sentence = compose(payload.get("selection"))
            inserted = db.execute(
                "INSERT INTO messages (request_key, text) VALUES (?, ?) "
                "ON CONFLICT(request_key) DO NOTHING", (key, sentence),
            ).rowcount
            row = db.execute(f"SELECT {PUBLIC_COLUMNS} FROM messages WHERE request_key = ?", (key,)).fetchone()
        if row["text"] != sentence:
            self.json(409, {"error": "此发送编号已用于另一条请求"})
        else:
            self.json(201 if inserted else 200, dict(row))

    def mark_seen(self, message_id):
        if message_id > 2**63 - 1:
            raise ValueError("无效的消息编号")
        with closing(self.connect()) as db, db:
            db.execute("""UPDATE messages SET seen_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                          WHERE id = ? AND seen_at IS NULL""", (message_id,))
            row = db.execute(f"SELECT {PUBLIC_COLUMNS} FROM messages WHERE id = ?", (message_id,)).fetchone()
        if row:
            self.json(200, dict(row))
        else:
            self.json(404, {"error": "找不到这条消息"})

    def log_request(self, code="-", size="-"):
        # 两个窗口每秒各读取一次记录，控制台只保留写入和异常请求。
        if self.command != "GET" or code != HTTPStatus.OK:
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1", help="监听本机或直连网口的指定 IPv4 地址")
    parser.add_argument("--client", help="直连电脑的 IPv4 地址")
    parser.add_argument("--port", type=int, default=8765, help="本地监听端口")
    parser.add_argument("--database", type=Path, default=ROOT / "messages.sqlite3", help="消息数据库")
    parser.add_argument("--set-deepseek-key", action="store_true", help="将密钥保存到当前 Windows 用户的凭据管理器")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口必须在 0 到 65535 之间")
    try:
        if args.set_deepseek_key:
            if os.name != "nt":
                parser.error("在 Linux 请通过 DEEPSEEK_API_KEY 环境变量配置服务")
            from windows_key import write_key
            write_key(getpass.getpass("DeepSeek API key: ").strip())
            print("DeepSeek 凭据已保存。")
            return
        with BoardServer(args.bind, args.port, args.database, args.client) as server:
            initialize(server.database)
            base = f"http://{args.bind}:{server.server_port}"
            print(f"表达页 {base}/\n接收页 {base}/receive\n消息记录 {server.database}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
