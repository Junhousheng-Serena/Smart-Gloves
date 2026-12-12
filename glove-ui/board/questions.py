"""一对一沟通板上正在等待回答的问题和已确认的回答。"""

import json
import sqlite3
import threading
from contextlib import closing

from deepseek import SuggestionError, reply_options

MEMORY_LIMIT = 6


class QuestionConflict(Exception):
    pass


def initialize_questions(db):
    db.execute("""CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY, request_key TEXT NOT NULL UNIQUE,
        text TEXT NOT NULL, options TEXT NOT NULL, source TEXT NOT NULL,
        answer_id INTEGER UNIQUE REFERENCES messages(id), cancelled INTEGER NOT NULL DEFAULT 0
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_pending_question
                  ON questions(cancelled) WHERE cancelled = 0 AND answer_id IS NULL""")
    # 旧版本的问答只用于本地展示，不会因升级进入后续的云端请求。
    if "remember" not in {column[1] for column in db.execute("PRAGMA table_info(questions)")}:
        db.execute("ALTER TABLE questions ADD COLUMN remember INTEGER NOT NULL DEFAULT 0")
    # 服务异常重启后，之前的生成线程已退出，恢复到本地回答。
    db.execute("UPDATE questions SET source='fallback' WHERE source='pending'")


def recent_turns(db):
    rows = db.execute("""SELECT q.id, q.text AS question, m.text AS answer
                         FROM questions q JOIN messages m ON m.id=q.answer_id
                         WHERE q.remember=1 AND q.source='ai' AND q.cancelled=0
                         ORDER BY q.id DESC LIMIT ?""", (MEMORY_LIMIT,)).fetchall()
    return [dict(row) for row in reversed(rows)]


def checked_turns(db, last_turn):
    """核对接收页看到的最后一轮，防止多个窗口在不同对话间误用记忆。"""
    if type(last_turn) is not int or last_turn < 0:
        raise ValueError("缺少有效的对话编号")
    turns = recent_turns(db)
    if last_turn != (turns[-1]["id"] if turns else 0):
        raise QuestionConflict("对话已更新，请核对记忆后重试。")
    return turns


def reset_memory(db, last_turn):
    db.execute("BEGIN IMMEDIATE")
    if current_question(db):
        raise QuestionConflict("请先等对方回答或撤回当前问题。")
    checked_turns(db, last_turn)
    db.execute("UPDATE questions SET remember=0 WHERE remember=1")


def local_options(text):
    if "还是" in text or "或者" in text:
        options = ["我选第一个", "我选第二个"]
        if "、" in text or text.count("还是") > 1:
            options.append("我选第三个")
        return options + ["都不合适", "请换个问法"]
    return ["是的", "不是", "我还没想好", "请换个问法"]


def current_question(db):
    row = db.execute("""SELECT id, text, options, source, remember FROM questions
                        WHERE answer_id IS NULL AND cancelled=0""").fetchone()
    if row is None:
        return None
    return {**dict(row), "options": json.loads(row["options"]), "remember": bool(row["remember"])}


def ask(db, key, question, use_ai, remember=False):
    if type(remember) is not bool or (remember and not use_ai):
        raise ValueError("只有使用 AI 时才能开启多轮记忆")
    db.execute("BEGIN IMMEDIATE")
    existing = db.execute("SELECT id, text FROM questions WHERE request_key=?", (key,)).fetchone()
    if existing:
        if existing["text"] != question:
            raise QuestionConflict("这个编号已用于另一条提问。")
        return existing["id"], False
    if current_question(db):
        raise QuestionConflict("还有一条问题等待回答，请先等对方回复或撤回。")
    row = db.execute("INSERT INTO questions(request_key,text,options,source,remember) VALUES (?,?,?,?,?)",
                     (key, question, json.dumps(local_options(question)), "pending" if use_ai else "local", remember))
    return row.lastrowid, True


def prepare_options(server, question_id, text, history=()):
    # 问题先送到对方，云端响应期间不占用数据库写锁。
    def finish(options=None):
        with closing(sqlite3.connect(server.database)) as db, db:
            db.execute("""UPDATE questions SET source=?, options=COALESCE(?, options)
                          WHERE id=? AND source='pending' AND cancelled=0 AND answer_id IS NULL""",
                       ("ai" if options else "fallback", json.dumps(options) if options else None, question_id))

    def generate():
        options = None
        try:
            if server.ai_slot.acquire(blocking=False):
                try:
                    options = reply_options(text, history)
                    if "请换个问法" not in options:
                        options.append("请换个问法")
                finally:
                    server.ai_slot.release()
        except SuggestionError:
            pass
        finally:
            finish(options)
            deadline.cancel()

    # 到时先启用本地选项，迟到的云端响应不能替换用户正在选的回答。
    deadline = threading.Timer(8, finish)
    deadline.daemon = True
    deadline.start()
    threading.Thread(target=generate, daemon=True).start()


def confirm_reply(db, key, question_id, answer, index):
    """同一问题只能确认一次。重发相同请求返回原消息，旧窗口不能回答已撤回的问题。"""
    if type(question_id) is not int or not 1 <= question_id <= 2**63 - 1 or type(index) is not int:
        raise ValueError("问题或选项编号无效")
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM questions WHERE id=?", (question_id,)).fetchone()
    if not row or row["cancelled"]:
        raise QuestionConflict("对方已撤回这个问题。")
    options = json.loads(row["options"])
    if not 0 <= index < len(options) or options[index] != answer or row["source"] == "pending":
        raise QuestionConflict("候选回答已更新，请重新选择。")
    previous = db.execute("SELECT id,text FROM messages WHERE request_key=?", (key,)).fetchone()
    if previous and previous["id"] == row["answer_id"] and previous["text"] == answer:
        return previous["id"], False
    if row["answer_id"] or previous:
        raise QuestionConflict("这条问题已经回答过了。")
    message = db.execute("INSERT INTO messages(request_key,text) VALUES (?,?)", (key, answer))
    db.execute("UPDATE questions SET answer_id=? WHERE id=?", (message.lastrowid, question_id))
    return message.lastrowid, True
