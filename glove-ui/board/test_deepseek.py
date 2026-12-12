import json
import unittest
from unittest.mock import patch

import deepseek
from server import VOCABULARY


class DeepSeekTests(unittest.TestCase):
    def setUp(self):
        self.key = self.enter_patch("deepseek.api_key", return_value="test-token")
        self.connection = self.enter_patch("deepseek.http.client.HTTPSConnection")
        self.client = self.connection.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200

    def enter_patch(self, name, **kwargs):
        item = patch(name, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def test_only_scene_and_vocabulary_sent(self):
        phrases = ["请把勺子递给我", "我想再喝一点汤"]
        content = json.dumps({"phrases": phrases})
        self.response.read.return_value = json.dumps({"choices": [
            {"finish_reason": "stop", "message": {"content": content}}]}).encode()
        self.assertEqual(deepseek.generate("吃饭", VOCABULARY), phrases)
        self.connection.assert_called_once_with("api.deepseek.com", timeout=15)
        method, path, data, headers = self.client.request.call_args.args
        self.assertEqual((method, path), ("POST", "/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer test-token")
        payload = json.loads(data)
        user_input = json.loads(payload["messages"][1]["content"])
        self.assertEqual(set(user_input), {"场景", "本地动作", "本地物品"})
        self.assertEqual(user_input["场景"], "吃饭")
        self.client.close.assert_called_once()

    def test_missing_key_and_timeout(self):
        self.key.return_value = ""
        with self.assertRaisesRegex(deepseek.SuggestionError, "密钥"):
            deepseek.generate("看书", VOCABULARY)
        self.connection.assert_not_called()
        self.key.return_value = "test-token"
        self.client.getresponse.side_effect = TimeoutError()
        with self.assertRaisesRegex(deepseek.SuggestionError, "超时"):
            deepseek.generate("看书", VOCABULARY)
        self.client.close.assert_called_once()

    def test_question_only_and_distinct_options(self):
        def answer(values):
            content = json.dumps({"phrases": values})
            self.response.read.return_value = json.dumps({"choices": [
                {"finish_reason": "stop", "message": {"content": content}}]}).encode()
            return deepseek.reply_options("你想喝什么？")

        self.assertEqual(answer(["温水", "凉水"]), ["温水", "凉水"])
        body = json.loads(self.client.request.call_args.args[2])
        self.assertEqual(json.loads(body["messages"][1]["content"]), {"问题": "你想喝什么？"})
        with self.assertRaises(deepseek.SuggestionError):
            answer(["温水", "温水"])

    def test_invalid_provider_response_never_becomes_a_phrase(self):
        for content in ("not-json", '{"phrases":[]}', '{"phrases":[123]}'):
            with self.subTest(content=content):
                self.response.read.return_value = json.dumps({"choices": [
                    {"finish_reason": "stop", "message": {"content": content}}]}).encode()
                with self.assertRaisesRegex(deepseek.SuggestionError, "格式"):
                    deepseek.generate("看书", VOCABULARY)
        self.response.status = 402
        with self.assertRaisesRegex(deepseek.SuggestionError, "余额不足"):
            deepseek.generate("看书", VOCABULARY)

    def test_follow_up_includes_only_confirmed_text_in_order(self):
        history = [{"id": 3, "question": "要哪种水？", "answer": "凉水", "options": ["温水", "凉水"]},
                   {"id": 5, "question": "要多少？", "answer": "半杯"}]
        content = json.dumps({"phrases": ["现在拿给我", "等一下再拿"]})
        self.response.read.return_value = json.dumps({"choices": [
            {"finish_reason": "stop", "message": {"content": content}}]}).encode()
        deepseek.reply_options("现在拿来吗？", history)
        payload = json.loads(self.client.request.call_args.args[2])
        self.assertEqual(json.loads(payload["messages"][1]["content"]), {
            "问题": "现在拿来吗？",
            "历史问答": [{"提问": "要哪种水？", "确认回答": "凉水"}, {"提问": "要多少？", "确认回答": "半杯"}]
        })
