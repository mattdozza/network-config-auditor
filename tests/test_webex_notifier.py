import unittest
from unittest import mock

from auditor import webex_notifier
from auditor.comparator import Discrepancy


def sample(n=1):
    return [Discrepancy(f"R-{i}", "HTTP server disabled", "native/ip/http/server",
                        "false", "true", "high") for i in range(n)]


class BuildAlertTests(unittest.TestCase):
    def test_alert_contains_host_counts_and_paths(self):
        text = webex_notifier.build_alert("Cat8000V", sample(2), "Baseline v1")
        self.assertIn("Cat8000V", text)
        self.assertIn("2 discrepancies", text)
        self.assertIn("native/ip/http/server", text)

    def test_long_alert_is_truncated(self):
        text = webex_notifier.build_alert("Cat8000V", sample(200), "Baseline v1")
        self.assertLessEqual(len(text), webex_notifier.MAX_MARKDOWN)
        self.assertIn("truncated", text)


class SendMessageTests(unittest.TestCase):
    @mock.patch("auditor.webex_notifier.requests.post")
    def test_posts_bearer_token_and_room(self, post):
        post.return_value.ok = True
        post.return_value.json.return_value = {"id": "msg-123"}

        msg_id = webex_notifier.send_message("TOKEN", "ROOM", "hello")

        self.assertEqual(msg_id, "msg-123")
        _, kwargs = post.call_args
        self.assertEqual(post.call_args[0][0], "https://webexapis.com/v1/messages")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer TOKEN")
        self.assertEqual(kwargs["json"], {"roomId": "ROOM", "markdown": "hello"})

    @mock.patch("auditor.webex_notifier.requests.post")
    def test_http_error_raises(self, post):
        post.return_value.ok = False
        post.return_value.status_code = 401
        post.return_value.text = "Unauthorized"
        with self.assertRaises(webex_notifier.WebexError):
            webex_notifier.send_message("BAD", "ROOM", "hello")


if __name__ == "__main__":
    unittest.main()
