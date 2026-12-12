"""用独立数据库和真正的 HTTP 进程验证掉线重发及重启恢复。"""

import http.client
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from server import BoardServer


ROOT = Path(__file__).resolve().parent


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "test.sqlite3"
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-u", "server.py", "--port", "0", "--database", str(self.database)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1", "DEEPSEEK_API_KEY": "test-only"})
        self.origin = self.proc.stdout.readline().strip().split()[-1].rstrip("/")
        self.port = urlsplit(self.origin).port

    def stop(self):
        self.proc.kill()
        self.proc.wait(timeout=5)
        self.proc.stdout.close()

    def request(self, path, payload=None, expected=200, origin=None):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            if payload is None:
                client.request("GET", path)
            else:
                client.request("POST", path, json.dumps(payload),
                               {"Content-Type": "application/json", "Origin": origin or self.origin})
            response = client.getresponse()
            self.assertEqual(response.status, expected)
            return json.load(response)

    def test_reconnect_restart_and_acknowledgement(self):
        self.assertEqual(self.request("/api/health")["status"], "ok")
        phrases = self.request("/api/phrases", {"scene": "看书", "phrases": ["请翻页"]})
        payload = {"request_key": "1" * 32, "selection": ["give", "book", "window"]}
        message = self.request("/api/messages", payload, 201)
        self.assertIsNone(message["seen_at"])
        self.stop()
        self.start()
        self.assertEqual(self.request("/api/messages", payload), message)
        self.assertEqual(self.request("/api/messages"), [message])
        receipt = f"/api/messages/{message['id']}/seen"
        seen = self.request(receipt, {})
        self.assertTrue(seen["seen_at"])
        self.stop()
        self.start()
        self.assertEqual(self.request(receipt, {}), seen)
        self.assertEqual(self.request("/api/messages", payload), seen)
        self.assertEqual(self.request("/api/messages"), [seen])
        self.assertEqual(self.request("/api/vocabulary")["phrases"], phrases)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_waiting_question_and_duplicate_reply_after_restart(self):
        q = {"request_key": "2" * 32, "text": "需要翻页吗？", "use_ai": False}
        item = self.request("/api/questions", q, 201)
        self.stop()
        self.start()
        self.assertEqual(self.request("/api/questions", q), item)
        self.assertEqual(self.request("/api/conversation")["question"]["text"], q["text"])
        reply = {"request_key": "3" * 32, "question_id": item["id"], "option": 0, "answer": "是的"}
        sent = self.request("/api/messages", reply, 201)
        self.stop()
        self.start()
        self.assertEqual(self.request("/api/messages", reply), sent)
        self.assertEqual(self.request("/api/messages"), [sent])
        self.assertIsNone(self.request("/api/conversation")["question"])

    def test_access_boundary(self):
        self.request("/api/phrases", {"scene": "看书", "phrases": ["请翻页"]}, 403, "http://other.invalid")
        self.assertEqual(self.request("/api/vocabulary")["phrases"], [])
        with self.assertRaises(ValueError):
            BoardServer("0.0.0.0", 0, self.database)
        with self.assertRaises(ValueError):
            BoardServer("192.168.50.2", 0, self.database)
