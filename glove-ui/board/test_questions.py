import sqlite3
import unittest

from questions import (MEMORY_LIMIT, QuestionConflict, ask, checked_turns, confirm_reply,
                       current_question, initialize_questions, recent_turns, reset_memory)


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, request_key TEXT UNIQUE, text TEXT)")
        initialize_questions(self.db)
        self.db.commit()

    def ask(self, key="q", ai=False):
        with self.db:
            return ask(self.db, key, "要看书吗？", ai)

    def reply(self, number, key="a", answer="是的"):
        with self.db:
            return confirm_reply(self.db, key, number, answer, 0)

    def test_question_and_answer_retries(self):
        number, created = self.ask()
        self.assertTrue(created)
        self.assertEqual(self.ask(), (number, False))
        with self.assertRaises(QuestionConflict):
            self.ask("other")
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], 0)
        message, created = self.reply(number)
        self.assertTrue(created)
        self.assertEqual(self.reply(number), (message, False))
        with self.assertRaises(QuestionConflict):
            self.reply(number, "another")
        self.assertIsNone(current_question(self.db))
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], 1)

    def test_retracted_question_and_unlisted_answer(self):
        number, _ = self.ask()
        with self.assertRaises(QuestionConflict):
            self.reply(number, answer="未经选择的回答")
        with self.db:
            self.db.execute("UPDATE questions SET cancelled=1 WHERE id=?", (number,))
        new, _ = self.ask("new")
        with self.assertRaises(QuestionConflict):
            self.reply(number)
        self.assertEqual(current_question(self.db)["id"], new)
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], 0)

    def test_restart_during_generation_allows_local_reply(self):
        number, _ = self.ask(ai=True)
        with self.assertRaises(QuestionConflict):
            self.reply(number)
        with self.db:
            initialize_questions(self.db)
        self.assertEqual(current_question(self.db)["source"], "fallback")
        self.assertTrue(self.reply(number)[1])

    def ai_question(self, key, remember=True, source="ai"):
        with self.db:
            number, _ = ask(self.db, key, key + "？", True, remember)
            self.db.execute("UPDATE questions SET source=? WHERE id=?", (source, number))
        return number

    def test_memory_includes_only_enabled_confirmed_ai_turns(self):
        first = self.ai_question("提问")
        self.assertEqual(recent_turns(self.db), [])
        self.reply(first)
        self.reply(first)
        self.reply(self.ai_question("单轮", remember=False), "b")
        self.reply(self.ai_question("超时", source="fallback"), "c")
        self.reply(self.ask("local")[0], "d")
        withdrawn = self.ai_question("撤回")
        with self.db:
            self.db.execute("UPDATE questions SET cancelled=1 WHERE id=?", (withdrawn,))
            self.db.execute("INSERT INTO messages(request_key,text) VALUES ('e','主动组句')")
        self.assertEqual(recent_turns(self.db), [{"id": first, "question": "提问？", "answer": "是的"}])
        with self.assertRaises(ValueError), self.db:
            ask(self.db, "invalid", "本地问题", False, True)

    def test_window_order_restart_and_reset_preserve_messages(self):
        for i in range(MEMORY_LIMIT + 2):
            self.reply(self.ai_question(str(i)), str(i))
        with self.db:
            initialize_questions(self.db)
        turns = recent_turns(self.db)
        self.assertEqual([t["question"] for t in turns], [f"{i}？" for i in range(2, MEMORY_LIMIT + 2)])
        last = turns[-1]["id"]
        with self.assertRaises(QuestionConflict), self.db:
            reset_memory(self.db, last - 1)
        with self.db:
            reset_memory(self.db, last)
        self.assertEqual(recent_turns(self.db), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], MEMORY_LIMIT + 2)
        with self.assertRaises(QuestionConflict), self.db:
            checked_turns(self.db, last)
        self.reply(self.ai_question("新话题"), "next")
        self.assertEqual(len(recent_turns(self.db)), 1)

    def test_active_question_prevents_reset(self):
        first = self.ai_question("第一轮")
        self.reply(first)
        self.ai_question("追问")
        with self.assertRaises(QuestionConflict), self.db:
            reset_memory(self.db, first)
        self.assertEqual(len(recent_turns(self.db)), 1)

    def test_upgrade_excludes_existing_questions(self):
        with self.db:
            self.db.execute("ALTER TABLE questions DROP COLUMN remember")
            self.db.execute("INSERT INTO messages(request_key,text) VALUES ('a','旧回答')")
            self.db.execute("""INSERT INTO questions(request_key,text,options,source,answer_id)
                               VALUES ('q','旧问题','[]','ai',1)""")
            initialize_questions(self.db)
        self.assertEqual(recent_turns(self.db), [])
        self.assertEqual(self.db.execute("SELECT text FROM messages").fetchone()[0], "旧回答")
