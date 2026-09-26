from io import BytesIO
import json
import socket
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from frontina.ollama import OllamaClient, OllamaError
from tests.test_conversation import booking_plan


class OllamaTests(unittest.TestCase):
    def test_qwen3_uses_direct_bounded_reply_and_longer_timeout(self):
        client = OllamaClient("qwen3:4b")
        response = {"message": {"content": json.dumps(booking_plan())}}
        with patch("frontina.ollama.urlopen", return_value=BytesIO(json.dumps(response).encode())) as request:
            self.assertEqual(client.plan({}, [{"role": "user", "content": "hello"}]), booking_plan())
        payload = json.loads(request.call_args.args[0].data)
        self.assertIs(payload["think"], False)
        self.assertEqual(payload["options"]["num_predict"], 512)
        self.assertEqual(request.call_args.kwargs["timeout"], 180)

    def test_other_models_keep_their_thinking_defaults(self):
        client = OllamaClient("another-model")
        client._request = Mock(return_value={"message": {"content": json.dumps(booking_plan())}})
        client.plan({}, [])
        self.assertNotIn("think", client._request.call_args.args[1])

    def test_timeout_is_distinct_from_connection_failure(self):
        for error in (socket.timeout("timed out"), URLError(socket.timeout("timed out"))):
            with self.subTest(error=error), patch("frontina.ollama.urlopen", side_effect=error):
                with self.assertRaisesRegex(OllamaError, "did not finish within 180 seconds"):
                    OllamaClient("qwen3:4b").plan({}, [])
        with patch("frontina.ollama.urlopen", side_effect=URLError(ConnectionRefusedError())):
            with self.assertRaisesRegex(OllamaError, "Cannot connect"):
                OllamaClient().models()

    def test_missing_model_has_actionable_error(self):
        error = HTTPError("http://127.0.0.1:11434/api/chat", 404, "Not found", {}, BytesIO(b"{}"))
        with patch("frontina.ollama.urlopen", side_effect=error):
            with self.assertRaisesRegex(OllamaError, "exact name"):
                OllamaClient("missing").plan({}, [])

    def test_server_error_is_reported(self):
        error = HTTPError("http://127.0.0.1:11434/api/chat", 500, "Error", {},
                          BytesIO(b'{"error":"model requires more memory"}'))
        with patch("frontina.ollama.urlopen", side_effect=error):
            with self.assertRaisesRegex(OllamaError, "HTTP 500: model requires more memory"):
                OllamaClient("test").plan({}, [])

    def test_incomplete_generation_is_not_accepted(self):
        client = OllamaClient("qwen3:4b")
        client._request = Mock(return_value={"done_reason": "length", "message": {"content": "{"}})
        with self.assertRaisesRegex(OllamaError, "length limit"):
            client.plan({}, [])
